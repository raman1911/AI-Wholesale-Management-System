"""Product setup: categories with subcategories, brands, packaging types and units, and what they are linked to."""
import streamlit as st

from utils.rules import label
from database import products_db as inv
from database.purchases_db import get_suppliers
from dashboard.pages.warehouse_page import export_row
from utils.ui import can, section, setup_alert
from utils.dashboard_charts import kpi_cards, top_bar

PAGE = "Product Setup"
UNIT_TYPES = ["Count", "Weight", "Volume", "Length", "Other"]


def done(message):
    st.session_state["setup_message"] = message
    st.rerun()


def status(row):
    return "Active" if row["is_active"] else "Inactive"


def names_in(text):
    return [x.strip().lower() for x in (text or "").split(",") if x.strip()]


def supplier_choices(company_id, field, added):
    """Names from every supplier's list: each one once, without those already added."""
    taken = {name.strip().casefold() for name in added}
    choices = {}
    for d in get_suppliers(company_id):
        for name in (d.get(field) or "").split(","):
            name = name.strip()
            if name and name.casefold() not in taken:
                choices.setdefault(name.casefold(), name)      # "Parle" and "parle" are one name
    return sorted(choices.values(), key=str.casefold)


def pick_name(column, label, choices, key):
    value = column.selectbox(label, choices, index=None, accept_new_options=True, key=key,
                             placeholder="Choose from suppliers or type a new one")
    return (value or "").strip()


def product_rows(products, symbols):
    return [{"Product": label(p), "Category": p.get("category") or "-",
             "Subcategory": p.get("sub_category") or "-", "Brand": p.get("brand") or "-",
             "Packaging Type": symbols.get(p.get("packaging_type"), p.get("packaging_type")) or "-",
             "Unit": p.get("unit_measure") or "-"} for p in products]


def table_or_note(rows, note):
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.info(note)


@st.dialog("Details", width="large")
def view_popup(details, suppliers, products):
    """suppliers is None for packaging types and units, which are linked to products only."""
    for label, value in details.items():
        st.write(f"**{label}:** {value}")
    if suppliers is not None:
        st.subheader("Linked suppliers", anchor=False)
        table_or_note([{"Supplier": d["company_name"], "Phone": d.get("phone") or "-",
                        "Supplier's products": d.get("product_names") or "-"} for d in suppliers],
                      "No supplier lists this yet.")
    st.subheader("Linked products", anchor=False)
    table_or_note(products, "No products use this yet.")


# ---------- category form: subcategories are added to a list, like racks in a warehouse ----------
def add_sub(key):
    name = st.session_state.get(f"new_sub_{key}", "").strip()
    subs = st.session_state[f"subs_{key}"]
    if not name:
        st.session_state[f"sub_note_{key}"] = "Enter the subcategory name."
    elif name.casefold() in (s["name"].casefold() for s in subs):
        st.session_state[f"sub_note_{key}"] = "This subcategory is already in the list."
    else:
        subs.append({"name": name, "row": None})
        st.session_state[f"new_sub_{key}"] = ""


def remove_sub(company_id, key, index):
    sub = st.session_state[f"subs_{key}"][index]
    if sub["row"] and inv.category_use(company_id, sub["row"]):
        st.session_state[f"sub_note_{key}"] = f"{sub['name']} has products, so it cannot be removed."
    else:
        st.session_state[f"subs_{key}"].pop(index)


def open_category(company_id, row, categories):
    key = row["category_id"] if row else "new"
    for name in ("subs_", "new_sub_", "sub_note_"):
        st.session_state.pop(f"{name}{key}", None)
    category_form(company_id, row, categories)


def next_code(categories):
    used = [int(c["code"][3:]) for c in categories
            if (c.get("code") or "").startswith("CAT") and c["code"][3:].isdecimal()]
    return f"CAT{max(used, default=0) + 1:03d}"


@st.dialog("Category", width="large")
def category_form(company_id, row, categories):
    key = row["category_id"] if row else "new"
    saved = [c for c in categories if row and c["parent"] == row["name"]]
    draft = f"subs_{key}"
    if draft not in st.session_state:
        st.session_state[draft] = [{"name": c["name"], "row": c} for c in saved]
    code = row.get("code") if row else next_code(categories)
    left, right = st.columns(2)
    mains = [c["name"] for c in categories if not c["parent"]]
    if row:
        name = left.text_input("Category name *", row["name"], disabled=True, key=f"cat_name_{key}")
    else:
        name = pick_name(left, "Category name *", supplier_choices(company_id, "category", mains), "cat_name_new")
    right.text_input("Category code", code, disabled=True, key=f"cat_code_{key}_{code}")

    with st.container(border=True):
        st.markdown("**Subcategories *** (add at least one)")
        if not st.session_state[draft]:
            st.caption("No subcategories added yet.")
        for n, sub in enumerate(st.session_state[draft]):
            text, cross = st.columns([8, 1], vertical_alignment="center")
            text.text(sub["name"])
            cross.button("✖", key=f"drop_{key}_{n}_{sub['name']}", help="Remove subcategory",
                         on_click=remove_sub, args=(company_id, key, n))
        text, button = st.columns([6, 1], vertical_alignment="bottom")
        text.text_input("Subcategory name", max_chars=50, key=f"new_sub_{key}")
        button.button("Add", key=f"add_sub_{key}", on_click=add_sub, args=(key,), width="stretch")
        note = st.session_state.pop(f"sub_note_{key}", None)
        if note:
            st.warning(note)

    if not st.button("Save category", type="primary", key=f"save_cat_{key}"):
        return
    if not name:
        st.warning("Enter the category name.")
        return
    if st.session_state.get(f"new_sub_{key}", "").strip():
        st.warning("Click Add to put the typed subcategory in the list, or clear the box.")
        return
    if not st.session_state[draft]:
        st.warning("Add at least one subcategory.")
        return
    if not row and (len(name) > 100 or name.casefold() in (m.casefold() for m in mains)):
        st.warning("This category already exists, or the name is longer than 100 characters.")
        return
    if not row and not inv.add_row("categories", {"company_id": company_id, "parent": "", "name": name,
                                                  "code": code, "is_active": 1}):
        st.error("Could not save. This category may already exist.")
        return
    subs = st.session_state[draft]
    kept = {s["row"]["category_id"] for s in subs if s["row"]}
    for c in saved:
        if c["category_id"] not in kept and not inv.delete_category(company_id, c):
            st.error(f"Could not remove {c['name']}.")
            return
    failed = [s["name"] for s in subs if not s["row"] and not inv.add_row(
        "categories", {"company_id": company_id, "parent": name, "name": s["name"], "is_active": 1})]
    if failed:
        st.error(f"These subcategories were not saved: {', '.join(failed)}.")
        return
    done("Category saved.")


@st.dialog("Add brand")
def brand_form(company_id):
    added = [b["name"] for b in inv.get_brands(company_id)]
    name = pick_name(st, "Brand name *", supplier_choices(company_id, "brand_name", added), "brand_new")
    if st.button("Save brand", type="primary"):
        if not name:
            st.warning("Enter the brand name.")
        elif len(name) > 100 or name.casefold() in (b.casefold() for b in added):
            st.warning("This brand already exists, or the name is longer than 100 characters.")
        elif inv.add_row("brands", {"company_id": company_id, "name": name, "is_active": 1}):
            done("Brand saved.")
        else:
            st.error("Could not save. This brand may already exist.")


@st.dialog("Add packaging type")
def packaging_type_form(company_id):
    name = st.text_input("Packaging type name *", max_chars=20, placeholder="Packet", key="packaging_type_new").strip()
    symbol = st.text_input("Symbol *", max_chars=10, placeholder="pkt", key="packaging_type_symbol").strip()
    if st.button("Save packaging type", type="primary"):
        if not name or not symbol:
            st.warning("Enter the packaging type name and symbol.")
        elif inv.add_row("packaging_types", {"company_id": company_id, "name": name, "symbol": symbol,
                                             "is_active": 1}):
            done("Packaging type saved.")
        else:
            st.error("Could not save. This packaging type may already exist.")


@st.dialog("Add unit")
def unit_form(company_id):
    name = st.text_input("Unit name *", max_chars=20, placeholder="Kilogram", key="unit_new").strip()
    symbol = st.text_input("Symbol *", max_chars=10, placeholder="kg", key="unit_symbol").strip()
    saved = [u["unit_type"] for u in inv.get_measure_units(company_id) if u.get("unit_type")]
    types = list({t.casefold(): t for t in UNIT_TYPES + saved}.values())      # no repeats
    kind = st.selectbox("Type *", types, index=None, accept_new_options=True, key="unit_type",
                        placeholder="Choose a type or type a new one")
    kind = (kind or "").strip()
    if st.button("Save unit", type="primary"):
        if not name or not symbol or not kind:
            st.warning("Enter the unit name, symbol and type.")
        elif len(kind) > 30:
            st.warning("Keep the type within 30 characters.")
        elif inv.add_row("measure_units", {"company_id": company_id, "name": name, "symbol": symbol,
                                           "unit_type": kind, "is_active": 1}):
            done("Unit saved.")
        else:
            st.error("Could not save. This unit may already exist.")


# ---------- every list: sort by, order and the last 10 entries ----------
def sort_boxes(columns, key):
    """The two boxes inside Filters. Newest first unless changed."""
    return (st.selectbox("Sort by", columns, key=f"sort_{key}"),
            st.selectbox("Order", ["Descending", "Ascending"], key=f"order_{key}"))


def arrange(items, column, order, filtered, row_of=lambda item: item):
    """Returns (all in the chosen order, the ones to show on screen)."""
    def value(item):
        x = row_of(item)[column]
        return (0, x, "") if isinstance(x, (int, float)) else (1, 0, str(x).casefold())

    items = sorted(items, key=value, reverse=order == "Descending")
    if not filtered and column == "No" and order == "Descending" and len(items) > 10:
        st.caption("Showing the last 10 entries. Search or filter to see older ones.")
        return items, items[:10]
    return items, items


# ---------- the list used by all four tabs ----------
def record_list(company_id, label, records, table, key, can_edit, on_add, on_edit=None):
    """records is a list of (row, shown columns, linked suppliers, linked products)."""
    head, button = st.columns([4, 1], vertical_alignment="bottom")
    head.subheader(label, anchor=False)
    if can_edit and button.button(f"➕ Add {label.lower()}", type="primary", key=f"add_{table}", width="stretch"):
        on_add()
    # No follows the order in which entries were added
    ordered = sorted(records, key=lambda r: r[0][key])
    records = [(row, {"No": n, **shown}, suppliers, products)
               for n, (row, shown, suppliers, products) in enumerate(ordered, 1)]
    columns = list(records[0][1]) if records else ["No"]
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    term = left.text_input("🔍 Search", key=f"find_{table}").strip().casefold()
    with right.popover("Filters", width="stretch"):
        wanted = st.selectbox("Status", ["All", "Active", "Inactive"], key=f"status_{table}")
        column, order = sort_boxes(columns, table)
    found = [r for r in records if wanted in ("All", r[1]["Status"])
             and term in " ".join(str(v) for k, v in r[1].items() if k != "No").casefold()]
    if not found:
        st.info("Nothing matches your search." if records else f"No {label.lower()} added yet.")
        return
    every, found = arrange(found, column, order, term or wanted != "All", row_of=lambda r: r[1])

    widths = [0.6] + [1.4] * (len(columns) - 1) + [3.4]
    for cell, title in zip(st.columns(widths), [*columns, "Action"]):
        cell.markdown(f"**{title}**")
    for row, shown, suppliers, products in found:
        number = row[key]
        cells = st.columns(widths, vertical_alignment="center")
        for cell, value in zip(cells, shown.values()):
            cell.write(str(value))
        view, edit, change = cells[-1].columns([1, 1, 1.6])
        if view.button("View", key=f"view_{table}_{number}"):
            view_popup({k: v for k, v in shown.items() if k != "No"}, suppliers, products)
        if can_edit and on_edit and edit.button("Edit", key=f"edit_{table}_{number}"):
            on_edit(row)
        if can_edit and change.button("Deactivate" if row["is_active"] else "Activate",
                                      key=f"toggle_{table}_{number}"):
            if inv.update_row(table, key, company_id, number, {"is_active": int(not row["is_active"])}):
                done("Status changed.")
            st.error("Could not change the status. Please try again.")
    export_row([r[1] for r in every], table, label)


@st.dialog("Product details", width="large")
def product_popup(row):
    for title, value in row.items():
        st.write(f"**{title}:** {value}")


def product_list(products, symbols):
    """Newest first, one line per product with a View button, then the export buttons."""
    rows = product_rows(products, symbols)
    rows = [{"No": len(rows) - n, **row} for n, row in enumerate(rows)]
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    term = left.text_input("🔍 Search product, category or brand", key="find_linked").strip().casefold()
    with right.popover("Filters", width="stretch"):
        category = st.selectbox("Category", ["All"] + sorted({r["Category"] for r in rows}), key="linked_category")
        brand = st.selectbox("Brand", ["All"] + sorted({r["Brand"] for r in rows}), key="linked_brand")
        column, order = sort_boxes(list(rows[0]) if rows else ["No"], "linked")
    found = [r for r in rows if category in ("All", r["Category"]) and brand in ("All", r["Brand"])
             and term in " ".join(str(r[c]) for c in ("Product", "Category", "Subcategory", "Brand")).casefold()]
    if not found:
        st.info("Nothing matches your search." if rows else "No products added yet.")
        return
    every, found = arrange(found, column, order, term or category != "All" or brand != "All")
    widths = [0.6, 2, 1.3, 1.3, 1.1, 1.3, 0.8, 1]
    for cell, title in zip(st.columns(widths), [*found[0], "Action"]):
        cell.markdown(f"**{title}**")
    for row in found:
        cells = st.columns(widths, vertical_alignment="center")
        for cell, value in zip(cells, row.values()):
            cell.write(str(value))
        if cells[-1].button("View", key=f"linked_{row['No']}"):
            product_popup(row)
    export_row(every, "linked_products", "Linked products")


def product_setup_page(company_id):
    message = st.session_state.pop("setup_message", None)
    if message:
        st.toast(message, icon="✅")
    can_edit = can(PAGE, "Edit")
    top_bar(company_id, PAGE)
    inv.import_from_products(company_id)
    setup_alert(company_id)
    categories = inv.get_categories(company_id)
    for c in categories:      # categories that came from products or older versions get a code
        if not c["parent"] and not c.get("code"):
            c["code"] = next_code(categories)
            inv.update_row("categories", "category_id", company_id, c["category_id"], {"code": c["code"]})
    mains = [c for c in categories if not c["parent"]]
    brands, packaging_types = inv.get_brands(company_id), inv.get_packaging_types(company_id)
    measure_units = inv.get_measure_units(company_id)
    suppliers = get_suppliers(company_id)
    products = sorted(inv.get_products(company_id), key=lambda p: p["product_id"], reverse=True)
    symbols = {u["name"]: u.get("symbol") or u["name"] for u in packaging_types}

    def linked(column, name, supplier_field=None):
        same = name.lower()
        sellers = None if not supplier_field else [d for d in suppliers if same in names_in(d.get(supplier_field))]
        return sellers, [p for p in products if (p.get(column) or "").lower() == same]

    view = section(["Overview", "Category", "Brand", "Packaging Type", "Unit"], "setup")
    if view == "Overview":
        st.subheader("Overview", anchor=False)
        kpi_cards([("Categories", len(mains)), ("Subcategories", len(categories) - len(mains)),
                   ("Brands", len(brands)), ("Packaging Types", len(packaging_types)),
                   ("Units", len(measure_units))])
        st.subheader("Linked products", anchor=False)
        product_list(products, symbols)
    elif view == "Category":
        records = []
        for c in mains:
            sellers, items = linked("category", c["name"], "category")
            subs = ", ".join(x["name"] for x in categories if x["parent"] == c["name"])
            records.append((c, {"Code": c["code"], "Category": c["name"], "Subcategories": subs or "-",
                                "Suppliers": len(sellers), "Products": len(items), "Status": status(c)},
                            sellers, product_rows(items, symbols)))
        record_list(company_id, "Category", records, "categories", "category_id", can_edit,
                    lambda: open_category(company_id, None, categories),
                    lambda row: open_category(company_id, row, categories))
    elif view == "Brand":
        records = []
        for b in brands:
            sellers, items = linked("brand", b["name"], "brand_name")
            records.append((b, {"Brand": b["name"], "Suppliers": len(sellers), "Products": len(items),
                                "Status": status(b)}, sellers, product_rows(items, symbols)))
        record_list(company_id, "Brand", records, "brands", "brand_id", can_edit, lambda: brand_form(company_id))
    elif view == "Packaging Type":
        records = []
        for u in packaging_types:
            _, items = linked("packaging_type", u["name"])
            records.append((u, {"Packaging Type": u["name"], "Symbol": u.get("symbol") or "-",
                                "Products": len(items), "Status": status(u)},
                            None, product_rows(items, symbols)))
        record_list(company_id, "Packaging Type", records, "packaging_types", "packaging_type_id", can_edit,
                    lambda: packaging_type_form(company_id))
    else:
        records = []
        for u in measure_units:
            names = {str(u.get(f) or "").lower() for f in ("name", "symbol")} - {""}
            items = [p for p in products if (p.get("unit_measure") or "").lower() in names]
            records.append((u, {"Unit": u["name"], "Symbol": u.get("symbol") or "-",
                                "Type": u.get("unit_type") or "-", "Products": len(items), "Status": status(u)},
                            None, product_rows(items, symbols)))
        record_list(company_id, "Unit", records, "measure_units", "measure_unit_id", can_edit,
                    lambda: unit_form(company_id))