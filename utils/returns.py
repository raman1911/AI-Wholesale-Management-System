"""Return entry and return history, shared by Purchase and Sales."""
from datetime import date

import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database.returns_db import add_return, get_returns, return_factor
from database.stock_db import bill_serials

REASONS = ["Damaged", "Expired", "Wrong item", "Extra quantity", "Quality issue"]


def return_entry(company_id, kind, bills, get_lines):
    """bills: {label: (party_id, bill_number)}. get_lines(party_id, bill_number) gives the bill items."""
    st.subheader("Return to supplier" if kind == "purchase" else "Return from customer")
    if not bills:
        st.info("No bills to return from yet.")
        return
    with st.container(border=True):
        picked = st.selectbox("Bill", list(bills), index=None, placeholder="Type bill number or name",
                              key=f"rbill_{kind}")
        if not picked:
            return
        party_id, number = bills[picked]
        lines = {f"{x['product_name']} (billed {x['quantity']}) #{x['product_id']}": x
                 for x in get_lines(party_id, number)}
        line = lines[st.selectbox("Item", list(lines), key=f"ritem_{kind}_{number}")]
        price = float(line["price"])
        col1, col2 = st.columns(2)
        quantity = col1.number_input("Return quantity", min_value=0.0, step=1.0, format="%g", key=f"rqty_{kind}_{number}")
        reason = col2.selectbox("Reason", REASONS, index=None, accept_new_options=True, key=f"rwhy_{kind}")
        numbers = bill_serials(company_id, kind, party_id, line["product_id"], number)
        serials = st.multiselect("Serial numbers being returned", numbers,
                                 key=f"rserial_{kind}_{number}_{line['product_id']}") if numbers else []
        factor = return_factor(company_id, kind, party_id, number, line["product_id"])
        st.metric("Return value", f"₹{quantity * price * factor:,.2f}")
        if st.button("Save return", type="primary", key=f"rsave_{kind}"):
            if not quantity or not reason:
                st.warning("Enter the quantity and reason.")
                return
            saved, message = add_return(company_id, kind, party_id, number, line["product_id"],
                                        quantity, price, reason, date.today(), serials)
            if saved:
                st.session_state["purchase_message" if kind == "purchase" else "sale_message"] = "Return saved."
                st.session_state.pop(f"rqty_{kind}_{number}", None)
                st.rerun()
            st.error(message)


def return_history(company_id, kind):
    rows = get_returns(company_id, kind)
    if not rows:
        st.info("No returns yet.")
        return
    search = st.text_input("Search bill, item or reason", key=f"rfind_{kind}").strip().lower()
    table = [{"Date": str(r["return_date"]), "Bill No": r["bill_number"],
              **({"Supplier": r["company_name"]} if kind == "purchase" else {}),
              "Item": r["product_name"], "Quantity": r["quantity"], "Value (₹)": float(r["amount"]),
              "Reason": r["reason"]} for r in rows]
    table = [r for r in table if search in " ".join(map(str, r.values())).lower()]
    col1, col2 = st.columns(2)
    col1.metric("Returns", len(table))
    col2.metric("Total value", f"₹{sum(r['Value (₹)'] for r in table):,.2f}")
    order, _, _ = list_controls(pd.DataFrame(table), f"returns_{kind}", f"{kind}_returns", f"{kind.title()} returns")
    if order:
        st.dataframe([table[i] for i in order], hide_index=True, use_container_width=True)