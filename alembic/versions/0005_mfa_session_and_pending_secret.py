"""Add session-level MFA verification and separate pending MFA enrollment columns.

Revision ID: 0005_mfa_session_and_pending_secret
Revises: 0004_oauth_columns_and_indexes
Create Date: 2026-12-20 14:30:00.000000

Addresses BUG-001 (separate pending MFA enrollment from active MFA secret with expiry)
and BUG-002 (persist session-level mfa_verified on user_sessions).
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0005_mfa_session_and_pending_secret"
down_revision: Union[str, None] = "0004_oauth_columns_and_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_exists(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in inspector.get_columns(table_name))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("users"):
        if not _column_exists(inspector, "users", "pending_mfa_secret"):
            op.add_column("users", sa.Column("pending_mfa_secret", sa.String(length=512), nullable=True))
        if not _column_exists(inspector, "users", "pending_mfa_expires_at"):
            op.add_column("users", sa.Column("pending_mfa_expires_at", sa.DateTime(timezone=True), nullable=True))
        if bind.dialect.name == "postgresql":
            op.alter_column(
                "users",
                "mfa_secret",
                existing_type=sa.String(length=255),
                type_=sa.String(length=512),
                existing_nullable=True,
            )

    if inspector.has_table("user_sessions"):
        if not _column_exists(inspector, "user_sessions", "mfa_verified"):
            op.add_column(
                "user_sessions",
                sa.Column(
                    "mfa_verified",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("false"),
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("user_sessions") and _column_exists(inspector, "user_sessions", "mfa_verified"):
        op.drop_column("user_sessions", "mfa_verified")

    if inspector.has_table("users"):
        if _column_exists(inspector, "users", "pending_mfa_expires_at"):
            op.drop_column("users", "pending_mfa_expires_at")
        if _column_exists(inspector, "users", "pending_mfa_secret"):
            op.drop_column("users", "pending_mfa_secret")
