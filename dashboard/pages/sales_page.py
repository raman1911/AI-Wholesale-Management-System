import streamlit as st
from datetime import date

from database import (add_sale, get_products, get_sales_orders)

def sales_page():
    st.title("💰 Sales Management")

    user = st.session_state.get("user")
    company_id = user.get("company_id") if user else None

    if not company_id:
        st.warning("Company context is missing. Please login again.")
        return

    products = get_products(company_id)

    tab1, tab2 = st.tabs(["Sales Entry", "Sales History"])

    with tab1:
        if not products:
            st.warning("Please add products before creating sales.")

        else:
            with st.form("add_sales_form"):
                product_key = st.selectbox(
                    "Product",
                    [
                        f"{p['product_id']} - {p['product_name']}"
                        for p in products
                    ]
                )

                customer_name = st.text_input("Customer Name")
                customer_phone = st.text_input("Customer Phone")
                quantity = st.number_input("Quantity", min_value=1, step=1, value=1)
                selling_price = st.number_input( "Selling Price", min_value=0.0, step=0.01, format="%.2f")

                total_amount = quantity * selling_price
                st.info(f"Total Amount: ₹ {total_amount:,.2f}")

                sale_date = st.date_input("Sale Date", value=date.today())

                submitted = st.form_submit_button("Complete Sale")

            if submitted:
                selected_product_id = int(product_key.split(" - ")[0])
                selected_product_name = (product_key.split(" - ")[1])

                if not customer_name.strip():
                    st.warning("Customer Name is required.")

                elif quantity <= 0:
                    st.warning("Quantity must be greater than zero.")

                elif selling_price <= 0:
                    st.warning("Selling price must be greater than zero.")

                else:
                    sale = add_sale(
                        company_id,
                        selected_product_id,
                        customer_name.strip(),
                        customer_phone.strip(),
                        quantity,
                        selling_price,
                        sale_date
                    )

                    if sale:
                        st.session_state.generated_bill = {
                            "bill_number": sale["bill_number"],
                            "customer_name": customer_name,
                            "customer_phone": customer_phone,
                            "product_name": selected_product_name,
                            "quantity": quantity,
                            "selling_price": selling_price,
                            "total_amount": sale["total_amount"],
                            "sale_date": sale_date
                        }

                        st.success(f"Sale completed successfully. Bill No: {sale['bill_number']}")
                        st.rerun()

                    elif sale == "INSUFFICIENT_STOCK":
                        st.error("Not enough stock available.")

                    else:
                        st.error("Unable to complete sale.")

        if "generated_bill" in st.session_state:
            st.divider()
            st.header("🧾 Generated Invoice")

            bill = st.session_state.generated_bill

            st.write("AI Wholesale Management System")
            st.write("--------------------------------")

            col1, col2 = st.columns(2)

            with col1:
                st.write("Bill Number:", bill["bill_number"])
                st.write("Customer Name:", bill["customer_name"])
                st.write("Customer Phone:", bill["customer_phone"])

            with col2:
                st.write("Sale Date:", bill["sale_date"])
                st.write("Product:", bill["product_name"])

            st.divider()

            invoice_data = {
                "Product": [bill["product_name"]],
                "Quantity": [bill["quantity"]],
                "Selling Price": [bill["selling_price"]],
                "Total Amount": [bill["total_amount"]]
            }

            st.table(invoice_data)
            st.success(f"Total Payable Amount: ₹ {bill['total_amount']:,.2f}")

            if st.button("Clear Invoice"):
                del st.session_state.generated_bill
                st.rerun()

    with tab2:
        search = st.text_input(
            "Search sales by bill number, customer name, phone, or product",
            key="sales_search"
        )

        sales_orders = get_sales_orders(
            company_id,
            search=search
        )

        if sales_orders:
            st.dataframe(sales_orders, use_container_width=True)

        else:
            st.info("No sales records found.")