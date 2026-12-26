"""Who can open which page and do what. The owner (Admin) can do everything."""
import streamlit as st

PAGE_ACTIONS = {
    "Home": ["View"], "Products": ["View", "Add", "Edit", "Delete"],
    "Suppliers": ["View", "Add", "Edit", "Delete"],
    "Purchase": ["View", "New order", "Receive goods", "Payments"],
    "Sales": ["View", "New sale", "Payments"],
    "Reports": ["View"], "Business Analytics": ["View"],
}

# used until the owner chooses access for an employee
ROLE_DEFAULTS = {
    "Manager": {p: PAGE_ACTIONS[p] for p in ("Home", "Products", "Suppliers", "Reports", "Business Analytics")},
    "Sales Person": {"Home": ["View"], "Products": ["View"], "Sales": PAGE_ACTIONS["Sales"]},
    "Purchase Person": {"Home": ["View"], "Products": ["View"], "Suppliers": ["View"],
                        "Purchase": PAGE_ACTIONS["Purchase"]},
    "Store Keeper": {"Home": ["View"], "Products": ["View"]},
}


def can(page, action="View"):
    user = st.session_state["user"]
    if user["role"] == "Admin":
        return True
    allowed = user.get("permissions")
    if allowed is None:
        allowed = ROLE_DEFAULTS.get(user["role"], {})
    return action in allowed.get(page, [])