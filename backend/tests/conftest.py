"""Shared fixtures. Tests use their own database, so your real one is never touched."""

import json
import os

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

from backend.config import CUTOFF
from backend.data.clean import clean
from backend.data.generate import generate
from backend.data.load import create_roles, load_tables
from backend.mcp_server import churn_model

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
            create_roles(conn)
        yield test_url
        admin.execute(f"DROP DATABASE {TEST_DB}")


@pytest.fixture
def db(loaded_db):
    """One connection per test. Anything the test writes is undone afterwards."""
    with psycopg.connect(loaded_db) as conn:
        yield conn
        conn.rollback()


@pytest.fixture(scope="session")
def tools_db(loaded_db):
    """Point every database login at the test database."""
    with pytest.MonkeyPatch.context() as patch:
        for name in ("DATABASE_URL", "READONLY_DATABASE_URL", "PROPOSER_DATABASE_URL"):
            patch.setenv(name, make_conninfo(os.environ[name], dbname=TEST_DB))
        yield loaded_db


@pytest.fixture(scope="session")
def trained(tools_db, tmp_path_factory):
    """Train the churn model on the test database. Returns the model and the held out rows."""
    model, test_rows = churn_model.train(churn_model.load_features(CUTOFF))
    path = tmp_path_factory.mktemp("model") / "churn_model.json"
    path.write_text(json.dumps(model))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(churn_model, "MODEL_PATH", path)
        yield model, test_rows


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def clean_actions(tools_db):
    """Remove the actions and audit lines a test has saved."""
    yield
    with psycopg.connect(tools_db) as admin:
        admin.execute("DELETE FROM actions")
        admin.execute("DELETE FROM audit_logs")
