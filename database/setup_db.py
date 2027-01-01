"""The whole database structure. Every CREATE TABLE in the project lives here.

Nothing here runs when the app starts. Apply it with:  python manage.py migrate
"""

MONEY = "decimal(12,2)"
QTY = "decimal(12,3)"          # allows fractions such as 2.5 kg

PK = "int NOT NULL AUTO_INCREMENT"
AUDIT = ["created_at timestamp NULL DEFAULT CURRENT_TIMESTAMP", "created_by int DEFAULT NULL"]
CHANGES = ["updated_at timestamp NULL DEFAULT NULL ON UPDATE CURRENT_TIMESTAMP", "updated_by int DEFAULT NULL"]


def table(key, columns, *extra, mutable=True):
    primary = [] if key is None else [f"{key} {PK}"]
    lines = primary + [c.strip() for c in columns.split(";") if c.strip()] + AUDIT + (CHANGES if mutable else [])
    return lines + ([f"PRIMARY KEY ({key})"] if key else []) + list(extra)


def without(lines, column):
    return [line for line in lines if line.split()[0] != column]


TABLES = {
    "companies": without(table("company_id", """company_name varchar(100) NOT NULL; owner_name varchar(100) NOT NULL;
        business_type varchar(100); gst_number varchar(100); phone varchar(20) NOT NULL; email varchar(100);
        address text NOT NULL; city varchar(50); state varchar(50); pincode varchar(10); industry varchar(50);
        gst_status varchar(20); pan_number varchar(10); country varchar(50) DEFAULT 'India';
        owner_mobile varchar(20); designation varchar(50); owner_email varchar(100); login_email varchar(100);
        is_active int DEFAULT 1"""), "created_by"),
    "users": table("user_id", """company_id int NOT NULL; username varchar(50); password varchar(100);
        role varchar(20); name varchar(100); phone varchar(20); email varchar(100); gender varchar(10);
        date_of_birth date; address varchar(255); city varchar(50); emergency_contact varchar(20);
        joining_date date; salary decimal(12,2); state varchar(50); country varchar(50); permissions text;
        first_name varchar(50); last_name varchar(50); alternate_number varchar(20); department varchar(50);
        designation varchar(50); employment_type varchar(30); reporting_manager varchar(100);
        payment_frequency varchar(20); payment_method varchar(30); login_email varchar(100);
        emergency_name varchar(100); notes varchar(1000); is_active int DEFAULT 1; photo mediumblob;
        failed_logins int DEFAULT 0; locked_until double DEFAULT 0; lockouts int DEFAULT 0;
        session_version int DEFAULT 0; email_verified int""", "UNIQUE KEY username (username)"),
    "suppliers": table("supplier_id", """company_id int NOT NULL; company_name varchar(100) NOT NULL;
        supplier_name varchar(100); brand_name varchar(255); phone varchar(20); email varchar(100);
        gst_number varchar(50); address text; city varchar(50); state varchar(50); category varchar(1000);
        product_names varchar(1000); supplier_type varchar(50); business_category varchar(50);
        website varchar(150); alternate_number varchar(20); whatsapp varchar(20); gst_status varchar(50);
        pan_number varchar(10); business_type varchar(50); address2 varchar(255); pincode varchar(10);
        country varchar(50); payment_terms varchar(50); credit_limit decimal(12,2); bank_name varchar(100);
        account_holder varchar(100); account_number varchar(30); ifsc varchar(11);
        opening_balance decimal(12,2); notes varchar(1000); is_active int DEFAULT 1"""),
    "customers": table("customer_id", f"""company_id int NOT NULL; name varchar(100) NOT NULL;
        phone varchar(20) NOT NULL DEFAULT ''; email varchar(100); customer_type varchar(30);
        shop_name varchar(150); gstin varchar(15); pan_number varchar(10); billing_address varchar(300);
        delivery_address varchar(300); price_category varchar(30); credit_limit {MONEY} DEFAULT 0;
        is_active int NOT NULL DEFAULT 1""", "UNIQUE KEY one_customer (company_id, name, phone)"),
    "products": table("product_id", f"""company_id int NOT NULL; product_name varchar(100) NOT NULL;
        category varchar(100); brand varchar(100); packaging_type varchar(20); purchase_price {MONEY};
        selling_price {MONEY}; stock_quantity {QTY} DEFAULT 0; minimum_stock {QTY} DEFAULT 0;
        sub_category varchar(50); unit_quantity {QTY}; unit_measure varchar(10);
        barcode varchar(50); hsn_code varchar(20); manufacturer varchar(100); origin varchar(50);
        model_number varchar(100); specifications text; retail_price {MONEY}; mrp {MONEY};
        direct_price {MONEY}; tax_rate decimal(5,2); tax_pricing varchar(30); warehouse varchar(100);
        rack varchar(50); track_expiry int; track_batch int; track_serial int; track_warranty int;
        notes varchar(1000); is_active int DEFAULT 1; opening_stock {QTY}; product_code varchar(50);
        maximum_stock {QTY}; warranty_months int; warranty_terms varchar(300)"""),
    "categories": table("category_id", """company_id int NOT NULL; name varchar(100) NOT NULL;
        parent varchar(100) NOT NULL DEFAULT ''; code varchar(20); description varchar(300); is_active int NOT NULL DEFAULT 1""",
        "UNIQUE KEY category_name (company_id, parent, name)"),
    "subcategories": table("subcategory_id", """company_id int NOT NULL; category_id int NOT NULL;
        name varchar(100) NOT NULL; code varchar(20); description varchar(300); is_active int NOT NULL DEFAULT 1""",
        "UNIQUE KEY subcategory_name (company_id, category_id, name)"),
    "brands": table("brand_id", """company_id int NOT NULL; name varchar(100) NOT NULL;
        is_active int NOT NULL DEFAULT 1""", "UNIQUE KEY brand_name (company_id, name)"),
    "packaging_types": table("packaging_type_id", """company_id int NOT NULL; name varchar(20) NOT NULL;
        symbol varchar(10); type_group varchar(30);
        factor decimal(14,4) NOT NULL DEFAULT 1;
        is_active int NOT NULL DEFAULT 1""", "UNIQUE KEY packaging_type_name (company_id, name)"),
    "measure_units": table("measure_unit_id", """company_id int NOT NULL; name varchar(20) NOT NULL;
        symbol varchar(10); unit_type varchar(30);
        is_active int NOT NULL DEFAULT 1""", "UNIQUE KEY measure_unit_name (company_id, name)"),
    "cancelled_bills": table("cancel_id", """company_id int NOT NULL; bill_number varchar(100) NOT NULL;
        customer_name varchar(100); total decimal(12,2); reason varchar(300); details longtext""", mutable=False),
    "warehouses": table("warehouse_id", """company_id int NOT NULL; name varchar(100) NOT NULL;
        code varchar(20) NOT NULL; address varchar(300); manager_id int; is_active int NOT NULL DEFAULT 1""",
        "UNIQUE KEY warehouse_name (company_id, name)", "UNIQUE KEY warehouse_code (company_id, code)"),
    "warehouse_locations": table("location_id", """company_id int NOT NULL; warehouse_id int NOT NULL;
        rack varchar(50) NOT NULL; note varchar(200);
        rack_code varchar(20); floor varchar(50)""",
        "UNIQUE KEY place_rack (company_id, warehouse_id, rack)"),
    "warehouse_stock": table("stock_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        warehouse_id int NOT NULL; quantity {QTY} NOT NULL""",
        "UNIQUE KEY one_place (company_id, product_id, warehouse_id)"),
    # racks in the product's other warehouses; its own warehouse's rack stays in products.rack
    "product_racks": table("place_id", """company_id int NOT NULL; product_id int NOT NULL;
        warehouse_id int NOT NULL; rack varchar(50)""",
        "UNIQUE KEY one_rack_each (company_id, product_id, warehouse_id)",
        "UNIQUE KEY one_product_each (company_id, warehouse_id, rack)"),
    "stock_holds": table("hold_id", f"""company_id int NOT NULL; product_id int NOT NULL; warehouse_id int NOT NULL;
        kind varchar(10) NOT NULL; quantity {QTY} NOT NULL; note varchar(300); released int NOT NULL DEFAULT 0"""),
    "stock_transfers": table("transfer_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        from_id int NOT NULL; to_id int NOT NULL; quantity {QTY} NOT NULL; note varchar(300);
        status varchar(10) NOT NULL DEFAULT 'Requested'"""),
    "stock_movements": table("movement_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        warehouse_id int NOT NULL; kind varchar(20) NOT NULL; quantity {QTY} NOT NULL; note varchar(300);
        move_date date NOT NULL""", mutable=False),
    "product_serials": table("serial_id", """company_id int NOT NULL; product_id int NOT NULL;
        serial_no varchar(100) NOT NULL; status varchar(20) NOT NULL DEFAULT 'In stock'; supplier_id int;
        bill_number varchar(50); sale_bill varchar(20)""",
        "UNIQUE KEY one_serial (company_id, product_id, serial_no)"),
    "batch_uses": table("use_id", f"""company_id int NOT NULL; batch_id int NOT NULL; product_id int NOT NULL;
        kind varchar(10) NOT NULL; bill_number varchar(50) NOT NULL; quantity {QTY} NOT NULL"""),
    "payment_methods": table("method_id", """company_id int NOT NULL; name varchar(30) NOT NULL;
        account varchar(4) NOT NULL DEFAULT 'Bank'; is_active int NOT NULL DEFAULT 1""",
        "UNIQUE KEY method_name (company_id, name)"),
    "customer_prices": table("price_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        customer_name varchar(100) NOT NULL; customer_phone varchar(20) NOT NULL DEFAULT ''; price {MONEY} NOT NULL""",
        "UNIQUE KEY one_price (company_id, product_id, customer_name, customer_phone)"),
    "sales": table("sale_id", f"""company_id int NOT NULL; product_id int NOT NULL; bill_number varchar(20);
        customer_name varchar(100); customer_phone varchar(20); quantity {QTY} NOT NULL;
        selling_price {MONEY} NOT NULL; total_amount {MONEY} NOT NULL; sale_date date NOT NULL; hsn_code varchar(20);
        gst_rate decimal(5,2); taxable_amount {MONEY}; gst_amount {MONEY}; tax_inclusive int; warehouse_id int;
        cost_price {MONEY}"""),
    "sale_bills": table(None, """company_id int NOT NULL; bill_number varchar(20) NOT NULL;
        customer_type varchar(30); shop_name varchar(150); address text; gstin varchar(15)""",
        "PRIMARY KEY (company_id, bill_number)"),
    "sale_payments": table("payment_id", f"""company_id int NOT NULL; bill_number varchar(20) NOT NULL;
        amount {MONEY} NOT NULL; mode varchar(30) NOT NULL; paid_date date NOT NULL"""),
    "purchases": table("purchase_id", f"""company_id int NOT NULL; supplier_id int; product_id int;
        bill_number varchar(50) NOT NULL; purchase_date date NOT NULL; quantity {QTY} NOT NULL;
        purchase_price {MONEY} NOT NULL; total_amount {MONEY} NOT NULL; warehouse_id int"""),
    "purchase_payments": table("payment_id", f"""company_id int NOT NULL; supplier_id int NOT NULL;
        bill_number varchar(50) NOT NULL; amount {MONEY} NOT NULL; paid_date date NOT NULL; mode varchar(30)"""),
    "purchase_orders": table("order_id", """expected_date date; company_id int NOT NULL; supplier_id int NOT NULL;
        order_date date NOT NULL; status varchar(20) NOT NULL DEFAULT 'Waiting'; bill_number varchar(50); discount_percent decimal(5,2);
        gst_percent decimal(5,2); delivery decimal(12,2); is_opening int"""),
    "purchase_order_items": table("item_id", f"""company_id int NOT NULL; order_id int NOT NULL;
        product_id int NOT NULL; product_name varchar(150) NOT NULL; packaging_type varchar(20);
        quantity {QTY} NOT NULL; received_quantity {QTY}; rate {MONEY}"""),
    "opening_bills": table(None, """company_id int NOT NULL; supplier_id int NOT NULL;
        bill_number varchar(50) NOT NULL""", "PRIMARY KEY (company_id, supplier_id)"),
    "hsn_codes": table(None, """company_id int NOT NULL; code varchar(8) NOT NULL; description varchar(200);
        gst_rate decimal(5,2); category varchar(20)""", "PRIMARY KEY (company_id, code)"),
    "bill_charges": table(None, f"""company_id int NOT NULL; kind varchar(10) NOT NULL; party_id int NOT NULL;
        bill_number varchar(50) NOT NULL; delivery {MONEY}; gst {MONEY}; discount {MONEY}""",
        "PRIMARY KEY (company_id, kind, party_id, bill_number)"),
    "returns": table("return_id", f"""company_id int NOT NULL; kind varchar(10) NOT NULL; party_id int NOT NULL;
        bill_number varchar(50) NOT NULL; product_id int NOT NULL; quantity {QTY} NOT NULL;
        amount {MONEY} NOT NULL; reason varchar(200); return_date date NOT NULL; warehouse_id int"""),
    "supplier_prices": table("price_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        supplier_id int NOT NULL; purchase_price {MONEY}; price_date date NOT NULL""", mutable=False),
    "price_history": table("history_id", f"""company_id int NOT NULL; product_id int NOT NULL;
        purchase_price {MONEY}; selling_price {MONEY};
        changed_date timestamp NULL DEFAULT CURRENT_TIMESTAMP""", mutable=False),
    "capital_entries": table("entry_id", f"""company_id int NOT NULL; kind varchar(30) NOT NULL;
        person varchar(100); amount {MONEY} NOT NULL; mode varchar(30); note varchar(300);
        entry_date date NOT NULL"""),
    "expenses": table("expense_id", f"""company_id int NOT NULL; category varchar(40) NOT NULL;
        sub_type varchar(40); payee varchar(100); amount {MONEY} NOT NULL; expense_date date NOT NULL;
        note varchar(300); recurring int NOT NULL DEFAULT 0; series_id int; month_key char(7); anchor_day int;
        cancelled int NOT NULL DEFAULT 0; cancel_reason varchar(200)""",
        "UNIQUE KEY one_a_month (series_id, month_key)"),
    "expense_payments": table("payment_id", f"""company_id int NOT NULL; expense_id int NOT NULL;
        amount {MONEY} NOT NULL; mode varchar(30) NOT NULL; paid_date date NOT NULL"""),
    "record_logs": table("log_id", """company_id int NOT NULL; kind varchar(20) NOT NULL; item_id int NOT NULL;
        changed_by varchar(100); details text; changed_at timestamp NULL DEFAULT CURRENT_TIMESTAMP""", mutable=False),
    "employee_logs": table("log_id", """company_id int NOT NULL; user_id int NOT NULL; changed_by varchar(100);
        details text; changed_at timestamp NULL DEFAULT CURRENT_TIMESTAMP""", mutable=False),
    "login_history": table("log_id", """company_id int NOT NULL; user_id int NOT NULL; username varchar(50);
        event varchar(30) NOT NULL; session_id varchar(32); device varchar(200); ip varchar(45)""", mutable=False),
    "auth_codes": table("code_id", """company_id int NOT NULL; user_id int NOT NULL; purpose varchar(10) NOT NULL;
        code_hash char(64) NOT NULL; expires_at double NOT NULL; attempts int NOT NULL DEFAULT 0;
        used int NOT NULL DEFAULT 0""", mutable=False),
    "saved_reports": table("report_id", """company_id int NOT NULL; title varchar(150); saved_by varchar(100);
        pdf longblob; saved_at timestamp NULL DEFAULT CURRENT_TIMESTAMP""", mutable=False),
    "festivals": table("festival_id", """company_id int NOT NULL; festival_date date NOT NULL;
        name varchar(100) NOT NULL""", "UNIQUE KEY one_festival (company_id, festival_date, name)"),
    "notification_reads": table("read_id", """company_id int NOT NULL; user_id int NOT NULL;
        alert_key varchar(120) NOT NULL""", "UNIQUE KEY one_read (company_id, user_id, alert_key)", mutable=False),
    "notification_hidden": table("hidden_id", """company_id int NOT NULL; user_id int NOT NULL;
        category varchar(40) NOT NULL""", "UNIQUE KEY one_hidden (company_id, user_id, category)", mutable=False),
    "attendance": table("attendance_id", """company_id int NOT NULL; user_id int NOT NULL; work_date date NOT NULL;
        status varchar(12) NOT NULL; check_in varchar(5); check_out varchar(5); note varchar(200)""",
        "UNIQUE KEY one_day (company_id, user_id, work_date)"),
    "holidays": table("holiday_id", """company_id int NOT NULL; holiday_date date NOT NULL;
        name varchar(100) NOT NULL""", "UNIQUE KEY one_holiday (company_id, holiday_date)", mutable=False),
    "leave_requests": table("leave_id", """company_id int NOT NULL; user_id int NOT NULL;
        leave_type varchar(20) NOT NULL; from_date date NOT NULL; to_date date NOT NULL; days int NOT NULL;
        reason varchar(300); status varchar(12) NOT NULL DEFAULT 'Pending'; decision_note varchar(300)"""),
    "payroll": table("payroll_id", f"""company_id int NOT NULL; user_id int NOT NULL; month_key char(7) NOT NULL;
        basic {MONEY} NOT NULL; unpaid_days decimal(5,1) NOT NULL DEFAULT 0; allowance {MONEY} NOT NULL DEFAULT 0;
        deduction {MONEY} NOT NULL DEFAULT 0; net {MONEY} NOT NULL; status varchar(10) NOT NULL DEFAULT 'Draft';
        paid_date date; mode varchar(30)""", "UNIQUE KEY one_slip (company_id, user_id, month_key)"),
    "payment_failures": table("failure_id", f"""company_id int NOT NULL; kind varchar(10) NOT NULL;
        payment_id int NOT NULL; bill_number varchar(50) NOT NULL; amount {MONEY} NOT NULL; mode varchar(30);
        reason varchar(300) NOT NULL; failed_date date NOT NULL""",
        "UNIQUE KEY one_failure (company_id, kind, payment_id)", mutable=False),
    "bank_cleared": table("cleared_id", """company_id int NOT NULL; account_id int NOT NULL;
        entry_key varchar(40) NOT NULL; cleared_date date NOT NULL""",
        "UNIQUE KEY one_cleared (company_id, account_id, entry_key)", mutable=False),
    "backup_settings": table("setting_id", """company_id int NOT NULL; frequency varchar(10) NOT NULL DEFAULT 'Off';
        keep_count int NOT NULL DEFAULT 7; last_run datetime""", "UNIQUE KEY one_company (company_id)"),
    "demand_prediction_history": table("prediction_id", f"""company_id int NOT NULL; product_id int;
        forecast_date date; predicted_quantity {QTY}""", mutable=False),
    "sales_prediction_history": table("prediction_id", f"""company_id int NOT NULL; product_id int;
        prediction_date date; quantity {QTY}; selling_price {MONEY}; predicted_sales {MONEY}""", mutable=False),
}

# targets of the two-column foreign keys
UNIQUE_KEYS = [("products", "company_id, product_id"), ("suppliers", "company_id, supplier_id"),
               ("users", "company_id, user_id"), ("expenses", "company_id, expense_id"),
               ("purchase_orders", "company_id, order_id")]

INDEXES = {
    "companies": ["login_email", "email"],
    "users": ["company_id, role", "login_email"],
    "suppliers": ["company_id, company_name"],
    "products": ["company_id, product_name"],
    "sales": ["company_id, bill_number", "company_id, sale_date", "company_id, product_id",
              "company_id, customer_phone"],
    "sale_payments": ["company_id, bill_number", "company_id, paid_date"],
    "purchases": ["company_id, supplier_id, bill_number", "company_id, bill_number",
                  "company_id, product_id", "company_id, purchase_date"],
    "purchase_payments": ["company_id, supplier_id, bill_number"],
    "purchase_orders": ["company_id, status"],
    "batch_uses": ["company_id, batch_id", "company_id, bill_number"],
    "purchase_order_items": ["company_id, order_id"],
    "returns": ["company_id, kind, party_id, bill_number"],
    "supplier_prices": ["company_id, product_id"],
    "price_history": ["company_id, product_id", "product_id, history_id"],
    "capital_entries": ["company_id, entry_date"],
    "expenses": ["company_id, expense_date", "company_id, sub_type"],
    "expense_payments": ["company_id, expense_id"],
    "record_logs": ["company_id, kind, item_id"],
    "employee_logs": ["company_id, user_id"],
    "login_history": ["company_id, user_id"],
    "auth_codes": ["user_id, purpose"],
}

# (table, columns, parent table, parent columns). Two columns means both rows must be of the same company.
FOREIGN_KEYS = [(name, "company_id", "companies", "company_id") for name in TABLES if name != "companies"]


def _link(parent, key, *children):
    FOREIGN_KEYS.extend((child, f"company_id, {key}", parent, f"company_id, {key}") for child in children)


_link("products", "product_id", "sales", "purchases", "returns", "price_history", "supplier_prices",
      "purchase_order_items", "demand_prediction_history", "sales_prediction_history")
_link("suppliers", "supplier_id", "purchases", "purchase_payments", "purchase_orders", "opening_bills",
      "supplier_prices")
_link("purchase_orders", "order_id", "purchase_order_items")
_link("expenses", "expense_id", "expense_payments")
_link("users", "user_id", "employee_logs")
FOREIGN_KEYS.append(("sale_payments", "company_id, bill_number", "sale_bills", "company_id, bill_number"))


def create_sql(name):
    return f"CREATE TABLE IF NOT EXISTS `{name}` ({', '.join(TABLES[name])})"