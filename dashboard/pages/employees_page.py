import streamlit as st
from database.access_db import get_user, save_access, add_log, get_log
from utils.access import PAGE_ACTIONS, ROLE_DEFAULTS
from database.auth_db import add_employee, get_employees, update_employee, delete_employee
from utils.notifications import set_timed_success, show_timed_success
from datetime import date

ROLES = ["Manager", "Sales Person", "Purchase Person", "Store Keeper"]


def employees_page(company_id):
    # title on the left, Add button on the right
    left, right = st.columns([4, 1])
    left.title("👥 Employees")
    if right.button("➕ Add Employee", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "employee")
    employees = get_employees(company_id)

    # search and filter
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search name or phone").strip().lower()
    role = col2.selectbox("Role", ["All"] + ROLES)

    shown = [e for e in employees
             if search in f"{e['name'] or ''} {e['phone'] or ''}".lower()
             and role in ("All", e["role"])]

    if not shown:
        st.info("No employees found.")
        return
    
    widths = [3, 2, 2, 1, 1, 1]
    header = st.columns(widths)

    for column, title in zip(header, ["Name", "Phone", "Role", "View", "Edit", "Delete"]):
        column.markdown(f"**{title}**")

    for e in shown:
        row = st.columns(widths)
        row[0].write(e["name"] or e["username"])
        row[1].write(e["phone"] or "-")
        row[2].write(e["role"])

        key = e["user_id"]
        if row[3].button("👁️", key=f"view_{key}"):
            view_popup(e)
        if row[4].button("✏️", key=f"edit_{key}"):
            edit_popup(company_id, e)
        if row[5].button("🗑️", key=f"delete_{key}"):
            delete_popup(company_id, e)


@st.dialog("Add Employee", width="large")
def add_popup(company_id):
    employee_form(company_id, {})


@st.dialog("Edit Employee", width="large")
def edit_popup(company_id, e):
    employee_form(company_id, e)


def employee_form(company_id, e):
    key = e.get("user_id", "new")     # empty e means a new employee
    old = lambda field: e.get(field) or ""

    fixed = bool(e)       # name, gender and dates cannot change after adding
    saved = get_user(key) if e else {}
    saved = saved or {}
    st.caption("Fields marked * are required.")

    st.markdown("##### Personal details")
    c1, c2 = st.columns(2)
    name = c1.text_input("Full Name *", old("name"), key=f"name_{key}", disabled=fixed).strip()
    genders = ["", "Male", "Female", "Other"]
    gender = c2.selectbox("Gender", genders, index=genders.index(old("gender")), key=f"gender_{key}", disabled=fixed)
    dob = c1.date_input("Date of Birth", e.get("date_of_birth"), min_value=date(1950, 1, 1),
                        max_value=date.today(), key=f"dob_{key}", disabled=fixed)
    joined = c2.date_input("Joining Date", e.get("joining_date") or date.today(), key=f"join_{key}", disabled=fixed)

    st.markdown("##### Contact details")
    c1, c2 = st.columns(2)
    phone = c1.text_input("Phone *", old("phone"), max_chars=10, key=f"phone_{key}").strip()
    emergency = c2.text_input("Emergency Contact", old("emergency_contact"), max_chars=10, key=f"em_{key}").strip()
    email = c1.text_input("Email", old("email"), key=f"email_{key}").strip()
    city = c2.text_input("City", old("city"), key=f"city_{key}").strip()
    state = c1.text_input("State", saved.get("state") or "", key=f"state_{key}").strip()
    country = c2.text_input("Country", saved.get("country") or "India", key=f"country_{key}").strip()
    address = st.text_area("Address", old("address"), max_chars=255, key=f"address_{key}").strip()

    st.markdown("##### Job details")
    c1, c2 = st.columns(2)
    index = ROLES.index(e["role"]) if e.get("role") in ROLES else 0
    role = c1.selectbox("Role *", ROLES, index=index, key=f"role_{key}")
    salary = c2.number_input("Monthly Salary (₹)", min_value=0.0, step=500.0,
                             value=float(e.get("salary") or 0), key=f"salary_{key}")

    st.markdown("##### Login (leave empty if this person does not log in)")
    c1, c2 = st.columns(2)
    username = c1.text_input("Username", old("username"), key=f"user_{key}",
                             disabled=bool(e.get("username"))).strip() or None
    password = c2.text_input("Password (empty keeps the old one)", type="password", key=f"pass_{key}")

    st.markdown("##### Page access")
    current = saved.get("permissions")
    if current is None:
        current = ROLE_DEFAULTS.get(role, {})
    permissions = {}
    columns = st.columns(2)
    for n, (page, actions) in enumerate(PAGE_ACTIONS.items()):
        chosen = columns[n % 2].multiselect(page, actions, default=current.get(page, []), key=f"perm_{key}_{role}_{page}")
        if chosen:      # any action also needs to open the page
            permissions[page] = sorted(set(chosen) | {"View"})

    if st.button("Save Employee", type="primary", use_container_width=True, key=f"save_{key}"):
        if not name:
            st.warning("Enter the name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Phone must be 10 digits.")
        elif username and not e.get("username") and len(password) < 6:
            st.warning("Enter a password of at least 6 characters.")
        else:
            data = {"name": name, "phone": phone, "email": email, "gender": gender,
                    "date_of_birth": dob, "address": address, "city": city,
                    "emergency_contact": emergency, "joining_date": joined,
                    "salary": salary, "role": role, "username": username}

            if e:
                done = update_employee(company_id, key, data, password)
                user_id = key
            else:
                done = add_employee(company_id, data, password)
                # the new row has the highest number
                user_id = max((x["user_id"] for x in get_employees(company_id)), default=0)

            if not done:
                st.error("Could not save. The username may already exist.")
                return

            save_access(company_id, user_id, state, country, permissions)
            before = dict(e, state=saved.get("state"), country=saved.get("country"))
            after = dict(data, state=state, country=country)
            changes = [f"{f}: {before.get(f) or '-'} -> {after[f] or '-'}" for f in after
                       if e and str(before.get(f) or "") != str(after[f] or "")
                       and not (f == "salary" and float(before.get(f) or 0) == after[f])]
            if password and e:
                changes.append("password changed")
            if e and saved.get("permissions") != permissions:
                changes.append("page access changed")
            if changes or not e:
                add_log(company_id, user_id, st.session_state.user["username"],
                        "; ".join(changes) or "Employee added")
            set_timed_success(st, "employee", "Employee saved.")


@st.dialog("Employee Details", width="large")
def view_popup(e):
    company_id = st.session_state.user["company_id"]
    details = dict(e, **{f: (get_user(e["user_id"]) or {}).get(f) for f in ("state", "country")})
    for field, value in details.items():
        if field != "user_id":
            st.write(f"**{field.replace('_', ' ').title()}:** {value or '-'}")

    st.markdown("##### Edit history")
    history = get_log(company_id, e["user_id"])
    if history:
        st.dataframe([{"When": h["changed_at"], "Edited by": h["changed_by"], "What changed": h["details"]}
                      for h in history], hide_index=True)
    else:
        st.caption("No changes yet.")


@st.dialog("Delete Employee")
def delete_popup(company_id, e):
    st.write(f"Delete **{e['name'] or e['username']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if delete_employee(company_id, e["user_id"]):
            set_timed_success(st, "employee", "Employee deleted.")
        else:
            st.error("Could not delete.")