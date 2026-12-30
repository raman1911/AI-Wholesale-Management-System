"""Returns to suppliers and from customers."""
from utils.numbers import money, quantity as exact, show_quantity

from . import stock_db

from .utils_db import DatabaseError, _fetch_all, actor, transaction


def _run(work):
    """Run work(cursor) as one transaction. Returns (saved, message)."""
    try:
        with transaction() as cursor:
            work(cursor)
        return True, "Saved."
    except (ValueError, DatabaseError) as error:
        return False, str(error)


def return_factor(company_id, kind, party_id, bill_number, product_id=None):
    """What 1 rupee of items really cost on this bill, after discount and GST. Delivery is left out.
    A sale bill taxed line by line uses the product's own GST."""
    if kind == "sale" and product_id:
        row = _fetch_all("""SELECT SUM(taxable_amount+gst_amount) AS paid, SUM(total_amount) AS listed FROM sales
                            WHERE company_id=%s AND bill_number=%s AND product_id=%s AND gst_rate IS NOT NULL""",
                         (company_id, bill_number, product_id))[0]
        if row["listed"]:
            return float(row["paid"]) / float(row["listed"])
    table, extra, more = (("purchases", " AND supplier_id=%s", [party_id]) if kind == "purchase"
                          else ("sales", "", []))
    items = _fetch_all(f"SELECT SUM(total_amount) AS n FROM {table} WHERE company_id=%s AND bill_number=%s{extra}",
                       [company_id, bill_number] + more)[0]["n"]
    change = _fetch_all("""SELECT SUM(COALESCE(gst,0)-COALESCE(discount,0)) AS n FROM bill_charges
                           WHERE company_id=%s AND kind=%s AND party_id=%s AND bill_number=%s""",
                        (company_id, kind, party_id, bill_number))[0]["n"]
    return 1 + float(change or 0) / float(items) if items else 1.0


def add_return(company_id, kind, party_id, bill_number, product_id, quantity, price, reason, day, serials=()):
    """kind is 'purchase' (back to supplier) or 'sale' (back from customer)."""
    count, price = exact(quantity), money(price)

    factor = return_factor(company_id, kind, party_id, bill_number, product_id)

    def work(cursor):
        # locking the product stops two returns being saved at once
        cursor.execute("SELECT stock_quantity FROM products WHERE product_id=%s AND company_id=%s FOR UPDATE",
                       (product_id, company_id))
        stock = cursor.fetchone()
        table, party = ("purchases", " AND supplier_id=%s") if kind == "purchase" else ("sales", "")
        values = [company_id, bill_number, product_id] + ([party_id] if party else [])
        cursor.execute(f"SELECT COALESCE(SUM(quantity),0) FROM {table} "
                       f"WHERE company_id=%s AND bill_number=%s AND product_id=%s{party}", values)
        billed = exact(cursor.fetchone()[0])
        cursor.execute("""SELECT COALESCE(SUM(quantity),0) FROM returns WHERE company_id=%s AND kind=%s
                          AND party_id=%s AND bill_number=%s AND product_id=%s""",
                       (company_id, kind, party_id, bill_number, product_id))
        left = billed - exact(cursor.fetchone()[0])
        if stock is None or not 0 < count <= left:
            raise ValueError(f"Only {show_quantity(left)} can be returned from this bill.")
        if kind == "purchase" and count > stock[0]:
            raise ValueError(f"Only {show_quantity(stock[0])} in stock.")
        # stock goes back to, or leaves from, the warehouse used on the bill
        cursor.execute(f"SELECT warehouse_id FROM {table} WHERE company_id=%s AND bill_number=%s "
                       f"AND product_id=%s{party} LIMIT 1", values)
        place = cursor.fetchone()[0]
        if kind == "purchase":
            cursor.execute("SELECT COUNT(*) FROM warehouses WHERE company_id=%s", (company_id,))
            if cursor.fetchone()[0]:
                here = stock_db.available_at(cursor, company_id, product_id, place)
                if count > here:
                    raise ValueError(f"Only {show_quantity(max(here, 0))} available in the warehouse it was "
                                     "received in. Transfer stock back first.")
        stock_db.return_serials(cursor, company_id, kind, party_id, product_id, bill_number, count, left,
                                list(serials), reason)
        if kind == "sale":
            stock_db.restore_batches(cursor, company_id, product_id, bill_number, count)
        else:
            stock_db.return_batches(cursor, company_id, product_id, party_id, bill_number, count)
        cursor.execute("""INSERT INTO returns(company_id, kind, party_id, bill_number, product_id, quantity,
                          amount, reason, return_date, warehouse_id, created_by)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (company_id, kind, party_id, bill_number, product_id, count,
                        money(float(count * price) * factor), reason, day, place, actor()))
        cursor.execute("UPDATE products SET stock_quantity=stock_quantity+%s WHERE product_id=%s AND company_id=%s",
                       (count if kind == "sale" else -count, product_id, company_id))
        stock_db.shift(cursor, company_id, product_id, place, count if kind == "sale" else -count)
    return _run(work)


def get_returns(company_id, kind):
    return _fetch_all("""SELECT r.*, p.product_name, s.company_name FROM returns r
                         LEFT JOIN products p ON p.product_id=r.product_id
                         LEFT JOIN suppliers s ON s.supplier_id=r.party_id
                         WHERE r.company_id=%s AND r.kind=%s ORDER BY r.return_id DESC""", (company_id, kind))


def return_totals(company_id, kind):
    rows = _fetch_all("""SELECT party_id, bill_number, SUM(amount) AS amount FROM returns
                         WHERE company_id=%s AND kind=%s GROUP BY party_id, bill_number""", (company_id, kind))
    return {(r["party_id"], r["bill_number"]): float(r["amount"]) for r in rows}


def opening_suppliers(company_id):
    """Suppliers that already have their opening bill."""
    return {r["supplier_id"] for r in _fetch_all("SELECT supplier_id FROM opening_bills WHERE company_id=%s",
                                                  (company_id,))}