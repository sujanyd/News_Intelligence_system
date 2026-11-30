"""
Admin Portal Endpoints:
- System Overview Stats
- User Administration & Status Control
- Ingestion Sources Management & Manual Run
- System Settings & Runtime Parameters
- Immutable Audit Logs
"""

from typing import List, Optional
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, func, and_, desc
from sqlalchemy.orm import Session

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
    SystemSettingResponse,
    SystemSettingUpdate,
    IngestionJobRunResponse,
    AIUsageLogResponse,
)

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
    log_entry = AdminAuditLog(
        actor_user_id=admin.id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        sanitized_change_summary=summary,
        ip_address=ip,
    )
    db.add(log_entry)
    db.commit()


# ==============================================================================
# Overview Stats
# ==============================================================================

@router.get("/overview", response_model=AdminStatsOverviewResponse)
def get_overview_stats(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve top-level platform and system metrics."""
    total_users = db.execute(select(func.count(User.id))).scalar() or 0
    active_users = db.execute(
        select(func.count(User.id)).where(User.account_status == AccountStatus.ACTIVE)
    ).scalar() or 0

    total_articles = db.execute(select(func.count(Article.id))).scalar() or 0
    total_events = db.execute(select(func.count(Event.id))).scalar() or 0
    total_sources = db.execute(select(func.count(NewsSource.id))).scalar() or 0
    active_sources = total_sources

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

    return AdminStatsOverviewResponse(
        total_users=total_users,
        active_users=active_users,
        total_articles=total_articles,
        total_events=total_events,
        total_sources=total_sources,
        active_sources=active_sources,
        ingestion_jobs_24h=jobs_24h,
        failed_jobs_24h=failed_24h,
        total_bookmarks=total_bookmarks,
        total_collections=total_collections,
    )


# ==============================================================================
# User Management
# ==============================================================================

@router.get("/users", response_model=List[UserAdminResponse])
def list_users(
    skip: int = 0,
    limit: int = 50,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all registered users with administrative details."""
    users = db.execute(
        select(User).order_by(User.created_at.desc()).offset(skip).limit(limit)
    ).scalars().all()

    return [
        UserAdminResponse(
            id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=u.role.value if hasattr(u.role, "value") else str(u.role),
            account_status=u.account_status.value if hasattr(u.account_status, "value") else str(u.account_status),
            is_verified=u.email_verified_at is not None,
            auth_provider=u.auth_provider,
            avatar_url=u.avatar_url,
            mfa_enabled=u.mfa_enabled,
            created_at=u.created_at,
            updated_at=u.updated_at,
            last_login_at=u.last_login_at,
        )
        for u in users
    ]


@router.put("/users/{user_id}", response_model=UserAdminResponse)
def update_user_status(
    user_id: int,
    req: UserAdminUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update user role or suspend/activate account."""
    target_user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found.")

    changes = []
    if req.role is not None:
        new_role = UserRole(req.role.upper())
        if target_user.id == admin.id and new_role != UserRole.ADMIN:
            raise HTTPException(status_code=400, detail="Cannot revoke your own administrator role.")
        changes.append(f"role changed from {target_user.role} to {new_role}")
        target_user.role = new_role

    if req.account_status is not None:
        new_status = AccountStatus(req.account_status.lower())
        if target_user.id == admin.id and new_status == AccountStatus.SUSPENDED:
            raise HTTPException(status_code=400, detail="Cannot suspend your own administrator account.")
        changes.append(f"status changed from {target_user.account_status} to {new_status}")
        target_user.account_status = new_status

    if req.display_name is not None:
        target_user.display_name = req.display_name
        changes.append(f"display_name updated")

    db.commit()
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
        mfa_enabled=target_user.mfa_enabled,
        created_at=target_user.created_at,
        updated_at=target_user.updated_at,
        last_login_at=target_user.last_login_at,
    )


# ==============================================================================
# System Settings
# ==============================================================================

@router.get("/settings", response_model=List[SystemSettingResponse])
def get_system_settings(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve runtime configurable platform settings."""
    settings_list = db.execute(select(SystemSetting).order_by(SystemSetting.setting_key)).scalars().all()
    return settings_list


@router.put("/settings/{setting_key}", response_model=SystemSettingResponse)
def set_system_setting(
    setting_key: str,
    req: SystemSettingUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create or update a runtime system setting."""
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.setting_key == setting_key)
    ).scalar_one_or_none()

    if not setting:
        setting = SystemSetting(
            setting_key=setting_key,
            setting_value=req.setting_value,
            description=req.description,
            updated_by_user_id=admin.id,
        )
        db.add(setting)
        summary = f"Created setting '{setting_key}'"
    else:
        old_val = setting.setting_value
        setting.setting_value = req.setting_value
        if req.description:
            setting.description = req.description
        setting.updated_by_user_id = admin.id
        summary = f"Updated setting '{setting_key}' from '{old_val}' to '{req.setting_value}'"

    db.commit()
    db.refresh(setting)

    log_admin_action(
        db,
        admin,
        action="update_setting",
        resource_type="setting",
        resource_id=setting_key,
        summary=summary,
        request=request,
    )

    return setting


# ==============================================================================
# Audit Logs
# ==============================================================================

@router.get("/audit-logs", response_model=List[AdminAuditLogResponse])
def get_audit_logs(
    skip: int = 0,
    limit: int = 50,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Retrieve immutable administrative audit logs."""
    logs = db.execute(
        select(AdminAuditLog).order_by(desc(AdminAuditLog.created_at)).offset(skip).limit(limit)
    ).scalars().all()
    return logs


# ==============================================================================
# Feedback Management
# ==============================================================================

@router.get("/feedback", status_code=status.HTTP_200_OK)
def list_feedback(
    skip: int = 0,
    limit: int = 50,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List submitted user reports and feedback for administrative triage."""
    items = db.execute(
        select(UserFeedback).order_by(desc(UserFeedback.created_at)).offset(skip).limit(limit)
    ).scalars().all()
    return items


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
