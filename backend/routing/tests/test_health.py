import json

import pytest
from django.test import Client


@pytest.fixture
def client():
    return Client()


def test_health_returns_200(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/json")


def test_health_schema_is_minimal(client):
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "service": "routeguard-api"}


def test_health_does_not_leak_configuration(client, settings):
    settings.TOMTOM_API_KEY = "test-secret-value-not-real"
    raw = client.get("/api/health").content.decode()
    assert "test-secret-value-not-real" not in raw
    assert "TOMTOM" not in raw.upper()
    assert set(json.loads(raw)) == {"status", "service"}


def test_health_rejects_writes(client):
    assert client.post("/api/health").status_code == 405


def test_health_makes_no_outbound_requests(client, monkeypatch):
    import socket

    def blocked(*args, **kwargs):
        raise AssertionError("health check attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", blocked)
    assert client.get("/api/health").status_code == 200
