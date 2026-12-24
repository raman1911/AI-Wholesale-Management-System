import time

import streamlit as st
from database.auth_db import login_user


def login_page():
    left, middle, right = st.columns([1, 2, 1])

    with middle:
        st.subheader("🔐 Login")

        if "registered_message" in st.session_state:
            st.success(st.session_state.pop("registered_message"))

        st.caption("Owners and employees log in here.")

        with st.form("login_form"):
            username = st.text_input("Username").strip()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)

        if submitted:
            wait = int(st.session_state.get("locked_until", 0) - time.time())

            if wait > 0:
                st.error(f"Too many attempts. Try again in {wait} seconds.")
            elif not username:
                st.warning("Please enter username.")
            elif not password:
                st.warning("Please enter password.")
            else:
                check_login(username, password)


def check_login(username, password):
    user = login_user(username, password)

    if user:
        st.session_state.failed_logins = 0
        st.session_state.logged_in = True
        st.session_state.user = user
        st.rerun()

    failed = st.session_state.get("failed_logins", 0) + 1
    st.session_state.failed_logins = failed

    if failed >= 5:
        st.session_state.locked_until = time.time() + 60
        st.session_state.failed_logins = 0
        st.error("Too many attempts. Try again in 60 seconds.")
    else:
        st.error(f"Invalid username or password. {5 - failed} attempts left.")