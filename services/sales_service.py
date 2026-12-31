"""Saving sales and customer payments."""
import json

from database import billing_db
from database import products_db as stock_db
from database.products_db import record_prices
from database.core_db import DatabaseError, actor, transaction, product_label
from services.bill_service import remove_lines
from utils.helpers import line_taxes
from utils.helpers import money, quantity, show_quantity


class Refused(Exception):
    """A rule was broken. Nothing is saved."""
    def __init__(self, result):
        super().__init__(result.get("message", result["status"]))
        self.result = result


def refuse(message):
    raise Refused({"status": "ERROR", "message": message})


def combine_items(items):
    """One line for each product_id, so stock is checked against the total quantity.
    Returns None if any quantity is zero or less. The latest selling price is used."""
    combined = {}
    for item in items:
        product_id, amount = int(item["product_id"]), quantity(item["quantity"])
        if amount <= 0:
            return None
        serials = list(item.get("serials") or [])
        if product_id in combined:
            amount += combined[product_id]["quantity"]
            serials = list(dict.fromkeys(combined[product_id]["serials"] + serials))
        combined[product_id] = {**item, "product_id": product_id, "quantity": amount, "serials": serials}
    return list(combined.values())


def complete_sale(company_id, customer_name, customer_phone, sale_date, items, details,
                  charges=(0, 0, 0), payments=None, old_bills=(), warehouse_id=None, edit_bill=None, reason=""):
    """Stock, sale lines, customer details, charges and payments are saved together.
    Payments {mode: amount} clear old_bills (oldest first) before the new bill.
    Items with a gst_rate are taxed line by line, and that replaces the GST in charges.
    warehouse_id None sells from each product's own warehouse.
    edit_bill changes that saved bill: it keeps its number, date and payments, and the old version
    is kept in cancelled_bills."""
    paid_day = sale_date     # an edited bill keeps its date, but new money is received today
    items = combine_items(items or [])
    if not items:
        return {"status": "ERROR", "message": "Add items with a quantity above zero."}
    try:
        with transaction() as cursor:
            cursor.execute("SELECT COUNT(*) FROM warehouses WHERE company_id=%s", (company_id,))
            has_warehouses = cursor.fetchone()[0] > 0
            old_costs = {}
            if edit_bill:     # puts the old stock back first, inside the same transaction
                old_name, old_total, sale_date, copy = remove_lines(cursor, company_id, edit_bill)
                cursor.execute("""INSERT INTO cancelled_bills(company_id, bill_number, customer_name, total,
                                  reason, details, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, edit_bill, old_name, old_total, f"Edited: {reason}"[:300],
                                json.dumps(copy, default=str), actor()))
                # an edited bill keeps the cost recorded when the goods were first sold
                old_costs = {line["product_id"]: line.get("cost_price") for line in copy["sales"]}
            stock_before = {}
            # products are locked in the same order by every sale, which avoids deadlocks
            for item in sorted(items, key=lambda i: i["product_id"]):
                cursor.execute(f"""SELECT {product_label('products')} AS product_name, stock_quantity FROM products
                                  WHERE product_id=%s AND company_id=%s FOR UPDATE""",
                               (item["product_id"], company_id))
                found = cursor.fetchone()
                if found is None:
                    raise Refused({"status": "PRODUCT_NOT_FOUND", "product_name": item.get("product_name", "")})
                cursor.execute("""SELECT COALESCE(SUM(quantity),0) FROM stock_holds
                                  WHERE company_id=%s AND product_id=%s AND released=0""",
                               (company_id, item["product_id"]))
                free = max(quantity(found[1]) - quantity(cursor.fetchone()[0]), quantity(0))
                if item["quantity"] > free:
                    raise Refused({"status": "INSUFFICIENT_STOCK", "product_name": found[0],
                                   "available": show_quantity(free),
                                   "requested": show_quantity(item["quantity"])})
                stock_before[item["product_id"]] = found[1]
                if has_warehouses:
                    here = max(stock_db.available_at(cursor, company_id, item["product_id"], warehouse_id),
                               quantity(0))
                    if item["quantity"] > here:
                        raise Refused({"status": "INSUFFICIENT_STOCK", "product_name": f"{found[0]} (in this warehouse)",
                                       "available": show_quantity(here),
                                       "requested": show_quantity(item["quantity"])})

            cursor.execute("""SELECT is_active, credit_limit FROM customers
                              WHERE company_id=%s AND name=%s AND phone=%s FOR UPDATE""",
                           (company_id, customer_name, customer_phone))
            customer = cursor.fetchone()
            if customer and customer[0] == 0:
                refuse("This customer is inactive. Make them active on the Customers page first.")
            if not customer and customer_name:
                cursor.execute("""INSERT IGNORE INTO customers(company_id, name, phone, customer_type, shop_name,
                                  billing_address, gstin, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, customer_name, customer_phone, details["customer_type"],
                                details["shop_name"], details["address"], details["gstin"], actor()))

            taxed = any(item.get("gst_rate") is not None for item in items)
            if taxed:
                delivery, _, discount = charges
                taxes = line_taxes(items, discount)
                charges = (delivery, sum(added for _, _, added in taxes), discount)
            else:
                taxes = [(None, None, None)] * len(items)

            sale_ids = []
            for item, (taxable, gst, _) in zip(items, taxes):
                price = money(item["selling_price"])
                if price < 0:
                    refuse("Selling price cannot be negative.")
                cursor.execute("SELECT hsn_code, purchase_price FROM products WHERE company_id=%s AND product_id=%s",
                               (company_id, item["product_id"]))
                hsn, cost = cursor.fetchone()
                if old_costs.get(item["product_id"]) is not None:
                    cost = old_costs[item["product_id"]]
                place = stock_db.away(cursor, company_id, item["product_id"], warehouse_id)
                cursor.execute("""INSERT INTO sales(company_id, product_id, customer_name, customer_phone, quantity,
                                  selling_price, total_amount, sale_date, hsn_code, gst_rate, taxable_amount,
                                  gst_amount, tax_inclusive, warehouse_id, created_by, cost_price)
                                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, item["product_id"], customer_name, customer_phone, item["quantity"],
                                price, money(item["quantity"] * price), sale_date, hsn,
                                money(item.get("gst_rate")) if taxed else None, taxable, gst,
                                int(bool(item.get("tax_inclusive"))), place, actor(), cost))
                sale_ids.append(cursor.lastrowid)
                cursor.execute("""UPDATE products SET stock_quantity=stock_quantity-%s, updated_by=%s
                                  WHERE product_id=%s AND company_id=%s""",
                               (item["quantity"], actor(), item["product_id"], company_id))
                stock_db.shift(cursor, company_id, item["product_id"], place, -item["quantity"])

            bill_number = edit_bill or f"BILL.S{sale_ids[0]:04d}"
            places = ",".join(["%s"] * len(sale_ids))
            cursor.execute(f"UPDATE sales SET bill_number=%s WHERE company_id=%s AND sale_id IN ({places})",
                           (bill_number, company_id, *sale_ids))
            for item in items:
                stock_db.sell_serials(cursor, company_id, item["product_id"], item.get("product_name", "this item"),
                                      bill_number, item["quantity"], stock_before[item["product_id"]],
                                      item["serials"])
                stock_db.sell_batches(cursor, company_id, item["product_id"], bill_number, item["quantity"],
                                      sale_date, item.get("batch_id"))
            if edit_bill:
                cursor.execute("""UPDATE sale_bills SET customer_type=%s, shop_name=%s, address=%s, gstin=%s,
                                  updated_by=%s WHERE company_id=%s AND bill_number=%s""",
                               (details["customer_type"], details["shop_name"], details["address"],
                                details["gstin"], actor(), company_id, bill_number))
            else:
                cursor.execute("""INSERT INTO sale_bills(company_id, bill_number, customer_type, shop_name,
                                  address, gstin, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, bill_number, details["customer_type"], details["shop_name"],
                                details["address"], details["gstin"], actor()))
            billing_db.add_charges(cursor, company_id, "sale", 0, bill_number, *charges)

            queue = [(mode, money(value)) for mode, value in (payments or {}).items()]
            for number in [*old_bills, bill_number]:
                need = billing_db.sale_left(cursor, company_id, number) or 0
                while queue and need > 0:
                    mode, value = queue.pop(0)
                    part = min(value, need)
                    billing_db.add_sale_payment(cursor, company_id, number, part, mode, paid_day)
                    need -= part
                    if value > part:
                        queue.insert(0, (mode, value - part))
            if queue:
                refuse("Paid amount is more than the amount to collect.")
            limit = money(customer[1] or 0) if customer else 0
            if limit and (billing_db.sale_left(cursor, company_id, bill_number) or 0) > 0:
                cursor.execute("""SELECT DISTINCT bill_number FROM sales WHERE company_id=%s
                                  AND customer_name=%s AND COALESCE(customer_phone,'')=%s""",
                               (company_id, customer_name, customer_phone))
                due = sum(billing_db.sale_left(cursor, company_id, r[0]) or 0 for r in cursor.fetchall())
                if due > limit:
                    refuse(f"Credit limit is ₹{limit:,.2f}. This sale would make the pending amount ₹{due:,.2f}.")
        record_prices(company_id)
        return {"status": "SUCCESS", "bill_number": bill_number, "sale_id": sale_ids[0]}
    except Refused as error:
        return error.result
    except (ValueError, DatabaseError) as error:
        return {"status": "ERROR", "message": str(error)}


def add_payments(company_id, bill_number, payments, day):
    """All payment modes are saved together, never more than what is left."""
    values = {mode: money(value) for mode, value in payments.items()}
    try:
        with transaction() as cursor:
            left = billing_db.sale_left(cursor, company_id, bill_number)
            if left is None or not values or min(values.values()) <= 0 or sum(values.values()) > left:
                return False
            for mode, value in values.items():
                billing_db.add_sale_payment(cursor, company_id, bill_number, value, mode, day)
        return True
    except DatabaseError:
        return False