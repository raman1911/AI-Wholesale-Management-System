"""Checks the forecasting pipeline on made-up sales. Needs no database."""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd

from ml_models.forecasting import METHODS, daily_table, forecast


def sales(days, product_id, start_quantity=10):
    dates = pd.date_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=days)
    weekend = (dates.dayofweek >= 5) * 10
    return pd.DataFrame({"sale_date": dates, "product_id": product_id, "quantity": start_quantity + weekend})


# A long history, and a product that started recently
table = daily_table(pd.concat([sales(200, 1), sales(20, 2, 3)]), "product_id", "quantity")
future, scores = forecast(table, 90)
assert future.shape == (90, 2)
assert np.isfinite(future.to_numpy()).all() and (future.to_numpy() >= 0).all()
for name in METHODS:
    print(f"{name}: MAE {scores['MAE: ' + name]:.2f}")
print("Chosen model:", scores["Model"])

# Under 84 days: the recent average, with no scores
future, scores = forecast(daily_table(sales(40, 1), "product_id", "quantity"))
assert len(future) == 30 and scores is None
print("All checks passed.")