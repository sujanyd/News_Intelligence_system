"""
Admin Portal Endpoints:
- Live System Overview Telemetry (zero hardcoded frontend values)
- User Administration, Search, Role/Status Control, Last-Admin Guard, Session Revocation
- RSS Ingestion Manual Run & Persistent Job History
- System Settings & Maintenance Mode
- AI Usage & Cost Monitoring
- Immutable Audit Logs (with request_id)
- Feedback Triage & Restricted Diagnostics
"""

from typing import List, Optional
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select, func, and_, or_, desc, inspect
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security_headers import runtime_metrics
from app.db.session import get_db
from app.api.deps import require_admin
from app.models.user import User, UserRole, AccountStatus
from app.models.news_source import NewsSource
from app.models.article import Article
from app.models.event import Event
from app.models.workspace import UserBookmark, UserCollection, UserFeedback
from app.models.admin import (
    AdminAuditLog,
    SystemSetting,
    IngestionJobRun,
    AIUsageLog,
)
from app.schemas.user import UserAdminResponse, UserAdminUpdate
from app.schemas.admin import (
    AdminStatsOverviewResponse,
    AdminAuditLogResponse,
    AdminDiagnosticsResponse,
    SystemSettingResponse,
    SystemSettingUpdate,
    IngestionJobRunResponse,
    AIUsageLogResponse,
    AIUsageSummaryResponse,
)
from app.schemas.ingestion import IngestionRunRequest
from app.services.auth_service import AuthService
from app.services.rss_ingestion import run_rss_ingestion
from app.services.scheduler import get_rss_scheduler
from app.services.vector_db import get_vector_db_service

router = APIRouter(prefix="/admin", tags=["Admin Portal"])


def log_admin_action(
    db: Session,
    admin: User,
    action: str,
    resource_type: str,
    resource_id: Optional[str],
    summary: str,
    request: Optional[Request] = None,
):
    """Utility to append an immutable audit log entry."""
    ip = request.client.host if request and request.client else None
    req_id = getattr(request.state, "request_id", None) if request else None
    log_entry = AdminAuditLog(
        actor_user_id=admin.id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        sanitized_change_summary=summary,
        ip_address=ip,
        request_id=req_id,
    )
    db.add(log_entry)
    db.commit()


def _probe_runtime_infra(db: Session) -> dict:
    """Gather real live database, Qdrant, and scheduler status for admin telemetry."""
    db_dialect = db.bind.dialect.name if db.bind is not None else "unknown"
    try:
        table_count = len(inspect(db.bind).get_table_names()) if db.bind is not None else 0
        db_ok = True
    except Exception:
        table_count = 0
        db_ok = False

    qdrant_ok = False
    qdrant_count = 0
    try:
        vdb = get_vector_db_service()
        if vdb and vdb._client:
            info = vdb._client.get_collection(vdb.collection_name)
            qdrant_count = int(getattr(info, "points_count", 0) or 0)
            qdrant_ok = True
    except Exception:
        qdrant_ok = False

    scheduler = get_rss_scheduler()
    sched_status = scheduler.status

    maint_setting = db.execute(
        select(SystemSetting).where(SystemSetting.setting_key == "maintenance_mode")
    ).scalar_one_or_none()
    maintenance_mode = (
        maint_setting is not None
        and str(maint_setting.setting_value).strip().lower() in ("true", "1", "on", "enabled")
    )

    return {
        "db_ok": db_ok,
        "db_dialect": db_dialect,
        "table_count": table_count,
        "qdrant_ok": qdrant_ok,
        "qdrant_count": qdrant_count,
        "scheduler": sched_status,
        "maintenance_mode": maintenance_mode,
    }


# ==============================================================================
# Overview Stats & Diagnostics
# ==============================================================================

@router.get("/overview", response_model=AdminStatsOverviewResponse)
def get_overview_stats(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve live top-level platform metrics and infrastructure telemetry."""
    total_users = db.execute(select(func.count(User.id))).scalar() or 0
    active_users = db.execute(
        select(func.count(User.id)).where(User.account_status == AccountStatus.ACTIVE)
    ).scalar() or 0
    suspended_users = db.execute(
        select(func.count(User.id)).where(User.account_status == AccountStatus.SUSPENDED)
    ).scalar() or 0

    total_articles = db.execute(select(func.count(Article.id))).scalar() or 0
    total_events = db.execute(select(func.count(Event.id))).scalar() or 0
    total_sources = db.execute(select(func.count(NewsSource.id))).scalar() or 0

    since_24h = datetime.now(timezone.utc) - timedelta(hours=24)
    jobs_24h = db.execute(
        select(func.count(IngestionJobRun.id)).where(IngestionJobRun.started_at >= since_24h)
    ).scalar() or 0
    failed_24h = db.execute(
        select(func.count(IngestionJobRun.id)).where(
            and_(IngestionJobRun.started_at >= since_24h, IngestionJobRun.job_status == "failed")
        )
    ).scalar() or 0

    total_bookmarks = db.execute(select(func.count(UserBookmark.id))).scalar() or 0
    total_collections = db.execute(select(func.count(UserCollection.id))).scalar() or 0
    pending_feedback = db.execute(
        select(func.count(UserFeedback.id)).where(UserFeedback.status == "pending")
    ).scalar() or 0

    ai_requests_24h = db.execute(
        select(func.count(AIUsageLog.id)).where(AIUsageLog.created_at >= since_24h)
    ).scalar() or 0
    ai_cost_24h = db.execute(
        select(func.coalesce(func.sum(AIUsageLog.estimated_cost), 0.0)).where(
            AIUsageLog.created_at >= since_24h
        )
    ).scalar() or 0.0

    infra = _probe_runtime_infra(db)

    return AdminStatsOverviewResponse(
        total_users=total_users,
        active_users=active_users,
        suspended_users=suspended_users,
        total_articles=total_articles,
        total_events=total_events,
        total_sources=total_sources,
        active_sources=total_sources,
        ingestion_jobs_24h=jobs_24h,
        failed_jobs_24h=failed_24h,
        total_bookmarks=total_bookmarks,
        total_collections=total_collections,
        pending_feedback_count=pending_feedback,
        ai_requests_24h=ai_requests_24h,
        ai_estimated_cost_24h=round(float(ai_cost_24h), 4),
        database_status="connected" if infra["db_ok"] else "error",
        database_dialect=infra["db_dialect"],
        database_table_count=infra["table_count"],
        qdrant_status="connected" if infra["qdrant_ok"] else "unavailable",
        qdrant_vector_count=infra["qdrant_count"],
        embedding_provider=settings.EMBEDDING_PROVIDER,
        embedding_dimensions=settings.EMBEDDING_DIMENSIONS,
        scheduler_enabled=bool(infra["scheduler"].get("enabled")),
        scheduler_running=bool(infra["scheduler"].get("is_running")),
        scheduler_interval_minutes=int(infra["scheduler"].get("interval_minutes") or 0),
        google_oauth_enabled=settings.google_oauth_enabled,
        email_delivery_configured=settings.email_provider_configured,
        maintenance_mode=infra["maintenance_mode"],
    )


@router.get("/diagnostics", response_model=AdminDiagnosticsResponse)
def get_admin_diagnostics(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Restricted detailed runtime diagnostics (no secrets or credentials exposed)."""
    infra = _probe_runtime_infra(db)
    return AdminDiagnosticsResponse(
        environment=settings.ENVIRONMENT,
        version=settings.VERSION,
        database_ok=infra["db_ok"],
        database_dialect=infra["db_dialect"],
        database_table_count=infra["table_count"],
        qdrant_ok=infra["qdrant_ok"],
        qdrant_vector_count=infra["qdrant_count"],
        embedding_provider=settings.EMBEDDING_PROVIDER,
        embedding_model=settings.EMBEDDING_MODEL_NAME,
        embedding_dimensions=settings.EMBEDDING_DIMENSIONS,
        scheduler=infra["scheduler"],
        metrics=runtime_metrics.snapshot(),
        google_oauth_enabled=settings.google_oauth_enabled,
        email_delivery_configured=settings.email_provider_configured,
    )


# ==============================================================================
# User Management
# ==============================================================================

@router.get("/users", response_model=List[UserAdminResponse])
def list_users(
    search: Optional[str] = Query(None, max_length=120),
    role: Optional[str] = Query(None),
    account_status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List registered users with optional search, role, and status filters."""
    stmt = select(User)
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(User.email).like(term),
                func.lower(User.display_name).like(term),
            )
        )
    if role:
        try:
            stmt = stmt.where(User.role == UserRole(role.upper()))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid role filter.")
    if account_status:
        try:
            stmt = stmt.where(User.account_status == AccountStatus(account_status.lower()))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid account_status filter.")

    users = db.execute(
        stmt.order_by(User.created_at.desc()).offset(skip).limit(limit)
    ).scalars().all()

    return [
        UserAdminResponse(
            id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=u.role.value if hasattr(u.role, "value") else str(u.role),
            account_status=u.account_status.value if hasattr(u.account_status, "value") else str(u.account_status),
            is_verified=u.email_verified_at is not None,
            auth_provider=u.auth_provider or "local",
            avatar_url=u.avatar_url,
            mfa_enabled=bool(u.mfa_enabled),
            created_at=u.created_at,
            updated_at=u.updated_at,
            last_login_at=u.last_login_at,
        )
        for u in users
    ]


def _other_active_admin_count(db: Session, exclude_user_id: int) -> int:
    return (
        db.execute(
            select(func.count(User.id)).where(
                User.role == UserRole.ADMIN,
                User.account_status == AccountStatus.ACTIVE,
                User.id != exclude_user_id,
            )
        ).scalar()
        or 0
    )


@router.put("/users/{user_id}", response_model=UserAdminResponse)
def update_user_status(
    user_id: int,
    req: UserAdminUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Update user role or suspend/activate account.
    Protects against self-lockout and removal/suspension of the last active administrator.
    Automatically revokes active sessions upon suspension or admin demotion.
    """
    target_user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found.")

    was_admin = target_user.role == UserRole.ADMIN or str(target_user.role) == "ADMIN"
    should_revoke_sessions = False
    changes = []

    if req.role is not None:
        try:
            new_role = UserRole(req.role.upper())
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid role value.")

        if target_user.id == admin.id and new_role != UserRole.ADMIN:
            raise HTTPException(status_code=400, detail="Cannot revoke your own administrator role.")

        if was_admin and new_role != UserRole.ADMIN:
            if _other_active_admin_count(db, target_user.id) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot demote the last active administrator.",
                )
            should_revoke_sessions = True

        if new_role != target_user.role:
            changes.append(f"role changed from {target_user.role} to {new_role}")
            target_user.role = new_role

    if req.account_status is not None:
        try:
            new_status = AccountStatus(req.account_status.lower())
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid account_status value.")

        if target_user.id == admin.id and new_status == AccountStatus.SUSPENDED:
            raise HTTPException(status_code=400, detail="Cannot suspend your own administrator account.")

        if was_admin and new_status == AccountStatus.SUSPENDED:
            if _other_active_admin_count(db, target_user.id) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot suspend the last active administrator.",
                )

        if new_status != target_user.account_status:
            changes.append(f"status changed from {target_user.account_status} to {new_status}")
            target_user.account_status = new_status
            if new_status == AccountStatus.SUSPENDED:
                should_revoke_sessions = True

    if req.display_name is not None:
        target_user.display_name = req.display_name
        changes.append("display_name updated")

    db.commit()

    if should_revoke_sessions:
        revoked = AuthService.revoke_all_user_sessions(db, target_user.id)
        changes.append(f"revoked {revoked} active session(s)")

    db.refresh(target_user)

    if changes:
        log_admin_action(
            db,
            admin,
            action="update_user",
            resource_type="user",
            resource_id=str(target_user.id),
            summary="; ".join(changes),
            request=request,
        )

    return UserAdminResponse(
        id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=target_user.role.value if hasattr(target_user.role, "value") else str(target_user.role),
        account_status=target_user.account_status.value if hasattr(target_user.account_status, "value") else str(target_user.account_status),
        is_verified=target_user.email_verified_at is not None,
        auth_provider=target_user.auth_provider or "local",
        avatar_url=target_user.avatar_url,
        mfa_enabled=bool(target_user.mfa_enabled),
        created_at=target_user.created_at,
        updated_at=target_user.updated_at,
        last_login_at=target_user.last_login_at,
    )


@router.post("/users/{user_id}/revoke-sessions", status_code=status.HTTP_200_OK)
def revoke_user_sessions(
    user_id: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Administratively revoke all active login sessions for a user."""
    target_user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found.")

    count = AuthService.revoke_all_user_sessions(db, target_user.id)
    log_admin_action(
        db,
        admin,
        action="revoke_user_sessions",
        resource_type="user",
        resource_id=str(target_user.id),
        summary=f"Revoked {count} active session(s) for {target_user.email}",
        request=request,
    )
    return {"message": f"Revoked {count} active session(s).", "revoked_count": count}


# ==============================================================================
# Ingestion Monitoring & Manual Trigger
# ==============================================================================

@router.get("/ingestion/jobs", response_model=List[IngestionJobRunResponse])
def list_ingestion_jobs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve persistent ingestion job execution history."""
    rows = db.execute(
        select(IngestionJobRun, NewsSource.name)
        .outerjoin(NewsSource, IngestionJobRun.source_id == NewsSource.id)
        .order_by(desc(IngestionJobRun.started_at))
        .offset(skip)
        .limit(limit)
    ).all()
    return [
        IngestionJobRunResponse(
            id=job.id,
            source_id=job.source_id,
            source_name=src_name,
            job_status=job.job_status,
            started_at=job.started_at,
            completed_at=job.completed_at,
            articles_collected=job.articles_collected,
            duplicates_skipped=job.duplicates_skipped,
            error_summary=job.error_summary,
        )
        for job, src_name in rows
    ]


@router.post("/ingestion/run", status_code=status.HTTP_200_OK)
def trigger_admin_ingestion(
    request: Request,
    payload: IngestionRunRequest = IngestionRunRequest(),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Trigger an audited administrative RSS ingestion run."""
    custom_feeds = [f.model_dump() for f in payload.feeds] if payload.feeds else None
    summary = run_rss_ingestion(
        db=db,
        feeds=custom_feeds,
        max_articles_per_feed=payload.max_articles_per_feed,
        timeout=payload.timeout,
        max_retries=payload.max_retries,
    )
    log_admin_action(
        db,
        admin,
        action="manual_ingestion_run",
        resource_type="ingestion",
        resource_id=None,
        summary=(
            f"Feeds attempted={summary.feeds_attempted}, successful={summary.feeds_successful}, "
            f"inserted={summary.articles_inserted}, skipped={summary.articles_skipped_duplicate}, "
            f"errors={summary.feed_errors}"
        ),
        request=request,
    )
    return summary


# ==============================================================================
# AI Usage & Cost Monitoring
# ==============================================================================

@router.get("/ai-usage", response_model=AIUsageSummaryResponse)
def get_ai_usage_summary(
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve daily AI usage quotas, cost estimate, and recent execution logs."""
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    requests_today = db.execute(
        select(func.count(AIUsageLog.id)).where(AIUsageLog.created_at >= day_start)
    ).scalar() or 0
    cost_today = db.execute(
        select(func.coalesce(func.sum(AIUsageLog.estimated_cost), 0.0)).where(
            AIUsageLog.created_at >= day_start
        )
    ).scalar() or 0.0

    recent = db.execute(
        select(AIUsageLog).order_by(desc(AIUsageLog.created_at)).limit(limit)
    ).scalars().all()

    return AIUsageSummaryResponse(
        daily_global_quota=settings.AI_DAILY_GLOBAL_QUOTA,
        daily_user_quota=settings.AI_DAILY_USER_QUOTA,
        requests_today=requests_today,
        estimated_cost_today=round(float(cost_today), 4),
        recent_logs=recent,
    )


# ==============================================================================
# System Settings
# ==============================================================================

@router.get("/settings", response_model=List[SystemSettingResponse])
def get_system_settings(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve runtime configurable platform settings (never exposes secret env vars)."""
    return db.execute(select(SystemSetting).order_by(SystemSetting.setting_key)).scalars().all()


@router.put("/settings/{setting_key}", response_model=SystemSettingResponse)
def set_system_setting(
    setting_key: str,
    req: SystemSettingUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create or update a runtime system setting."""
    clean_key = setting_key.strip()
    if not clean_key or len(clean_key) > 100:
        raise HTTPException(status_code=400, detail="Invalid setting key.")

    setting = db.execute(
        select(SystemSetting).where(SystemSetting.setting_key == clean_key)
    ).scalar_one_or_none()

    if not setting:
        setting = SystemSetting(
            setting_key=clean_key,
            setting_value=req.setting_value,
            description=req.description,
            updated_by_user_id=admin.id,
        )
        db.add(setting)
        summary = f"Created setting '{clean_key}'"
    else:
        old_val = setting.setting_value
        setting.setting_value = req.setting_value
        if req.description is not None:
            setting.description = req.description
        setting.updated_by_user_id = admin.id
        summary = f"Updated setting '{clean_key}' from '{old_val}' to '{req.setting_value}'"

    db.commit()
    db.refresh(setting)

    log_admin_action(
        db,
        admin,
        action="update_setting",
        resource_type="setting",
        resource_id=clean_key,
        summary=summary,
        request=request,
    )

    return setting


# ==============================================================================
# Audit Logs
# ==============================================================================

@router.get("/audit-logs", response_model=List[AdminAuditLogResponse])
def get_audit_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve immutable administrative audit logs."""
    return db.execute(
        select(AdminAuditLog).order_by(desc(AdminAuditLog.created_at)).offset(skip).limit(limit)
    ).scalars().all()


# ==============================================================================
# Feedback Management
# ==============================================================================

@router.get("/feedback", status_code=status.HTTP_200_OK)
def list_feedback(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List submitted user reports and feedback for administrative triage."""
    return db.execute(
        select(UserFeedback).order_by(desc(UserFeedback.created_at)).offset(skip).limit(limit)
    ).scalars().all()


@router.put("/feedback/{feedback_id}/resolve", status_code=status.HTTP_200_OK)
def resolve_feedback(
    feedback_id: int,
    resolution: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Mark a user feedback report as resolved with notes."""
    fb = db.execute(select(UserFeedback).where(UserFeedback.id == feedback_id)).scalar_one_or_none()
    if not fb:
        raise HTTPException(status_code=404, detail="Feedback record not found.")

    fb.status = "resolved"
    fb.resolution_notes = resolution
    fb.resolved_at = datetime.now(timezone.utc)
    db.commit()

    log_admin_action(
        db,
        admin,
        action="resolve_feedback",
        resource_type="feedback",
        resource_id=str(feedback_id),
        summary=f"Resolved feedback: {resolution[:100]}",
        request=request,
    )
    return {"message": "Feedback marked as resolved."}
