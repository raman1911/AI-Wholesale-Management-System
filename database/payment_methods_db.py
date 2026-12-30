"""Payment methods added by the company, on top of the built-in ones."""
from .utils_db import _execute_commit, _fetch_all, actor


def get_methods(company_id):
    return _fetch_all("SELECT method_id, name, account, is_active FROM payment_methods WHERE company_id=%s ORDER BY name",
                      (company_id,))


def add_method(company_id, name, account):
    """account is 'Cash' or 'Bank', for the Cash & Bank page. None if the name already exists."""
    return _execute_commit("""INSERT INTO payment_methods(company_id, name, account, is_active, created_by)
                              VALUES(%s,%s,%s,1,%s)""", (company_id, name, account, actor()))


def set_method_active(company_id, method_id, active):
    return _execute_commit("UPDATE payment_methods SET is_active=%s, updated_by=%s WHERE company_id=%s AND method_id=%s",
                           (int(active), actor(), company_id, method_id))