"""Daily forecasting for many series at once (products, or total revenue).

Several models are tested on up to six past 28-day windows; the one with
the lowest average error is used. It trains on current data each run.

The reported accuracy is measured honestly: each window is scored using the
model that was best on the windows before it, so no window helps choose the
model it is scored against.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_fscore_support, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

TEST_DAYS = 28
# Lohri, Id-ul-Fitr, Holi, Dussehra, Diwali and Guru Nanak Jayanti.
# Add each new year's dates, and any local festival that moves your sales.
FESTIVALS = pd.to_datetime(sorted([
    "2025-01-13", "2025-03-14", "2025-03-31", "2025-10-02", "2025-10-20", "2025-11-05",
    "2026-01-13", "2026-03-04", "2026-03-21", "2026-10-20", "2026-11-08", "2026-11-24",
    "2027-01-13", "2027-03-10", "2027-03-23", "2027-10-09", "2027-10-29", "2027-11-14"]))


def _festival(date, added=None):
    """[days until the next festival (up to 30), days since the last one (up to 7)]."""
    days = FESTIVALS if added is None else FESTIVALS.union(added)
    gaps = (days - date).days
    return [min([g for g in gaps if g >= 0] + [30]), min([-g for g in gaps if g < 0] + [7])]


def daily_table(df, key, value):
    """One row per day, one column per series; days without sales are 0."""
    yesterday = pd.Timestamp.today().normalize() - pd.Timedelta(days=1)
    table = df.pivot_table(index=df.sale_date.dt.normalize(), columns=key, values=value, aggfunc="sum")
    if table.empty or table.index.min() > yesterday:
        return pd.DataFrame()
    return table.reindex(pd.date_range(table.index.min(), yesterday)).fillna(0)


def out_of_stock(stock_now, moves, sold):
    """True on days a product had no stock all day, so zero sales says nothing about demand.

    stock_now: today's stock by product_id. moves: product_id, date, change (+ in, - out).
    sold: daily_table of quantities. Past stock is worked backwards from today's.
    """
    out = pd.DataFrame(False, index=sold.index, columns=sold.columns)
    if sold.empty:
        return out
    changes = moves.pivot_table(index=moves.date.dt.normalize(), columns="product_id", values="change",
                                aggfunc="sum")
    days = pd.date_range(sold.index[0] - pd.Timedelta(days=1),
                         max([pd.Timestamp.today().normalize(), *changes.index]))
    for product in sold.columns:
        if product not in stock_now.index:
            continue
        change = changes[product].reindex(days).fillna(0) if product in changes else pd.Series(0.0, index=days)
        end = stock_now[product] - (change[::-1].cumsum()[::-1] - change)     # stock at the end of each day
        empty = (end.abs() <= 0.001) & (end.abs().shift(1) <= 0.001)
        wrong = end[end < -0.001]
        if len(wrong):               # negative stock means the history is incomplete up to there
            empty[:wrong.index[-1]] = False
        out[product] = empty.reindex(sold.index, fill_value=False) & (sold[product] == 0)
    return out


def _known_demand(table, out):
    """Out-of-stock days take the average of the in-stock days before them."""
    if out is None:
        return table
    known = table.mask(out.reindex_like(table).eq(True))
    return known.fillna(known.rolling(28, min_periods=1).mean()).ffill().fillna(0)


def _column(frame, column, index, default):
    if frame is None or column not in frame:
        return np.full(len(index), float(default))
    return frame[column].reindex(index).ffill().fillna(default).to_numpy(dtype=float)


def _features(past, date, price, discount, festivals=None):
    """past: that series' earlier daily demand (at least 28). price: list price / usual price."""
    angle = 2 * np.pi * date.day_of_year / 365.25
    return [*past[-7:], past[-14], past[-21], past[-28],          # demand on earlier days
            past[-7:].mean(), past[-28:].mean(),                  # 7 and 28 day averages
            date.day_of_week, date.day, date.month,
            np.sin(angle), np.cos(angle),                         # season: 31 Dec is next to 1 Jan
            *_festival(date, festivals), price, discount]


def _learn(table, days, model, extra):
    """One model for all series, forecasting one day at a time."""
    extra = extra or {}
    plan, out = extra.get("plan") or {}, extra.get("out")
    festivals = extra.get("festivals")
    filled = _known_demand(table, out)
    X, y, later = [], [], {}
    for column in table:
        values = filled[column].to_numpy(dtype=float)
        price = _column(extra.get("price"), column, table.index, 1)
        # discount given over the 7 days before, so a day never sees its own sales
        given = pd.Series(_column(extra.get("discount"), column, table.index, 0))
        recent = given.rolling(7, min_periods=1).mean()
        before = recent.shift(1).fillna(0).to_numpy()
        planned_price, planned_discount = plan.get(column, (None, None))
        later[column] = (price[-1] if planned_price is None else planned_price,
                         recent.iloc[-1] if planned_discount is None else planned_discount)
        sold = np.flatnonzero(table[column].to_numpy())
        if not len(sold):
            continue
        skip = np.zeros(len(table), bool) if out is None or column not in out else \
            out[column].reindex(table.index, fill_value=False).to_numpy()
        # Zeros before a first sale, or with no stock, are not real demand, so do not learn from them.
        for i in range(max(28, sold[0] + 1), len(values)):
            if not skip[i]:
                X.append(_features(values[:i], table.index[i], price[i], before[i], festivals))
                y.append(values[i])
    if sum(y) <= 0:
        return _average(table, days, extra)
    model.fit(X, y)
    history = {c: list(filled[c].astype(float)) for c in table}
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    for date in dates:
        rows = [_features(np.array(history[c][-28:]), date, *later[c], festivals) for c in table]
        for column, value in zip(table, model.predict(rows)):
            history[column].append(max(0.0, value))      # used as the next day's history
    result = pd.DataFrame({c: history[c][-days:] for c in table}, index=dates)
    result.loc[:, table.sum() == 0] = 0.0     # nothing sold yet, so no demand to forecast
    return result


def _average(table, days, extra=None):
    table = _known_demand(table, (extra or {}).get("out"))
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    return pd.DataFrame([table.tail(28).mean()] * days, index=dates)


def _forest(table, days, extra=None):
    return _learn(table, days, RandomForestRegressor(n_estimators=60, min_samples_leaf=5,
                                                     random_state=42, n_jobs=-1), extra)


def _boost(table, days, extra=None):
    return _learn(table, days, HistGradientBoostingRegressor(loss="poisson", learning_rate=0.05,
                                                             max_iter=150, random_state=42), extra)


def _weekday(table, days, extra=None):
    """Average of the same weekday over the last 8 weeks."""
    table = _known_demand(table, (extra or {}).get("out"))
    dates = pd.date_range(table.index[-1] + pd.Timedelta(days=1), periods=days)
    recent = table.tail(56)
    means = recent.groupby(recent.index.day_of_week).mean()
    return means.loc[dates.day_of_week].set_axis(dates)


METHODS = {"Random forest": _forest, "Gradient boosting": _boost,
           "Weekday average": _weekday, "28-day average": _average}


def forecast(table, days=30, extra=None):
    """Returns (forecast, scores or None). scores["range"] is the 80% error band per series.

    extra (optional): "out", "price" and "discount" daily tables, and "plan" {series: (price, discount)}.
    """
    if table.empty:
        return pd.DataFrame(), None
    if len(table) < 84:
        return _average(table, days, extra), None
    out = (extra or {}).get("out")
    past = {k: v for k, v in (extra or {}).items() if k != "plan"}     # tests never see a plan
    folds = min(6, (len(table) - 56) // TEST_DAYS)
    errors, actual = {name: [] for name in METHODS}, []
    for k in range(folds, 0, -1):
        cut = len(table) - k * TEST_DAYS
        test = table.iloc[cut:cut + TEST_DAYS]
        if out is not None:          # demand on out-of-stock days is unknown, so it is not scored
            test = test.mask(out.reindex_like(test).eq(True))
        actual.append(test.to_numpy(dtype=float))
        train = {key: value.reindex(table.index[:cut]) if isinstance(value, pd.DataFrame) else value
                 for key, value in past.items()}
        for name, method in METHODS.items():
            errors[name].append(method(table.iloc[:cut], TEST_DAYS, train).to_numpy() - actual[-1])
    if np.isnan(np.concatenate(actual)).all():
        return _average(table, days, extra), None

    def mean(values, axis=None):     # ignores unscored days; NaN if a column has none left
        count = (~np.isnan(values)).sum(axis=axis)
        return np.nansum(values, axis=axis) / np.where(count, count, np.nan)

    def pick(upto):     # the model with the lowest error on the first `upto` windows
        return min(errors, key=lambda n: np.nan_to_num(mean(np.abs(np.concatenate(errors[n][:upto]))), nan=np.inf))

    def bands(error):   # 80% of past (actual - forecast) values, for each series
        scored = [-column[~np.isnan(column)] for column in error.T]
        return np.array([np.quantile(c, [0.1, 0.9]) if len(c) else [np.nan, np.nan] for c in scored]).T

    # windows 2..n, each scored with the model chosen from the windows before it
    later = range(1, folds) if folds > 1 else [0]
    chosen = {j: pick(j if folds > 1 else 1) for j in later}
    error = np.concatenate([errors[chosen[j]][j] for j in later])
    seen = np.concatenate([actual[j] for j in later])
    baseline_error = np.concatenate([errors["28-day average"][j] for j in later])
    inside = tested = 0
    for j in later if folds > 1 else []:
        low, high = bands(np.concatenate(errors[chosen[j]][:j]))
        miss = -errors[chosen[j]][j]
        usable = ~np.isnan(miss) & ~np.isnan(low)
        inside += ((miss >= low - 1e-9) & (miss <= high + 1e-9) & usable).sum()
        tested += usable.sum()

    best = pick(folds)      # the model used for the forecast learns from every window
    total = np.nansum(seen)
    scores = {"Model": best, "Test windows": folds, "Unseen windows checked": folds - 1,
              "MAE": mean(np.abs(error)), "RMSE": np.sqrt(mean(error ** 2)),
              "WAPE %": np.nansum(np.abs(error)) / total * 100 if total else np.nan,
              "Bias": mean(error),      # above 0 means forecasts run high
              "Range coverage %": inside / tested * 100 if tested else np.nan,     # aim: about 80
              **{f"MAE: {name}": mean(np.abs(np.concatenate(e))) for name, e in errors.items()}}
    baseline = mean(np.abs(baseline_error))
    scores["Better than 28-day average %"] = (1 - scores["MAE"] / baseline) * 100 if baseline else 0.0
    sold = np.nansum(seen, axis=0)
    scores["by_series"] = pd.DataFrame({
        "MAE": mean(np.abs(error), 0),
        "28-day average MAE": mean(np.abs(baseline_error), 0),
        "WAPE %": np.nansum(np.abs(error), axis=0) / np.where(sold, sold, np.nan) * 100}, index=table.columns)
    scores["range"] = pd.DataFrame(np.nan_to_num(bands(np.concatenate(errors[best]))),
                                   index=["low", "high"], columns=table.columns)
    return METHODS[best](table, days, extra), scores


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