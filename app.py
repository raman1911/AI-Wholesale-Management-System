import logging
import streamlit as st

st.set_page_config(
    page_title="Smart Wholesale Manager",
    page_icon="📦",
    layout="wide",
)
st.secrets.load_if_toml_exists()

from authentication.login import (check_session, forgot_password_page, login_page, verify_email_page,)
from authentication.registration import registration_page
from dashboard.dashboard import dashboard_page
from database.core_db import DatabaseError, set_actor_provider
from database.migrations import pending

set_actor_provider(lambda: (st.session_state.get("user") or {}).get("user_id"))

DEFAULT_STATE = {"logged_in": False, "user": None, "page": "login", "schema_ok": False}
for key, value in DEFAULT_STATE.items():
    st.session_state.setdefault(key, value)

def check_database():
    if st.session_state.schema_ok:
        return
    try:
        waiting = pending()
    except Exception:
        logging.exception("Startup check failed")
        st.error("Cannot reach the system right now. Please try again later.")
        st.stop()
    if waiting:
        st.error("The system needs an update. Please contact the administrator.")
        st.stop()
    st.session_state.schema_ok = True

def go_to(page):
    st.session_state.page = page

def show_dashboard():
    check_session()
    # check_session may have ended the session without rerunning.
    if not (st.session_state.logged_in and st.session_state.user):
        st.rerun()

    with st.spinner("Loading your dashboard..."):
        dashboard_page()

def show_auth_pages():
    page = st.session_state.page
    if page == "registration":
        registration_page()
        st.divider()
        st.button("Already have an account? Log in", on_click=go_to, args=("login",))
    elif page == "forgot":
        forgot_password_page()
    elif page == "verify":
        verify_email_page()
    else:
        login_page()
        st.divider()
        st.button("Create new company", on_click=go_to, args=("registration",))

check_database()

screen = st.empty()

try:
    if st.session_state.logged_in and st.session_state.user:
        show_dashboard()
    else:
        st.session_state.logged_in = False
        with screen.container(), st.columns([1, 2, 1])[1].container(border=True):
            show_auth_pages()
except DatabaseError as error:
    st.error(str(error))