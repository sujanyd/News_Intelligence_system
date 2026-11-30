"""
Pydantic v2 schemas for Administrative Portal.
"""

from datetime import datetime
from typing import Any, Optional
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
    setting_value: str
    description: Optional[str] = None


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


class AdminStatsOverviewResponse(BaseModel):
    total_users: int
    active_users: int
    total_articles: int
    total_events: int
    total_sources: int
    active_sources: int
    ingestion_jobs_24h: int
    failed_jobs_24h: int
    total_bookmarks: int
    total_collections: int
