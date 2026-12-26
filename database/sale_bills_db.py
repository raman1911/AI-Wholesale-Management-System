"""Customer details and payments for sales bills."""
from .connection_db import connect_db
from .extras_db import get_charges, bill_extra
from .utils_db import _execute_commit, _fetch_all

TABLES = (
    """CREATE TABLE IF NOT EXISTS sale_bills(
           company_id INT NOT NULL, bill_number VARCHAR(20) NOT NULL,
           customer_type VARCHAR(30), shop_name VARCHAR(150), address TEXT, gstin VARCHAR(15),
           PRIMARY KEY (company_id, bill_number))""",
    """CREATE TABLE IF NOT EXISTS sale_payments(
           payment_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL,
           bill_number VARCHAR(20) NOT NULL, amount DECIMAL(12,2) NOT NULL,
           mode VARCHAR(30) NOT NULL, paid_date DATE NOT NULL)""",
)


def create_sale_tables():
    return all(_execute_commit(query) for query in TABLES)


def get_sale_bills(company_id):
    """One row per bill. customer_type is empty for bills made before this feature."""
    query = """
        SELECT s.bill_number, s.sale_date, s.total, s.customer_name, s.customer_phone,
               b.customer_type, b.shop_name, b.address, b.gstin, COALESCE(p.paid, 0) AS paid
        FROM (SELECT bill_number, MAX(sale_date) AS sale_date, SUM(total_amount) AS total,
                     MAX(customer_name) AS customer_name, MAX(customer_phone) AS customer_phone,
                     MAX(sale_id) AS last_id
              FROM sales WHERE company_id=%s GROUP BY bill_number) s
        LEFT JOIN sale_bills b ON b.company_id=%s AND b.bill_number = s.bill_number
        LEFT JOIN (SELECT bill_number, SUM(amount) AS paid FROM sale_payments
                   WHERE company_id=%s GROUP BY bill_number) p ON p.bill_number = s.bill_number
        ORDER BY s.last_id DESC"""
    bills = _fetch_all(query, (company_id, company_id, company_id))
    charges = get_charges(company_id, "sale")
    for bill in bills:
        row = charges.get((0, bill["bill_number"])) or {}
        for field in ("delivery", "gst", "discount"):
            bill[field] = float(row.get(field) or 0)
        bill["total"] = float(bill["total"]) + float(row.get("extra") or 0)
        # old bills have no payment record, so they are treated as paid
        bill["paid"] = float(bill["paid"]) if bill["customer_type"] else bill["total"]
        bill["left"] = round(bill["total"] - bill["paid"], 2)
    return bills


def get_sale_items(company_id, bill_number):
    query = """SELECT pr.product_name, pr.unit, pr.unit_quantity, s.quantity, s.selling_price, s.total_amount
               FROM sales s LEFT JOIN products pr ON pr.product_id = s.product_id
               WHERE s.company_id=%s AND s.bill_number=%s ORDER BY s.sale_id"""
    items = _fetch_all(query, (company_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit'] or ''})"
            item["unit"] = ""
    return items


def get_sale_payments(company_id, bill_number):
    query = """SELECT amount, mode, paid_date FROM sale_payments
               WHERE company_id=%s AND bill_number=%s ORDER BY payment_id"""
    return _fetch_all(query, (company_id, bill_number))


def add_sale_payment(company_id, bill_number, amount, mode, paid_date):
    """Add a payment, but never more than what is left on the bill."""
    conn = connect_db()
    if conn is None:
        return False

    cursor = conn.cursor()
    try:
        bill = (company_id, bill_number)
        # lock the bill so two payments cannot be saved at the same moment
        cursor.execute("SELECT customer_type FROM sale_bills WHERE company_id=%s AND bill_number=%s FOR UPDATE", bill)
        found = cursor.fetchone()
        cursor.execute("SELECT SUM(total_amount) FROM sales WHERE company_id=%s AND bill_number=%s", bill)
        total = float(cursor.fetchone()[0] or 0) + bill_extra(company_id, "sale", 0, bill_number)
        cursor.execute("SELECT SUM(amount) FROM sale_payments WHERE company_id=%s AND bill_number=%s", bill)
        paid = float(cursor.fetchone()[0] or 0)

        if not found or amount <= 0 or amount > round(total - paid, 2):
            conn.rollback()
            return False

        cursor.execute("""INSERT INTO sale_payments(company_id, bill_number, amount, mode, paid_date)
                          VALUES(%s,%s,%s,%s,%s)""", (*bill, amount, mode, paid_date))
        conn.commit()
        return True

    except Exception as error:
        conn.rollback()
        print("Sale Payment Error:", error)
        return False

    finally:
        cursor.close()
        conn.close()