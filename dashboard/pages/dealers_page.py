import streamlit as st
from database.dealers_db import (add_dealer, delete_dealer, get_dealers, update_dealer, dealer_has_purchases)
from utils.notifications import set_timed_success, show_timed_success


def dealers_page(company_id):
    can_edit = st.session_state.user["role"] in ["Admin", "Manager"]

    left, right = st.columns([4, 1])
    left.title("🤝 Suppliers")
    if can_edit and right.button("➕ Add Supplier", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "dealer")
    dealers = get_dealers(company_id)
    categories = sorted({d["category"] for d in dealers if d["category"]})

    # search and filter
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search company, dealer, phone or item").strip().lower()
    category = col2.selectbox("Category", ["All"] + categories)

    shown = [d for d in dealers
             if search in f"{d['company_name']} {d['dealer_name'] or ''} {d['phone'] or ''} {d['items'] or ''}".lower()
             and category in ("All", d["category"])]

    if not shown:
        st.info("No suppliers found.")
        return

    widths = [3, 2, 2, 2, 1, 1, 1]
    titles = ["Company Name", "Supplier Name", "Category", "Phone", "View", "Edit", "Delete"]
    if not can_edit:
        widths, titles = widths[:5], titles[:5]

    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for d in shown:
        row = st.columns(widths)
        row[0].write(d["company_name"])
        row[1].write(d["dealer_name"] or "-")
        row[2].write(d["category"] or "-")
        row[3].write(d["phone"] or "-")

        key = d["dealer_id"]
        if row[4].button("👁️", key=f"view_{key}"):
            view_popup(d)
        if can_edit:
            if row[5].button("✏️", key=f"edit_{key}"):
                edit_popup(company_id, d)
            if row[6].button("🗑️", key=f"delete_{key}"):
                delete_popup(company_id, d)


@st.dialog("Add Supplier", width="large")
def add_popup(company_id):
    dealer_form(company_id, {})


@st.dialog("Edit Supplier", width="large")
def edit_popup(company_id, d):
    dealer_form(company_id, d)


def dealer_form(company_id, d):
    key = d.get("dealer_id", "new")     # "new" when adding
    old = lambda field: d.get(field) or ""

    company_name = st.text_input("Company Name *", old("company_name"), key=f"company_{key}").strip()
    dealer_name = st.text_input("Supplier Name *", old("dealer_name"), key=f"dealer_{key}").strip()
    phone = st.text_input("Phone No *", old("phone"), max_chars=10, key=f"phone_{key}").strip()
    gst = st.text_input("GST No", old("gst_number"), max_chars=15, key=f"gst_{key}").strip()
    address = st.text_area("Address", old("address"), key=f"address_{key}").strip()
    category = st.text_input("Category they sell *", old("category"), max_chars=50, key=f"category_{key}").strip().title()
    items = st.text_area("Things they sell * (e.g. Milk, Butter)", old("items"), max_chars=500, key=f"items_{key}").strip()

    if st.button("Save", type="primary", key=f"save_{key}"):
        if not (company_name and dealer_name and category and items):
            st.warning("Please fill all fields marked *.")
        elif not (phone.isdigit() and len(phone) == 10):
            st.warning("Phone must be 10 digits.")
        else:
            # email, city and state are not on the form, so keep the saved values
            values = (company_name, dealer_name, phone, old("email"), gst, address,
                      old("city"), old("state"), category, items)

            if d:
                saved = update_dealer(key, company_id, *values)
            else:
                saved = add_dealer(company_id, *values)

            if saved:
                set_timed_success(st, "dealer", "Supplier saved.")
            else:
                st.error("Could not save. This company may already exist.")


@st.dialog("Supplier Details")
def view_popup(d):
    for field, value in d.items():
        if field != "dealer_id":
            st.write(f"**{field.replace('_', ' ').title()}:** {value or '-'}")


@st.dialog("Delete Supplier")
def delete_popup(company_id, d):
    st.write(f"Delete **{d['company_name']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if dealer_has_purchases(company_id, d["dealer_id"]):
            st.error("You have purchases from this dealer, so it can't be deleted.")
        elif delete_dealer(d["dealer_id"], company_id):
            set_timed_success(st, "dealer", "Dealer deleted.")
        else:
            st.error("Could not delete.")