"""The 'report a failed payment' box on a bill."""
from datetime import date

import streamlit as st

from services.payment_failures import mark_failed, payments_of


def failure_box(company_id, kind, supplier_id, bill_number):
    rows = payments_of(company_id, kind, supplier_id, bill_number)
    if not rows:
        return
    with st.expander("Report a failed payment"):
        st.caption("Use this for a bounced cheque or a failed UPI, card or bank payment.")
        choices = {r["payment_id"]: f"₹{float(r['amount']):,.2f} by {r['mode']} on {r['paid_date']}" for r in rows}
        key = f"{kind}_{supplier_id}_{bill_number}"
        chosen = st.selectbox("Payment", list(choices), format_func=choices.get, key=f"fail_pick_{key}")
        reason = st.text_input("Reason *", max_chars=300, key=f"fail_why_{key}").strip()
        if st.button("Mark as failed", disabled=not reason, key=f"fail_go_{key}"):
            saved, message = mark_failed(company_id, kind, chosen, reason, date.today())
            if saved:
                st.session_state["sale_message"] = message
                st.success(message)
                st.rerun()
            st.error(message)