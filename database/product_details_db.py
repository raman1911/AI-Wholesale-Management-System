"""Product links with suppliers."""
from .utils_db import _fetch_all


def get_bought_pairs(company_id):
    query = """SELECT supplier_id, product_id FROM purchases WHERE company_id=%s
               UNION SELECT supplier_id, product_id FROM supplier_prices WHERE company_id=%s"""
    return {(row["supplier_id"], row["product_id"]) for row in _fetch_all(query, (company_id, company_id))}