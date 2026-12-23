import streamlit as st
from database.products_db import (add_product, delete_product, get_products, update_product, get_low_stock_products)
from utils.notifications import set_timed_success, show_timed_success

def products_page(comapany_id):
    st.title("📦Product Management")

    user = st.session_state.get("user")
    resolved_company_id = comapany_id if comapany_id is not None else (user.get("company_id") if user else None)

    if not resolved_company_id:
        st.warning("Company context is missing. Please login again.")
        return

    company_id = resolved_company_id
    show_timed_success(st, "product")
    low_stock = get_low_stock_products(company_id)

    if low_stock:
        st.warning(f"⚠️ {len(low_stock)} products are low in stock")

    products = get_products(company_id)

    tab1, tab2, tab3, tab4 = st.tabs(
        ["Add Product", "View Products", "Update Product", "Delete Product"]
    )

    with tab1:
        if st.session_state.pop("reset_product_form", False):
            st.session_state.product_name_field = ""
            st.session_state.product_category_field = ""
            st.session_state.product_brand_field = ""
            st.session_state.product_unit_field = ""
            st.session_state.product_purchase_price_field = 0.0
            st.session_state.product_selling_price_field = 0.0
            st.session_state.product_stock_quantity_field = 0
            st.session_state.product_minimum_stock_field = 0
            st.session_state.product_description_field = ""

        with st.form("add_product_form"):
            product_name = st.text_input("Product Name", key="product_name_field")
            category = st.text_input("Category", key="product_category_field")
            brand = st.text_input("Brand", key="product_brand_field")
            unit = st.text_input("Unit", key="product_unit_field")
            purchase_price = st.number_input("Purchase Price", min_value=0.0, step=0.01, format="%.2f", key="product_purchase_price_field")
            selling_price = st.number_input("Selling Price", min_value=0.0, step=0.01, format="%.2f", key="product_selling_price_field")
            stock_quantity = st.number_input("Stock Quantity", min_value=0, step=1, value=0, key="product_stock_quantity_field")
            minimum_stock = st.number_input("Minimum Stock", min_value=0, step=1, value=0, key="product_minimum_stock_field")
            description = st.text_area("Description", key="product_description_field")
            submitted = st.form_submit_button("Add Product")

        if submitted:
            if not product_name.strip():
                st.warning("Product Name is required.")
            else:
                product_id = add_product(
                    company_id,
                    product_name.strip(),
                    category.strip(),
                    brand.strip(),
                    unit.strip(),
                    purchase_price,
                    selling_price,
                    stock_quantity,
                    minimum_stock,
                    description.strip(),
                )
                if product_id:
                    st.session_state.reset_product_form = True
                    set_timed_success(st, "product", "Product added successfully.")
                else:
                    st.error("Product already exists or unable to add product.")

    with tab2:
        view_query = st.text_input("Search products by name, category, or brand", key="view_product_search")
        filtered_products = (get_products(company_id, search=view_query) 
        if view_query 
        else products)

        if filtered_products:
            display_products = [{
                "S.No.": i,
                "Product Name": p["product_name"],
                "Category": p["category"],
                "Brand": p["brand"],
                "Unit": p["unit"],
                "Purchase Price": p["purchase_price"],
                "Selling Price": p["selling_price"],
                "Stock Quantity": p["stock_quantity"],
                "Minimum Stock": p["minimum_stock"],
                "Description": p["description"]}
            for i, p in enumerate(filtered_products, start=1)]

            st.dataframe(display_products, use_container_width=True, hide_index=True)
        
        else:
            st.info("No products found for your search.")

    with tab3:
        if not products:
            st.info("No products available yet. Add a product first.")

        else:
            if st.session_state.pop("reset_product_update_form", False):
                reset_product_id = st.session_state.pop("reset_product_update_id", None)
                if reset_product_id is not None:
                    for field in ("name", "category", "brand", "unit", "purchase_price", "selling_price", "stock_quantity", "minimum_stock", "description"):
                        st.session_state.pop(f"update_product_{reset_product_id}_{field}", None)
                st.session_state.update_product_selection = ""

            product_choices = {f"{p['product_id']} - {p['product_name']}": p for p in products}
            selected_key = st.selectbox(
                "Select product to update",
                [""] + list(product_choices.keys()),
                format_func=lambda value: value or "Select a product",
                key="update_product_selection",
            )
            if selected_key:
                selected_product = product_choices[selected_key]
                product_id = selected_product["product_id"]

                with st.form("update_product_form"):
                    product_name = st.text_input("Product Name", value=selected_product["product_name"], key=f"update_product_{product_id}_name")
                    category = st.text_input("Category", value=selected_product.get("category", ""), key=f"update_product_{product_id}_category")
                    brand = st.text_input("Brand", value=selected_product.get("brand", ""), key=f"update_product_{product_id}_brand")
                    unit = st.text_input("Unit", value=selected_product.get("unit", ""), key=f"update_product_{product_id}_unit")
                    purchase_price = st.number_input(
                        "Purchase Price",
                        min_value=0.0,
                        step=0.01,
                        value=float(selected_product.get("purchase_price") or 0.0),
                        format="%.2f",
                        key=f"update_product_{product_id}_purchase_price",
                    )
                    selling_price = st.number_input(
                        "Selling Price",
                        min_value=0.0,
                        step=0.01,
                        value=float(selected_product.get("selling_price") or 0.0),
                        format="%.2f",
                        key=f"update_product_{product_id}_selling_price",
                    )
                    stock_quantity = st.number_input(
                        "Stock Quantity",
                        min_value=0,
                        step=1,
                        value=int(selected_product.get("stock_quantity") or 0),
                        key=f"update_product_{product_id}_stock_quantity",
                    )
                    minimum_stock = st.number_input(
                        "Minimum Stock",
                        min_value=0,
                        step=1,
                        value=int(selected_product.get("minimum_stock") or 0),
                        key=f"update_product_{product_id}_minimum_stock",
                    )
                    description = st.text_area("Description", value=selected_product.get("description", ""), key=f"update_product_{product_id}_description")
                    submitted = st.form_submit_button("Update Product")

                if submitted:
                    updated = update_product(
                        product_id,
                        company_id,
                        product_name.strip(),
                        category.strip(),
                        brand.strip(),
                        unit.strip(),
                        purchase_price,
                        selling_price,
                        stock_quantity,
                        minimum_stock,
                        description.strip(),
                    )
                    if updated:
                        st.session_state.reset_product_update_form = True
                        st.session_state.reset_product_update_id = product_id
                        set_timed_success(st, "product", "Product updated successfully.")
                    else:
                        st.error("Unable to update product.")
            else:
                st.info("Select a product to update.")

    with tab4:
        if not products:
            st.info("No products available yet. Add a product first.")
        else:
            if st.session_state.pop("reset_product_delete_form", False):
                st.session_state.delete_product_search = ""
                st.session_state.delete_product_selection = ""

            delete_query = st.text_input("Search product to delete", key="delete_product_search")
            delete_candidates = [
                p
                for p in products
                if not delete_query
                or delete_query.lower() in p["product_name"].lower()
                or delete_query.lower() in (p.get("category") or "").lower()
                or delete_query.lower() in (p.get("brand") or "").lower()
            ]

            delete_options = {f"{p['product_id']} - {p['product_name']}": p for p in delete_candidates}
            if delete_options:
                selected_key = st.selectbox(
                    "Choose product",
                    [""] + list(delete_options.keys()),
                    format_func=lambda value: value or "Select a product",
                    key="delete_product_selection",
                )
                if selected_key and st.button("Delete Product"):
                    deleted = delete_product(delete_options[selected_key]["product_id"], company_id)
                    if deleted:
                        st.session_state.reset_product_delete_form = True
                        set_timed_success(st, "product", "Product deleted successfully.")
                    else:
                        st.error("Unable to delete product.")
            else:
                st.info("No products found for your search.")