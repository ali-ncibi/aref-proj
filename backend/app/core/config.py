from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Instance-level configuration, read once from the environment."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "aref"
    app_env: str = "dev"
    public_url: str = "http://localhost:8080"

    # Secrets
    secret_key: str = "dev-secret-change-me"
    encryption_key: str = "dev-encryption-key-change-me"
    license_public_key: str = ""

    # Data stores
    database_url: str = "postgresql+asyncpg://aref:aref@localhost:5432/aref"
    database_url_sync: str = "postgresql+psycopg://aref:aref@localhost:5432/aref"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:8333"
    s3_bucket: str = "aref"
    s3_access_key: str = "any"
    s3_secret_key: str = "any"
    s3_region: str = "us-east-1"

    # Session
    session_cookie: str = "aref_session"
    session_ttl_hours: int = 12
    cookie_secure: bool = False

    # Bootstrap
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""

    # OIDC
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_url: str = "http://localhost:8080/api/auth/oidc/callback"
    oidc_admin_group: str = "aref-admins"
    oidc_scope: str = "openid email profile"

    # Search
    searxng_endpoint: str = "http://searxng:8080/search"

    # Runtime defaults
    vector_dim: int = 1536
    default_model: str = "gpt-4o-mini"
    default_step_cap: int = 8
    max_output_tokens: int = 1024
    ingest_chunk_size: int = 1000
    ingest_chunk_overlap: int = 150
    # "docling" (default) or "legacy" (pypdf, text layer only)
    ingest_parser: str = "docling"
    docling_artifacts_path: str = ""
    docling_threads: int = 4
    # Stop one conversion after this many seconds; 0 disables the limit.
    docling_document_timeout: int = 600
    # Ingest jobs run longer than the default job timeout.
    ingest_job_timeout: int = 3600
    # Evaluations: questions per run, and the timeout of one evaluation job.
    eval_max_questions: int = 50
    eval_job_timeout: int = 7200
    # A running evaluation with no heartbeat for this long is treated as dead.
    eval_stale_seconds: int = 300
    max_upload_bytes: int = 50 * 1024 * 1024

    # HTTP client
    outbound_proxy: str = ""
    ca_bundle: str = ""

    @property
    def is_dev(self) -> bool:
        return self.app_env != "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
