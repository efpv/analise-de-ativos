from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.services.fii_auth_service import (
    FiiAuthAlreadyInitializedError,
    FiiAuthService,
    FiiInvalidCredentialsError,
)
from app.tests.fii_fakes import FakeFiiFirestoreClient
from src.fii.config import load_fii_settings
from src.fii.repository import FiiRepository

PASSWORD = "correct horse battery staple 2026"


def _auth_service(fake: FakeFiiFirestoreClient, now_fn=None) -> FiiAuthService:
    settings = load_fii_settings(
        env={"GOOGLE_CLOUD_PROJECT": "project-test"},
        resolve_adc_project=False,
    )
    return FiiAuthService(
        repository_factory=lambda: FiiRepository(
            settings,
            client=fake,
        ),
        now_fn=now_fn,
    )


def test_account_is_created_once_and_password_is_hashed():
    fake = FakeFiiFirestoreClient()
    service = _auth_service(fake)

    assert service.has_account() is False
    session = service.create_account("Erick", PASSWORD)
    stored = fake.data["fii_autenticacao/owner"]

    assert service.has_account() is True
    assert stored["username"] == "erick"
    assert stored["password_hash"] != PASSWORD
    assert "password" not in stored
    assert service.verify_session(session) == "erick"
    with pytest.raises(FiiAuthAlreadyInitializedError):
        service.create_account("other", PASSWORD)


def test_login_rejects_bad_credentials_and_session_expires():
    fake = FakeFiiFirestoreClient()
    now = [datetime(2026, 12, 20, tzinfo=timezone.utc)]
    service = _auth_service(fake, now_fn=lambda: now[0])
    service.create_account("erick", PASSWORD)

    with pytest.raises(FiiInvalidCredentialsError):
        service.login("erick", "wrong password value")

    session = service.login("ERICK", PASSWORD)
    assert service.verify_session(session) == "erick"
    now[0] += timedelta(hours=13)
    assert service.verify_session(session) is None


def test_setup_login_and_protected_actions_use_session_and_csrf(monkeypatch):
    fake = FakeFiiFirestoreClient()
    monkeypatch.setattr(routes, "fii_auth_service", _auth_service(fake))
    started = []
    monkeypatch.setattr(
        routes,
        "cash_yield_service",
        SimpleNamespace(
            start=lambda tickers=None: started.append(tickers),
            status=lambda: (False, 0, 0, None),
        ),
    )
    client = TestClient(app, base_url="https://testserver")

    setup_page = client.get("/gerarlista")
    assert setup_page.status_code == 200
    assert 'data-mode="setup"' in setup_page.text
    csrf = client.cookies.get("fii_csrf")

    denied = client.post("/api/v1/cash-yield/refresh")
    assert denied.status_code == 401

    created = client.post(
        "/api/v1/auth/setup",
        headers={"X-CSRF-Token": csrf},
        json={
            "username": "Erick",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
        },
    )
    assert created.status_code == 200
    assert client.cookies.get("fii_session")
    cookie = created.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie

    protected_page = client.get("/gerarlista")
    assert protected_page.status_code == 200
    assert "Atualizar base de FIIs" in protected_page.text
    assert 'id="fii-refresh-token"' not in protected_page.text
    assert 'id="fii-auth-logout"' in protected_page.text

    csrf = client.cookies.get("fii_csrf")
    blocked_csrf = client.post("/api/v1/cash-yield/refresh")
    assert blocked_csrf.status_code == 403
    refreshed = client.post(
        "/api/v1/cash-yield/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert refreshed.status_code == 202
    assert started == [None]

    logged_out = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf},
    )
    assert logged_out.status_code == 200
    login_page = client.get("/gerarlista")
    assert 'data-mode="login"' in login_page.text
    csrf = client.cookies.get("fii_csrf")
    invalid_login = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"username": "erick", "password": "incorrect password 123"},
    )
    assert invalid_login.status_code == 401
    authenticated = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"username": "ERICK", "password": PASSWORD},
    )
    assert authenticated.status_code == 200
    assert "Atualizar base de FIIs" in client.get("/gerarlista").text


def test_fii_refresh_uses_login_session_without_operator_token(monkeypatch):
    fake = FakeFiiFirestoreClient()
    monkeypatch.setattr(routes, "fii_auth_service", _auth_service(fake))
    calls = []
    monkeypatch.setattr(
        routes,
        "fii_refresh_service",
        SimpleNamespace(
            start_refresh=lambda **kwargs: calls.append(kwargs) or {
                "run_id": "run-session",
                "status": "enfileirado",
                "modo": "incremental",
                "escopo": "piloto",
            },
        ),
    )
    client = TestClient(app, base_url="https://testserver")
    client.get("/gerarlista")
    csrf = client.cookies.get("fii_csrf")
    created = client.post(
        "/api/v1/auth/setup",
        headers={"X-CSRF-Token": csrf},
        json={
            "username": "erick",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
        },
    )
    assert created.status_code == 200

    csrf = client.cookies.get("fii_csrf")
    response = client.post(
        "/api/v1/fiis/refresh",
        headers={"X-CSRF-Token": csrf},
        json={"modo": "incremental", "escopo": "piloto"},
    )
    assert response.status_code == 202
    assert response.json()["run_id"] == "run-session"
    assert calls[0]["authenticated"] is True
    assert calls[0]["header_token"] is None


def test_setup_rejects_password_mismatch_and_short_password(monkeypatch):
    fake = FakeFiiFirestoreClient()
    monkeypatch.setattr(routes, "fii_auth_service", _auth_service(fake))
    client = TestClient(app, base_url="https://testserver")
    client.get("/gerarlista")
    csrf = client.cookies.get("fii_csrf")

    mismatch = client.post(
        "/api/v1/auth/setup",
        headers={"X-CSRF-Token": csrf},
        json={
            "username": "erick",
            "password": PASSWORD,
            "password_confirmation": "a different password",
        },
    )
    assert mismatch.status_code == 422

    short = client.post(
        "/api/v1/auth/setup",
        headers={"X-CSRF-Token": csrf},
        json={
            "username": "erick",
            "password": "short",
            "password_confirmation": "short",
        },
    )
    assert short.status_code == 422
    assert fake.data == {}
