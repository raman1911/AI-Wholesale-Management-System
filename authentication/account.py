"""Sidebar buttons for login history and company account status."""
import json

import streamlit as st

from authentication.session import end_session
from database.access_db import add_log, check_password
from database.auth_db import set_employee_status
from database.security_db import add_history, get_history, set_company_active
from database.utils_db import DatabaseError
from utils.access import can


@st.dialog("Login History", width="large")
def history_popup(user):
    try:
        rows = get_history(user["company_id"], None if user["role"] == "Admin" else user["user_id"])
    except DatabaseError as error:
        st.error(str(error))
        return
    if not rows:
        st.info("No login history yet.")
        return
    st.dataframe([{"Date and time": str(r["created_at"]), "Username": r["username"], "Event": r["event"]}
                  for r in rows], hide_index=True, use_container_width=True)


@st.dialog("Deactivate Account")
def deactivate_popup(user):
    if not can("Deactivate Account"):
        st.error("You are not allowed to deactivate an account.")
        return
    owner = user["role"] == "Admin"     # only the owner can deactivate the company
    if owner:
        st.warning("This deactivates the whole company. You and all employees are logged out. "
                   "No company or financial records are deleted. Only you can reactivate it, by logging in again.")
    else:
        st.warning("This disables only your own account and logs you out. No records are deleted. "
                   "Only the owner can enable it again.")
    reason = st.text_input("Reason", max_chars=200, key="deactivate_reason").strip()
    password = st.text_input("Your password", type="password", key="deactivate_password")
    agreed = st.checkbox("I understand what will happen", key="deactivate_agreed")
    label = "Deactivate company" if owner else "Deactivate my account"
    if not st.button(label, type="primary", width="stretch", disabled=not (agreed and reason and password)):
        return
    try:
        if not check_password(user["user_id"], password):
            st.error("Password is wrong.")
            return
        if owner:
            set_company_active(user["company_id"], False)
        elif not set_employee_status(user["company_id"], user["user_id"], False):
            st.error("Could not deactivate the account.")
            return
    except DatabaseError as error:
        st.error(str(error))
        return
    event = "Company deactivated" if owner else "Account deactivated"
    add_history(user["company_id"], user["user_id"], user["username"], event)
    add_log(user["company_id"], user["user_id"], user["username"],
            json.dumps([[event, "Active", f"Inactive: {reason}"]]))
    end_session("The company account is now deactivated." if owner else "Your account is now deactivated.")