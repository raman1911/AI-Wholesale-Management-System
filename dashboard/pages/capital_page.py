"""Capital page: entries, history, partner ledger, summary and reports."""
from datetime import date

import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database.auth_db import get_company_details
from database.capital_db import REVERSAL, add_capital, get_capital, reverse_capital
from utils.access import can
from utils.dashboard_charts import header, kpi_cards, short_money, statement_pdf
from utils.payments import modes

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
    header(company_id, "Capital", "Capital entries and withdrawals.")
    entries = get_capital(company_id)
    total = totals(entries)
    added = total[INITIAL] + total[MORE] + total[PARTNER]
    kpi_cards([("Total capital", short_money(added - total[DRAW] + total[ADJUST])),
               ("Capital added", short_money(added)), ("Withdrawals", short_money(total[DRAW])),
               ("Partner contributions", short_money(total[PARTNER]))])

    reversed_ = reversed_ids(entries)
    if can(PAGE, "Add"):
        with st.expander("➕ New capital entry", expanded=not entries):
            new_entry(company_id, entries, reversed_)

    history_tab, ledger_tab, summary_tab, report_tab = st.tabs(
        ["Capital history", "Partner Ledger", "Summary", "Reports"])
    with history_tab:
        history(company_id, entries, reversed_)
    with ledger_tab:
        partner_ledger(company_id, entries, reversed_)
    with summary_tab:
        summary(entries)
    with report_tab:
        reports(company_id, entries, reversed_)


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
    col1, col2, col3 = st.columns(3)
    amount = col1.number_input("Amount (₹)", min_value=0.0, key=f"camt_{n}")
    mode = col2.selectbox("Payment mode", modes(), key=f"cmode_{n}")
    day = col3.date_input("Date", date.today(), max_value=date.today(), key=f"cday_{n}")
    note = st.text_input("Note", max_chars=300, key=f"cnote_{n}").strip()
    if st.button("Save entry", type="primary"):
        if amount <= 0 or (kind == PARTNER and not person) or (kind == ADJUST and not note):
            st.warning("Enter the amount, the partner name for a contribution, and a note for an adjustment.")
        elif note.startswith(REVERSAL):
            st.warning("A note cannot start with 'Reversal of #'. Use the Reverse option instead.")
        elif add_capital({"company_id": company_id, "kind": kind, "person": person[:100],
                          "amount": amount * sign, "mode": mode, "note": note, "entry_date": day}):
            st.session_state["capital_n"] = n + 1
            done("Entry saved.")
        else:
            st.error("Could not save the entry.")


def entry_row(e, reversed_):
    return {"No": e["entry_id"], "Date": str(e["entry_date"]), "Type": e["kind"], "Partner": e["person"] or OWNER,
            "Amount (₹)": float(e["amount"]), "Mode": e["mode"] or "-", "Note": e["note"] or "",
            "Status": status_of(e, reversed_)}


def show_table(company_id, title, table, name):
    """A table with its PDF export."""
    st.dataframe(table, hide_index=True, use_container_width=True)
    printable = pd.DataFrame([{k.replace(" (₹)", ""): f"{v:,.2f}" if isinstance(v, float) else v
                               for k, v in row.items()} for row in table])
    company = (get_company_details(company_id) or {}).get("company_name") or ""
    st.download_button("⬇️ Export to PDF", statement_pdf(f"{company} - {title}", printable), f"{name}.pdf",
                       "application/pdf", key=f"pdf_{name}", on_click="ignore")


def history(company_id, entries, reversed_):
    if not entries:
        st.info("No capital entries yet.")
        return
    col1, col2, col3 = st.columns(3)
    search = col1.text_input("Search partner or note").strip().lower()
    kind = col2.selectbox("Type filter", ["All"] + KINDS)
    mode = col3.selectbox("Mode filter", ["All"] + modes())
    table = [{**entry_row(e, reversed_), "Entered by": e["entered_by"] or "-",
              "Entered on": f"{e['created_at']:%d-%b-%Y %H:%M}" if e["created_at"] else "-"}
             for e in entries
             if search in f"{e['person'] or OWNER} {e['note'] or ''}".lower()
             and kind in ("All", e["kind"]) and mode in ("All", e["mode"])]
    if not table:
        st.info("No entries found.")
        return
    company = (get_company_details(company_id) or {}).get("company_name") or ""
    order, _, _ = list_controls(
        pd.DataFrame(table), "capital", "capital_history", "Capital transaction history",
        make_pdf=lambda frame: statement_pdf(f"{company} - Capital transaction history", pd.DataFrame(
            [{k.replace(" (₹)", ""): f"{v:,.2f}" if isinstance(v, float) else v for k, v in row.items()}
             for row in frame.to_dict("records")])))
    st.dataframe([table[i] for i in order], hide_index=True, use_container_width=True)

    open_ids = [e["entry_id"] for e in entries if status_of(e, reversed_) == "Active"]
    if can(PAGE, "Delete") and open_ids:
        st.markdown("##### Reverse a wrong entry")
        picked = st.selectbox("Entry (No)", open_ids, index=None)
        reason = st.text_input("Reason for reversal", max_chars=200).strip()
        st.caption("The original stays in the history. An opposite entry is added with today's date.")
        if st.button("Reverse entry", disabled=not (picked and reason)):
            saved, message = reverse_capital(company_id, picked, reason)
            if saved:
                done(message)
            st.error(message)


def partner_ledger(company_id, entries, reversed_):
    if not entries:
        st.info("No capital entries yet.")
        return
    names = sorted({e["person"] or OWNER for e in entries})
    name = st.selectbox("Partner", names)
    balance, table = 0.0, []
    for e in sorted((e for e in entries if (e["person"] or OWNER) == name),
                    key=lambda e: (e["entry_date"], e["entry_id"])):
        balance = round(balance + effect(e), 2)
        table.append({"Date": str(e["entry_date"]), "No": e["entry_id"], "Type": e["kind"], "Mode": e["mode"] or "-",
                      "In (₹)": max(effect(e), 0.0), "Out (₹)": max(-effect(e), 0.0), "Balance (₹)": balance,
                      "Status": status_of(e, reversed_)})
    st.metric(f"{name}'s capital balance", f"₹{balance:,.2f}")
    show_table(company_id, f"Capital ledger of {name}", table, "partner_ledger")


def summary(entries):
    if not entries:
        st.info("No capital entries yet.")
        return
    total = totals(entries)
    for column, kind in zip(st.columns(len(KINDS)), KINDS):
        column.metric(kind, f"₹{total[kind]:,.2f}")
    balances = {}
    for e in entries:
        name = e["person"] or OWNER
        balances[name] = balances.get(name, 0.0) + effect(e)
    whole = sum(balances.values())
    st.markdown("##### Capital by partner")
    st.dataframe([{"Partner": name, "Balance (₹)": round(value, 2),
                   "Share": f"{value / whole:.1%}" if whole > 0 and value >= 0 else "-"}
                  for name, value in sorted(balances.items(), key=lambda x: -x[1])],
                 hide_index=True, use_container_width=True)


def reports(company_id, entries, reversed_):
    if not entries:
        st.info("No capital entries yet.")
        return
    col1, col2, col3 = st.columns(3)
    report = col1.selectbox("Report", ["Transactions", "By type", "By payment mode", "Monthly", "Yearly"])
    start = col2.date_input("From", min(e["entry_date"] for e in entries))
    end = col3.date_input("To", date.today())
    picked = sorted((e for e in entries if start <= e["entry_date"] <= end),
                    key=lambda e: (e["entry_date"], e["entry_id"]))
    if not picked:
        st.info("No entries in these dates.")
        return
    if report == "Transactions":
        table = [entry_row(e, reversed_) for e in picked]
    else:
        label, key = {"By type": ("Type", lambda e: e["kind"]),
                      "By payment mode": ("Mode", lambda e: e["mode"] or "-"),
                      "Monthly": ("Month", lambda e: f"{e['entry_date']:%Y-%m %b}"),
                      "Yearly": ("Year", lambda e: str(e["entry_date"].year))}[report]
        groups = {}
        for e in picked:
            g = groups.setdefault(key(e), [0.0, 0.0])
            # a reversal is taken off the same side as the entry it reverses
            out = (effect(e) < 0) != (e["note"] or "").startswith(REVERSAL)
            g[1 if out else 0] += -effect(e) if out else effect(e)
        table = [{label: name, "Money in (₹)": round(i, 2), "Money out (₹)": round(o, 2),
                  "Net (₹)": round(i - o, 2)} for name, (i, o) in groups.items()]
    show_table(company_id, f"Capital report ({report}) {start} to {end}", table,
               "capital_report")