"""Shared fixtures. Tests use their own database, so your real one is never touched."""

import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

from backend.data.clean import clean
from backend.data.generate import generate
from backend.data.load import load_tables

TEST_DB = "loan_retention_test"


@pytest.fixture(scope="session")
def data():
    return generate()


@pytest.fixture(scope="session")
def cleaned(data):
    return clean(data.raw)


@pytest.fixture(scope="session")
def loaded_db(cleaned):
    """A fresh test database with the cleaned rows in it. Returns its connection string."""
    load_dotenv()
    main_url = os.environ["DATABASE_URL"]
    test_url = make_conninfo(main_url, dbname=TEST_DB)
    with psycopg.connect(main_url, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB}")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
        with psycopg.connect(test_url) as conn:
            load_tables(conn, cleaned[0])
        yield test_url
        admin.execute(f"DROP DATABASE {TEST_DB}")


@pytest.fixture
def db(loaded_db):
    """One connection per test. Anything the test writes is undone afterwards."""
    with psycopg.connect(loaded_db) as conn:
        yield conn
        conn.rollback()
