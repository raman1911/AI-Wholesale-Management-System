"""A bounced cheque or failed UPI or card payment. The money is reversed and a record is kept."""
from database.utils_db import DatabaseError, _fetch_all, actor, transaction

TABLES = {"sale": ("sale_payments", "0"), "purchase": ("purchase_payments", "supplier_id")}


def payments_of(company_id, kind, supplier_id, bill_number):
    """Payments on a bill that can still be reported as failed."""
    table, party = TABLES[kind]
    return _fetch_all(f"""SELECT p.payment_id, p.amount, p.mode, p.paid_date FROM {table} p
        WHERE p.company_id=%s AND p.bill_number=%s AND {party}=%s AND p.amount>0 AND NOT EXISTS
        (SELECT 1 FROM payment_failures f WHERE f.company_id=p.company_id AND f.kind=%s
         AND f.payment_id=p.payment_id) ORDER BY p.payment_id""", (company_id, bill_number, supplier_id, kind))


def mark_failed(company_id, kind, payment_id, reason, day):
    """Saves a negative payment and the failure together. Returns (saved, message)."""
    table, _ = TABLES[kind]
    extra = "" if kind == "sale" else ", supplier_id"
    try:
        with transaction() as cursor:
            cursor.execute(f"""SELECT bill_number, amount, mode{extra} FROM {table}
                               WHERE company_id=%s AND payment_id=%s FOR UPDATE""", (company_id, payment_id))
            row = cursor.fetchone()
            if not row or row[1] <= 0:
                return False, "Payment not found."
            # the unique key stops the same payment being reversed twice
            cursor.execute("""INSERT INTO payment_failures(company_id, kind, payment_id, bill_number, amount, mode,
                              reason, failed_date, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                           (company_id, kind, payment_id, row[0], row[1], row[2], reason[:300], day, actor()))
            columns = "company_id, bill_number, amount, mode, paid_date, created_by" + extra
            values = [company_id, row[0], -row[1], row[2], day, actor()] + list(row[3:])
            cursor.execute(f"INSERT INTO {table}({columns}) VALUES({', '.join(['%s'] * len(values))})", values)
        return True, "Payment marked as failed. The bill is pending again."
    except DatabaseError as error:
        return False, str(error)