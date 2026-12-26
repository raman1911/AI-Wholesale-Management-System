from datetime import date

import streamlit as st
from database import get_products, get_sales_orders, get_purchase_orders


def home_page(company_id):
    st.title("🏠 Home")

    # ---- Alerts ----
    for p in get_products(company_id):
        if p["stock_quantity"] <= 0:
            st.error(f"Out of stock: {p['product_name']}")
        elif p["stock_quantity"] <= p["minimum_stock"]:
            st.warning(f"Low stock: {p['product_name']} ({p['stock_quantity']} left)")

    # ---- Today's sales ----
    st.subheader("Today's Sales")
    sales = [s for s in get_sales_orders(company_id) if s["sale_date"] == date.today()]

    if sales:
        st.dataframe([{"Bill": s["bill_number"],
                       "Customer": s["customer_name"],
                       "Product": s["product_name"],
                       "Quantity": s["quantity"]} for s in sales])
    else:
        st.info("No sales today.")

    # ---- Today's purchases ----
    st.subheader("Today's Purchases")
    purchases = [p for p in get_purchase_orders(company_id) if p["purchase_date"] == date.today()]

    if purchases:
        st.dataframe([{"Bill": p["bill_number"],
                       "Supplier": p["supplier_name"],
                       "Product": p["product_name"],
                       "Quantity": p["quantity"]} for p in purchases])
    else:
        st.info("No purchases today.")