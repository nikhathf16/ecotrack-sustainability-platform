import re

import pytest

from app.config import get_settings
from app.core.rate_limit import clear_login_failures
from app.core.security import hash_token
from app.database import dependencies as database_dependencies
from app.models.session import AuthSession
from app.models.user import User

PASSWORD = "Sustainable1!"


def get_csrf(client):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["data"]["csrf_token"]


def test_successful_registration(client):
    csrf_token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 201
    body = response.json()["data"]
    assert body["email"] == "aarav@example.com"
    assert "password_hash" not in body
    db = database_dependencies.SessionLocal()
    try:
        stored_user = db.query(User).filter(User.email == "aarav@example.com").one()
        assert stored_user.password_hash.startswith("$argon2id$")
        assert stored_user.password_hash != PASSWORD
    finally:
        db.close()


def test_duplicate_email_rejected(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    first = client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token})
    assert first.status_code == 201

    csrf_token = get_csrf(client)
    second = client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token})
    assert second.status_code == 409


def test_email_is_normalized_before_storage(client):
    csrf_token = get_csrf(client)
    first = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": "Aarav@Example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert first.status_code == 201
    assert first.json()["data"]["email"] == "aarav@example.com"

    csrf_token = get_csrf(client)
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Another User", "email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert duplicate.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"full_name": "A", "email": "bad", "password": "weak"},
        {"full_name": "Aarav Sharma", "email": "not-an-email", "password": PASSWORD},
    ],
)
def test_invalid_registration_rejected(client, payload):
    csrf_token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 422
    assert "weakpassword" not in response.text


def test_weak_password_is_rejected(client):
    csrf_token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": "weakpassword"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 422
    assert "weakpassword" not in response.text


def test_successful_login_and_current_user(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201

    csrf_token = get_csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 200

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["data"]["email"] == "aarav@example.com"


def test_incorrect_login_credentials(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201

    csrf_token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "aarav@example.com", "password": "WrongPassword1!"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 401


def test_unknown_email_is_rejected_safely(client):
    csrf_token = get_csrf(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "unknown@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_replaces_existing_session(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201
    old_token = client.cookies.get("ecotrack_session")

    csrf_token = get_csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 200
    new_token = client.cookies.get("ecotrack_session")
    assert new_token and new_token != old_token

    db = database_dependencies.SessionLocal()
    try:
        assert db.query(AuthSession).filter(
            AuthSession.session_token_hash == hash_token(old_token)
        ).first() is None
    finally:
        db.close()

    client.cookies.set("ecotrack_session", old_token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_prevents_dashboard_access(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201

    dashboard = client.get("/dashboard", follow_redirects=False)
    assert dashboard.status_code == 200

    csrf_token = get_csrf(client)
    response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert response.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    assert "ecotrack_session" not in client.cookies


def test_dashboard_requires_authentication(client):
    response = client.get("/dashboard", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_inactive_user_cannot_access_dashboard_or_login(client):
    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201

    db = database_dependencies.SessionLocal()
    try:
        user = db.query(User).filter(User.email == "aarav@example.com").one()
        user.is_active = False
        db.commit()
    finally:
        db.close()

    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    csrf_token = get_csrf(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login.status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_cannot_access_browser_or_api(client):
    from datetime import datetime, timedelta, timezone

    csrf_token = get_csrf(client)
    payload = {"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload, headers={"X-CSRF-Token": csrf_token}).status_code == 201

    db = database_dependencies.SessionLocal()
    try:
        session = db.query(AuthSession).one()
        session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()

    assert client.get("/dashboard", follow_redirects=False).status_code == 303
    assert client.get("/api/v1/auth/me").status_code == 401


def test_browser_registration_login_dashboard_and_logout(client):
    register_page = client.get("/register")
    assert register_page.status_code == 200
    register_csrf = re.search(r'name="csrf_token" value="([^"]+)"', register_page.text).group(1)
    registration = client.post(
        "/register",
        data={
            "csrf_token": register_csrf,
            "full_name": "Aarav Sharma",
            "email": "aarav@example.com",
            "password": PASSWORD,
        },
        follow_redirects=False,
    )
    assert registration.status_code == 303
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Welcome, Aarav Sharma" in dashboard.text

    logout_csrf = re.search(r'name="csrf_token" value="([^"]+)"', dashboard.text).group(1)
    logout = client.post("/logout", data={"csrf_token": logout_csrf}, follow_redirects=False)
    assert logout.status_code == 303
    assert logout.headers["location"] == "/"
    assert client.get("/dashboard", follow_redirects=False).status_code == 303

    login_page = client.get("/login")
    assert login_page.status_code == 200
    login_csrf = re.search(r'name="csrf_token" value="([^"]+)"', login_page.text).group(1)
    login = client.post(
        "/login",
        data={"csrf_token": login_csrf, "email": "aarav@example.com", "password": PASSWORD},
        follow_redirects=False,
    )
    assert login.status_code == 303
    assert "Welcome, Aarav Sharma" in client.get("/dashboard").text


def test_invalid_browser_registration_does_not_echo_password(client):
    page = client.get("/register")
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    password = "weakpassword"
    response = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Aarav Sharma",
            "email": "aarav@example.com",
            "password": password,
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert password not in response.text


def test_login_rate_limit_applies_to_api_and_browser(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_login_per_minute", 1)
    client_key = "testclient"
    clear_login_failures(client_key)
    try:
        csrf_token = get_csrf(client)
        first = client.post(
            "/api/v1/auth/login",
            json={"email": "unknown@example.com", "password": PASSWORD},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert first.status_code == 401

        page = client.get("/login")
        page_csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        second = client.post(
            "/login",
            data={"csrf_token": page_csrf, "email": "unknown@example.com", "password": PASSWORD},
            follow_redirects=False,
        )
        assert second.status_code == 429
    finally:
        clear_login_failures(client_key)


def test_state_changing_api_requires_valid_csrf(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD},
    )
    assert response.status_code == 403


def test_public_pages_and_health_smoke(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "healthy",
        "database": "connected",
        "rate_limiting": "available",
        "households": "available",
        "required_household_migration": None,
    }
    assert client.get("/").status_code == 200
    assert client.get("/register").status_code == 200
    assert client.get("/login").status_code == 200
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 200
    assert len(csrf.json()["data"]["csrf_token"]) >= 32
    assert "ecotrack_csrf" in client.cookies
    assert client.get("/api/v1/auth/me").status_code == 401


def test_auth_cookie_is_http_only_and_secure_when_configured(client, monkeypatch):
    csrf_token = get_csrf(client)
    monkeypatch.setattr(get_settings(), "cookie_secure", True)
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Aarav Sharma", "email": "aarav@example.com", "password": PASSWORD},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 201
    session_cookie = next(
        cookie for cookie in response.headers.get_list("set-cookie")
        if cookie.startswith("ecotrack_session=")
    )
    assert "httponly" in session_cookie.lower()
    assert "secure" in session_cookie.lower()
    assert "samesite=lax" in session_cookie.lower()
