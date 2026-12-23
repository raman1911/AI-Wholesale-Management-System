import os
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

REQUIRED_SETTINGS = ["DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"]


def connect_db():
    missing = [name for name in REQUIRED_SETTINGS if os.getenv(name) is None]
    if missing:
        print(f"Database Config Error: missing in .env -> {', '.join(missing)}")
        return None

    try:
        return mysql.connector.connect(
            host=os.getenv("DB_HOST"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME"),
            port=int(os.getenv("DB_PORT", "3306")), 
            connect_timeout=5,
            use_pure=True,
        )

    except (mysql.connector.Error, ValueError) as error:
        print(f"Database Connection Error: {error}")
        return None