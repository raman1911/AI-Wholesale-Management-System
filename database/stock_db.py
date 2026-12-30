"""Warehouse, batch and serial number changes made by bills. Every function runs inside the
caller's transaction, after the caller has locked the product row."""
from utils.numbers import quantity, show_quantity

from .utils_db import _fetch_all, actor


def _one(cursor, query, params):
    cursor.execute(query, params)
    row = cursor.fetchone()
    return row[0] if row else None


def active_warehouses(company_id):
    return _fetch_all("SELECT warehouse_id, name FROM warehouses WHERE company_id=%s AND is_active=1 ORDER BY name",
                      (company_id,))


# ---------- warehouses ----------

def home_of(cursor, company_id, product_id):
    """The product's own warehouse, or 0 when it has none."""
    return _one(cursor, """SELECT w.warehouse_id FROM products p JOIN warehouses w ON w.company_id=p.company_id
                           AND LOWER(w.name)=LOWER(TRIM(p.warehouse))
                           WHERE p.company_id=%s AND p.product_id=%s""", (company_id, product_id)) or 0


def away(cursor, company_id, product_id, warehouse_id):
    """The warehouse to save on a bill line: None means the product's own warehouse."""
    if warehouse_id is None or warehouse_id == home_of(cursor, company_id, product_id):
        return None
    return warehouse_id


def available_at(cursor, company_id, product_id, warehouse_id):
    """Stock at one warehouse (None: the product's own) less what is damaged or reserved there."""
    home = home_of(cursor, company_id, product_id)
    place = home if warehouse_id is None else warehouse_id
    cursor.execute("SELECT warehouse_id, quantity FROM warehouse_stock WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    others = {w: quantity(n) for w, n in cursor.fetchall() if w != home}
    if place == home:
        total = quantity(_one(cursor, "SELECT stock_quantity FROM products WHERE company_id=%s AND product_id=%s",
                              (company_id, product_id)))
        here = total - sum(others.values())
    else:
        here = others.get(place, quantity(0))
    held = _one(cursor, """SELECT COALESCE(SUM(quantity),0) FROM stock_holds
                           WHERE company_id=%s AND product_id=%s AND warehouse_id=%s AND released=0""",
                (company_id, product_id, place))
    return here - quantity(held)


def shift(cursor, company_id, product_id, warehouse_id, change):
    """Adds change to a warehouse that is not the product's own. The caller changes the total stock;
    the product's own warehouse holds whatever is not listed elsewhere."""
    if warehouse_id is None or warehouse_id == home_of(cursor, company_id, product_id):
        return
    key = (company_id, product_id, warehouse_id)
    where = "WHERE company_id=%s AND product_id=%s AND warehouse_id=%s"
    total = quantity(_one(cursor, f"SELECT quantity FROM warehouse_stock {where}", key)) + quantity(change)
    cursor.execute(f"DELETE FROM warehouse_stock {where}", key)
    if total:
        cursor.execute("""INSERT INTO warehouse_stock(company_id, product_id, warehouse_id, quantity, created_by)
                          VALUES(%s,%s,%s,%s,%s)""", (*key, total, actor()))


# ---------- batches ----------

_BATCHES = """SELECT b.batch_id, b.batch_no, b.expiry_date, b.supplier_id, b.bill_number,
              b.quantity - COALESCE((SELECT SUM(u.quantity) FROM batch_uses u
                  WHERE u.company_id=b.company_id AND u.batch_id=b.batch_id), 0) AS remaining
              FROM product_batches b WHERE b.company_id=%s AND b.product_id=%s
              ORDER BY CASE WHEN b.expiry_date IS NULL THEN 1 ELSE 0 END, b.expiry_date, b.batch_id"""


def open_batches(company_id, product_id):
    """Batches with stock left, the earliest expiry first."""
    return [r for r in _fetch_all(_BATCHES, (company_id, product_id)) if r["remaining"] > 0]


def _batches(cursor, company_id, product_id):
    cursor.execute(_BATCHES, (company_id, product_id))
    names = ("batch_id", "batch_no", "expiry_date", "supplier_id", "bill_number", "remaining")
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _use(cursor, company_id, batch_id, product_id, kind, bill_number, amount):
    cursor.execute("""INSERT INTO batch_uses(company_id, batch_id, product_id, kind, bill_number, quantity,
                      created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                   (company_id, batch_id, product_id, kind, bill_number, amount, actor()))


def sell_batches(cursor, company_id, product_id, bill_number, amount, day, chosen=None):
    """Takes from the chosen batch, otherwise from unexpired batches with the earliest expiry first.
    Stock that was never put in a batch is sold without one."""
    left = quantity(amount)
    rows = _batches(cursor, company_id, product_id)
    if chosen:
        row = next((r for r in rows if r["batch_id"] == chosen), None)
        if row is None or quantity(row["remaining"]) < left:
            have = show_quantity(row["remaining"]) if row else 0
            raise ValueError(f"The chosen batch has only {have} left.")
        if row["expiry_date"] and str(row["expiry_date"]) < str(day):
            raise ValueError("The chosen batch has expired.")
        rows = [row]
    for row in rows:
        if row["expiry_date"] and str(row["expiry_date"]) < str(day):
            continue
        part = min(left, quantity(row["remaining"]))
        if part > 0:
            _use(cursor, company_id, row["batch_id"], product_id, "sale", bill_number, part)
            left -= part


def restore_batches(cursor, company_id, product_id, bill_number, amount):
    """A customer return puts stock back into the batches it was sold from."""
    cursor.execute("""SELECT use_id, quantity FROM batch_uses WHERE company_id=%s AND product_id=%s
                      AND kind='sale' AND bill_number=%s ORDER BY use_id DESC""",
                   (company_id, product_id, bill_number))
    left = quantity(amount)
    for use_id, used in cursor.fetchall():
        part = min(left, quantity(used))
        if part > 0:
            cursor.execute("UPDATE batch_uses SET quantity=quantity-%s WHERE company_id=%s AND use_id=%s",
                           (part, company_id, use_id))
            left -= part


def return_batches(cursor, company_id, product_id, supplier_id, bill_number, amount):
    """A return to the supplier takes stock out of that bill's batches."""
    left = quantity(amount)
    for row in _batches(cursor, company_id, product_id):
        part = min(left, quantity(row["remaining"]))
        if row["supplier_id"] == supplier_id and row["bill_number"] == bill_number and part > 0:
            _use(cursor, company_id, row["batch_id"], product_id, "purchase", bill_number, part)
            left -= part


# ---------- serial numbers ----------

def stock_serials(company_id, product_id):
    rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                         AND status='In stock' ORDER BY serial_id""", (company_id, product_id))
    return [r["serial_no"] for r in rows]


def serials_needed(amount, unserialised):
    """How many serial numbers must be picked when some units may not have one."""
    return max(int(quantity(amount) - max(quantity(unserialised), 0)), 0)


def sell_serials(cursor, company_id, product_id, name, bill_number, amount, stock_before, serials):
    cursor.execute("SELECT track_serial FROM products WHERE company_id=%s AND product_id=%s",
                   (company_id, product_id))
    tracked = cursor.fetchone()[0]
    have = _one(cursor, """SELECT COUNT(*) FROM product_serials WHERE company_id=%s AND product_id=%s
                           AND status='In stock'""", (company_id, product_id))
    required = serials_needed(amount, quantity(stock_before) - have) if tracked else 0
    if not required <= len(serials) <= quantity(amount):
        raise ValueError(f"Choose {required} to {show_quantity(amount)} serial numbers for {name}.")
    for number in serials:
        cursor.execute("""UPDATE product_serials SET status='Sold', sale_bill=%s, updated_by=%s
                          WHERE company_id=%s AND product_id=%s AND serial_no=%s AND status='In stock'""",
                       (bill_number, actor(), company_id, product_id, number))
        if cursor.rowcount != 1:
            raise ValueError(f"Serial number {number} is no longer in stock.")


def receive_serials(cursor, company_id, product_id, supplier_id, bill_number, serials):
    for number in serials:
        if _one(cursor, """SELECT serial_id FROM product_serials
                           WHERE company_id=%s AND product_id=%s AND serial_no=%s""",
                (company_id, product_id, number)):
            raise ValueError(f"Serial number {number} is already saved.")
        cursor.execute("""INSERT INTO product_serials(company_id, product_id, serial_no, status, supplier_id,
                          bill_number, created_by) VALUES(%s,%s,%s,'In stock',%s,%s,%s)""",
                       (company_id, product_id, number, supplier_id, bill_number, actor()))


def bill_serials(company_id, kind, supplier_id, product_id, bill_number):
    """Serial numbers that can still be returned on this bill."""
    if kind == "sale":
        rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                             AND sale_bill=%s AND status='Sold' ORDER BY serial_id""",
                          (company_id, product_id, bill_number))
    else:
        rows = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND product_id=%s
                             AND supplier_id=%s AND bill_number=%s AND status='In stock' ORDER BY serial_id""",
                          (company_id, product_id, supplier_id, bill_number))
    return [r["serial_no"] for r in rows]


def return_serials(cursor, company_id, kind, supplier_id, product_id, bill_number, count, left, serials, reason):
    """left is what could still be returned from the bill before this return."""
    if kind == "sale":
        query = """SELECT serial_no, status FROM product_serials WHERE company_id=%s AND product_id=%s
                   AND sale_bill=%s AND status='Sold'"""
        cursor.execute(query, (company_id, product_id, bill_number))
        status = "Damaged" if reason in ("Damaged", "Expired") else "In stock"
    else:
        query = """SELECT serial_no, status FROM product_serials WHERE company_id=%s AND product_id=%s
                   AND supplier_id=%s AND bill_number=%s AND status<>'Returned'"""
        cursor.execute(query, (company_id, product_id, supplier_id, bill_number))
        status = "Returned"
    rows = cursor.fetchall()
    usable = {n for n, state in rows if state == ("Sold" if kind == "sale" else "In stock")}
    required = min(serials_needed(count, quantity(left) - len(rows)), len(usable))
    if not required <= len(serials) <= count or not set(serials) <= usable:
        raise ValueError(f"Choose {required} to {show_quantity(count)} serial numbers from this bill.")
    for number in serials:
        cursor.execute("""UPDATE product_serials SET status=%s, updated_by=%s
                          WHERE company_id=%s AND product_id=%s AND serial_no=%s""",
                       (status, actor(), company_id, product_id, number))