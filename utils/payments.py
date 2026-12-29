"""Boxes to split one payment into cash, UPI and the company's own payment methods."""
import streamlit as st

from database.payment_methods_db import add_method, get_methods, set_method_active

MODES = ["Cash", "UPI", "Card", "Bank transfer", "Cheque"]


def modes():
    """Built-in modes plus the active ones added by this company."""
    company_id = st.session_state["user"]["company_id"]
    return MODES + [m["name"] for m in get_methods(company_id) if m["is_active"]]


def split_payment(st, key):
    st.caption("Enter the amount for each mode used. Leave others at 0.")
    parts, names = {}, modes()
    for start in range(0, len(names), len(MODES)):
        for column, mode in zip(st.columns(len(MODES)), names[start:start + len(MODES)]):
            amount = column.number_input(mode, min_value=0.0, key=f"{key}_{mode}")
            if amount:
                parts[mode] = round(amount, 2)
    return parts, round(sum(parts.values()), 2)


def manage_methods(company_id):
    """Add your own payment methods, or switch them off. Old payments keep their names."""
    with st.expander("Payment methods"):
        st.caption("Built in: " + ", ".join(MODES))
        rows = get_methods(company_id)
        for row in rows:
            left, right = st.columns([4, 1])
            left.write(f"{row['name']} ({row['account']}){'' if row['is_active'] else ' - off'}")
            if right.button("Turn off" if row["is_active"] else "Turn on", key=f"method_{row['method_id']}"):
                set_method_active(company_id, row["method_id"], not row["is_active"])
                st.rerun()
        left, right = st.columns([3, 1])
        name = left.text_input("New payment method", max_chars=30, key="new_method").strip()
        account = right.selectbox("Money goes to", ["Bank", "Cash"], key="new_method_account")
        if st.button("Add payment method", disabled=not name):
            if name.lower() in (m.lower() for m in MODES) or not add_method(company_id, name, account):
                st.error("This payment method already exists.")
            else:
                st.rerun()