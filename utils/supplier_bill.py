from utils.invoice import invoice_pdf


def supplier_bill_pdf(company, bill, items, payments=None):
    details = [("Bill No", bill["bill_number"]), ("Date", bill["bill_date"]), ("Company Name", bill["company_name"])]
    return invoice_pdf(company, "Purchase Bill", details, items, "purchase_price", bill, payments)