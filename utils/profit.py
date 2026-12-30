"""One definition of net sales and gross profit, used by the dashboard and the reports.

Net sales     = item amounts - bill discounts - customer returns
Cost of goods = (quantity sold - quantity returned) x current purchase price
Gross profit  = net sales - cost of goods
"""


def figures(start, end, lines, bills, returns, cost):
    sold = [x for x in lines if start <= x["sale_date"] <= end]
    back = [x for x in returns if start <= x["return_date"] <= end]
    net = (sum(float(x["total_amount"]) for x in sold)
           - sum(x["discount"] for x in bills if start <= x["sale_date"] <= end)
           - sum(float(x["amount"]) for x in back))
    goods = (sum(float(x["quantity"]) * cost.get(x["product_id"], 0) for x in sold)
             - sum(float(x["quantity"]) * cost.get(x["product_id"], 0) for x in back))
    return round(net, 2), round(net - goods, 2)