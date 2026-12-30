"""Customer details and payments for sales bills."""
from .extras_db import get_charges
from .utils_db import _fetch_all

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
    query = """SELECT s.product_id, pr.product_name, pr.unit, pr.unit_quantity, s.quantity, s.selling_price, s.total_amount,
                      s.hsn_code, s.gst_rate, s.taxable_amount, s.gst_amount, s.tax_inclusive,
                      (SELECT MAX(w.name) FROM warehouses w WHERE w.company_id=s.company_id
                       AND w.warehouse_id=s.warehouse_id) AS warehouse
               FROM sales s LEFT JOIN products pr ON pr.product_id = s.product_id
               WHERE s.company_id=%s AND s.bill_number=%s ORDER BY s.sale_id"""
    items = _fetch_all(query, (company_id, bill_number))
    for item in items:
        if item["unit_quantity"]:
            item["product_name"] = f"{item['product_name']} ({float(item['unit_quantity']):g} {item['unit'] or ''})"
            item["unit"] = ""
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