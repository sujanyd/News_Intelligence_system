"""
Centralized Error Monitoring & Frontend Telemetry API Endpoints.

Implements all 11 routes specified in docs/error-monitoring/API_CONTRACT.md:
- POST /api/v1/telemetry/frontend-errors
- GET  /api/v1/admin/errors/summary
- GET  /api/v1/admin/errors/trends
- GET  /api/v1/admin/errors/services
- GET  /api/v1/admin/errors/issues
- GET  /api/v1/admin/errors/issues/{issue_id}
- GET  /api/v1/admin/errors/issues/{issue_id}/occurrences
- PATCH /api/v1/admin/errors/issues/{issue_id}/status
- POST /api/v1/admin/errors/issues/{issue_id}/notes
- GET  /api/v1/admin/errors/export
- GET  /api/v1/admin/errors/health
"""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_optional, require_admin
from app.core.config import settings
from app.core.redaction import redact_value, sanitize_stack_trace, sanitize_untrusted_text
from app.core.tracing import ensure_request_id, sanitize_request_id
from app.db.session import get_db
from app.models.user import User
from app.schemas.error_monitoring import (
    ErrorExportFormat,
    ErrorIssueDetailResponse,
    ErrorIssueListResponse,
    ErrorIssueNoteCreateRequest,
    ErrorIssueSortBy,
    ErrorIssueStatus,
    ErrorIssueStatusUpdateRequest,
    ErrorMonitoringHealthResponse,
    ErrorOccurrenceListResponse,
    ErrorService,
    ErrorServicesResponse,
    ErrorSeverity,
    ErrorStatusHistoryResponse,
    ErrorSummaryResponse,
    ErrorTrendBucket,
    ErrorTrendsResponse,
    FrontendErrorTelemetryRequest,
    FrontendErrorTelemetryResponse,
    SortOrder,
)
from app.services.error_monitoring import (
    ErrorEventPayload,
    add_error_issue_note,
    export_error_diagnostics,
    get_error_issue_detail,
    get_error_monitoring_health,
    get_error_services,
    get_error_summary,
    get_error_trends,
    list_error_issues,
    list_error_occurrences,
    record_error_sync,
    update_error_issue_status,
)

telemetry_router = APIRouter(prefix="/telemetry", tags=["Error Telemetry"])
admin_errors_router = APIRouter(prefix="/admin/errors", tags=["Admin Error Monitoring"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


# ---------------------------------------------------------------------------
# 1. Public / Authenticated Frontend Telemetry Endpoint
# ---------------------------------------------------------------------------


@telemetry_router.post(
    "/frontend-errors",
    response_model=FrontendErrorTelemetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit Frontend Runtime Error Telemetry",
    description="Accepts untrusted browser error diagnostics with strict payload size, rate limit, schema, XSS, and secret sanitization.",
)
async def submit_frontend_error(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > settings.MAX_TELEMETRY_PAYLOAD_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Telemetry payload exceeds maximum size of {settings.MAX_TELEMETRY_PAYLOAD_BYTES} bytes.",
                )
        except ValueError:
            pass

    raw_body = await request.body()
    if len(raw_body) > settings.MAX_TELEMETRY_PAYLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Telemetry payload exceeds maximum size of {settings.MAX_TELEMETRY_PAYLOAD_BYTES} bytes.",
        )

    try:
        parsed_json = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Telemetry payload must be valid UTF-8 JSON.",
        )

    if not isinstance(parsed_json, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Telemetry payload must be a JSON object.",
        )

    try:
        payload = FrontendErrorTelemetryRequest.model_validate(parsed_json)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(),
        )

    header_rid = getattr(request.state, "request_id", None)
    effective_rid = sanitize_request_id(payload.request_id) or ensure_request_id(header_rid)

    sanitized_context = {
        "route": sanitize_untrusted_text(payload.route, max_length=512, strip_html=True)
        if payload.route
        else None,
        "component_stack": sanitize_stack_trace(payload.component_stack, max_length=4000)
        if payload.component_stack
        else None,
        "browser_info": sanitize_untrusted_text(payload.browser_info, max_length=255, strip_html=True)
        if payload.browser_info
        else None,
        "api_endpoint": sanitize_untrusted_text(payload.api_endpoint, max_length=512, strip_html=True)
        if payload.api_endpoint
        else None,
        "metadata": redact_value(payload.metadata) if payload.metadata else None,
    }
    sanitized_context = {k: v for k, v in sanitized_context.items() if v is not None}

    event = ErrorEventPayload(
        service="frontend",
        severity=payload.severity,
        error_code=payload.error_code,
        exception_type=payload.exception_type,
        message=payload.message,
        source_file=payload.source_file,
        function_name=payload.function_name,
        line_number=payload.line_number,
        stack_trace=payload.stack_trace,
        request_id=effective_rid,
        http_method="CLIENT",
        http_path=payload.api_endpoint or payload.route,
        http_status=payload.http_status,
        user_id=current_user.id if current_user else None,
        release=payload.release or settings.effective_release,
        context=sanitized_context or None,
    )

    result = record_error_sync(event, db=db)
    if result is None:
        return FrontendErrorTelemetryResponse(
            accepted=True,
            issue_id=None,
            fingerprint=event.fingerprint,
            request_id=effective_rid,
            status="queued_fallback",
        )

    return FrontendErrorTelemetryResponse(
        accepted=True,
        issue_id=result["issue_id"],
        fingerprint=result["fingerprint"],
        request_id=effective_rid,
        status=result["status"],
    )


# ---------------------------------------------------------------------------
# 2-11. Admin Error Monitoring Endpoints (ADMIN + MFA Required)
# ---------------------------------------------------------------------------


@admin_errors_router.get(
    "/summary",
    response_model=ErrorSummaryResponse,
    summary="Error Monitoring KPI Summary",
)
def admin_errors_summary(
    hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return get_error_summary(db, hours=hours)


@admin_errors_router.get(
    "/trends",
    response_model=ErrorTrendsResponse,
    summary="Time-Bucketed Error Occurrence Trends",
)
def admin_errors_trends(
    hours: int = Query(default=24, ge=1, le=720),
    bucket: ErrorTrendBucket = Query(default="hour"),
    service: Optional[ErrorService] = Query(default=None),
    severity: Optional[ErrorSeverity] = Query(default=None),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return get_error_trends(
        db,
        hours=hours,
        bucket=bucket,
        service=service,
        severity=severity,
    )


@admin_errors_router.get(
    "/services",
    response_model=ErrorServicesResponse,
    summary="Per-Service Error Breakdown",
)
def admin_errors_services(
    hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return get_error_services(db, hours=hours)


@admin_errors_router.get(
    "/issues",
    response_model=ErrorIssueListResponse,
    summary="Paginated Grouped Error Issues",
)
def admin_errors_issues(
    status_filter: Optional[ErrorIssueStatus] = Query(default=None, alias="status"),
    severity: Optional[ErrorSeverity] = Query(default=None),
    service: Optional[ErrorService] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    release: Optional[str] = Query(default=None, max_length=64),
    sort_by: ErrorIssueSortBy = Query(default="last_seen_at"),
    sort_order: SortOrder = Query(default="desc"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return list_error_issues(
        db,
        status_filter=status_filter,
        severity_filter=severity,
        service_filter=service,
        search=search,
        release=release,
        sort_by=sort_by,
        sort_order=sort_order,
        skip=skip,
        limit=limit,
    )


@admin_errors_router.get(
    "/issues/{issue_id}",
    response_model=ErrorIssueDetailResponse,
    summary="Error Issue Detail",
)
def admin_error_issue_detail(
    issue_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    detail = get_error_issue_detail(db, issue_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Error issue {issue_id} not found.",
        )
    return detail


@admin_errors_router.get(
    "/issues/{issue_id}/occurrences",
    response_model=ErrorOccurrenceListResponse,
    summary="Paginated Occurrences for an Error Issue",
)
def admin_error_issue_occurrences(
    issue_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    request_id: Optional[str] = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    result = list_error_occurrences(
        db,
        issue_id=issue_id,
        skip=skip,
        limit=limit,
        request_id=request_id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Error issue {issue_id} not found.",
        )
    return result


@admin_errors_router.patch(
    "/issues/{issue_id}/status",
    response_model=ErrorIssueDetailResponse,
    summary="Update Error Issue Resolution Status",
)
def admin_update_error_issue_status(
    issue_id: int,
    body: ErrorIssueStatusUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    updated = update_error_issue_status(
        db,
        issue_id=issue_id,
        new_status=body.status,
        note=body.note,
        actor=admin,
        ip_address=_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Error issue {issue_id} not found.",
        )
    return updated


@admin_errors_router.post(
    "/issues/{issue_id}/notes",
    response_model=ErrorStatusHistoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Investigation Note to Error Issue",
)
def admin_add_error_issue_note(
    issue_id: int,
    body: ErrorIssueNoteCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    entry = add_error_issue_note(
        db,
        issue_id=issue_id,
        note=body.note,
        actor=admin,
        ip_address=_client_ip(request),
        request_id=getattr(request.state, "request_id", None),
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Error issue {issue_id} not found.",
        )
    return entry


@admin_errors_router.get(
    "/export",
    summary="Download Sanitized Error Diagnostics (JSON or Markdown)",
)
def admin_export_errors(
    export_format: ErrorExportFormat = Query(default="json", alias="format"),
    status_filter: Optional[ErrorIssueStatus] = Query(default=None, alias="status"),
    severity: Optional[ErrorSeverity] = Query(default=None),
    service: Optional[ErrorService] = Query(default=None),
    issue_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    content, media_type, filename = export_error_diagnostics(
        db,
        export_format=export_format,
        status_filter=status_filter,
        severity_filter=severity,
        service_filter=service,
        issue_id=issue_id,
        limit=limit,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@admin_errors_router.get(
    "/health",
    response_model=ErrorMonitoringHealthResponse,
    summary="Unified Error Monitoring & Infrastructure Health",
)
def admin_errors_health(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    return get_error_monitoring_health(db)
