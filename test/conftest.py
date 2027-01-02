"""Shared test setup. Tests can never reach the database named in DB_NAME."""
import os
import uuid

import mysql.connector
import pytest
from dotenv import load_dotenv

load_dotenv()
LIVE_DB = os.getenv("DB_NAME") or ""
TEST_DB = os.getenv("TEST_DB_NAME") or ""
SAFE = "test" in TEST_DB.lower() and TEST_DB != LIVE_DB
# set before any app module connects, so a mistake in a test cannot touch live data
os.environ["DB_NAME"] = TEST_DB if SAFE else "swm_tests_disabled"


def server():
    return mysql.connector.connect(host=os.getenv("DB_HOST"), user=os.getenv("DB_USER"),
                                   password=os.getenv("DB_PASSWORD"), port=int(os.getenv("DB_PORT", "3306")),
                                   use_pure=True, autocommit=True)


@pytest.fixture
def make_database(monkeypatch):
    """make_database() creates an empty temporary database and returns its name. All are dropped afterwards."""
    if not SAFE:
        pytest.skip("Set TEST_DB_NAME in .env to a name containing 'test' (not DB_NAME) to run database tests.")
    from database import connection_db
    admin = server()
    cursor = admin.cursor()
    made = []

    def make():
        name = f"{TEST_DB}_{uuid.uuid4().hex[:8]}"
        cursor.execute(f"CREATE DATABASE `{name}`")
        made.append(name)
        return name

    monkeypatch.setattr(connection_db, "_pool", None)
    from database import core_db
    while not core_db._idle.empty():
        core_db._idle.get_nowait().close()
    yield make
    for name in made:
        cursor.execute(f"DROP DATABASE `{name}`")
    cursor.close()
    admin.close()


@pytest.fixture
def database(make_database, monkeypatch):
    """An empty temporary database that the app is connected to."""
    name = make_database()
    monkeypatch.setenv("DB_NAME", name)
    return name