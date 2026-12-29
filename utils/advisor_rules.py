"""Simple, explainable business advice from the shop's own records."""
from collections import defaultdict
from datetime import date, timedelta
from math import ceil

DAYS = 30      # sales history used to measure how fast a product moves


def sold_recently(lines, today):
    since = str(today - timedelta(DAYS - 1))
    units = defaultdict(int)
    for x in lines:
        if str(x["sale_date"])[:10] >= since:
            units[x["product_id"]] += x["quantity"]
    return units


def restock_plan(products, units, on_order, cover):
    """What to buy so stock lasts `cover` days and stays above the minimum."""
    plan = []
    for p in products:
        daily = units.get(p["product_id"], 0) / DAYS
        stock, minimum = p["stock_quantity"], p["minimum_stock"] or 0
        need = ceil(daily * cover + minimum - stock - on_order.get(p["product_id"], 0))
        if need > 0:
            plan.append({"product": p, "daily": daily, "days_left": stock / daily if daily else None, "need": need})
    return sorted(plan, key=lambda r: (r["days_left"] is None, r["days_left"] or 0))


def credit_risk(bills, today):
    """Customers who owe money, the riskiest first."""
    owed = {}
    for b in bills:
        if b["left"] <= 0:
            continue
        row = owed.setdefault((b["customer_name"], b["customer_phone"]), {"pending": 0, "days": 0})
        row["pending"] += b["left"]
        row["days"] = max(row["days"], (today - date.fromisoformat(str(b["sale_date"])[:10])).days)
    result = []
    for (name, phone), row in owed.items():
        level = ("High" if row["days"] > 30 or row["pending"] >= 10000 else
                 "Medium" if row["days"] > 7 or row["pending"] >= 3000 else "Low")
        result.append({"name": name, "phone": phone, "level": level, **row})
    return sorted(result, key=lambda r: ({"High": 0, "Medium": 1, "Low": 2}[r["level"]], -r["pending"]))


def health_score(products, units, bills):
    """Score out of 100 and the four parts that make it."""
    stocked = [p for p in products if p["stock_quantity"] > 0]
    available = sum(p["stock_quantity"] > (p["minimum_stock"] or 0) for p in products) / max(len(products), 1)
    moving = sum(p["product_id"] in units for p in stocked) / len(stocked) if stocked else 0
    total = sum(b["total"] for b in bills)
    collected = 1 - sum(max(b["left"], 0) for b in bills) / total if total else 0
    cost = sum(float(p["purchase_price"] or 0) * units.get(p["product_id"], 0) for p in products)
    revenue = sum(float(p["selling_price"] or 0) * units.get(p["product_id"], 0) for p in products)
    margin = min(max((revenue - cost) / revenue / 0.15, 0), 1) if revenue else 0
    parts = {"Stock availability": round(available * 30), "Money collected": round(collected * 30),
             "Stock that sells": round(moving * 25), "Profit margin": round(margin * 15)}
    return sum(parts.values()), parts