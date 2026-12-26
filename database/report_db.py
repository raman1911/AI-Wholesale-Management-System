"""Data for reports, and reports saved inside the app."""
from .utils_db import _execute_commit, _fetch_all, _fetch_one


def get_sale_lines(company_id):
    return _fetch_all("""SELECT s.sale_date, s.product_id, s.quantity, s.total_amount, p.product_name,
                         p.category, p.purchase_price, p.unit_quantity, p.unit
                         FROM sales s LEFT JOIN products p ON p.product_id = s.product_id
                         WHERE s.company_id=%s""", (company_id,))


def get_money_received(company_id, start, end):
    return _fetch_all("""SELECT mode, SUM(amount) AS amount FROM sale_payments
                         WHERE company_id=%s AND paid_date BETWEEN %s AND %s GROUP BY mode""",
                      (company_id, start, end))


def create_report_table():
    return _execute_commit("""CREATE TABLE IF NOT EXISTS saved_reports(
        report_id INT AUTO_INCREMENT PRIMARY KEY, company_id INT NOT NULL, title VARCHAR(150),
        saved_by VARCHAR(100), pdf LONGBLOB, saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")


def save_report(company_id, title, saved_by, pdf):
    return _execute_commit("INSERT INTO saved_reports(company_id, title, saved_by, pdf) VALUES(%s,%s,%s,%s)",
                           (company_id, title, saved_by, pdf))


def list_reports(company_id):
    return _fetch_all("""SELECT report_id, title, saved_by, saved_at FROM saved_reports
                         WHERE company_id=%s ORDER BY report_id DESC LIMIT 50""", (company_id,))


def get_report_pdf(company_id, report_id):
    row = _fetch_one("SELECT pdf FROM saved_reports WHERE company_id=%s AND report_id=%s", (company_id, report_id))
    return bytes(row["pdf"]) if row else b""