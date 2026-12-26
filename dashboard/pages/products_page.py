from utils.access import can
import streamlit as st
from database.products_db import (add_product, delete_product, get_products, update_product, product_is_used)
from database.price_history_db import record_prices, get_price_history
from database.suppliers_db import get_suppliers
from database.product_details_db import add_product_columns, save_product_details
from utils.suppliers import sellers, size, size_problem
from datetime import date
from database.extras_db import create_extra_tables, company_prices, save_supplier_price

PACKAGES = ["Packet", "Bag", "Box", "Bottle", "Carton", "Tin", "Loose"]
UNITS = ["kg", "g", "l", "ml", "pcs", "dozen"]


def done(message):
    st.session_state["product_message"] = message
    st.rerun()


def start_order(product_id):
    """Open the Purchase page with this product chosen."""
    st.session_state["order_product"] = product_id
    st.session_state["menu"] = "🛒 Purchase"


def supplier_names(found):
    return ", ".join(d["company_name"] for d in found) or "-"


def products_page(company_id):
    can_edit = can("Products", "Edit")

    left, right = st.columns([4, 1])
    left.title("📦 Products")
    if can("Products", "Add") and right.button("➕ Add Product", type="primary"):
        add_popup(company_id)

    message = st.session_state.pop("product_message", None)
    if message:
        st.toast(message, icon="✅")
    if not add_product_columns():
        st.error("Could not update the products table.")
        return
    create_extra_tables()
    record_prices(company_id)    # saves a starting price for older products
    products = get_products(company_id)

    can_order = can("Purchase", "New order")
    suppliers = get_suppliers(company_id)
    found = {p["product_id"]: sellers(p, suppliers) for p in products}

    # alerts
    out_of_stock = [p for p in products if p["stock_quantity"] <= 0]
    low_stock = [p for p in products if 0 < p["stock_quantity"] <= p["minimum_stock"]]
    show_alert("🔴 Out of stock", out_of_stock, found, can_order)
    show_alert("🟡 Low stock", low_stock, found, can_order)

    # search and filter
    col1, col2, col3 = st.columns([3, 1, 1])
    search = col1.text_input("🔍 Search name or brand").strip().lower()
    subs = sorted({p["sub_category"] for p in products if p.get("sub_category")})
    sub_filter = col2.selectbox("Sub Category", ["All"] + subs)

    firms = sorted({d["company_name"] for f in found.values() for d in f})
    firm = col3.selectbox("Company", ["All"] + firms)

    shown = [p for p in products
             if search in f"{p['product_name']} {p['brand'] or ''}".lower()
             and sub_filter in ("All", p.get("sub_category"))
             and (firm == "All" or firm in [d["company_name"] for d in found[p["product_id"]]])]

    if not shown:
        st.info("No products found.")
        return

    titles = ["Product", "Sub Category", "Selling ₹", "Purchase ₹", "Stock", "Buy From",
              "View", "History", "Order", "Edit", "Delete"]
    hidden = set() if can_edit else {"Purchase ₹", "Edit"}
    if not can("Products", "Delete"):
        hidden.add("Delete")
    if not can_order:
        hidden.add("Order")
    titles = [t for t in titles if t not in hidden]
    widths = [3 if t in ("Product", "Buy From") else 2 if t in ("Sub Category", "Stock", "Selling ₹", "Purchase ₹")
              else 1 for t in titles]

    for column, title in zip(st.columns(widths), titles):
        column.markdown(f"**{title}**")

    for p in shown:
        row = dict(zip(titles, st.columns(widths)))
        key = p["product_id"]
        mark = "🔴" if p["stock_quantity"] <= 0 else "🟡" if p["stock_quantity"] <= p["minimum_stock"] else "🟢"

        row["Product"].write(f"{p['product_name']} {size(p)}")
        row["Sub Category"].write(p.get("sub_category") or "-")
        row["Selling ₹"].write(f"{p['selling_price'] or 0:,.2f}")
        row["Stock"].write(f"{mark} {p['stock_quantity']}")
        row["Buy From"].write(supplier_names(found[key]))
        if row["View"].button("👁️", key=f"view_{key}"):
            view_popup(p, can_edit, found[key])
        if row["History"].button("📈", key=f"history_{key}"):
            history_popup(company_id, p, can_edit)
        if can_order:
            row["Order"].button("🛒", key=f"order_{key}", on_click=start_order, args=(key,))
        if can_edit:
            row["Purchase ₹"].write(f"{p['purchase_price'] or 0:,.2f}")
            if row["Edit"].button("✏️", key=f"edit_{key}"):
                st.session_state.pop(f"costs_{key}", None)
                edit_popup(company_id, p)
        if "Delete" in row and row["Delete"].button("🗑️", key=f"delete_{key}"):
                delete_popup(company_id, p)


def show_alert(title, products, found, can_order):
    if not products:
        return
    word = "product" if len(products) == 1 else "products"
    with st.expander(f"{title}: {len(products)} {word}"):
        for p in products:
            key = p["product_id"]
            col1, col2, col3 = st.columns([3, 5, 1])
            col1.write(f"**{p['product_name']}** ({p['stock_quantity']} left)")
            col2.write(", ".join(f"{d['company_name']} (📞 {d['phone'] or '-'})" for d in found[key])
                       or "No supplier found")
            if can_order:
                col3.button("🛒 Order", key=f"alert_order_{key}", on_click=start_order, args=(key,))


@st.dialog("Add Product", width="large")
def add_popup(company_id):
    product_form(company_id, {})


@st.dialog("Edit Product", width="large")
def edit_popup(company_id, p):
    product_form(company_id, p)


def product_form(company_id, p):
    key = p.get("product_id", "new")     # empty p means a new product
    old = lambda field: p.get(field) or ""

    products = get_products(company_id)
    suppliers = get_suppliers(company_id)

    def locked(field):
        """Saved details cannot change. An empty one can be filled once."""
        return bool(p.get(field))

    def pick(column, label, field, choices):
        """Choose from the list, or type a new value."""
        now = old(field)
        choices = sorted({c for c in choices if c} | ({now} if now else set()))
        value = column.selectbox(label, choices, index=choices.index(now) if now else None,
                                 accept_new_options=True, key=f"{field}_{key}", disabled=locked(field))
        return (value or "").strip()

    st.caption("Fields marked * are required.")
    st.markdown("##### Product details")
    c1, c2 = st.columns(2)
    name = c1.text_input("Product Name *", old("product_name"), key=f"name_{key}",
                         disabled=locked("product_name")).strip()
    category = pick(c2, "Main Category", "category",
                    [d["category"] for d in suppliers] + [x["category"] for x in products])
    c1, c2 = st.columns(2)
    sub = pick(c1, "Sub Category", "sub_category",
               ["Flour", "Rice", "Biscuits"] + [x.get("sub_category") for x in products])
    brand = pick(c2, "Brand Name", "brand",
                 [b.strip() for d in suppliers for b in (d.get("brand_name") or "").split(",")]
                 + [x["brand"] for x in products])
    c1, c2 = st.columns(2)
    unit_quantity = c1.number_input("Unit Quantity", min_value=0.0, value=float(p.get("unit_quantity") or 0),
                                    key=f"uq_{key}", disabled=locked("unit_quantity"))
    unit = pick(c2, "Unit", "unit", UNITS)
    st.markdown("##### Stock and pack")
    c1, c2 = st.columns(2)
    stock = c1.number_input("Stock Quantity", min_value=0, value=max(0, p.get("stock_quantity") or 0),
                            key=f"stock_{key}", disabled=bool(p))
    minimum = c2.number_input("Minimum Stock", min_value=0, value=p.get("minimum_stock") or 0, key=f"min_{key}")
    package = pick(c1, "Package Type", "package_type", PACKAGES)
    description = st.text_area("Description", old("description"), key=f"desc_{key}").strip()

    st.markdown("##### Prices")
    item = {"product_id": p.get("product_id"), "product_name": name, "sub_category": sub, "category": category}
    firms = sellers(item, suppliers)
    saved_prices = {}
    for h in company_prices(company_id, p["product_id"]) if p else []:
        saved_prices.setdefault(h["company_name"], float(h["purchase_price"]))
    added = st.session_state.setdefault(f"costs_{key}", {})
    by_name = {d["company_name"]: d["supplier_id"] for d in firms}
    if name and not firms:
        st.info("No supplier lists this product. Add its name to the supplier's Product Names.")
    col1, col2 = st.columns(2)
    cost = col1.number_input("Purchase Price", min_value=0.0, key=f"buy_{key}")
    firm = col2.selectbox("Company Name", list(by_name), index=None, placeholder="Choose company", key=f"firm_{key}")
    if st.button("➕ Add Company", key=f"add_firm_{key}"):
        if firm and cost:
            added[firm] = (by_name[firm], cost)
        else:
            st.warning("Enter the purchase price and choose the company.")
    for company, price in {**saved_prices, **{n: v[1] for n, v in added.items()}}.items():
        col1, col2 = st.columns([5, 1])
        col1.write(f"{company}: ₹{price:,.2f}")
        if company in added and col2.button("❌", key=f"drop_{key}_{company}"):
            added.pop(company)
            st.rerun(scope="fragment")
    changed = [value for company, value in added.items() if value[1] != saved_prices.get(company)]
    purchase = changed[-1][1] if changed else float(p.get("purchase_price") or 0)

    selling = st.number_input("Selling Price", min_value=0.0, value=float(p.get("selling_price") or 0),
                              key=f"sell_{key}")

    if st.button("Save Product", type="primary", use_container_width=True, key=f"save_{key}"):
        if not name:
            st.warning("Enter the product name.")
        elif selling <= 0:
            st.warning("Selling price must be more than zero.")
        elif problem := size_problem(products, name, unit_quantity, unit, purchase, selling, p.get("product_id")):
            st.warning(problem)
        else:
            values = (name, category, brand, unit, purchase, selling, stock, minimum, description)

            if p:
                saved = update_product(key, company_id, *values, same_name_ok=True)
            else:
                saved = add_product(company_id, *values, same_name_ok=True)

            if saved:
                for supplier_id, price in changed:
                    save_supplier_price(company_id, key if p else saved, supplier_id, price, date.today())
                st.session_state.pop(f"costs_{key}", None)
                save_product_details(company_id, key if p else saved, sub, package, unit_quantity)
                done("Product saved.")
            else:
                st.error("Could not save. This product may already exist.")


@st.dialog("Product Details")
def view_popup(p, can_edit, found):
    rows = [("Product Name", p["product_name"]), ("Main Category", p["category"]),
            ("Sub Category", p.get("sub_category")), ("Brand Name", p["brand"]), ("Unit Quantity", size(p)),
            ("Package Type", p.get("package_type")), ("Stock Quantity", p["stock_quantity"]),
            ("Minimum Stock", p["minimum_stock"]), ("Supplier Name", supplier_names(found)),
            ("Description", p["description"])]
    for title, value in rows:
        st.write(f"**{title}:** {'-' if value in (None, '') else value}")

    if can_edit:
        latest = {}
        for h in company_prices(p["company_id"], p["product_id"]):     # newest first
            latest.setdefault(h["company_name"], h["purchase_price"])
        for firm, price in latest.items():
            st.write(f"**Purchase price from {firm}:** ₹{float(price):,.2f}")
    st.write(f"**Selling Price:** ₹{float(p['selling_price'] or 0):,.2f}")


@st.dialog("Price History", width="large")
def history_popup(company_id, p, can_edit):
    st.subheader(p["product_name"])
    selling = [(str(h["changed_date"])[:10], 1, float(h["selling_price"] or 0))
               for h in reversed(get_price_history(company_id, p["product_id"]))]
    bought = {}
    for h in reversed(company_prices(company_id, p["product_id"])) if can_edit else []:    # oldest first
        bought.setdefault(h["company_name"], []).append((str(h["day"])[:10], 0, float(h["purchase_price"])))

    if not selling and not bought:
        st.info("No price history yet.")
        return

    for company, events in sorted(bought.items()) or [("Selling price", [])]:
        st.markdown(f"#### {company}")
        now, rows = {0: None, 1: selling[0][2] if selling else p["selling_price"]}, []
        for _, kind, price in sorted(events + selling, key=lambda e: e[:2]):
            now[kind] = price
            row = {"Purchase Price": f"₹{now[0]:,.2f}"} if can_edit and now[0] is not None else {}
            row["Selling Price"] = f"₹{float(now[1] or 0):,.2f}"
            if (not can_edit or now[0] is not None) and (not rows or rows[-1] != row):
                rows.append(row)
        st.dataframe(rows, hide_index=True)


@st.dialog("Delete Product")
def delete_popup(company_id, p):
    st.write(f"Delete **{p['product_name']}**? This cannot be undone.")

    if st.button("Yes, delete", type="primary"):
        if product_is_used(company_id, p["product_id"]):
            st.error("This product has sales or purchases, so it can't be deleted.")
        elif delete_product(p["product_id"], company_id):
            done("Product deleted.")
        else:
            st.error("Could not delete.")