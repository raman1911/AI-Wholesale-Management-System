"""Cash Bank Page."""
from datetime import date

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
import streamlit as st

from database import cash_bank_db as db
from database.payment_methods_db import get_methods
from utils.dashboard_charts import header, kpi_cards, short_money

CATEGORIES = ["Sales", "Purchases", "Expenses", "Salary", "Loan", "Bank charges", "Interest", "Other"]


def _ledger(company_id, accounts):
    """One row per account movement, with running balance."""
    rows = [{"day": a["opening_date"], "account_id": a["account_id"], "category": "Opening balance",
             "reference": "", "amount": a["opening_balance"], "order": 0} for a in accounts]
    default = {}
    for a in accounts:
        default.setdefault(a["kind"], a)  # recorded payments go to the first account of each kind
    cash = {"Cash"} | {m["name"] for m in get_methods(company_id) if m["account"] == "Cash"}
    for p in db.payments(company_id):
        account = default.get("Cash" if p["mode"] in cash else "Bank")
        if account and p["day"] >= account["opening_date"]:
            rows.append({**p, "account_id": account["account_id"], "order": 1})
    for t in db.manual_entries(company_id):
        base = {"day": t["txn_date"], "category": t["category"], "reference": t["reference"], "order": 1}
        sign = 1 if t["kind"] == "Received" else -1
        rows.append({**base, "account_id": t["account_id"], "amount": sign * t["amount"]})
        if t["to_account_id"]:
            rows.append({**base, "account_id": t["to_account_id"], "amount": t["amount"]})
    frame = pd.DataFrame(rows).sort_values(["day", "order"])
    frame["amount"] = frame.amount.astype(float)
    frame["balance"] = frame.groupby("account_id").amount.cumsum()
    frame["account"] = frame.account_id.map({a["account_id"]: a["name"] for a in accounts})
    return frame[["day", "account_id", "account", "category", "reference", "amount", "balance"]]


def _add_account(company_id):
    with st.form("add_account", clear_on_submit=True):
        name = st.text_input("Account name (e.g. Main cash, SBI current)")
        kind = st.selectbox("Type", ["Cash", "Bank"])
        opening = st.number_input("Opening balance", value=0.0, step=100.0)
        day = st.date_input("Opening date")
        if st.form_submit_button("Add account"):
            if not name.strip() or db.add_account(company_id, name.strip(), kind, opening, day) is None:
                st.error("Enter a name that is not already used.")
            else:
                st.rerun()


def _add_entry(company_id, accounts, balance):
    names = {a["account_id"]: a["name"] for a in accounts}
    kind = st.radio("Type", ["Received", "Paid", "Transfer"], horizontal=True)
    source = st.selectbox("From account" if kind == "Transfer" else "Account", list(names), format_func=names.get)
    target = None
    if kind == "Transfer":
        st.caption("Cash to bank is a deposit, bank to cash is a withdrawal.")
        target = st.selectbox("To account", [i for i in names if i != source], format_func=names.get)
    category = "Transfer" if kind == "Transfer" else st.selectbox("Category", CATEGORIES)
    amount = st.number_input("Amount", min_value=0.0, step=100.0)
    day = st.date_input("Date", key="entry_day")
    reference = st.text_input("Bill number / reference", max_chars=60)
    st.caption("Do not re-enter payments already saved on sale, purchase or expense screens.")
    if st.button("Save entry"):
        if amount <= 0 or (kind == "Transfer" and target is None):
            st.error("Enter an amount above zero and choose two different accounts.")
        elif kind != "Received" and amount > balance.get(source, 0):
            st.error("Not enough balance in this account.")
        elif db.add_transaction(company_id, source, target, day, kind, category, reference, amount) is None:
            st.error("Could not save the entry.")
        else:
            st.rerun()


def cash_bank_page(company_id):
    header(company_id, "Cash & Bank", "Accounts, cashbook, bankbook and reconciliation.")
    accounts = db.get_accounts(company_id)
    if not accounts:
        st.info("Add a cash account and a bank account to begin.")
        _add_account(company_id)
        return
    ledger = _ledger(company_id, accounts)
    balance = ledger.groupby("account_id").amount.sum()
    total = {k: sum(balance.get(a["account_id"], 0) for a in accounts if a["kind"] == k) for k in ("Cash", "Bank")}
    kpi_cards([("Cash balance", short_money(total["Cash"])), ("Bank balance", short_money(total["Bank"]))])

    books, entry, manage, recon = st.tabs(["Books", "New entry", "Accounts", "Reconciliation"])
    with books:
        book = st.selectbox("Book", ["All", "Cashbook", "Bankbook"])
        ids = [a["account_id"] for a in accounts if book == "All" or book.startswith(a["kind"])]
        name = st.selectbox("Account filter", ["All"] + [a["name"] for a in accounts if a["account_id"] in ids])
        period = st.date_input("Period", (date.today().replace(day=1), date.today()))
        search = st.text_input("Search category or reference")
        shown = ledger[ledger.account_id.isin(ids)]
        if name != "All":
            shown = shown[shown.account == name]
        if len(period) == 2:
            shown = shown[(shown.day >= period[0]) & (shown.day <= period[1])]
        if search:
            text = shown.category.fillna("") + " " + shown.reference.fillna("").astype(str)
            shown = shown[text.str.contains(search, case=False, regex=False)]
        table = shown.drop(columns="account_id")
        st.dataframe(table, hide_index=True)
        st.download_button("Download CSV", table.to_csv(index=False), "cash_bank.csv", "text/csv")
        flows = shown[shown.category != "Opening balance"]
        if not flows.empty:
            figure, axis = plt.subplots(figsize=(8, 3))
            sns.barplot(data=flows, x="amount", y="category", estimator="sum", errorbar=None, ax=axis)
            axis.set(title="Net money by category", xlabel="Amount", ylabel="")
            st.pyplot(figure)
            plt.close(figure)
    with entry:
        _add_entry(company_id, accounts, balance)
    with manage:
        st.dataframe(pd.DataFrame([{"Account": a["name"], "Type": a["kind"],
                                    "Balance": balance.get(a["account_id"], 0)} for a in accounts]), hide_index=True)
        _add_account(company_id)
    with recon:
        banks = {a["account_id"]: a["name"] for a in accounts if a["kind"] == "Bank"}
        if not banks:
            st.info("Add a bank account first.")
            return
        bank = st.selectbox("Bank account", list(banks), format_func=banks.get)
        day = st.date_input("Statement date")
        statement = st.number_input("Balance on bank statement", value=0.0, step=100.0)
        book_balance = float(ledger[(ledger.account_id == bank) & (ledger.day <= day)].amount.sum())
        st.metric("Difference (statement - books)", f"{statement - book_balance:,.2f}")
        if st.button("Save reconciliation"):
            db.add_reconciliation(company_id, bank, day, statement, round(book_balance, 2))
        st.dataframe(pd.DataFrame(db.reconciliations(company_id, bank)), hide_index=True)