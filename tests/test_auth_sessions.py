"""Security and session management regression tests for v1.9.1 authentication."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.cli import recover_admin
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import AuthAuditLog, User, UserSession
from app.security import login_rate_limiter
from app.services import auth as auth_service


def _enable_api_auth(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("test-operator-api-key-at-least-32-chars"))
    monkeypatch.setattr(settings, "auth_bootstrap_token", SecretStr("test-bootstrap-setup-token-24chars"))
    monkeypatch.setattr(settings, "trusted_proxies", "")
    login_rate_limiter.reset()


def _pre_csrf(client: TestClient) -> str:
    res = client.get("/api/auth/status")
    assert res.status_code == 200
    token = res.json()["csrf_token"]
    assert token
    return token


def test_initial_setup_requires_bootstrap_token_and_csrf(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        status_res = client.get("/api/auth/status")
        assert status_res.status_code == 200
        assert status_res.json()["needs_setup"] is True
        assert status_res.json()["setup_requires_token"] is True
        csrf = status_res.json()["csrf_token"]

        # Setup without CSRF token rejected
        no_csrf = client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
        )
        assert no_csrf.status_code == 403

        # Setup without bootstrap token or API key rejected
        no_token = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "StrongPassword123!"},
            headers={"X-CSRF-Token": csrf},
        )
        assert no_token.status_code == 403

        # Weak password rejected
        weak_res = client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "short",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert weak_res.status_code == 422

        # Valid initial setup succeeds with Argon2id hash and HttpOnly cookie
        setup_res = client.post(
            "/api/auth/setup",
            json={
                "username": "Admin",
                "password": "StrongPassword123!",
                "display_name": "Ops Admin",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf},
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
            json={
                "username": "other",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": body["csrf_token"]},
        )
        assert second_res.status_code == 409

    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "admin").one()
        assert user.password_hash.startswith("$argon2id$")


def test_session_cookie_csrf_and_api_key_compatibility(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        csrf0 = _pre_csrf(client)
        setup_res = client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )
        csrf_token = setup_res.json()["csrf_token"]

        # Unauthenticated client rejected
        with TestClient(app) as anon:
            assert anon.get("/api/devices").status_code == 401
            # Pre-login CSRF check on /api/auth/login
            assert anon.post(
                "/api/auth/login",
                json={"username": "admin", "password": "StrongPassword123!"},
            ).status_code == 403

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


def test_untrusted_x_forwarded_proto_ignored_and_session_rotation(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        csrf0 = _pre_csrf(client)
        client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )

    # Untrusted X-Forwarded-Proto: https must NOT set Secure cookie over HTTP
    with TestClient(app) as client_http:
        csrf1 = _pre_csrf(client_http)
        login_http = client_http.post(
            "/api/auth/login",
            json={"username": "admin", "password": "StrongPassword123!"},
            headers={"X-CSRF-Token": csrf1, "X-Forwarded-Proto": "https"},
        )
        assert login_http.status_code == 200
        assert "Secure" not in login_http.headers.get("set-cookie", "")
        old_csrf = login_http.json()["csrf_token"]

        # Re-logging in rotates session and revokes previous session in DB
        login_rotated = client_http.post(
            "/api/auth/login",
            json={"username": "admin", "password": "StrongPassword123!"},
            headers={"X-CSRF-Token": old_csrf},
        )
        assert login_rotated.status_code == 200
        with SessionLocal() as db:
            active_count = db.query(UserSession).filter(UserSession.revoked_at.is_(None)).count()
            # client (from setup) + client_http's latest rotated session = 2
            assert active_count == 2


def test_remember_me_secure_cookie_and_session_revocation(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        csrf0 = _pre_csrf(client)
        client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )

    with TestClient(app, base_url="https://testserver") as client2:
        csrf_pre = _pre_csrf(client2)
        login_res = client2.post(
            "/api/auth/login",
            json={"username": "admin", "password": "StrongPassword123!", "remember_me": True},
            headers={"X-CSRF-Token": csrf_pre},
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


def test_expired_session_rejected_and_cleaned_up(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as client:
        csrf0 = _pre_csrf(client)
        client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )
        with SessionLocal() as db:
            sess = db.query(UserSession).one()
            sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()

        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/devices").status_code == 401

        with SessionLocal() as db:
            removed = auth_service.cleanup_expired_sessions(db)
            db.commit()
            assert removed == 1
            assert db.query(UserSession).count() == 0


def test_change_password_revokes_other_sessions_and_audit(monkeypatch):
    _enable_api_auth(monkeypatch)
    with TestClient(app) as c1:
        csrf0 = _pre_csrf(c1)
        c1.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )
        with TestClient(app) as c2:
            csrf_pre = _pre_csrf(c2)
            l2 = c2.post(
                "/api/auth/login",
                json={"username": "admin", "password": "StrongPassword123!", "remember_me": False},
                headers={"X-CSRF-Token": csrf_pre},
            )
            csrf2 = l2.json()["csrf_token"]
            cp = c2.post(
                "/api/auth/change-password",
                json={"current_password": "StrongPassword123!", "new_password": "NewStrongPassword456!"},
                headers={"X-CSRF-Token": csrf2},
            )
            assert cp.status_code == 200
            assert cp.json()["revoked_other_sessions"] == 1
            assert c2.get("/api/auth/me").status_code == 200

        assert c1.get("/api/auth/me").status_code == 401

        with TestClient(app) as c3:
            csrf3 = _pre_csrf(c3)
            assert c3.post(
                "/api/auth/login",
                json={"username": "admin", "password": "StrongPassword123!"},
                headers={"X-CSRF-Token": csrf3},
            ).status_code == 401
            assert c3.post(
                "/api/auth/login",
                json={"username": "admin", "password": "NewStrongPassword456!"},
                headers={"X-CSRF-Token": csrf3},
            ).status_code == 200

    with SessionLocal() as db:
        events = [row.event_type for row in db.query(AuthAuditLog).all()]
        assert "setup_admin" in events
        assert "password_changed" in events
        assert "login_failed" in events
        assert "login_success" in events


def test_login_lockout_rate_limiting_and_cli_recovery(monkeypatch):
    _enable_api_auth(monkeypatch)
    monkeypatch.setattr(settings, "auth_lockout_threshold", 3)
    monkeypatch.setattr(settings, "auth_login_rate_limit_requests", 4)
    with TestClient(app) as client:
        csrf0 = _pre_csrf(client)
        client.post(
            "/api/auth/setup",
            json={
                "username": "admin",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
            headers={"X-CSRF-Token": csrf0},
        )

    with TestClient(app) as attacker:
        csrf_a = _pre_csrf(attacker)
        for _ in range(2):
            r = attacker.post(
                "/api/auth/login",
                json={"username": "admin", "password": "WrongPassword1!"},
                headers={"X-CSRF-Token": csrf_a},
            )
            assert r.status_code == 401
        r3 = attacker.post(
            "/api/auth/login",
            json={"username": "admin", "password": "WrongPassword1!"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert r3.status_code == 401
        r4 = attacker.post(
            "/api/auth/login",
            json={"username": "admin", "password": "StrongPassword123!"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert r4.status_code == 423
        r5 = attacker.post(
            "/api/auth/login",
            json={"username": "admin", "password": "WrongPassword1!"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert r5.status_code == 429

    # Local CLI recovery resets password, unlocks account, and revokes sessions
    monkeypatch.setenv("INFRAPULSE_RECOVERY_PW", "RecoveredAdminPass789!")
    assert recover_admin.main(["--username", "admin", "--reset-password", "--password-env", "INFRAPULSE_RECOVERY_PW"]) == 0
    login_rate_limiter.reset()
    with TestClient(app) as recovered:
        csrf_r = _pre_csrf(recovered)
        ok = recovered.post(
            "/api/auth/login",
            json={"username": "admin", "password": "RecoveredAdminPass789!"},
            headers={"X-CSRF-Token": csrf_r},
        )
        assert ok.status_code == 200
