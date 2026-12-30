"""Rough bills: what we ask a supplier for, before the goods arrive.

A rough bill has no prices and does not change stock. Stock changes only when the
goods are received (see services/purchase_service.py).
"""
from .utils_db import DatabaseError, _execute_commit, _fetch_all, actor, transaction

def create_order(company_id, supplier_id, order_date, items, expected=None, terms=(0, 0, 0)):
    """Save a rough bill. terms is (discount %, GST %, delivery charges).
    Returns its number, or None if it could not be saved."""
    try:
        with transaction() as cursor:
            cursor.execute("""INSERT INTO purchase_orders(company_id, supplier_id, order_date, expected_date,
                              discount_percent, gst_percent, delivery, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, supplier_id, order_date, expected, *terms, actor()))
            order_id = cursor.lastrowid
            for item in items:
                cursor.execute("""INSERT INTO purchase_order_items(company_id, order_id, product_id, product_name,
                                  unit, quantity, rate, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, order_id, item["product_id"], item["product_name"], item["unit"],
                                item["quantity"], item.get("rate"), actor()))
        return order_id
    except DatabaseError:
        return None


def get_orders(company_id):
    query = """SELECT o.order_id, o.supplier_id, o.order_date, o.status, o.bill_number, o.expected_date,
                      o.discount_percent, o.gst_percent, o.delivery, d.company_name, d.phone
               FROM purchase_orders o JOIN suppliers d ON d.supplier_id = o.supplier_id
               WHERE o.company_id=%s ORDER BY o.order_id DESC"""
    return _fetch_all(query, (company_id,))


def get_order_items(company_id, order_id):
    query = """SELECT i.product_id, i.product_name, i.unit, i.quantity, i.received_quantity, i.rate
               FROM purchase_order_items i JOIN purchase_orders o ON o.order_id = i.order_id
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


def approve_order(company_id, order_id):
    query = """INSERT INTO purchase_approvals(order_id, company_id, approved_by)
               SELECT order_id, company_id, %s FROM purchase_orders
               WHERE company_id=%s AND order_id=%s AND status='Waiting'"""
    return _execute_commit(query, (actor(), company_id, order_id))