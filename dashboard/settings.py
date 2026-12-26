import streamlit as st

from database.access_db import (PROFILE, COMPANY, get_user, update_profile, check_password,
                                set_password, update_company, add_log)
from database.auth_db import get_company_details


@st.dialog("Settings", width="large")
def settings_popup(user):
    owner = user["role"] == "Admin"
    tab1, tab2 = st.tabs(["Company" if owner else "My details", "Change password"])

    with tab1:
        fields = COMPANY if owner else PROFILE
        old = (get_company_details(user["company_id"]) if owner else get_user(user["user_id"])) or {}
        columns = st.columns(2)
        data = {f: columns[n % 2].text_input(f.replace("_", " ").title(), old.get(f) or "", key=f"set_{f}").strip()
                for n, f in enumerate(fields)}
        secret = st.text_input("Your password (to confirm)", type="password", key="set_confirm") if owner else ""
        if st.button("Save details", type="primary", use_container_width=True):
            if not data["phone"].isdigit() or len(data["phone"]) != 10:
                st.warning("Phone must be 10 digits.")
            elif owner and not (data["company_name"] and data["owner_name"] and data["address"]):
                st.warning("Company name, owner name and address are required.")
            elif owner and not check_password(user["user_id"], secret):
                st.error("Wrong password.")
            elif owner and update_company(user["company_id"], data):
                st.rerun()
            elif not owner and update_profile(user["user_id"], data):
                add_log(user["company_id"], user["user_id"], user["username"], "Updated own details")
                st.rerun()
            else:
                st.error("Could not save.")

    with tab2:
        current = st.text_input("Current password", type="password", key="pw_old")
        new = st.text_input("New password (at least 6 characters)", type="password", key="pw_new")
        again = st.text_input("Confirm new password", type="password", key="pw_again")
        if st.button("Change password", type="primary", use_container_width=True):
            if not check_password(user["user_id"], current):
                st.error("Current password is wrong.")
            elif len(new) < 6 or new != again:
                st.warning("New passwords must match and have at least 6 characters.")
            elif set_password(user["user_id"], new):
                if not owner:
                    add_log(user["company_id"], user["user_id"], user["username"], "Changed own password")
                st.success("Password changed.")