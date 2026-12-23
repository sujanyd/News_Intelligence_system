"""
Application Configuration Module.

Loads configuration values from environment variables or the .env file.
Uses Pydantic BaseSettings for validation, typing, and default values.
"""

from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_DEV_JWT_SECRET = "supersecret-jwt-key-for-development-change-in-production-12345"


class Settings(BaseSettings):
    """
    Application settings and environment variables.
    Provides sane defaults for local development and strict validation for production.
    """

    # Project Information
    PROJECT_NAME: str = "News Bias and Framing Analysis System"
    VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Server Configuration
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # CORS Configuration (comma-separated origins; never use "*" with credentials)
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"

    # PostgreSQL Database Connection URL
    # Can be overridden via .env file or environment variable
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/news_bias_db"
    # Pool capacity (pool_size + max_overflow = 50) exceeds FastAPI's default 40-thread
    # AnyIO worker pool so sync dependency teardown (`db.close()`) can never deadlock under burst load.
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 30
    DB_POOL_TIMEOUT_SECONDS: int = 30
    DB_POOL_RECYCLE_SECONDS: int = 1800

    # RSS Ingestion Pipeline Configuration
    RSS_FEED_TIMEOUT_SECONDS: int = 10
    RSS_MAX_RETRIES: int = 2
    RSS_RETRY_BACKOFF_SECONDS: float = 0.5
    RSS_USER_AGENT: str = "NewsBiasIntelligenceBot/1.0 (+https://github.com/sujanyd/News_Intelligence_system)"
    RSS_MAX_ARTICLES_PER_FEED: int = 30
    MAX_RSS_RESPONSE_BYTES: int = 5 * 1024 * 1024  # 5 MB safety cap

    # RSS Periodic Background Scheduler Configuration
    RSS_SCHEDULER_ENABLED: bool = True
    RSS_SCHEDULER_INTERVAL_MINUTES: int = 60
    RSS_SCHEDULER_INITIAL_DELAY_SECONDS: int = 10

    # Article Embedding Configuration
    # Supported providers: 'sentence-transformers', 'openai', 'gemini', 'mock' (test only)
    EMBEDDING_PROVIDER: str = "sentence-transformers"
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"
    EMBEDDING_DIMENSIONS: int = 384
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BATCH_SIZE: int = 20

    # Vector Database Configuration (Qdrant)
    # Mode: 'memory' for in-memory testing, path (e.g. './qdrant_data') for local persistence, or remote host/port
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_GRPC_PORT: int = 6334
    QDRANT_URL: str = ""
    QDRANT_PATH: str = "./qdrant_data"
    QDRANT_API_KEY: str = ""
    QDRANT_COLLECTION_NAME: str = "article_embeddings"
    QDRANT_DISTANCE: str = "Cosine"
    QDRANT_TIMEOUT_SECONDS: float = 10.0
    QDRANT_PREFER_GRPC: bool = False

    # Security & Authentication Configuration
    JWT_SECRET_KEY: str = _DEFAULT_DEV_JWT_SECRET
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    EMAIL_VERIFY_TOKEN_EXPIRE_HOURS: int = 24
    PASSWORD_RESET_TOKEN_EXPIRE_HOURS: int = 2
    FRONTEND_URL: str = "http://localhost:5173"

    # Cookie & CSRF Configuration
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    REFRESH_COOKIE_NAME: str = "parallax_refresh_token"
    CSRF_COOKIE_NAME: str = "parallax_csrf_token"

    # Google OAuth Configuration (disabled until valid GOOGLE_CLIENT_ID is set)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    # Email Delivery Configuration (SMTP — disabled until configured)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_TIMEOUT_SECONDS: int = 10

    # Rate Limiting & AI Cost Protection
    RATE_LIMIT_ENABLED: bool = True
    AUTH_RATE_LIMIT_PER_MINUTE: int = 20
    LOGIN_FAIL_LOCKOUT_THRESHOLD: int = 8
    LOGIN_FAIL_LOCKOUT_SECONDS: int = 300
    API_RATE_LIMIT_PER_MINUTE: int = 180
    AI_RATE_LIMIT_PER_MINUTE: int = 30
    AI_DAILY_USER_QUOTA: int = 150
    AI_DAILY_GLOBAL_QUOTA: int = 3000

    # Centralized Error Monitoring & Telemetry Configuration
    APP_RELEASE: str = ""
    ERROR_MONITORING_ENABLED: bool = True
    ERROR_QUEUE_MAXSIZE: int = 1000
    ERROR_RETENTION_DAYS: int = 30
    ERROR_ALERT_COOLDOWN_SECONDS: int = 300
    ERROR_ALERT_WEBHOOK_URL: str = ""
    TELEMETRY_RATE_LIMIT_PER_MINUTE: int = 30
    MAX_TELEMETRY_PAYLOAD_BYTES: int = 16384

    # Configuration for pydantic-settings
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def effective_release(self) -> str:
        return (self.APP_RELEASE or self.VERSION).strip() or "0.1.0"

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def cors_origins_list(self) -> List[str]:
        origins = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        if self.FRONTEND_URL and self.FRONTEND_URL.strip() not in origins:
            origins.append(self.FRONTEND_URL.strip())
        return origins

    @property
    def google_oauth_enabled(self) -> bool:
        cid = (self.GOOGLE_CLIENT_ID or "").strip()
        if not cid or cid.lower().startswith("your-") or "placeholder" in cid.lower():
            return False
        return cid.endswith(".apps.googleusercontent.com") or len(cid) >= 20

    @property
    def email_provider_configured(self) -> bool:
        return bool(self.SMTP_HOST.strip() and self.SMTP_FROM_EMAIL.strip())

    @property
    def effective_cookie_secure(self) -> bool:
        return True if self.is_production else self.COOKIE_SECURE

    def validate_production_config(self) -> None:
        """
        Fail fast on unsafe configuration when ENVIRONMENT=production.
        """
        if not self.is_production:
            return

        errors: List[str] = []
        if self.DEBUG:
            errors.append("DEBUG must be False in production.")
        if not self.JWT_SECRET_KEY or self.JWT_SECRET_KEY == _DEFAULT_DEV_JWT_SECRET or len(self.JWT_SECRET_KEY) < 32:
            errors.append("JWT_SECRET_KEY must be set to a strong secret (>= 32 chars) in production.")
        if self.EMBEDDING_PROVIDER.strip().lower() == "mock":
            errors.append("EMBEDDING_PROVIDER cannot be 'mock' in production.")
        if self.QDRANT_URL.strip() == ":memory:":
            errors.append("QDRANT_URL cannot be ':memory:' in production.")
        if "*" in self.cors_origins_list:
            errors.append("CORS_ORIGINS cannot contain '*' in production.")
        if self.DATABASE_URL.startswith("sqlite"):
            errors.append("DATABASE_URL must use PostgreSQL (not SQLite) in production.")
        if "postgrespassword" in self.DATABASE_URL:
            errors.append("DATABASE_URL must not use the default development password in production.")

        if errors:
            raise RuntimeError(
                "Refusing to start in production with unsafe configuration: "
                + "; ".join(errors)
            )


# Default configured news RSS feeds across major publishers
DEFAULT_RSS_FEEDS: list[dict[str, str]] = [
    {
        "source_name": "BBC News",
        "base_url": "https://www.bbc.com",
        "feed_url": "https://feeds.bbci.co.uk/news/world/rss.xml",
    },
    {
        "source_name": "Reuters",
        "base_url": "https://www.reuters.com",
        "feed_url": "https://www.reutersagency.com/feed/?taxonomy=best-sectors&post_type=best",
    },
    {
        "source_name": "The Guardian",
        "base_url": "https://www.theguardian.com",
        "feed_url": "https://www.theguardian.com/world/rss",
    },
    {
        "source_name": "TechCrunch",
        "base_url": "https://techcrunch.com",
        "feed_url": "https://techcrunch.com/feed/",
    },
    {
        "source_name": "NPR News",
        "base_url": "https://www.npr.org",
        "feed_url": "https://feeds.npr.org/1001/rss.xml",
    },
]


# Global settings instance to import anywhere in the project
settings = Settings()
