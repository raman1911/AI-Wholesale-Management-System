"""Delivery, GST and discount on bills, payment mode, and purchase price per company."""
from .utils_db import _execute_commit, _fetch_all, _fetch_one

_EXTRA = "COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0)"


def create_extra_tables():
    ok = _execute_commit("""CREATE TABLE IF NOT EXISTS bill_charges(
        company_id INT NOT NULL, kind VARCHAR(10) NOT NULL, party_id INT NOT NULL, bill_number VARCHAR(50) NOT NULL,
        delivery DECIMAL(10,2), gst DECIMAL(10,2), discount DECIMAL(10,2),
        PRIMARY KEY (company_id, kind, party_id, bill_number))""")
    ok = _execute_commit("""CREATE TABLE IF NOT EXISTS supplier_prices(
        price_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, product_id INT NOT NULL,
        supplier_id INT NOT NULL, purchase_price DECIMAL(10,2), price_date DATE NOT NULL)""") and ok
    if not any(r["Field"] == "mode" for r in _fetch_all("SHOW COLUMNS FROM purchase_payments")):
        ok = _execute_commit("ALTER TABLE purchase_payments ADD COLUMN mode VARCHAR(30)") and ok
    return ok


def save_charges(company_id, kind, party_id, bill_number, delivery=0, gst=0, discount=0):
    return _execute_commit("""INSERT INTO bill_charges(company_id, kind, party_id, bill_number, delivery, gst, discount)
        VALUES(%s,%s,%s,%s,%s,%s,%s)""", (company_id, kind, party_id, bill_number, delivery, gst, discount))


def get_charges(company_id, kind):
    """{(party_id, bill_number): row} where row['extra'] is added to the items total."""
    rows = _fetch_all(f"""SELECT party_id, bill_number, delivery, gst, discount, {_EXTRA} AS extra
                          FROM bill_charges WHERE company_id=%s AND kind=%s""", (company_id, kind))
    return {(r["party_id"], r["bill_number"]): r for r in rows}


def bill_extra(company_id, kind, party_id, bill_number):
    row = _fetch_one(f"""SELECT {_EXTRA} AS extra FROM bill_charges
                         WHERE company_id=%s AND kind=%s AND party_id=%s AND bill_number=%s""",
                     (company_id, kind, party_id, bill_number))
    return float(row["extra"]) if row else 0.0


def save_supplier_price(company_id, product_id, supplier_id, price, day):
    return _execute_commit("""INSERT INTO supplier_prices(company_id, product_id, supplier_id, purchase_price, price_date)
        VALUES(%s,%s,%s,%s,%s)""", (company_id, product_id, supplier_id, price, day))


def company_prices(company_id, product_id):
    """Purchase prices from typed entries and from bills, newest first."""
    query = """SELECT s.company_name, x.purchase_price, x.day FROM (
                 SELECT supplier_id, purchase_price, price_date AS day FROM supplier_prices
                 WHERE company_id=%s AND product_id=%s
                 UNION ALL
                 SELECT supplier_id, purchase_price, purchase_date AS day FROM purchases
                 WHERE company_id=%s AND product_id=%s) x
               JOIN suppliers s ON s.supplier_id = x.supplier_id WHERE x.purchase_price > 0 ORDER BY x.day DESC"""
    return _fetch_all(query, (company_id, product_id, company_id, product_id))