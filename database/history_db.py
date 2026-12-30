"""Edit history and Active / Inactive status for products and suppliers."""
from .utils_db import _execute_commit, _fetch_all, actor

ID_COLUMN = {"customers": "customer_id", "products": "product_id", "suppliers": "supplier_id"}


def add_record_log(company_id, kind, item_id, changed_by, details):
    return _execute_commit("""INSERT INTO record_logs(company_id, kind, item_id, changed_by, details, created_by)
                              VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, kind, item_id, changed_by, details, actor()))


def get_record_log(company_id, kind, item_id):
    return _fetch_all("""SELECT changed_at, changed_by, details FROM record_logs
                         WHERE company_id=%s AND kind=%s AND item_id=%s ORDER BY log_id DESC""",
                      (company_id, kind, item_id))


def set_status(company_id, table, item_id, active):
    return _execute_commit(f"UPDATE {table} SET is_active=%s, updated_by=%s WHERE {ID_COLUMN[table]}=%s AND company_id=%s",
                           (int(active), actor(), item_id, company_id))


def get_kind_log(company_id, kind):
    """Every change to every record of one kind, newest first."""
    return _fetch_all("""SELECT item_id, changed_at, changed_by, details FROM record_logs
                         WHERE company_id=%s AND kind=%s ORDER BY log_id DESC""", (company_id, kind))