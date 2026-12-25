import streamlit as st

from dashboard.pages.home_page import home_page
from dashboard.pages.products_page import products_page
from dashboard.pages.dealers_page import dealers_page
from dashboard.pages.purchases_page import purchase_page
from dashboard.pages.sales_page import sales_page
from dashboard.pages.reports_page import reports_page
from dashboard.pages.business_analytics_page import business_analytics_page
from dashboard.pages.employees_page import employees_page


# which pages each role can open
ACCESS = {
    "Admin": ["🏠 Home", "📦 Products", "🤝 Supplier", "🛒 Purchase", "💰 Sales",
              "🔍 Business Analytics", "📊 Reports", "👥 Employees"],
    "Manager": ["🏠 Home", "📦 Products", "🤝 Supplier",
                "🔍 Business Analytics", "📊 Reports"],
    "Sales Person": ["🏠 Home", "📦 Products", "💰 Sales"],
    "Purchase Person": ["🏠 Home", "📦 Products", "🤝 Supplier", "🛒 Purchase"],
}

# which function draws each page
PAGES = {
    "🏠 Home": home_page,
    "📦 Products": products_page,
    "🤝 Supplier": dealers_page,
    "🛒 Purchase": purchase_page,
    "💰 Sales": sales_page,
    "🔍 Business Analytics": business_analytics_page,
    "📊 Reports": reports_page,
    "👥 Employees": employees_page,
}


def dashboard_page():
    user = st.session_state.user
    company_id = user["company_id"]

    st.sidebar.title("📦 Smart Wholesale Manager")
    st.sidebar.divider()

    st.sidebar.subheader("👤 User Profile")
    st.sidebar.write(f"Username: **{user['username']}**")
    st.sidebar.write(f"Role: **{user['role']}**")
    st.sidebar.divider()

    st.sidebar.subheader("🚀 Navigation")
    options = ACCESS.get(user["role"], ["🏠 Home"]) + ["🚪 Logout"]
    menu = st.sidebar.radio("Select Option", options)

    if menu == "🚪 Logout":
        st.session_state.clear()     # also empties any unsaved bill
        st.session_state.logged_in = False
        st.session_state.user = None
        st.session_state.page = "login"
        st.rerun()

    PAGES[menu](company_id)