import base64
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402

PASSWORD = "test-password-only"


def basic_auth(username="admin", password=PASSWORD):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = str(tmp_path / "crm.db")
    monkeypatch.setenv("DB_PATH", path)  # for subprocesses
    monkeypatch.setattr(config, "DB_PATH", path)
    with open(os.path.join(ROOT, "schema.sql")) as schema, sqlite3.connect(path) as conn:
        conn.executescript(schema.read())
    return path


@pytest.fixture
def client(db_path, monkeypatch):
    import app as app_module
    import auth

    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.delenv("APP_USERNAME", raising=False)
    auth.reset_failures()
    return app_module.app.test_client()
