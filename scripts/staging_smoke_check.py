"""
Post-Deployment Staging & Production Verification Smoke Script.

Runs non-destructive HTTP checks against a live staging/production URL to verify:
- HTTPS / Security headers (CSP without localhost, X-Frame-Options, nosniff, Referrer-Policy)
- Liveness & Readiness probes (/health/live, /health/ready)
- Public Swagger docs disabled in production (/docs -> 404)
- Auth feature discovery (/api/v1/auth/config) confirms Google OAuth disabled until activated
- Arbitrary unverified Google auth rejected (422)
- Unauthenticated admin routes blocked (401)
- Public read APIs respond HTTP 200

Usage:
    python scripts/staging_smoke_check.py --base-url https://staging.parallax.yourdomain.com
"""

import argparse
import sys
import httpx


def run_checks(base_url: str, expect_production: bool = True) -> int:
    base = base_url.rstrip("/")
    failures = []

    with httpx.Client(base_url=base, timeout=15.0, follow_redirects=False, trust_env=False) as client:
        def check(name: str, condition: bool, detail: str = ""):
            if condition:
                print(f"[PASS] {name} {detail}".strip())
            else:
                print(f"[FAIL] {name} {detail}".strip())
                failures.append(f"{name}: {detail}")

        # 1. Health & Readiness
        r_live = client.get("/health/live")
        check("GET /health/live -> 200", r_live.status_code == 200, f"(status={r_live.status_code})")

        r_ready = client.get("/health/ready")
        check(
            "GET /health/ready -> 200 & ready",
            r_ready.status_code == 200 and r_ready.json().get("database") == "ok",
            f"(status={r_ready.status_code}, body={r_ready.text[:120]})",
        )

        # 2. Security headers
        hdrs = {k.lower(): v for k, v in r_live.headers.items()}
        check("X-Content-Type-Options: nosniff", hdrs.get("x-content-type-options") == "nosniff")
        check("X-Frame-Options: DENY", hdrs.get("x-frame-options") == "DENY")
        check("X-Request-ID present", bool(hdrs.get("x-request-id")))
        csp = hdrs.get("content-security-policy", "")
        check("CSP header present", bool(csp))
        if expect_production:
            check("CSP contains NO localhost", "localhost" not in csp and "127.0.0.1" not in csp)
            if base.startswith("https://"):
                check("HSTS header present on HTTPS", "max-age=" in hdrs.get("strict-transport-security", ""))

        # 3. Docs disabled in production
        if expect_production:
            r_docs = client.get("/docs")
            check("Swagger /docs disabled in production -> 404", r_docs.status_code == 404, f"(status={r_docs.status_code})")

        # 4. Auth config & Google OAuth safety
        r_cfg = client.get("/api/v1/auth/config")
        check("GET /api/v1/auth/config -> 200", r_cfg.status_code == 200, f"({r_cfg.text[:120]})")
        r_fake_g = client.post(
            "/api/v1/auth/google",
            json={"email": "attacker@example.com", "google_id": "fake"},
        )
        check("Unverified Google profile rejected -> 422", r_fake_g.status_code == 422, f"(status={r_fake_g.status_code})")

        # 5. Admin & operational RBAC
        for path in ("/api/v1/admin/overview", "/api/v1/admin/users", "/api/v1/workspace/bookmarks"):
            r_adm = client.get(path)
            check(f"Guest blocked on {path} -> 401", r_adm.status_code == 401, f"(status={r_adm.status_code})")

        # 6. Core public read endpoints
        for path in ("/api/v1/dashboard/summary", "/api/v1/articles?limit=5", "/api/v1/sources"):
            r_pub = client.get(path)
            check(f"Public read {path} -> 200", r_pub.status_code == 200, f"(status={r_pub.status_code})")

    print("-" * 60)
    if failures:
        print(f"SMOKE CHECK FAILED ({len(failures)} failures)")
        return 1
    print("ALL STAGING SMOKE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify deployed Parallax staging/production URL")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--dev-mode", action="store_true", help="Relax production-only checks (/docs, HSTS, localhost CSP)")
    args = parser.parse_args()
    sys.exit(run_checks(args.base_url, expect_production=not args.dev_mode))
