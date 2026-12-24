import re

import streamlit as st
from database.auth_db import register_company


def registration_page():
    st.subheader("🏢 Company Registration")
    st.caption("Fields marked * are required.")

    st.markdown("**Company details**")
    c1, c2 = st.columns(2)
    company_name = c1.text_input("Company Name *").strip()
    owner_name = c2.text_input("Owner Name *").strip()

    business_type = c1.selectbox(
        "Business Type *",
        ["General Wholesale", "Grocery", "Electronics", "Medical", "Hardware", "Other"])
    if business_type == "Other":
        business_type = c2.text_input("Your Business Type *").strip().title()

    c1, c2 = st.columns(2)
    phone = c1.text_input("Phone Number *", max_chars=10).strip()
    email = c2.text_input("Email").strip()
    gst_number = c1.text_input("GST Number", max_chars=15).strip().upper()
    pincode = c2.text_input("Pincode", max_chars=6).strip()
    city = c1.text_input("City").strip()
    state = c2.text_input("State").strip()
    address = st.text_area("Address *").strip()

    st.markdown("**Owner account**")
    username = st.text_input("Create Username *").strip()
    c1, c2 = st.columns(2)
    password = c1.text_input("Create Password *", type="password",
                             help="At least 6 characters, with a letter and a number")
    confirm = c2.text_input("Confirm Password *", type="password")

    if st.button("Register Company", type="primary", use_container_width=True):
        errors = []

        if not (company_name and owner_name and business_type and address):
            errors.append("Fill in company name, owner, business type and address.")
        if not re.fullmatch(r"[6-9]\d{9}", phone):
            errors.append("Enter a valid 10-digit mobile number.")
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("Enter a valid email.")
        if gst_number and not re.fullmatch(r"[0-9A-Z]{15}", gst_number):
            errors.append("GST number must be 15 letters and digits.")
        if pincode and not re.fullmatch(r"\d{6}", pincode):
            errors.append("Pincode must be 6 digits.")
        if not re.fullmatch(r"\w{3,50}", username):
            errors.append("Username needs 3 or more letters or digits, with no spaces.")
        if len(password) < 6 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
            errors.append("Password needs 6 or more characters, with a letter and a number.")
        elif password != confirm:
            errors.append("Passwords do not match.")

        if errors:
            for error in errors:
                st.error(error)
        else:
            registered, message = register_company(
                company_name, owner_name, business_type, gst_number, phone, email,
                address, city, state, pincode, username, password)

            if registered:
                st.session_state["registered_message"] = message
                st.session_state["page"] = "login"
                st.rerun()
            else:
                st.error(message)