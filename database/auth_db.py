import hashlib
import mysql.connector
from .connection_db import connect_db
from .utils_db import _fetch_one

# Secure Password Hashing
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def register_company(company_name, owner_name, business_type, gst_number, phone, email, address, city, state, pincode,  username, password):

    # Duplicate Company Name
    if _fetch_one(
        "SELECT company_id FROM company WHERE company_name=%s", (company_name,)
    ):
        return False, "Company name already exists"

    # Duplicate Username
    if _fetch_one(
        "SELECT user_id FROM users WHERE username=%s", (username,)
    ):
        return False, "Username already exists"

    # Duplicate Email
    if email:
        if _fetch_one(
            "SELECT company_id FROM company WHERE email=%s", (email,)
        ):
            return False, "Email already registered"

    # Duplicate GST (Only if entered)
    if gst_number:
        if _fetch_one(
            "SELECT company_id FROM company WHERE gst_number=%s",
            (gst_number,)
        ):
            return False, "GST Number already registered"

    conn = connect_db()

    if conn is None:
        return False, "Database connection failed"

    cursor = conn.cursor()

    try:
        # Insert Company
        company_query = """
        INSERT INTO company
        (company_name, owner_name, business_type, gst_number, phone, email, address, city, state, pincode)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """

        cursor.execute(
            company_query,
            (company_name, owner_name, business_type, gst_number if gst_number else None, phone, email, address, city, state, pincode)
        )

        # Get newly created company id
        company_id = cursor.lastrowid

        # Insert Admin User
        user_query = """
        INSERT INTO users
        (company_id, username, password, role)
        VALUES (%s,%s,%s,%s)
        """

        cursor.execute(
            user_query,
            (company_id, username, hash_password(password), "Admin")
        )

        # Save both inserts together
        conn.commit()
        return True, "Company registered successfully"

    except mysql.connector.Error as error:

        # Undo changes if any error occurs
        conn.rollback()
        print("Registration Error:", error)
        return False, "Registration failed"

    finally:
        cursor.close()
        conn.close()

def login_user(username, password):
    conn = connect_db()

    if conn is None:
        return None

    cursor = conn.cursor(dictionary=True)

    try:
        query = """
        SELECT user_id, company_id, username, password, role
        FROM users
        WHERE username = %s
        """

        cursor.execute( query, (username,))
        user = cursor.fetchone()

        if user:
            if user["password"] == hash_password(password):
                user.pop("password")
                return user

        return None

    except mysql.connector.Error as error:
        print("Login Error:", error)
        return None

    finally:
        cursor.close()
        conn.close()