from utils.invoice import invoice_pdf


def sales_invoice_pdf(company, bill, items):
    details = [("Bill No", bill["bill_number"]), ("Date", bill["sale_date"]),
               ("Customer Name", bill["customer_name"]), ("Mobile No", bill["customer_phone"]),
               ("Shop", bill.get("shop_name")), ("Address", bill.get("address")), ("GSTIN", bill.get("gstin"))]
    return invoice_pdf(company, "Invoice", details, items, "selling_price", bill)