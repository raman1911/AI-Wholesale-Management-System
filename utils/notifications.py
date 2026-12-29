import time

from streamlit_autorefresh import st_autorefresh

def set_timed_success(st, key, message):
    st.session_state[f"{key}_success_message"] = message
    st.session_state[f"{key}_success_until"] = time.time() + 10
    st.rerun()

def show_timed_success(st, key):
    expires_at = st.session_state.get(f"{key}_success_until", 0)
    remaining_ms = int((expires_at - time.time()) * 1000)

    if remaining_ms > 0:
        st.success(st.session_state.get(f"{key}_success_message", "Saved successfully."))
        st_autorefresh(
            interval=max(1, remaining_ms),
            limit=1,
            key=f"{key}_success_{expires_at}",
        )