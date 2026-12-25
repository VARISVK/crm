import pytest
from conftest import basic_auth

import auth

PROTECTED = [
    ("get", "/"),
    ("get", "/api/customers"),
    ("post", "/api/customers"),
    ("delete", "/api/customers/1"),
    ("get", "/api/informed-customers"),
    ("post", "/api/import-excel"),
    ("post", "/api/commit-import"),
    ("post", "/api/trigger-notifications"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_routes_require_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_wrong_password_rejected(client):
    response = client.get("/api/customers", headers=basic_auth(password="wrong"))
    assert response.status_code == 401


def test_correct_password_accepted(client):
    assert client.get("/api/customers", headers=basic_auth()).status_code == 200


@pytest.mark.parametrize("password", ["", "short"])
def test_fails_closed_without_strong_password(client, monkeypatch, password):
    monkeypatch.setenv("APP_PASSWORD", password)
    response = client.get("/api/customers", headers=basic_auth(password=password))
    assert response.status_code == 503


@pytest.mark.parametrize(
    "header", [{"Sec-Fetch-Site": "cross-site"}, {"Origin": "https://evil.example"}]
)
def test_cross_site_requests_blocked(client, header):
    response = client.post("/api/trigger-notifications", headers={**basic_auth(), **header})
    assert response.status_code == 403


def test_trigger_rejects_get(client):
    response = client.get("/api/trigger-notifications", headers=basic_auth())
    assert response.status_code == 405


def test_repeated_failures_are_throttled(client):
    for _ in range(auth.MAX_FAILURES):
        client.get("/", headers=basic_auth(password="wrong"))
    assert client.get("/", headers=basic_auth()).status_code == 429
