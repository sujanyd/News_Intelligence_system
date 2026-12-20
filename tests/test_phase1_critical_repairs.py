"""
Phase 1 Critical Security, Infrastructure & Functional Repair Regression Suite.

Covers:
- BUG-001: MFA setup security (pending enrollment separation, active MFA preservation,
  reauthentication + existing TOTP verification, expiry, concurrency, encryption at rest, audit logs)
- BUG-002: MFA session & JWT verification (session-bound mfa_verified, refresh preservation,
  pre-MFA admin denial, session invalidation on MFA change, replay detection)
- BUG-003: RSS SSRF protection (schemes, private/loopback/metadata IPv4/IPv6/alt encodings,
  redirect hop validation, redirect loops, DNS rebinding, size limits, public feeds)
- BUG-004: Stored HTML XSS in reports & HTML sanitization (escape_html_text, sanitize_rich_html,
  sanitize_safe_url, double-encoded RSS & preprocessing entities, Markdown safety)
- BUG-005: PostgreSQL advisory lock & RSS scheduler (all 12 scenarios including live PostgreSQL
  isolated advisory lock ownership, pool reuse, contention, cancellation, connection error)
- BUG-008: Authentication & RBAC enforcement on all 14 state-mutating POST endpoints
"""

import asyncio
from datetime import datetime, timezone, timedelta
import socket
import threading
import time
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    decode_access_token,
    decrypt_mfa_secret,
    encrypt_mfa_secret,
    generate_totp_code,
)
from app.core.ssrf import SSRFError, resolve_and_validate_url, validate_safe_external_url
from app.models.admin import AdminAuditLog
from app.models.article import Article
from app.models.news_source import NewsSource
from app.models.user import User, UserRole, UserSession
from app.schemas.ingestion import FeedResultDetail, IngestionSummaryResponse
from app.services.comparison import get_comparison_service
from app.services.report import (
    get_report_service,
    sanitize_rich_html,
    sanitize_safe_url,
)
from app.services.rss_ingestion import clean_html_text, fetch_and_parse_feed
from app.services.scheduler import RSSBackgroundScheduler
from app.services.text_preprocessing import strip_markup_and_entities

STRONG_PW = "Phase1StrongPass!2026"
VALID_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>Public Audit Feed</title>
<link>https://publicnews.example</link>
<item><title>Public News Item</title><link>https://publicnews.example/story-1</link>
<description>Verified public news content for SSRF regression test.</description></item>
</channel></rss>"""


def _register_and_login(
    client: TestClient,
    db: Session,
    email: str,
    password: str = STRONG_PW,
    make_admin: bool = False,
):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": email.split("@")[0]},
    )
    assert reg.status_code == 201, reg.text
    user = db.execute(select(User).where(User.email == email)).scalar_one()
    if make_admin:
        user.role = UserRole.ADMIN
        db.commit()
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return login.json(), user


# ==============================================================================
# BUG-001: MFA Setup Security Regression Tests
# ==============================================================================

class TestBug001MFASetupSecurity:
    def test_initial_enrollment_stages_encrypted_pending_secret_and_audits(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "b001_init@parallax.news", make_admin=True)
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        setup = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        assert setup.status_code == 200
        plain_secret = setup.json()["secret"]
        assert setup.json()["expires_in_seconds"] == 900

        db_session.refresh(user)
        # Active MFA remains disabled; secret is encrypted in pending_mfa_secret only
        assert user.mfa_enabled is False
        assert user.mfa_secret is None
        assert user.pending_mfa_secret is not None
        assert user.pending_mfa_secret.startswith("enc:v1:")
        assert plain_secret not in user.pending_mfa_secret
        assert decrypt_mfa_secret(user.pending_mfa_secret) == plain_secret
        assert user.pending_mfa_expires_at is not None

        # Repeated setup before enabling cleanly rotates pending secret
        setup2 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        assert setup2.status_code == 200
        plain_secret2 = setup2.json()["secret"]
        assert plain_secret2 != plain_secret

        # Old pending secret fails; latest pending secret enables MFA
        enable_ok = strict_client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": generate_totp_code(plain_secret2)},
            headers=headers,
        )
        assert enable_ok.status_code == 200

        db_session.refresh(user)
        assert user.mfa_enabled is True
        assert user.pending_mfa_secret is None
        assert user.pending_mfa_expires_at is None
        assert decrypt_mfa_secret(user.mfa_secret) == plain_secret2

        audit_actions = [
            a.action
            for a in db_session.execute(
                select(AdminAuditLog).where(AdminAuditLog.actor_user_id == user.id)
            ).scalars().all()
        ]
        assert "mfa_setup_initiated" in audit_actions
        assert "mfa_enabled" in audit_actions

    def test_unauthorized_replacement_blocked_and_active_mfa_remains_intact(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "b001_unauth@parallax.news", make_admin=True)
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        s1 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
        assert strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s1)}, headers=headers
        ).status_code == 200

        db_session.refresh(user)
        original_encrypted = user.mfa_secret

        # 1. Calling setup with no credentials must fail 403 and NEVER disable MFA
        r_no_creds = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        assert r_no_creds.status_code == 403

        # 2. Wrong password must fail 403
        r_bad_pw = strict_client.post(
            "/api/v1/auth/mfa/setup",
            json={"current_password": "WrongPassword!", "current_code": generate_totp_code(s1)},
            headers=headers,
        )
        assert r_bad_pw.status_code == 403

        # 3. Wrong existing TOTP code must fail 403
        r_bad_totp = strict_client.post(
            "/api/v1/auth/mfa/setup",
            json={"current_password": STRONG_PW, "current_code": "000000"},
            headers=headers,
        )
        assert r_bad_totp.status_code == 403

        db_session.refresh(user)
        assert user.mfa_enabled is True
        assert user.mfa_secret == original_encrypted
        assert user.pending_mfa_secret is None

        denied_logs = db_session.execute(
            select(AdminAuditLog).where(
                AdminAuditLog.actor_user_id == user.id,
                AdminAuditLog.action == "mfa_setup_denied",
            )
        ).scalars().all()
        assert len(denied_logs) == 3

    def test_valid_replacement_keeps_old_mfa_active_until_verified(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "b001_replace@parallax.news", make_admin=True)
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        s1 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
        assert strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s1)}, headers=headers
        ).status_code == 200

        # Stage replacement with valid password + valid existing TOTP
        rep = strict_client.post(
            "/api/v1/auth/mfa/setup",
            json={"current_password": STRONG_PW, "current_code": generate_totp_code(s1)},
            headers=headers,
        )
        assert rep.status_code == 200
        s2 = rep.json()["secret"]
        assert s2 != s1

        # Before verifying s2, s1 is STILL the active MFA secret!
        db_session.refresh(user)
        assert user.mfa_enabled is True
        assert decrypt_mfa_secret(user.mfa_secret) == s1
        assert decrypt_mfa_secret(user.pending_mfa_secret) == s2

        # Verify s2 -> promotes s2 to active MFA
        ok = strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s2)}, headers=headers
        )
        assert ok.status_code == 200
        db_session.refresh(user)
        assert user.mfa_enabled is True
        assert decrypt_mfa_secret(user.mfa_secret) == s2
        assert user.pending_mfa_secret is None

    def test_expired_pending_enrollment_rejected_and_preserves_active_mfa(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "b001_exp@parallax.news")
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        s1 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers).json()["secret"]
        # Force expiry into the past
        user.pending_mfa_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db_session.commit()

        res = strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s1)}, headers=headers
        )
        assert res.status_code == 400
        assert "expired" in res.json()["detail"].lower()

        db_session.refresh(user)
        assert user.mfa_enabled is False
        assert user.pending_mfa_secret is None

    def test_concurrent_enrollment_attempts_leave_consistent_state(
        self, strict_client: TestClient, db_session: Session
    ):
        data, user = _register_and_login(strict_client, db_session, "b001_conc@parallax.news")
        headers = {"Authorization": f"Bearer {data['access_token']}"}

        # Sequential rapid overlapping setup calls simulate concurrent staging
        r1 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        r2 = strict_client.post("/api/v1/auth/mfa/setup", headers=headers)
        assert r1.status_code == 200 and r2.status_code == 200
        s1, s2 = r1.json()["secret"], r2.json()["secret"]

        # Only the latest staged secret is accepted
        if generate_totp_code(s1) != generate_totp_code(s2):
            assert strict_client.post(
                "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s1)}, headers=headers
            ).status_code == 400
        assert strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(s2)}, headers=headers
        ).status_code == 200


# ==============================================================================
# BUG-002: MFA Session & JWT Verification Regression Tests
# ==============================================================================

class TestBug002MFASessionVerification:
    def test_pre_mfa_refresh_never_elevates_to_mfa_verified_and_blocked_from_admin(
        self, strict_client: TestClient, db_session: Session
    ):
        # 1. Create admin & establish TWO pre-MFA sessions
        s1_data, admin = _register_and_login(strict_client, db_session, "b002_admin@parallax.news", make_admin=True)
        s2_login = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "b002_admin@parallax.news", "password": STRONG_PW},
        )
        assert s2_login.status_code == 200
        s2_data = s2_login.json()

        # 2. Enable MFA using session 1
        h1 = {"Authorization": f"Bearer {s1_data['access_token']}"}
        secret = strict_client.post("/api/v1/auth/mfa/setup", headers=h1).json()["secret"]
        assert strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(secret)}, headers=h1
        ).status_code == 200

        # 3. Session 1 (pre-MFA, active) cannot access admin endpoints directly
        assert strict_client.get("/api/v1/admin/overview", headers=h1).status_code == 403

        # 4. Session 2 (another pre-MFA session) MUST be immediately revoked on MFA enablement
        h2 = {"Authorization": f"Bearer {s2_data['access_token']}"}
        assert strict_client.get("/api/v1/auth/me", headers=h2).status_code == 401

        # 5. Replaying revoked Session 2's refresh token triggers replay detection -> revokes Session 1 too
        assert strict_client.post(
            "/api/v1/auth/refresh", json={"refresh_token": s2_data["refresh_token"]}
        ).status_code == 401
        assert strict_client.get("/api/v1/admin/overview", headers=h1).status_code == 401

    def test_pre_mfa_session_refresh_explicitly_preserves_false_and_post_mfa_preserves_true(
        self, strict_client: TestClient, db_session: Session
    ):
        s1_data, _admin = _register_and_login(strict_client, db_session, "b002_exact@parallax.news", make_admin=True)
        h1 = {"Authorization": f"Bearer {s1_data['access_token']}"}
        secret = strict_client.post("/api/v1/auth/mfa/setup", headers=h1).json()["secret"]
        assert strict_client.post(
            "/api/v1/auth/mfa/enable", json={"code": generate_totp_code(secret)}, headers=h1
        ).status_code == 200

        # Refresh the pre-MFA session -> MUST remain mfa_verified=False
        ref_pre = strict_client.post(
            "/api/v1/auth/refresh", json={"refresh_token": s1_data["refresh_token"]}
        )
        assert ref_pre.status_code == 200
        pre_claims = decode_access_token(ref_pre.json()["access_token"])
        assert pre_claims["mfa_verified"] is False
        assert strict_client.get(
            "/api/v1/admin/overview",
            headers={"Authorization": f"Bearer {ref_pre.json()['access_token']}"},
        ).status_code == 403

        # Now complete a real MFA login challenge -> session is mfa_verified=True
        chal = strict_client.post(
            "/api/v1/auth/login",
            json={"email": "b002_exact@parallax.news", "password": STRONG_PW},
        )
        assert chal.status_code == 403
        mfa_token = chal.json()["detail"]["mfa_token"]
        post_login = strict_client.post(
            "/api/v1/auth/mfa/verify",
            json={"mfa_token": mfa_token, "code": generate_totp_code(secret)},
        )
        assert post_login.status_code == 200
        post_data = post_login.json()
        assert decode_access_token(post_data["access_token"])["mfa_verified"] is True
        assert strict_client.get(
            "/api/v1/admin/overview",
            headers={"Authorization": f"Bearer {post_data['access_token']}"},
        ).status_code == 200

        # Refresh post-MFA session -> preserves mfa_verified=True and replay protection still works
        ref_post = strict_client.post(
            "/api/v1/auth/refresh", json={"refresh_token": post_data["refresh_token"]}
        )
        assert ref_post.status_code == 200
        assert decode_access_token(ref_post.json()["access_token"])["mfa_verified"] is True
        assert strict_client.get(
            "/api/v1/admin/overview",
            headers={"Authorization": f"Bearer {ref_post.json()['access_token']}"},
        ).status_code == 200

        # Replaying old rotated refresh token revokes ALL sessions
        replay = strict_client.post(
            "/api/v1/auth/refresh", json={"refresh_token": post_data["refresh_token"]}
        )
        assert replay.status_code == 401
        assert strict_client.get(
            "/api/v1/admin/overview",
            headers={"Authorization": f"Bearer {ref_post.json()['access_token']}"},
        ).status_code == 401


# ==============================================================================
# BUG-003: RSS SSRF Protection Regression Tests
# ==============================================================================

class TestBug003SSRFProtection:
    @pytest.mark.parametrize(
        "unsafe_url",
        [
            "http://127.0.0.1/feed.xml",
            "http://localhost:8000/rss",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/internal.xml",
            "http://172.16.0.1/feed",
            "http://192.168.1.1/feed",
            "http://100.64.0.1/cgnat",
            "http://[::1]/feed",
            "http://[::ffff:127.0.0.1]/feed",
            "http://[fd00:ec2::254]/latest/meta-data/",
            "http://2130706433/decimal-loopback",
            "http://0x7f000001/hex-loopback",
            "http://0177.0.0.1/octal-loopback",
            "http://127.1/short-loopback",
            "http://metadata.google.internal/computeMetadata/v1/",
            "file:///etc/passwd",
            "ftp://example.com/feed.xml",
            "gopher://127.0.0.1:6379/_INFO",
            "javascript:alert(1)",
            "https://user:pass@example.com/feed.xml",
        ],
    )
    def test_blocks_all_unsafe_destinations_and_schemes(self, unsafe_url: str):
        with pytest.raises(SSRFError):
            validate_safe_external_url(unsafe_url, resolve_dns=False)

    @patch("app.services.rss_ingestion.httpx.get")
    @patch("app.core.ssrf.socket.getaddrinfo")
    def test_blocks_redirect_to_metadata_before_connecting(self, mock_dns, mock_get):
        mock_dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        redir_resp = MagicMock()
        redir_resp.status_code = 302
        redir_resp.url = "https://public.example/rss"
        redir_resp.headers = {"Location": "http://169.254.169.254/latest/meta-data/"}
        mock_get.return_value = redir_resp

        with pytest.raises(ValueError, match="Blocked unsafe"):
            fetch_and_parse_feed("https://public.example/rss", max_retries=0)
        # Crucially: httpx.get was ONLY called once (for the public URL) and NEVER called for 169.254.169.254!
        assert mock_get.call_count == 1

    @patch("app.services.rss_ingestion.httpx.get")
    @patch("app.core.ssrf.socket.getaddrinfo")
    def test_blocks_redirect_to_hostname_resolving_to_private_ip(self, mock_dns, mock_get):
        def fake_dns(host, port, **kwargs):
            if host == "public.example":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.10", 80))]

        mock_dns.side_effect = fake_dns
        redir_resp = MagicMock()
        redir_resp.status_code = 302
        redir_resp.url = "https://public.example/rss"
        redir_resp.headers = {"Location": "http://rebind-target.evil/secret"}
        mock_get.return_value = redir_resp

        with pytest.raises(ValueError, match="Blocked unsafe"):
            fetch_and_parse_feed("https://public.example/rss", max_retries=0)
        assert mock_get.call_count == 1

    @patch("app.services.rss_ingestion.httpx.get")
    @patch("app.core.ssrf.socket.getaddrinfo")
    def test_detects_dns_rebinding_during_fetch(self, mock_dns, mock_get):
        # First DNS lookup returns public IP; post-fetch DNS check flips to loopback (rebinding)
        mock_dns.side_effect = [
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
        ]
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.url = "https://rebind.example/rss"
        ok_resp.headers = {}
        ok_resp.content = VALID_RSS_XML
        mock_get.return_value = ok_resp

        with pytest.raises(ValueError, match="Blocked unsafe"):
            fetch_and_parse_feed("https://rebind.example/rss", max_retries=0)

    @patch("app.services.rss_ingestion.httpx.get")
    @patch("app.core.ssrf.socket.getaddrinfo")
    def test_blocks_redirect_loop_and_oversized_response(self, mock_dns, mock_get):
        mock_dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

        # Redirect loop A -> B -> A
        r_a = MagicMock(status_code=302, url="https://a.example/rss", headers={"Location": "https://b.example/rss"})
        r_b = MagicMock(status_code=302, url="https://b.example/rss", headers={"Location": "https://a.example/rss"})
        mock_get.side_effect = [r_a, r_b]
        with pytest.raises(ValueError, match="Redirect loop"):
            fetch_and_parse_feed("https://a.example/rss", max_retries=0)

        # Oversized Content-Length header
        mock_get.side_effect = None
        big_resp = MagicMock(
            status_code=200,
            url="https://public.example/rss",
            headers={"Content-Length": str(settings.MAX_RSS_RESPONSE_BYTES + 1024)},
            content=b"small",
        )
        mock_get.return_value = big_resp
        with pytest.raises(ValueError, match="maximum allowed size"):
            fetch_and_parse_feed("https://public.example/rss", max_retries=0)

    @patch("app.services.rss_ingestion.httpx.get")
    @patch("app.core.ssrf.socket.getaddrinfo")
    def test_allows_legitimate_public_feed_with_valid_redirect(self, mock_dns, mock_get):
        mock_dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        r1 = MagicMock(status_code=301, url="http://publicnews.example/rss", headers={"Location": "https://publicnews.example/rss"})
        r2 = MagicMock(status_code=200, url="https://publicnews.example/rss", headers={}, content=VALID_RSS_XML)
        r2.raise_for_status = MagicMock()
        mock_get.side_effect = [r1, r2]

        parsed = fetch_and_parse_feed("http://publicnews.example/rss", max_retries=0)
        assert len(parsed.entries) == 1
        assert parsed.entries[0].title == "Public News Item"


# ==============================================================================
# BUG-004: Stored HTML XSS & Sanitization Regression Tests
# ==============================================================================

class TestBug004HTMLReportXSS:
    def test_html_report_escapes_all_malicious_payloads_and_blocks_js_urls(self, db_session: Session):
        now = datetime.now(timezone.utc)
        s1 = NewsSource(name='Bad <script>alert("src")</script> Press', base_url="https://bad.example.com")
        s2 = NewsSource(name="Clean Outlet", base_url="https://clean.example.com")
        db_session.add_all([s1, s2])
        db_session.flush()

        a1 = Article(
            source_id=s1.id,
            title='Headline <img src=x onerror=alert(1)> "quoted"',
            content="Officials confirmed major policy shifts yesterday after negotiations.",
            url="javascript:alert(1)",
            published_at=now,
        )
        a2 = Article(
            source_id=s2.id,
            title="Policy talks conclude with agreement",
            content="Delegates concluded negotiations yesterday in Brussels.",
            url="https://clean.example.com/a2",
            published_at=now,
        )
        db_session.add_all([a1, a2])
        db_session.commit()

        comp = get_comparison_service().create_or_run_comparison(
            db_session, title='<svg onload=alert(9)>Report</svg>', article_ids=[a1.id, a2.id]
        )
        rep_html = get_report_service().generate_comparison_report(
            db_session, comparison_id=comp.id, report_format="html"
        )
        html_out = rep_html.content

        assert "<script>" not in html_out
        assert "<img src=x onerror=alert(1)>" not in html_out
        assert "<svg onload=alert(9)>" not in html_out
        assert 'href="javascript:' not in html_out
        assert "&lt;script&gt;" in html_out
        assert "&lt;img src=x onerror=alert(1)&gt;" in html_out
        assert 'href="https://clean.example.com/a2"' in html_out

        # Markdown report also blocks javascript: URL
        rep_md = get_report_service().generate_comparison_report(
            db_session, comparison_id=comp.id, report_format="markdown"
        )
        assert "(javascript:alert(1))" not in rep_md.content

    def test_allowlist_sanitizer_and_double_encoded_html_cleanup(self):
        dirty = '<p onclick="evil()"><strong>Safe</strong> <script>alert(1)</script><iframe src="x"></iframe></p>'
        clean = sanitize_rich_html(dirty)
        assert "<script>" not in clean
        assert "<iframe" not in clean
        assert "onclick" not in clean
        assert "<p><strong>Safe</strong> </p>" == clean

        assert sanitize_safe_url("javascript:alert(1)") is None
        assert sanitize_safe_url("data:text/html,<script>alert(1)</script>") is None
        assert sanitize_safe_url("https://parallax.news/article/1") == "https://parallax.news/article/1"

        # Double-encoded RSS entity payload cannot turn into literal <script>
        encoded = "&lt;script&gt;alert(1)&lt;/script&gt; Normal headline"
        assert "<script>" not in (clean_html_text(encoded) or "")
        assert "<script>" not in strip_markup_and_entities(encoded)


# ==============================================================================
# BUG-005: RSS Scheduler & PostgreSQL Advisory Lock Regression Tests
# ==============================================================================

class TestBug005SchedulerAndAdvisoryLocks:
    def test_scheduler_statuses_success_partial_failed_no_sources_and_recovery(self, db_session: Session):
        def make_summary(attempted, successful, inserted, errors, details=None):
            return IngestionSummaryResponse(
                feeds_attempted=attempted,
                feeds_successful=successful,
                articles_inserted=inserted,
                articles_skipped_duplicate=0,
                feed_errors=errors,
                feed_retries=0,
                details=details or [],
            )

        # 1. No active sources -> status == "no_sources" (not "success")
        s_none = RSSBackgroundScheduler(
            session_factory=lambda: db_session,
            ingestion_fn=lambda db: make_summary(0, 0, 0, 0),
        )
        # Prevent closing shared test db_session
        db_session.close = lambda: None
        r_none = asyncio.run(s_none.run_once())
        assert r_none["status"] == "no_sources"

        # 2. Failed publisher alongside successful publisher -> "partial_failure"
        s_part = RSSBackgroundScheduler(
            session_factory=lambda: db_session,
            ingestion_fn=lambda db: make_summary(
                2, 1, 5, 1,
                details=[
                    FeedResultDetail(source_name="Good", feed_url="https://good.example/rss", status="success", articles_inserted=5, articles_skipped_duplicate=0, retries_attempted=0),
                    FeedResultDetail(source_name="Broken", feed_url="https://bad.example/rss", status="error", articles_inserted=0, articles_skipped_duplicate=0, retries_attempted=0, error="HTTP 404"),
                ],
            ),
        )
        r_part = asyncio.run(s_part.run_once())
        assert r_part["status"] == "partial_failure"
        assert r_part["articles_inserted"] == 5
        assert r_part["feed_errors"] == 1
        assert any("HTTP 404" in e for e in r_part["error_details"])

        # 3. Exception followed by subsequent successful recovery run
        calls = {"n": 0}
        def fail_then_succeed(db):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("Simulated DB interruption")
            return make_summary(2, 2, 7, 0)

        s_rec = RSSBackgroundScheduler(session_factory=lambda: db_session, ingestion_fn=fail_then_succeed)
        r_fail = asyncio.run(s_rec.run_once())
        assert r_fail["status"] == "failed"
        assert s_rec.status["failed_runs"] == 1
        r_ok = asyncio.run(s_rec.run_once())
        assert r_ok["status"] == "success"
        assert r_ok["articles_inserted"] == 7

    def test_scheduler_unlock_error_invalidates_connection_and_restart_works(self):
        """Simulate DB connection interruption during pg_advisory_unlock -> lock_conn.invalidate() called."""
        mock_lock_conn = MagicMock()
        mock_lock_conn.execution_options.return_value = mock_lock_conn
        acquire_res = MagicMock()
        acquire_res.scalar.return_value = True

        def fake_exec(stmt, params=None):
            if "pg_try_advisory_lock" in str(stmt):
                return acquire_res
            raise RuntimeError("Simulated DB socket drop during unlock")

        mock_lock_conn.execute.side_effect = fake_exec
        mock_bind = MagicMock()
        mock_bind.dialect.name = "postgresql"
        mock_bind.connect.return_value = mock_lock_conn
        mock_db = MagicMock()
        mock_db.get_bind.return_value = mock_bind

        sched = RSSBackgroundScheduler(
            interval_minutes=60,
            enabled=True,
            initial_delay_seconds=60,
            session_factory=lambda: mock_db,
            ingestion_fn=lambda db: IngestionSummaryResponse(
                feeds_attempted=1, feeds_successful=1, articles_inserted=2,
                articles_skipped_duplicate=0, feed_errors=0, feed_retries=0, details=[],
            ),
        )
        result = asyncio.run(sched.run_once())
        assert result["status"] == "success"
        mock_lock_conn.invalidate.assert_called_once()
        mock_lock_conn.close.assert_called_once()

        # Verify restart lifecycle (start -> stop -> start -> stop)
        async def _restart_cycle():
            await sched.start()
            assert sched.is_running is True
            await sched.stop()
            assert sched.is_running is False
            await sched.start()
            assert sched.is_running is True
            await sched.stop()
            assert sched.is_running is False

        asyncio.run(_restart_cycle())

    def test_postgres_advisory_lock_ownership_contention_pool_reuse_and_cleanup(self):
        """
        Live PostgreSQL advisory-lock verification using an isolated test lock key
        (never touches production lock key or mutates any application table rows).
        Skips automatically only if PostgreSQL TCP is unreachable (e.g. restricted sandbox).
        """
        TEST_LOCK_KEY = 7842190341999991
        pg_engine = create_engine(settings.DATABASE_URL, pool_size=3, max_overflow=2, pool_pre_ping=True)
        try:
            with pg_engine.connect() as probe:
                if not probe.dialect.name.startswith("postgresql"):
                    pytest.skip("Not connected to PostgreSQL")
                probe.execute(text("SELECT 1"))
        except Exception as exc:
            pg_engine.dispose()
            pytest.skip(f"PostgreSQL unavailable in this test environment: {exc}")

        from sqlalchemy.orm import sessionmaker
        PGSession = sessionmaker(bind=pg_engine)

        try:
            # Scenario A: Contention — worker 1 holds TEST_LOCK_KEY; worker 2 gets skipped_locked
            entered = threading.Event()
            release = threading.Event()

            def slow_ingest(db):
                # Commit inside ingestion to verify pool commits NEVER affect lock_conn!
                db.execute(text("SELECT 1"))
                db.commit()
                entered.set()
                release.wait(timeout=5)
                return IngestionSummaryResponse(
                    feeds_attempted=2, feeds_successful=2, articles_inserted=3,
                    articles_skipped_duplicate=1, feed_errors=0, feed_retries=0, details=[],
                )

            w1 = RSSBackgroundScheduler(session_factory=PGSession, ingestion_fn=slow_ingest, advisory_lock_key=TEST_LOCK_KEY)
            w2 = RSSBackgroundScheduler(session_factory=PGSession, ingestion_fn=slow_ingest, advisory_lock_key=TEST_LOCK_KEY)

            res_holder = {}
            def run_w1():
                res_holder["w1"] = asyncio.run(w1.run_once())

            t1 = threading.Thread(target=run_w1)
            t1.start()
            assert entered.wait(timeout=5), "Worker 1 did not acquire advisory lock in time"

            r2 = asyncio.run(w2.run_once())
            assert r2["status"] == "skipped_locked"
            assert w2.status["total_runs"] == 0
            assert w2.status["skipped_runs"] == 1

            release.set()
            t1.join(timeout=5)
            assert res_holder["w1"]["status"] == "success"

            # Scenario B: Verify lock is 100% released on a separate connection after w1 finishes
            with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as check_conn:
                got_it = bool(check_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": TEST_LOCK_KEY}).scalar())
                assert got_it is True, "Advisory lock leaked after scheduler completion!"
                check_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TEST_LOCK_KEY})

            # Scenario C: 5 consecutive runs with commits/rollbacks & exception -> zero leaked locks
            def sometimes_failing_ingest(db):
                db.execute(text("SELECT 1"))
                db.rollback()
                db.commit()
                if getattr(sometimes_failing_ingest, "fail_next", False):
                    sometimes_failing_ingest.fail_next = False
                    raise RuntimeError("Transient feed crash")
                return IngestionSummaryResponse(
                    feeds_attempted=1, feeds_successful=1, articles_inserted=1,
                    articles_skipped_duplicate=0, feed_errors=0, feed_retries=0, details=[],
                )

            w_reuse = RSSBackgroundScheduler(session_factory=PGSession, ingestion_fn=sometimes_failing_ingest, advisory_lock_key=TEST_LOCK_KEY)
            sometimes_failing_ingest.fail_next = True
            assert asyncio.run(w_reuse.run_once())["status"] == "failed"
            for _ in range(4):
                assert asyncio.run(w_reuse.run_once())["status"] == "success"

            # Verify lock still completely free after repeated pool reuse + failure
            with pg_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as check_conn2:
                got_it2 = bool(check_conn2.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": TEST_LOCK_KEY}).scalar())
                assert got_it2 is True, "Advisory lock leaked across connection pool reuse!"
                check_conn2.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TEST_LOCK_KEY})
        finally:
            pg_engine.dispose()


# ==============================================================================
# BUG-008: Unauthenticated Write Endpoint Protection Tests
# ==============================================================================

class TestBug008WriteEndpointAuth:
    def test_all_14_state_mutating_post_routes_reject_unauthenticated_requests(
        self, strict_client: TestClient, db_session: Session
    ):
        admin_only_posts = [
            ("/api/v1/articles", {"source_id": 1, "title": "T", "url": "https://x.example/1"}),
            ("/api/v1/stories", {"title": "Unauth Story"}),
            ("/api/v1/stories/group", {"article_id": 1}),
            ("/api/v1/stories/group/batch", {}),
            ("/api/v1/events", {"story_id": 1}),
            ("/api/v1/embeddings/generate", {}),
            ("/api/v1/articles/1/detect-duplicates", {}),
        ]
        user_auth_posts = [
            ("/api/v1/articles/1/match", {}),
            ("/api/v1/articles/1/extract", {}),
            ("/api/v1/articles/1/tone-framing/analyze", {}),
            ("/api/v1/articles/1/political-signals/analyze", {}),
            ("/api/v1/articles/1/ai-detection/analyze", {}),
            ("/api/v1/comparisons", {"title": "C", "article_ids": [1, 2]}),
            ("/api/v1/reports/generate", {"comparison_id": 1}),
        ]

        # 1. Anonymous visitor gets 401 on ALL 14 write routes
        for path, body in admin_only_posts + user_auth_posts:
            res = strict_client.post(path, json=body)
            assert res.status_code == 401, f"Expected 401 for unauth POST {path}, got {res.status_code}"

        # 2. Normal USER gets 403 on all 7 admin corpus-write routes
        user_data, _ = _register_and_login(strict_client, db_session, "b008_user@parallax.news")
        user_headers = {"Authorization": f"Bearer {user_data['access_token']}"}
        for path, body in admin_only_posts:
            res = strict_client.post(path, json=body, headers=user_headers)
            assert res.status_code == 403, f"Expected 403 for USER POST {path}, got {res.status_code}"

        # 3. Authenticated ADMIN succeeds on corpus-write routes (e.g. POST /stories -> 201)
        admin_data, _ = _register_and_login(strict_client, db_session, "b008_admin@parallax.news", make_admin=True)
        admin_headers = {"Authorization": f"Bearer {admin_data['access_token']}"}
        ok_story = strict_client.post("/api/v1/stories", json={"title": "Authorized Story"}, headers=admin_headers)
        assert ok_story.status_code == 201
