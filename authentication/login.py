import streamlit as st

from authentication.session import start_session
from database.auth_db import CompanyInactive, login_user
from database.security_db import add_history, set_company_active
from database.utils_db import DatabaseError
from utils.mailer import email_ready


def wait_text(seconds):
    return f"{seconds} seconds" if seconds <= 60 else f"{(seconds + 59) // 60} minutes"


def login_page():
    left, middle, right = st.columns([1, 2, 1])
    with middle:
        st.subheader("🔐 Login")

        if "session_message" in st.session_state:
            st.warning(st.session_state.pop("session_message"))
        if "registered_message" in st.session_state:
            st.success(st.session_state.pop("registered_message"))

        with st.form("login_form"):
            username = st.text_input("Username or login email", max_chars=100).strip()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)

        if submitted:
            st.session_state.pop("reactivate", None)
            if not username:
                st.warning("Please enter your username or login email.")
            elif not password:
                st.warning("Please enter your password.")
            else:
                check_login(username, password)

        if "reactivate" in st.session_state:
            reactivate_box()

        if st.button("Forgot password?"):
            st.session_state.page = "forgot"
            st.rerun()


def check_login(username, password):
    try:
        with st.spinner("Signing in..."):
            user, attempts_left, wait = login_user(username, password)
    except CompanyInactive as error:
        if error.owner:
            st.session_state.reactivate = error.owner
        else:
            st.error(str(error))
        return
    except PermissionError as error:
        st.error(str(error))
        return
    except ConnectionError:
        st.error("Cannot reach the database right now. Please try again later.")
        return

    if user:
        sign_in(user)
    elif wait > 0:
        st.error(f"Too many attempts. Try again in {wait_text(wait)}.")
    else:
        word = "attempt" if attempts_left == 1 else "attempts"
        st.error(f"Invalid username or password. {attempts_left} {word} left.")


def sign_in(user):
    """New accounts verify their email first, when email sending is set up."""
    if user.pop("email_verified", None) == 0 and email_ready():
        st.session_state.pending_user = user
        st.session_state.page = "verify"
        st.rerun()
    start_session(user)


def reactivate_box():
    user = st.session_state.reactivate
    st.warning("This company account is deactivated.")
    if st.button("Reactivate and log in", type="primary"):
        try:
            set_company_active(user["company_id"], True)
        except DatabaseError as error:
            st.error(str(error))
            return
        add_history(user["company_id"], user["user_id"], user["username"], "Company reactivated")
        st.session_state.pop("reactivate")
        sign_in(user)