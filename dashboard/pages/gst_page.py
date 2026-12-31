"""GST & Tax page: settings, HSN/SAC, calculator, records, summaries and checks."""
import re
from datetime import date

import pandas as pd
import streamlit as st
from utils.ui import list_view, list_controls
from utils.ui import section

from database import finance_db as gst_db
from utils.dashboard_charts import header, kpi_cards, short_money
from utils.helpers import CATEGORIES, RATES, check_digit_ok, price_parts, split_gst
from utils.helpers import tax_id_problems

STATUSES = ["Registered", "Composition", "Unregistered"]
ALL_RATES = RATES
MONEY_COLUMNS = ["Taxable", "CGST", "SGST", "IGST", "GST", "Total"]
COLUMNS = ["Date", "Bill", "Party", "GSTIN", "HSN/SAC", "Qty", "Rate %", *MONEY_COLUMNS]


def show(frame, name):
    """A table with search, filters and export buttons."""
    if frame.empty:
        st.info("Nothing to show for this period.")
        return
    list_view(frame, f"gst_{name}", f"gst_{name}", name.replace("_", " ").title())


def totals(frame, by):
    return frame.groupby(by, as_index=False)[MONEY_COLUMNS].sum().round(2)


def settings_tab(company_id, company, admin):
    status = st.selectbox("GST registration type", STATUSES, disabled=not admin,
                          index=STATUSES.index(company.get("gst_status")) if company.get("gst_status") in STATUSES else 0)
    gstin = st.text_input("GSTIN", company.get("gst_number") or "", max_chars=15, disabled=not admin).strip().upper()
    pan = st.text_input("PAN", company.get("pan_number") or "", max_chars=10, disabled=not admin).strip().upper()
    state = st.text_input("State", company.get("state") or "", disabled=not admin).strip()
    if gstin:
        st.caption(f"State code in GSTIN: {gstin[:2]}")
    if not admin:
        st.caption("Only an Admin can change these details.")
    elif st.button("Save GST details", type="primary"):
        problems = tax_id_problems(status, gstin, pan)
        if problems:
            st.error(" ".join(problems))
            return
        saved, message = gst_db.save_company_gst(company_id, status, gstin, pan, state)
        (st.success if saved else st.error)(message)


def hsn_tab(company_id, codes, admin):
    show(pd.DataFrame(codes), "hsn_sac_codes")
    if not admin:
        return
    with st.form("hsn_form", clear_on_submit=True):
        code = st.text_input("HSN or SAC code", max_chars=8).strip()
        description = st.text_input("Description", max_chars=200).strip()
        category = st.selectbox("Tax category", CATEGORIES)
        rate = st.selectbox("GST rate %", ALL_RATES, index=ALL_RATES.index(18))
        if st.form_submit_button("Save code"):
            if not re.fullmatch(r"\d{4}|\d{6}|\d{8}", code):
                st.error("A code has 4, 6 or 8 digits.")
            elif gst_db.save_hsn(company_id, code, description, rate if category == "Taxable" else 0, category):
                st.rerun()
            else:
                st.error("Could not save. Run: python manage.py migrate")
    if codes:
        chosen = st.selectbox("Saved code", [c["code"] for c in codes])
        row = next(c for c in codes if c["code"] == chosen)
        pricing = st.radio("Product price is", ["Tax excluded", "Tax included"], horizontal=True)
        left, right = st.columns(2)
        if left.button("Apply rate to products with this code"):
            if gst_db.apply_to_products(company_id, chosen, row["gst_rate"], pricing):
                st.success("Products updated.")
            else:
                st.error("Could not update the products.")
        if right.button("Delete code") and gst_db.delete_hsn(company_id, chosen):
            st.rerun()


def calculator_tab(company):
    amount = st.number_input("Amount (₹)", min_value=0.0, value=1000.0)
    rate = st.selectbox("GST %", ALL_RATES, index=ALL_RATES.index(18), key="calc_rate")
    inclusive = st.radio("The amount is", ["Tax excluded", "Tax included"], horizontal=True) == "Tax included"
    supply = st.radio("Supply", ["Within your state (CGST + SGST)", "Another state (IGST)"])
    taxable, gst, total = price_parts(amount, rate, inclusive)
    cgst, sgst, igst = split_gst(gst, "01", "02" if supply.startswith("Another") else "01")
    st.table(pd.DataFrame({"Part": ["Taxable value", "CGST", "SGST", "IGST", "Total"],
                           "₹": [f"{v:,.2f}" for v in (taxable, cgst, sgst, igst, total)]}))


def checks_tab(company_id, company, codes):
    status, gstin = company.get("gst_status"), company.get("gst_number") or ""
    problems = [("Company", p) for p in tax_id_problems(status, gstin, company.get("pan_number") or "")]
    if gstin and not check_digit_ok(gstin):
        problems.append(("Company", "GSTIN check digit does not match. Please re-check it."))
    rates = {c["code"]: float(c["gst_rate"] or 0) for c in codes}
    for p in gst_db.products_for_check(company_id):
        code, rate = p["hsn_code"], p["tax_rate"]
        if not code:
            problems.append((p["product_name"], "HSN code is missing."))
        if rate is None:
            problems.append((p["product_name"], "GST rate is missing."))
        elif code in rates and float(rate) != rates[code]:
            problems.append((p["product_name"], f"Rate {float(rate):g}% differs from HSN {code} ({rates[code]:g}%)."))
    for s in gst_db.supplier_gstins(company_id):
        if s["gst_number"] and not check_digit_ok(s["gst_number"].strip().upper()):
            problems.append((s["company_name"], "Supplier GSTIN looks wrong."))
    if problems:
        show(pd.DataFrame(problems, columns=["Record", "Problem"]), "gst_checks")
    else:
        st.success("No problems found.")


def gst_page(company_id):
    header(company_id, "GST & Tax", "GST settings, records, summaries and reports.")
    admin = st.session_state["user"]["role"] == "Admin"
    company = gst_db.company_gst(company_id)
    codes = gst_db.hsn_codes(company_id)
    period = st.date_input("Bills dated between", (date.today().replace(day=1), date.today()))
    if len(period) != 2:
        return
    own = company.get("gst_number") or ""
    sales, purchases = (pd.DataFrame(gst_db.gst_lines(company_id, kind, *period, own), columns=COLUMNS)
                        for kind in ("sale", "purchase"))
    composition = company.get("gst_status") == "Composition"
    out, back = sales.GST.sum(), purchases.GST.sum()
    if composition:
        st.warning("Composition dealers cannot collect GST from customers or claim input tax credit.")

    view = section(["Overview", "Summary", "Sales GST", "Purchase GST", "Invoice details", "HSN/SAC", "Calculator", "Company GST", "Checks"], "gst")
    if view == "Overview":
        kpi_cards([("Output tax", short_money(out)), ("Input tax", short_money(back)),
                   ("Output minus input", short_money(out - back))])
    if view == "Summary":
        heads = ["CGST", "SGST", "IGST", "GST"]
        summary = pd.DataFrame({"Tax": heads, "Output": [sales[h].sum() for h in heads],
                                "Input": [purchases[h].sum() for h in heads]})
        summary["Difference"] = summary.Output - summary.Input
        show(summary.round(2), "tax_summary")
        st.subheader("Taxable and non-taxable sales")
        if not sales.empty:
            category = {c["code"]: c["category"] for c in codes}
            kind = [("Taxable" if r > 0 else category[h] if category.get(h) not in (None, "Taxable")
                     else "Zero tax") for r, h in zip(sales["Rate %"], sales["HSN/SAC"])]
            show(totals(sales.assign(Category=kind), "Category"), "sales_by_category")
    for title, frame, name in (("Sales GST", sales, "sales"), ("Purchase GST", purchases, "purchase")):
        if view == title:
            st.subheader("Bill lines")
            show(frame, f"{name}_gst_register")
            if not frame.empty:
                st.subheader("By rate")
                show(totals(frame, "Rate %"), f"{name}_by_rate")
                st.subheader("By HSN/SAC")
                show(totals(frame, ["HSN/SAC", "Rate %"]), f"{name}_by_hsn")
    if view == "Invoice details":
        kind = st.radio("Bill type", ["Sale", "Purchase"], horizontal=True)
        frame = sales if kind == "Sale" else purchases
        if frame.empty:
            st.info("No bills in this period.")
        else:
            bills = list(frame[["Bill", "Party"]].drop_duplicates().itertuples(index=False, name=None))
            bill, party = st.selectbox("Bill", bills, format_func=lambda b: f"{b[0]} - {b[1]}")
            lines = frame[(frame.Bill == bill) & (frame.Party == party)]
            st.write(f"Your GSTIN: {own or 'Not set'}  |  Party GSTIN: {lines.GSTIN.iloc[0] or 'Unregistered'}")
            show(lines, "gst_invoice")
            st.write(f"Taxable ₹{lines.Taxable.sum():,.2f}  |  GST ₹{lines.GST.sum():,.2f}  |  "
                     f"Total ₹{lines.Total.sum():,.2f} (delivery not included)")
    if view == "HSN/SAC":
        hsn_tab(company_id, codes, admin)
    if view == "Calculator":
        calculator_tab(company)
    if view == "Company GST":
        settings_tab(company_id, company, admin)
    if view == "Checks":
        checks_tab(company_id, company, codes)
    st.caption("An estimate from saved bills. Returns are not adjusted, and input tax credit set-off rules "
               "are not applied. Check with your accountant before filing.")