from datetime import date

import pandas as pd
from utils.helpers import RATES
from utils.ui import instant, can
import streamlit as st
from dashboard.pages.warehouse_page import export_row
from database.products_db import get_products, product_is_used
from database.products_db import save_product
from database.products_db import record_prices, get_price_history
from database.purchases_db import get_suppliers
import json
from utils.rules import sellers, size, label, size_problem, find_duplicate, identity, clean, product_name_choices, active as only_active
from utils.ui import find_changes, save_history, show_history, status_form
from datetime import date
from database.products_db import company_prices
from utils.dashboard_charts import header
from utils.dashboard_charts import kpi_cards, top_bar
from database.products_db import stock_counts
from database.core_db import DatabaseError
from utils.helpers import quantity
from database import products_db as inv
from utils.ui import setup_alert
from utils.ui import AMBER, GREEN, RED, bar, card, top

PACKAGES = ["Packet", "Bag", "Box", "Bottle", "Carton", "Tin", "Loose"]
UNITS = ["kg", "g", "l", "ml", "pcs", "dozen"]      # the usual measures; new ones can be typed
TAX_PRICING = ["Tax included", "Tax extra"]
INACTIVE_REASONS = ["Discontinued", "Not selling", "Damaged or recalled", "No supplier", "Seasonal"]
ACTIVE_REASONS = ["Back on sale", "Supplier available", "New season", "Marked inactive by mistake"]


def done(message):
    st.session_state["product_message"] = message
    st.rerun()


def locations_of(lines, warehouse_ids):
    """The product's warehouses, each with its rack and stock."""
    return [f"{x['warehouse']}: {x['rack'] or 'No rack'} ({x['stock']:g})" for x in lines
            if x["warehouse_id"] in warehouse_ids and (x["stock"] or x["rack"] or not x["home"])]


def supplier_names(found):
    return ", ".join(d["company_name"] for d in found) or "-"


def catalogue(company_id, shown, free, found, can_edit, can_status):
    """One row per product with its actions, then the export buttons."""
    widths = [1, 1.6, 1.3, 1.1, 0.7, 2.2, 0.9, 0.9, 1, 3]
    lines = inv.stock_by_location(company_id)
    warehouse_ids = {w["warehouse_id"] for w in inv.get_warehouses(company_id)}
    places = {p["product_id"]: locations_of([x for x in lines if x["product_id"] == p["product_id"]],
                                            warehouse_ids) for p in shown}
    rows = [{"Code": code_of(p), "Product": label(p), "Category": p["category"] or "-",
             "Brand": p["brand"] or "-", "Stock": f"{float(p['stock_quantity'] or 0):g}",
             "Warehouse / Rack": "; ".join(places[p["product_id"]]) or "-", "Packaging Type": p.get("packaging_type") or "-",
             "Price": f"₹{float(p['selling_price'] or 0):,.2f}",
             "Status": "Inactive" if p.get("is_active") == 0 else stock_level(p)} for p in shown]
    for cell, title in zip(st.columns(widths), [*rows[0], "Action"]):
        cell.markdown(f"**{title}**")
    for p, row in zip(shown, rows):
        key, active = p["product_id"], p.get("is_active") != 0
        cells = st.columns(widths, vertical_alignment="center")
        for cell, value in zip(cells, row.values()):
            cell.write(value.replace("; ", "  \n"))      # one warehouse on each line
        view, edit, change = cells[-1].columns([1, 1, 1.6])
        if view.button("View", key=f"view_{key}"):
            view_popup(p, can_edit and active, found[key])
        if can_edit and active and edit.button("Edit", key=f"edit_{key}"):
            st.session_state.pop(f"costs_{key}", None)
            st.session_state.pop(f"specs_{key}", None)
            st.session_state.pop(f"places_{key}", None)
            st.session_state.pop(f"form_data_{p['product_id']}", None)
            edit_popup(company_id, p)
        if can_status and change.button("Deactivate" if active else "Activate", key=f"status_{key}"):
            status_popup(company_id, p)
    export_row(rows, "products", "Products")


def code_of(p):
    return p.get("product_code") or f"PRD{p['product_id']:04d}"


@instant
def products_page_content(company_id):
    can_edit = can("Products", "Edit")

    setup_alert(company_id)
    message = st.session_state.pop("product_message", None)
    if message and inv.NO_RACK in message:
        st.warning(message, icon="⚠️")
    elif message:
        st.toast(message, icon="✅")
    products = get_products(company_id)
    if not products:
        st.info("No product added yet. Use 'Add product' to create one.")
        return
    record_prices(company_id)    # saves a starting price for older products

    can_status = can("Products", "Delete")
    suppliers = only_active(get_suppliers(company_id))
    found = {p["product_id"]: sellers(p, suppliers) for p in products}

    in_use = only_active(products)
    out = sum(p["stock_quantity"] <= 0 for p in in_use)
    low = sum(stock_level(p) == "Low stock" for p in in_use)
    if out or low:
        st.warning(f"{out} products are out of stock and {low} are low on stock.", icon="⚠️")
    for x in inv.stock_by_location(company_id):
        if x["active"] and x["warehouse_id"] and not x["rack"] and (x["stock"] or not x["home"]):
            st.warning(f"{x['product']} ({x['warehouse']}): {inv.NO_RACK}", icon="⚠️")
    kpi_cards(summary_cards(company_id))
    st.subheader("All products", anchor=False)
    product_list(company_id, products, found, can_edit, can_status)


def product_list(company_id, products, found, can_edit, can_status):
    free = available_stock(company_id)
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    search = left.text_input("🔍 Search name, brand, code or barcode").strip().lower()
    with right.popover("Filters", width="stretch"):
        chosen = st.selectbox("Category", ["All"] + sorted({p["category"] for p in products if p["category"]}))
        sub = st.selectbox("Subcategory", ["All"] + sorted({p["sub_category"] for p in products
                                                              if p.get("sub_category")}))
        firm = st.selectbox("Company", ["All"] + sorted({d["company_name"] for f in found.values() for d in f}))
        stored = {}     # {warehouse name: products kept there}
        for x in inv.stock_by_location(company_id):
            if x["warehouse_id"] and (x["home"] or x["stock"] or x["rack"]):
                stored.setdefault(x["warehouse"], set()).add(x["product_id"])
        place = st.selectbox("Warehouse", ["All"] + sorted(stored))
        level = st.selectbox("Stock level", ["All", "In stock", "Low stock", "Out of stock"])
        status = st.selectbox("Status", ["All", "Active", "Inactive"])
        column = st.selectbox("Sort by", ["Code", "Product", "Category", "Brand", "Stock", "Price"])
        order = st.selectbox("Order", ["Ascending", "Descending"])

    shown = [p for p in products
             if search in f"{p['product_name']} {p['brand'] or ''} {code_of(p)} {p.get('barcode') or ''}".lower()
             and (place == "All" or p["product_id"] in stored.get(place, ())) and level in ("All", stock_level(p))
             and sub in ("All", p.get("sub_category")) and chosen in ("All", p["category"])
             and status in ("All", "Inactive" if p.get("is_active") == 0 else "Active")
             and (firm == "All" or firm in [d["company_name"] for d in found[p["product_id"]]])]
    if not shown:
        st.info("No products match your search or filters.")
        return
    sort_value = {"Code": code_of, "Product": lambda p: p["product_name"].casefold(),
                  "Category": lambda p: (p["category"] or "").casefold(),
                  "Brand": lambda p: (p["brand"] or "").casefold(),
                  "Stock": lambda p: float(p["stock_quantity"] or 0),
                  "Price": lambda p: float(p["selling_price"] or 0)}[column]
    shown.sort(key=sort_value, reverse=order == "Descending")
    catalogue(company_id, shown, free, found, can_edit, can_status)


def show_basic(row, p, found):
    row["Product Name"].write(label(p))
    row["Subcategory"].write(p.get("sub_category") or "-")
    row["Category"].write(p["category"] or "-")
    row["Supplier"].write(supplier_names(found))


@st.dialog("Change Product Status")
def status_popup(company_id, p):
    new = status_form(company_id, "products", p["product_id"], label(p), p.get("is_active") != 0,
                      INACTIVE_REASONS, ACTIVE_REASONS)
    if new:
        done(f"{label(p)} is now {new}.")


def stock_level(p):
    if p["stock_quantity"] <= 0:
        return "Out of stock"
    return "Low stock" if p["stock_quantity"] <= (p["minimum_stock"] or 0) else "In stock"


def available_stock(company_id):
    """Total stock less damaged and reserved stock."""
    free = {}
    for line in inv.stock_by_location(company_id):
        free[line["product_id"]] = round(free.get(line["product_id"], 0) + line["available"], 3)
    return free


def export_table(shown, free):
    return pd.DataFrame([{"SKU": f"PRD{p['product_id']:04d}", "Code": p.get("product_code") or "",
                          "Product": label(p), "Category": p["category"] or "", "Brand": p["brand"] or "",
                          "Packaging Type": p["packaging_type"] or "", "HSN": p.get("hsn_code") or "",
                          "Price": float(p["selling_price"] or 0), "Stock": float(p["stock_quantity"] or 0),
                          "Available": float(free.get(p["product_id"], p["stock_quantity"]) or 0)} for p in shown])


@st.dialog("Add Product", width="large")
def add_popup(company_id):
    product_form(company_id, {})


@st.dialog("Edit Product", width="large")
def edit_popup(company_id, p):
    product_form(company_id, p)


def product_form(company_id, p):
    key = p.get("product_id", "new")     # empty p means a new product
    old = lambda field: p.get(field) or ""

    # The lists are read once when the form opens, so its buttons do not wait for the database.
    # Saving reads them all again.
    kept = st.session_state.setdefault(f"form_data_{key}", {})
    if st.session_state.get(f"save_{key}"):
        kept.clear()

    def once_read(what, read):
        if what not in kept:
            kept[what] = read()
        return kept[what]

    products = once_read("products", lambda: get_products(company_id))
    suppliers = once_read("suppliers", lambda: get_suppliers(company_id))

    def locked(field):
        """Added only once: a saved value cannot change, an empty one can be filled later."""
        return bool(p.get(field))

    def pick(column, label, field, choices, once=True, show=str, new=False):
        """Choose from the list, or type a new value."""
        now = old(field)
        choices = sorted({c for c in choices if c} | ({now} if now else set()))
        value = column.selectbox(label, choices, index=choices.index(now) if now else None,
                                 key=f"{field}_{key}", disabled=once and locked(field), format_func=show,
                                 accept_new_options=new, placeholder="Select or type" if new else "Select")
        return (value or "").strip()

    if p:
        st.caption("Greyed out details are added only once. Empty ones can be filled now.")
    extra = {}      # saved by save_product_details
    once_read("import", lambda: inv.import_from_products(company_id))
    listed = [c for c in once_read("categories", lambda: inv.get_categories(company_id)) if c["is_active"]]
    brands = [b["name"] for b in once_read("brands", lambda: inv.get_brands(company_id)) if b["is_active"]]
    all_types = once_read("packaging_types", lambda: inv.get_packaging_types(company_id))
    packaging_types = [u["name"] for u in all_types if u["is_active"]]
    packaging_types += [n for n in PACKAGES if n.lower() not in {u["name"].lower() for u in all_types}]
    symbols = {u["name"]: u.get("symbol") or u["name"] for u in all_types}      # the list shows symbols

    def text(column, label, field, hint="", length=100):
        return column.text_input(label, str(old(field)), placeholder=hint, max_chars=length,
                                 key=f"{field}_{key}", disabled=locked(field)).strip() or None

    def number(column, label, field):
        return column.number_input(label, min_value=0.0, value=float(p.get(field) or 0), key=f"{field}_{key}")

    def choose(column, label, field, choices, start=None):
        now = p.get(field) or start
        choices = choices + ([now] if now and now not in choices else [])
        return column.selectbox(label, choices, index=choices.index(now) if now else None,
                                placeholder="Select or type", accept_new_options=True, key=f"{field}_{key}")

    st.markdown("#### Basic Information")
    c1, c2 = st.columns(2)
    # pick a name, or type your own; without pack size
    name = pick(c1, "Product Name *", "product_name", product_name_choices(suppliers, products), new=True)
    numbers = [x["product_id"] for x in products] + [
        int(c[3:]) for c in (x.get("product_code") or "" for x in products) if c[:3] == "PRD" and c[3:].isdecimal()]
    code = code_of(p) if p else f"PRD{max(numbers, default=0) + 1:04d}"
    c2.text_input("Product Code", code, disabled=True, key=f"code_{key}_{code}")
    extra["product_code"] = code
    category = pick(c1, "Product Category *", "category", [c["name"] for c in listed if not c["parent"]])
    sub = pick(c2, "Product Subcategory *", "sub_category", [c["name"] for c in listed if c["parent"] == category])
    brand = pick(c1, "Brand *", "brand", brands)
    st.divider()

    st.markdown("#### Product Identification")
    c1, c2 = st.columns(2)
    extra["barcode"] = text(c1, "Barcode / EAN", "barcode", "Enter barcode", 50)
    extra["hsn_code"] = text(c2, "HSN Code", "hsn_code", "HSN code", 20)
    extra["manufacturer"] = text(c1, "Manufacturer", "manufacturer", "Manufacturer name")
    extra["origin"] = text(c2, "Country of Origin", "origin", "e.g. India", 50)
    extra["model_number"] = text(st, "Model / Part Number (optional)", "model_number")
    st.divider()

    st.markdown("#### Units and Packaging")
    c1, c2, c3 = st.columns([2, 1, 1])
    packaging_type = pick(c1, "Packaging Type *", "packaging_type", packaging_types, once=False, show=lambda n: symbols.get(n, n))
    unit_quantity = c2.number_input("Unit quantity", min_value=0.0, value=float(p.get("unit_quantity") or 0),
                                    key=f"uq_{key}")
    saved_measure = p.get("unit_measure")
    # the usual measures, then any typed earlier on other products
    measures = {m.lower(): m for m in UNITS}
    for x in products:
        if x.get("unit_measure"):
            measures.setdefault(x["unit_measure"].lower(), x["unit_measure"])
    options = list(measures.values())
    unit_measure = c3.selectbox("Unit", options,
                                index=options.index(measures[saved_measure.lower()]) if saved_measure else None,
                                placeholder="Select or type", accept_new_options=True, key=f"um_{key}")
    unit_measure = (unit_measure or "").strip() or None
    if unit_measure:     # "KG" typed by hand is the same as "kg"
        unit_measure = measures.get(unit_measure.lower(), unit_measure)
    st.divider()

    st.markdown("#### Product Specifications")
    rows_key = f"specs_{key}"
    if rows_key not in st.session_state:
        saved = list(json.loads(p.get("specifications") or "{}").items())
        st.session_state[rows_key] = dict(enumerate(saved or [("", "")]))
    rows = st.session_state[rows_key]

    def add_row():
        rows[max(rows, default=-1) + 1] = ("", "")

    specs, spec_problem = {}, None
    for row_id, (old_name, old_value) in list(rows.items()):
        c1, c2, c3 = st.columns([4, 5, 1], vertical_alignment="bottom")
        title = c1.text_input("Specification Name", old_name, placeholder="e.g. Colour",
                              key=f"spec_name_{key}_{row_id}").strip()
        value = c2.text_input("Value", old_value, placeholder="e.g. Black",
                              key=f"spec_value_{key}_{row_id}").strip()
        c3.button("❌", key=f"spec_drop_{key}_{row_id}", on_click=rows.pop, args=(row_id, None))
        if bool(title) != bool(value):
            spec_problem = "Fill both the name and the value of each specification."
        elif title.lower() in (n.lower() for n in specs):
            spec_problem = f"The specification '{title}' is added twice."
        elif title:
            specs[title] = value
    st.button("➕ Add Specification", key=f"spec_add_{key}", on_click=add_row)
    extra["specifications"] = json.dumps(specs)
    st.divider()

    st.markdown("#### Pricing & Tax")
    item = {"product_id": p.get("product_id"), "product_name": name, "sub_category": sub, "category": category}
    selling_this = {d["supplier_id"] for d in sellers(item, suppliers)}
    firms = sorted(suppliers, key=lambda d: d["supplier_id"] not in selling_this)     # sellers of this product first
    off = {d["company_name"] for d in firms if d.get("is_active") == 0}
    saved_prices = {}
    for h in once_read("prices", lambda: company_prices(company_id, p["product_id"])) if p else []:
        saved_prices.setdefault(h["company_name"], float(h["purchase_price"]))
    added = st.session_state.setdefault(f"costs_{key}", {})
    by_name = {d["company_name"]: d["supplier_id"] for d in firms}
    if not firms:
        st.info("No supplier added yet. Add one on the Suppliers page.")
    col1, col2 = st.columns(2)
    cost = col1.number_input("Purchase Price", min_value=0.0, key=f"buy_{key}")
    firm = col2.selectbox("Company Name", list(by_name), index=None, placeholder="Choose company", key=f"firm_{key}",
                          format_func=lambda n: f"{n} (inactive)" if n in off else n)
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
    changed = [(company, value) for company, value in added.items() if value[1] != saved_prices.get(company)]
    purchase = changed[-1][1][1] if changed else float(p.get("purchase_price") or 0)

    c1, c2 = st.columns(2)
    selling = c1.number_input("Wholesale Selling Price *", min_value=0.0, value=float(p.get("selling_price") or 0),
                              key=f"sell_{key}")
    extra["retail_price"] = number(c2, "Small Shopkeeper Price", "retail_price")
    extra["mrp"] = number(c1, "MRP", "mrp")
    extra["direct_price"] = number(c2, "Direct Customer Price", "direct_price")
    rates = RATES
    saved_rate = p.get("tax_rate")
    extra["tax_rate"] = c1.selectbox("Tax Rate (%)", rates, key=f"tax_{key}", placeholder="Select tax",
                                     index=rates.index(int(saved_rate)) if saved_rate is not None
                                     and int(saved_rate) in rates else None)
    extra["tax_pricing"] = choose(c2, "Tax Pricing", "tax_pricing", TAX_PRICING)
    st.divider()

    st.markdown("#### Inventory & Storage")
    c1, c2 = st.columns(2)
    # opening stock is added once; after that only sales and purchases change the stock
    saved_product = next((x for x in products if x["product_id"] == p.get("product_id")), p)
    now_stock = saved_product.get("stock_quantity") or 0
    stock_locked = bool(p) and (saved_product.get("opening_stock") is not None or now_stock != 0
                                or once_read("used", lambda: product_is_used(company_id, key)))
    stock = c1.number_input("Stock Quantity" if stock_locked else "Opening Stock", min_value=0.0, step=1.0,
                            format="%g", value=float(max(0, now_stock)), key=f"stock_{key}", disabled=stock_locked)
    if stock_locked:
        stock = now_stock
    minimum = c2.number_input("Minimum Stock Level", min_value=0.0, step=1.0, format="%g",
                              value=float(p.get("minimum_stock") or 0), key=f"min_{key}")
    extra["maximum_stock"] = number(c1, "Maximum Stock Level", "maximum_stock")
    warehouses = once_read("warehouses", lambda: inv.get_warehouses(company_id))
    mine = [x for x in once_read("stock_places", lambda: inv.stock_by_location(company_id))
            if p and x["product_id"] == key]
    split = any((not x["home"] and x["stock"]) or x["damaged"] or x["reserved"] for x in mine)
    names = [w["name"] for w in warehouses if w["is_active"]]
    now = p.get("warehouse")
    names += [now] if now and now not in names else []
    extra["warehouse"] = c2.selectbox("Warehouse", names, index=names.index(now) if now else None,
                                      placeholder="Choose warehouse", key=f"warehouse_{key}", disabled=split)
    if split:
        c2.caption("Stock is split, reserved or damaged. Move it from the Warehouses page.")
    ids = [w["warehouse_id"] for w in warehouses if w["name"] == extra["warehouse"]]
    places = [x for x in once_read("locations", lambda: inv.get_locations(company_id)) if x["warehouse_id"] in ids]
    inactive = bool(p) and saved_product.get("is_active") == 0
    assigned = once_read("rack_map", lambda: inv.rack_map(company_id))
    taken = inv.taken_racks(assigned, ids[0] if ids else None, p.get("product_id"))
    old_rack = p.get("rack") if extra["warehouse"] == p.get("warehouse") and not inactive else None
    racks = {x["rack"] for x in places} | ({old_rack} if old_rack else set())
    racks = sorted(racks - taken, key=lambda v: (len(v), v))
    extra["rack"] = st.selectbox("Rack No / Name", racks, index=racks.index(old_rack) if old_rack in racks else None,
                                 key=f"rack_{key}_{extra['warehouse']}", disabled=inactive)
    if inactive:
        st.caption("An inactive product holds no rack. Make it active to assign one.")
    elif extra["warehouse"] and places and not racks:
        st.caption("All racks in this warehouse are in use.")
    elif old_rack and old_rack in taken:
        st.caption(f"Rack {old_rack} is shared with another product. Choose a different rack.")
    other_racks, rack_problem, no_rack = None, None, []
    if not inactive:
        other_racks, rack_problem, no_rack = other_warehouses(
            key, warehouses, once_read("locations", lambda: inv.get_locations(company_id)), assigned, mine,
            ids[0] if ids else None)
        if ids and places and not extra["rack"] and not racks:
            no_rack.insert(0, extra["warehouse"])
    st.divider()

    st.markdown("#### Section 7 — Product Tracking")
    for field, title in (("track_expiry", "Track Expiry"), ("track_batch", "Track Batch Numbers"),
                         ("track_serial", "Track Serial Numbers"), ("track_warranty", "Track Warranty")):
        extra[field] = int(st.checkbox(title, value=bool(p.get(field)), key=f"{field}_{key}"))
    c1, c2 = st.columns(2)
    extra["warranty_months"] = c1.number_input("Warranty (months)", min_value=0,
                                               value=int(p.get("warranty_months") or 0), key=f"wm_{key}")
    extra["warranty_terms"] = c2.text_input("Warranty Terms", p.get("warranty_terms") or "", max_chars=300,
                                            key=f"wt_{key}").strip() or None
    st.divider()

    c1, c2 = st.columns(2)
    if c1.button("Cancel", use_container_width=True, key=f"cancel_{key}"):
        st.session_state.pop(f"costs_{key}", None)
        st.session_state.pop(f"places_{key}", None)
        st.rerun()
    if c2.button("Save Product", type="primary", use_container_width=True, key=f"save_{key}"):
        new = {**extra, "product_name": name, "category": category, "sub_category": sub, "brand": brand,
               "packaging_type": packaging_type, "unit_quantity": unit_quantity,
               "unit_measure": unit_measure}
        products = get_products(company_id)     # read again: someone else may have just added it
        saved_one = next((x for x in products if x["product_id"] == p.get("product_id")), None)
        # an edit that leaves the identity unchanged (price, stock...) is never blocked
        same, no_size = None, False
        if saved_one is None or identity(saved_one) != identity(new):
            same = find_duplicate(products, new, p.get("product_id"))
            namesakes = [x for x in products if x["product_id"] != p.get("product_id")
                         and clean(x["product_name"]) == clean(name)]
            no_size = bool(namesakes) and not (unit_quantity and all(x.get("unit_quantity") for x in namesakes))
        if not (name and category and sub and brand and packaging_type):
            st.warning("Enter the product name, category, subcategory, brand and packaging type.")
        elif len(unit_measure or "") > 10:
            st.warning("Keep 'Unit' within 10 characters.")
        elif packaging_type in PACKAGES and unit_quantity and not unit_measure:
            st.warning("Choose the unit of the quantity, for example kg.")
        elif spec_problem:
            st.warning(spec_problem)
        elif selling <= 0:
            st.warning("Selling price must be more than zero.")
        elif extra["maximum_stock"] and extra["maximum_stock"] < minimum:
            st.warning("Maximum stock cannot be less than minimum stock.")
        elif any(x["product_id"] != p.get("product_id") and (
                (extra.get("barcode") and x.get("barcode") == extra["barcode"])
                or (extra["product_code"] and x.get("product_code") == extra["product_code"])) for x in products):
            st.error("Another product already has this barcode or product code.")
        elif same:
            note = " It is inactive, so make it active instead." if same.get("is_active") == 0 else ""
            st.error(f"This product already exists: {label(same)} (PRD{same['product_id']:04d}). "
                     f"The same name needs a different unit quantity.{note}")
        elif no_size:
            st.warning("This name is already used. Every product with this name needs its own unit quantity "
                       "(edit the old one first if it has none).")
        elif rack_problem:
            st.warning(rack_problem)
        elif rack_taken(company_id, p.get("product_id"),
                        [(ids[0] if ids else None, extra["rack"])] + (other_racks or [])):
            st.error("This rack was just given to another product. Choose a different rack.")
        elif problem := size_problem(products, new, purchase, selling, p.get("product_id")):
            st.warning(problem)
        else:
            values = (name, category, brand, packaging_type, purchase, selling, stock, minimum)
            columns = ("product_name", "category", "brand", "packaging_type", "purchase_price", "selling_price",
                       "stock_quantity", "minimum_stock")
            extra.update(sub_category=sub, unit_quantity=unit_quantity, unit_measure=unit_measure)
            if not stock_locked and stock > 0:
                extra["opening_stock"] = stock
            data = {**dict(zip(columns, values)), **extra}
            if p and stock_locked:
                data.pop("stock_quantity")     # never overwrite stock changed by a sale just now
            prices = [(supplier_id, price) for _, (supplier_id, price) in changed]

            if save_product(company_id, key if p else None, data, prices, date.today(), other_racks):
                st.session_state.pop(f"costs_{key}", None)
                st.session_state.pop(f"places_{key}", None)
                if p:
                    log_edit(company_id, saved_product, values, extra, changed, saved_prices)
                done("Product saved." + (f" No empty rack in {', '.join(no_rack)}. {inv.NO_RACK}"
                                         if no_rack else ""))
            else:
                st.error("Could not save the product. Check the database connection.")


def other_warehouses(key, warehouses, locations, assigned, mine, main_id):
    """The rows under the main warehouse. Returns ([(warehouse_id, rack)], problem, warehouses with no empty rack).
    mine is this product's stock lines."""
    rows_key = f"places_{key}"
    if rows_key not in st.session_state:
        saved = [(x["warehouse_id"], x["rack"] or None) for x in mine if x["warehouse_id"] and not x["home"]]
        st.session_state[rows_key] = dict(enumerate(saved))
    rows = st.session_state[rows_key]
    stocked = {x["warehouse_id"] for x in mine if x["stock"] or x["damaged"] or x["reserved"]}
    had = {x["warehouse_id"] for x in mine}
    names = {w["warehouse_id"]: w["name"] for w in warehouses}

    def add_place():
        rows[max(rows, default=-1) + 1] = (None, None)

    result, problem, full = [], None, []
    chosen = {main_id} | {wid for wid, _ in rows.values()}
    for row_id, (warehouse_id, rack) in list(rows.items()):
        if warehouse_id is not None and warehouse_id == main_id:      # it is now the main warehouse
            rows.pop(row_id)
            continue
        c1, c2, c3 = st.columns([4, 5, 1], vertical_alignment="bottom")
        options = [w["warehouse_id"] for w in warehouses if w["warehouse_id"] == warehouse_id
                   or (w["is_active"] and w["warehouse_id"] not in chosen)]
        picked = c1.selectbox("Warehouse", options, format_func=names.get, placeholder="Choose warehouse",
                              index=options.index(warehouse_id) if warehouse_id in options else None,
                              key=f"place_{key}_{row_id}", disabled=warehouse_id in stocked)
        taken = inv.taken_racks(assigned, picked, None if key == "new" else key)
        all_racks = {x["rack"] for x in locations if x["warehouse_id"] == picked}
        free = sorted(all_racks - taken, key=lambda v: (len(v), v))
        now = rack if picked == warehouse_id and rack in free else None
        new_rack = c2.selectbox("Rack No / Name", free, index=free.index(now) if now else None,
                                placeholder="Choose rack" if free else "No empty rack",
                                key=f"place_rack_{key}_{row_id}_{picked}")
        c3.button("❌", key=f"place_drop_{key}_{row_id}", on_click=rows.pop, args=(row_id, None),
                  disabled=warehouse_id in stocked, help="Move the stock out first" if warehouse_id in stocked else None)
        rows[row_id] = (picked, new_rack)
        if picked is None:
            problem = "Choose the warehouse, or remove the empty warehouse row."
            continue
        if not free:
            st.warning(f"{names[picked]}: {inv.NO_RACK}", icon="⚠️")
            full.append(names[picked])
        elif not new_rack and picked not in had:
            problem = f"Choose a rack for {names[picked]}."
        result.append((picked, new_rack))
    if len({wid for wid, _ in result}) != len(result):
        problem = "Each warehouse can be added only once."
    st.button("➕ Add warehouse", key=f"place_add_{key}", on_click=add_place,
              disabled=main_id is None)
    if main_id is None:
        st.caption("Choose the main warehouse first to add more warehouses.")
    return result, problem, full


def rack_taken(company_id, product_id, places):
    """Read again at saving time: someone else may have just used a rack."""
    now = inv.rack_map(company_id)
    return any(rack and rack in inv.taken_racks(now, warehouse_id, product_id) for warehouse_id, rack in places)


def readable(record):
    """Saved values written the way a person reads them, for the edit history."""
    record = dict(record)
    specs = json.loads(record.get("specifications") or "{}")
    record["specifications"] = ", ".join(f"{name}: {value}" for name, value in specs.items())
    for field in ("track_expiry", "track_batch", "track_serial", "track_warranty"):
        record[field] = "Yes" if record.get(field) else "No"
    return record


def log_edit(company_id, before, values, extra, changed, saved_prices):
    fields = ("product_name", "category", "brand", "packaging_type", "purchase_price", "selling_price",
              "stock_quantity", "minimum_stock")
    after = dict(zip(fields, values))
    after.pop("purchase_price")      # logged for each company below
    after.update({k: v for k, v in extra.items() if k != "opening_stock"})
    rows = find_changes(readable(before), readable(after),
                        {"sub_category": "Subcategory", "mrp": "MRP", "hsn_code": "HSN Code",
                         "unit_quantity": "Unit quantity", "unit_measure": "Unit", "packaging_type": "Packaging type", "rack": "Rack"})
    rows += [[f"Purchase price ({company})", f"{saved_prices[company]:,.2f}" if company in saved_prices else "-",
              f"{price:,.2f}"] for company, (_, price) in changed]
    save_history(company_id, "products", before["product_id"], rows)


@st.dialog("Product Details", width="large")
def view_popup(p, can_edit, found):
    company_id = p["company_id"]
    tabs = st.tabs(["Details", "Stock", "Batches & Serials", "Prices"])
    with tabs[0]:
        details(p, can_edit, found)
    with tabs[1]:
        stock_tab(company_id, p, can_edit)
    with tabs[2]:
        tracking_tab(company_id, p, can_edit)
    with tabs[3]:
        prices_tab(company_id, p, can_edit)


def stock_tab(company_id, p, can_edit):
    key = p["product_id"]
    lines = [x for x in inv.stock_by_location(company_id) if x["product_id"] == key]
    st.dataframe([{"Warehouse": x["warehouse"], "Rack": x["rack"] or "-", "Current": x["stock"], "Damaged": x["damaged"],
                   "Reserved": x["reserved"], "Available": x["available"]} for x in lines], hide_index=True)
    if can_edit:
        st.markdown("##### Stock adjustment")
        places = {x["warehouse"]: x["warehouse_id"] for x in lines}
        places.update({w["name"]: w["warehouse_id"] for w in inv.get_warehouses(company_id) if w["is_active"]})
        col1, col2, col3 = st.columns(3)
        place = col1.selectbox("At warehouse", list(places), key=f"aw_{key}")
        way = col2.selectbox("Change", ["Add", "Remove"], key=f"ac_{key}")
        amount = col3.number_input("Quantity", min_value=0.0, format="%g", key=f"aq_{key}")
        reason = st.text_input("Reason for adjustment", max_chars=300, key=f"ar_{key}").strip()
        if st.button("Adjust stock", key=f"ab_{key}", disabled=not (amount and reason)):
            saved, message = inv.adjust_stock(company_id, key, places[place],
                                              amount if way == "Add" else -amount, reason, date.today())
            if saved:
                done(message)
            st.error(message)
    st.markdown("##### Stock movement history")
    rows = inv.get_movements(company_id, date(2000, 1, 1), date.today(), key)
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.info("No stock movements yet.")


def tracking_tab(company_id, p, can_edit):
    key = p["product_id"]
    st.write(f"**Warranty:** {p.get('warranty_months') or 0} months. {p.get('warranty_terms') or ''}")
    if p.get("track_batch") or p.get("track_expiry"):
        st.markdown("##### Batches and expiry")
        rows = [b for b in inv.get_batches(company_id) if b["product_id"] == key]
        st.dataframe([{"Batch": b["batch_no"] or "-", "Expiry": str(b["expiry_date"] or "-"),
                       "Quantity": float(b["quantity"]), "Left": float(b["remaining"])} for b in rows], hide_index=True)
        if can_edit:
            st.caption("A batch is a record only. It does not change the stock.")
            col1, col2, col3 = st.columns(3)
            number = col1.text_input("Batch number", max_chars=100, key=f"bn_{key}").strip()
            expiry = col2.date_input("Expiry date", None, key=f"be_{key}")
            amount = col3.number_input("Batch quantity", min_value=0.0, format="%g", key=f"bq_{key}")
            if st.button("Add batch", key=f"bb_{key}"):
                if not amount or (p.get("track_batch") and not number) or (p.get("track_expiry") and not expiry):
                    st.warning("Enter the quantity and the batch number or expiry date.")
                elif inv.add_batch(company_id, key, number, expiry, amount):
                    done("Batch added.")
                else:
                    st.error("Could not add the batch.")
    if p.get("track_serial"):
        st.markdown("##### Serial numbers")
        rows = inv.get_serials(company_id, key)
        st.dataframe([{"Serial number": r["serial_no"], "Status": r["status"], "Purchase bill": r["bill_number"] or "-",
                       "Sale bill": r["sale_bill"] or "-"} for r in rows], hide_index=True)
        if can_edit:
            text = st.text_area("Add serial numbers, one on each line", key=f"sn_{key}")
            if st.button("Add serials", key=f"sb_{key}"):
                new = dict.fromkeys(line.strip()[:100] for line in text.splitlines() if line.strip())
                have = {r["serial_no"] for r in rows}
                added = sum(bool(inv.add_row("product_serials", {"company_id": company_id, "product_id": key,
                                                                 "serial_no": s, "status": "In stock"}))
                            for s in new if s not in have)
                if new:
                    done(f"{added} serial numbers added.")
                st.warning("Enter at least one serial number.")
            if rows:
                by_number = {r["serial_no"]: r["serial_id"] for r in rows}
                col1, col2 = st.columns(2)
                picked = col1.selectbox("Serial number", list(by_number), index=None, key=f"sp_{key}")
                status = col2.selectbox("New status", ["In stock", "Sold", "Returned", "Damaged"], key=f"ss_{key}")
                if st.button("Change serial status", key=f"sc_{key}", disabled=not picked):
                    inv.update_row("product_serials", "serial_id", company_id, by_number[picked], {"status": status})
                    done("Serial number updated.")
    if not (p.get("track_batch") or p.get("track_expiry") or p.get("track_serial")):
        st.info("Turn on batch, expiry or serial tracking by editing the product.")


def prices_tab(company_id, p, can_edit):
    key = p["product_id"]
    if can_edit:
        st.markdown("##### Supplier price comparison")
        latest = {}
        for h in company_prices(company_id, key):     # newest first
            latest.setdefault(h["company_name"], (float(h["purchase_price"]), str(h["day"])[:10]))
        if latest:
            best = min(price for price, _ in latest.values())
            st.dataframe([{"Supplier": firm, "Latest price (₹)": price, "Date": day,
                           "Cheapest": "✅" if price == best else ""}
                          for firm, (price, day) in sorted(latest.items(), key=lambda x: x[1][0])], hide_index=True)
        else:
            st.info("No supplier prices yet.")
    st.markdown("##### Custom customer prices")
    rows = inv.get_customer_prices(company_id, key)
    st.dataframe([{"Customer": r["customer_name"], "Phone": r["customer_phone"], "Price (₹)": float(r["price"])}
                  for r in rows], hide_index=True)
    st.caption("Billing uses this price when the name and mobile number match.")
    if can_edit:
        col1, col2, col3 = st.columns(3)
        name = col1.text_input("Customer name", max_chars=100, key=f"cn_{key}").strip()
        phone = col2.text_input("Customer phone", max_chars=20, key=f"cp_{key}").strip()
        price = col3.number_input("Special price (₹)", min_value=0.0, key=f"cv_{key}")
        if st.button("Save customer price", key=f"cs_{key}", disabled=not (name and price)):
            same = next((r for r in rows if (r["customer_name"].lower(), r["customer_phone"]) == (name.lower(), phone)),
                        None)
            if same:
                inv.update_row("customer_prices", "price_id", company_id, same["price_id"], {"price": price})
            else:
                inv.add_row("customer_prices", {"company_id": company_id, "product_id": key, "customer_name": name,
                                                "customer_phone": phone, "price": price})
            done("Customer price saved.")
        if rows:
            names = {f"{r['customer_name']} {r['customer_phone']}".strip(): r["price_id"] for r in rows}
            picked = st.selectbox("Remove a customer price", list(names), index=None, key=f"cr_{key}")
            if picked and st.button("Remove", key=f"cx_{key}"):
                inv.delete_row("customer_prices", "price_id", company_id, names[picked])
                done("Customer price removed.")
    st.markdown("##### Price history")
    price_history(company_id, p, can_edit)


def details(p, can_edit, found):
    """Shows only the details that are filled."""
    specs = json.loads(p.get("specifications") or "{}")
    rows = [("Product Code", code_of(p)), ("Product Name", label(p)),
            ("Category", p["category"]), ("Subcategory", p.get("sub_category")), ("Brand", p["brand"]),
            ("Barcode / EAN", p.get("barcode")), ("HSN Code", p.get("hsn_code")),
            ("Manufacturer", p.get("manufacturer")), ("Country of Origin", p.get("origin")),
            ("Model / Part Number", p.get("model_number")), ("Unit quantity", size(p)),
            *specs.items(),
            ("Selling Price", money(p.get("selling_price"))), ("Small Shopkeeper Price", money(p.get("retail_price"))),
            ("MRP", money(p.get("mrp"))), ("Direct Customer Price", money(p.get("direct_price"))),
            ("Tax Rate (%)", p.get("tax_rate")), ("Tax Pricing", p.get("tax_pricing")),
            ("Opening Stock", p.get("opening_stock")),
            ("Stock Quantity", p["stock_quantity"]), ("Minimum Stock", p["minimum_stock"] or None),
            ("Maximum Stock", p.get("maximum_stock") or None),
            ("Warehouse", p.get("warehouse")), ("Rack", p.get("rack")),
            ("Tracking", ", ".join(word for field, word in (("track_expiry", "Expiry"), ("track_batch", "Batch"),
                                   ("track_serial", "Serial"), ("track_warranty", "Warranty")) if p.get(field))),
            ("Supplier", ", ".join(d["company_name"] for d in found))]
    if can_edit:
        latest = {}
        for h in company_prices(p["company_id"], p["product_id"]):     # newest first
            latest.setdefault(h["company_name"], h["purchase_price"])
        rows += [(f"Purchase price from {firm}", money(price)) for firm, price in latest.items()]
    for title, value in rows:
        if value not in (None, ""):
            st.write(f"**{title}:** {value}")

    show_history(p["company_id"], "products", p["product_id"], hide="" if can_edit else "Purchase price")


def money(value):
    return f"₹{float(value):,.2f}" if value else None


def price_history(company_id, p, can_edit):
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


def summary_cards(company_id):
    c = stock_counts(company_id)
    return [("Total products", int(c["total"])), ("Low stock", int(c["low"] or 0)),
            ("Out of stock", int(c["empty"] or 0)), ("Active products", int(c["active"] or 0))]

def products_page(company_id):
    label = "➕ Add product" if can("Products", "Add") else None
    if top_bar(company_id, "Products", label):
        st.session_state.pop("specs_new", None)
        st.session_state.pop("places_new", None)
        st.session_state.pop("form_data_new", None)
        add_popup(company_id)
    products_page_content(company_id)