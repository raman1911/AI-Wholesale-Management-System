"""Who can open which page and do what. The owner (Admin) can do everything."""
import streamlit as st

PAGE_ACTIONS = {
    "Home": ["View"], "Warehouse": ["View", "Edit"], "Categories & Units": ["View", "Edit"],
    "Products": ["View", "Add", "Edit", "Delete"],
    "Suppliers": ["View", "Add", "Edit", "Delete"],
    "Purchase": ["View", "New order", "Receive goods", "Payments"],
    "Sales": ["View", "New sale", "Payments", "Cancel bill"],
    "Capital & Expenses": ["View", "Add", "Edit", "Delete"],
    "Customers": ["View", "Add", "Edit", "Delete"],
    "Reports": ["View"], "Business Analytics": ["View"],
    # account rights: only the owner can grant these
    "Company Settings": ["View"], "Deactivate Account": ["View"],
}

# used until the owner chooses access for an employee
ROLE_DEFAULTS = {
    "Manager": {p: PAGE_ACTIONS[p] for p in ("Home", "Warehouse", "Categories & Units", "Products", "Suppliers", "Reports", "Business Analytics")},
    "Sales Person": {"Home": ["View"], "Products": ["View"], "Sales": ["View", "New sale", "Payments"]},
    "Purchase Person": {"Home": ["View"], "Products": ["View"], "Suppliers": ["View"],
                        "Purchase": PAGE_ACTIONS["Purchase"]},
    "Store Keeper": {"Home": ["View"], "Warehouse": ["View"], "Products": ["View"]},
}


def can(page, action="View"):
    user = st.session_state["user"]
    if user["role"] == "Admin":
        return True
    allowed = user.get("permissions")
    if allowed is None:
        allowed = ROLE_DEFAULTS.get(user["role"], {})
    return action in allowed.get(page, [])