"""Categories, subcategories, brands, units, conversions and category-wise products."""
import streamlit as st

from database import inventory_db as inv
from utils.access import can
from utils.inventory_ui import bar, card, top
from utils.dashboard_charts import header, kpi_cards

EXAMPLES = [("pieces", "", 1), ("boxes", "", 1), ("kg", "", 1), ("grams", "kg", 0.001), ("litres", "", 1),
            ("metres", "", 1)]


def done(message):
    st.session_state["category_message"] = message
    st.rerun()


def category_unit_page(company_id):
    message = st.session_state.pop("category_message", None)
    if message:
        st.toast(message, icon="✅")
    header(company_id, "Categories & Units", "Categories, subcategories and units used by your products.")
    inv.import_from_products(company_id)
    categories, units, brands = inv.get_categories(company_id), inv.get_units(company_id), inv.get_brands(company_id)
    kpi_cards([("Categories", sum(not c["parent"] for c in categories)),
               ("Subcategories", sum(bool(c["parent"]) for c in categories)),
               ("Units", len(units)), ("Conversion rules", sum(bool(u["base_unit"]) for u in units))])
    used = {}
    for r in inv.products_by_category(company_id):
        name = r["category"] or "Uncategorised"
        used[name] = used.get(name, 0) + 1
    left, right = st.columns([2, 1])
    bar(left.container(border=True), "Products per category", top(used))
    with right, card("Category tree"):
        for main in (c for c in categories if not c["parent"]):
            st.markdown(f"📁 **{main['name']}** ({used.get(main['name'], 0)})")
            for sub in (c for c in categories if c["parent"] == main["name"]):
                st.markdown(f"- {sub['name']}")
        if not categories:
            st.caption("No categories yet.")
    if not can("Categories & Units", "Edit"):
        listing(company_id, categories)
        return
    tabs = st.tabs(["Categories", "Brands", "Units & Conversions", "Products by Category", "Packaging Types"])
    with tabs[0]:
        category_tab(company_id, categories)
    with tabs[1]:
        name_tab(company_id, brands, "brands", "brand", "brand_id", "Brand")
    with tabs[2]:
        master, setup = st.columns([3, 2])
        with master, card("Unit master"):
            unit_tab(company_id, units)
        with setup, card("Conversion setup"):
            conversion_tab(company_id, units)
    with tabs[3]:
        listing(company_id, categories)
    with tabs[4]:
        name_tab(company_id, inv.get_packages(company_id), "package_types", "package_type", "package_id",
                 "Packaging type")


def status(row):
    return "Active" if row["is_active"] else "Inactive"


def title(row):
    return f"{row['parent']} › {row['name']}" if row["parent"] else row["name"]


def category_tab(company_id, categories):
    table, panel = st.columns([3, 2])
    counts = {c["category_id"]: len(inv.category_use(company_id, c)) for c in categories}
    table.dataframe([{"Category": c["parent"] or c["name"], "Subcategory": c["name"] if c["parent"] else "",
                   "Description": c["description"] or "", "Status": status(c), "Products": counts[c["category_id"]]}
                  for c in categories], hide_index=True, use_container_width=True)
    with panel, card("Add / edit category"):
        by_id = {c["category_id"]: c for c in categories}
        picked = st.selectbox("Create new or edit", [0] + list(by_id), key="cat_pick",
                              format_func=lambda i: title(by_id[i]) if i else "➕ New category")
        row = by_id.get(picked)
        key = picked or "new"
        parent = ""
        if not row:
            mains = [c["name"] for c in categories if not c["parent"] and c["is_active"]]
            parent = st.selectbox("Parent category (leave empty for a main category)", [""] + mains, key="cat_parent")
        name = st.text_input("Name", row["name"] if row else "", max_chars=50 if (row or {}).get("parent") or parent else 100,
                             key=f"cname_{key}").strip()
        description = st.text_input("Description", (row or {}).get("description") or "", max_chars=300,
                                    key=f"cdesc_{key}").strip()
        active = st.checkbox("Active", bool(row["is_active"]) if row else True, key=f"cact_{key}")
        if st.button("Save category", type="primary", disabled=not name):
            saved = (inv.rename_category(company_id, row, name, description, int(active)) if row else
                     inv.add_row("categories", {"company_id": company_id, "parent": parent, "name": name,
                                                "description": description, "is_active": int(active)}))
            if saved:
                done("Category saved.")
            st.error("Could not save. This name may already exist.")
        if row:
            delete_category(company_id, row, categories, counts[picked])


def delete_category(company_id, row, categories, used):
    st.markdown("##### Delete")
    if not row["parent"] and any(c["parent"] == row["name"] for c in categories):
        st.info("Delete its subcategories first.")
        return
    move_to = None
    if used:
        others = {c["category_id"]: c for c in categories if c["category_id"] != row["category_id"]
                  and c["is_active"] and bool(c["parent"]) == bool(row["parent"])}
        st.warning(f"{used} products use this. Choose where to move them before deleting.")
        choice = st.selectbox("Move products to", list(others), index=None, format_func=lambda i: title(others[i]))
        move_to = others.get(choice)
    if st.button("Delete category", disabled=bool(used) and not move_to):
        if inv.delete_category(company_id, row, move_to):
            done("Category deleted.")
        st.error("Could not delete the category.")


def name_tab(company_id, rows, table, column, key, label):
    """Add, view, edit and activate/deactivate brands or packaging types."""
    st.dataframe([{label: r["name"], "Status": status(r)} for r in rows], hide_index=True)
    by_name = {r["name"]: r for r in rows}
    picked = st.selectbox("Add new or edit", ["➕ New"] + list(by_name), key=f"{table}_pick")
    row = by_name.get(picked)
    rid = row[key] if row else "new"
    name = st.text_input(f"{label} name", row["name"] if row else "", max_chars=30, key=f"{table}_name_{rid}").strip()
    active = st.checkbox("Active", bool(row["is_active"]) if row else True, key=f"{table}_on_{rid}")
    if st.button(f"Save {label.lower()}", type="primary", disabled=not name, key=f"{table}_save"):
        data = {"name": name, "is_active": int(active)}
        saved = (inv.rename_brand_or_unit(company_id, table, column, key, row, data) if row else
                 inv.add_row(table, {"company_id": company_id, **data}))
        if saved:
            done(f"{label} saved.")
        st.error("Could not save. This name may already exist.")
    if row:
        delete_named(company_id, table, column, key, row, [r["name"] for r in rows if r["is_active"]])


def delete_named(company_id, table, column, key, row, choices):
    used = len(inv.name_use(company_id, column, row["name"]))
    move_to = None
    if used:
        st.warning(f"{used} products use '{row['name']}'. Choose a replacement before deleting.")
        move_to = st.selectbox("Move products to", [c for c in choices if c != row["name"]], index=None,
                               key=f"move_{table}")
    if st.button(f"Delete {column}", disabled=bool(used) and not move_to):
        if inv.delete_brand_or_unit(company_id, table, column, key, row, move_to):
            done(f"{column.title()} deleted.")
        st.error("Could not delete. Other units may be defined from this unit.")


def unit_tab(company_id, units):
    st.dataframe([{"Unit": u["name"], "Type": "Alternative" if u["base_unit"] else "Base",
                   "Rule": f"1 {u['name']} = {float(u['factor']):g} {u['base_unit']}" if u["base_unit"] else "",
                   "Status": status(u)} for u in units], hide_index=True, use_container_width=True)
    have = {u["name"].lower() for u in units}
    missing = [e for e in EXAMPLES if e[0] not in have]
    if missing and st.button("Add common units: " + ", ".join(e[0] for e in missing)):
        for name, base, factor in EXAMPLES:
            if name not in have:
                inv.add_row("units", {"company_id": company_id, "name": name, "base_unit": base, "factor": factor,
                                      "is_active": 1})
        done("Units added.")
    by_name = {u["name"]: u for u in units}
    picked = st.selectbox("Add new or edit", ["➕ New unit"] + list(by_name), key="unit_pick")
    row = by_name.get(picked)
    key = row["unit_id"] if row else "new"
    name = st.text_input("Unit name", row["name"] if row else "", max_chars=20, key=f"uname_{key}").strip()
    bases = [""] + [u["name"] for u in units if not u["base_unit"] and u["name"] != (row or {}).get("name")]
    now = row["base_unit"] if row else ""
    base = st.selectbox("Base unit (leave empty if this is a base unit)", bases,
                        index=bases.index(now) if now in bases else 0, key=f"ubase_{key}")
    factor = 1.0
    if base:
        factor = st.number_input(f"1 {name or 'unit'} equals how many {base}?", min_value=0.0001, format="%.4f",
                                 value=float(row["factor"]) if row else 1.0, key=f"ufactor_{key}")
    active = st.checkbox("Active", bool(row["is_active"]) if row else True, key=f"uact_{key}")
    if st.button("Save unit", type="primary", disabled=not name):
        data = {"name": name, "base_unit": base, "factor": factor, "is_active": int(active)}
        if row and base and any(u["base_unit"] == row["name"] for u in units):
            st.warning("Other units are defined from this one, so it must stay a base unit.")
        elif (inv.rename_brand_or_unit(company_id, "units", "unit", "unit_id", row, data) if row else
              inv.add_row("units", {"company_id": company_id, **data})):
            done("Unit saved.")
        else:
            st.error("Could not save. This unit may already exist.")
    if row:
        delete_named(company_id, "units", "unit", "unit_id", row, [u["name"] for u in units if u["is_active"]])


def conversion_tab(company_id, units):
    st.markdown("##### Unit converter")
    by_name = {u["name"]: u for u in units if u["is_active"]}
    if by_name:
        col1, col2, col3 = st.columns(3)
        amount = col1.number_input("Quantity", min_value=0.0, value=1.0, format="%g")
        source = col2.selectbox("From unit", list(by_name))
        root = by_name[source]["base_unit"] or source
        family = [n for n, u in by_name.items() if (u["base_unit"] or n) == root]
        target = col3.selectbox("To unit", family)
        rate = lambda n: float(by_name[n]["factor"]) if by_name[n]["base_unit"] else 1.0
        st.success(f"{amount:g} {source} = {round(amount * rate(source) / rate(target), 4):g} {target}")

    st.markdown("##### Packaging conversion")
    packs = inv.packed_products(company_id)
    if not packs:
        st.info("Set 'Packaging Type' and 'Units per Pack' on a product to convert its packs.")
        return
    st.dataframe([{"Product": p["product_name"], "Rule": f"1 {p['package_type'] or 'pack'} = "
                   f"{p['units_per_pack']} units"} for p in packs], hide_index=True)
    by_id = {p["product_id"]: p for p in packs}
    col1, col2 = st.columns(2)
    product = by_id[col1.selectbox("Product", list(by_id), format_func=lambda i: by_id[i]["product_name"])]
    count = col2.number_input("Number of packs", min_value=0, value=1)
    st.success(f"{count} {product['package_type'] or 'pack'} = {count * product['units_per_pack']} units")


def listing(company_id, categories):
    mains = [c["name"] for c in categories if not c["parent"]]
    chosen = st.selectbox("Category", ["All"] + mains, key="list_cat")
    rows = inv.products_by_category(company_id)
    st.dataframe([{"Category": r["category"] or "-", "Subcategory": r["sub_category"] or "-",
                   "Product": r["product_name"], "Brand": r["brand"] or "-", "Unit": r["unit"] or "-",
                   "Stock": r["stock_quantity"]} for r in rows if chosen in ("All", r["category"])],
                 hide_index=True, use_container_width=True)