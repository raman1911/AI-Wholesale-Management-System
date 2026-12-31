"""Attendance, leave and payroll. The owner manages them; employees see their own."""
from datetime import date, datetime, timedelta, timezone

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
import streamlit as st

from database import hr_db as hr
from database.users_db import get_company_details
from utils.dashboard_charts import header, statement_pdf
from utils.documents import download_row
from utils.ui import list_view, modes

IST = timezone(timedelta(hours=5, minutes=30))


def month_picker(label, key):
    today = date.today()
    index = today.year * 12 + today.month - 1
    months = [f"{(index - n) // 12}-{(index - n) % 12 + 1:02d}" for n in range(24)]
    return st.selectbox(label, months, key=key)


def attendance_summary(company_id, month_key, people):
    start, end = hr.month_range(month_key)
    rows = pd.DataFrame(hr.attendance(company_id, start, end),
                        columns=["user_id", "work_date", "status", "check_in", "check_out", "note"])
    names = {p["user_id"]: p["name"] for p in people}
    rows = rows[rows.user_id.isin(names)]
    if rows.empty:
        st.info("No attendance is recorded for this month.")
        return
    counts = pd.crosstab(rows.user_id.map(names), rows.status).reindex(columns=hr.STATUSES, fill_value=0)
    counts.index.name, counts.columns.name = "Employee", None
    st.dataframe(counts)
    download_row(counts.reset_index(), f"attendance_{month_key}", f"Attendance {month_key}", f"att_{month_key}")
    figure, axis = plt.subplots(figsize=(8, max(2.5, 0.45 * len(counts) + 1)))
    sns.heatmap(counts, annot=True, fmt="d", cmap="Purples", cbar=False, ax=axis)
    axis.set(xlabel="", ylabel="")
    st.pyplot(figure)
    plt.close(figure)


def attendance_tab(company_id):
    people = hr.staff(company_id)
    if not people:
        st.info("Add employees first.")
        return
    day = st.date_input("Attendance date", date.today(), max_value=date.today(), key="att_day")
    saved = {r["user_id"]: r for r in hr.attendance(company_id, day, day)}
    sheet = pd.DataFrame([{"Employee": p["name"], "Status": saved.get(p["user_id"], {}).get("status"),
                           "In": saved.get(p["user_id"], {}).get("check_in") or "",
                           "Out": saved.get(p["user_id"], {}).get("check_out") or "",
                           "Note": saved.get(p["user_id"], {}).get("note") or ""} for p in people])
    edited = st.data_editor(
        sheet, hide_index=True, key=f"sheet_{day}", disabled=["Employee"],
        column_config={"Status": st.column_config.SelectboxColumn(options=hr.STATUSES),
                       "In": st.column_config.TextColumn(help="24 hour time, such as 09:30",
                                                         validate=r"^([01]\d|2[0-3]):[0-5]\d$|^$"),
                       "Out": st.column_config.TextColumn(validate=r"^([01]\d|2[0-3]):[0-5]\d$|^$"),
                       "Note": st.column_config.TextColumn(max_chars=200)})
    if st.button("Save attendance", type="primary"):
        rows = [(p["user_id"], r.Status, r.In or None, r.Out or None, r.Note or None)
                for p, r in zip(people, edited.itertuples(index=False)) if pd.notna(r.Status) and r.Status]
        early = [p["name"] for p, r in zip(people, edited.itertuples(index=False))
                 if r.In and r.Out and r.Out < r.In]
        if early:
            st.warning("Out time is before In time for: " + ", ".join(early))
        elif not rows:
            st.warning("Choose a status for at least one employee.")
        else:
            hr.save_attendance(company_id, day, rows)
            st.success(f"Attendance saved for {len(rows)} employee(s).")
    st.divider()
    st.markdown("##### Monthly summary")
    attendance_summary(company_id, month_picker("Month", "att_month"), hr.staff(company_id, False))


def leave_table(rows, key):
    table = pd.DataFrame([{"Employee": r["name"], "Type": r["leave_type"], "From": r["from_date"],
                           "To": r["to_date"], "Days": r["days"], "Reason": r["reason"] or "-",
                           "Status": r["status"], "Note": r["decision_note"] or "-"} for r in rows])
    if table.empty:
        st.info("No leave requests.")
        return
    list_view(table, f"leave_{key}", "leave_requests", "Leave requests")


def apply_form(company_id, user_id, key):
    with st.form(f"apply_{key}", clear_on_submit=True):
        a, b, c = st.columns(3)
        kind = a.selectbox("Leave type", list(hr.LEAVE_LIMITS))
        start = b.date_input("From")
        end = c.date_input("To")
        reason = st.text_input("Reason *", max_chars=300).strip()
        if st.form_submit_button("Apply"):
            if not reason:
                st.warning("Enter the reason.")
                return
            saved, message = hr.apply_leave(company_id, user_id, kind, start, end, reason)
            (st.success if saved else st.error)(message)


def balances(company_id, user_id):
    year = date.today().year
    for column, (kind, limit) in zip(st.columns(len(hr.LEAVE_LIMITS)), hr.LEAVE_LIMITS.items()):
        used = hr.used_days(company_id, user_id, kind, year)
        column.metric(f"{kind} leave", f"{limit - used} left" if limit else f"{used} taken", border=True)


def leave_tab(company_id):
    people = {p["user_id"]: p["name"] for p in hr.staff(company_id)}
    if not people:
        st.info("Add employees first.")
        return
    waiting = [r for r in hr.leaves(company_id) if r["status"] == "Pending"]
    st.markdown(f"##### Waiting for approval ({len(waiting)})")
    for r in waiting:
        with st.container(border=True):
            st.write(f"**{r['name']}**: {r['leave_type']} leave, {r['from_date']} to {r['to_date']} "
                     f"({r['days']} day(s)). {r['reason'] or ''}")
            note = st.text_input("Note", max_chars=300, key=f"note_{r['leave_id']}")
            yes, no = st.columns(2)
            approve = yes.button("✅ Approve", key=f"yes_{r['leave_id']}")
            if approve or no.button("❌ Reject", key=f"no_{r['leave_id']}"):
                if hr.decide_leave(company_id, r["leave_id"], approve, note.strip() or None):
                    st.rerun()
                st.error("Could not save the decision.")
    with st.expander("Add leave for an employee"):
        person = st.selectbox("Employee", list(people), format_func=people.get, key="leave_person")
        balances(company_id, person)
        apply_form(company_id, person, "owner")
    st.markdown("##### All requests")
    status = st.selectbox("Status", ["All", "Pending", "Approved", "Rejected", "Withdrawn"], key="leave_status")
    leave_table([r for r in hr.leaves(company_id) if status in ("All", r["status"])], "leave_all")


def payslip_pdf(company, slip):
    table = pd.DataFrame([("Month", slip["month_key"]), ("Designation", slip["role"] or "-"),
                          ("Basic salary (Rs.)", f"{float(slip['basic']):,.2f}"),
                          ("Unpaid days", f"{float(slip['unpaid_days']):g}"),
                          ("Allowance (Rs.)", f"{float(slip['allowance']):,.2f}"),
                          ("Other deduction (Rs.)", f"{float(slip['deduction']):,.2f}"),
                          ("Net salary (Rs.)", f"{float(slip['net']):,.2f}"), ("Status", slip["status"]),
                          ("Paid on", slip["paid_date"] or "-")], columns=["Item", "Value"])
    return statement_pdf(f"{company} - Salary slip - {slip['name']}", table)


def payroll_tab(company_id):
    month = month_picker("Salary month", "pay_month")
    end = hr.month_range(month)[1]
    st.caption("Net = basic salary - (basic / days in month x unpaid days) + allowance - other deduction. "
               "Unpaid days come from attendance (absent, half day) and approved unpaid leave.")
    if st.button("Create or recalculate drafts", type="primary"):
        old = {s["user_id"]: s for s in hr.payroll(company_id, month)}
        made = 0
        for p in hr.staff(company_id):
            if float(p["salary"] or 0) <= 0 or (p["joining_date"] and p["joining_date"] > end):
                continue
            slip = old.get(p["user_id"], {})
            if slip.get("status") == "Paid":     # a paid salary is never recalculated
                continue
            hr.save_slip(company_id, p["user_id"], month, p["salary"],
                         hr.unpaid_days(company_id, p["user_id"], month),
                         slip.get("allowance", 0), slip.get("deduction", 0))
            made += 1
        if not made:
            st.warning("There are no unpaid salary records to create or recalculate.")
    slips = hr.payroll(company_id, month)
    if not slips:
        st.info("No salary records for this month yet.")
        return
    table = pd.DataFrame([{"Employee": s["name"], "Basic": float(s["basic"]), "Unpaid days": float(s["unpaid_days"]),
                           "Allowance": float(s["allowance"]), "Deduction": float(s["deduction"]),
                           "Net": float(s["net"]), "Status": s["status"], "Paid on": s["paid_date"]} for s in slips])
    list_view(table, "payroll", f"payroll_{month}", f"Payroll {month}")

    ids = {s["payroll_id"]: s for s in slips}
    chosen = ids[st.selectbox("Salary record", list(ids), format_func=lambda i: ids[i]["name"])]
    company = (get_company_details(company_id) or {}).get("company_name") or ""
    st.download_button("⬇️ Salary slip PDF", payslip_pdf(company, chosen),
                       f"payslip_{month}_{chosen['user_id']}.pdf", "application/pdf", on_click="ignore")
    if chosen["status"] == "Paid":
        return
    key = chosen["payroll_id"]
    a, b = st.columns(2)
    allowance = a.number_input("Allowance / bonus (₹)", min_value=0.0, value=float(chosen["allowance"]),
                               key=f"allow_{key}")
    deduction = b.number_input("Other deduction (₹)", min_value=0.0, value=float(chosen["deduction"]),
                               key=f"deduct_{key}")
    if st.button("Update amounts"):
        hr.save_slip(company_id, chosen["user_id"], month, chosen["basic"], chosen["unpaid_days"],
                     allowance, deduction)
        st.rerun()
    mode = st.selectbox("Paid by", modes(), key="pay_mode")
    if st.button(f"Pay ₹{float(chosen['net']):,.2f}"):
        saved, message = hr.pay_slip(company_id, key, mode, date.today())
        if saved:
            st.rerun()
        st.error(message)


def my_hr_page(company_id):
    """An employee's own attendance, leave and salary slips."""
    header(company_id, "My Attendance & Leave", "Check in, apply for leave and download salary slips.")
    user = st.session_state["user"]
    me, now = user["user_id"], datetime.now(IST)
    today = next(iter(hr.attendance(company_id, now.date(), now.date(), me)), None)
    a, b, c = st.columns([1, 1, 3])
    if a.button("🟢 Check in", disabled=bool(today)):
        hr.check_in(company_id, me, now.date(), f"{now:%H:%M}")
        st.rerun()
    if b.button("🔴 Check out", disabled=not (today and today["check_in"] and not today["check_out"])):
        hr.check_out(company_id, me, now.date(), f"{now:%H:%M}")
        st.rerun()
    if today:
        c.write(f"Today: **{today['status']}**  In: {today['check_in'] or '-'}  Out: {today['check_out'] or '-'}")

    attendance, leave, salary = st.tabs(["Attendance", "Leave", "Salary slips"])
    with attendance:
        month = month_picker("Month", "my_month")
        rows = pd.DataFrame(hr.attendance(company_id, *hr.month_range(month), me))
        if rows.empty:
            st.info("No attendance is recorded for this month.")
        else:
            st.dataframe(rows.drop(columns="user_id"), hide_index=True)
    with leave:
        balances(company_id, me)
        apply_form(company_id, me, "me")
        mine = hr.leaves(company_id, me)
        leave_table(mine, "my_leave")
        pending = {r["leave_id"]: f"{r['from_date']} to {r['to_date']}" for r in mine if r["status"] == "Pending"}
        if pending:
            chosen = st.selectbox("Pending request", list(pending), format_func=pending.get)
            if st.button("Withdraw request"):
                hr.withdraw_leave(company_id, me, chosen)
                st.rerun()
    with salary:
        slips = hr.payroll(company_id, user_id=me)
        paid = {s["month_key"]: s for s in slips if s["status"] == "Paid"}
        if not paid:
            st.info("No paid salary slips yet.")
            return
        month = st.selectbox("Month", list(paid), key="my_slip")
        company = (get_company_details(company_id) or {}).get("company_name") or ""
        st.download_button("⬇️ Salary slip PDF", payslip_pdf(company, paid[month]), f"payslip_{month}.pdf",
                           "application/pdf", on_click="ignore")