"""Shared by the Products and Suppliers pages: status change and edit history."""
import json
from decimal import Decimal

import streamlit as st

from dashboard.pages.employees_page import history_rows
from database.history_db import add_record_log, get_record_log, set_status


def as_text(value):
    """Makes saved and typed values comparable, so 10 and Decimal('10.00') are the same."""
    if isinstance(value, (int, float, Decimal)):
        value = f"{float(value):.2f}".rstrip("0").rstrip(".")
        return "-" if value == "0" else value
    return str(value).strip() if value not in (None, "") else "-"


def find_changes(old, new, labels):
    """[[label, before, after], ...] for the fields that are different."""
    changes = []
    for field, value in new.items():
        before, after = as_text(old.get(field)), as_text(value)
        if before != after:
            changes.append([labels.get(field, field.replace("_", " ").title()), before, after])
    return changes


def save_history(company_id, table, item_id, changes):
    if changes:
        add_record_log(company_id, table, item_id, st.session_state.user["username"], json.dumps(changes))


def show_history(company_id, table, item_id, hide=""):
    st.divider()
    st.markdown("##### Update history")
    rows = history_rows(get_record_log(company_id, table, item_id))
    if hide:
        rows = [r for r in rows if not r["What changed"].startswith(hide)] or history_rows([])
    st.table(rows)


def status_form(company_id, table, item_id, name, active, leave_reasons, return_reasons):
    """The inside of the status popup. Returns the new status after it is saved."""
    current, new = ("Active", "Inactive") if active else ("Inactive", "Active")
    st.write(f"**{name}** is **{current}**. Change to **{new}**.")

    key = f"{table}_{item_id}_{new}"
    reason = st.selectbox("Reason *", leave_reasons if active else return_reasons, index=None,
                          placeholder="Select or type", accept_new_options=True, key=f"reason_{key}")
    note = st.text_area("Description", max_chars=500, placeholder="Write a brief note", key=f"note_{key}").strip()

    if not st.button(f"Mark as {new}", type="primary", use_container_width=True, key=f"change_{key}"):
        return None
    if not (reason or "").strip():
        st.error("Select or type a reason.")
        return None
    if not set_status(company_id, table, item_id, not active):
        st.error("Could not change the status. Please try again.")
        return None

    changes = [["Status", current, new], ["Reason", "-", reason.strip()]]
    if note:
        changes.append(["Description", "-", note])
    save_history(company_id, table, item_id, changes)
    return new