import streamlit as st
st.secrets.load_if_toml_exists()
from authentication.login import login_page
from authentication.registration import registration_page
from authentication.recovery import forgot_password_page, verify_email_page
from authentication.session import check_session
from dashboard.dashboard import dashboard_page
from database.migrations import pending
from database.utils_db import DatabaseError, set_actor_provider

st.set_page_config(
    page_title="Smart Wholesale Manager",
    page_icon="📦",
    layout="wide"
)
set_actor_provider(lambda: (st.session_state.get("user") or {}).get("user_id"))

try:
    waiting = pending()     # only reads; the app never changes the database structure
except Exception as error:
    print("Startup Error:", error)
    st.error("Cannot reach the database right now. Please try again later.")
    st.stop()
if waiting:
    st.error("The database needs an update. Stop the app and run:  python manage.py migrate")
    st.stop()

DEFAULT_STATE = {"logged_in": False, "user": None, "page": "login"}
for key, value in DEFAULT_STATE.items():
    st.session_state.setdefault(key, value)

# one fixed slot for the login screens, so they can be cleared before the dashboard loads
screen = st.empty()

if st.session_state.logged_in and st.session_state.user:
    screen.empty()          # removes the faded copy of the login page
    check_session()
    try:
        with st.spinner("Loading your dashboard..."):
            dashboard_page()
    except DatabaseError as error:
        st.error(str(error))
else:
    st.session_state.logged_in = False  

    # centred card for login, registration and recovery
    with screen.container(), st.columns([1, 2, 1])[1].container(border=True):
        if st.session_state.page == "registration":
            registration_page()
            st.divider()
            if st.button("Already have account? Login"):
                st.session_state.page = "login"
                st.rerun()
        elif st.session_state.page == "forgot":
            forgot_password_page()
        elif st.session_state.page == "verify":
            verify_email_page()
        else:
            login_page()
            st.divider()
            if st.button("Create New Company"):
                st.session_state.page = "registration"
                st.rerun()