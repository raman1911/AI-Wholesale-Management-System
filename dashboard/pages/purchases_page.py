import streamlit as st
from datetime import date

from database import (add_purchase, get_dealers, get_products, get_purchase_orders)
from utils.notifications import set_timed_success, show_timed_success

def purchase_page(compaany_id):
    st.title("🛒 Purchase Management")

    user = st.session_state.get("user")
    resolved_company_id = compaany_id if compaany_id is not None else (user.get("company_id") if user else None)

    if not resolved_company_id:
        st.warning("Company context is missing. Please login again.")
        return

    company_id = resolved_company_id
    show_timed_success(st, "purchase")
    products = get_products(company_id)
    dealers = get_dealers(company_id)

    tab1, tab2 = st.tabs(["Purchase Entry", "Purchase History"])

    with tab1:
        if not products or not dealers:
            st.warning("Please add at least one product and one dealer before creating a purchase entry.")

        else:
            if st.session_state.pop("reset_purchase_form", False):
                st.session_state.purchase_bill_number = ""
                st.session_state.purchase_dealer_key = f"{dealers[0]['dealer_id']} - {dealers[0]['dealer_name']}"
                st.session_state.purchase_product_key = f"{products[0]['product_id']} - {products[0]['product_name']}"
                st.session_state.purchase_quantity = 1
                st.session_state.purchase_price = float(products[0].get("purchase_price") or 0.0)
                st.session_state.purchase_price_product_key = st.session_state.purchase_product_key
                st.session_state.purchase_date = date.today()

            if "purchase_bill_number" not in st.session_state:
                st.session_state.purchase_bill_number = ""
            if "purchase_dealer_key" not in st.session_state and dealers:
                st.session_state.purchase_dealer_key = f"{dealers[0]['dealer_id']} - {dealers[0]['dealer_name']}"
            if "purchase_product_key" not in st.session_state and products:
                st.session_state.purchase_product_key = f"{products[0]['product_id']} - {products[0]['product_name']}"
            if "purchase_quantity" not in st.session_state:
                st.session_state.purchase_quantity = 1
            if "purchase_date" not in st.session_state:
                st.session_state.purchase_date = date.today()

            product_key = st.selectbox(
                "Product",
                [f"{p['product_id']} - {p['product_name']}" for p in products],
                key="purchase_product_key",
            )
            selected_product = next(
                p for p in products
                if f"{p['product_id']} - {p['product_name']}" == product_key
            )
            if st.session_state.get("purchase_price_product_key") != product_key:
                st.session_state.purchase_price = float(selected_product.get("purchase_price") or 0.0)
                st.session_state.purchase_price_product_key = product_key
            elif "purchase_price" not in st.session_state:
                st.session_state.purchase_price = float(selected_product.get("purchase_price") or 0.0)

            with st.form("add_order_form"):
                bill_number = st.text_input("Bill Number", key="purchase_bill_number")
                dealer_key = st.selectbox(
                    "Dealer",
                    [f"{d['dealer_id']} - {d['dealer_name']}" for d in dealers],
                    key="purchase_dealer_key",
                )
                quantity = st.number_input("Quantity", min_value=1, step=1, value=st.session_state.purchase_quantity, key="purchase_quantity")
                purchase_price = st.number_input(
                    "Purchase Price",
                    min_value=0.0,
                    step=0.01,
                    format="%.2f",
                    key="purchase_price",
                )

                total_amount = quantity * purchase_price
                st.info(f"Total Amount: ₹ {total_amount:,.2f}")

                purchase_date = st.date_input("Purchase Date", value=st.session_state.purchase_date, key="purchase_date")

                submitted = st.form_submit_button("Add Purchase")

            if submitted:
                selected_product_id = int(product_key.split(" - ")[0])
                selected_dealer_id = int(dealer_key.split(" - ")[0])

                if not bill_number.strip():
                    st.warning("Bill Number is required.")

                elif quantity <= 0:
                    st.warning("Quantity must be greater than zero.")

                elif purchase_price <= 0:
                    st.warning("Purchase price must be greater than zero.")

                elif not any(p["product_id"] == selected_product_id for p in products):
                    st.error("Selected product is invalid or no longer exists. Please choose a valid product.")

                elif not any(d["dealer_id"] == selected_dealer_id for d in dealers):
                    st.error("Selected dealer is invalid or no longer exists. Please choose a valid dealer.")

                else:
                    purchase_id = add_purchase(
                        company_id,
                        selected_dealer_id,
                        selected_product_id,
                        bill_number.strip(),
                        quantity,
                        purchase_price,
                        purchase_date
                    )

                    if purchase_id:
                        st.session_state.reset_purchase_form = True
                        set_timed_success(st, "purchase", "Purchase order added successfully.")

                    elif purchase_id is False:
                        st.error("Bill number already exists.")

                    else:
                        st.error("Unable to add purchase order. Please check the product, dealer, and bill details and try again.")

    with tab2:
        view_query = st.text_input(
            "Search orders by bill number, dealer name, or product name",
            key="view_order_search"
        )

        purchase_orders = get_purchase_orders(
            company_id,
            search=view_query
        )

        if purchase_orders:
            display_orders = [{
                "S.No.": i,
                "Bill No": order.get("bill_number", ""),
                "Purchase Date": order.get("purchase_date", ""),
                "Quantity": order.get("quantity", 0),
                "Purchase Price": order.get("purchase_price", 0),
                "Total Amount": order.get("total_amount", 0),
                "Dealer Name": order.get("dealer_name", ""),
                "Product Name": order.get("product_name", "")
            } for i, order in enumerate(purchase_orders, start=1)]

            st.dataframe(display_orders, use_container_width=True, hide_index=True)

        else:
            st.info("No purchase orders found.")