import streamlit as st
from database.auth_db import add_employee, get_employees, update_employee, delete_employee
from utils.notifications import set_timed_success, show_timed_success

ROLES = ["Manager", "Sales Person", "Purchase Person", "Store Keeper"]


def employees_page(company_id):
    # title on the left, Add button on the right
    left, right = st.columns([4, 1])
    left.title("👥 Employees")
    if right.button("➕ Add Employee", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "employee")
    employees = get_employees(company_id)

    # three summary cards
    offline = len([e for e in employees if e["role"] == "Store Keeper"])
    col1, col2, col3 = st.columns(3)
    col1.metric("Total", len(employees), border=True)
    col2.metric("With login", len(employees) - offline, border=True)
    col3.metric("Offline", offline, border=True)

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


@st.dialog("Add Employee")
def add_popup(company_id):
    role = st.selectbox("Role", ROLES, key="new_role")
    name = st.text_input("Name").strip()
    phone = st.text_input("Phone").strip()

    username, password = None, None
    if role != "Store Keeper":
        username = st.text_input("Username").strip()
        password = st.text_input("Password", type="password")

    if st.button("Save", type="primary"):
        if not name or not phone:
            st.warning("Enter name and phone.")
        elif role != "Store Keeper" and (not username or not password):
            st.warning("Enter username and password.")
        elif add_employee(company_id, name, phone, role, username, password):
            set_timed_success(st, "employee", f"{name} added.")
        else:
            st.error("Could not add. The username may already exist.")

@st.dialog("Employee Details")
def view_popup(e):
    st.write(f"**Name:** {e['name'] or '-'}")
    st.write(f"**Phone:** {e['phone'] or '-'}")
    st.write(f"**Role:** {e['role']}")
    st.write(f"**Username:** {e['username'] or 'No login'}")
    st.write(f"**Joined:** {e['created_date']:%d %b %Y}")


@st.dialog("Edit Employee")
def edit_popup(company_id, e):
    key = e["user_id"]
    current = ROLES.index(e["role"]) if e["role"] in ROLES else 0

    role = st.selectbox("Role", ROLES, index=current, key=f"role_{key}")
    name = st.text_input("Name", e["name"] or "", key=f"name_{key}").strip()
    phone = st.text_input("Phone", e["phone"] or "", key=f"phone_{key}").strip()

    username, password = None, ""
    if role != "Store Keeper":
        username = st.text_input("Username", e["username"] or "", key=f"user_{key}").strip()
        password = st.text_input("New password (empty = keep old)", type="password", key=f"pass_{key}")

    if st.button("Save Changes", type="primary"):
        if not name or not phone:
            st.warning("Enter name and phone.")
        elif role != "Store Keeper" and not username:
            st.warning("Enter a username.")
        elif role != "Store Keeper" and not e["username"] and not password:
            st.warning("Set a password for this new login.")
        elif update_employee(company_id, key, name, phone, role, username, password):
            set_timed_success(st, "employee", "Employee updated.")
        else:
            st.error("Could not update. The username may already exist.")

@st.dialog("Delete Employee")
def delete_popup(company_id, e):
    st.write(f"Delete **{e['name'] or e['username']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if delete_employee(company_id, e["user_id"]):
            set_timed_success(st, "employee", "Employee deleted.")
        else:
            st.error("Could not delete.")