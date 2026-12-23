import streamlit as st
from database.dealers_db import (add_dealer, delete_dealer, get_dealers, update_dealer)
from utils.notifications import set_timed_success, show_timed_success

def dealers_page(comapny_id):
    st.title("🤝 Dealers Management")

    user = st.session_state.get("user")
    resolved_company_id = comapny_id if comapny_id is not None else (user.get("company_id") if user else None)

    if not resolved_company_id:
        st.warning("Company context is missing. Please login again.")
        return

    company_id = resolved_company_id
    show_timed_success(st, "dealer")
    dealers = get_dealers(company_id)

    tab1, tab2, tab3, tab4 = st.tabs(
        ["Add Dealer", "View Dealers", "Update Dealer", "Delete Dealer"]
    )

    with tab1:
        if st.session_state.pop("reset_dealer_form", False):
            st.session_state.dealer_name_field = ""
            st.session_state.dealer_contact_person_field = ""
            st.session_state.dealer_phone_field = ""
            st.session_state.dealer_email_field = ""
            st.session_state.dealer_gst_number_field = ""
            st.session_state.dealer_address_field = ""
            st.session_state.dealer_city_field = ""
            st.session_state.dealer_state_field = ""

        with st.form("add_dealer_form"):
            dealer_name = st.text_input("Dealer Name", key="dealer_name_field")
            contact_person = st.text_input("Contact Person", key="dealer_contact_person_field")
            phone = st.text_input("Phone", key="dealer_phone_field")
            email = st.text_input("Email", key="dealer_email_field")
            gst_number = st.text_input("GST Number", key="dealer_gst_number_field")
            address = st.text_area("Address", key="dealer_address_field")
            city = st.text_input("City", key="dealer_city_field")
            state = st.text_input("State", key="dealer_state_field")
            submitted = st.form_submit_button("Add Dealer")

        if submitted:
            if not dealer_name.strip():
                st.warning("Dealer Name is required.")
            else:
                dealer_id = add_dealer(
                    company_id,
                    dealer_name.strip(),
                    contact_person.strip(),
                    phone.strip(),
                    email.strip(),
                    gst_number.strip(),
                    address.strip(),
                    city.strip(),
                    state.strip(),
                )
                if dealer_id:
                    st.session_state.reset_dealer_form = True
                    set_timed_success(st, "dealer", "Dealer added successfully.")

                else:
                    st.error("Dealer already exists or unable to add dealer.")

    with tab2:
        view_query = st.text_input("Search dealers by name, contact person, or email", key="view_dealer_search")
        filtered_dealers = get_dealers(company_id, search=view_query) if view_query else dealers

        if filtered_dealers:
            display_dealers = [{
                "S.No.": i,
                "Dealer Name": d["dealer_name"],
                "Contact Person": d.get("contact_person", ""),
                "Phone": d.get("phone", ""),
                "Email": d.get("email", ""),
                "GST Number": d.get("gst_number", ""),
                "Address": d.get("address", ""),
                "City": d.get("city", ""),
                "State": d.get("state", "")
            } for i, d in enumerate(filtered_dealers, start=1)]

            st.dataframe(display_dealers, use_container_width=True, hide_index=True)
        else:
            st.info("No dealers found for your search.")

    with tab3:
        if not dealers:
            st.info("No dealers available yet. Add a dealer first.")

        else:
            if st.session_state.pop("reset_dealer_update_form", False):
                reset_dealer_id = st.session_state.pop("reset_dealer_update_id", None)
                if reset_dealer_id is not None:
                    for field in ("name", "contact_person", "phone", "email", "gst_number", "address", "city", "state"):
                        st.session_state.pop(f"update_dealer_{reset_dealer_id}_{field}", None)
                st.session_state.update_dealer_selection = ""

            dealer_choices = {f"{d['dealer_id']} - {d['dealer_name']}": d for d in dealers}
            selected_key = st.selectbox(
                "Select dealer to update",
                [""] + list(dealer_choices.keys()),
                format_func=lambda value: value or "Select a dealer",
                key="update_dealer_selection",
            )
            if selected_key:
                selected_dealer = dealer_choices[selected_key]
                dealer_id = selected_dealer["dealer_id"]

                with st.form("update_dealer_form"):
                    dealer_name = st.text_input("Dealer Name", value=selected_dealer["dealer_name"], key=f"update_dealer_{dealer_id}_name")
                    contact_person = st.text_input("Contact Person", value=selected_dealer.get("contact_person", ""), key=f"update_dealer_{dealer_id}_contact_person")
                    phone = st.text_input("Phone", value=selected_dealer.get("phone", ""), key=f"update_dealer_{dealer_id}_phone")
                    email = st.text_input("Email", value=selected_dealer.get("email", ""), key=f"update_dealer_{dealer_id}_email")
                    gst_number = st.text_input("GST Number", value=selected_dealer.get("gst_number", ""), key=f"update_dealer_{dealer_id}_gst_number")
                    address = st.text_area("Address", value=selected_dealer.get("address", ""), key=f"update_dealer_{dealer_id}_address")
                    city = st.text_input("City", value=selected_dealer.get("city", ""), key=f"update_dealer_{dealer_id}_city")
                    state = st.text_input("State", value=selected_dealer.get("state", ""), key=f"update_dealer_{dealer_id}_state")
                    submitted = st.form_submit_button("Update Dealer")

                if submitted:
                    updated = update_dealer(
                        dealer_id,
                        company_id,
                        dealer_name.strip(),
                        contact_person.strip(),
                        phone.strip(),
                        email.strip(),
                        gst_number.strip(),
                        address.strip(),
                        city.strip(),
                        state.strip(),
                    )
                    if updated:
                        st.session_state.reset_dealer_update_form = True
                        st.session_state.reset_dealer_update_id = dealer_id
                        set_timed_success(st, "dealer", "Dealer updated successfully.")
                    else:
                        st.error("Unable to update dealer.")
            else:
                st.info("Select a dealer to update.")

    with tab4:
        if not dealers:
            st.info("No dealers available yet. Add a dealer first.")
        else:
            if st.session_state.pop("reset_dealer_delete_form", False):
                st.session_state.delete_dealer_search = ""
                st.session_state.delete_dealer_selection = ""

            delete_query = st.text_input("Search dealer to delete", key="delete_dealer_search")
            delete_candidates = [
                d
                for d in dealers
                if not delete_query
                or delete_query.lower() in d["dealer_name"].lower()
                or delete_query.lower() in (d.get("email") or "").lower()
                or delete_query.lower() in (d.get("contact_person") or "").lower()
            ]

            delete_options = {f"{d['dealer_id']} - {d['dealer_name']}": d for d in delete_candidates}
            if delete_options:
                selected_key = st.selectbox(
                    "Choose dealer",
                    [""] + list(delete_options.keys()),
                    format_func=lambda value: value or "Select a dealer",
                    key="delete_dealer_selection",
                )
                if selected_key and st.button("Delete Dealer"):
                    deleted = delete_dealer(delete_options[selected_key]["dealer_id"], company_id)
                    if deleted:
                        st.session_state.reset_dealer_delete_form = True
                        set_timed_success(st, "dealer", "Dealer deleted successfully.")
                    else:
                        st.error("Unable to delete dealer.")
            else:
                st.info("No dealers found for your search.")    