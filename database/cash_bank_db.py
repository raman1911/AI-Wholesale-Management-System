"""Cash and bank accounts, transactions and reconciliation."""
from .utils_db import _execute_commit, _fetch_all, actor


def create_tables(cursor):
    cursor.execute("""CREATE TABLE IF NOT EXISTS cash_accounts(
        account_id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, name varchar(80) NOT NULL,
        kind varchar(4) NOT NULL, opening_balance decimal(14,2) NOT NULL DEFAULT 0, opening_date date NOT NULL,
        created_by int, UNIQUE(company_id, name))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS cash_transactions(
        txn_id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, account_id int NOT NULL,
        to_account_id int, txn_date date NOT NULL, kind varchar(10) NOT NULL, category varchar(60),
        reference varchar(60), amount decimal(14,2) NOT NULL, created_by int, INDEX(company_id, txn_date))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS bank_reconciliations(
        id int AUTO_INCREMENT PRIMARY KEY, company_id int NOT NULL, account_id int NOT NULL,
        statement_date date NOT NULL, statement_balance decimal(14,2) NOT NULL,
        book_balance decimal(14,2) NOT NULL, created_by int)""")


def get_accounts(company_id):
    return _fetch_all("SELECT * FROM cash_accounts WHERE company_id=%s ORDER BY account_id", (company_id,))


def add_account(company_id, name, kind, opening, day):
    return _execute_commit("""INSERT INTO cash_accounts(company_id, name, kind, opening_balance, opening_date,
        created_by) VALUES(%s,%s,%s,%s,%s,%s)""", (company_id, name, kind, opening, day, actor()))


def add_transaction(company_id, account_id, to_id, day, kind, category, reference, amount):
    return _execute_commit("""INSERT INTO cash_transactions(company_id, account_id, to_account_id, txn_date, kind,
        category, reference, amount, created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (company_id, account_id, to_id, day, kind, category, reference, amount, actor()))


def manual_entries(company_id):
    return _fetch_all("SELECT * FROM cash_transactions WHERE company_id=%s", (company_id,))


def payments(company_id):
    """Sales, purchase, expense and capital money, signed."""
    return _fetch_all("""
        SELECT paid_date AS day, mode, 'Sale payment' AS category, bill_number AS reference, amount
        FROM sale_payments WHERE company_id=%s
        UNION ALL SELECT paid_date, mode, 'Purchase payment', bill_number, -amount
        FROM purchase_payments WHERE company_id=%s
        UNION ALL SELECT paid_date, mode, 'Expense', '', -amount FROM expense_payments WHERE company_id=%s
        UNION ALL SELECT entry_date, mode, kind, '', IF(kind='Owner withdrawal', -amount, amount)
        FROM capital_entries WHERE company_id=%s""", (company_id,) * 4)


def add_reconciliation(company_id, account_id, day, statement, book):
    return _execute_commit("""INSERT INTO bank_reconciliations(company_id, account_id, statement_date,
        statement_balance, book_balance, created_by) VALUES(%s,%s,%s,%s,%s,%s)""",
        (company_id, account_id, day, statement, book, actor()))


def reconciliations(company_id, account_id):
    return _fetch_all("""SELECT statement_date, statement_balance, book_balance,
        statement_balance-book_balance AS difference FROM bank_reconciliations
        WHERE company_id=%s AND account_id=%s ORDER BY statement_date DESC""", (company_id, account_id))