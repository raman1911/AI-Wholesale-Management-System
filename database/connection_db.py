import mysql.connector

def connect_db():
    try:
        return mysql.connector.connect(
            host="localhost",
            user="root",
            password="Neeti_2004@RT",
            database="wholesale_management",
            connect_timeout=5
        )
    
    except mysql.connector.Error as error:
        print(f"Database Connection Error: {error}")
        return None
