from .extras_db import get_charges
from .utils_db import _execute_commit, _fetch_all, _fetch_one


def purchase_exists(company_id, bill_number):
    query = "SELECT purchase_id FROM purchases WHERE company_id=%s AND bill_number=%s LIMIT 1"
    return _fetch_one(query, (company_id, bill_number))


def get_purchase_orders(company_id, search=None):
    """One row for each item. Used by Home and Reports."""
    query = """SELECT p.purchase_id, p.bill_number, p.purchase_date, p.quantity, p.purchase_price,
                      p.total_amount, d.company_name AS supplier_name, pr.product_name, p.created_at
               FROM purchases p
               LEFT JOIN suppliers d ON p.supplier_id = d.supplier_id
               LEFT JOIN products pr ON p.product_id = pr.product_id
               WHERE p.company_id=%s"""
    params = [company_id]

    if search:
        query += " AND (p.bill_number LIKE %s OR d.company_name LIKE %s OR pr.product_name LIKE %s)"
        params.extend([f"%{search}%"] * 3)

    return _fetch_all(query + " ORDER BY p.purchase_id DESC", params)


def get_bills(company_id):
    """One row for each bill, with its total and the amount paid."""
    query = """
        SELECT b.supplier_id, d.company_name, b.bill_number, b.bill_date, b.total,
               COALESCE(p.paid, 0) AS paid
        FROM (SELECT supplier_id, bill_number, MAX(purchase_date) AS bill_date,
                     SUM(total_amount) AS total, MAX(purchase_id) AS last_id
              FROM purchases WHERE company_id=%s
              GROUP BY supplier_id, bill_number) b
        JOIN suppliers d ON d.supplier_id = b.supplier_id
        LEFT JOIN (SELECT supplier_id, bill_number, SUM(amount) AS paid
                   FROM purchase_payments WHERE company_id=%s
                   GROUP BY supplier_id, bill_number) p
               ON p.supplier_id = b.supplier_id AND p.bill_number = b.bill_number
        ORDER BY b.bill_date DESC, b.last_id DESC"""
    bills = _fetch_all(query, (company_id, company_id))
    charges = get_charges(company_id, "purchase")
    for bill in bills:
        row = charges.get((bill["supplier_id"], bill["bill_number"]))
        for field in ("delivery", "gst", "discount", "returned"):
            bill[field] = float(row.get(field) or 0) if row else 0.0
        bill["total"] = float(bill["total"]) + (float(row["extra"]) if row else 0)
    return bills


def get_return_lines(company_id, kind, party_id, bill_number):
    """Items of one bill, with the price used to value a return."""
    table, price, party = (("purchases", "purchase_price", " AND t.supplier_id=%s") if kind == "purchase"
                           else ("sales", "selling_price", ""))
    query = f"""SELECT t.product_id, pr.product_name, SUM(t.quantity) AS quantity, SUM(t.quantity*t.{price})/SUM(t.quantity) AS price
                FROM {table} t JOIN products pr ON pr.product_id=t.product_id
                WHERE t.company_id=%s AND t.bill_number=%s{party} GROUP BY t.product_id, pr.product_name"""
    return _fetch_all(query, [company_id, bill_number] + ([party_id] if party else []))


def get_bill_items(company_id, supplier_id, bill_number):
    query = """SELECT pr.product_name, pr.unit, pr.unit_quantity, p.quantity, p.purchase_price, p.total_amount
               FROM purchases p LEFT JOIN products pr ON pr.product_id = p.product_id
               WHERE p.company_id=%s AND p.supplier_id=%s AND p.bill_number=%s"""
    items = _fetch_all(query, (company_id, supplier_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit'] or ''})"
    return items


def get_supplied_product_ids(company_id, supplier_id):
    """Products we have bought from this supplier before."""
    query = "SELECT DISTINCT product_id FROM purchases WHERE company_id=%s AND supplier_id=%s"
    return {row["product_id"] for row in _fetch_all(query, (company_id, supplier_id))}


def get_payments(company_id, supplier_id, bill_number):
    query = """SELECT payment_id, amount, paid_date, mode FROM purchase_payments
               WHERE company_id=%s AND supplier_id=%s AND bill_number=%s ORDER BY payment_id"""
    return _fetch_all(query, (company_id, supplier_id, bill_number))


def delete_payment(company_id, payment_id):
    """Remove a payment that was entered by mistake."""
    query = "DELETE FROM purchase_payments WHERE company_id=%s AND payment_id=%s"
    return _execute_commit(query, (company_id, payment_id))



def get_supplier_prices(company_id, product_id):
    """Price paid to each company for one product, newest first."""
    query = """SELECT s.company_name, p.purchase_price, p.purchase_date
               FROM purchases p JOIN suppliers s ON s.supplier_id = p.supplier_id
               WHERE p.company_id=%s AND p.product_id=%s ORDER BY p.purchase_id DESC"""
    return _fetch_all(query, (company_id, product_id))

def get_stock_movements(company_id, start, end):
    """Stock in and out from bills and returns. Manual stock edits are not included."""
    query = """SELECT m.day, p.product_name, m.kind, m.bill_number, m.qty_in, m.qty_out FROM (
                 SELECT company_id, product_id, purchase_date AS day, 'Purchase' AS kind, bill_number,
                        quantity AS qty_in, 0 AS qty_out FROM purchases
                 UNION ALL SELECT company_id, product_id, sale_date, 'Sale', bill_number, 0, quantity FROM sales
                 UNION ALL SELECT company_id, product_id, return_date,
                        IF(kind='sale', 'Sales return', 'Purchase return'), bill_number,
                        IF(kind='sale', quantity, 0), IF(kind='sale', 0, quantity) FROM returns) m
               JOIN products p ON p.product_id=m.product_id AND p.company_id=m.company_id
               WHERE m.company_id=%s AND DATE(m.day) BETWEEN %s AND %s ORDER BY m.day DESC"""
    return _fetch_all(query, (company_id, start, end))