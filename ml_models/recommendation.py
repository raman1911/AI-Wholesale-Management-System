"""Product suggestions from the shop's own sales.

Rule-based: counting and thresholds (including Apriori), not a trained model. The only trained
input is the demand forecast that the restock rule receives.
"""
from collections import Counter
from itertools import combinations

import numpy as np
import pandas as pd

MIN_BILLS = 3     # a product group must appear on this many bills


def frequent_sets(baskets, size=3):
    """Apriori: {product set: bills containing it}. A set is counted only if all its subsets are frequent."""
    counts = Counter(frozenset([p]) for basket in baskets for p in basket)
    level = {s: n for s, n in counts.items() if n >= MIN_BILLS}
    found = dict(level)
    for k in range(2, size + 1):
        items = set().union(*level) if level else set()
        counts = Counter()
        for basket in baskets:
            for group in combinations(sorted(items & basket), k):
                if all(frozenset(part) in level for part in combinations(group, k - 1)):
                    counts[frozenset(group)] += 1
        level = {s: n for s, n in counts.items() if n >= MIN_BILLS}
        found.update(level)
    return found


def bought_together(sales):
    """Association rules: bills with the "Bought" products often also have "Also suggest"."""
    lines = sales.dropna(subset=["bill_number", "product"])
    baskets = [set(items) for items in lines.groupby("bill_number")["product"].unique()]
    found = frequent_sets(baskets)
    rows = []
    for group, n in found.items():
        for product in group if len(group) > 1 else []:
            have = group - {product}
            rows.append({"Bought": " + ".join(sorted(have)), "Also suggest": product, "Bills": n,
                         "Confidence %": round(n / found[have] * 100),
                         "Lift": round(n * len(baskets) / (found[have] * found[frozenset([product])]), 2)})
    table = pd.DataFrame(rows, columns=["Bought", "Also suggest", "Bills", "Confidence %", "Lift"])
    # lift above 1: bought together more often than by chance
    return table[table.Lift > 1].sort_values(["Confidence %", "Bills"], ascending=False)


def for_customers(sales, pairs):
    """One new product for each known customer, based on what they already buy."""
    rows = []
    for customer, lines in sales[sales.customer != "Walk-in"].groupby("customer"):
        have = set(lines["product"].dropna())
        matches = pairs.Bought.map(lambda b: set(b.split(" + ")) <= have).astype(bool)
        new = pairs[matches & ~pairs["Also suggest"].isin(have)]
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


def restock(items, demand, on_order=None):
    """Quantity to order: 30-day forecast plus minimum stock, less stock in hand and on order."""
    expected = items.product_id.map(demand).fillna(0)
    coming = items.product_id.map(on_order or {}).fillna(0).astype(float)
    table = pd.DataFrame({"Product": items.product_name, "Stock": items.stock_quantity, "On order": coming,
                          "Forecast 30 days": expected.round(),
                          "Order": np.ceil(expected + items.minimum_stock - items.stock_quantity - coming)})
    return table[table.Order > 0].sort_values("Order", ascending=False)


def business_insights(sales, items, demand, on_order=None):
    """{heading: table}. demand: expected units in the next 30 days, by product_id."""
    pairs = bought_together(sales)
    return {"Restock from forecast demand": restock(items, demand, on_order),
            "Frequently bought together": pairs.head(20),
            "Suggestions for customers": for_customers(sales, pairs),
            "Best sellers by customer type": by_group(sales),
            "Declining sales": declining(sales),
            "High sales, low profit": low_margin(sales)}