import pytest

from hms import create_app
from hms.config import TestConfig


@pytest.fixture
def app():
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
