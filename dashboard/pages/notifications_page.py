"""Notifications Page."""
import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database import notifications_db as db
from utils.dashboard_charts import header, kpi_cards


def notifications_page(company_id):
    header(company_id, "Notifications", "Stock, payment, order, return and expiry alerts.")
    user = st.session_state["user"]
    me, admin = user["user_id"], user["role"] == "Admin"
    categories = db.CATEGORIES + (db.ADMIN_CATEGORIES if admin else [])
    hidden, read = db.hidden_categories(company_id, me), db.read_keys(company_id, me)
    table = pd.DataFrame(db.alerts(company_id, admin), columns=["key", "Category", "Priority", "Message", "Date"])
    table = table[~table.Category.isin(hidden)]
    table["Status"] = ["Read" if k in read else "Unread" for k in table["key"]]
    unread = table[table.Status == "Unread"]
    kpi_cards([("Alerts", len(table)), ("Unread", len(unread)),
               ("Critical", int((unread.Priority == "Critical").sum()))])

    a, b, c = st.columns(3)
    category = a.selectbox("Category", ["All", *categories])
    priority = b.selectbox("Priority", ["All", "Critical", "Warning", "Info"])
    status = c.selectbox("Status", ["All", "Unread", "Read"])
    for column, choice in (("Category", category), ("Priority", priority), ("Status", status)):
        if choice != "All":
            table = table[table[column] == choice]
    order = table.Priority.map({"Critical": 0, "Warning": 1, "Info": 2})
    table = table.loc[order.sort_values(kind="stable").index]

    if table.empty:
        st.info("No notifications match these filters.")
    else:
        order, _, token = list_controls(table.drop(columns="key"), "alerts", "notifications", "Notifications",
                                        search=True)
        page = table.iloc[order]
        picked = st.dataframe(page.drop(columns="key"), hide_index=True, width="stretch",
                              on_select="rerun", selection_mode="multi-row", key=f"alert_rows_{token}")
        keys = page["key"].iloc[[i for i in picked.selection.rows if i < len(page)]].tolist()
        x, y, z = st.columns(3)
        if x.button("Mark selected as read", disabled=not keys):
            db.mark(company_id, me, keys)
            st.rerun()
        if y.button("Mark selected as unread", disabled=not keys):
            db.mark(company_id, me, keys, read=False)
            st.rerun()
        if z.button("Mark all filtered as read"):
            db.mark(company_id, me, table["key"].tolist())
            st.rerun()

    with st.expander("Notification preferences"):
        wanted = st.multiselect("Show these categories", categories,
                                [n for n in categories if n not in hidden])
        if st.button("Save preferences"):
            db.save_hidden(company_id, me, [n for n in categories if n not in wanted])
            st.rerun()