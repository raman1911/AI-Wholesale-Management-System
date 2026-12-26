from .connection_db import connect_db
from .extras_db import get_charges, bill_extra
from .price_history_db import record_prices
from .utils_db import _execute_commit, _fetch_all, _fetch_one


def purchase_exists(company_id, bill_number):
    query = "SELECT purchase_id FROM purchases WHERE company_id=%s AND bill_number=%s LIMIT 1"
    return _fetch_one(query, (company_id, bill_number))


def get_purchase_orders(company_id, search=None):
    """One row for each item. Used by Home and Reports."""
    query = """SELECT p.purchase_id, p.bill_number, p.purchase_date, p.quantity, p.purchase_price,
                      p.total_amount, d.company_name AS supplier_name, pr.product_name, p.created_date
               FROM purchases p
               LEFT JOIN suppliers d ON p.supplier_id = d.supplier_id
               LEFT JOIN products pr ON p.product_id = pr.product_id
               WHERE p.company_id=%s"""
    params = [company_id]

    if search:
        query += " AND (p.bill_number LIKE %s OR d.company_name LIKE %s OR pr.product_name LIKE %s)"
        params.extend([f"%{search}%"] * 3)

    return _fetch_all(query + " ORDER BY p.purchase_id DESC", params)


def add_purchase_order(company_id, supplier_id, bill_number, purchase_date, items, paid=0, order_id=None):
    """Save all items of one bill and the first payment. Everything is saved, or nothing.

    With order_id, the rough bill is also marked as received in the same step.
    """
    record_prices(company_id)   # keep the old prices before this bill changes them
    conn = connect_db()
    if conn is None:
        return False, "Database connection failed."

    cursor = conn.cursor()
    try:
        cursor.execute("SELECT supplier_id FROM suppliers WHERE supplier_id=%s AND company_id=%s FOR UPDATE",
                       (supplier_id, company_id))
        if cursor.fetchone() is None:
            conn.rollback()
            return False, "Supplier not found."

        cursor.execute("""SELECT purchase_id FROM purchases
                          WHERE company_id=%s AND supplier_id=%s AND bill_number=%s LIMIT 1""",
                       (company_id, supplier_id, bill_number))
        if cursor.fetchone() is not None:
            conn.rollback()
            return False, "This bill number is already saved for this supplier."

        if order_id is not None:
            cursor.execute("""SELECT status FROM purchase_orders
                              WHERE order_id=%s AND company_id=%s AND supplier_id=%s FOR UPDATE""",
                           (order_id, company_id, supplier_id))
            order = cursor.fetchone()
            if order is None or order[0] != "Waiting":
                conn.rollback()
                return False, "This order is already received or cancelled."

        total = 0
        for item in items:
            product_id = int(item["product_id"])
            quantity = int(item["quantity"])
            price = float(item["purchase_price"])

            cursor.execute("SELECT product_id FROM products WHERE product_id=%s AND company_id=%s FOR UPDATE",
                           (product_id, company_id))
            if cursor.fetchone() is None or quantity <= 0 or price < 0:
                conn.rollback()
                return False, "One of the items is not valid."

            amount = round(quantity * price, 2)
            total += amount

            cursor.execute("""INSERT INTO purchases(company_id, supplier_id, product_id, bill_number,
                                  quantity, purchase_price, total_amount, purchase_date)
                              VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, supplier_id, product_id, bill_number, quantity, price, amount, purchase_date))

            cursor.execute("""UPDATE products SET stock_quantity = stock_quantity + %s, purchase_price = CASE WHEN %s > 0 THEN %s ELSE purchase_price END
                              WHERE product_id=%s AND company_id=%s""",
                           (quantity, price, price, product_id, company_id))

        if paid < 0 or paid > round(total, 2):
            conn.rollback()
            return False, "Paid amount cannot be more than the bill total."

        if paid > 0:
            cursor.execute("""INSERT INTO purchase_payments(company_id, supplier_id, bill_number, amount, paid_date)
                              VALUES(%s,%s,%s,%s,%s)""",
                           (company_id, supplier_id, bill_number, paid, purchase_date))

        if order_id is not None:
            # items not in the bill were not received
            cursor.execute("UPDATE purchase_order_items SET received_quantity=0 WHERE order_id=%s", (order_id,))
            for item in items:
                cursor.execute("""UPDATE purchase_order_items SET received_quantity=%s
                                  WHERE order_id=%s AND product_id=%s""",
                               (int(item["quantity"]), order_id, int(item["product_id"])))
            cursor.execute("UPDATE purchase_orders SET status='Received', bill_number=%s WHERE order_id=%s",
                           (bill_number, order_id))

        conn.commit()
        record_prices(company_id)
        return True, "Purchase saved."

    except Exception as error:
        conn.rollback()
        print("Purchase Insert Error:", error)
        return False, "Could not save the purchase."

    finally:
        cursor.close()
        conn.close()


def add_purchase(company_id, supplier_id, product_id, bill_number, quantity, purchase_price, purchase_date):
    """Single item purchase, kept for older code."""
    item = {"product_id": product_id, "quantity": quantity, "purchase_price": purchase_price}
    return add_purchase_order(company_id, supplier_id, bill_number, purchase_date, [item])[0]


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
        for field in ("delivery", "gst", "discount"):
            bill[field] = float(row[field] or 0) if row else 0.0
        bill["total"] = float(bill["total"]) + (float(row["extra"]) if row else 0)
    return bills


def get_bill_items(company_id, supplier_id, bill_number):
    query = """SELECT pr.product_name, pr.unit, pr.unit_quantity, p.quantity, p.purchase_price, p.total_amount
               FROM purchases p LEFT JOIN products pr ON pr.product_id = p.product_id
               WHERE p.company_id=%s AND p.supplier_id=%s AND p.bill_number=%s"""
    items = _fetch_all(query, (company_id, supplier_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit'] or ''})"
    return items


def add_payment(company_id, supplier_id, bill_number, amount, paid_date, mode="Cash"):
    """Add a payment, but never more than what is left on the bill."""
    conn = connect_db()
    if conn is None:
        return False

    cursor = conn.cursor()
    try:
        # lock the supplier so two payments cannot be saved at the same moment
        cursor.execute("SELECT supplier_id FROM suppliers WHERE supplier_id=%s AND company_id=%s FOR UPDATE",
                       (supplier_id, company_id))
        cursor.fetchone()

        bill = (company_id, supplier_id, bill_number)
        cursor.execute("""SELECT COALESCE(SUM(total_amount), 0) FROM purchases
                          WHERE company_id=%s AND supplier_id=%s AND bill_number=%s""", bill)
        total = float(cursor.fetchone()[0]) + bill_extra(company_id, "purchase", supplier_id, bill_number)
        cursor.execute("""SELECT COALESCE(SUM(amount), 0) FROM purchase_payments
                          WHERE company_id=%s AND supplier_id=%s AND bill_number=%s""", bill)
        paid = float(cursor.fetchone()[0])

        if amount <= 0 or amount > round(total - paid, 2):
            conn.rollback()
            return False

        cursor.execute("""INSERT INTO purchase_payments(company_id, supplier_id, bill_number, amount, paid_date, mode)
                          VALUES(%s,%s,%s,%s,%s,%s)""", (*bill, amount, paid_date, mode))
        conn.commit()
        return True

    except Exception as error:
        conn.rollback()
        print("Payment Error:", error)
        return False

    finally:
        cursor.close()
        conn.close()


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