"""Cash Bank Page."""
from datetime import date

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
import streamlit as st
from utils.ui import list_view, section
from utils.ui import list_controls

from database import finance_db as db
from database.finance_db import get_methods
from utils.rules import match, read_statement
from utils.dashboard_charts import header, kpi_cards, short_money, top_bar
from utils.documents import download_row

CATEGORIES = ["Sales", "Purchases", "Expenses", "Salary", "Loan", "Bank charges", "Interest", "Other"]


def _ledger(company_id, accounts):
    """One row per account movement, with running balance."""
    rows = [{"entry_key": "opening", "day": a["opening_date"], "account_id": a["account_id"], "category": "Opening balance",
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
        base = {"entry_key": f"txn:{t['txn_id']}", "day": t["txn_date"], "category": t["category"],
                "reference": t["reference"], "order": 1}
        sign = 1 if t["kind"] == "Received" else -1
        rows.append({**base, "account_id": t["account_id"], "amount": sign * t["amount"]})
        if t["to_account_id"]:
            rows.append({**base, "account_id": t["to_account_id"], "amount": t["amount"]})
    frame = pd.DataFrame(rows).sort_values(["day", "order"])
    frame["amount"] = frame.amount.astype(float)
    frame["balance"] = frame.groupby("account_id").amount.cumsum()
    frame["account"] = frame.account_id.map({a["account_id"]: a["name"] for a in accounts})
    return frame[["entry_key", "day", "account_id", "account", "category", "reference", "amount", "balance"]]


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
            st.session_state["cash_message"] = "Entry saved."
            st.rerun()


def cash_bank_page(company_id):
    message = st.session_state.pop("cash_message", None)
    if message:
        st.toast(message, icon="✅")
    top_bar(company_id, "Cash & Bank", "➕ New entry",
            lambda: st.session_state.update(section_cash="New entry"))
    accounts = db.get_accounts(company_id)
    if not accounts:
        st.info("Add a cash account and a bank account to begin.")
        _add_account(company_id)
        return
    ledger = _ledger(company_id, accounts)
    balance = ledger.groupby("account_id").amount.sum()
    total = {k: sum(balance.get(a["account_id"], 0) for a in accounts if a["kind"] == k) for k in ("Cash", "Bank")}
    view = section(["Overview", "Books", "New entry", "Accounts", "Reconciliation", "Account reports"], "cash")
    if view == "Overview":
        kpi_cards([("Cash balance", short_money(total["Cash"])), ("Bank balance", short_money(total["Bank"]))])
    if view == "Books":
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
        table = shown.drop(columns=["account_id", "entry_key"])
        table = table.rename(columns={"day": "Date", "account": "Account", "category": "Category",
                                      "reference": "Reference", "amount": "Amount (₹)", "balance": "Balance (₹)"})
        if not table.empty:
            list_view(table, "books", "cash_bank", "Cash and bank book")
        else:
            st.info("No entries match these filters.")
        flows = shown[shown.category != "Opening balance"]
        if not flows.empty:
            figure, axis = plt.subplots(figsize=(8, 3))
            sns.barplot(data=flows, x="amount", y="category", estimator="sum", errorbar=None, ax=axis)
            axis.set(title="Net money by category", xlabel="Amount", ylabel="")
            st.pyplot(figure)
            plt.close(figure)
    if view == "New entry":
        _add_entry(company_id, accounts, balance)
    if view == "Accounts":
        st.dataframe(pd.DataFrame([{"Account": a["name"], "Type": a["kind"],
                                    "Balance": balance.get(a["account_id"], 0)} for a in accounts]), hide_index=True)
        _add_account(company_id)
    if view == "Reconciliation":
        _reconcile(company_id, accounts, ledger)
    if view == "Account reports":
        _account_reports(accounts, ledger)


def _reconcile(company_id, accounts, ledger):
    banks = {a["account_id"]: a["name"] for a in accounts if a["kind"] == "Bank"}
    if not banks:
        st.info("Add a bank account first.")
        return
    left, middle, right = st.columns(3)
    bank = left.selectbox("Bank account", list(banks), format_func=banks.get)
    day = middle.date_input("Statement date")
    statement = right.number_input("Balance on bank statement", value=0.0, step=100.0)

    rows = ledger[(ledger.account_id == bank) & (ledger.day <= day)]
    cleared = db.cleared_keys(company_id, bank) | {"opening"}
    open_rows = rows[~rows.entry_key.isin(cleared)]

    st.markdown("##### 1. Match your bank statement (optional)")
    upload = st.file_uploader("Statement CSV with Date and Amount columns, or Date, Debit and Credit",
                              ["csv"], key="statement_file")
    if upload:
        try:
            lines = read_statement(upload)
        except ValueError as error:
            st.error(str(error))
        else:
            found, missing = match(lines, open_rows)
            st.write(f"**{len(found)}** matched, **{len(missing)}** on the statement but not in your books "
                     "(or already cleared).")
            if found:
                st.dataframe(pd.DataFrame(found).drop(columns="entry_key"), hide_index=True)
                if st.button("Mark matched entries as cleared", type="primary"):
                    for item in found:
                        db.set_cleared(company_id, bank, item["entry_key"], item["Statement date"])
                    st.rerun()
            if len(missing):
                st.caption("Add these under New entry if they are real (for example bank charges or interest).")
                st.dataframe(missing, hide_index=True)

    st.markdown("##### 2. Tick the entries that appear on the statement")
    entries = rows[rows.entry_key != "opening"].copy()
    if entries.empty:
        st.caption("No entries up to this date.")
    else:
        entries.insert(0, "Cleared", entries.entry_key.isin(cleared))
        view = entries[["Cleared", "day", "category", "reference", "amount"]]
        edited = st.data_editor(view, hide_index=True, key=f"tick_{bank}_{day}_{len(cleared)}",
                                disabled=["day", "category", "reference", "amount"])
        changed = [(key, new) for key, old, new in zip(entries.entry_key, view.Cleared, edited.Cleared) if old != new]
        if st.button("Save ticks", disabled=not changed):
            for key, tick in changed:
                db.set_cleared(company_id, bank, key, day, bool(tick))
            st.rerun()

    st.markdown("##### 3. Result")
    cleared_balance = round(float(rows[rows.entry_key.isin(cleared)].amount.sum()), 2)
    pending = round(float(open_rows.amount.sum()), 2)
    difference = round(statement - cleared_balance, 2)
    a, b, c = st.columns(3)
    a.metric("Cleared balance in books", f"₹{cleared_balance:,.2f}")
    b.metric("Not yet on statement", f"₹{pending:,.2f}")
    c.metric("Difference (statement - cleared)", f"₹{difference:,.2f}")
    if difference == 0:
        st.success("The account is reconciled.")
    if st.button("Save reconciliation"):
        if db.add_reconciliation(company_id, bank, day, statement, cleared_balance) is None:
            st.error("Could not save the reconciliation.")
        else:
            st.success("Reconciliation saved.")
    saved = pd.DataFrame(db.reconciliations(company_id, bank))
    if not saved.empty:
        st.dataframe(saved, hide_index=True)
        download_row(saved, "reconciliations", f"Reconciliations: {banks[bank]}", "recon")


def _account_reports(accounts, ledger):
    """Opening, money in, money out and closing balance for every account."""
    period = st.date_input("Report period", (date.today().replace(day=1), date.today()), key="acc_period")
    if len(period) != 2:
        return
    start, end = period
    moves = ledger[ledger.category != "Opening balance"]
    rows = []
    for a in accounts:
        mine = ledger[ledger.account_id == a["account_id"]]
        inside = moves[(moves.account_id == a["account_id"]) & (moves.day >= start) & (moves.day <= end)]
        before = mine[(mine.day < start) | ((mine.category == "Opening balance") & (mine.day <= end))]
        money_in = inside[inside.amount > 0].amount.sum()
        money_out = -inside[inside.amount < 0].amount.sum()
        opening = before.amount.sum()
        rows.append({"Account": a["name"], "Type": a["kind"], "Opening": round(opening, 2),
                     "Money in": round(money_in, 2), "Money out": round(money_out, 2),
                     "Closing": round(opening + money_in - money_out, 2)})
    table = pd.DataFrame(rows)
    st.dataframe(table, hide_index=True)
    download_row(table, "account_report", f"Account report {start} to {end}", "accounts")

    flows = table.melt("Account", ["Money in", "Money out"], "Flow", "Amount")
    if flows.Amount.any():
        figure, axis = plt.subplots(figsize=(8, 3))
        sns.barplot(data=flows, x="Account", y="Amount", hue="Flow", ax=axis)
        axis.set(xlabel="", ylabel="₹")
        st.pyplot(figure)
        plt.close(figure)

    name = st.selectbox("Category breakdown for", [a["name"] for a in accounts], key="acc_one")
    one = moves[(moves.account == name) & (moves.day >= start) & (moves.day <= end)]
    if one.empty:
        st.caption("No movement in this period.")
        return
    by_category = one.groupby("category", as_index=False).amount.sum()
    st.dataframe(by_category, hide_index=True)
    figure, axis = plt.subplots(figsize=(8, 3))
    sns.barplot(data=by_category, x="amount", y="category", ax=axis)
    axis.set(xlabel="Net amount (₹)", ylabel="")
    st.pyplot(figure)
    plt.close(figure)