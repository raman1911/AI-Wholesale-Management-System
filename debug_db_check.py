import os
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

conn = mysql.connector.connect(
    host=os.getenv('DB_HOST'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASSWORD'),
    database=os.getenv('DB_NAME'),
    connect_timeout=5,
    use_pure=True,
)
cur = conn.cursor(dictionary=True)

for table, cols in [
    ('products', 'product_id, product_name, company_id'),
    ('dealers', 'dealer_id, dealer_name, company_id'),
    ('purchases', 'purchase_id, bill_number, company_id, dealer_id, product_id'),
]:
    cur.execute(f'SELECT {cols} FROM {table} ORDER BY 1 LIMIT 10')
    print(f'-- {table} --')
    for row in cur.fetchall():
        print(row)

print('--- counts ---')
for table in ['products', 'dealers', 'purchases']:
    cur.execute(f'SELECT COUNT(*) AS c FROM {table}')
    print(table, cur.fetchone()['c'])

cur.close()
conn.close()
