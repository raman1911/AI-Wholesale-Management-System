"""Product suggestions from the shop's own sales. Simple counting rules, not a trained model."""
from collections import Counter
from itertools import permutations

import numpy as np
import pandas as pd

MIN_BILLS = 3     # a pair must appear on this many bills


def bought_together(sales):
    """Product pairs found on the same bill (association rules for two items)."""
    bills = sales.dropna(subset=["bill_number", "product"]).groupby("bill_number")["product"].unique()
    single = Counter(p for items in bills for p in items)
    pairs = Counter(pair for items in bills for pair in permutations(sorted(items), 2))
    rows = [{"Bought": a, "Also suggest": b, "Bills": n, "Confidence %": round(n / single[a] * 100),
             "Lift": round(n * len(bills) / (single[a] * single[b]), 2)}
            for (a, b), n in pairs.items() if n >= MIN_BILLS]
    table = pd.DataFrame(rows, columns=["Bought", "Also suggest", "Bills", "Confidence %", "Lift"])
    # lift above 1: bought together more often than by chance
    return table[table.Lift > 1].sort_values(["Confidence %", "Bills"], ascending=False)


def for_customers(sales, pairs):
    """One new product for each known customer, based on what they already buy."""
    rows = []
    for customer, lines in sales[sales.customer != "Walk-in"].groupby("customer"):
        have = set(lines["product"].dropna())
        new = pairs[pairs.Bought.isin(have) & ~pairs["Also suggest"].isin(have)]
        if not new.empty:
            best = new.iloc[0]
            rows.append({"Customer": customer, "Suggest": best["Also suggest"], "Because they buy": best.Bought})
    return pd.DataFrame(rows)


def by_group(sales, top=3):
    """Best sellers for each customer type."""
    known = sales.dropna(subset=["customer_type", "product"])
    known = known[known.customer_type != ""]
    totals = known.groupby(["customer_type", "product"], as_index=False).quantity.sum()
    totals = totals.sort_values("quantity", ascending=False).groupby("customer_type").head(top)
    return totals.sort_values(["customer_type", "quantity"], ascending=[True, False])


def declining(sales):
    """Sold at least 30% less in the last 30 days than in the 30 days before."""
    today = pd.Timestamp.today().normalize()
    age = (today - sales.sale_date.dt.normalize()).dt.days
    now = sales[age.between(1, 30)].groupby("product").quantity.sum()
    before = sales[age.between(31, 60)].groupby("product").quantity.sum()
    table = pd.DataFrame({"Previous 30 days": before, "Last 30 days": now.reindex(before.index).fillna(0)})
    table = table[(table["Previous 30 days"] >= 5) & (table["Last 30 days"] <= table["Previous 30 days"] * 0.7)]
    return table.rename_axis("Product").reset_index()


def low_margin(sales):
    """Among the better half by revenue, those earning under 10% (estimate)."""
    totals = sales.groupby("product")[["total_amount", "profit"]].sum()
    totals = totals[(totals.total_amount > 0) & (totals.total_amount >= totals.total_amount.median())]
    totals["Margin %"] = (totals.profit / totals.total_amount * 100).round(1)
    table = totals[totals["Margin %"] < 10].sort_values("total_amount", ascending=False)
    return table.rename_axis("Product").reset_index().rename(columns={"total_amount": "Revenue", "profit": "Profit"})


def restock(items, demand):
    """Quantity to order: 30-day forecast plus minimum stock, less what is in stock."""
    expected = items.product_id.map(demand).fillna(0)
    table = pd.DataFrame({"Product": items.product_name, "Stock": items.stock_quantity,
                          "Forecast 30 days": expected.round(),
                          "Order": np.ceil(expected + items.minimum_stock - items.stock_quantity)})
    return table[table.Order > 0].sort_values("Order", ascending=False)


def business_insights(sales, items, demand):
    """{heading: table}. demand: expected units in the next 30 days, by product_id."""
    pairs = bought_together(sales)
    return {"Restock from forecast demand": restock(items, demand),
            "Frequently bought together": pairs.head(20),
            "Suggestions for customers": for_customers(sales, pairs),
            "Best sellers by customer type": by_group(sales),
            "Declining sales": declining(sales),
            "High sales, low profit": low_margin(sales)}