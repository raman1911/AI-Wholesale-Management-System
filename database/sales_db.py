from .connection_db import connect_db

# Get All Sales Orders
def get_sales_orders(company_id, search=None):
    query = """
    SELECT s.sale_id, s.product_id, s.bill_number, s.sale_date, s.quantity, s.selling_price, s.total_amount, s.customer_name, s.customer_phone, pr.product_name, s.created_date
    FROM sales s
    LEFT JOIN products pr
    ON s.product_id = pr.product_id
    WHERE s.company_id = %s
    """

    params = [company_id]

    if search:
        query += """
        AND (
            s.bill_number LIKE %s
            OR s.customer_name LIKE %s
            OR s.customer_phone LIKE %s
            OR pr.product_name LIKE %s
        )
        """

        like_search = f"%{search}%"

        params.extend(
            [
                like_search,
                like_search,
                like_search,
                like_search
            ]
        )

    query += """ORDER BY s.sale_id DESC"""

    conn = connect_db()

    if conn is None:
        return []

    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(query, params)
        return cursor.fetchall() or []

    except Exception as error:
        print("Sales Fetch Error:", error)
        return []

    finally:
        cursor.close()
        conn.close()

# Add New Sale
def add_sale(company_id, product_id, customer_name, customer_phone, quantity, selling_price, sale_date):
    conn = connect_db()

    if conn is None:
        return None

    cursor = conn.cursor()

    try:
        # Check available stock
        cursor.execute(
            """
            SELECT stock_quantity FROM products
            WHERE product_id=%s AND company_id=%s
            """,
            (product_id, company_id)
        )

        product = cursor.fetchone()

        if product is None:
            return None

        current_stock = int(product[0])

        if quantity > current_stock:
            return "INSUFFICIENT_STOCK"

        # Calculate amount
        total_amount = (quantity * selling_price)

        # Insert sale
        cursor.execute(
            """
            INSERT INTO sales
            ( company_id, product_id, customer_name, customer_phone, quantity, selling_price, total_amount, sale_date)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            ( company_id, product_id, customer_name, customer_phone, quantity, selling_price, total_amount, sale_date)
        )

        sale_id = cursor.lastrowid

        # Generate Bill Number
        bill_number = (f"BILL.S{sale_id:04d}")

        cursor.execute(
            """
            UPDATE sales
            SET bill_number=%s
            WHERE sale_id=%s
            """,
            (bill_number, sale_id)
        )

        # Reduce Stock
        cursor.execute(
            """
            UPDATE products
            SET stock_quantity =
            stock_quantity - %s
            WHERE product_id=%s
            AND company_id=%s
            """,
            (quantity, product_id, company_id)
        )

        conn.commit()

        return {
            "sale_id": sale_id,
            "bill_number": bill_number,
            "total_amount": total_amount
        }

    except Exception as error:
        conn.rollback()
        print("Sales Insert Error:", error)
        return None

    finally:
        cursor.close()
        conn.close()

# Fetch Sales Data For ML Models
def get_sales_data_for_ml(company_id):
    query = """
    SELECT
        sales.sale_id,
        sales.product_id,
        sales.quantity,
        sales.selling_price,
        sales.total_amount,
        sales.sale_date,
        products.product_name
    FROM sales
    JOIN products
    ON sales.product_id = products.product_id
    WHERE sales.company_id = %s
    ORDER BY sales.sale_date
    """

    conn = connect_db()

    if conn is None:
        return []

    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(query, (company_id))
        return cursor.fetchall() or []

    except Exception as error:
        print("ML Sales Data Fetch Error:", error)
        return []

    finally:
        cursor.close()
        conn.close()