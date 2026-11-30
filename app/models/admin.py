"""
Admin and Operations Models.

Defines:
- AdminAuditLog (append-only ledger of sensitive administrative operations)
- SystemSetting (runtime platform parameters)
- IngestionJobRun (operational execution history of RSS background jobs)
- AIUsageLog (token consumption and estimated cost tracking)
"""

from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db.base import Base


class AdminAuditLog(Base):
    """
    ADMIN_AUDIT_LOGS Table.
    Append-only audit trail recording sensitive administrative decisions and system modifications.
    """
    __tablename__ = "admin_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action = Column(String(100), nullable=False, index=True)  # 'user_suspended', 'source_disabled', 'event_merged', etc.
    resource_type = Column(String(50), nullable=False)  # 'user', 'source', 'article', 'event', 'setting'
    resource_id = Column(String(100), nullable=True)
    sanitized_change_summary = Column(Text, nullable=False)
    ip_address = Column(String(64), nullable=True)
    request_id = Column(String(64), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    actor = relationship("User")


class SystemSetting(Base):
    """
    SYSTEM_SETTINGS Table.
    Stores operational runtime toggles and limits (excluding sensitive infrastructure secrets).
    """
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, index=True)
    setting_key = Column(String(100), unique=True, nullable=False, index=True)
    setting_value = Column(Text, nullable=False)
    description = Column(String(255), nullable=True)
    updated_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_by = relationship("User")


class IngestionJobRun(Base):
    """
    INGESTION_JOB_RUNS Table.
    Records operational runs of the RSS background collector.
    """
    __tablename__ = "ingestion_job_runs"

    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(
        Integer,
        ForeignKey("news_sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_status = Column(String(30), nullable=False)  # 'success', 'partial_failure', 'failed'
    started_at = Column(DateTime(timezone=True), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    articles_collected = Column(Integer, default=0, nullable=False)
    duplicates_skipped = Column(Integer, default=0, nullable=False)
    error_summary = Column(Text, nullable=True)

    source = relationship("NewsSource")


class AIUsageLog(Base):
    """
    AI_USAGE_LOGS Table.
    Tracks token consumption, model choices, and estimated inference expenditure.
    """
    __tablename__ = "ai_usage_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    operation_type = Column(String(50), nullable=False)  # 'embedding', 'ai_detection', 'report_generation', 'extraction'
    provider = Column(String(50), nullable=False)  # 'sentence-transformers', 'local_heuristic', etc.
    model = Column(String(100), nullable=False)
    input_tokens = Column(Integer, default=0, nullable=False)
    output_tokens = Column(Integer, default=0, nullable=False)
    estimated_cost = Column(Float, default=0.0, nullable=False)
    request_status = Column(String(30), default="success", nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    user = relationship("User")
