"""
Health check, liveness, and readiness endpoints.

Public endpoints expose only minimal operational status — never internal
database URLs, credentials, stack traces, or table schemas.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.schemas.health import HealthCheckResponse
from app.services.vector_db import get_vector_db_service

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthCheckResponse,
    status_code=status.HTTP_200_OK,
    summary="Service Health Check",
    description="Returns current service status, project name, environment, and version.",
)
async def get_health() -> HealthCheckResponse:
    """Health check handler returning application status."""
    return HealthCheckResponse(
        status="ok",
        app_name=settings.PROJECT_NAME,
        environment=settings.ENVIRONMENT,
        version=settings.VERSION,
    )


@router.get(
    "/health/live",
    status_code=status.HTTP_200_OK,
    summary="Liveness Probe",
    description="Lightweight liveness probe confirming the API process is responsive.",
)
async def get_liveness():
    """Minimal liveness probe."""
    return {"status": "alive"}


@router.get(
    "/health/ready",
    status_code=status.HTTP_200_OK,
    summary="Readiness Probe",
    description="Verifies database and vector store reachability without leaking internal infrastructure details.",
)
def get_readiness(db: Session = Depends(get_db)):
    """Readiness probe checking primary data stores."""
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    vector_ok = False
    try:
        vdb = get_vector_db_service()
        vector_ok = vdb is not None and vdb._client is not None
    except Exception:
        vector_ok = False

    if not db_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service dependencies unavailable.",
        )

    return {
        "status": "ready" if (db_ok and vector_ok) else "degraded",
        "database": "ok" if db_ok else "unavailable",
        "vector_store": "ok" if vector_ok else "degraded",
    }
