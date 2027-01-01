"""purchases_db: purchases_db, purchase_orders_db, suppliers_db in one file."""
from database.billing_db import get_charges, return_factor, return_line
from database.core_db import DatabaseError, _execute_commit, _fetch_all, _fetch_one, actor, transaction, product_label
from utils.helpers import quantity as exact


# ========== purchases_db ==========

def purchase_exists(company_id, bill_number):
    query = "SELECT purchase_id FROM purchases WHERE company_id=%s AND bill_number=%s LIMIT 1"
    return _fetch_one(query, (company_id, bill_number))


def get_purchase_orders(company_id, search=None):
    """One row for each item. Used by Home and Reports."""
    query = f"""SELECT p.purchase_id, p.bill_number, p.purchase_date, p.quantity, p.purchase_price,
                      p.total_amount, d.company_name AS supplier_name, {product_label('pr')} AS product_name, p.created_at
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
    query = f"""SELECT t.product_id, {product_label('pr')} AS product_name, SUM(t.quantity) AS quantity, SUM(t.quantity*t.{price})/SUM(t.quantity) AS price
                FROM {table} t JOIN products pr ON pr.product_id=t.product_id
                WHERE t.company_id=%s AND t.bill_number=%s{party} GROUP BY t.product_id, pr.product_id"""
    return _fetch_all(query, [company_id, bill_number] + ([party_id] if party else []))


def get_bill_items(company_id, supplier_id, bill_number):
    query = """SELECT pr.product_name, pr.packaging_type, pr.unit_quantity, pr.unit_measure, p.quantity, p.purchase_price, p.total_amount
               FROM purchases p LEFT JOIN products pr ON pr.product_id = p.product_id
               WHERE p.company_id=%s AND p.supplier_id=%s AND p.bill_number=%s"""
    items = _fetch_all(query, (company_id, supplier_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit_measure'] or item['packaging_type'] or ''})"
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
    query = f"""SELECT m.day, {product_label('p')} AS product_name, m.kind, m.bill_number, m.qty_in, m.qty_out FROM (
                 SELECT company_id, product_id, purchase_date AS day, 'Purchase' AS kind, bill_number,
                        quantity AS qty_in, 0 AS qty_out FROM purchases
                 UNION ALL SELECT company_id, product_id, sale_date, 'Sale', bill_number, 0, quantity FROM sales
                 UNION ALL SELECT company_id, product_id, return_date,
                        IF(kind='sale', 'Sales return', 'Purchase return'), bill_number,
                        IF(kind='sale', quantity, 0), IF(kind='sale', 0, quantity) FROM returns) m
               JOIN products p ON p.product_id=m.product_id AND p.company_id=m.company_id
               WHERE m.company_id=%s AND DATE(m.day) BETWEEN %s AND %s ORDER BY m.day DESC"""
    return _fetch_all(query, (company_id, start, end))


# ========== purchase_orders_db ==========
# Rough bills: what we ask a supplier for, before the goods arrive.

def create_order(company_id, supplier_id, order_date, items, expected=None, terms=(0, 0, 0), opening=False):
    """Save a rough bill. terms is (discount %, GST %, delivery charges).
    Returns its number, or None if it could not be saved."""
    try:
        with transaction() as cursor:
            cursor.execute("""INSERT INTO purchase_orders(company_id, supplier_id, order_date, expected_date,
                              discount_percent, gst_percent, delivery, created_by, is_opening)
                              VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, supplier_id, order_date, expected, *terms, actor(), int(opening)))
            order_id = cursor.lastrowid
            for item in items:
                cursor.execute("""INSERT INTO purchase_order_items(company_id, order_id, product_id, product_name,
                                  packaging_type, quantity, rate, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, order_id, item["product_id"], item["product_name"], item["packaging_type"],
                                item["quantity"], item.get("rate"), actor()))
        return order_id
    except DatabaseError:
        return None


def get_orders(company_id):
    query = """SELECT o.order_id, o.supplier_id, o.order_date, o.status, o.bill_number, o.expected_date,
                      o.discount_percent, o.gst_percent, o.delivery, o.is_opening, d.company_name, d.phone
               FROM purchase_orders o JOIN suppliers d ON d.supplier_id = o.supplier_id
               WHERE o.company_id=%s ORDER BY o.order_id DESC"""
    return _fetch_all(query, (company_id,))


def get_order_items(company_id, order_id):
    query = f"""SELECT i.product_id, COALESCE({product_label('p')}, i.product_name) AS product_name, i.packaging_type, i.quantity, i.received_quantity, i.rate
               FROM purchase_order_items i JOIN purchase_orders o ON o.order_id = i.order_id
               LEFT JOIN products p ON p.product_id = i.product_id AND p.company_id = o.company_id
               WHERE o.company_id=%s AND o.order_id=%s ORDER BY i.item_id"""
    return _fetch_all(query, (company_id, order_id))


def close_order(company_id, order_id):
    return _execute_commit("""UPDATE purchase_orders SET status='Received', updated_by=%s
                              WHERE company_id=%s AND order_id=%s AND status='Waiting'""",
                           (actor(), company_id, order_id))


def cancel_order(company_id, order_id):
    query = """UPDATE purchase_orders SET status='Cancelled', updated_by=%s
               WHERE company_id=%s AND order_id=%s AND status='Waiting'"""
    return _execute_commit(query, (actor(), company_id, order_id))


def is_approved(company_id, order_id):
    return bool(_fetch_all("SELECT order_id FROM purchase_approvals WHERE company_id=%s AND order_id=%s",
                           (company_id, order_id)))


def unapproved_orders(company_id):
    """Order slips still waiting for the owner's approval."""
    return _fetch_all("""SELECT o.order_id, o.order_date, s.company_name, u.username AS asked_by
                         FROM purchase_orders o JOIN suppliers s ON s.supplier_id=o.supplier_id
                         LEFT JOIN users u ON u.user_id=o.created_by
                         LEFT JOIN purchase_approvals a ON a.order_id=o.order_id AND a.company_id=o.company_id
                         WHERE o.company_id=%s AND o.status='Waiting' AND a.order_id IS NULL
                         ORDER BY o.order_id DESC""", (company_id,))


def approve_order(company_id, order_id):
    query = """INSERT INTO purchase_approvals(order_id, company_id, approved_by)
               SELECT order_id, company_id, %s FROM purchase_orders
               WHERE company_id=%s AND order_id=%s AND status='Waiting'"""
    return _execute_commit(query, (actor(), company_id, order_id))


# ========== suppliers_db ==========
# Every query of the Suppliers page.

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
    return _fetch_all(f"""SELECT t.purchase_date, t.bill_number, {product_label('p')} AS product_name, t.quantity, t.purchase_price,
                                t.total_amount
                         FROM purchases t LEFT JOIN products p ON p.product_id=t.product_id
                         WHERE t.company_id=%s AND t.supplier_id=%s ORDER BY t.purchase_date DESC""",
                      (company_id, supplier_id))


def supplier_payments(company_id, supplier_id):
    return _fetch_all("""SELECT paid_date, bill_number, mode, amount FROM purchase_payments
                         WHERE company_id=%s AND supplier_id=%s ORDER BY paid_date DESC""",
                      (company_id, supplier_id))


def supplier_returns(company_id, supplier_id):
    return _fetch_all(f"""SELECT r.return_id, r.return_date, r.bill_number, {product_label('p')} AS product_name, r.quantity, r.amount,
                                r.reason
                         FROM returns r LEFT JOIN products p ON p.product_id=r.product_id
                         WHERE r.company_id=%s AND r.kind='purchase' AND r.party_id=%s
                         ORDER BY r.return_id DESC""", (company_id, supplier_id))


def supplier_price_history(company_id, supplier_id):
    return _fetch_all(f"""SELECT x.day, {product_label('p')} AS product_name, x.purchase_price FROM (
                             SELECT product_id, purchase_price, price_date AS day FROM supplier_prices
                             WHERE company_id=%s AND supplier_id=%s
                             UNION ALL
                             SELECT product_id, purchase_price, purchase_date FROM purchases
                             WHERE company_id=%s AND supplier_id=%s) x
                         JOIN products p ON p.product_id=x.product_id
                         WHERE x.purchase_price > 0 ORDER BY x.day DESC""",
                      (company_id, supplier_id, company_id, supplier_id))


# ========== purchase return slips ==========
# Made, tracked, then received or cancelled.

def get_slips(company_id):
    return _fetch_all("""SELECT r.*, s.company_name, s.phone FROM purchase_return_slips r
                         JOIN suppliers s ON s.supplier_id=r.supplier_id
                         WHERE r.company_id=%s ORDER BY r.slip_id DESC""", (company_id,))


def get_slip_items(company_id, slip_id):
    return _fetch_all(f"""SELECT i.item_id, i.slip_id, i.product_id, i.quantity, i.reason,
                                 COALESCE({product_label('p')}, i.product_name) AS product_name
                          FROM purchase_return_items i
                          LEFT JOIN products p ON p.product_id=i.product_id AND p.company_id=i.company_id
                          WHERE i.company_id=%s AND i.slip_id=%s ORDER BY i.item_id""", (company_id, slip_id))


def returnable(company_id, supplier_id, bill_number):
    """Bill items with 'left': billed, minus already returned, minus waiting on another slip."""
    used = _fetch_all("""SELECT product_id, quantity FROM returns
                         WHERE company_id=%s AND kind='purchase' AND party_id=%s AND bill_number=%s
                         UNION ALL SELECT i.product_id, i.quantity FROM purchase_return_items i
                         JOIN purchase_return_slips r ON r.slip_id=i.slip_id
                         WHERE r.company_id=%s AND r.supplier_id=%s AND r.bill_number=%s AND r.status IN ('Waiting','Approval')""",
                      (company_id, supplier_id, bill_number) * 2)
    lines = get_return_lines(company_id, "purchase", supplier_id, bill_number)
    for line in lines:
        line["left"] = float(line["quantity"]) - sum(float(u["quantity"]) for u in used
                                                     if u["product_id"] == line["product_id"])
    return lines


def create_slip(company_id, supplier_id, bill_number, day, items):
    """Returns the slip number, or None if it could not be saved. Stock is not changed."""
    try:
        with transaction() as cursor:
            cursor.execute("""INSERT INTO purchase_return_slips(company_id, supplier_id, bill_number, slip_date,
                              created_by, status) VALUES(%s,%s,%s,%s,%s,'Approval')""",
                           (company_id, supplier_id, bill_number, day, actor()))
            slip_id = cursor.lastrowid
            for item in items:
                cursor.execute("""INSERT INTO purchase_return_items(company_id, slip_id, product_id, product_name,
                                  quantity, reason) VALUES(%s,%s,%s,%s,%s,%s)""",
                               (company_id, slip_id, item["product_id"], item["product_name"], item["quantity"],
                                item["reason"]))
        return slip_id
    except DatabaseError:
        return None


def cancel_slip(company_id, slip_id):
    return _execute_commit("""UPDATE purchase_return_slips SET status='Cancelled', updated_by=%s
                              WHERE company_id=%s AND slip_id=%s AND status IN ('Waiting','Approval')""",
                           (actor(), company_id, slip_id))


def approve_slip(company_id, slip_id):
    """A new return slip waits with status Approval until the owner allows it."""
    return _execute_commit("""UPDATE purchase_return_slips SET status='Waiting', updated_by=%s
                              WHERE company_id=%s AND slip_id=%s AND status='Approval'""",
                           (actor(), company_id, slip_id))


def receive_slip(company_id, slip, credit_note, day, lines, share=1.0):
    """lines: [{item_id, product_id, quantity, price, reason, serials}]. Everything is saved together,
    or nothing is. share is the part of the value the supplier credits after a deduction. Returns (saved, message)."""
    supplier_id, number = slip["supplier_id"], slip["bill_number"]
    factor = return_factor(company_id, "purchase", supplier_id, number) * share
    try:
        with transaction() as cursor:
            cursor.execute("""SELECT status FROM purchase_return_slips
                              WHERE company_id=%s AND slip_id=%s FOR UPDATE""", (company_id, slip["slip_id"]))
            row = cursor.fetchone()
            if row is None or row[0] != "Waiting":
                raise ValueError("This return is already accepted or cancelled.")
            for line in lines:
                return_line(cursor, company_id, "purchase", supplier_id, number, line["product_id"],
                            line["quantity"], line["price"], factor, line["reason"], day, line.get("serials", ()))
                cursor.execute("""UPDATE purchase_return_items SET received_quantity=%s
                                  WHERE company_id=%s AND item_id=%s""",
                               (exact(line["quantity"]), company_id, line["item_id"]))
            cursor.execute("""UPDATE purchase_return_slips SET status='Received', credit_note=%s, received_date=%s,
                              updated_by=%s WHERE company_id=%s AND slip_id=%s""",
                           (credit_note, day, actor(), company_id, slip["slip_id"]))
        return True, "Return received."
    except (ValueError, DatabaseError) as error:
        return False, str(error)