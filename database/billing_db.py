"""Queries on bills that run inside a caller's transaction. Every query is limited to one company."""
from datetime import date

from utils.numbers import money

from .utils_db import actor
import pandas as pd
from database.utils_db import _fetch_all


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