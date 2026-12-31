"""Expense Management page."""
from calendar import monthrange
from datetime import date, timedelta
from io import BytesIO

import pandas as pd
import streamlit as st
from utils.ui import list_view, split_payment
from utils.ui import list_controls
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

from database.users_db import get_company_details, get_employees
from database.finance_db import (
    add_expense,
    update_expense,
    get_expenses,
    get_expense_payments,
    pay_expense,
    add_due_recurring,
    add_due_salaries,
    set_repeat,
    period_key,
    NO_REPEAT,
    MONTHLY,
    WEEKLY,
    YEARLY)
from database.core_db import _fetch_all
from utils.ui import can
from utils.dashboard_charts import FILES, attachments, bar_chart, header, kpi_cards, top_bar
from utils.documents import header as company_header
from utils.ui import modes
from utils.ui import find_changes, save_history, show_history
from dashboard.pages.employees_page import history_rows

PAGE = "Capital & Expenses"
STAFF = "Employee expense"
CATEGORIES = ["Rent", "Electricity & utilities", STAFF, "Transportation", "Office expense", "Marketing",
              "Communication", "Bank charges", "Professional fees", "Miscellaneous"]
RECEIPT_TYPES = ["pdf", "png", "jpg", "jpeg"]
REPEATS = {NO_REPEAT: "Does not repeat", WEEKLY: "Weekly", MONTHLY: "Monthly", YEARLY: "Yearly"}


def done(message):
    st.session_state["capital_message"] = message
    st.rerun()


def expense_tab(company_id):
    add_due_recurring(company_id)
    add_due_salaries(company_id, get_employees(company_id))
    rows = get_expenses(company_id)
    live = [r for r in rows if not r["cancelled"]]
    overview, all_tab, unpaid_tab, category_tab, summary_tab, history_tab = st.tabs(
        ["Overview", "All Expenses", "Unpaid", "Category Wise", "Monthly & Yearly", "History"])
    with overview:
        kpi_cards([(title, f"₹{sum(r[field] for r in live):,.2f}")
                   for title, field in (("Total expenses", "amount"), ("Paid", "paid"), ("Unpaid", "due"))])
    with all_tab:
        shown = all_expenses(company_id, rows)
    with unpaid_tab:
        unpaid_expenses(company_id, live)
    with category_tab:
        category_report(company_id, shown)
    with summary_tab:
        summaries(company_id, live)
    with history_tab:
        expense_history(company_id, rows)


def totals_by(rows, label, key):
    """One row per group with the number of expenses, amount, paid and unpaid."""
    groups = {}
    for r in rows:
        g = groups.setdefault(key(r), {"Expenses": 0, "Amount": 0.0, "Paid": 0.0, "Unpaid": 0.0})
        g["Expenses"] += 1
        g["Amount"] += r["amount"]
        g["Paid"] += r["paid"]
        g["Unpaid"] += r["due"]
    return [{label: name, **{k: round(v, 2) for k, v in g.items()}} for name, g in groups.items()]


def report_table(company_id, title, table, name):
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.download_button("⬇️ Export to PDF", table_pdf(company_id, title, table), f"{name}.pdf", "application/pdf",
                       key=f"pdf_{name}", on_click="ignore")


def unpaid_expenses(company_id, live):
    due = [r for r in live if r["due"] > 0]
    if not due:
        st.info("No unpaid expenses.")
        return
    st.caption(f"{len(due)} unpaid or part paid. Total due ₹{sum(r['due'] for r in due):,.2f}. "
               "To pay one, open it in All Expenses.")
    report_table(company_id, "Unpaid expenses",
                 [{"No": r["expense_id"], "Date": str(r["expense_date"]), "Category": r["category"],
                   "Paid to": r["payee"] or "-", "Amount": r["amount"], "Paid": r["paid"], "Due": r["due"],
                   "Status": r["status"]} for r in due], "unpaid_expenses")


def category_report(company_id, shown):
    st.caption("Follows the filters in All Expenses. Cancelled expenses are not counted.")
    table = totals_by([r for r in shown if not r["cancelled"]], "Category", lambda r: r["category"])
    if not table:
        st.info("No expenses found.")
        return
    table.sort(key=lambda r: -r["Amount"])
    report_table(company_id, "Category-wise expenses", table, "category_expenses")
    st.pyplot(bar_chart([r["Category"] for r in table], [float(r["Amount"]) for r in table]))


def summaries(company_id, live):
    if not live:
        st.info("No expenses yet.")
        return
    st.caption("Grouped by expense date. Paid is what has been paid against those expenses so far.")
    view = st.radio("Summary", ["Monthly", "Yearly"], horizontal=True)
    if view == "Monthly":
        years = sorted({r["expense_date"].year for r in live}, reverse=True)
        year = st.selectbox("Year", years)
        picked = sorted((r for r in live if r["expense_date"].year == year), key=lambda r: r["expense_date"])
        table = totals_by(picked, "Month", lambda r: f"{r['expense_date']:%Y-%m %b}")
        title, name = f"Monthly expense summary {year}", f"expenses_{year}"
    else:
        picked = sorted(live, key=lambda r: r["expense_date"])
        table = totals_by(picked, "Year", lambda r: str(r["expense_date"].year))
        title, name = "Yearly expense summary", "expenses_yearly"
    report_table(company_id, title, table, name)
    labels = [r["Month"][-3:] if view == "Monthly" else r["Year"] for r in table]     # "2026-01 Jan" -> "Jan"
    st.pyplot(bar_chart(labels, [float(r["Amount"]) for r in table]))


def get_expense_log(company_id):
    """Every change to every expense, newest first."""
    return _fetch_all("""SELECT item_id, changed_at, changed_by, details FROM record_logs
                         WHERE company_id=%s AND kind='expense' ORDER BY log_id DESC""", (company_id,))


def expense_history(company_id, rows):
    names = {r["expense_id"]: f"{r['category']} - {r['payee'] or '-'}" for r in rows}
    table = [{"No": log["item_id"], "Expense": names.get(log["item_id"], "-"), **change}
             for log in get_expense_log(company_id) for change in history_rows([log])
             if change["What changed"] != "-"]
    if not table:
        st.info("No history yet.")
        return
    st.dataframe(table, hide_index=True, use_container_width=True)


def new_expense(company_id):
    n = st.session_state.get("expense_n", 0)
    category = st.selectbox("Category", CATEGORIES, key=f"ecat_{n}")
    sub_type, usual = "", 0.0
    if category == STAFF:
        col1, col2 = st.columns(2)
        sub_type = col1.selectbox("Type", ["Salary", "Bonus", "Incentive"], key=f"esub_{n}")
        staff = {f"{e.get('name') or e.get('username')} (#{e['user_id']})": e for e in get_employees(company_id)}
        payee = col2.selectbox("Employee", list(staff), index=None, key=f"eemp_{n}") or ""
        if payee and sub_type == "Salary":
            usual = float(staff[payee].get("salary") or 0)
    else:
        payee = st.text_input("Paid to", key=f"epayee_{n}").strip()
    col1, col2 = st.columns(2)
    amount = col1.number_input("Amount (₹)", min_value=0.0, value=usual, key=f"eamt_{n}_{payee}_{sub_type}")
    day = col2.date_input("Expense date", date.today(), max_value=date.today(), key=f"eday_{n}")
    note = st.text_input("Note", max_chars=300, key=f"enote_{n}").strip()
    choices = [NO_REPEAT, MONTHLY] if sub_type == "Salary" else list(REPEATS)     # salaries are monthly
    repeat = st.selectbox("Repeat", choices, format_func=REPEATS.get, key=f"erep_{n}_{sub_type == 'Salary'}")
    st.markdown("**Paid now by payment mode** (leave all at 0 if unpaid)")
    parts, paid = split_payment(st, f"epay_{n}")
    st.caption(f"Paid now: ₹{paid:,.2f} · Due: ₹{max(amount - paid, 0):,.2f}")
    receipts = st.file_uploader("Receipts / attachments", RECEIPT_TYPES, accept_multiple_files=True,
                                key=f"efile_{n}")
    if sub_type == "Salary" and payee and any(
            r["sub_type"] == "Salary" and r["payee"] == payee and not r["cancelled"]
            and f"{r['expense_date']:%Y-%m}" == f"{day:%Y-%m}" for r in get_expenses(company_id)):
        st.info("A salary for this employee and month is already recorded. "
                "To pay it, open it in All Expenses instead of adding another.")
    if st.button("Save expense", type="primary"):
        if amount <= 0 or paid > amount or (category == STAFF and not payee):
            st.warning("Check the amount, paid amount and employee.")
            return
        expense_id = add_expense(company_id, {"category": category, "sub_type": sub_type, "payee": payee,
                                              "amount": amount, "expense_date": day, "note": note,
                                              "recurring": repeat}, paid_date=date.today(), parts=parts)
        if not expense_id:
            st.error("Could not save the expense.")
            return
        save_history(company_id, "expense", expense_id, [["Expense", "-", f"Added ₹{amount:,.2f}"]])
        for mode, value in parts.items():
            save_history(company_id, "expense", expense_id, [["Payment", "-", f"₹{value:,.2f} {mode}"]])
        message = "Expense saved."
        if receipts and not save_receipts(company_id, expense_id, receipts):
            message = "Expense saved, but a receipt could not be saved. Open the expense to add it again."
        st.session_state["expense_n"] = n + 1
        done(message)


def save_receipts(company_id, expense_id, files):
    folder = FILES / str(company_id) / "expense" / str(expense_id)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for number, file in enumerate(files):
            name = file.name.replace("\\", "/").split("/")[-1]
            if (folder / name).exists():     # two receipts with the same name
                name = f"{number}_{name}"
            (folder / name).write_bytes(file.getvalue())
    except OSError:
        return False
    return True


def all_expenses(company_id, rows):
    col1, col2, col3 = st.columns(3)
    search = col1.text_input("Search name, note or category").strip().lower()
    category = col2.selectbox("Category filter", ["All"] + CATEGORIES)
    status = col3.selectbox("Status", ["All", "Unpaid", "Part paid", "Paid", "Cancelled"])
    col1, col2 = st.columns(2)
    start = col1.date_input("From", min((r["expense_date"] for r in rows), default=date.today()))
    end = col2.date_input("To", date.today())
    shown = [r for r in rows
             if search in f"{r['category']} {r['sub_type']} {r['payee']} {r['note']}".lower()
             and category in ("All", r["category"]) and status in ("All", r["status"])
             and start <= r["expense_date"] <= end]
    if not shown:
        st.info("No expenses found.")
        return shown
    table = [{"No": r["expense_id"], "Date": str(r["expense_date"]), "Category": r["category"],
              "Paid to": r["payee"] or "-", "Amount": r["amount"], "Paid": r["paid"], "Due": r["due"],
              "Status": r["status"], "Repeats": REPEATS[r["recurring"]] if r["recurring"] else ""} for r in shown]
    list_view(table, "expenses", "expenses", "Expenses",
              actions=lambda i: [("Open", lambda: expense_popup(company_id, shown[i]))],
              make_pdf=lambda frame: expense_pdf(company_id, frame.to_dict("records")))
    return shown


def expense_pdf(company_id, table):
    keys = ["No", "Date", "Category", "Paid to", "Amount", "Paid", "Due", "Status"]
    counted = [r for r in table if r["Status"] != "Cancelled"]
    total = {**dict.fromkeys(keys, ""), "Paid to": "Total",
             **{k: sum(r[k] for r in counted) for k in ("Amount", "Paid", "Due")}}
    return table_pdf(company_id, "Expenses", [{k: r[k] for k in keys} for r in table] + [total])


def table_pdf(company_id, title, table):
    keys = list(table[0])
    data = [keys] + [[f"{r[k]:,.2f}" if isinstance(r[k], float) else str(r[k])[:24] for k in keys] for r in table]
    grid = Table(data, repeatRows=1)
    grid.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7),
                              ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=25, rightMargin=25).build(
        company_header(get_company_details(company_id) or {})
        + [Paragraph(title, getSampleStyleSheet()["Heading2"]), grid])
    return buffer.getvalue()


@st.dialog("Expense", width="large")
def expense_popup(company_id, row):
    key = row["expense_id"]
    st.write(f"**{row['category']} {row['sub_type'] or ''}** | {row['payee'] or '-'} | {row['expense_date']}")
    st.write(f"Amount ₹{row['amount']:,.2f} | Paid ₹{row['paid']:,.2f} | Due ₹{row['due']:,.2f} | {row['status']}")
    st.caption(row["note"] or "")
    payments = get_expense_payments(company_id, key)
    if payments:
        st.dataframe([{"Date": str(p["paid_date"]), "Amount": float(p["amount"]), "Mode": p["mode"]}
                      for p in payments], hide_index=True)
    if row["cancelled"]:
        st.error(f"Cancelled: {row['cancel_reason']}")
    elif can(PAGE, "Edit"):
        action = st.radio("Action", ["View", "Pay", "Edit", "Cancel"], horizontal=True)
        if action == "Pay" and row["due"] <= 0:
            st.info("This expense is fully paid.")
        elif action == "Pay":
            amount = st.number_input("Amount (₹)", min_value=0.0, max_value=row["due"], value=row["due"])
            mode = st.selectbox("Mode", modes())
            if st.button("Add payment", type="primary", disabled=amount <= 0):
                if pay_expense(company_id, key, amount, mode, date.today()):
                    save_history(company_id, "expense", key, [["Payment", "-", f"₹{amount:,.2f} {mode}"]])
                    done("Payment added.")
                st.error("Could not add the payment.")
        elif action == "Edit":
            new = edit_fields(row)
            if st.button("Save changes"):
                if new["amount"] < row["paid"]:
                    st.warning("Amount cannot be less than what is already paid.")
                else:
                    changes = find_changes({**row, "recurring": REPEATS[row["recurring"]]},
                                           {**new, "recurring": REPEATS[new["recurring"]]}, {"recurring": "Repeat"})
                    day, repeat = new["expense_date"], new["recurring"]
                    new["month_key"], new["anchor_day"] = row["month_key"], row["anchor_day"]
                    if day != row["expense_date"] or repeat not in (NO_REPEAT, row["recurring"]):
                        new["month_key"] = period_key(day, repeat)
                    if day != row["expense_date"]:
                        new["anchor_day"] = day.day
                    if new["recurring"] and not row["series_id"]:
                        new["series_id"] = key
                    if update_expense(company_id, key, new):
                        if row["series_id"] and repeat != row["recurring"]:
                            set_repeat(company_id, row["series_id"], repeat)
                        save_history(company_id, "expense", key, changes)
                        done("Expense updated.")
                    else:
                        st.error("Could not save. This series may already have an entry for that period.")
        elif action == "Cancel":
            reason = st.text_input("Reason")
            stop = bool(row["recurring"]) and st.checkbox("Also stop repeating")
            if st.button("Cancel expense", disabled=not reason.strip()):
                data = {"cancelled": 1, "cancel_reason": reason.strip()}
                if update_expense(company_id, key, data):
                    if stop:
                        set_repeat(company_id, row["series_id"], NO_REPEAT)
                    save_history(company_id, "expense", key, [["Status", row["status"], "Cancelled"],
                                                              ["Reason", "-", reason.strip()]])
                    done("Expense cancelled.")
    st.divider()
    st.markdown("##### Receipts and attachments")
    attachments(company_id, "expense", key, not row["cancelled"] and can(PAGE, "Edit"))
    show_history(company_id, "expense", key)


def edit_fields(row):
    """Employee entries keep their category and name, so a salary is not created twice."""
    staff = row["category"] == STAFF
    others = [c for c in CATEGORIES if c != STAFF]
    if row["category"] not in others:
        others.append(row["category"])
    category = st.selectbox("Category", others, index=others.index(row["category"]), disabled=staff)
    payee = st.text_input("Paid to", row["payee"] or "", disabled=staff)
    amount = st.number_input("Amount (₹)", min_value=0.01, value=row["amount"])
    day = row["expense_date"]
    first, last = None, date.today()
    if row["series_id"]:     # a repeating entry stays in its own week or month
        if "W" in row["month_key"]:
            first = day - timedelta(days=day.weekday())
            end = first + timedelta(days=6)
        else:
            first = day.replace(day=1)
            end = day.replace(day=monthrange(day.year, day.month)[1])
        last = min(date.today(), end)
    day = st.date_input("Expense date", day, min_value=first, max_value=max(last, day))
    note = st.text_input("Note", row["note"] or "")
    choices = [NO_REPEAT, MONTHLY] if row["sub_type"] == "Salary" else list(REPEATS)
    repeat = st.selectbox("Repeat", choices, index=choices.index(row["recurring"]), format_func=REPEATS.get,
                          disabled=(row["series_id"] or 0) < 0)
    return {"category": category, "payee": payee, "amount": amount, "expense_date": day, "note": note,
            "recurring": repeat}


@st.dialog("Add expense", width="large")
def expense_add_popup(company_id):
    new_expense(company_id)


def expenses_page(company_id):
    message = st.session_state.pop("capital_message", None)
    if message:
        st.toast(message, icon="✅")
    if top_bar(company_id, "Expenses", "➕ Add expense" if can(PAGE, "Add") else None):
        expense_add_popup(company_id)
    expense_tab(company_id)