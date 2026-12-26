import streamlit as st

from dashboard.settings import settings_popup
from database.access_db import setup_access, get_user
from database.auth_db import get_company_details
from utils.access import can

from dashboard.pages.home_page import home_page
from dashboard.pages.products_page import products_page
from dashboard.pages.suppliers_page import suppliers_page
from dashboard.pages.purchases_page import purchase_page
from dashboard.pages.sales_page import sales_page
from dashboard.pages.reports_page import reports_page
from dashboard.pages.business_analytics_page import business_analytics_page
from dashboard.pages.employees_page import employees_page


# which function draws each page
PAGES = {
    "🏠 Home": home_page,
    "📦 Products": products_page,
    "🤝 Suppliers": suppliers_page,
    "🛒 Purchase": purchase_page,
    "💰 Sales": sales_page,
    "📊 Reports": reports_page,
    "🔍 Business Analytics": business_analytics_page,
    "👥 Employees": employees_page,
}


def logout():
    st.session_state.clear()     # also empties any unsaved bill
    st.session_state.logged_in = False
    st.session_state.user = None
    st.session_state.page = "login"


def dashboard_page():
    setup_access()
    fresh = get_user(st.session_state.user["user_id"])     # access changes apply at once
    if not fresh:
        logout()
        st.rerun()
    st.session_state.user.update(fresh)
    user = st.session_state.user
    company_id = user["company_id"]
    company = get_company_details(company_id) or {}

    st.sidebar.title(company.get("company_name") or "Smart Wholesale Manager")
    st.sidebar.divider()
    st.sidebar.write(f"Username: **{user['username']}**")
    st.sidebar.write(f"Role: **{user['role']}**")
    if st.sidebar.button("⚙️ Settings"):
        settings_popup(user)
    st.sidebar.divider()

    options = [name for name in PAGES if name != "👥 Employees" and can(name.split(" ", 1)[1])]
    if user["role"] == "Admin":
        options.append("👥 Employees")
    if not options:
        st.info("The owner has not given you access to any page yet.")
    elif st.session_state.get("menu") not in options:
        st.session_state.pop("menu", None)
    menu = st.sidebar.radio("Menu", options, key="menu", label_visibility="collapsed") if options else None

    st.sidebar.divider()
    st.sidebar.button("🚪 Logout", on_click=logout, use_container_width=True)

    if menu:
        PAGES[menu](company_id)