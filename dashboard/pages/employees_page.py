import streamlit as st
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

    st.markdown("**Personal details**")
    c1, c2 = st.columns(2)
    name = c1.text_input("Full Name *", old("name"), key=f"name_{key}").strip()
    genders = ["", "Male", "Female", "Other"]
    gender = c2.selectbox("Gender", genders, index=genders.index(old("gender")), key=f"gender_{key}")
    dob = c1.date_input("Date of Birth", e.get("date_of_birth"), min_value=date(1950, 1, 1),
                        max_value=date.today(), key=f"dob_{key}")

    st.markdown("**Contact details**")
    c1, c2 = st.columns(2)
    phone = c1.text_input("Phone *", old("phone"), max_chars=10, key=f"phone_{key}").strip()
    emergency = c2.text_input("Emergency Contact", old("emergency_contact"), max_chars=10, key=f"em_{key}").strip()
    email = c1.text_input("Email", old("email"), key=f"email_{key}").strip()
    city = c2.text_input("City", old("city"), key=f"city_{key}").strip()
    address = st.text_area("Address", old("address"), max_chars=255, key=f"address_{key}").strip()

    st.markdown("**Job details**")
    c1, c2, c3 = st.columns(3)
    index = ROLES.index(e["role"]) if e.get("role") in ROLES else 0
    role = c1.selectbox("Role *", ROLES, index=index, key=f"role_{key}")
    joined = c2.date_input("Joining Date", e.get("joining_date") or date.today(), key=f"join_{key}")
    salary = c3.number_input("Monthly Salary (₹)", min_value=0.0, step=500.0,
                             value=float(e.get("salary") or 0), key=f"salary_{key}")

    username, password = None, ""
    if role != "Store Keeper":
        st.markdown("**Login details**")
        c1, c2 = st.columns(2)
        username = c1.text_input("Username *", old("username"), key=f"user_{key}").strip()
        password = c2.text_input("Password (when editing, empty keeps old)",
                                 type="password", key=f"pass_{key}")

    if st.button("Save", type="primary", key=f"save_{key}"):
        if not name:
            st.warning("Enter the name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Phone must be 10 digits.")
        elif role != "Store Keeper" and not username:
            st.warning("Enter a username.")
        elif role != "Store Keeper" and not e.get("username") and not password:
            st.warning("Enter a password.")
        else:
            data = {"name": name, "phone": phone, "email": email, "gender": gender,
                    "date_of_birth": dob, "address": address, "city": city,
                    "emergency_contact": emergency, "joining_date": joined,
                    "salary": salary, "role": role, "username": username}

            if e:
                saved = update_employee(company_id, key, data, password)
            else:
                saved = add_employee(company_id, data, password)

            if saved:
                set_timed_success(st, "employee", "Employee saved.")
            else:
                st.error("Could not save. The username may already exist.")

@st.dialog("Employee Details")
def view_popup(e):
    for field, value in e.items():
        if field != "user_id":
            st.write(f"**{field.replace('_', ' ').title()}:** {value or '-'}")

@st.dialog("Delete Employee")
def delete_popup(company_id, e):
    st.write(f"Delete **{e['name'] or e['username']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if delete_employee(company_id, e["user_id"]):
            set_timed_success(st, "employee", "Employee deleted.")
        else:
            st.error("Could not delete.")