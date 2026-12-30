"""helpers: numbers, gst, pricing, profit, validators, mailer in one file."""
import logging
import os
import re
import smtplib
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage
from dotenv import load_dotenv


# ========== numbers ==========
# Exact money and quantity values.

def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def quantity(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.001"), ROUND_HALF_UP)


def show_quantity(value):
    """2 instead of 2.0, but 2.5 stays 2.5."""
    value = quantity(value)
    return int(value) if value == int(value) else float(value)


# ========== gst ==========
# GST worked out line by line, so every screen and the saved bill agree.

RATES = [0, 5, 12, 18, 28, 40]


def line_taxes(items, discount=0):
    """[(taxable, gst, added)] for each item. The bill discount is shared by line value.
    added is the GST charged on top; it is 0 when the price already includes GST."""
    amounts = [money(money(i["selling_price"]) * money(i["quantity"])) for i in items]
    total = sum(amounts)
    result = []
    for item, amount in zip(items, amounts):
        net = amount - (money(money(discount) * amount / total) if total else 0)
        rate = money(item.get("gst_rate") or 0)
        if item.get("tax_inclusive"):
            gst = money(net * rate / (100 + rate))
            result.append((net - gst, gst, money(0)))
        else:
            gst = money(net * rate / 100)
            result.append((net, gst, gst))
    return result


CATEGORIES = ["Taxable", "Nil rated", "Exempt", "Non-GST"]
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_digit_ok(gstin):
    """True when the 15th character matches the GSTIN check digit."""
    if len(gstin or "") != 15 or any(c not in CHARS for c in gstin):
        return False
    values = [CHARS.index(c) * (1 + i % 2) for i, c in enumerate(gstin[:14])]
    total = sum(v // 36 + v % 36 for v in values)
    return CHARS[(36 - total % 36) % 36] == gstin[14]


def split_gst(gst, own_gstin, party_gstin):
    """(cgst, sgst, igst). A party without a GSTIN is taken to be in your state."""
    gst = money(gst)
    if own_gstin and party_gstin and own_gstin[:2] != party_gstin[:2]:
        return money(0), money(0), gst
    half = money(gst / 2)
    return half, gst - half, money(0)


def price_parts(amount, rate, inclusive):
    """(taxable, gst, total) for one amount."""
    taxable, gst, _ = line_taxes([{"selling_price": amount, "quantity": 1,
                                   "gst_rate": rate, "tax_inclusive": inclusive}])[0]
    return taxable, gst, taxable + gst


# ========== pricing ==========
# The price a customer pays: a special price first, then their price category, else the selling price.

COLUMNS = {"Selling price": "selling_price", "Retail price": "retail_price", "Direct price": "direct_price",
           "MRP": "mrp"}
BY_TYPE = {"Shopkeeper": "Retail price", "Direct customer": "Direct price"}


def price_for(product, customer, kind, name, phone, special):
    """special is the list of saved customer prices for this product."""
    rows = [r for r in special if r["customer_name"].lower() == name.lower()
            and r["customer_phone"] in (phone, "", None)]
    if name and rows:
        return float(max(rows, key=lambda r: r["customer_phone"] == phone)["price"])
    category = (customer or {}).get("price_category") or BY_TYPE.get(kind, "Selling price")
    return float(product.get(COLUMNS.get(category, "selling_price")) or product["selling_price"] or 0)


# ========== profit ==========
# One definition of net sales and gross profit, used by the dashboard and the reports.

def figures(start, end, lines, bills, returns, cost):
    sold = [x for x in lines if start <= x["sale_date"] <= end]
    back = [x for x in returns if start <= x["return_date"] <= end]
    net = (sum(float(x["total_amount"]) for x in sold)
           - sum(x["discount"] for x in bills if start <= x["sale_date"] <= end)
           - sum(float(x["amount"]) for x in back))
    # cost recorded on each sale line; a return takes the cost of the line it came from
    at_sale = {(x.get("bill_number"), x["product_id"]): float(x["purchase_price"])
               for x in lines if x.get("purchase_price") is not None}

    def unit_cost(x):
        return at_sale.get((x.get("bill_number"), x["product_id"]), cost.get(x["product_id"], 0))

    goods = (sum(float(x["quantity"]) * unit_cost(x) for x in sold)
             - sum(float(x["quantity"]) * unit_cost(x) for x in back))
    return round(net, 2), round(net - goods, 2)


# ========== validators ==========
# Checks shared by registration, password reset and settings.

EMAIL = r"[^@\s]+@[^@\s]+\.[^@\s]+"
MOBILE = r"[6-9][0-9]{9}"
PAN = r"[A-Z]{5}[0-9]{4}[A-Z]"
# state code, PAN, registration number, the letter Z, check character
GSTIN = r"(0[1-9]|[12][0-9]|3[0-8]|97|99)[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]"


def password_problem(password):
    """A message for the user, or None if the password is acceptable."""
    if len(password) < 6 or not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        return "Password needs 6 or more characters, with a letter and a number."
    if len(password.encode()) > 72:
        return "Password is too long. Use 72 characters or fewer."
    return None


def tax_id_problems(gst_status, gstin, pan):
    problems = []
    if gst_status in ("Registered", "Composition") and not gstin:
        problems.append("Please enter your GSTIN.")
    if gst_status == "Unregistered" and gstin:
        problems.append("Remove the GSTIN, or change the GST status to Registered.")
    if gstin and not re.fullmatch(GSTIN, gstin):
        problems.append("Enter a valid GSTIN, like 03ABCDE1234F1Z5.")
    if pan and not re.fullmatch(PAN, pan):
        problems.append("Enter a valid PAN, like ABCDE1234F.")
    elif pan and gstin and re.fullmatch(GSTIN, gstin) and gstin[2:12] != pan:
        problems.append("The PAN does not match the PAN inside the GSTIN (characters 3 to 12).")
    return problems


# ========== mailer ==========
# Sends emails using the SMTP settings in .env.

load_dotenv()
log = logging.getLogger("mailer")


def email_ready():
    return all(os.getenv(name) for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def send_email(to, subject, body):
    """True if the mail server accepted the message."""
    if not email_ready():
        return False
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PORT") or 587), timeout=15) as server:
            server.starttls()
            server.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
            server.send_message(message)
        return True
    except (smtplib.SMTPException, OSError, ValueError) as error:
        log.error("Email not sent: %s", error)
        return False