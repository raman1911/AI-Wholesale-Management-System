"""Every query of the Suppliers page."""
from .utils_db import _execute_commit, _fetch_all, _fetch_one, actor


def supplier_exists(company_id, company_name):
    query = """SELECT supplier_id FROM suppliers WHERE company_id=%s AND company_name=%s"""
    return _fetch_one(query, (company_id, company_name))


def get_suppliers(company_id, search=None):
    query = """SELECT * FROM suppliers WHERE company_id=%s"""

    params = [company_id]

    if search:
        query += """ AND (company_name LIKE %s OR supplier_name LIKE %s OR email LIKE %s OR phone LIKE %s)"""
        like_search = f"%{search}%"

        params.extend([like_search, like_search, like_search, like_search])

    query += """ ORDER BY company_name ASC"""
    return _fetch_all(query, params)


def save_supplier(company_id, data, supplier_id=None):
    """Adds a supplier, or updates it when supplier_id is given."""
    existing = supplier_exists(company_id, data["company_name"])
    if existing and existing["supplier_id"] != supplier_id:
        return False

    if supplier_id:
        data = {**data, "updated_by": actor()}
        changes = ", ".join(f"{column}=%s" for column in data)
        return _execute_commit(f"UPDATE suppliers SET {changes} WHERE supplier_id=%s AND company_id=%s",
                               (*data.values(), supplier_id, company_id))

    data = {**data, "created_by": actor()}
    columns = ", ".join(["company_id", *data])
    places = ", ".join(["%s"] * (len(data) + 1))
    return _execute_commit(f"INSERT INTO suppliers({columns}) VALUES({places})", (company_id, *data.values()))


def search_suppliers(company_id, text):
    return _fetch_all("""SELECT company_name, supplier_name, phone FROM suppliers
                         WHERE company_id=%s AND company_name LIKE %s LIMIT 20""", (company_id, f"%{text}%"))


def supplier_purchases(company_id, supplier_id):
    return _fetch_all("""SELECT t.purchase_date, t.bill_number, p.product_name, t.quantity, t.purchase_price,
                                t.total_amount
                         FROM purchases t LEFT JOIN products p ON p.product_id=t.product_id
                         WHERE t.company_id=%s AND t.supplier_id=%s ORDER BY t.purchase_date DESC""",
                      (company_id, supplier_id))


def supplier_payments(company_id, supplier_id):
    return _fetch_all("""SELECT paid_date, bill_number, mode, amount FROM purchase_payments
                         WHERE company_id=%s AND supplier_id=%s ORDER BY paid_date DESC""",
                      (company_id, supplier_id))


def supplier_returns(company_id, supplier_id):
    return _fetch_all("""SELECT r.return_id, r.return_date, r.bill_number, p.product_name, r.quantity, r.amount,
                                r.reason
                         FROM returns r LEFT JOIN products p ON p.product_id=r.product_id
                         WHERE r.company_id=%s AND r.kind='purchase' AND r.party_id=%s
                         ORDER BY r.return_id DESC""", (company_id, supplier_id))


def supplier_price_history(company_id, supplier_id):
    return _fetch_all("""SELECT x.day, p.product_name, x.purchase_price FROM (
                             SELECT product_id, purchase_price, price_date AS day FROM supplier_prices
                             WHERE company_id=%s AND supplier_id=%s
                             UNION ALL
                             SELECT product_id, purchase_price, purchase_date FROM purchases
                             WHERE company_id=%s AND supplier_id=%s) x
                         JOIN products p ON p.product_id=x.product_id
                         WHERE x.purchase_price > 0 ORDER BY x.day DESC""",
                      (company_id, supplier_id, company_id, supplier_id))