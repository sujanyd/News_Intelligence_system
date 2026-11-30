"""
CLI Bootstrap Script to safely create or elevate the initial Administrator.
Usage:
  python scripts/bootstrap_admin.py --email admin@parallax.news --password SuperSecretAdminPass123! --name "Lead Administrator"
Or interactively:
  python scripts/bootstrap_admin.py
"""

import sys
import argparse
import getpass
from datetime import datetime, timezone
from sqlalchemy import select, func

from app.db.session import SessionLocal
from app.core.security import hash_password
from app.models.user import User, UserRole, AccountStatus
from app.models.workspace import UserPreferences


def bootstrap_admin(email: str, password: str, display_name: str | None = None):
    email_clean = email.strip().lower()
    if not email_clean or "@" not in email_clean:
        print("[-] Invalid email address.")
        sys.exit(1)

    if len(password) < 8:
        print("[-] Password must be at least 8 characters.")
        sys.exit(1)

    with SessionLocal() as db:
        user = db.execute(
            select(User).where(func.lower(User.email) == email_clean)
        ).scalar_one_or_none()

        if user:
            print(f"[*] Found existing user record with email: {email_clean}")
            user.role = UserRole.ADMIN
            user.account_status = AccountStatus.ACTIVE
            user.email_verified_at = datetime.now(timezone.utc)
            user.password_hash = hash_password(password)
            if display_name:
                user.display_name = display_name.strip()
            db.commit()
            print(f"[+] Successfully elevated existing user '{email_clean}' to role: ADMIN.")
        else:
            print(f"[*] Creating new Administrator account for: {email_clean}")
            admin_user = User(
                email=email_clean,
                password_hash=hash_password(password),
                display_name=display_name.strip() if display_name else "Administrator",
                role=UserRole.ADMIN,
                account_status=AccountStatus.ACTIVE,
                email_verified_at=datetime.now(timezone.utc),
            )
            db.add(admin_user)
            db.flush()

            pref = UserPreferences(
                user_id=admin_user.id,
                theme="system",
                preferred_language="en",
                timezone="UTC",
                personalization_enabled=True,
                email_notifications=True,
            )
            db.add(pref)
            db.commit()
            print(f"[+] Successfully created initial Administrator '{email_clean}' with role: ADMIN.")


def main():
    parser = argparse.ArgumentParser(description="Bootstrap Parallax Initial Administrator")
    parser.add_argument("--email", type=str, help="Administrator email address")
    parser.add_argument("--password", type=str, help="Administrator secure password")
    parser.add_argument("--name", type=str, help="Full name of administrator", default="Administrator")

    args = parser.parse_args()

    email = args.email
    password = args.password
    name = args.name

    if not email:
        email = input("Enter Administrator Email: ").strip()
    if not password:
        password = getpass.getpass("Enter Administrator Password (min 8 chars): ").strip()

    bootstrap_admin(email, password, name)


if __name__ == "__main__":
    main()
