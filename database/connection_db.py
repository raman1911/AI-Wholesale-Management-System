import os
import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

load_dotenv()

REQUIRED_SETTINGS = ["DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"]


_pool = None     # open connections are reused, which is much faster than reconnecting


def connect_db():
    global _pool
    missing = [name for name in REQUIRED_SETTINGS if os.getenv(name) is None]
    if missing:
        print(f"Database Config Error: missing in .env -> {', '.join(missing)}")
        return None

    try:
        config = dict(
            host=os.getenv("DB_HOST"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME"),
            port=int(os.getenv("DB_PORT", "3306")), 
            connect_timeout=5,
            use_pure=True,
        )
        if _pool is None:
            _pool = pooling.MySQLConnectionPool(pool_name="swm", pool_size=5, **config)
        try:
            return _pool.get_connection()       # close() hands it back to the pool
        except pooling.PoolError:               # all busy, so open one extra
            return mysql.connector.connect(**config)

    except (mysql.connector.Error, ValueError) as error:
        print(f"Database Connection Error: {error}")
        return None


def open_connection():
    """A direct connection for core_db, which keeps and reuses it itself.
    Unlike a pooled one, giving it back needs no extra trips to the server.
    autocommit lets a single read finish without a separate COMMIT."""
    if any(os.getenv(name) is None for name in REQUIRED_SETTINGS):
        print("Database Config Error: database settings are missing in .env")
        return None
    try:
        return mysql.connector.connect(
            host=os.getenv("DB_HOST"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"),
            database=os.getenv("DB_NAME"), port=int(os.getenv("DB_PORT", "3306")),
            connect_timeout=5, use_pure=True, autocommit=True)
    except (mysql.connector.Error, ValueError) as error:
        print(f"Database Connection Error: {error}")
        return None