"""billing_db: billing_db, returns_db, extras_db in one file."""
import pandas as pd
from datetime import date
from utils.helpers import money, quantity as exact, show_quantity
from database.core_db import DatabaseError, _fetch_all, actor, transaction, product_label
from database import products_db as stock_db


# ========== billing_db ==========
# Queries on bills that run inside a caller's transaction. Every query is limited to one company.

OPENING = "Opening"      # bill number used for payments against a typed opening balance


def total_of(cursor, query, params):
    cursor.execute(query, params)
    return money(cursor.fetchone()[0])


def add_charges(cursor, company_id, kind, party_id, bill_number, delivery, gst, discount):
    if not (delivery or gst or discount):
        return
    cursor.execute("""INSERT INTO bill_charges(company_id, kind, party_id, bill_number, delivery, gst, discount,
                      created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (company_id, kind, party_id, bill_number, money(delivery), money(gst), money(discount), actor()))


def _adjustments(cursor, company_id, kind, party_id, bill_number):
    key = (company_id, kind, party_id, bill_number)
    where = "WHERE company_id=%s AND kind=%s AND party_id=%s AND bill_number=%s"
    extra = total_of(cursor, f"SELECT SUM(COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0)) "
                             f"FROM bill_charges {where}", key)
    return extra - total_of(cursor, f"SELECT SUM(amount) FROM returns {where}", key)


def sale_left(cursor, company_id, bill_number):
    """What is still unpaid. Locks the bill. None if the bill has no payment record."""
    key = (company_id, bill_number)
    where = "WHERE company_id=%s AND bill_number=%s"
    cursor.execute(f"SELECT bill_number FROM sale_bills {where} FOR UPDATE", key)
    if cursor.fetchone() is None:
        return None
    total = total_of(cursor, f"SELECT SUM(total_amount) FROM sales {where}", key)
    paid = total_of(cursor, f"SELECT SUM(amount) FROM sale_payments {where}", key)
    return total + _adjustments(cursor, company_id, "sale", 0, bill_number) - paid


def add_sale_payment(cursor, company_id, bill_number, amount, mode, day):
    cursor.execute("""INSERT INTO sale_payments(company_id, bill_number, amount, mode, paid_date, created_by)
                      VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, bill_number, amount, mode, day, actor()))


def purchase_left(cursor, company_id, supplier_id, bill_number):
    key = (company_id, supplier_id, bill_number)
    cursor.execute("SELECT supplier_id FROM suppliers WHERE company_id=%s AND supplier_id=%s FOR UPDATE", key[:2])
    if cursor.fetchone() is None:
        return None
    where = "WHERE company_id=%s AND supplier_id=%s AND bill_number=%s"
    if bill_number == OPENING:
        total = total_of(cursor, """SELECT SUM(opening_balance) FROM suppliers s WHERE company_id=%s
            AND supplier_id=%s AND NOT EXISTS (SELECT 1 FROM opening_bills o
            WHERE o.company_id=s.company_id AND o.supplier_id=s.supplier_id)""", key[:2])
    else:
        total = total_of(cursor, f"SELECT SUM(total_amount) FROM purchases {where}", key)
    paid = total_of(cursor, f"SELECT SUM(amount) FROM purchase_payments {where}", key)
    return total + _adjustments(cursor, company_id, "purchase", supplier_id, bill_number) - paid


def add_purchase_payment(cursor, company_id, supplier_id, bill_number, amount, mode, day):
    cursor.execute("""INSERT INTO purchase_payments(company_id, supplier_id, bill_number, amount, mode, paid_date,
                      created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                   (company_id, supplier_id, bill_number, amount, mode, day, actor()))


# a typed opening balance counts only when there is no opening bill for the same money
_TYPED_BALANCES = """SELECT supplier_id AS party, company_name, opening_balance AS amount FROM suppliers s
    WHERE company_id=%s AND opening_balance>0 AND NOT EXISTS (SELECT 1 FROM opening_bills o
    WHERE o.company_id=s.company_id AND o.supplier_id=s.supplier_id)"""


def opening_balances(company_id):
    """{supplier_id: row} for typed opening balances that are not fully paid. row has total, paid and left."""
    paid = {r["supplier_id"]: float(r["n"]) for r in _fetch_all(
        """SELECT supplier_id, SUM(amount) AS n FROM purchase_payments
           WHERE company_id=%s AND bill_number=%s GROUP BY supplier_id""", (company_id, OPENING))}
    result = {}
    for r in _fetch_all(_TYPED_BALANCES, (company_id,)):
        total, done = float(r["amount"]), paid.get(r["party"], 0.0)
        if round(total - done, 2) > 0:
            result[r["party"]] = {"supplier_id": r["party"], "company_name": r["company_name"],
                                  "bill_number": OPENING, "total": total, "paid": done,
                                  "left": round(total - done, 2)}
    return result


def entries(company_id, kind):
    """Every bill, charge, payment and return. A positive amount is money still due."""
    if kind == "purchase":
        table, pay, party, bill_join, key = "purchases", "purchase_payments", "supplier_id", "", "supplier_id"
    else:
        # only bills that have a payment record, so old bills are not shown as unpaid
        table, pay, party, key = "sales", "sale_payments", "0", "0"
        bill_join = "JOIN sale_bills s ON s.company_id=t.company_id AND s.bill_number=t.bill_number"
    bills = f"""SELECT {party} AS party, t.bill_number AS bill, MIN(t.{kind}_date) AS day,
                SUM(t.total_amount) AS amount FROM {table} t {bill_join}
                WHERE t.company_id=%s GROUP BY party, bill"""
    rows = [dict(r, type="Bill") for r in _fetch_all(bills, (company_id,))]
    if kind == "purchase":
        # added before the payments are matched, so payments against it are counted
        rows += [dict(party=r["party"], bill=OPENING, day=date(1900, 1, 1), amount=r["amount"],
                      type="Opening balance") for r in _fetch_all(_TYPED_BALANCES, (company_id,))]
    known = {(r["party"], r["bill"]): r["day"] for r in rows}
    others = [
        ("Charges", f"""SELECT party_id AS party, bill_number AS bill, NULL AS day,
                        COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0) AS amount
                        FROM bill_charges WHERE company_id=%s AND kind='{kind}'"""),
        ("Return", f"""SELECT {'party_id' if key == 'supplier_id' else '0'} AS party, bill_number AS bill,
                       return_date AS day, -amount AS amount FROM returns WHERE company_id=%s AND kind='{kind}'"""),
        ("Payment", f"""SELECT {party} AS party, bill_number AS bill, paid_date AS day, -amount AS amount
                        FROM {pay} WHERE company_id=%s"""),
    ]
    for name, query in others:
        for r in _fetch_all(query, (company_id,)):
            bill_key = (r["party"], r["bill"])
            if bill_key in known and r["amount"]:
                rows.append(dict(r, type=name, day=r["day"] or known[bill_key]))
    table = pd.DataFrame(rows, columns=["party", "bill", "day", "type", "amount"])
    table["day"] = pd.to_datetime(table["day"]).dt.date
    table["amount"] = table["amount"].astype(float)
    return table


def query_value(query, company_id, *more):
    return float(_fetch_all(query, (company_id, *more))[0]["n"] or 0)


def period_total(table, column, day, company_id, start, end):
    return query_value(f"SELECT SUM({column}) AS n FROM {table} WHERE company_id=%s AND {day} BETWEEN %s AND %s",
               company_id, start, end)


def dues(company_id, kind):
    """Amount still due and number of unpaid bills."""
    left = entries(company_id, kind).groupby(["party", "bill"]).amount.sum().round(2)
    return float(left[left > 0].sum()), int((left > 0).sum())


# ========== returns_db ==========
# Returns to suppliers and from customers.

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
    factor = return_factor(company_id, kind, party_id, bill_number, product_id)
    return _run(lambda cursor: return_line(cursor, company_id, kind, party_id, bill_number, product_id,
                                           quantity, price, factor, reason, day, serials))


def return_line(cursor, company_id, kind, party_id, bill_number, product_id, quantity, price, factor, reason, day,
        serials=()):
    """One returned item, inside the caller's transaction."""
    count, price = exact(quantity), money(price)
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


def get_returns(company_id, kind):
    return _fetch_all(f"""SELECT r.*, {product_label('p')} AS product_name, s.company_name FROM returns r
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


# ========== extras_db ==========
# Bill charges and purchase prices of each company.

_EXTRA = "COALESCE(delivery,0)+COALESCE(gst,0)-COALESCE(discount,0)"


def get_charges(company_id, kind):
    """{(party_id, bill_number): row} where row['extra'] is added to the items total."""
    rows = _fetch_all(f"""SELECT party_id, bill_number, delivery, gst, discount, {_EXTRA} AS extra
                          FROM bill_charges WHERE company_id=%s AND kind=%s""", (company_id, kind))
    charges = {(r["party_id"], r["bill_number"]): r for r in rows}
    for key, amount in return_totals(company_id, kind).items():
        row = charges.setdefault(key, {"extra": 0})
        row["extra"] = float(row["extra"] or 0) - amount
        row["returned"] = amount
    return charges