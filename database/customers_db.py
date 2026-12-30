"""Every query of the Customers page."""
from .utils_db import _execute_commit, _fetch_all, _fetch_one, actor, transaction


def import_from_sales(company_id):
    """Adds customers found on sales bills that are not saved yet."""
    return _execute_commit("""INSERT IGNORE INTO customers(company_id, name, phone, customer_type, shop_name,
                                  billing_address, gstin)
        SELECT s.company_id, s.customer_name, COALESCE(s.customer_phone, ''),
               CASE MAX(b.customer_type) WHEN 'Wholesaler' THEN 'Wholesaler' WHEN 'Shopkeeper' THEN 'Shopkeeper'
                    ELSE 'Direct customer' END,
               MAX(b.shop_name), MAX(b.address), MAX(b.gstin)
        FROM sales s LEFT JOIN sale_bills b ON b.company_id=s.company_id AND b.bill_number=s.bill_number
        WHERE s.company_id=%s AND s.customer_name<>''
        GROUP BY s.company_id, s.customer_name, COALESCE(s.customer_phone, '')""", (company_id,))


def get_customers(company_id):
    return _fetch_all("SELECT * FROM customers WHERE company_id=%s ORDER BY name", (company_id,))


def save_customer(company_id, data, old=None):
    """Adds, or updates old. A new name or phone moves the old bills too. False if it already exists."""
    same = _fetch_one("SELECT customer_id FROM customers WHERE company_id=%s AND name=%s AND phone=%s",
                      (company_id, data["name"], data["phone"]))
    if same and (not old or same["customer_id"] != old["customer_id"]):
        return False
    with transaction() as cursor:
        if not old:
            row = {"company_id": company_id, **data, "created_by": actor()}
            cursor.execute(f"INSERT INTO customers({', '.join(row)}) VALUES({', '.join(['%s'] * len(row))})",
                           tuple(row.values()))
            return True
        row = {**data, "updated_by": actor()}
        cursor.execute(f"UPDATE customers SET {', '.join(f'{c}=%s' for c in row)} "
                       "WHERE customer_id=%s AND company_id=%s", (*row.values(), old["customer_id"], company_id))
        if (data["name"], data["phone"]) != (old["name"], old["phone"]):
            for table in ("sales", "customer_prices"):
                cursor.execute(f"UPDATE {table} SET customer_name=%s, customer_phone=%s WHERE company_id=%s "
                               "AND customer_name=%s AND COALESCE(customer_phone, '')=%s",
                               (data["name"], data["phone"], company_id, old["name"], old["phone"]))
    return True


def customer_sales(company_id):
    return _fetch_all("""SELECT s.customer_name, COALESCE(s.customer_phone, '') AS customer_phone, s.bill_number,
                                s.sale_date, p.product_name, s.quantity, s.selling_price, s.total_amount
                         FROM sales s LEFT JOIN products p ON p.product_id=s.product_id
                         WHERE s.company_id=%s AND s.customer_name<>'' ORDER BY s.sale_date DESC""", (company_id,))


def sale_payment_rows(company_id):
    return _fetch_all("""SELECT paid_date, bill_number, mode, amount FROM sale_payments
                         WHERE company_id=%s ORDER BY paid_date DESC""", (company_id,))


def sale_return_rows(company_id):
    return _fetch_all("""SELECT r.return_date, r.bill_number, p.product_name, r.quantity, r.amount, r.reason
                         FROM returns r LEFT JOIN products p ON p.product_id=r.product_id
                         WHERE r.company_id=%s AND r.kind='sale' ORDER BY r.return_id DESC""", (company_id,))