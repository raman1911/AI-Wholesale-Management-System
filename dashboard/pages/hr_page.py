"""Attendance, leave and payroll. The owner manages them; employees see their own."""
import re
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from database import hr_db as hr
from database import reports_db
from database.users_db import get_company_details
from utils.dashboard_charts import header, statement_pdf
from utils.documents import download_row
from utils.ui import list_view, modes

IST = timezone(timedelta(hours=5, minutes=30))
MARKS = ["Present", "Absent", "Half day", "Leave"]
WIDTHS = [1.6, 1.4, 1.3, 3.6, 0.9, 0.9]


def today_ist():
    return datetime.now(IST).date()


def clock(text):
    """'9:30' -> '09:30', empty -> None. Raises ValueError for anything that is not a 24 hour time."""
    text = text.strip()
    if not text:
        return None
    found = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
    if not found:
        raise ValueError(text)
    return f"{int(found[1]):02d}:{found[2]}"


def month_picker(label, key):
    today = date.today()
    index = today.year * 12 + today.month - 1
    months = [f"{(index - n) // 12}-{(index - n) % 12 + 1:02d}" for n in range(24)]
    return st.selectbox(label, months, key=key)


def attendance_tab(company_id):
    day = st.date_input("Date", today_ist(), max_value=today_ist(), key="att_day")
    people = [p for p in hr.staff(company_id) if not p["joining_date"] or p["joining_date"] <= day]
    if not people:
        st.info("No employees had joined by this date.")
        return
    holiday = next((h["name"] for h in hr.holidays(company_id) if h["holiday_date"] == day), None)
    if holiday or day.weekday() == 6:
        st.caption(f"This date is a {'holiday: ' + holiday if holiday else 'Sunday'}.")
    saved = {r["user_id"]: r for r in hr.attendance(company_id, day, day)}

    entries = []
    with st.form(f"attendance_{day}", border=False):
        headings = ["Employee", "Designation", "Department", "Attendance", "Time in", "Time out"]
        for column, label in zip(st.columns(WIDTHS), headings):
            column.markdown(f"**{label}**")
        for p in people:
            old, key = saved.get(p["user_id"], {}), f"{day}_{p['user_id']}"
            cells = st.columns(WIDTHS, vertical_alignment="center")
            cells[0].text(p["name"])
            cells[1].text(p["role"] or "-")
            cells[2].text(p["department"] or "-")
            status = cells[3].radio(f"Attendance of {p['name']}", MARKS, horizontal=True, key=f"mark_{key}",
                                    index=MARKS.index(old["status"]) if old.get("status") in MARKS else None,
                                    label_visibility="collapsed")
            time_in = cells[4].text_input(f"Time in of {p['name']}", old.get("check_in") or "", max_chars=5,
                                          placeholder="09:30", key=f"in_{key}", label_visibility="collapsed")
            time_out = cells[5].text_input(f"Time out of {p['name']}", old.get("check_out") or "", max_chars=5,
                                           placeholder="18:00", key=f"out_{key}", label_visibility="collapsed")
            entries.append((p, status, time_in, time_out, old.get("note")))
        submitted = st.form_submit_button("Save attendance", type="primary")
    if not submitted:
        return

    rows, errors = [], []
    for p, status, time_in, time_out, note in entries:
        if not status:
            if time_in.strip() or time_out.strip():
                errors.append(f"{p['name']}: choose the attendance for the time entered.")
            continue
        if status in ("Absent", "Leave"):      # no working hours on these days
            rows.append((p["user_id"], status, None, None, note))
            continue
        try:
            start, end = clock(time_in), clock(time_out)
        except ValueError:
            errors.append(f"{p['name']}: enter time as HH:MM in 24 hour form, such as 09:30.")
            continue
        if start and end and end < start:
            errors.append(f"{p['name']}: time out is before time in.")
        rows.append((p["user_id"], status, start, end, note))
    if errors:
        for error in errors:
            st.error(error)
    elif not rows:
        st.warning("Choose the attendance for at least one employee.")
    else:
        hr.save_attendance(company_id, day, rows)
        st.success(f"Attendance saved for {len(rows)} employee(s) on {day:%d-%b-%Y}.")


def history_tab(company_id):
    people = {p["user_id"]: p for p in hr.staff(company_id, active_only=False)}
    if not people:
        st.info("Add employees first.")
        return
    today = today_ist()
    a, b, c = st.columns([3, 1.3, 1.3], vertical_alignment="bottom")
    person = a.selectbox("Employee", list(people), key="history_person",
                         format_func=lambda i: f"{people[i]['name']} (EMP{i:04d})")
    start = b.date_input("From", today.replace(day=1), max_value=today, key="history_from")
    end = c.date_input("To", today, max_value=today, key="history_to")
    holiday_list(company_id)
    if start > end:
        st.warning("The 'From' date must be on or before the 'To' date.")
        return
    if (end - start).days > 366:
        st.warning("Choose one year or less.")
        return

    joined = people[person]["joining_date"]
    dates = hr.working_days(max(start, joined) if joined else start, end,
                            {h["holiday_date"] for h in hr.holidays(company_id)})
    saved = {r["work_date"]: r for r in hr.attendance(company_id, start, end, person)}
    dates = [d for d in dates if saved.get(d, {}).get("status") != "Week off"]
    if not dates:
        st.info("No working days between these dates.")
        return
    rows = [{"Date": f"{d:%d-%b-%Y}", "Day": f"{d:%A}",
             "Attendance": saved.get(d, {}).get("status") or "Not marked",
             "Time in": saved.get(d, {}).get("check_in") or "-",
             "Time out": saved.get(d, {}).get("check_out") or "-"} for d in reversed(dates)]
    marks = [r["Attendance"] for r in rows]
    st.caption(" · ".join([f"Working days: {len(rows)}"]
                          + [f"{m}: {marks.count(m)}" for m in [*MARKS, "Not marked"]]))
    list_view(rows, "history", "attendance", "Attendance", search=False, export=False)


def holiday_list(company_id):
    """Dates entered here are left out of the history. Sundays are always left out."""
    with st.expander("Holidays"):
        a, b, c = st.columns([1.3, 3, 1], vertical_alignment="bottom")
        day = a.date_input("Holiday date", today_ist(), key="holiday_day")
        name = b.text_input("Holiday name", max_chars=100, placeholder="e.g. Republic Day",
                            key="holiday_name").strip()
        if c.button("Add holiday", width="stretch"):
            if not name:
                st.warning("Enter the holiday name.")
            elif hr.add_holiday(company_id, day, name):
                st.rerun()
            else:
                st.warning("This date is already a holiday.")
        for h in hr.holidays(company_id):
            left, right = st.columns([5, 1], vertical_alignment="center")
            left.text(f"{h['holiday_date']:%d-%b-%Y}  {h['name']}")
            if right.button("Remove", key=f"holiday_{h['holiday_id']}", width="stretch"):
                hr.remove_holiday(company_id, h["holiday_id"])
                st.rerun()


def leave_table(rows, key):
    table = pd.DataFrame([{"Employee": r["name"], "Type": r["leave_type"], "From": r["from_date"],
                           "To": r["to_date"], "Days": r["days"], "Reason": r["reason"] or "-",
                           "Status": r["status"], "Note": r["decision_note"] or "-"} for r in rows])
    if table.empty:
        st.info("No leave requests.")
        return
    list_view(table, f"leave_{key}", "leave_requests", "Leave requests", export=False)


def apply_form(company_id, people, key):
    """people is {user_id: name}: who this user may apply for. The owner decides on the request."""
    with st.form(f"apply_{key}"):
        person = st.selectbox("Employee", list(people), format_func=people.get, key=f"who_{key}")
        a, b, c = st.columns(3)
        kind = a.selectbox("Leave type", list(hr.LEAVE_LIMITS), key=f"kind_{key}")
        start = b.date_input("From", today_ist(), key=f"start_{key}")
        end = c.date_input("To", today_ist(), key=f"end_{key}")
        reason = st.text_area("Reason *", max_chars=300, key=f"why_{key}").strip()
        if st.form_submit_button("Send for approval", type="primary"):
            if not reason:
                st.warning("Enter the reason.")
                return
            saved, message = hr.apply_leave(company_id, person, kind, start, end, reason)
            (st.success if saved else st.error)("Leave request sent for approval." if saved else message)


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
    apply_form(company_id, people, "owner")


def can_apply_for_others(role):
    return bool(re.search(r"\b(manager|hr)\b", role or "", re.IGNORECASE))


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
    for news in hr.leave_news(company_id, me):
        with st.container(border=True):
            text, button = st.columns([5, 1], vertical_alignment="center")
            text.text(("✅ " if news["status"] == "Approved" else "❌ ") + news["message"])
            button.button("Mark as read", key=news["key"], on_click=reports_db.mark,
                          args=(company_id, me, [news["key"]]), width="stretch")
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
        people = {me: "Myself"}
        if can_apply_for_others(user["role"]):      # for employees who cannot log in
            people.update({p["user_id"]: p["name"] for p in hr.staff(company_id)
                           if not p["username"] and p["user_id"] != me})
        apply_form(company_id, people, "me")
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