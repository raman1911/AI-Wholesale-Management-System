import logging
import time

import streamlit as st
from dashboard.settings import company_popup, login_popup, password_popup
from database.users_db import get_user
from database.users_db import get_company_details
from database.users_db import add_history
from database.hr_db import leave_news
from database.core_db import DatabaseError
from utils.ui import can
from utils.ui import show_timed_success
from dashboard.pages.home_page import home_page
from dashboard.pages.products_page import products_page
from dashboard.pages.suppliers_page import suppliers_page
from dashboard.pages.purchases_page import purchase_page
from dashboard.pages.sales_page import sales_page
from dashboard.pages.capital_page import capital_page
from dashboard.pages.reports_page import reports_page
from dashboard.pages.business_analytics_page import business_analytics_page
from dashboard.pages.employees_page import employees_page
from dashboard.pages.expenses_page import expenses_page
from dashboard.settings import history_popup, deactivate_popup, backup_popup, import_popup
from dashboard.pages.customers_page import customers_page
from dashboard.pages.cash_bank_page import cash_bank_page
from dashboard.pages.warehouse_page import warehouse_page
from dashboard.pages.product_setup_page import product_setup_page
from dashboard.pages.gst_page import gst_page
from dashboard.pages.login_history_page import login_history_page
from dashboard.pages.notifications_page import notifications_page
from dashboard.pages.hr_page import my_hr_page

PAGES = {
    "🏠 Home": home_page,
    "📦 Products": products_page,
    "🤝 Suppliers": suppliers_page,
    "🛒 Purchase": purchase_page,
    "💰 Sales": sales_page,
    "💼 Capital & Expenses": capital_page,
    "📊 Reports": reports_page,
    "🔍 Business Analytics": business_analytics_page,
    "👥 Employees": employees_page,
    "💸 Expenses": expenses_page,
    "👤 Customers": customers_page,
    "🏦 Cash & Bank": cash_bank_page,
    "🏬 Warehouse": warehouse_page,
    "🗂️ Product Setup": product_setup_page,
    "🧾 GST & Tax": gst_page,
    "🔔 Notifications": notifications_page,
    "🕘 Login History": login_history_page,
    "🗓️ My Attendance": my_hr_page,
}

def logout():
    user = st.session_state.get("user")
    if user:
        try:
            add_history(user["company_id"], user["user_id"], user["username"], "Logout",
                        user.get("session_id"))
        except DatabaseError:
            logging.exception("Could not record the logout")
        st.session_state.clear()     
        st.session_state.logged_in = False
        st.session_state.user = None
        st.session_state.page = "login"
    
MENU_GROUPS = [
    ("OVERVIEW", ["🏠 Home"]),
    ("INVENTORY MANAGEMENT", ["📦 Products", "🏬 Warehouse", "🗂️ Product Setup"]),
    ("SALES & PURCHASES", ["💰 Sales", "🛒 Purchase"]),
    ("PARTY MANAGEMENT", ["👤 Customers", "🤝 Suppliers"]),
    ("FINANCE & ACCOUNTS", ["🏦 Cash & Bank", "💼 Capital & Expenses", "💸 Expenses", "🧾 GST & Tax"]),
    ("INSIGHTS & REPORTS", ["🔍 Business Analytics", "📊 Reports"]),
    ("MY WORK", ["🗓️ My Attendance"]),
    ("ADMINISTRATION", ["👥 Employees", "🔔 Notifications", "🕘 Login History"]),
]

LABELS = {"🏠 Home": "🏠 Home", "🏬 Warehouse": "🏬 Warehouses", "🛒 Purchase": "🛒 Purchases",
          "💼 Capital & Expenses": "💼 Capital", "🔍 Business Analytics": "🔍 Business Analysis"}

def open_page(name):
    st.session_state["menu"] = name

def account_menu(user):
    st.sidebar.divider()
    with st.sidebar.expander("ACCOUNT & SETTINGS"):      # closed until clicked
        if can("Company Settings") and st.button("🏢 Company Settings", width="stretch"):
            company_popup(user)
        if st.button("🔐 Login Settings", width="stretch"):
            login_popup(user)
        if user["role"] == "Admin":      # a backup holds the whole company, so only the owner
            if st.button("💾 Create Backup", width="stretch"):
                st.session_state.pop("backup_file", None)
                backup_popup(user)
            if st.button("📥 Import Backup", width="stretch"):
                import_popup(user)
        st.button("🚪 Logout", on_click=logout, width="stretch")
        if can("Deactivate Account") and st.button("⛔ Deactivate Account", width="stretch"):
            deactivate_popup(user)
    if st.session_state.pop("open_password", False):
        password_popup(user)

def sidebar_menu(options, user):
    current = st.session_state.get("menu") or (options[0] if options else None)
    st.session_state["menu"] = current
    actions = {"🕘 Login History": lambda: history_popup(user)}
    for heading, names in MENU_GROUPS:
        names = [n for n in names if n in options or n in actions]
        if not names:
            continue
        st.sidebar.caption(heading)
        for name in names:
            label = LABELS.get(name, name)
            if name in options:
                st.sidebar.button(label, key=f"nav_{name}", on_click=open_page, args=(name,), width="stretch",
                                  type="primary" if name == current else "tertiary")
            elif st.sidebar.button(label, key=f"act_{name}", width="stretch", type="tertiary"):
                actions[name]()
    account_menu(user)
    return current

def dashboard_page():
    try:
        fresh = get_user(st.session_state.user["user_id"])    
    except DatabaseError as error:     
        st.error(str(error))
        st.stop()
    if not fresh or fresh["is_active"] == 0 or not fresh["username"]:
        logout()
        st.rerun()
    st.session_state.user.update(fresh)
    user = st.session_state.user
    company_id = user["company_id"]
    try:
        company = get_company_details(company_id) or {}
    except DatabaseError as error:
        st.error(str(error))
        st.stop()

    st.sidebar.title(company.get("company_name") or "Smart Wholesale Manager")
    st.sidebar.divider()

    st.sidebar.write(f"Username: **{user['username']}**")
    designation = (company.get("designation") or "Owner") if user["role"] == "Admin" else user["role"]
    st.sidebar.write(f"Designation: **{designation}**")
    show_timed_success(st, "settings")
    st.sidebar.divider()

    options = [name for name in PAGES if name not in ("👥 Employees", "🕘 Login History", "🗓️ My Attendance") and can("Capital & Expenses" if name == "💸 Expenses" else name.split(" ", 1)[1])]
    if user["role"] == "Admin":
        options += ["👥 Employees", "🕘 Login History"]
    else:     # every employee can see their own attendance, leave and salary
        options += ["🗓️ My Attendance"]
    if not options:
        st.info("The owner has not given you access to any page yet.")
    elif st.session_state.get("menu") not in options:
        st.session_state.pop("menu", None)
    if user["role"] != "Admin":
        tell_leave_decisions(company_id, user["user_id"])
    menu = sidebar_menu(options, user)

    if menu:
        show_page(menu, company_id)

def tell_leave_decisions(company_id, user_id):
    """A pop-up message, once per login, for each leave that was approved or rejected."""
    told = st.session_state.setdefault("told_leaves", set())
    try:
        for news in leave_news(company_id, user_id):
            if news["key"] not in told:
                told.add(news["key"])
                st.toast(f"{news['message']} See My Attendance.", icon="🔔", duration="long")
    except DatabaseError:
        logging.exception("Could not read leave decisions")

def show_page(menu, company_id):
    """Keeps the page in one slot, and clears that slot first when the page changes."""
    slot = st.empty()
    changed = st.session_state.get("shown_page") != menu
    st.session_state["shown_page"] = menu
    if changed:
        with st.spinner("Opening page..."):
            time.sleep(0.15)     # lets the browser drop the old page before the new one is sent
    with slot.container():
        try:
            PAGES[menu](company_id)
        except DatabaseError as error:
            logging.exception("Database error on page %s", menu)
            st.error(f"We could not load or save your data. {error}", icon="⚠️")
            st.info("Check your internet connection, then try again.")
            st.button("🔄 Try again", key="retry_page")
        except Exception:
            logging.exception("Unexpected error on page %s", menu)
            st.error("Something went wrong on this page. Please try again.", icon="⚠️")
            st.info("If it happens again, restart the app and note what you clicked.")
            st.button("🔄 Try again", key="retry_page")