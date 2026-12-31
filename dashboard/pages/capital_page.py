"""Capital page: entries, history, partner ledger, summary and reports."""
from datetime import date

import pandas as pd
import streamlit as st
from dashboard.pages.warehouse_page import export_row
from database.finance_db import add_capital_split
from utils.ui import MODES, split_payment
from utils.ui import section

from database.users_db import get_company_details
from database.finance_db import REVERSAL, add_capital, get_capital
from utils.ui import can
from utils.dashboard_charts import header, kpi_cards, short_money, statement_pdf, top_bar
from utils.ui import modes

PAGE = "Capital & Expenses"     # the permission name, kept so saved access still works
INITIAL, MORE, PARTNER, DRAW, ADJUST = ("Initial capital", "Additional capital", "Partner contribution",
                                        "Owner withdrawal", "Capital adjustment")
KINDS = [INITIAL, MORE, PARTNER, DRAW, ADJUST]
OWNER = "Owner"


def done(message):
    st.session_state["capital_message"] = message
    st.rerun()


def effect(entry):
    """What the entry does to capital. Withdrawals take money out."""
    return -float(entry["amount"]) if entry["kind"] == DRAW else float(entry["amount"])


def reversed_ids(entries):
    return {int(e["note"][len(REVERSAL):].split(":")[0])
            for e in entries if (e["note"] or "").startswith(REVERSAL)}


def status_of(entry, reversed_):
    if (entry["note"] or "").startswith(REVERSAL):
        return "Reversal"
    return "Reversed" if entry["entry_id"] in reversed_ else "Active"


def totals(entries):
    return {k: round(sum(float(e["amount"]) for e in entries if e["kind"] == k), 2) for k in KINDS}


def capital_page(company_id):
    message = st.session_state.pop("capital_message", None)
    if message:
        st.toast(message, icon="✅")
    add = top_bar(company_id, "Capital", "➕ New entry" if can(PAGE, "Add") else None)
    entries = get_capital(company_id)
    total = totals(entries)
    added = total[INITIAL] + total[MORE] + total[PARTNER]
    reversed_ = reversed_ids(entries)
    if add:
        entry_popup(company_id, entries, reversed_)

    view = section(["Overview", "Partner Ledger"], "capital")
    if view == "Overview":
        kpi_cards([("Initial capital", short_money(total[INITIAL])),
                   ("Total capital", short_money(added - total[DRAW] + total[ADJUST])),
                   ("Partner contribution", short_money(total[PARTNER])),
                   ("Withdrawal", short_money(total[DRAW]))])
        history(company_id, entries, reversed_)
    else:
        partner_ledger(company_id, entries, reversed_)


@st.dialog("New capital entry", width="large")
def entry_popup(company_id, entries, reversed_):
    new_entry(company_id, entries, reversed_)


def new_entry(company_id, entries, reversed_):
    n = st.session_state.get("capital_n", 0)
    kinds = list(KINDS)
    if any(e["kind"] == INITIAL and status_of(e, reversed_) == "Active" for e in entries):
        kinds.remove(INITIAL)
    kind = st.selectbox("Entry type", kinds, key=f"ckind_{n}")
    person = ""
    if kind in (PARTNER, DRAW, ADJUST):
        partners = sorted({e["person"] for e in entries if e["person"]})
        label = "Partner name" if kind == PARTNER else "Partner name (leave empty for the owner)"
        person = (st.selectbox(label, partners, index=None, accept_new_options=True, key=f"cperson_{n}",
                               placeholder="Select or type a name") or "").strip()
    sign = 1
    if kind == ADJUST:
        sign = -1 if st.radio("Adjustment", ["Increase", "Decrease"], horizontal=True) == "Decrease" else 1
    st.markdown("**Amount by payment mode**")
    parts, amount = split_payment(st, f"cpay_{n}", MODES)      # built-in modes only, e.g. cash and bank
    st.metric("Total amount", f"₹{amount:,.2f}")
    day = st.date_input("Date", date.today(), max_value=date.today(), key=f"cday_{n}")
    note = st.text_input("Note", max_chars=300, key=f"cnote_{n}").strip()
    if st.button("Save entry", type="primary"):
        if amount <= 0 or (kind == PARTNER and not person) or (kind == ADJUST and not note):
            st.warning("Enter the amount, the partner name for a contribution, and a note for an adjustment.")
        elif note.startswith(REVERSAL):
            st.warning("A note cannot start with 'Reversal of #'. Please reword the note.")
        elif add_capital_split({"company_id": company_id, "kind": kind, "person": person[:100],
                                "note": note, "entry_date": day},
                               {mode: value * sign for mode, value in parts.items()}):
            st.session_state["capital_n"] = n + 1
            done("Entry saved.")
        else:
            st.error("Could not save the entry.")


def entry_row(e, reversed_):
    return {"No": e["entry_id"], "Date": str(e["entry_date"]), "Type": e["kind"], "Partner": e["person"] or OWNER,
            "Amount (₹)": float(e["amount"]), "Mode": e["mode"] or "-", "Note": e["note"] or "",
            "Status": status_of(e, reversed_)}


def history(company_id, entries, reversed_):
    if not entries:
        st.info("No capital entries yet.")
        return
    search_box, from_box, to_box, more = st.columns([3, 1.3, 1.3, 1], vertical_alignment="bottom")
    search = search_box.text_input("🔍 Search partner or note").strip().lower()
    start = from_box.date_input("From", None, key="capital_from")
    end = to_box.date_input("To", None, key="capital_to")
    with more.popover("Filters", width="stretch"):
        kind = st.selectbox("Type", ["All"] + KINDS)
        mode = st.selectbox("Mode", ["All"] + modes())
        column = st.selectbox("Sort by", ["Date", "Amount (₹)", "Type", "Partner", "Mode"])
        order = st.selectbox("Order", ["Descending", "Ascending"])
    if start and end and start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return
    picked = [e for e in entries      # entries arrive newest first
              if search in f"{e['person'] or OWNER} {e['note'] or ''}".lower()
              and kind in ("All", e["kind"]) and mode in ("All", e["mode"])
              and (not start or e["entry_date"] >= start) and (not end or e["entry_date"] <= end)]
    if not (search or start or end or kind != "All" or mode != "All"):
        picked = picked[:10]
        st.caption("Showing the last 10 entries. Search or filter to see older ones.")
    table = [{**entry_row(e, reversed_), "Entered by": e["entered_by"] or "-",
              "Entered on": f"{e['created_at']:%d-%b-%Y %H:%M}" if e["created_at"] else "-"} for e in picked]
    if not table:
        st.info("No entries found.")
        return
    table.sort(key=lambda row: row[column], reverse=order == "Descending")
    entry_list(table, ["No", "Date", "Type", "Partner", "Amount (₹)", "Mode", "Status"],
               "capital_history", "Capital history")


@st.dialog("Capital entry")
def view_entry(row):
    for label, value in row.items():
        st.write(f"**{label}:** {f'{value:,.2f}' if isinstance(value, float) else value}")


def entry_list(table, shown, name, title):
    """Bold headings, one row per entry with a View button, then the export buttons."""
    widths = [1] * len(shown) + [1]
    for cell, label in zip(st.columns(widths), [*shown, "Action"]):
        cell.markdown(f"**{label}**")
    for row in table:
        cells = st.columns(widths, vertical_alignment="center")
        for cell, label in zip(cells, shown):
            value = row[label]
            cell.write(f"₹{value:,.2f}" if isinstance(value, float) else str(value))
        if cells[-1].button("View", key=f"{name}_{row['No']}"):
            view_entry(row)
    export_row(table, name, title)


def partner_ledger(company_id, entries, reversed_):
    if not entries:
        st.info("No capital entries yet.")
        return
    search_box, partner_box, more = st.columns([3, 2, 1], vertical_alignment="bottom")
    term = search_box.text_input("🔍 Search type or mode", key="ledger_search").strip().casefold()
    name = partner_box.selectbox("Partner", sorted({e["person"] or OWNER for e in entries}))
    with more.popover("Filters", width="stretch"):
        order = st.selectbox("Order", ["Ascending", "Descending"], key="ledger_order")
    balance, table = 0.0, []
    for e in sorted((e for e in entries if (e["person"] or OWNER) == name),
                    key=lambda e: (e["entry_date"], e["entry_id"])):
        balance = round(balance + effect(e), 2)
        table.append({"Date": str(e["entry_date"]), "No": e["entry_id"], "Type": e["kind"], "Mode": e["mode"] or "-",
                      "In (₹)": max(effect(e), 0.0), "Out (₹)": max(-effect(e), 0.0), "Balance (₹)": balance,
                      "Status": status_of(e, reversed_)})
    st.metric(f"{name}'s capital balance", f"₹{balance:,.2f}")
    table = [row for row in table if term in f"{row['Type']} {row['Mode']}".casefold()]
    if order == "Descending":
        table.reverse()
    if not table:
        st.info("No entries found.")
        return
    entry_list(table, ["No", "Date", "Type", "Mode", "In (₹)", "Out (₹)", "Balance (₹)", "Status"],
               "partner_ledger", f"Capital ledger of {name}")