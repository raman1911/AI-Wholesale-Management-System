"""Warns when a supplier lists something that is not in the master lists yet."""
import streamlit as st

from database import inventory_db as inv
from database.suppliers_db import get_suppliers


def setup_alert(company_id):
    suppliers = get_suppliers(company_id)
    checks = (("Categories", "category", [c["name"] for c in inv.get_categories(company_id)]),
              ("Brands", "brand_name", [b["name"] for b in inv.get_brands(company_id)]),
              ("Products", "product_names", [p["product_name"] for p in inv.get_products(company_id)]))
    lines = []
    for title, field, have in checks:
        have = {x.strip().lower() for x in have}
        missing = {n.strip() for s in suppliers for n in (s.get(field) or "").split(",")
                   if n.strip() and n.strip().lower() not in have}
        if missing:
            lines.append(f"**{title} to add:** {', '.join(sorted(missing))}")
    if lines:
        st.warning("Add in this order: category, brand, unit and packaging, then product.\n\n" + "\n\n".join(lines))