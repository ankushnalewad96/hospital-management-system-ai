import os

import pytest

from hms import create_app
from hms.auth import limiter
from hms.config import TestConfig

PG_URL = os.environ.get("HMS_TEST_DATABASE_URL", "")


def _fresh_pg_schema(url, connect):
    conn = connect(url)
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")
    conn.commit()
    conn.close()


@pytest.fixture
def app():
    limiter.reset()
    if PG_URL:
        # Real PostgreSQL: use psycopg if installed, else the test-only wire-protocol shim
        try:
            import psycopg  # noqa: F401
            connect = None
        except ImportError:
            from tests.pg_shim import connect
        _fresh_pg_schema(PG_URL, connect or (lambda u: __import__("psycopg").connect(u)))
        return create_app(TestConfig, DATABASE_URL=PG_URL, PG_CONNECT=connect)
    return create_app(TestConfig)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(client):
    def _login(username, password="Demo@12345"):
        r = client.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.json
        return {"Authorization": "Bearer " + r.json["token"]}
    return _login


@pytest.fixture
def admin(login):
    return login("admin", "Admin@12345")
