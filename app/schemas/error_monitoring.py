"""
Pydantic Schemas for Centralized Error Monitoring & Frontend Telemetry.

Strictly matches docs/error-monitoring/API_CONTRACT.md (v1).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


ErrorSeverity = Literal["debug", "info", "warning", "error", "critical"]
ErrorIssueStatus = Literal[
    "open",
    "acknowledged",
    "investigating",
    "resolved",
    "ignored",
    "reopened",
]
ErrorService = Literal[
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
]
ErrorExportFormat = Literal["json", "markdown"]
ErrorTrendBucket = Literal["hour", "day"]
ErrorIssueSortBy = Literal["last_seen_at", "first_seen_at", "occurrence_count", "severity"]
SortOrder = Literal["desc", "asc"]


# ---------------------------------------------------------------------------
# Telemetry Submission Schemas
# ---------------------------------------------------------------------------


class FrontendErrorTelemetryRequest(BaseModel):
    """Untrusted client-side error diagnostic payload."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=1000)
    exception_type: str = Field(default="FrontendError", min_length=1, max_length=150)
    error_code: Optional[str] = Field(default=None, max_length=100)
    severity: ErrorSeverity = Field(default="error")
    source_file: Optional[str] = Field(default=None, max_length=512)
    function_name: Optional[str] = Field(default=None, max_length=255)
    line_number: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    stack_trace: Optional[str] = Field(default=None, max_length=8000)
    route: Optional[str] = Field(default=None, max_length=512)
    component_stack: Optional[str] = Field(default=None, max_length=4000)
    request_id: Optional[str] = Field(default=None, max_length=64)
    release: Optional[str] = Field(default=None, max_length=64)
    browser_info: Optional[str] = Field(default=None, max_length=255)
    http_status: Optional[int] = Field(default=None, ge=100, le=599)
    api_endpoint: Optional[str] = Field(default=None, max_length=512)
    metadata: Optional[Dict[str, Any]] = Field(default=None)

    @field_validator("metadata")
    @classmethod
    def validate_metadata_size(cls, value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if value is not None and len(value) > 20:
            raise ValueError("metadata may contain at most 20 keys.")
        return value


class FrontendErrorTelemetryResponse(BaseModel):
    accepted: bool
    issue_id: Optional[int] = None
    fingerprint: str
    request_id: str
    status: str


# ---------------------------------------------------------------------------
# Admin Error Monitoring Read / Write Schemas
# ---------------------------------------------------------------------------


class ErrorTopIssueItem(BaseModel):
    id: int
    fingerprint: str
    service: str
    severity: str
    status: str
    error_code: Optional[str] = None
    exception_type: str
    title: str
    occurrence_count: int
    first_seen_at: datetime
    last_seen_at: datetime


class ErrorSummaryResponse(BaseModel):
    window_hours: int
    total_issues: int
    open_issues: int
    reopened_issues: int
    resolved_issues: int
    ignored_issues: int
    critical_open_issues: int
    occurrences_in_window: int
    affected_services_count: int
    severity_breakdown: Dict[str, int]
    status_breakdown: Dict[str, int]
    top_issues: List[ErrorTopIssueItem]


class ErrorTrendPoint(BaseModel):
    bucket_start: datetime
    total: int
    critical: int
    error: int
    warning: int


class ErrorTrendsResponse(BaseModel):
    window_hours: int
    bucket: ErrorTrendBucket
    service: Optional[str] = None
    severity: Optional[str] = None
    points: List[ErrorTrendPoint]


class ErrorServiceBreakdownItem(BaseModel):
    service: str
    total_issues: int
    open_issues: int
    critical_open_issues: int
    occurrences_in_window: int
    last_error_at: Optional[datetime] = None


class ErrorServicesResponse(BaseModel):
    window_hours: int
    services: List[ErrorServiceBreakdownItem]


class ErrorIssueSummary(BaseModel):
    id: int
    fingerprint: str
    service: str
    severity: str
    status: str
    error_code: Optional[str] = None
    exception_type: str
    title: str
    sanitized_message: str
    source_file: Optional[str] = None
    function_name: Optional[str] = None
    line_number: Optional[int] = None
    release: Optional[str] = None
    environment: str
    occurrence_count: int
    reopened_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: Optional[datetime] = None
    last_request_id: Optional[str] = None


class ErrorIssueListResponse(BaseModel):
    total: int
    skip: int
    limit: int
    items: List[ErrorIssueSummary]


class ErrorOccurrenceResponse(BaseModel):
    id: int
    issue_id: int
    request_id: Optional[str] = None
    severity: str
    service: str
    error_code: Optional[str] = None
    exception_type: str
    sanitized_message: str
    stack_trace: Optional[str] = None
    source_file: Optional[str] = None
    function_name: Optional[str] = None
    line_number: Optional[int] = None
    http_method: Optional[str] = None
    http_path: Optional[str] = None
    http_status: Optional[int] = None
    user_id: Optional[int] = None
    release: Optional[str] = None
    environment: str
    context_json: Optional[Dict[str, Any]] = None
    occurred_at: datetime


class ErrorOccurrenceListResponse(BaseModel):
    issue_id: int
    total: int
    skip: int
    limit: int
    items: List[ErrorOccurrenceResponse]


class ErrorStatusHistoryResponse(BaseModel):
    id: int
    issue_id: int
    from_status: Optional[str] = None
    to_status: str
    changed_by_user_id: Optional[int] = None
    changed_by_email: Optional[str] = None
    note: Optional[str] = None
    is_automated: bool
    created_at: datetime


class ErrorIssueDetailResponse(ErrorIssueSummary):
    latest_stack_trace: Optional[str] = None
    latest_occurrence: Optional[ErrorOccurrenceResponse] = None
    status_history: List[ErrorStatusHistoryResponse]


class ErrorIssueStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ErrorIssueStatus
    note: Optional[str] = Field(default=None, max_length=2000)


class ErrorIssueNoteCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(..., min_length=1, max_length=2000)


class ErrorMonitoringHealthResponse(BaseModel):
    status: Literal["healthy", "degraded", "unhealthy"]
    checked_at: datetime
    release: str
    environment: str
    components: Dict[str, Any]
    error_counts: Dict[str, int]
    alerts: Dict[str, int]
