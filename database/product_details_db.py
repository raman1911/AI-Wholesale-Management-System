"""Extra product fields: sub category, package type and unit quantity."""
from .utils_db import _execute_commit, _fetch_all

COLUMNS = {"sub_category": "VARCHAR(50)", "package_type": "VARCHAR(30)", "unit_quantity": "DECIMAL(10,2)"}


def add_product_columns():
    """Add the new columns to the products table, once."""
    have = {row["Field"] for row in _fetch_all("SHOW COLUMNS FROM products")}
    return all(_execute_commit(f"ALTER TABLE products ADD COLUMN {name} {kind}")
               for name, kind in COLUMNS.items() if name not in have)


def save_product_details(company_id, product_id, sub_category, package_type, unit_quantity):
    query = """UPDATE products SET sub_category=%s, package_type=%s, unit_quantity=%s
               WHERE company_id=%s AND product_id=%s"""
    return _execute_commit(query, (sub_category, package_type, unit_quantity, company_id, product_id))


def get_bought_pairs(company_id):
    query = """SELECT supplier_id, product_id FROM purchases WHERE company_id=%s
               UNION SELECT supplier_id, product_id FROM supplier_prices WHERE company_id=%s"""
    return {(row["supplier_id"], row["product_id"]) for row in _fetch_all(query, (company_id, company_id))}