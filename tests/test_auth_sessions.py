"""Security and session management regression tests for v1.9.1 authentication."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import AuthAuditLog, User, UserSession
from app.security import login_rate_limiter


def _enable_api_auth(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("test-operator-api-key-at-least-32-chars"))
    login_rate_limiter.reset()


def test_initial_setup_argon2id_and_conflict(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        status_res = client.get("/api/auth/status")
        assert status_res.status_code == 200
        assert status_res.json()["needs_setup"] is True
        assert status_res.json()["authenticated"] is False

        # Weak password rejected
        weak_res = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "short"},
        )
        assert weak_res.status_code == 422

        # Valid initial setup succeeds and sets HttpOnly cookie
        setup_res = client.post(
            "/api/auth/setup",
            json={"username": "Admin", "password": "StrongPassword123!", "display_name": "Ops Admin"},
        )
        assert setup_res.status_code == 201
        body = setup_res.json()
        assert body["user"]["username"] == "admin"
        assert body["csrf_token"]
        set_cookie = setup_res.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie or "SameSite=Lax" in set_cookie

        # Second setup blocked with 409
        second_res = client.post(
            "/api/auth/setup",
            json={"username": "other", "password": "StrongPassword123!"},
        )
        assert second_res.status_code == 409

    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "admin").one()
        assert user.password_hash.startswith("$argon2id$")


def test_session_cookie_csrf_and_api_key_compatibility(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        setup_res = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "StrongPassword123!"},
        )
        csrf_token = setup_res.json()["csrf_token"]

        # Unauthenticated client rejected
        with TestClient(app) as anon:
            assert anon.get("/api/devices").status_code == 401

        # Authenticated via session cookie on GET
        assert client.get("/api/devices").status_code == 200

        # Mutating POST with session cookie without CSRF token -> 403
        no_csrf = client.post("/api/groups", json={"name": "noc-switches"})
        assert no_csrf.status_code == 403

        # Mutating POST with valid CSRF token -> 201
        with_csrf = client.post(
            "/api/groups",
            json={"name": "noc-switches"},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert with_csrf.status_code == 201

        # X-API-Key still works without cookies or CSRF token
        with TestClient(app) as api_client:
            res = api_client.post(
                "/api/groups",
                json={"name": "api-key-group"},
                headers={"X-API-Key": "test-operator-api-key-at-least-32-chars"},
            )
            assert res.status_code == 201


def test_remember_me_secure_cookie_and_session_revocation(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "StrongPassword123!"},
        )

    # HTTPS header triggers Secure cookie; remember_me=true grants 30d TTL
    with TestClient(app, base_url="https://testserver") as client2:
        login_res = client2.post(
            "/api/auth/login",
            json={"username": "admin", "password": "StrongPassword123!", "remember_me": True},
        )
        assert login_res.status_code == 200
        assert "Secure" in login_res.headers.get("set-cookie", "")
        csrf2 = login_res.json()["csrf_token"]

        sessions_res = client2.get("/api/auth/sessions")
        assert sessions_res.status_code == 200
        sessions = sessions_res.json()["sessions"]
        assert len(sessions) == 2
        other = next(s for s in sessions if not s["is_current"])
        current = next(s for s in sessions if s["is_current"])
        assert current["remember_me"] is True

        # Revoke other session
        rev_res = client2.delete(
            f"/api/auth/sessions/{other['id']}",
            headers={"X-CSRF-Token": csrf2},
        )
        assert rev_res.status_code == 200
        assert rev_res.json()["revoked_current"] is False

        # Logout revokes current session
        out_res = client2.post("/api/auth/logout", headers={"X-CSRF-Token": csrf2})
        assert out_res.status_code == 200
        assert client2.get("/api/auth/me").status_code == 401


def test_expired_session_rejected(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "StrongPassword123!"},
        )
        with SessionLocal() as db:
            sess = db.query(UserSession).one()
            sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()

        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/devices").status_code == 401


def test_change_password_revokes_other_sessions_and_audit(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as c1:
        c1.post("/api/auth/setup", json={"username": "admin", "password": "StrongPassword123!"})
        with TestClient(app) as c2:
            l2 = c2.post("/api/auth/login", json={"username": "admin", "password": "StrongPassword123!", "remember_me": False})
            csrf2 = l2.json()["csrf_token"]
            cp = c2.post(
                "/api/auth/change-password",
                json={"current_password": "StrongPassword123!", "new_password": "NewStrongPassword456!"},
                headers={"X-CSRF-Token": csrf2},
            )
            assert cp.status_code == 200
            assert cp.json()["revoked_other_sessions"] == 1
            assert c2.get("/api/auth/me").status_code == 200

        # c1 session was revoked by password change
        assert c1.get("/api/auth/me").status_code == 401

        # Old password fails, new password succeeds
        with TestClient(app) as c3:
            assert c3.post("/api/auth/login", json={"username": "admin", "password": "StrongPassword123!"}).status_code == 401
            assert c3.post("/api/auth/login", json={"username": "admin", "password": "NewStrongPassword456!"}).status_code == 200

    with SessionLocal() as db:
        events = [row.event_type for row in db.query(AuthAuditLog).all()]
        assert "setup_admin" in events
        assert "password_changed" in events
        assert "login_failed" in events
        assert "login_success" in events


def test_login_lockout_and_rate_limiting(monkeypatch):
    _enable_api_auth(monkeypatch)
    monkeypatch.setattr(settings, "auth_lockout_threshold", 3)
    monkeypatch.setattr(settings, "auth_login_rate_limit_requests", 4)
    with TestClient(app) as client:
        client.post("/api/auth/setup", json={"username": "admin", "password": "StrongPassword123!"})

    with TestClient(app) as attacker:
        for _ in range(2):
            r = attacker.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword1!"})
            assert r.status_code == 401
        # 3rd failure triggers lockout, 4th gets 423 Locked
        r3 = attacker.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword1!"})
        assert r3.status_code == 401
        r4 = attacker.post("/api/auth/login", json={"username": "admin", "password": "StrongPassword123!"})
        assert r4.status_code == 423
        # 5th attempt hits IP/user rate limit 429
        r5 = attacker.post("/api/auth/login", json={"username": "admin", "password": "WrongPassword1!"})
        assert r5.status_code == 429
