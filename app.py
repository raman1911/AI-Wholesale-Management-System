import streamlit as st
st.secrets.load_if_toml_exists()
from authentication.login import login_page
from authentication.registration import registration_page
from dashboard.dashboard import dashboard_page
from utils.keyboard import enable_arrow_keys

st.set_page_config(
    page_title="Smart Wholesale Manager",
    page_icon="📦",
    layout="wide"
)
enable_arrow_keys()

DEFAULT_STATE = {"logged_in": False, "user": None, "page": "login"}
for key, value in DEFAULT_STATE.items():
    st.session_state.setdefault(key, value)

if st.session_state.logged_in and st.session_state.user:
    dashboard_page()
else:
    st.session_state.logged_in = False  

    if st.session_state.page == "registration":
        registration_page()
        st.divider()
        if st.button("Already have account? Login"):
            st.session_state.page = "login"
            st.rerun()
    else:  
        login_page()
        st.divider()
        if st.button("Create New Company"):
            st.session_state.page = "registration"
            st.rerun()