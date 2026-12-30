"""Recommendations and repurchase scores on made-up sales. Needs no database. Run: python test/test_recommendation.py"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd

from ml_models.forecasting import repurchase
from ml_models.recommendation import business_insights

today = pd.Timestamp.today().normalize()


def line(bill, product, customer, days_ago, quantity=2):
    return {"bill_number": bill, "product_id": {"Tea": 1, "Sugar": 2, "Soap": 3}[product], "product": product,
            "customer": customer, "customer_type": "Retailer", "sale_date": today - pd.Timedelta(days=days_ago),
            "quantity": quantity, "total_amount": quantity * 100.0, "profit": quantity * 5.0}


rows = [line(f"B{i}", p, "Asha", 45) for i in range(4) for p in ("Tea", "Sugar")]
rows += [line("B8", "Soap", "Ravi", 40, 10), line("B9", "Tea", "Ravi", 5)]
items = pd.DataFrame({"product_id": [1, 2, 3], "product_name": ["Tea", "Sugar", "Soap"],
                      "stock_quantity": [0.0, 100.0, 100.0], "minimum_stock": [5.0, 5.0, 5.0]})
found = business_insights(pd.DataFrame(rows), items, pd.Series({1: 10.0}))
assert found["Restock from forecast demand"].Order.tolist() == [15]
assert len(found["Frequently bought together"]) == 2
assert found["Suggestions for customers"].Suggest.tolist() == ["Sugar"]
assert "Soap" in found["Declining sales"].Product.tolist()
assert not found["High sales, low profit"].empty

# 40 customers: half order every week, half stopped long ago
visits = [{"customer": f"C{c}", "sale_date": today - pd.Timedelta(days=d), "total_amount": 100.0}
          for c in range(40) for d in (range(1, 200, 7) if c % 2 else (190, 150))]
chance, scores = repurchase(pd.DataFrame(visits))
assert chance["C1"] > chance["C0"] and set(scores) >= {"Precision", "Recall", "F1", "PR-AUC", "ROC-AUC"}
print("All checks passed.")