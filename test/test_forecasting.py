"""The forecasting pipeline on made-up sales. No database needed."""
import numpy as np
import pandas as pd
import pytest

from ml_models import forecasting
from ml_models.forecasting import daily_table, forecast, out_of_stock


def sales(days, product_id, start_quantity=10):
    dates = pd.date_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=days)
    weekend = (dates.day_of_week >= 5) * 10
    return pd.DataFrame({"sale_date": dates, "product_id": product_id, "quantity": start_quantity + weekend})


def test_long_and_recent_products():
    table = daily_table(pd.concat([sales(200, 1), sales(20, 2, 3)]), "product_id", "quantity")
    future, scores = forecast(table, 90)
    assert future.shape == (90, 2)
    assert np.isfinite(future.to_numpy()).all() and (future.to_numpy() >= 0).all()
    assert scores["Unseen windows checked"] == scores["Test windows"] - 1


def test_short_history_has_no_scores():
    future, scores = forecast(daily_table(sales(40, 1), "product_id", "quantity"))
    assert len(future) == 30 and scores is None


def test_stock_outs_price_and_discount():
    full = sales(150, 1)
    gap = full.drop(full.index[-15:-5])     # 10 days with nothing to sell
    sold = daily_table(gap, "product_id", "quantity")
    received = 50 + gap.quantity[gap.sale_date >= full.sale_date.iloc[-5]].sum()
    moves = pd.concat([pd.DataFrame({"product_id": 1, "date": gap.sale_date, "change": -gap.quantity}),
                       pd.DataFrame({"product_id": [1, 1], "date": [full.sale_date.iloc[0], full.sale_date.iloc[-5]],
                                     "change": [gap.quantity[:-5].sum(), received]})])
    out = out_of_stock(pd.Series({1: 50.0}), moves, sold)
    assert out[1].sum() == 10 and out[1].iloc[-15:-5].all()

    price = pd.DataFrame(1.0, index=sold.index, columns=sold.columns)
    extra = {"out": out, "price": price, "discount": price * 0, "plan": {1: (1.2, 0.1)}}
    future, scores = forecast(sold, 30, extra)
    assert future.shape == (30, 1) and np.isfinite(future.to_numpy()).all()
    assert scores["MAE: 28-day average"] < 6 and np.isfinite(scores["range"].to_numpy()).all()


def test_reported_error_does_not_use_the_scored_window_to_pick_the_model(monkeypatch):
    """A model that only does well on old data must not get to report its old score."""
    table = pd.DataFrame({1: 10.0}, index=pd.date_range("2026-01-01", periods=140))   # 3 test windows
    last_start = table.index[-28]

    def early_star(train, days, extra=None):       # exact until the last window, then 8 too high
        value = 18.0 if train.index[-1] >= last_start - pd.Timedelta(days=1) else 10.0
        return pd.DataFrame({1: value}, index=range(days))

    def steady(train, days, extra=None):
        return pd.DataFrame({1: 12.0}, index=range(days))

    monkeypatch.setattr(forecasting, "METHODS", {"Early star": early_star, "28-day average": steady})
    _, scores = forecast(table, 28)
    assert scores["Unseen windows checked"] == 2
    assert scores["MAE"] == pytest.approx(4.0)      # (0 + 8) / 2, not the flattering all-window figure
    assert scores["Bias"] == pytest.approx(4.0)
    assert scores["Range coverage %"] == pytest.approx(50.0)