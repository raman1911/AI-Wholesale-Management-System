from datetime import date
from urllib.parse import quote

import streamlit as st

from database import get_products
from database.auth_db import get_company_details
from database.extras_db import create_extra_tables, company_prices
from database.purchase_orders_db import create_purchase_tables, create_order, get_orders, get_order_items
from database.report_db import get_sale_lines
from database.sale_bills_db import create_sale_tables, get_sale_bills
from database.suppliers_db import get_suppliers
from utils.access import can
from utils.advisor_rules import sold_recently, restock_plan, credit_risk, health_score
from utils.suppliers import sellers, label


def best_supplier(company_id, product, suppliers):
    """(supplier, price): the lowest of each supplier's latest price."""
    latest = {}
    for h in company_prices(company_id, product["product_id"]):      # newest first
        latest.setdefault(h["company_name"], float(h["purchase_price"]))
    choices = [(s, latest.get(s["company_name"], float(product["purchase_price"] or 0)))
               for s in sellers(product, suppliers)]
    return min(choices, key=lambda c: c[1]) if choices else (None, float(product["purchase_price"] or 0))


def smart_advisor(company_id):
    create_sale_tables(), create_purchase_tables(), create_extra_tables()
    today = date.today()
    products = get_products(company_id)
    units = sold_recently(get_sale_lines(company_id), today)
    bills = get_sale_bills(company_id)

    score, parts = health_score(products, units, bills)
    st.subheader(f"Business health score: {score}/100")
    st.progress(score / 100)
    for column, (name, value), full in zip(st.columns(4), parts.items(), (30, 30, 25, 15)):
        column.metric(name, f"{value}/{full}")

    # 1. restock plan that becomes order slips
    st.markdown("### 📦 Smart restock plan")
    cover = st.slider("Keep stock for how many days?", 7, 60, 14)
    on_order = {}
    for o in get_orders(company_id):
        if o["status"] == "Waiting":
            for i in get_order_items(company_id, o["order_id"]):
                on_order[i["product_id"]] = on_order.get(i["product_id"], 0) + i["quantity"]

    suppliers = get_suppliers(company_id)
    orders, table, cost = {}, [], 0
    for n, row in enumerate(restock_plan(products, units, on_order, cover), start=1):
        p = row["product"]
        supplier, price = best_supplier(company_id, p, suppliers)
        cost += price * row["need"]
        table.append({"Sr No": n, "Product": label(p), "Stock": p["stock_quantity"],
                      "Sold per day": round(row["daily"], 1),
                      "Days left": "-" if row["days_left"] is None else str(int(row["days_left"])),
                      "Order": row["need"], "Best supplier": supplier["company_name"] if supplier else "None",
                      "Cost (₹)": round(price * row["need"], 2)})
        if supplier:
            orders.setdefault(supplier["supplier_id"], []).append(
                {"product_id": p["product_id"], "product_name": label(p), "unit": p["unit"], "quantity": row["need"]})

    if not table:
        st.success("No restock needed. Waiting orders are already counted.")
    else:
        st.dataframe(table, hide_index=True)
        st.write(f"**Estimated cost: ₹{cost:,.2f}**")
        if can("Purchase", "New order") and st.button(f"⚡ Create {len(orders)} order slip(s)", type="primary"):
            made = sum(bool(create_order(company_id, supplier_id, today, items))
                       for supplier_id, items in orders.items())
            st.session_state["advisor_message"] = f"{made} order slip(s) created. See Purchase → Order History."
            st.rerun()
    message = st.session_state.pop("advisor_message", None)
    if message:
        st.success(message)

    # 2. who owes money
    st.markdown("### 💳 Credit risk")
    risks = credit_risk(bills, today)
    if not risks:
        st.success("No customer payment is pending.")
    shop = (get_company_details(company_id) or {}).get("company_name", "")
    for n, r in enumerate(risks[:10]):
        col1, col2 = st.columns([4, 1])
        mark = {"High": "🔴", "Medium": "🟡", "Low": "🟢"}[r["level"]]
        col1.write(f"{mark} **{r['name']}**: ₹{r['pending']:,.2f}, oldest bill {r['days']} day(s), {r['level']} risk")
        text = f"Hello {r['name']}, a payment of Rs. {r['pending']:,.2f} is pending with {shop}. Thank you."
        if r["phone"]:
            col2.link_button("📲 Remind", f"https://wa.me/91{r['phone']}?text={quote(text)}")

    # 3. money lying in stock
    st.markdown("### 🧊 Money stuck in stock")
    idle = sorted(((float(p["purchase_price"] or 0) * p["stock_quantity"], p) for p in products
                   if p["stock_quantity"] > 0 and p["product_id"] not in units), key=lambda x: -x[0])
    st.write(f"₹{sum(v for v, _ in idle):,.2f} is in {len(idle)} product(s) with no sale in 30 days.")
    if idle:
        st.dataframe([{"Sr No": n, "Product": label(p), "Stock": p["stock_quantity"], "Value (₹)": round(v, 2)}
                      for n, (v, p) in enumerate(idle[:10], start=1)], hide_index=True)
    st.caption("Based on the last 30 days of sales. These are estimates to support your decision.")