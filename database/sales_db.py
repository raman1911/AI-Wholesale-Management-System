"""sales_db: sales_db, sale_bills_db, customers_db, demand_prediction_db, sales_prediction_db in one file."""
import pandas as pd
from database.core_db import _execute_commit, _fetch_all, _fetch_one, actor, transaction, product_label
from database.billing_db import get_charges


# ========== sales_db ==========

def get_sales_orders(company_id, search=None):
    query = f"""SELECT s.sale_id, s.product_id, s.bill_number, s.sale_date, s.quantity, s.selling_price, s.total_amount, s.customer_name, s.customer_phone, {product_label('pr')} AS product_name, s.created_at
    FROM sales s
    LEFT JOIN products pr
    ON s.product_id = pr.product_id
    WHERE s.company_id = %s"""

    params = [company_id]

    if search:
        query += """ AND (s.bill_number LIKE %s OR s.customer_name LIKE %s OR s.customer_phone LIKE %s OR pr.product_name LIKE %s)"""

        like_search = f"%{search}%"

        params.extend([like_search, like_search, like_search, like_search])

    query += """ ORDER BY s.sale_id DESC"""

    return _fetch_all(query, params)

def get_sales_data_for_ml(company_id):
    query = f"""SELECT sales.sale_id, sales.product_id, sales.quantity, sales.selling_price, sales.total_amount, sales.sale_date, {product_label('products')} AS product_name FROM sales
    JOIN products
    ON sales.product_id = products.product_id
    WHERE sales.company_id = %s
    ORDER BY sales.sale_date"""

    return pd.DataFrame(_fetch_all(query, (company_id,)))


# ========== sale_bills_db ==========
# Customer details and payments for sales bills.

def get_sale_bills(company_id):
    """One row per bill. customer_type is empty for bills made before this feature."""
    query = """
        SELECT s.bill_number, s.sale_date, s.total, s.customer_name, s.customer_phone,
               b.customer_type, b.shop_name, b.address, b.gstin, COALESCE(p.paid, 0) AS paid
        FROM (SELECT bill_number, MAX(sale_date) AS sale_date, SUM(total_amount) AS total,
                     MAX(customer_name) AS customer_name, MAX(customer_phone) AS customer_phone,
                     MAX(sale_id) AS last_id
              FROM sales WHERE company_id=%s GROUP BY bill_number) s
        LEFT JOIN sale_bills b ON b.company_id=%s AND b.bill_number = s.bill_number
        LEFT JOIN (SELECT bill_number, SUM(amount) AS paid FROM sale_payments
                   WHERE company_id=%s GROUP BY bill_number) p ON p.bill_number = s.bill_number
        ORDER BY s.last_id DESC"""
    bills = _fetch_all(query, (company_id, company_id, company_id))
    charges = get_charges(company_id, "sale")
    for bill in bills:
        row = charges.get((0, bill["bill_number"])) or {}
        for field in ("delivery", "gst", "discount", "returned"):
            bill[field] = float(row.get(field) or 0)
        bill["total"] = float(bill["total"]) + float(row.get("extra") or 0)
        # old bills have no payment record, so they are treated as paid
        bill["paid"] = float(bill["paid"]) if bill["customer_type"] else bill["total"]
        bill["left"] = round(bill["total"] - bill["paid"], 2)
    return bills


def get_sale_items(company_id, bill_number):
    query = """SELECT s.product_id, pr.product_name, pr.packaging_type, pr.unit_quantity, pr.unit_measure, s.quantity, s.selling_price, s.total_amount,
                      s.hsn_code, s.gst_rate, s.taxable_amount, s.gst_amount, s.tax_inclusive,
                      (SELECT MAX(w.name) FROM warehouses w WHERE w.company_id=s.company_id
                       AND w.warehouse_id=s.warehouse_id) AS warehouse
               FROM sales s LEFT JOIN products pr ON pr.product_id = s.product_id
               WHERE s.company_id=%s AND s.bill_number=%s ORDER BY s.sale_id"""
    items = _fetch_all(query, (company_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit_measure'] or item['packaging_type'] or ''})"
            item["packaging_type"] = ""
    for item in items:
        numbers = _fetch_all("""SELECT serial_no FROM product_serials WHERE company_id=%s AND sale_bill=%s
                                AND product_id=%s AND status='Sold' ORDER BY serial_id""",
                             (company_id, bill_number, item["product_id"]))
        item["serials"] = [r["serial_no"] for r in numbers]
    return items


def get_sale_payments(company_id, bill_number):
    query = """SELECT amount, mode, paid_date FROM sale_payments
               WHERE company_id=%s AND bill_number=%s ORDER BY payment_id"""
    return _fetch_all(query, (company_id, bill_number))


# ========== customers_db ==========
# Every query of the Customers page.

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
    return _fetch_all(f"""SELECT s.customer_name, COALESCE(s.customer_phone, '') AS customer_phone, s.bill_number,
                                s.sale_date, {product_label('p')} AS product_name, s.quantity, s.selling_price, s.total_amount
                         FROM sales s LEFT JOIN products p ON p.product_id=s.product_id
                         WHERE s.company_id=%s AND s.customer_name<>'' ORDER BY s.sale_date DESC""", (company_id,))


def sale_payment_rows(company_id):
    return _fetch_all("""SELECT paid_date, bill_number, mode, amount FROM sale_payments
                         WHERE company_id=%s ORDER BY paid_date DESC""", (company_id,))


def sale_return_rows(company_id):
    return _fetch_all(f"""SELECT r.return_date, r.bill_number, {product_label('p')} AS product_name, r.quantity, r.amount, r.reason
                         FROM returns r LEFT JOIN products p ON p.product_id=r.product_id
                         WHERE r.company_id=%s AND r.kind='sale' ORDER BY r.return_id DESC""", (company_id,))


# ========== demand_prediction_db ==========

def save_demand_prediction(company_id, product_id, forecast_date, predicted_quantity):
    return bool(_execute_commit("""INSERT INTO demand_prediction_history(company_id, product_id, forecast_date,
        predicted_quantity, created_by) VALUES(%s,%s,%s,%s,%s)""",
                                (company_id, product_id, forecast_date, predicted_quantity, actor())))


def get_demand_predictions(company_id):
    return _fetch_all(f"""SELECT dp.prediction_id, dp.product_id, {product_label('p')} AS product_name, dp.forecast_date,
        dp.predicted_quantity, dp.created_at FROM demand_prediction_history dp
        JOIN products p ON dp.product_id=p.product_id AND p.company_id=dp.company_id
        WHERE dp.company_id=%s ORDER BY dp.prediction_id DESC""", (company_id,))


# ========== sales_prediction_db ==========

def save_sales_prediction(company_id, product_id, prediction_date, quantity, selling_price, predicted_sales):
    return bool(_execute_commit("""INSERT INTO sales_prediction_history(company_id, product_id, prediction_date,
        quantity, selling_price, predicted_sales, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (company_id, product_id, prediction_date, quantity, selling_price, predicted_sales, actor())))


def get_sales_predictions(company_id):
    return _fetch_all(f"""SELECT sp.prediction_id, sp.product_id, {product_label('p')} AS product_name, sp.prediction_date, sp.quantity,
        sp.selling_price, sp.predicted_sales, sp.created_at FROM sales_prediction_history sp
        JOIN products p ON sp.product_id=p.product_id AND p.company_id=sp.company_id
        WHERE sp.company_id=%s ORDER BY sp.prediction_id DESC""", (company_id,))