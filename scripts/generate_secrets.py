"""
Cryptographic Secret Generator for Parallax Staging & Production Environments.

Generates fresh, independent high-entropy credentials for:
- JWT_SECRET_KEY (256-bit / 64 hex chars)
- QDRANT_API_KEY (256-bit URL-safe)
- POSTGRES_PASSWORD (URL-safe alphanumeric to avoid shell/URI escaping issues)

NEVER writes secrets into tracked Git files. Print to stdout or redirect to a
gitignored local file (e.g. `.env.staging` or your cloud secret manager).

Usage:
    python scripts/generate_secrets.py --env staging
    python scripts/generate_secrets.py --env production
"""

import argparse
import secrets
import string


def _safe_db_password(length: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate fresh Parallax environment secrets")
    parser.add_argument("--env", choices=["staging", "production"], default="staging")
    args = parser.parse_args()

    print(f"# Fresh generated secrets for {args.env.upper()} — store ONLY in your secret manager or gitignored .env.{args.env}")
    print(f"JWT_SECRET_KEY={secrets.token_hex(32)}")
    print(f"QDRANT_API_KEY={secrets.token_urlsafe(32)}")
    print(f"POSTGRES_PASSWORD={_safe_db_password(32)}")


if __name__ == "__main__":
    main()
