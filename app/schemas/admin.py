"""
Pydantic v2 schemas for Administrative Portal.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class AdminAuditLogResponse(BaseModel):
    id: int
    actor_user_id: Optional[int] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    sanitized_change_summary: str
    ip_address: Optional[str] = None
    request_id: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SystemSettingResponse(BaseModel):
    id: int
    setting_key: str
    setting_value: str
    description: Optional[str] = None
    updated_by_user_id: Optional[int] = None
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SystemSettingUpdate(BaseModel):
    setting_value: str = Field(..., max_length=2000)
    description: Optional[str] = Field(None, max_length=255)


class IngestionJobRunResponse(BaseModel):
    id: int
    source_id: Optional[int] = None
    source_name: Optional[str] = None
    job_status: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    articles_collected: int
    duplicates_skipped: int
    error_summary: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AIUsageLogResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    operation_type: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    estimated_cost: float
    request_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AIUsageSummaryResponse(BaseModel):
    daily_global_quota: int
    daily_user_quota: int
    requests_today: int
    estimated_cost_today: float
    recent_logs: List[AIUsageLogResponse]


class AdminStatsOverviewResponse(BaseModel):
    total_users: int
    active_users: int
    suspended_users: int = 0
    total_articles: int
    total_events: int
    total_sources: int
    active_sources: int
    ingestion_jobs_24h: int
    failed_jobs_24h: int
    total_bookmarks: int
    total_collections: int
    pending_feedback_count: int = 0
    ai_requests_24h: int = 0
    ai_estimated_cost_24h: float = 0.0
    # Live runtime telemetry (never hardcoded in frontend)
    database_status: str = "connected"
    database_dialect: str = "unknown"
    database_table_count: int = 0
    qdrant_status: str = "unknown"
    qdrant_vector_count: int = 0
    embedding_provider: str = ""
    embedding_dimensions: int = 0
    scheduler_enabled: bool = False
    scheduler_running: bool = False
    scheduler_interval_minutes: int = 0
    google_oauth_enabled: bool = False
    email_delivery_configured: bool = False
    maintenance_mode: bool = False


class AdminDiagnosticsResponse(BaseModel):
    environment: str
    version: str
    database_ok: bool
    database_dialect: str
    database_table_count: int
    qdrant_ok: bool
    qdrant_vector_count: int
    embedding_provider: str
    embedding_model: str
    embedding_dimensions: int
    scheduler: Dict[str, Any]
    metrics: Dict[str, Any]
    google_oauth_enabled: bool
    email_delivery_configured: bool
