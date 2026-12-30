"""Cancelling sales bills and recording refunds."""
import json

from database import billing_db
from database import products_db as stock_db
from database.core_db import DatabaseError, _fetch_all, actor, transaction
from utils.helpers import money


def remove_lines(cursor, company_id, bill_number):
    """Restores stock and removes the lines and charges of a bill, inside the caller's transaction.
    Payments stay. Returns (customer, total, sale date, copy of the old bill)."""
    key = (company_id, bill_number)
    where = "WHERE company_id=%s AND bill_number=%s"
    copy = {name: _fetch_all(f"SELECT * FROM {name} {where}", key) for name in ("sales", "sale_payments")}
    copy["charges"] = _fetch_all(f"SELECT * FROM bill_charges {where} AND kind='sale'", key)
    cursor.execute(f"""SELECT product_id, quantity, customer_name, total_amount, warehouse_id, sale_date
                       FROM sales {where} FOR UPDATE""", key)
    rows = cursor.fetchall()
    cursor.execute(f"SELECT COUNT(*) FROM returns {where} AND kind='sale'", key)
    if not rows or cursor.fetchone()[0]:
        raise ValueError("A bill with a return cannot be changed.")
    for product_id, count, _, _, place, _ in rows:
        cursor.execute("UPDATE products SET stock_quantity=stock_quantity+%s WHERE company_id=%s AND product_id=%s",
                       (count, company_id, product_id))
        stock_db.shift(cursor, company_id, product_id, place, count)
    cursor.execute(f"DELETE FROM batch_uses {where} AND kind='sale'", key)
    cursor.execute("""UPDATE product_serials SET status='In stock', sale_bill=NULL
                      WHERE company_id=%s AND sale_bill=%s AND status='Sold'""", key)
    cursor.execute(f"DELETE FROM sales {where}", key)
    cursor.execute(f"DELETE FROM bill_charges {where} AND kind='sale'", key)
    total = sum(r[3] for r in rows) + sum(money(c["delivery"] or 0) + money(c["gst"] or 0)
                                          - money(c["discount"] or 0) for c in copy["charges"])
    return rows[0][2], total, rows[0][5], copy


def cancel_bill(company_id, bill_number, reason):
    """Puts the stock back and removes the bill, keeping a full copy in cancelled_bills. (saved, message)"""
    key = (company_id, bill_number)
    try:
        with transaction() as cursor:
            name, total, _, copy = remove_lines(cursor, company_id, bill_number)
            cursor.execute("""INSERT INTO cancelled_bills(company_id, bill_number, customer_name, total, reason,
                              details, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                           (*key, name, total, reason, json.dumps(copy, default=str), actor()))
            for table in ("sale_payments", "sale_bills"):
                cursor.execute(f"DELETE FROM {table} WHERE company_id=%s AND bill_number=%s", key)
        return True, "Bill cancelled and stock restored."
    except (ValueError, DatabaseError) as error:
        return False, str(error)


def cancelled(company_id):
    return _fetch_all("""SELECT c.created_at AS cancelled_on, c.bill_number, c.customer_name, c.total, c.reason,
                         u.username AS cancelled_by FROM cancelled_bills c LEFT JOIN users u ON u.user_id=c.created_by
                         WHERE c.company_id=%s ORDER BY c.cancel_id DESC""", (company_id,))


def refund(company_id, kind, supplier_id, bill_number, amount, mode, day):
    """A refund is saved as a negative payment, never more than the credit on the bill."""
    with transaction() as cursor:
        if kind == "sale":
            left = billing_db.sale_left(cursor, company_id, bill_number)
        else:
            left = billing_db.purchase_left(cursor, company_id, supplier_id, bill_number)
        if left is None or not 0 < money(amount) <= -left:
            return False
        if kind == "sale":
            billing_db.add_sale_payment(cursor, company_id, bill_number, -money(amount), mode, day)
        else:
            billing_db.add_purchase_payment(cursor, company_id, supplier_id, bill_number, -money(amount), mode, day)
    return True