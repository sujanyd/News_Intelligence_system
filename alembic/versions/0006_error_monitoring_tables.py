"""Add centralized error monitoring tables (error_issues, error_occurrences, error_status_history).

Revision ID: 0006_error_monitoring_tables
Revises: 0005_mfa_session_and_pending_secret
Create Date: 2026-12-23 09:30:00.000000
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0006_error_monitoring_tables"
down_revision: Union[str, None] = "0005_mfa_session_and_pending_secret"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("error_issues"):
        op.create_table(
            "error_issues",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("fingerprint", sa.String(length=64), nullable=False),
            sa.Column("service", sa.String(length=64), nullable=False, server_default="unknown"),
            sa.Column("severity", sa.String(length=16), nullable=False, server_default="error"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
            sa.Column("error_code", sa.String(length=100), nullable=True),
            sa.Column("exception_type", sa.String(length=150), nullable=False),
            sa.Column("title", sa.String(length=300), nullable=False),
            sa.Column("sanitized_message", sa.Text(), nullable=False),
            sa.Column("source_file", sa.String(length=512), nullable=True),
            sa.Column("function_name", sa.String(length=255), nullable=True),
            sa.Column("line_number", sa.Integer(), nullable=True),
            sa.Column("release", sa.String(length=64), nullable=True),
            sa.Column("environment", sa.String(length=32), nullable=False, server_default="development"),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("reopened_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "first_seen_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "last_seen_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_request_id", sa.String(length=64), nullable=True),
            sa.Column("latest_stack_trace", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.CheckConstraint(
                "severity IN ('debug', 'info', 'warning', 'error', 'critical')",
                name="ck_error_issues_severity",
            ),
            sa.CheckConstraint(
                "status IN ('open', 'acknowledged', 'investigating', 'resolved', 'ignored', 'reopened')",
                name="ck_error_issues_status",
            ),
            sa.CheckConstraint("occurrence_count >= 1", name="ck_error_issues_occurrence_count_pos"),
            sa.CheckConstraint("reopened_count >= 0", name="ck_error_issues_reopened_count_nonneg"),
            sa.UniqueConstraint("fingerprint", name="uq_error_issues_fingerprint"),
        )
        op.create_index("ix_error_issues_id", "error_issues", ["id"])
        op.create_index("ix_error_issues_fingerprint", "error_issues", ["fingerprint"], unique=True)
        op.create_index("ix_error_issues_service", "error_issues", ["service"])
        op.create_index("ix_error_issues_severity", "error_issues", ["severity"])
        op.create_index("ix_error_issues_status", "error_issues", ["status"])
        op.create_index("ix_error_issues_error_code", "error_issues", ["error_code"])
        op.create_index("ix_error_issues_exception_type", "error_issues", ["exception_type"])
        op.create_index("ix_error_issues_release", "error_issues", ["release"])
        op.create_index("ix_error_issues_first_seen_at", "error_issues", ["first_seen_at"])
        op.create_index("ix_error_issues_last_seen_at", "error_issues", ["last_seen_at"])
        op.create_index("ix_error_issues_last_request_id", "error_issues", ["last_request_id"])
        op.create_index(
            "ix_error_issues_status_severity_last_seen",
            "error_issues",
            ["status", "severity", "last_seen_at"],
        )
        op.create_index(
            "ix_error_issues_service_last_seen",
            "error_issues",
            ["service", "last_seen_at"],
        )

    if not inspector.has_table("error_occurrences"):
        op.create_table(
            "error_occurrences",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "issue_id",
                sa.Integer(),
                sa.ForeignKey("error_issues.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("request_id", sa.String(length=64), nullable=True),
            sa.Column("severity", sa.String(length=16), nullable=False, server_default="error"),
            sa.Column("service", sa.String(length=64), nullable=False, server_default="unknown"),
            sa.Column("error_code", sa.String(length=100), nullable=True),
            sa.Column("exception_type", sa.String(length=150), nullable=False),
            sa.Column("sanitized_message", sa.Text(), nullable=False),
            sa.Column("stack_trace", sa.Text(), nullable=True),
            sa.Column("source_file", sa.String(length=512), nullable=True),
            sa.Column("function_name", sa.String(length=255), nullable=True),
            sa.Column("line_number", sa.Integer(), nullable=True),
            sa.Column("http_method", sa.String(length=16), nullable=True),
            sa.Column("http_path", sa.String(length=512), nullable=True),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("release", sa.String(length=64), nullable=True),
            sa.Column("environment", sa.String(length=32), nullable=False, server_default="development"),
            sa.Column("context_json", sa.Text(), nullable=True),
            sa.Column(
                "occurred_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.CheckConstraint(
                "severity IN ('debug', 'info', 'warning', 'error', 'critical')",
                name="ck_error_occurrences_severity",
            ),
        )
        op.create_index("ix_error_occurrences_id", "error_occurrences", ["id"])
        op.create_index("ix_error_occurrences_issue_id", "error_occurrences", ["issue_id"])
        op.create_index("ix_error_occurrences_request_id", "error_occurrences", ["request_id"])
        op.create_index("ix_error_occurrences_severity", "error_occurrences", ["severity"])
        op.create_index("ix_error_occurrences_service", "error_occurrences", ["service"])
        op.create_index("ix_error_occurrences_user_id", "error_occurrences", ["user_id"])
        op.create_index("ix_error_occurrences_occurred_at", "error_occurrences", ["occurred_at"])
        op.create_index(
            "ix_error_occurrences_issue_occurred",
            "error_occurrences",
            ["issue_id", "occurred_at"],
        )
        op.create_index(
            "ix_error_occurrences_service_occurred",
            "error_occurrences",
            ["service", "occurred_at"],
        )

    if not inspector.has_table("error_status_history"):
        op.create_table(
            "error_status_history",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "issue_id",
                sa.Integer(),
                sa.ForeignKey("error_issues.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("from_status", sa.String(length=24), nullable=True),
            sa.Column("to_status", sa.String(length=24), nullable=False),
            sa.Column(
                "changed_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("changed_by_email", sa.String(length=255), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("is_automated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.CheckConstraint(
                "to_status IN ('open', 'acknowledged', 'investigating', 'resolved', 'ignored', 'reopened')",
                name="ck_error_status_history_to_status",
            ),
        )
        op.create_index("ix_error_status_history_id", "error_status_history", ["id"])
        op.create_index("ix_error_status_history_issue_id", "error_status_history", ["issue_id"])
        op.create_index(
            "ix_error_status_history_changed_by_user_id",
            "error_status_history",
            ["changed_by_user_id"],
        )
        op.create_index("ix_error_status_history_created_at", "error_status_history", ["created_at"])
        op.create_index(
            "ix_error_status_history_issue_created",
            "error_status_history",
            ["issue_id", "created_at"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("error_status_history"):
        op.drop_table("error_status_history")
    if inspector.has_table("error_occurrences"):
        op.drop_table("error_occurrences")
    if inspector.has_table("error_issues"):
        op.drop_table("error_issues")
