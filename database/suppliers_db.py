from .utils_db import _execute_commit, _fetch_all, _fetch_one

def supplier_exists(company_id, company_name):
    query = """SELECT supplier_id FROM suppliers WHERE company_id=%s AND company_name=%s"""
    return _fetch_one(query, (company_id, company_name))

def get_suppliers(company_id, search=None):
    query = """SELECT supplier_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name FROM suppliers WHERE company_id=%s"""

    params = [company_id]

    if search:
        query += """ AND (company_name LIKE %s OR supplier_name LIKE %s OR email LIKE %s OR phone LIKE %s)"""
        like_search = f"%{search}%"

        params.extend([like_search, like_search, like_search, like_search])

    query += """ ORDER BY company_name ASC"""
    return _fetch_all(query, params)

def get_supplier_by_id(company_id, supplier_id):
    query = """SELECT supplier_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name FROM suppliers WHERE company_id=%s AND supplier_id=%s"""
    return _fetch_one(query, (company_id, supplier_id))

def add_supplier(company_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name=""):
    if supplier_exists(company_id, company_name):
        return False

    query = """INSERT INTO suppliers(company_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""
    return _execute_commit(query, (company_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name), fetch_lastrow=True)

def update_supplier(supplier_id, company_id, company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name=""):
    existing = supplier_exists(company_id, company_name)
    if existing and existing["supplier_id"] != supplier_id:
        return False

    query = """ UPDATE suppliers
    SET company_name=%s, supplier_name=%s, phone=%s, email=%s, gst_number=%s, address=%s, city=%s, state=%s, category=%s, product_names=%s, brand_name=%s
    WHERE supplier_id=%s AND company_id=%s
    """
    return _execute_commit(query, (company_name, supplier_name, phone, email, gst_number, address, city, state, category, product_names, brand_name, supplier_id, company_id))

def delete_supplier(supplier_id, company_id):
    query = """ DELETE FROM suppliers WHERE supplier_id=%s AND company_id=%s"""
    return _execute_commit(query, (supplier_id, company_id))


def supplier_has_purchases(company_id, company_name):
    """True if there are one or more purchases or waiting orders for this company name."""
    for table, extra in (("purchases", ""), ("purchase_orders", "AND t.status='Waiting'")):
        query = f"""SELECT COUNT(*) AS total FROM {table} t
                    JOIN suppliers s ON s.supplier_id = t.supplier_id
                    WHERE s.company_id=%s AND s.company_name=%s {extra}"""
        row = _fetch_one(query, (company_id, company_name))
        if row is None or row["total"] > 0:      # if the check fails, do not delete
            return True
    return False


def get_owed(company_id):
    """What we still have to pay each supplier: {supplier_id: amount}."""
    owed = {}
    for query, sign in (("SELECT supplier_id, SUM(total_amount) AS amount FROM purchases WHERE company_id=%s GROUP BY supplier_id", 1),
                        ("SELECT supplier_id, SUM(amount) AS amount FROM purchase_payments WHERE company_id=%s GROUP BY supplier_id", -1)):
        for row in _fetch_all(query, (company_id,)):
            owed[row["supplier_id"]] = owed.get(row["supplier_id"], 0) + sign * float(row["amount"] or 0)
    rows = _fetch_all("""SELECT party_id, SUM(COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0)) AS amount FROM bill_charges
                         WHERE company_id=%s AND kind='purchase' GROUP BY party_id""", (company_id,))
    for row in rows:
        owed[row["party_id"]] = owed.get(row["party_id"], 0) + float(row["amount"] or 0)
    return owed