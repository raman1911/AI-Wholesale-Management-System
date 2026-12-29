"""GST worked out line by line, so every screen and the saved bill agree."""
from utils.numbers import money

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