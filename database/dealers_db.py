from .utils_db import _execute_commit, _fetch_all, _fetch_one

def dealer_exists(company_id, company_name):
    query = """SELECT dealer_id FROM dealers WHERE company_id=%s AND company_name=%s"""
    return _fetch_one(query, (company_id, company_name))

def get_dealers(company_id, search=None):
    query = """SELECT dealer_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items, created_date FROM dealers WHERE company_id=%s"""

    params = [company_id]

    if search:
        query += """ AND (company_name LIKE %s OR dealer_name LIKE %s OR email LIKE %s OR phone LIKE %s)"""
        like_search = f"%{search}%"

        params.extend([like_search, like_search, like_search, like_search])

    query += """ ORDER BY dealer_id ASC"""
    return _fetch_all(query, params)

def get_dealer_by_id(company_id, dealer_id):
    query = """SELECT dealer_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items, created_date FROM dealers WHERE company_id=%s AND dealer_id=%s"""
    return _fetch_one(query, (company_id, dealer_id))

def add_dealer(company_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items):
    if dealer_exists(company_id, company_name):
        return False

    query = """INSERT INTO dealers(company_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""
    return _execute_commit(query, (company_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items), fetch_lastrow=True)

def update_dealer(dealer_id, company_id, company_name, dealer_name, phone, email, gst_number, address, city, state, category, items):
    existing = dealer_exists(company_id, company_name)
    if existing and existing["dealer_id"] != dealer_id:
        return False

    query = """ UPDATE dealers
    SET company_name=%s, dealer_name=%s, phone=%s, email=%s, gst_number=%s, address=%s, city=%s, state=%s, category=%s, items=%s
    WHERE dealer_id=%s AND company_id=%s
    """
    return _execute_commit(query, (company_name, dealer_name, phone, email, gst_number, address, city, state, category, items, dealer_id, company_id))

def delete_dealer(dealer_id, company_id):
    query = """ DELETE FROM dealers WHERE dealer_id=%s AND company_id=%s"""
    return _execute_commit(query, (dealer_id, company_id))


def dealer_has_purchases(company_id, dealer_id):
    query = "SELECT purchase_id FROM purchases WHERE company_id=%s AND dealer_id=%s LIMIT 1"
    if _fetch_one(query, (company_id, dealer_id)) is not None:
        return True

    # a rough bill still waiting for goods also needs this supplier
    query = """SELECT order_id FROM purchase_orders
               WHERE company_id=%s AND dealer_id=%s AND status='Waiting' LIMIT 1"""
    return _fetch_one(query, (company_id, dealer_id)) is not None