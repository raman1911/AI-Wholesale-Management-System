"""Rough bills: what we ask a supplier for, before the goods arrive.

A rough bill has no prices and does not change stock. Stock changes only when the
goods are received (see add_purchase_order in purchases_db).
"""
from .connection_db import connect_db
from .utils_db import _execute_commit, _fetch_all

TABLES = (
    """CREATE TABLE IF NOT EXISTS purchase_orders(
           order_id INT AUTO_INCREMENT PRIMARY KEY,
           company_id INT NOT NULL,
           supplier_id INT NOT NULL,
           order_date DATE NOT NULL,
           status VARCHAR(20) NOT NULL DEFAULT 'Waiting',
           bill_number VARCHAR(50),
           created_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS purchase_order_items(
           item_id INT AUTO_INCREMENT PRIMARY KEY,
           order_id INT NOT NULL,
           product_id INT NOT NULL,
           product_name VARCHAR(150) NOT NULL,
           unit VARCHAR(20),
           quantity INT NOT NULL,
           received_quantity INT)""",
    """CREATE TABLE IF NOT EXISTS purchase_payments(
           payment_id INT AUTO_INCREMENT PRIMARY KEY,
           company_id INT NOT NULL,
           supplier_id INT NOT NULL,
           bill_number VARCHAR(50) NOT NULL,
           amount DECIMAL(12,2) NOT NULL,
           paid_date DATE NOT NULL)""",
)


def create_purchase_tables():
    """Create the tables the Purchase page needs, if they are not there yet."""
    return all(_execute_commit(query) for query in TABLES)


def create_order(company_id, supplier_id, order_date, items):
    """Save a rough bill. Returns its number, or None if it could not be saved."""
    conn = connect_db()
    if conn is None:
        return None

    cursor = conn.cursor()
    try:
        cursor.execute("""INSERT INTO purchase_orders(company_id, supplier_id, order_date)
                          VALUES(%s,%s,%s)""", (company_id, supplier_id, order_date))
        order_id = cursor.lastrowid

        for item in items:
            cursor.execute("""INSERT INTO purchase_order_items(order_id, product_id, product_name, unit, quantity)
                              VALUES(%s,%s,%s,%s,%s)""",
                           (order_id, item["product_id"], item["product_name"], item["unit"], item["quantity"]))
        conn.commit()
        return order_id

    except Exception as error:
        conn.rollback()
        print("Order Insert Error:", error)
        return None

    finally:
        cursor.close()
        conn.close()


def get_orders(company_id):
    query = """SELECT o.order_id, o.supplier_id, o.order_date, o.status, o.bill_number,
                      d.company_name, d.phone
               FROM purchase_orders o JOIN suppliers d ON d.supplier_id = o.supplier_id
               WHERE o.company_id=%s ORDER BY o.order_id DESC"""
    return _fetch_all(query, (company_id,))


def get_order_items(company_id, order_id):
    query = """SELECT i.product_id, i.product_name, i.unit, i.quantity, i.received_quantity
               FROM purchase_order_items i JOIN purchase_orders o ON o.order_id = i.order_id
               WHERE o.company_id=%s AND o.order_id=%s ORDER BY i.item_id"""
    return _fetch_all(query, (company_id, order_id))


def cancel_order(company_id, order_id):
    query = """UPDATE purchase_orders SET status='Cancelled'
               WHERE company_id=%s AND order_id=%s AND status='Waiting'"""
    return _execute_commit(query, (company_id, order_id))