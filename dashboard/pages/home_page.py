from datetime import date

import streamlit as st

from database.auth_db import get_company_details
from database.purchase_orders_db import get_orders, create_purchase_tables
from database.extras_db import create_extra_tables
from database.sale_bills_db import create_sale_tables
from utils.access import can
from utils.report import build_report


def go(page):
    st.session_state["menu"] = page


def home_page(company_id):
    user = st.session_state.user
    create_sale_tables(), create_purchase_tables(), create_extra_tables()
    company = get_company_details(company_id) or {}
    st.title(f"Welcome, {user['username']} 👋")
    st.caption(f"{company.get('company_name', '')}  •  {user['role']}  •  {date.today():%A, %d %B %Y}")

    # quick actions, only what this person may do
    actions = [(text, page) for text, page, allowed in (
        ("💰 New Sale", "💰 Sales", can("Sales", "New sale")),
        ("🛒 New Purchase", "🛒 Purchase", can("Purchase", "New order")),
        ("📦 Products", "📦 Products", can("Products")),
        ("🤝 Suppliers", "🤝 Suppliers", can("Suppliers")),
        ("📊 Reports", "📊 Reports", can("Reports"))) if allowed]
    if actions:
        for column, (text, page) in zip(st.columns(len(actions)), actions):
            column.button(text, on_click=go, args=(page,), use_container_width=True)

    today = build_report(company_id, "Daily", date.today())
    cards = []
    if can("Sales"):
        cards += [("Today's sales", f"₹{today['now']['Sales']:,.0f}"), ("Bills today", today["now"]["Bills"]),
                  ("To collect", f"₹{today['to_collect']:,.0f}")]
    if can("Purchase"):
        waiting = [o for o in get_orders(company_id) if o["status"] == "Waiting"]
        cards += [("To pay suppliers", f"₹{today['to_pay']:,.0f}"), ("Orders waiting", len(waiting))]
    if can("Reports"):
        cards += [("Today's profit (est.)", f"₹{today['now']['Gross profit']:,.0f}"),
                  ("Stock value", f"₹{today['stock_value']:,.0f}")]
    if can("Products"):
        cards.append(("Low / out of stock", len(today["low"])))

    for start in range(0, len(cards), 4):
        for column, (title, value) in zip(st.columns(4), cards[start:start + 4]):
            with column.container(border=True):
                st.metric(title, value)

    col1, col2 = st.columns([3, 2])
    if can("Sales") or can("Reports"):
        with col1:
            st.subheader("Sales in the last 7 days")
            if today["trend"]:
                st.bar_chart([{"Date": k, "Sales": v} for k, v in today["trend"]], x="Date", y="Sales")
            else:
                st.caption("No sales in the last 7 days.")
    if can("Products"):
        with col2:
            st.subheader("Needs attention")
            if not today["low"]:
                st.success("All products have enough stock.")
            else:
                st.dataframe([{"Sr No": n, "Product": p["product_name"], "Stock": p["stock_quantity"],
                               "Minimum": p["minimum_stock"]}
                              for n, p in enumerate(today["low"][:10], start=1)], hide_index=True)