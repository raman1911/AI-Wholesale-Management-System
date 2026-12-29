import re

import streamlit as st

from database.auth_db import register_company
from utils.validators import EMAIL, MOBILE, password_problem, tax_id_problems


def pick(column, label, choices, custom=False):
    """custom=True also lets the user type a value that is not in the list."""
    value = column.selectbox(label, choices, index=None, accept_new_options=custom,
                             placeholder="Select or type your own" if custom else "Select")
    return value.strip() if value else value


def registration_page():
    st.subheader("🏢 Company Registration")

    st.markdown("#### Company Information")
    company = st.text_input("Company / Business Name *", placeholder="Enter registered business name").strip()
    c1, c2 = st.columns(2)
    business_type = pick(c1, "Business Type *", ["Proprietorship", "Partnership", "Private Limited", "LLP"], custom=True)
    industry = pick(c2, "Industry *", ["General Wholesale", "Grocery", "Electronics", "Medical", "Hardware"], custom=True)
    gst_status = pick(st, "GST Registration Status", ["Registered", "Unregistered", "Composition"])
    gstin = st.text_input("GSTIN (If applicable)", max_chars=15, placeholder="Enter 15-character GSTIN").strip().upper()
    pan = st.text_input("PAN Number (Optional)", max_chars=10, placeholder="Enter PAN").strip().upper()
    email = st.text_input("Business Email *", placeholder="company@example.com").strip()
    phone = st.text_input("Business Phone *", max_chars=10, placeholder="10-digit number").strip()

    st.markdown("##### Business Address")
    address = st.text_input("Address *", placeholder="Building, street, area").strip()
    c1, c2 = st.columns(2)
    city = c1.text_input("City *").strip()
    state = c2.text_input("State *").strip()
    pincode = c1.text_input("PIN Code *", max_chars=6, placeholder="6-digit PIN").strip()
    country = c2.text_input("Country", "India").strip()

    st.markdown("#### Administrator Information")
    owner = st.text_input("Owner Full Name *", placeholder="Enter full name").strip()
    c1, c2 = st.columns(2)
    mobile = c1.text_input("Mobile Number *", max_chars=10).strip()
    designation = pick(c2, "Designation", ["Owner", "Partner", "Director", "Manager"])
    owner_email = st.text_input("Personal Email *", placeholder="owner@example.com").strip()

    st.markdown("#### Login Information")
    username = st.text_input("Username *", placeholder="Choose a unique username").strip()
    login_email = st.text_input("Login Email *", placeholder="Enter login email").strip()
    password = st.text_input("Password *", type="password", help="6 or more characters, with a letter and a number")
    confirm = st.text_input("Confirm Password *", type="password")
    agreed = st.checkbox("I agree to the Terms & Conditions and Privacy Policy.")

    if not st.button("Register Company", type="primary", use_container_width=True):
        return

    errors = []
    if not agreed:
        errors.append("Tick the box to agree to the Terms & Conditions.")
    if not all((company, business_type, industry, address, city, state, owner)):
        errors.append("Please fill all fields marked *.")
    if len(business_type or "") > 100 or len(industry or "") > 50:
        errors.append("Business type can have up to 100 characters and industry up to 50.")
    if not (re.fullmatch(MOBILE, phone) and re.fullmatch(MOBILE, mobile)):
        errors.append("Enter valid 10-digit business and owner mobile numbers.")
    if not all(re.fullmatch(EMAIL, e) for e in (email, owner_email, login_email)):
        errors.append("Enter valid business, personal and login emails.")
    if any(len(x) > 100 for x in (company, owner, email, owner_email, login_email)):
        errors.append("Company name, owner name and emails can have up to 100 characters.")
    if any(len(x) > 50 for x in (city, state, country)):
        errors.append("City, state and country can have up to 50 characters.")
    errors += tax_id_problems(gst_status, gstin, pan)
    if not re.fullmatch(r"[1-9][0-9]{5}", pincode):
        errors.append("PIN Code must be 6 digits.")
    if not re.fullmatch(r"[A-Za-z0-9_]{3,50}", username):
        errors.append("Username needs 3 or more letters, digits or _, with no spaces.")
    problem = password_problem(password)
    if problem:
        errors.append(problem)
    elif password != confirm:
        errors.append("Passwords do not match.")

    if errors:
        for error in errors:
            st.error(error)
        return

    registered, message = register_company(
        company, owner, business_type, gstin, phone, email, address, city, state, pincode,
        username, password, industry=industry, gst_status=gst_status, pan_number=pan,
        country=country, owner_mobile=mobile, designation=designation,
        owner_email=owner_email, login_email=login_email)
    if not registered:
        st.error(message)
        return

    st.session_state["registered_message"] = message
    st.session_state["page"] = "login"
    st.rerun()