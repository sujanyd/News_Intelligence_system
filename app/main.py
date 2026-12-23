"""
FastAPI Application Entry Point.

Initializes the FastAPI application, validates production safety configuration,
registers security/observability/rate-limit/CORS middleware, mounts API routers,
and defines root/health endpoints.
"""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
import uvicorn

from app.core.config import settings
from app.core.request_guard import request_guard
from app.core.rate_limit import rate_limit_middleware
from app.core.security_headers import security_and_observability_middleware
from app.core.tracing import configure_structured_logging, ensure_request_id
from app.api.v1.endpoints import health
from app.api.v1.router import api_v1_router
from app.db.session import SessionLocal
from app.models.article import Article
from app.models.article_embedding import ArticleEmbedding
from app.services.embedding import get_embedding_provider
from app.services.error_monitoring import capture_exception, get_error_pipeline
from app.services.vector_db import get_vector_db_service
from app.services.scheduler import get_rss_scheduler

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager.
    Validates production configuration, warms up vector DB with existing database
    embeddings on startup, and starts the background RSS scheduler.
    Gracefully stops the scheduler on shutdown.
    """
    settings.validate_production_config()
    configure_structured_logging()
    error_pipeline = get_error_pipeline()
    error_pipeline.start()

    try:
        db = SessionLocal()
        vec_service = get_vector_db_service()
        provider = get_embedding_provider()
        embeddings = db.query(ArticleEmbedding).all()
        for emb in embeddings:
            try:
                existing = vec_service.get_vector_by_id(emb.vector_reference)
                if existing is None:
                    art = db.query(Article).filter_by(id=emb.article_id).first()
                    if art:
                        text = art.title if emb.embedding_type == "headline" else (art.content or art.title)
                        gen_vec = provider.embed_text(text)
                        vec_service.store_vector(
                            vector_id=emb.vector_reference,
                            article_id=emb.article_id,
                            vector=gen_vec.vector,
                            embedding_type=emb.embedding_type,
                            model_name=emb.model_name,
                        )
            except Exception:
                pass
        db.close()
    except Exception:
        pass

    # Start the RSS periodic scheduler
    scheduler = get_rss_scheduler()
    await scheduler.start()

    yield

    # Clean graceful shutdown of background tasks
    await scheduler.stop()
    error_pipeline.stop(timeout=2.0)


def create_application() -> FastAPI:
    """
    Application factory that configures and returns the FastAPI instance.
    """
    docs_enabled = not settings.is_production
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="Backend API for the News Bias and Framing Analysis System.",
        debug=bool(settings.DEBUG and not settings.is_production),
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    # Reject values the database cannot store (numbers out of range, zero bytes)
    # with a clear 422 instead of a crash.
    application.middleware("http")(request_guard)

    # Enforce configurable API / Auth / AI rate limits (429 + Retry-After)
    application.middleware("http")(rate_limit_middleware)

    # Security headers (CSP, HSTS, X-Frame-Options, nosniff), X-Request-ID, metrics
    application.middleware("http")(security_and_observability_middleware)

    # Restricted explicit CORS origins (never "*" with credentials)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept", "X-CSRF-Token", "X-Request-ID"],
    )

    # Centralized unhandled exception capture & safe correlation-ID response
    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", None) or ensure_request_id(
            request.headers.get("x-request-id")
        )
        svc = "database" if isinstance(exc, SQLAlchemyError) else "api"
        capture_exception(
            exc,
            service=svc,
            severity="critical",
            error_code="DATABASE_ERROR" if svc == "database" else "UNHANDLED_SERVER_ERROR",
            request_id=req_id,
            http_method=request.method,
            http_path=request.url.path,
            http_status=500,
        )
        logger.exception("Unhandled server exception request_id=%s service=%s", req_id, svc)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred.",
                "request_id": req_id,
            },
            headers={"X-Request-ID": req_id},
        )

    # Health check endpoints (/health, /health/live, /health/ready)
    application.include_router(health.router)

    # Versioned API routes accessible at /api/v1
    application.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    # Compatibility API routes accessible at /api
    application.include_router(api_v1_router, prefix="/api")

    @application.get("/", tags=["Root"])
    async def root():
        """Root endpoint providing service metadata."""
        payload = {
            "message": f"Welcome to {settings.PROJECT_NAME} API",
            "health_url": "/health",
            "version": settings.VERSION,
        }
        if docs_enabled:
            payload["docs_url"] = "/docs"
        return payload

    return application


app = create_application()

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=bool(settings.DEBUG and not settings.is_production),
    )
