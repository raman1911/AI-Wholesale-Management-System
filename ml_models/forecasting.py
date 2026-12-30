"""Daily forecasting for many series at once (products, or total revenue).

Several models are tested on up to three past 28-day windows; the one with
the lowest average error is used. It trains on current data each run.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_fscore_support, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

TEST_DAYS = 28
# Holi, Dussehra and Diwali. Add each new year's dates, and any local festival that moves your sales.
FESTIVALS = pd.to_datetime(["2025-03-14", "2025-10-02", "2025-10-20",
                            "2026-03-04", "2026-10-20", "2026-11-08",
                            "2027-03-23", "2027-10-09", "2027-10-29"])


def _festival(date):
    """[days until the next festival (up to 30), days since the last one (up to 7)]."""
    gaps = (FESTIVALS - date).days
    return [min([g for g in gaps if g >= 0] + [30]), min([-g for g in gaps if g < 0] + [7])]


def daily_table(df, key, value):
    """One row per day, one column per series; days without sales are 0."""
    yesterday = pd.Timestamp.today().normalize() - pd.Timedelta(days=1)
    table = df.pivot_table(index=df.sale_date.dt.normalize(), columns=key, values=value, aggfunc="sum")
    if table.empty or table.index.min() > yesterday:
        return pd.DataFrame()
    return table.reindex(pd.date_range(table.index.min(), yesterday)).fillna(0)


def _features(past, date):
    """past: that series' earlier daily values (at least 28)."""
    angle = 2 * np.pi * date.dayofyear / 365.25
    return [*past[-7:], past[-14], past[-21], past[-28],          # demand on earlier days
            past[-7:].mean(), past[-28:].mean(),                  # 7 and 28 day averages
            date.dayofweek, date.day, date.month,
            np.sin(angle), np.cos(angle),                         # season: 31 Dec is next to 1 Jan
            *_festival(date)]


def _learn(table, days, model):
    """One model for all series, forecasting one day at a time."""
    X, y = [], []
    for column in table:
        values = table[column].to_numpy(dtype=float)
        sold = np.flatnonzero(values)
        if not len(sold):
            continue
        # The zeros before a product's first sale are not real demand, so do not learn from them.
        for i in range(max(28, sold[0] + 1), len(values)):
            X.append(_features(values[:i], table.index[i]))
            y.append(values[i])
    if sum(y) <= 0:
        return _average(table, days)
    model.fit(X, y)
    history = {c: list(table[c].astype(float)) for c in table}
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    for date in dates:
        rows = [_features(np.array(history[c][-28:]), date) for c in table]
        for column, value in zip(table, model.predict(rows)):
            history[column].append(max(0.0, value))      # used as the next day's history
    result = pd.DataFrame({c: history[c][-days:] for c in table}, index=dates)
    result.loc[:, table.sum() == 0] = 0.0     # nothing sold yet, so no demand to forecast
    return result


def _average(table, days):
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    return pd.DataFrame([table.tail(28).mean()] * days, index=dates)


def _forest(table, days):
    return _learn(table, days, RandomForestRegressor(n_estimators=60, min_samples_leaf=5,
                                                     random_state=42, n_jobs=-1))


def _boost(table, days):
    return _learn(table, days, HistGradientBoostingRegressor(loss="poisson", learning_rate=0.05,
                                                             max_iter=150, random_state=42))


def _weekday(table, days):
    """Average of the same weekday over the last 8 weeks."""
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    recent = table.tail(56)
    means = recent.groupby(recent.index.dayofweek).mean()
    return means.loc[dates.dayofweek].set_axis(dates)


METHODS = {"Random forest": _forest, "Gradient boosting": _boost,
           "Weekday average": _weekday, "28-day average": _average}


def forecast(table, days=30):
    """Returns (forecast, scores or None). scores["range"] is the 80% error band per series."""
    if table.empty:
        return pd.DataFrame(), None
    if len(table) < 84:
        return _average(table, days), None
    folds = min(6, (len(table) - 56) // TEST_DAYS)
    errors, actual = {name: [] for name in METHODS}, []
    for k in range(folds, 0, -1):
        cut = len(table) - k * TEST_DAYS
        test = table.iloc[cut:cut + TEST_DAYS]
        actual.append(test.to_numpy())
        for name, method in METHODS.items():
            errors[name].append(method(table.iloc[:cut], TEST_DAYS).to_numpy() - test.to_numpy())
    errors = {name: np.concatenate(e) for name, e in errors.items()}
    actual = np.concatenate(actual)
    best = min(errors, key=lambda n: np.abs(errors[n]).mean())
    error = errors[best]
    scores = {"Model": best, "Test windows": folds, "MAE": np.abs(error).mean(),
              "RMSE": np.sqrt((error ** 2).mean()),
              "WAPE %": np.abs(error).sum() / actual.sum() * 100 if actual.sum() else np.nan,
              **{f"MAE: {name}": np.abs(e).mean() for name, e in errors.items()}}
    baseline = np.abs(errors["28-day average"]).mean()
    scores["Better than 28-day average %"] = (1 - scores["MAE"] / baseline) * 100 if baseline else 0.0
    sold = actual.sum(axis=0)
    scores["by_series"] = pd.DataFrame({
        "MAE": np.abs(error).mean(axis=0),
        "28-day average MAE": np.abs(errors["28-day average"]).mean(axis=0),
        "WAPE %": np.abs(error).sum(axis=0) / np.where(sold, sold, np.nan) * 100}, index=table.columns)
    low, high = np.quantile(-error, [0.1, 0.9], axis=0)
    scores["range"] = pd.DataFrame([low, high], index=["low", "high"], columns=table.columns)
    return METHODS[best](table, days), scores


def repurchase(sales):
    """Chance each customer buys in the next 30 days. Returns (Series, test scores) or (None, None)."""
    df = sales.assign(day=sales.sale_date.dt.normalize())
    visits = df.groupby(["customer", "day"]).total_amount.sum().reset_index()
    if visits.empty:
        return None, None

    def snapshot(date):
        before = visits[visits.day < date]
        past = before.groupby("customer")
        frame = pd.DataFrame({"since_last": (date - past.day.max()).dt.days,
                              "tenure": (date - past.day.min()).dt.days,
                              "visits": past.size(), "total_spend": past.total_amount.sum(),
                              "average_order": past.total_amount.mean()})
        recent = before[before.day >= date - pd.Timedelta(days=30)].groupby("customer").total_amount.sum()
        frame["recent_spend"] = recent.reindex(frame.index).fillna(0)
        frame["visits_per_month"] = frame.visits / frame.tenure * 30
        # average days between orders; a single order counts as its whole age
        frame["usual_gap"] = ((frame.tenure - frame.since_last) / (frame.visits - 1)).where(frame.visits > 1, frame.tenure)
        return frame

    today = pd.Timestamp.today().normalize()
    frames = []
    date = today - pd.Timedelta(days=30)
    while date > visits.day.min():
        frame = snapshot(date)
        buyers = visits[(visits.day >= date) & (visits.day < date + pd.Timedelta(days=30))].customer
        frames.append(frame.assign(bought=frame.index.isin(buyers).astype(int)))
        date -= pd.Timedelta(days=30)
    if len(frames) < 3:
        return None, None
    train, test = pd.concat(frames[1:]), frames[0]
    if len(train) < 50 or train.bought.nunique() < 2 or test.bought.nunique() < 2:
        return None, None
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(train.drop(columns="bought"), train.bought)
    chance = model.predict_proba(test.drop(columns="bought"))[:, 1]
    precision, recall, f1, _ = precision_recall_fscore_support(test.bought, chance >= 0.5,
                                                               average="binary", zero_division=0)
    scores = {"ROC-AUC": roc_auc_score(test.bought, chance),
              "PR-AUC": average_precision_score(test.bought, chance),
              "Precision": precision, "Recall": recall, "F1": f1, "Share who bought": test.bought.mean()}
    everything = pd.concat(frames)
    model.fit(everything.drop(columns="bought"), everything.bought)
    now = snapshot(today + pd.Timedelta(days=1))
    return pd.Series(model.predict_proba(now)[:, 1], index=now.index), scores