"""
Pre-Production Comprehensive Security, Authentication, Google OAuth, MFA,
RBAC, Multi-User Data Isolation, SSRF, Rate Limiting, AI Quota, and
Production Config Validation Test Suite.

Runs against `strict_client` (ZERO auth overrides) with isolated SQLite DB
and in-memory Qdrant — never touches production data or sends external emails.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.core.rate_limit import rate_limiter, check_and_log_ai_usage
from app.core.security import (
    generate_totp_code,
    hash_token,
    verify_password,
)
from app.core.ssrf import SSRFError, validate_safe_external_url
from app.models.article import Article
from app.models.news_source import NewsSource
from app.models.user import User, UserRole, AccountStatus, UserSession
from app.services.auth_service import AuthService
from app.services.rss_ingestion import fetch_and_parse_feed


def _register_and_login(
    client: TestClient,
    db: Session,
    email: str,
    password: str = "StrongPass123!",
    display_name: str = "Test Analyst",
    make_admin: bool = False,
):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )
    assert reg.status_code == 201, reg.text
    user = db.query(User).filter(User.email == email.lower()).first()
    assert user is not None
    if make_admin:
        user.role = UserRole.ADMIN
        db.commit()
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return login.json(), user


def _seed_article(db: Session, suffix: str = "1") -> Article:
    src = NewsSource(name=f"Isolation Wire {suffix}", base_url=f"https://iso{suffix}.example.com")
    db.add(src)
    db.flush()
    art = Article(
        source_id=src.id,
        title=f"Sample Headline {suffix}",
        content="Verified sample article content for testing bookmarks and private notes.",
        url=f"https://iso{suffix}.example.com/news/{suffix}",
        content_availability="full_text",
        retrieved_at=datetime.now(timezone.utc),
    )
    db.add(art)
    db.commit()
    db.refresh(art)
    return art


# ==============================================================================
# 1. Authentication, Password Security, Cookies, CSRF, Replay Detection, MFA
# ==============================================================================

class TestAuthenticationHardening:
    def test_registration_argon2id_no_mass_assignment_and_no_hash_leak(
        self, strict_client: TestClient, db_session: Session
    ):
        # Attempt mass assignment of role=ADMIN must be rejected (extra='forbid')
        bad = strict_client.post(
            "/api/v1/auth/register",
            json={
                "email": "attacker@example.com",
                "password": "StrongPassword1!",
                "display_name": "Attacker",
                "role": "ADMIN",
            },
        )
        assert bad.status_code == 422

        # Valid registration
        ok = strict_client.post(
            "/api/v1/auth/register",
            json={
                "email": "valid_user@example.com",
                "password": "StrongPassword1!",
                "display_name": "Valid User",
            },
        )
        assert ok.status_code == 201
        body = ok.json()
        assert body["role"] == "USER"
        assert "password_hash" not in body
        assert "mfa_secret" not in body

        db_user = db_session.query(User).filter(User.email == "valid_user@example.com").first()
        assert db_user.password_hash.startswith("$argon2id$")
        assert db_user.password_hash != "StrongPassword1!"
        assert verify_password("StrongPassword1!", db_user.password_hash)

        # Duplicate registration rejected
        dup = strict_client.post(
            "/api/v1/auth/register",
            json={
                "email": "VALID_USER@example.com",
                "password": "AnotherPassword1!",
                "display_name": "Dup",
            },
        )
        assert dup.status_code == 409

    def test_httponly_cookie_csrf_and_refresh_replay_detection(
        self, strict_client: TestClient, db_session: Session
    ):
        data, _user = _register_and_login(strict_client, db_session, "replay@example.com")
        old_refresh = data["refresh_token"]
        old_access = data["access_token"]

        # Verify HttpOnly refresh cookie and CSRF cookie were issued
        set_cookies = strict_client.cookies
        assert settings.REFRESH_COOKIE_NAME in set_cookies
        assert settings.CSRF_COOKIE_NAME in set_cookies

        # Cookie-based refresh WITHOUT X-CSRF-Token must fail with 403
        csrf_fail = strict_client.post("/api/v1/auth/refresh", json={})
        assert csrf_fail.status_code == 403

        # Cookie-based refresh WITH valid X-CSRF-Token succeeds and rotates token
        csrf_val = strict_client.cookies.get(settings.CSRF_COOKIE_NAME)
        refreshed = strict_client.post(
            "/api/v1/auth/refresh",
            json={},
            headers={"X-CSRF-Token": csrf_val},
        )
        assert refreshed.status_code == 200
        new_data = refreshed.json()
        new_access = new_data["access_token"]
        new_refresh = new_data["refresh_token"]
        assert new_refresh != old_refresh

        # Old access token (old sid) is now revoked
        old_me = strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"})
        assert old_me.status_code == 401

        # New access token works
        new_me = strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"})
        assert new_me.status_code == 200

        # REPLAY ATTACK: presenting already-rotated `old_refresh` revokes ALL sessions!
        replay = strict_client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
        assert replay.status_code == 401
        assert "replay" in replay.json()["detail"].lower()

        # Even the previously valid `new_access` and `new_refresh` are now dead!
        dead_me = strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"})
        assert dead_me.status_code == 401
        dead_refresh = strict_client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
        assert dead_refresh.status_code == 401

    def test_logout_and_logout_all_revoke_access_immediately(
        self, strict_client: TestClient, db_session: Session
    ):
        d1, _ = _register_and_login(strict_client, db_session, "sessions@example.com")
        d2 = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "sessions@example.com", "password": "StrongPass123!"},
        ).json()

        # Logout session 1
        out = strict_client.post("/api/v1/auth/logout", json={"refresh_token": d1["refresh_token"]})
        assert out.status_code == 200
        assert strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {d1['access_token']}"}).status_code == 401
        # Session 2 still valid
        assert strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {d2['access_token']}"}).status_code == 200

        # Logout-all revokes session 2
        out_all = strict_client.post("/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {d2['access_token']}"})
        assert out_all.status_code == 200
        assert strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {d2['access_token']}"}).status_code == 401

    def test_forgot_password_never_leaks_token_and_reset_revokes_sessions(
        self, strict_client: TestClient, db_session: Session
    ):
        d1, user = _register_and_login(strict_client, db_session, "resetme@example.com")
        forgot = strict_client.post("/api/v1/auth/forgot-password", json={"email": "resetme@example.com"})
        assert forgot.status_code == 200
        assert "dev_reset_token" not in forgot.json()

        # Exercise single-use reset token lifecycle directly via AuthService
        raw_reset = AuthService.create_password_reset_token(db_session, "resetme@example.com")
        assert raw_reset is not None
        res = strict_client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_reset, "new_password": "BrandNewPassword99!"},
        )
        assert res.status_code == 200

        # Single-use: second attempt fails
        res2 = strict_client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_reset, "new_password": "AnotherPassword99!"},
        )
        assert res2.status_code == 400

        # Existing session revoked after reset
        assert strict_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {d1['access_token']}"}).status_code == 401

        # New password works
        relogin = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "resetme@example.com", "password": "BrandNewPassword99!"},
        )
        assert relogin.status_code == 200

    def test_email_verification_token_lifecycle_and_blocked_delivery(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "verify@example.com")
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        # Resend returns 503 when SMTP is not configured
        resend = strict_client.post("/api/v1/auth/resend-verification", headers=headers)
        assert resend.status_code == 503

        # Single-use verification token works once and rejects reuse
        token = AuthService.create_email_verification_token(db_session, user)
        ok = strict_client.post("/api/v1/auth/verify-email", json={"token": token})
        assert ok.status_code == 200
        replay = strict_client.post("/api/v1/auth/verify-email", json={"token": token})
        assert replay.status_code == 400

    def test_admin_totp_mfa_full_lifecycle(
        self, strict_client: TestClient, db_session: Session
    ):
        data, admin = _register_and_login(
            strict_client, db_session, "mfa_admin@parallax.news", make_admin=True
        )
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        # 1. Setup MFA
        setup = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        assert setup.status_code == 200
        secret = setup.json()["secret"]
        assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")

        # 2. Invalid code fails enable
        bad_enable = strict_client.post("/api/v1/auth/mfa/enable", json={"code": "000000"}, headers=headers)
        assert bad_enable.status_code == 400

        # 3. Valid TOTP code enables MFA
        live_code = generate_totp_code(secret)
        ok_enable = strict_client.post("/api/v1/auth/mfa/enable", json={"code": live_code}, headers=headers)
        assert ok_enable.status_code == 200

        # 4. Subsequent login without MFA code triggers 403 challenge
        login_challenge = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "mfa_admin@parallax.news", "password": "StrongPass123!"},
        )
        assert login_challenge.status_code == 403
        detail = login_challenge.json()["detail"]
        assert detail["mfa_required"] is True
        mfa_token = detail["mfa_token"]

        # 5. Wrong code on challenge fails
        wrong = strict_client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"})
        assert wrong.status_code == 401

        # 6. Valid code completes login and grants admin overview access
        verified = strict_client.post(
            "/api/v1/auth/mfa/verify",
            json={"mfa_token": mfa_token, "code": generate_totp_code(secret)},
        )
        assert verified.status_code == 200
        admin_token = verified.json()["access_token"]
        ov = strict_client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {admin_token}"})
        assert ov.status_code == 200


# ==============================================================================
# 2. Google OAuth Preparation & Security Controls
# ==============================================================================

class TestGoogleAuthSecurity:
    def test_google_disabled_by_default_and_rejects_arbitrary_profiles(
        self, strict_client: TestClient
    ):
        cfg = strict_client.get("/api/v1/auth/config")
        assert cfg.status_code == 200
        assert cfg.json()["google_oauth_enabled"] is False

        # Arbitrary email/google_id payload must be rejected (422 extra='forbid')
        fake = strict_client.post(
            "/api/v1/auth/google",
            json={"email": "admin@parallax.news", "google_id": "fake_123", "display_name": "Hacker"},
        )
        assert fake.status_code == 422

        # Even well-formed credential request returns 503 when disabled
        disabled = strict_client.post(
            "/api/v1/auth/google",
            json={"credential": "a.very.long.fake.jwt.token.string.12345"},
        )
        assert disabled.status_code == 503

    def test_google_verified_flow_prevents_takeover_duplicates_and_mfa_bypass(
        self, strict_client: TestClient, db_session: Session, monkeypatch
    ):
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "1234567890-testclient.apps.googleusercontent.com")

        # 1. Existing local account cannot be taken over by automatic email matching
        _register_and_login(strict_client, db_session, "local_victim@example.com")
        with patch(
            "app.api.v1.endpoints.auth.verify_google_id_token",
            return_value={
                "sub": "google-sub-victim",
                "email": "local_victim@example.com",
                "email_verified": True,
                "name": "Spoofed",
            },
        ):
            takeover = strict_client.post(
                "/api/v1/auth/google",
                json={"credential": "valid.signed.google.id.token.placeholder"},
            )
            assert takeover.status_code == 409

        # 2. Brand-new verified Google user gets USER role and no duplicate on repeat login
        with patch(
            "app.api.v1.endpoints.auth.verify_google_id_token",
            return_value={
                "sub": "google-sub-new-user-1",
                "email": "fresh_google@example.com",
                "email_verified": True,
                "name": "Fresh Google User",
            },
        ):
            r1 = strict_client.post(
                "/api/v1/auth/google",
                json={"credential": "valid.signed.google.id.token.placeholder"},
            )
            assert r1.status_code == 200
            assert r1.json()["user"]["role"] == "USER"
            uid1 = r1.json()["user"]["id"]

            r2 = strict_client.post(
                "/api/v1/auth/google",
                json={"credential": "valid.signed.google.id.token.placeholder"},
            )
            assert r2.status_code == 200
            assert r2.json()["user"]["id"] == uid1

        # 3. Google login CANNOT bypass MFA if MFA is enabled on the account
        g_user = db_session.query(User).filter(User.email == "fresh_google@example.com").first()
        g_user.mfa_secret = "JBSWY3DPEHPK3PXP"
        g_user.mfa_enabled = True
        db_session.commit()

        with patch(
            "app.api.v1.endpoints.auth.verify_google_id_token",
            return_value={
                "sub": "google-sub-new-user-1",
                "email": "fresh_google@example.com",
                "email_verified": True,
                "name": "Fresh Google User",
            },
        ):
            r3 = strict_client.post(
                "/api/v1/auth/google",
                json={"credential": "valid.signed.google.id.token.placeholder"},
            )
            assert r3.status_code == 403
            assert r3.json()["detail"]["mfa_required"] is True


# ==============================================================================
# 3. RBAC, Suspension, Demotion & Last-Administrator Protection
# ==============================================================================

class TestRBACEnforcement:
    def test_guest_and_normal_user_blocked_from_admin_and_ops_routes(
        self, strict_client: TestClient, db_session: Session
    ):
        user_data, _ = _register_and_login(strict_client, db_session, "rbac_user@example.com")
        user_headers = {"Authorization": f"Bearer {user_data['access_token']}"}

        protected_admin_routes = [
            ("GET", "/api/v1/admin/overview", None),
            ("GET", "/api/v1/admin/users", None),
            ("GET", "/api/v1/admin/settings", None),
            ("GET", "/api/v1/admin/audit-logs", None),
            ("GET", "/api/v1/admin/feedback", None),
            ("GET", "/api/v1/admin/ingestion/jobs", None),
            ("GET", "/api/v1/admin/ai-usage", None),
            ("GET", "/api/v1/admin/diagnostics", None),
            ("POST", "/api/v1/sources", {"name": "Blocked Outlet", "base_url": "https://blocked.example.com"}),
            ("POST", "/api/v1/ingestion/run", {}),
            ("POST", "/api/v1/ingestion/scheduler/trigger", None),
        ]

        for method, path, payload in protected_admin_routes:
            guest_resp = strict_client.request(method, path, json=payload)
            assert guest_resp.status_code == 401, f"Guest not blocked on {method} {path}: {guest_resp.status_code}"

            user_resp = strict_client.request(method, path, json=payload, headers=user_headers)
            assert user_resp.status_code == 403, f"USER not blocked on {method} {path}: {user_resp.status_code}"

    def test_suspension_demotion_and_last_admin_protection(
        self, strict_client: TestClient, db_session: Session
    ):
        admin1_data, admin1 = _register_and_login(
            strict_client, db_session, "admin1@parallax.news", make_admin=True
        )
        admin1_headers = {"Authorization": f"Bearer {admin1_data['access_token']}"}

        user_data, user = _register_and_login(strict_client, db_session, "target_user@example.com")
        user_headers = {"Authorization": f"Bearer {user_data['access_token']}"}

        # Last active admin cannot delete own account or self-demote/self-suspend
        assert strict_client.put(
            f"/api/v1/admin/users/{admin1.id}",
            json={"role": "USER"},
            headers=admin1_headers,
        ).status_code == 400
        assert strict_client.put(
            f"/api/v1/admin/users/{admin1.id}",
            json={"account_status": "suspended"},
            headers=admin1_headers,
        ).status_code == 400
        assert strict_client.request(
            "DELETE",
            "/api/v1/workspace/account",
            json={"password": "StrongPass123!", "confirm_text": "DELETE"},
            headers=admin1_headers,
        ).status_code == 400

        # Suspend target_user -> existing session immediately rejected!
        susp = strict_client.put(
            f"/api/v1/admin/users/{user.id}",
            json={"account_status": "suspended"},
            headers=admin1_headers,
        )
        assert susp.status_code == 200
        me_after_susp = strict_client.get("/api/v1/auth/me", headers=user_headers)
        assert me_after_susp.status_code in (401, 403)

        # Promote a second admin, verify admin access, then demote -> privileges & session immediately revoked
        admin2_data, admin2 = _register_and_login(
            strict_client, db_session, "admin2@parallax.news", make_admin=True
        )
        admin2_headers = {"Authorization": f"Bearer {admin2_data['access_token']}"}
        assert strict_client.get("/api/v1/admin/overview", headers=admin2_headers).status_code == 200

        demote = strict_client.put(
            f"/api/v1/admin/users/{admin2.id}",
            json={"role": "USER"},
            headers=admin1_headers,
        )
        assert demote.status_code == 200
        assert strict_client.get("/api/v1/admin/overview", headers=admin2_headers).status_code in (401, 403)


# ==============================================================================
# 4. Multi-User Data Isolation (IDOR & Privacy Verification)
# ==============================================================================

class TestMultiUserDataIsolation:
    def test_user_a_and_user_b_strict_isolation_and_admin_note_privacy(
        self, strict_client: TestClient, db_session: Session
    ):
        art = _seed_article(db_session, "iso1")
        a_data, _ = _register_and_login(strict_client, db_session, "user_a@example.com")
        b_data, _ = _register_and_login(strict_client, db_session, "user_b@example.com")
        adm_data, _ = _register_and_login(strict_client, db_session, "iso_admin@parallax.news", make_admin=True)

        ha = {"Authorization": f"Bearer {a_data['access_token']}"}
        hb = {"Authorization": f"Bearer {b_data['access_token']}"}
        hadm = {"Authorization": f"Bearer {adm_data['access_token']}"}

        # User A creates private resources
        bm = strict_client.post("/api/v1/workspace/bookmarks", json={"article_id": art.id}, headers=ha)
        assert bm.status_code == 201
        col = strict_client.post(
            "/api/v1/workspace/collections",
            json={"name": "User A Secret Investigation", "description": "Confidential"},
            headers=ha,
        )
        assert col.status_code == 201
        col_id = col.json()["id"]
        assert strict_client.post(
            f"/api/v1/workspace/collections/{col_id}/articles",
            json={"article_id": art.id},
            headers=ha,
        ).status_code == 201
        note = strict_client.post(
            "/api/v1/workspace/notes",
            json={"article_id": art.id, "note": "Private investigative note belonging ONLY to User A"},
            headers=ha,
        )
        assert note.status_code == 201
        note_id = note.json()["id"]
        fb = strict_client.post(
            "/api/v1/workspace/feedback",
            json={"category": "general", "message": "User A feedback item"},
            headers=ha,
        )
        assert fb.status_code == 201

        # User B attempts unauthorized access to EVERY User A resource
        assert strict_client.get("/api/v1/workspace/bookmarks", headers=hb).json() == []
        assert strict_client.get("/api/v1/workspace/collections", headers=hb).json() == []
        assert strict_client.get(f"/api/v1/workspace/collections/{col_id}", headers=hb).status_code == 404
        assert strict_client.put(f"/api/v1/workspace/collections/{col_id}", json={"name": "Hijacked"}, headers=hb).status_code == 404
        assert strict_client.delete(f"/api/v1/workspace/collections/{col_id}", headers=hb).status_code == 404
        assert strict_client.post(f"/api/v1/workspace/collections/{col_id}/articles", json={"article_id": art.id}, headers=hb).status_code == 404
        assert strict_client.delete(f"/api/v1/workspace/collections/{col_id}/articles/{art.id}", headers=hb).status_code == 404
        assert strict_client.get("/api/v1/workspace/notes", headers=hb).json() == []
        assert strict_client.get(f"/api/v1/workspace/notes/article/{art.id}", headers=hb).json() == []
        assert strict_client.put(f"/api/v1/workspace/notes/{note_id}", json={"note": "Tampered"}, headers=hb).status_code == 404
        assert strict_client.delete(f"/api/v1/workspace/notes/{note_id}", headers=hb).status_code == 404
        assert strict_client.get("/api/v1/workspace/feedback/my", headers=hb).json() == []

        # Admin also does NOT see User A's private notes
        assert strict_client.get("/api/v1/workspace/notes", headers=hadm).json() == []
        assert strict_client.get(f"/api/v1/workspace/notes/article/{art.id}", headers=hadm).json() == []

        # Personal data export for User A contains ONLY User A's data and ZERO secrets
        exp_a = strict_client.get("/api/v1/workspace/export", headers=ha)
        assert exp_a.status_code == 200
        exp_json = exp_a.json()
        assert exp_json["profile"]["email"] == "user_a@example.com"
        assert "password_hash" not in str(exp_json)
        assert "mfa_secret" not in str(exp_json)
        assert len(exp_json["notes"]) == 1
        assert len(exp_json["collections"]) == 1

        exp_b = strict_client.get("/api/v1/workspace/export", headers=hb).json()
        assert exp_b["notes"] == []
        assert exp_b["collections"] == []
        assert exp_b["bookmarks"] == []

        # Account deletion removes User A without harming User B
        del_a = strict_client.request(
            "DELETE",
            "/api/v1/workspace/account",
            json={"password": "StrongPass123!", "confirm_text": "DELETE"},
            headers=ha,
        )
        assert del_a.status_code == 200
        assert strict_client.get("/api/v1/auth/me", headers=ha).status_code == 401
        assert strict_client.get("/api/v1/auth/me", headers=hb).status_code == 200


# ==============================================================================
# 5. SSRF, Security Headers, Rate Limits, AI Quotas, Health & Prod Startup
# ==============================================================================

class TestAppSecurityAndProductionGuards:
    @pytest.mark.parametrize(
        "unsafe_url",
        [
            "http://127.0.0.1:8000/admin",
            "http://localhost/secret",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/internal",
            "http://192.168.1.1/router",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://2130706433/",
            "file:///etc/passwd",
            "ftp://example.com/feed.xml",
            "http://user:pass@example.com/feed.xml",
        ],
    )
    def test_ssrf_blocks_unsafe_destinations(self, unsafe_url: str):
        with pytest.raises(SSRFError):
            validate_safe_external_url(unsafe_url, resolve_dns=False)
        with pytest.raises(ValueError, match="Blocked unsafe feed URL"):
            fetch_and_parse_feed(unsafe_url)

    def test_security_headers_and_health_probes(self, strict_client: TestClient):
        live = strict_client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "alive"}
        assert "x-request-id" in live.headers
        assert live.headers.get("x-content-type-options") == "nosniff"
        assert live.headers.get("x-frame-options") == "DENY"
        assert "content-security-policy" in live.headers

        ready = strict_client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["database"] == "ok"
        assert "postgresql" not in ready.text.lower()

    def test_auth_rate_limit_and_brute_force_lockout(
        self, strict_client: TestClient, db_session: Session, monkeypatch
    ):
        _register_and_login(strict_client, db_session, "bruteforce@example.com")
        monkeypatch.setattr(settings, "LOGIN_FAIL_LOCKOUT_THRESHOLD", 3)
        monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 50)

        for _ in range(3):
            r = strict_client.post(
                "/api/v1/auth/login",
                json={"email": "bruteforce@example.com", "password": "WrongPassword!"},
            )
            assert r.status_code == 401

        # 4th attempt is locked out with 429
        locked = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "bruteforce@example.com", "password": "StrongPass123!"},
        )
        assert locked.status_code == 429
        assert "retry-after" in locked.headers

    def test_ai_daily_user_quota_enforced(self, db_session: Session, monkeypatch):
        monkeypatch.setattr(settings, "AI_DAILY_USER_QUOTA", 2)
        u = User(
            email="quota@example.com",
            password_hash="h",
            display_name="Quota User",
            role=UserRole.USER,
            account_status=AccountStatus.ACTIVE,
        )
        db_session.add(u)
        db_session.commit()

        check_and_log_ai_usage(db_session, "tone_framing_analysis", user_id=u.id)
        check_and_log_ai_usage(db_session, "tone_framing_analysis", user_id=u.id)
        with pytest.raises(Exception) as exc_info:
            check_and_log_ai_usage(db_session, "tone_framing_analysis", user_id=u.id)
        assert getattr(exc_info.value, "status_code", None) == 429

    def test_production_config_validation_blocks_unsafe_defaults(self):
        unsafe = Settings(
            ENVIRONMENT="production",
            DEBUG=True,
            JWT_SECRET_KEY="short",
            EMBEDDING_PROVIDER="mock",
            QDRANT_URL=":memory:",
            CORS_ORIGINS="*",
            DATABASE_URL="sqlite:///./news_bias.db",
        )
        with pytest.raises(RuntimeError) as exc:
            unsafe.validate_production_config()
        msg = str(exc.value)
        assert "DEBUG must be False" in msg
        assert "JWT_SECRET_KEY" in msg
        assert "EMBEDDING_PROVIDER" in msg
        assert "QDRANT_URL" in msg
        assert "CORS_ORIGINS" in msg
        assert "DATABASE_URL" in msg

    def test_production_csp_excludes_localhost_and_smtp_email_dispatch(
        self, strict_client: TestClient, db_session: Session, monkeypatch
    ):
        from app.core.security_headers import _build_csp_header
        from app.services.email_service import (
            EmailDeliveryNotConfiguredError,
            send_password_reset_email,
            send_verification_email,
        )

        # 1. Production CSP must never contain localhost or 127.0.0.1
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        prod_csp = _build_csp_header()
        assert "localhost" not in prod_csp
        assert "127.0.0.1" not in prod_csp
        assert "https://accounts.google.com/gsi/" in prod_csp

        # 2. Unconfigured SMTP must raise honestly (never simulate success)
        monkeypatch.setattr(settings, "SMTP_HOST", "")
        monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "")
        with pytest.raises(EmailDeliveryNotConfiguredError):
            send_verification_email("user@example.com", "User", "tok1234567890")

        # 3. Configured SMTP invokes real STARTTLS + login + send_message
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp-relay.example.com")
        monkeypatch.setattr(settings, "SMTP_PORT", 587)
        monkeypatch.setattr(settings, "SMTP_USER", "apikey")
        monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-smtp-pass")
        monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "no-reply@parallax.example.com")
        monkeypatch.setattr(settings, "FRONTEND_URL", "https://staging.parallax.example.com")

        with patch("app.services.email_service.smtplib.SMTP") as mock_smtp_cls:
            smtp_inst = mock_smtp_cls.return_value.__enter__.return_value
            send_verification_email("alice@example.com", "Alice", "verify_tok_12345")
            send_password_reset_email("alice@example.com", "reset_tok_12345")
            assert smtp_inst.starttls.call_count == 2
            assert smtp_inst.login.call_count == 2
            assert smtp_inst.send_message.call_count == 2
            sent_verify_msg = smtp_inst.send_message.call_args_list[0][0][0]
            sent_reset_msg = smtp_inst.send_message.call_args_list[1][0][0]
            assert "https://staging.parallax.example.com/#/verify-email?token=verify_tok_12345" in sent_verify_msg.get_content()
            assert "https://staging.parallax.example.com/#/reset-password?token=reset_tok_12345" in sent_reset_msg.get_content()
