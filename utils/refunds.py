from datetime import date

import streamlit as st

from services.bill_service import refund
from utils.payments import modes


def refund_box(company_id, kind, supplier_id, bill):
    credit = round(-bill["left"], 2)
    st.info(f"Credit on this bill: ₹{credit:,.2f}")
    key = f"refund_{kind}_{supplier_id}_{bill['bill_number']}"
    amount = st.number_input("Refund amount", 0.0, credit, credit, key=f"{key}_amount")
    mode = st.selectbox("Refund mode", modes(), key=f"{key}_mode")
    if st.button("Record refund", key=key):
        if refund(company_id, kind, supplier_id, bill["bill_number"], amount, mode, date.today()):
            st.session_state["sale_message" if kind == "sale" else "purchase_message"] = "Refund recorded."
            st.rerun()
        st.error("Could not record the refund.")