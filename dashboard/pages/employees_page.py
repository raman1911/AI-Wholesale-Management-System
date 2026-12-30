import json
import re
from datetime import date

import pandas as pd
import streamlit as st
from utils.lists import list_controls

from database.access_db import get_user, save_access, add_log, get_log
from database.auth_db import (add_employee, get_employees, update_employee, set_employee_status,
                              username_taken, login_email_taken,
                              get_company_details)
from utils.access import PAGE_ACTIONS, ROLE_DEFAULTS
from utils.notifications import set_timed_success, show_timed_success
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards
from database.billing_db import query_value

MOBILE = r"[6-9][0-9]{9}"
ROLES = ["Manager", "Sales Person", "Purchase Person", "Store Keeper"]
GENDERS = ["Male", "Female", "Other"]
DEPARTMENTS = ["Sales", "Purchase", "Store", "Accounts", "Administration", "Other"]
JOB_TYPES = ["Full-time", "Part-time", "Contract", "Intern"]
FREQUENCIES = ["Monthly", "Weekly", "Daily"]
METHODS = ["Cash", "Bank Transfer", "UPI", "Cheque"]
LEAVE_REASONS = ["Left the job", "Fired", "Contract ended", "Suspended", "Long leave"]
RETURN_REASONS = ["Rejoined", "Returned from leave", "Suspension ended", "Marked inactive by mistake"]

# name shown on the form : page name used in the app
MODULES = {"Dashboard": "Home", "Products": "Products", "Suppliers": "Suppliers",
           "Purchases": "Purchase", "Sales": "Sales", "Customers": "Customers", "Reports": "Reports",
           "Business Analytics": "Business Analytics",
           "Company Settings": "Company Settings", "Deactivate Account": "Deactivate Account"}


def employee_id(user_id):
    return f"EMP{user_id:04d}"


def employees_page_content(company_id):
    # title on the left, Add button on the right
    left, right = st.columns([4, 1])
    left.title("👥 Employees")
    if right.button("➕ Add Employee", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "employee")
    employees = get_employees(company_id)

    # search and filter
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search ID, name or phone").strip().lower()
    custom_roles = sorted({e["role"] for e in employees if e["role"]} - set(ROLES))
    role = col2.selectbox("Designation", ["All"] + ROLES + custom_roles)

    shown = [e for e in employees
             if search in f"{employee_id(e['user_id'])} {e['name'] or ''} {e['phone'] or ''}".lower()
             and role in ("All", e["role"])]

    if not shown:
        st.info("No employees found.")
        return

    shown.sort(key=lambda e: e["is_active"] == 0)    # current employees first
    order, _, _ = list_controls(pd.DataFrame([{"ID": employee_id(e["user_id"]), "Name": e["name"], "Phone": e["phone"] or "-",
                                "Designation": e["role"] or "-",
                                "Status": "Inactive" if e["is_active"] == 0 else "Active"} for e in shown]),
                 "employees", "employees", "Employees")
    shown = [shown[i] for i in order]
    working = [e for e in shown if e["is_active"] != 0]
    former = [e for e in shown if e["is_active"] == 0]

    widths = [3, 4, 3, 3, 2, 2, 2]
    titles = ["ID", "Name", "Phone", "Designation", "View", "Edit", "Change"]
    if working:
        for column, title in zip(st.columns(widths), titles):
            column.markdown(f"**{title}**")

    for e in working:
        row = st.columns(widths)
        key = e["user_id"]
        show_basic(row, e)
        if row[4].button("👁️", key=f"view_{key}"):
            view_popup(company_id, e)
        if row[5].button("✏️", key=f"edit_{key}"):
            edit_popup(company_id, e)
        if row[6].button("🔄", key=f"status_{key}", help="Change status"):
            status_popup(company_id, e)

    if not former:
        return

    st.divider()
    st.subheader("No Longer Employees")
    for column, title in zip(st.columns(widths), titles[:4] + ["", "", "Change"]):
        column.markdown(f"**{title}**")

    for e in former:
        row = st.columns(widths)
        show_basic(row, e)
        # kept so a person who returns can be made active again
        if row[6].button("🔄", key=f"status_{e['user_id']}", help="Change status"):
            status_popup(company_id, e)


def show_basic(row, e):
    row[0].write(employee_id(e["user_id"]))
    row[1].write(e["name"])
    row[2].write(e["phone"] or "-")
    row[3].write(e["role"] or "-")


@st.dialog("Add New Employee", width="large")
def add_popup(company_id):
    employee_form(company_id, {})


@st.dialog("Edit Employee", width="large")
def edit_popup(company_id, e):
    employee_form(company_id, e)


def access_text(permissions):
    """{'Home': ['View']} -> 'Dashboard (View)'"""
    names = {page: label for label, page in MODULES.items()}
    return ", ".join(f"{names.get(page, page)} ({', '.join(actions).replace('Delete', 'Change status')})"
                     for page, actions in (permissions or {}).items())


def history_rows(history):
    rows = []
    for h in history:
        try:
            changes = json.loads(h["details"])
        except (ValueError, TypeError):
            changes = [[h["details"], "-", "-"]]      # plain text entry, e.g. from Settings
        for what, before, after in changes:
            if what in ("Reason", "Description", "Employee added"):
                continue
            rows.append({"What changed": what, "From": before, "To": after, "Changed by": h["changed_by"],
                         "Date": f"{h['changed_at']:%d-%b-%Y}"})
    # nothing edited yet: show one empty row
    return rows or [dict.fromkeys(("What changed", "From", "To", "Changed by", "Date"), "-")]


@st.dialog("Employee Details", width="large")
def view_popup(company_id, e):
    permissions = (get_user(e["user_id"]) or {}).get("permissions")
    if permissions is None:
        permissions = ROLE_DEFAULTS.get(e["role"], {})

    rows = [("Employee ID", employee_id(e["user_id"])), ("Name", e["name"]),
            ("Date of Birth", e["date_of_birth"]), ("Gender", e["gender"]),
            ("Mobile Number", e["phone"]), ("Alternate Number", e["alternate_number"]),
            ("Email Address", e["email"]), ("Residential Address", e["address"]),
            ("Joining Date", e["joining_date"]), ("Department", e["department"]),
            ("Designation", e["role"]), ("Employment Type", e["employment_type"]),
            ("Reporting Manager", manager_label(company_id, e["reporting_manager"], get_employees(company_id))),
            ("Monthly Salary", f"₹{float(e['salary']):,.2f}" if e["salary"] else None),
            ("Payment Frequency", e["payment_frequency"]), ("Payment Method", e["payment_method"]),
            ("App Access", "On" if e["username"] else "Off")]
    if e["username"]:
        rows += [("Username", e["username"]), ("Login Email", e["login_email"]),
                 ("Module Access", access_text(permissions))]
    rows += [("Emergency Contact Name", e["emergency_name"]),
             ("Emergency Contact Number", e["emergency_contact"]), ("Notes", e["notes"])]
    for title, value in rows:
        if value not in (None, ""):
            st.write(f"**{title}:** {value}")

    st.divider()
    st.markdown("##### Update history")
    st.table(history_rows(get_log(company_id, e["user_id"])))


def manager_label(company_id, name, employees):
    """'Owner' or a name -> 'Person Name (Designation)'."""
    if not name:
        return None
    if name == "Owner":
        owner = (get_company_details(company_id) or {}).get("owner_name")
        return f"{owner} (Owner)" if owner else "Owner"
    role = next((x["role"] for x in employees if x["name"] == name), None)
    return f"{name} ({role})" if role else name


def select(column, label, choices, value, key, disabled=False, custom=False):
    """custom=True also lets the user type a value that is not in the list."""
    if custom and value and value not in choices:
        choices = choices + [value]
    index = choices.index(value) if value in choices else None
    return column.selectbox(label, choices, index=index, key=key, disabled=disabled,
                            placeholder="Select or type" if custom else "Select",
                            accept_new_options=custom)


def employee_form(company_id, e):
    user_id = e.get("user_id")
    key = f"form_{user_id or 'new'}"
    saved = (get_user(user_id) or {}) if e else {}
    old = lambda field: e.get(field) or ""
    # when editing, personal and employment details are locked (except reporting manager)
    locked = bool(e)

    if locked:
        st.caption("Personal and employment details cannot be changed, except the reporting manager.")
    st.markdown("#### Personal Information")
    c1, c2 = st.columns(2)
    first_name = c1.text_input("First Name *", old("first_name"), max_chars=50, placeholder="First name",
                               key=f"first_{key}", disabled=locked).strip()
    last_name = c2.text_input("Last Name", old("last_name"), max_chars=49, placeholder="Last name",
                              key=f"last_{key}", disabled=locked).strip()
    dob = c1.date_input("Date of Birth", e.get("date_of_birth"), min_value=date(1950, 1, 1),
                        max_value=date.today(), key=f"dob_{key}", disabled=locked)
    gender = select(c2, "Gender", GENDERS, e.get("gender"), f"gender_{key}", locked)
    st.divider()

    st.markdown("#### Contact Information")
    c1, c2 = st.columns(2)
    phone = c1.text_input("Mobile Number *", old("phone"), max_chars=10, placeholder="10-digit number",
                          key=f"phone_{key}").strip()
    alternate = c2.text_input("Alternate Number", old("alternate_number"), max_chars=10, placeholder="Optional",
                              key=f"alt_{key}").strip()
    email = st.text_input("Email Address", old("email"), max_chars=100, placeholder="employee@example.com",
                          key=f"email_{key}").strip()
    address = st.text_area("Residential Address", old("address"), max_chars=255,
                           placeholder="Enter complete address", key=f"address_{key}").strip()
    st.divider()

    st.markdown("#### Employment Details")
    c1, c2 = st.columns(2)
    c1.text_input("Employee ID *", employee_id(user_id) if user_id else "", placeholder="Auto-generated",
                  key=f"id_{key}", disabled=True)
    joined = c2.date_input("Joining Date *", e.get("joining_date"), min_value=date(1970, 1, 1),
                           key=f"join_{key}", disabled=locked)
    department = select(c1, "Department *", DEPARTMENTS, e.get("department"), f"dept_{key}", locked, custom=True)
    # designation is also the employee's role, so it decides the default page access
    role = (select(c2, "Designation *", ROLES, e.get("role"), f"desig_{key}", locked, custom=True) or "").strip()
    role = next((r for r in ROLES if r.lower() == role.lower()), role) or None
    job_type = select(c1, "Employment Type", JOB_TYPES, e.get("employment_type"), f"type_{key}", locked)

    employees = get_employees(company_id)
    managers = ["Owner"] + [x["name"] for x in employees
                            if "manager" in (x["role"] or "").lower() and x["user_id"] != user_id
                            and x["is_active"] != 0 and x["name"]]
    current_manager = e.get("reporting_manager")
    if current_manager and current_manager not in managers:
        managers.append(current_manager)
    labels = {name: manager_label(company_id, name, employees) for name in managers}
    manager = c2.selectbox("Reporting Manager", managers, format_func=labels.get, placeholder="Select",
                           index=managers.index(current_manager) if current_manager else None,
                           key=f"manager_{key}")
    st.divider()

    st.markdown("#### Salary Information")
    c1, c2 = st.columns(2)
    salary = c1.number_input("Monthly Salary (₹)", min_value=0.0, max_value=99999999.0, step=500.0,
                             value=float(e.get("salary") or 0), key=f"salary_{key}")
    frequency = select(c2, "Payment Frequency", FREQUENCIES, e.get("payment_frequency"), f"freq_{key}", custom=True)
    method = select(st, "Salary Payment Method", METHODS, e.get("payment_method"), f"method_{key}")
    st.divider()

    left, right = st.columns([3, 1])
    left.markdown("#### Login Information")
    access = right.toggle("App access", value=bool(e.get("username")) if e else True,
                          key=f"access_{key}")
    username, login_email, password = None, "", ""
    if access:
        username = st.text_input("Username *", old("username"), max_chars=50, placeholder="Create username",
                                 key=f"user_{key}", disabled=bool(e.get("username"))).strip() or None
        login_email = st.text_input("Login Email *", old("login_email"), max_chars=100,
                                    placeholder="Employee login email", key=f"login_{key}").strip()
        new_login = not e.get("username")
        password = st.text_input("Temporary Password *" if new_login else "New Password (empty keeps the old one)",
                                 type="password", placeholder="At least 6 characters", key=f"pass_{key}")
        st.caption("Ask the employee to change this password from Settings after the first login.")
    else:
        st.info("This employee cannot log in to the application.")
    st.divider()

    # with app access off the block is hidden and the saved permissions are kept
    ticked, payments, permissions = [], False, saved.get("permissions")
    if access:
        permissions = {}
        st.markdown("#### Permissions")
        current = saved.get("permissions")
        if current is None or role != e.get("role"):
            current = ROLE_DEFAULTS.get(role, {})

        st.markdown("**Module Access**")
        columns = st.columns(2)
        ticked = []
        for n, (label, page) in enumerate(MODULES.items()):
            if columns[n % 2].checkbox(label, value=page in current, key=f"mod_{key}_{role}_{page}"):
                ticked.append(page)

        has_payments = any("Payments" in actions for actions in current.values())
        payments = columns[1].checkbox("Payments", value=has_payments, key=f"pay_{key}_{role}",
                                       help="Payments inside Sales and Purchases")

        with st.expander("What can they do in each module?"):
            for page in ticked:
                actions = [a for a in PAGE_ACTIONS[page] if a not in ("View", "Payments")]
                chosen = []
                if actions:
                    start = [a for a in current.get(page, actions) if a in actions]
                    chosen = st.multiselect(page, actions, default=start, key=f"act_{key}_{role}_{page}",
                                            format_func=lambda a: "Change status" if a == "Delete" else a)
                if payments and "Payments" in PAGE_ACTIONS[page]:
                    chosen = chosen + ["Payments"]
                permissions[page] = sorted(chosen + ["View"])
        st.divider()

    st.markdown("#### Additional Information")
    emergency_name = st.text_input("Emergency Contact Name", old("emergency_name"), max_chars=100,
                                   placeholder="Contact person", key=f"emname_{key}").strip()
    emergency = st.text_input("Emergency Contact Number", old("emergency_contact"), max_chars=10,
                              placeholder="Mobile number", key=f"em_{key}").strip()
    notes = st.text_area("Notes", old("notes"), max_chars=1000, placeholder="Additional employee details...",
                         key=f"notes_{key}").strip()

    st.divider()
    c1, c2 = st.columns(2)
    if c1.button("Cancel", use_container_width=True, key=f"cancel_{key}"):
        st.rerun()
    button = "Save Changes" if e else "Add Employee"
    if not c2.button(button, type="primary", use_container_width=True, key=f"save_{key}"):
        return

    errors = []
    if not e and not first_name:
        errors.append("Enter the first name.")
    if not re.fullmatch(MOBILE, phone):
        errors.append("Enter a valid 10-digit mobile number.")
    for number in (alternate, emergency):
        if number and not re.fullmatch(MOBILE, number):
            errors.append("Enter valid 10-digit alternate and emergency numbers.")
            break
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        errors.append("Enter a valid email address.")
    if not e and not joined:
        errors.append("Select the joining date.")
    if not e and not (department and role):
        errors.append("Select the department and designation.")
    if role and role.lower() in ("admin", "owner"):
        errors.append("Admin and Owner cannot be used as an employee designation.")
    for label, value in (("Department", department), ("Designation", role), ("Payment frequency", frequency)):
        limit = 50 if label == "Department" else 20
        if value and len(value) > limit:
            errors.append(f"{label} can have up to {limit} characters.")
    if access:
        if not username:
            errors.append("Enter a username.")
        elif not e.get("username") and not re.fullmatch(r"\w{3,50}", username):
            errors.append("Username needs 3 or more letters, digits or _, with no spaces.")
        elif not e.get("username") and username_taken(username, user_id or 0):
            errors.append("This username already exists.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", login_email):
            errors.append("Enter a valid login email.")
        elif login_email_taken(login_email, user_id or 0):
            errors.append("This login email is already used.")
        if (password or not e.get("username")) and len(password) < 6:
            errors.append("Enter a password of at least 6 characters.")
    if len(password.encode()) > 72:
        errors.append("Password is too long. Use 72 characters or fewer.")
    if payments and not ("Sales" in ticked or "Purchase" in ticked):
        errors.append("Payments needs Sales or Purchases to be ticked.")

    if errors:
        for error in errors:
            st.error(error)
        return

    data = {
        "name": e.get("name") or f"{first_name} {last_name}".strip(),
        "first_name": first_name, "last_name": last_name, "phone": phone, "alternate_number": alternate,
        "email": email or None, "gender": gender, "date_of_birth": dob, "address": address, "city": e.get("city"),
        "emergency_name": emergency_name, "emergency_contact": emergency, "joining_date": joined,
        "department": department, "designation": role, "employment_type": job_type,
        "reporting_manager": manager, "salary": salary, "payment_frequency": frequency,
        "payment_method": method, "login_email": login_email or None, "notes": notes,
        "is_active": 0 if e.get("is_active") == 0 else 1, "role": role, "username": username,
    }

    if e:
        done = update_employee(company_id, user_id, data, password)
    else:
        user_id = add_employee(company_id, data, password)
        done = bool(user_id)

    if not done:
        st.error("Could not save the employee. Please try again.")
        return

    # state and country are filled by the employee in Settings
    failed = []
    if not save_access(company_id, user_id, saved.get("state"), saved.get("country") or "India", permissions):
        failed.append("page access")

    changes = []      # each one is [what, from, to]
    if e:
        for field, value in data.items():
            if field in ("name", "role"):      # same as first/last name and designation
                continue
            before = e.get(field)
            if field == "salary":
                before = float(before or 0)
            if field == "is_active":
                before, value = ("Inactive" if before == 0 else "Active"), ("Active" if value else "Inactive")
            if str(before or "") != str(value or ""):
                changes.append([field.replace("_", " ").title(), str(before or "-"), str(value or "-")])
        if password:
            changes.append(["Password", "-", "Changed"])
        if saved.get("permissions") != permissions:
            changes.append(["Module Access", access_text(saved.get("permissions")) or "-",
                            access_text(permissions) or "-"])
    else:
        changes.append(["Employee added", "-", "-"])

    if changes:
        add_log(company_id, user_id, st.session_state.user["username"], json.dumps(changes))
    message = "Employee saved."
    if failed:
        message = f"Employee saved, but not the {' or '.join(failed)}. Please edit and try again."
    set_timed_success(st, "employee", message)


@st.dialog("Change Employee Status")
def status_popup(company_id, e):
    active = e["is_active"] != 0
    current, new = ("Active", "Inactive") if active else ("Inactive", "Active")
    st.write(f"**{e['name']}** is **{current}**. Change to **{new}**.")

    key = f"{e['user_id']}_{new}"
    reason = st.selectbox("Reason *", LEAVE_REASONS if active else RETURN_REASONS, index=None,
                          placeholder="Select or type", accept_new_options=True, key=f"reason_{key}")
    note = st.text_area("Description", max_chars=500, placeholder="Write a brief note",
                        key=f"note_{key}").strip()

    if not st.button(f"Mark as {new}", type="primary", use_container_width=True, key=f"change_{key}"):
        return
    if not (reason or "").strip():
        st.error("Select or type a reason.")
        return

    if not set_employee_status(company_id, e["user_id"], not active):
        st.error("Could not change the status. Please try again.")
        return

    changes = [["Status", current, new], ["Reason", "-", reason.strip()]]
    if note:
        changes.append(["Description", "-", note])
    add_log(company_id, e["user_id"], st.session_state.user["username"], json.dumps(changes))
    set_timed_success(st, "employee", f"{e['name']} is now {new}.")


def summary_cards(company_id):
    base = "SELECT COUNT(*) AS n FROM users WHERE company_id=%s AND role<>'Admin'"
    return [("Total employees", int(query_value(base, company_id))),
            ("Active employees", int(query_value(base + " AND COALESCE(is_active,1)=1", company_id))),
            ("Inactive employees", int(query_value(base + " AND is_active=0", company_id)))]


def employees_page(company_id):
    # imported here because hr_page's helpers also import from this package
    from dashboard.pages.hr_page import attendance_tab, leave_tab, payroll_tab

    header(company_id, "Employees", "Employee directory, attendance, leave and payroll.")
    kpi_cards(summary_cards(company_id))
    directory, attendance, leave, payroll = st.tabs(["Directory", "Attendance", "Leave", "Payroll"])
    with directory:
        employees_page_content(company_id)
    with attendance:
        attendance_tab(company_id)
    with leave:
        leave_tab(company_id)
    with payroll:
        payroll_tab(company_id)