"""Latest payments for the dashboard. Every query is limited to one company."""
from .utils_db import _fetch_all


def recent_payments(company_id, limit=8):
    """Money received from customers and money paid to suppliers and for expenses, newest first."""
    query = """
        SELECT * FROM (
            SELECT p.paid_date, 'Received' AS kind, p.mode, p.amount, p.created_at,
                   (SELECT MAX(s.customer_name) FROM sales s
                    WHERE s.company_id=p.company_id AND s.bill_number=p.bill_number) AS party
            FROM sale_payments p WHERE p.company_id=%s
            UNION ALL
            SELECT p.paid_date, 'Paid to supplier', p.mode, p.amount, p.created_at, s.company_name
            FROM purchase_payments p LEFT JOIN suppliers s ON s.supplier_id=p.supplier_id
            WHERE p.company_id=%s
            UNION ALL
            SELECT p.paid_date, 'Expense', p.mode, p.amount, p.created_at, COALESCE(NULLIF(e.payee,''), e.category)
            FROM expense_payments p JOIN expenses e ON e.expense_id=p.expense_id AND e.company_id=p.company_id
            WHERE p.company_id=%s
        ) AS all_payments
        ORDER BY paid_date DESC, created_at DESC LIMIT %s"""
    return _fetch_all(query, (company_id, company_id, company_id, limit))


def money_totals(company_id, month_start, day):
    """All money in and out till now, and what customers paid this month."""
    query = """
        SELECT
          (SELECT COALESCE(SUM(amount),0) FROM sale_payments WHERE company_id=%s) AS received,
          (SELECT COALESCE(SUM(amount),0) FROM purchase_payments WHERE company_id=%s) AS to_suppliers,
          (SELECT COALESCE(SUM(amount),0) FROM expense_payments WHERE company_id=%s) AS expenses,
          (SELECT COALESCE(SUM(CASE WHEN kind='Owner withdrawal' THEN -amount ELSE amount END),0)
             FROM capital_entries WHERE company_id=%s) AS capital,
          (SELECT COALESCE(SUM(amount),0) FROM sale_payments
             WHERE company_id=%s AND paid_date BETWEEN %s AND %s) AS received_month"""
    return _fetch_all(query, (company_id,) * 5 + (month_start, day))[0]