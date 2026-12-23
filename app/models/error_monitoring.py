"""
Centralized Error Monitoring ORM Models.

Defines:
- ErrorIssue (grouped unique error fingerprints with occurrence counters and status workflow)
- ErrorOccurrence (individual sanitized error instances tied to an issue and request ID)
- ErrorStatusHistory (audit trail of issue status transitions, automated reopenings, and admin notes)
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db.base import Base

ERROR_SEVERITIES = ("debug", "info", "warning", "error", "critical")
ERROR_ISSUE_STATUSES = (
    "open",
    "acknowledged",
    "investigating",
    "resolved",
    "ignored",
    "reopened",
)
ERROR_SERVICES = (
    "api",
    "frontend",
    "rss_ingestion",
    "scheduler",
    "content_extraction",
    "database",
    "qdrant",
    "embeddings",
    "matching",
    "stories_events",
    "nlp",
    "llm",
    "ai_detection",
    "political_signals",
    "comparison",
    "reporting",
    "auth",
    "google_oauth",
    "email",
    "unknown",
)


class ErrorIssue(Base):
    """
    ERROR_ISSUES Table.
    Represents a deduplicated error group keyed by a SHA-256 fingerprint.
    Tracks severity, service, source location, occurrence count, reopening count,
    and lifecycle status.
    """

    __tablename__ = "error_issues"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('debug', 'info', 'warning', 'error', 'critical')",
            name="ck_error_issues_severity",
        ),
        CheckConstraint(
            "status IN ('open', 'acknowledged', 'investigating', 'resolved', 'ignored', 'reopened')",
            name="ck_error_issues_status",
        ),
        CheckConstraint("occurrence_count >= 1", name="ck_error_issues_occurrence_count_pos"),
        CheckConstraint("reopened_count >= 0", name="ck_error_issues_reopened_count_nonneg"),
        Index("ix_error_issues_status_severity_last_seen", "status", "severity", "last_seen_at"),
        Index("ix_error_issues_service_last_seen", "service", "last_seen_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    fingerprint = Column(String(64), unique=True, nullable=False, index=True)
    service = Column(String(64), nullable=False, default="unknown", index=True)
    severity = Column(String(16), nullable=False, default="error", index=True)
    status = Column(String(24), nullable=False, default="open", index=True)
    error_code = Column(String(100), nullable=True, index=True)
    exception_type = Column(String(150), nullable=False, index=True)
    title = Column(String(300), nullable=False)
    sanitized_message = Column(Text, nullable=False)
    source_file = Column(String(512), nullable=True)
    function_name = Column(String(255), nullable=True)
    line_number = Column(Integer, nullable=True)
    release = Column(String(64), nullable=True, index=True)
    environment = Column(String(32), nullable=False, default="development")
    occurrence_count = Column(Integer, nullable=False, default=1)
    reopened_count = Column(Integer, nullable=False, default=0)
    first_seen_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    last_seen_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    last_request_id = Column(String(64), nullable=True, index=True)
    latest_stack_trace = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    occurrences = relationship(
        "ErrorOccurrence",
        back_populates="issue",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    status_history = relationship(
        "ErrorStatusHistory",
        back_populates="issue",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ErrorOccurrence(Base):
    """
    ERROR_OCCURRENCES Table.
    Individual redacted error events linked to a parent ErrorIssue and correlation request_id.
    """

    __tablename__ = "error_occurrences"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('debug', 'info', 'warning', 'error', 'critical')",
            name="ck_error_occurrences_severity",
        ),
        Index("ix_error_occurrences_issue_occurred", "issue_id", "occurred_at"),
        Index("ix_error_occurrences_service_occurred", "service", "occurred_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    issue_id = Column(
        Integer,
        ForeignKey("error_issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_id = Column(String(64), nullable=True, index=True)
    severity = Column(String(16), nullable=False, default="error", index=True)
    service = Column(String(64), nullable=False, default="unknown", index=True)
    error_code = Column(String(100), nullable=True)
    exception_type = Column(String(150), nullable=False)
    sanitized_message = Column(Text, nullable=False)
    stack_trace = Column(Text, nullable=True)
    source_file = Column(String(512), nullable=True)
    function_name = Column(String(255), nullable=True)
    line_number = Column(Integer, nullable=True)
    http_method = Column(String(16), nullable=True)
    http_path = Column(String(512), nullable=True)
    http_status = Column(Integer, nullable=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    release = Column(String(64), nullable=True)
    environment = Column(String(32), nullable=False, default="development")
    context_json = Column(Text, nullable=True)
    occurred_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    issue = relationship("ErrorIssue", back_populates="occurrences")
    user = relationship("User")


class ErrorStatusHistory(Base):
    """
    ERROR_STATUS_HISTORY Table.
    Append-only audit trail for issue status changes, automated reopenings, and admin notes.
    """

    __tablename__ = "error_status_history"
    __table_args__ = (
        CheckConstraint(
            "to_status IN ('open', 'acknowledged', 'investigating', 'resolved', 'ignored', 'reopened')",
            name="ck_error_status_history_to_status",
        ),
        Index("ix_error_status_history_issue_created", "issue_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    issue_id = Column(
        Integer,
        ForeignKey("error_issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_status = Column(String(24), nullable=True)
    to_status = Column(String(24), nullable=False)
    changed_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    changed_by_email = Column(String(255), nullable=True)
    note = Column(Text, nullable=True)
    is_automated = Column(Boolean, nullable=False, default=False)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    issue = relationship("ErrorIssue", back_populates="status_history")
    changed_by = relationship("User")
