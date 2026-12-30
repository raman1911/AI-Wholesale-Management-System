"""Saving purchase bills, opening bills and supplier payments."""
from database import billing_db
from database import products_db as stock_db
from database.products_db import record_prices
from database.core_db import DatabaseError, actor, transaction
from utils.helpers import money, quantity

from .sales_service import Refused, refuse


def save_bill(company_id, supplier_id, bill_number, day, items, charges=(0, 0, 0), payments=None,
              order_id=None, opening=False, warehouse_id=None):
    """Items, stock, charges, payments and the order or opening mark are saved together.
    warehouse_id None receives into each product's own warehouse. Returns (saved, message)."""
    if bill_number.strip().lower() == billing_db.OPENING.lower():
        return False, f"'{billing_db.OPENING}' is kept for opening balances. Use the supplier's bill number."
    record_prices(company_id)     # keep the old prices before this bill changes them
    try:
        with transaction() as cursor:
            cursor.execute("SELECT supplier_id FROM suppliers WHERE supplier_id=%s AND company_id=%s FOR UPDATE",
                           (supplier_id, company_id))
            if cursor.fetchone() is None:
                refuse("Supplier not found.")
            cursor.execute("""SELECT purchase_id FROM purchases
                              WHERE company_id=%s AND supplier_id=%s AND bill_number=%s LIMIT 1""",
                           (company_id, supplier_id, bill_number))
            if cursor.fetchone() is not None:
                refuse("This bill number is already saved for this supplier.")
            if opening:
                cursor.execute("SELECT supplier_id FROM opening_bills WHERE company_id=%s AND supplier_id=%s",
                               (company_id, supplier_id))
                if cursor.fetchone() is not None:
                    refuse("This supplier already has an opening bill.")
                cursor.execute("""SELECT COUNT(*) FROM purchase_payments
                                  WHERE company_id=%s AND supplier_id=%s AND bill_number=%s""",
                               (company_id, supplier_id, billing_db.OPENING))
                if cursor.fetchone()[0]:
                    refuse("Money is already paid against this supplier's opening balance, "
                           "so an opening bill cannot replace it.")
                cursor.execute("""INSERT INTO opening_bills(company_id, supplier_id, bill_number, created_by)
                                  VALUES(%s,%s,%s,%s)""", (company_id, supplier_id, bill_number, actor()))
            if order_id is not None:
                cursor.execute("""SELECT status FROM purchase_orders
                                  WHERE order_id=%s AND company_id=%s AND supplier_id=%s FOR UPDATE""",
                               (order_id, company_id, supplier_id))
                order = cursor.fetchone()
                if order is None or order[0] != "Waiting":
                    refuse("This order is already received or cancelled.")
                cursor.execute("SELECT order_id FROM purchase_approvals WHERE order_id=%s AND company_id=%s",
                               (order_id, company_id))
                if cursor.fetchone() is None:
                    refuse("The owner has not approved this order.")

            total = money(0)
            for item in items:
                product_id, count = int(item["product_id"]), quantity(item["quantity"])
                price = money(item["purchase_price"])
                cursor.execute("SELECT product_id FROM products WHERE product_id=%s AND company_id=%s FOR UPDATE",
                               (product_id, company_id))
                if cursor.fetchone() is None or count <= 0 or price < 0:
                    refuse("One of the items is not valid.")
                amount = money(count * price)
                total += amount
                place = stock_db.away(cursor, company_id, product_id, warehouse_id)
                cursor.execute("""INSERT INTO purchases(company_id, supplier_id, product_id, bill_number, quantity,
                                  purchase_price, total_amount, purchase_date, warehouse_id, created_by)
                                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                               (company_id, supplier_id, product_id, bill_number, count, price, amount, day, place,
                                actor()))
                cursor.execute("""UPDATE products SET stock_quantity=stock_quantity+%s,
                                  purchase_price=CASE WHEN %s > 0 THEN %s ELSE purchase_price END, updated_by=%s
                                  WHERE product_id=%s AND company_id=%s""",
                               (count, price, price, actor(), product_id, company_id))
                stock_db.shift(cursor, company_id, product_id, place, count)
                serials = item.get("serials") or []
                if serials:
                    if len(serials) != count or len(set(serials)) != len(serials):
                        refuse("Enter one different serial number for each unit received.")
                    stock_db.receive_serials(cursor, company_id, product_id, supplier_id, bill_number, serials)
                batch_no = str(item.get("batch_no") or "").strip()
                if batch_no or item.get("expiry_date"):
                    cursor.execute("""INSERT INTO product_batches(company_id, product_id, supplier_id, bill_number,
                                      batch_no, expiry_date, quantity, created_by)
                                      VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                                   (company_id, product_id, supplier_id, bill_number, batch_no or None,
                                    item.get("expiry_date"), count, actor()))
                if opening:
                    cursor.execute("""UPDATE products SET opening_stock=COALESCE(opening_stock,0)+%s
                                      WHERE product_id=%s AND company_id=%s""", (count, product_id, company_id))
                if order_id is not None:
                    cursor.execute("""UPDATE purchase_order_items SET received_quantity=COALESCE(received_quantity,0)+%s
                                      WHERE order_id=%s AND product_id=%s AND company_id=%s""",
                                   (count, order_id, product_id, company_id))

            billing_db.add_charges(cursor, company_id, "purchase", supplier_id, bill_number, *charges)
            total += money(charges[0]) + money(charges[1]) - money(charges[2])
            values = {mode: money(value) for mode, value in (payments or {}).items()}
            if any(v <= 0 for v in values.values()) or sum(values.values()) > total:
                refuse("Paid amount cannot be more than the bill total.")
            for mode, value in values.items():
                billing_db.add_purchase_payment(cursor, company_id, supplier_id, bill_number, value, mode, day)

            if order_id is not None:
                # the order stays open until every ordered quantity has arrived
                cursor.execute("""SELECT COUNT(*) FROM purchase_order_items WHERE order_id=%s AND company_id=%s
                                  AND COALESCE(received_quantity,0) < quantity""", (order_id, company_id))
                status = "Waiting" if cursor.fetchone()[0] else "Received"
                cursor.execute("""UPDATE purchase_orders SET status=%s, bill_number=%s, updated_by=%s
                                  WHERE order_id=%s AND company_id=%s""",
                               (status, bill_number, actor(), order_id, company_id))
    except (Refused, ValueError, DatabaseError) as error:
        return False, str(error)
    try:
        record_prices(company_id)
    except DatabaseError:
        pass    # the bill is already saved, so it must not be reported as failed
    return True, "Purchase saved."


def add_payments(company_id, supplier_id, bill_number, payments, day):
    values = {mode: money(value) for mode, value in payments.items()}
    try:
        with transaction() as cursor:
            left = billing_db.purchase_left(cursor, company_id, supplier_id, bill_number)
            if left is None or not values or min(values.values()) <= 0 or sum(values.values()) > left:
                return False
            for mode, value in values.items():
                billing_db.add_purchase_payment(cursor, company_id, supplier_id, bill_number, value, mode, day)
        return True
    except DatabaseError:
        return False