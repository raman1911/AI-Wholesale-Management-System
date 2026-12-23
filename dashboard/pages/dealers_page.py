import streamlit as st
from database.dealers_db import (add_dealer, delete_dealer, get_dealers, update_dealer,
                                 dealer_has_purchases)
from utils.notifications import set_timed_success, show_timed_success


def dealers_page(company_id):
    can_edit = st.session_state.user["role"] in ["Admin", "Manager"]

    left, right = st.columns([4, 1])
    left.title("🤝 Dealers")
    if can_edit and right.button("➕ Add Dealer", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "dealer")
    dealers = get_dealers(company_id)

    # search and filter
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search name or phone").strip().lower()
    cities = sorted({d["city"] for d in dealers if d["city"]})
    city = col2.selectbox("City", ["All"] + cities)

    shown = [d for d in dealers
             if search in f"{d['dealer_name']} {d['phone'] or ''}".lower()
             and city in ("All", d["city"])]

    if not shown:
        st.info("No dealers found.")
        return

    widths = [3, 2, 2, 2, 1, 1, 1]
    titles = ["Dealer", "Contact", "Phone", "City", "View", "Edit", "Delete"]
    if not can_edit:
        widths, titles = widths[:5], titles[:5]

    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for d in shown:
        row = st.columns(widths)
        row[0].write(d["dealer_name"])
        row[1].write(d["contact_person"] or "-")
        row[2].write(d["phone"] or "-")
        row[3].write(d["city"] or "-")

        key = d["dealer_id"]
        if row[4].button("👁️", key=f"view_{key}"):
            view_popup(d)
        if can_edit:
            if row[5].button("✏️", key=f"edit_{key}"):
                edit_popup(company_id, d)
            if row[6].button("🗑️", key=f"delete_{key}"):
                delete_popup(company_id, d)


@st.dialog("Add Dealer", width="large")
def add_popup(company_id):
    dealer_form(company_id, {})


@st.dialog("Edit Dealer", width="large")
def edit_popup(company_id, d):
    dealer_form(company_id, d)


def dealer_form(company_id, d):
    key = d.get("dealer_id", "new")     # empty d means a new dealer
    old = lambda field: d.get(field) or ""

    c1, c2 = st.columns(2)
    name = c1.text_input("Dealer Name *", old("dealer_name"), key=f"name_{key}").strip()
    contact = c2.text_input("Contact Person", old("contact_person"), key=f"contact_{key}").strip()
    phone = c1.text_input("Phone *", old("phone"), max_chars=10, key=f"phone_{key}").strip()
    email = c2.text_input("Email", old("email"), key=f"email_{key}").strip()
    gst = c1.text_input("GST Number", old("gst_number"), max_chars=15, key=f"gst_{key}").strip()
    city = c2.text_input("City", old("city"), key=f"city_{key}").strip()
    state = c1.text_input("State", old("state"), key=f"state_{key}").strip()
    address = st.text_area("Address", old("address"), key=f"address_{key}").strip()

    if st.button("Save", type="primary", key=f"save_{key}"):
        if not name:
            st.warning("Enter the dealer name.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Phone must be 10 digits.")
        else:
            values = (name, contact, phone, email, gst, address, city, state)

            if d:
                saved = update_dealer(key, company_id, *values)
            else:
                saved = add_dealer(company_id, *values)

            if saved:
                set_timed_success(st, "dealer", "Dealer saved.")
            else:
                st.error("Could not save. This dealer may already exist.")


@st.dialog("Dealer Details")
def view_popup(d):
    for field, value in d.items():
        if field != "dealer_id":
            st.write(f"**{field.replace('_', ' ').title()}:** {value or '-'}")


@st.dialog("Delete Dealer")
def delete_popup(company_id, d):
    st.write(f"Delete **{d['dealer_name']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if dealer_has_purchases(company_id, d["dealer_id"]):
            st.error("You have purchases from this dealer, so it can't be deleted.")
        elif delete_dealer(d["dealer_id"], company_id):
            set_timed_success(st, "dealer", "Dealer deleted.")
        else:
            st.error("Could not delete.")