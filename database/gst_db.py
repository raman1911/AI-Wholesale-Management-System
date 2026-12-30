"""GST settings, HSN/SAC codes and the bill lines behind the GST reports."""
from utils.gst import split_gst
from utils.numbers import money
from .utils_db import _execute_commit, _fetch_all, _fetch_one


def company_gst(company_id):
    return _fetch_one("SELECT gst_status, gst_number, pan_number, state FROM companies WHERE company_id=%s",
                      (company_id,)) or {}


def save_company_gst(company_id, status, gstin, pan, state):
    """(saved, message)"""
    if gstin and _fetch_one("SELECT company_id FROM companies WHERE gst_number=%s AND company_id<>%s",
                            (gstin, company_id)):
        return False, "This GSTIN is already registered."
    saved = _execute_commit("UPDATE companies SET gst_status=%s, gst_number=%s, pan_number=%s, state=%s "
                            "WHERE company_id=%s", (status, gstin or None, pan or None, state, company_id))
    return bool(saved), "GST details saved." if saved else "Could not save. Please try again."


def hsn_codes(company_id):
    return _fetch_all("SELECT code, description, gst_rate, category FROM hsn_codes "
                      "WHERE company_id=%s ORDER BY code", (company_id,))


def save_hsn(company_id, code, description, rate, category):
    return _execute_commit("""INSERT INTO hsn_codes(company_id, code, description, gst_rate, category)
        VALUES(%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE description=VALUES(description),
        gst_rate=VALUES(gst_rate), category=VALUES(category)""", (company_id, code, description, rate, category))


def delete_hsn(company_id, code):
    return _execute_commit("DELETE FROM hsn_codes WHERE company_id=%s AND code=%s", (company_id, code))


def apply_to_products(company_id, code, rate, pricing):
    return _execute_commit("UPDATE products SET tax_rate=%s, tax_pricing=%s WHERE company_id=%s AND hsn_code=%s",
                           (rate, pricing, company_id, code))


def products_for_check(company_id):
    return _fetch_all("SELECT product_name, hsn_code, tax_rate FROM products WHERE company_id=%s", (company_id,))


def supplier_gstins(company_id):
    return _fetch_all("SELECT company_name, gst_number FROM suppliers WHERE company_id=%s", (company_id,))


SALES = """SELECT s.sale_date AS day, s.bill_number, s.customer_name AS party, b.gstin, 0 AS party_id,
    s.hsn_code AS hsn, s.quantity, s.gst_rate AS rate, s.taxable_amount AS taxable, s.gst_amount AS gst,
    s.total_amount AS amount, c.gst AS bill_gst, c.discount
    FROM sales s
    LEFT JOIN sale_bills b ON b.company_id=s.company_id AND b.bill_number=s.bill_number
    LEFT JOIN bill_charges c ON c.company_id=s.company_id AND c.kind='sale' AND c.bill_number=s.bill_number
    WHERE s.company_id=%s AND s.sale_date BETWEEN %s AND %s"""

PURCHASES = """SELECT p.purchase_date AS day, p.bill_number, d.company_name AS party, d.gst_number AS gstin,
    p.supplier_id AS party_id, pr.hsn_code AS hsn, p.quantity, NULL AS rate, NULL AS taxable, NULL AS gst,
    p.total_amount AS amount, c.gst AS bill_gst, c.discount
    FROM purchases p
    LEFT JOIN suppliers d ON d.supplier_id=p.supplier_id
    LEFT JOIN products pr ON pr.product_id=p.product_id
    LEFT JOIN bill_charges c ON c.company_id=p.company_id AND c.kind='purchase'
        AND c.party_id=p.supplier_id AND c.bill_number=p.bill_number
    WHERE p.company_id=%s AND p.purchase_date BETWEEN %s AND %s"""


def gst_lines(company_id, kind, start, end, own_gstin):
    """One row per bill line with taxable value and CGST, SGST, IGST."""
    rows = _fetch_all(SALES if kind == "sale" else PURCHASES, (company_id, start, end))
    totals = {}
    for r in rows:
        key = (r["party_id"], r["bill_number"])
        totals[key] = totals.get(key, 0) + money(r["amount"])
    result = []
    for r in rows:
        if r["rate"] is not None:       # taxed line by line when it was saved
            rate, taxable, gst = money(r["rate"]), money(r["taxable"]), money(r["gst"])
        else:                           # share the bill's GST and discount by line value
            total = totals[(r["party_id"], r["bill_number"])]
            share = money(r["amount"]) / total if total else 0
            taxable = money(money(r["amount"]) - money(r["discount"] or 0) * share)
            gst = money(money(r["bill_gst"] or 0) * share)
            rate = money(gst * 100 / taxable) if taxable else money(0)
        cgst, sgst, igst = split_gst(gst, own_gstin, r["gstin"])
        result.append({"Date": r["day"], "Bill": r["bill_number"], "Party": r["party"] or "",
                       "GSTIN": r["gstin"] or "", "HSN/SAC": r["hsn"] or "", "Qty": float(r["quantity"]),
                       "Rate %": float(rate), "Taxable": float(taxable), "CGST": float(cgst),
                       "SGST": float(sgst), "IGST": float(igst), "GST": float(gst),
                       "Total": float(taxable + gst)})
    return result