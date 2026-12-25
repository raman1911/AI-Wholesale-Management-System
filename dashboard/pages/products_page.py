import streamlit as st
from database.products_db import (add_product, delete_product, get_products, update_product, product_is_used)
from database.price_history_db import record_prices, get_price_history
from utils.notifications import set_timed_success, show_timed_success


def products_page(company_id):
    can_edit = st.session_state.user["role"] in ["Admin", "Manager"]

    left, right = st.columns([4, 1])
    left.title("📦 Products")
    if can_edit and right.button("➕ Add Product", type="primary"):
        add_popup(company_id)

    show_timed_success(st, "product")
    record_prices(company_id)    # saves a starting price for older products
    products = get_products(company_id)

    # alerts
    out_of_stock = [p["product_name"] for p in products if p["stock_quantity"] <= 0]
    low_stock = [p["product_name"] for p in products
                 if 0 < p["stock_quantity"] <= p["minimum_stock"]]
    show_alert("🔴 Out of stock", out_of_stock)
    show_alert("🟡 Low stock", low_stock)

    # search and filter
    col1, col2 = st.columns([3, 1])
    search = col1.text_input("🔍 Search name or brand").strip().lower()
    categories = sorted({p["category"] for p in products if p["category"]})
    category = col2.selectbox("Category", ["All"] + categories)

    shown = [p for p in products
             if search in f"{p['product_name']} {p['brand'] or ''}".lower()
             and category in ("All", p["category"])]

    if not shown:
        st.info("No products found.")
        return

    widths = [3, 2, 2, 2, 1, 1, 1, 1]
    titles = ["Product", "Category", "Price (₹)", "Stock", "View", "History", "Edit", "Delete"]
    if not can_edit:
        widths, titles = widths[:6], titles[:6]

    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for p in shown:
        row = st.columns(widths)
        row[0].write(p["product_name"])
        row[1].write(p["category"] or "-")
        row[2].write(f"{p['selling_price'] or 0:,.2f}")

        if p["stock_quantity"] <= 0:
            mark = "🔴"
        elif p["stock_quantity"] <= p["minimum_stock"]:
            mark = "🟡"
        else:
            mark = "🟢"
        row[3].write(f"{mark} {p['stock_quantity']} {p['unit'] or ''}")

        key = p["product_id"]
        if row[4].button("👁️", key=f"view_{key}"):
            view_popup(p, can_edit)
        if row[5].button("📈", key=f"history_{key}"):
            history_popup(company_id, p, can_edit)
        if can_edit:
            if row[6].button("✏️", key=f"edit_{key}"):
                edit_popup(company_id, p)
            if row[7].button("🗑️", key=f"delete_{key}"):
                delete_popup(company_id, p)


def show_alert(title, names):
    if names:
        word = "product" if len(names) == 1 else "products"
        with st.expander(f"{title}: {len(names)} {word}"):
            for name in names:
                st.write(f"- {name}")


@st.dialog("Add Product", width="large")
def add_popup(company_id):
    product_form(company_id, {})


@st.dialog("Edit Product", width="large")
def edit_popup(company_id, p):
    product_form(company_id, p)


def product_form(company_id, p):
    key = p.get("product_id", "new")     # empty p means a new product
    old = lambda field: p.get(field) or ""

    c1, c2 = st.columns(2)
    name = c1.text_input("Product Name *", old("product_name"), key=f"name_{key}").strip()
    category = c2.text_input("Category", old("category"), key=f"category_{key}").strip()
    brand = c1.text_input("Brand", old("brand"), key=f"brand_{key}").strip()
    unit = c2.text_input("Unit (kg, pcs, box)", old("unit"), key=f"unit_{key}").strip()
    purchase = c1.number_input("Purchase Price", min_value=0.0,
                               value=float(p.get("purchase_price") or 0), key=f"buy_{key}")
    selling = c2.number_input("Selling Price", min_value=0.0,
                              value=float(p.get("selling_price") or 0), key=f"sell_{key}")
    stock = c1.number_input("Stock Quantity", min_value=0,
                            value=max(0, p.get("stock_quantity") or 0), key=f"stock_{key}")
    minimum = c2.number_input("Minimum Stock", min_value=0,
                              value=p.get("minimum_stock") or 0, key=f"min_{key}")
    description = st.text_area("Description", old("description"), key=f"desc_{key}").strip()

    if st.button("Save", type="primary", key=f"save_{key}"):
        if not name:
            st.warning("Enter the product name.")
        elif selling <= 0:
            st.warning("Selling price must be more than zero.")
        else:
            values = (name, category, brand, unit, purchase, selling, stock, minimum, description)

            if p:
                saved = update_product(key, company_id, *values)
            else:
                saved = add_product(company_id, *values)

            if saved:
                set_timed_success(st, "product", "Product saved.")
            else:
                st.error("Could not save. This product may already exist.")


@st.dialog("Product Details")
def view_popup(p, can_edit):
    hidden = ["product_id", "company_id"]
    if not can_edit:
        hidden.append("purchase_price")

    for field, value in p.items():
        if field not in hidden:
            st.write(f"**{field.replace('_', ' ').title()}:** {'-' if value is None else value}")


@st.dialog("Price History", width="large")
def history_popup(company_id, p, can_edit):
    st.subheader(p["product_name"])
    rows = []
    for h in get_price_history(company_id, p["product_id"]):
        row = {"Changed on": h["changed_date"]}
        if can_edit:     # purchase price is only for Admin and Manager
            row["Purchase Price"] = float(h["purchase_price"] or 0)
        row["Selling Price"] = float(h["selling_price"] or 0)
        rows.append(row)

    if not rows:
        st.info("No price history yet.")
        return

    st.dataframe(rows, hide_index=True)
    if len(rows) > 1:
        st.line_chart(rows, x="Changed on", y=[name for name in rows[0] if name != "Changed on"])


@st.dialog("Delete Product")
def delete_popup(company_id, p):
    st.write(f"Delete **{p['product_name']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if product_is_used(company_id, p["product_id"]):
            st.error("This product has sales or purchases, so it can't be deleted.")
        elif delete_product(p["product_id"], company_id):
            set_timed_success(st, "product", "Product deleted.")
        else:
            st.error("Could not delete.")