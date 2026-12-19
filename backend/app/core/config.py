from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Instance-level configuration, read once from the environment.

    Every tunable value lives here and in the root .env. Code reads it from
    ``settings``; a number is never written twice.
    """

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", case_sensitive=False
    )

    app_version: str = "0.1.0"
    public_url: str = "http://localhost"

    secret_key: str = "dev-secret-change-me"
    encryption_key: str = "dev-encryption-key-change-me"

    database_url: str = "postgresql+asyncpg://aref_app:aref@localhost:5432/aref"
    database_url_sync: str = "postgresql+psycopg://aref:aref@localhost:5432/aref"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:8333"
    s3_bucket: str = "aref"
    s3_access_key: str = "any"
    s3_secret_key: str = "any"
    s3_region: str = "us-east-1"

    session_cookie: str = "aref_session"
    signed_in_cookie: str = "aref_signed_in"
    session_ttl_hours: int = 12
    cookie_secure: bool = False

    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    default_admin_email: str = "admin@default.com"
    default_admin_password: str = "change-me"
    default_admin_name: str = "Default admin"

    oidc_state_cookie: str = "aref_oidc_state"
    oidc_state_ttl: int = 600

    vector_dim: int = 1536
    default_temperature: float = 0.2
    default_step_cap: int = 15
    max_output_tokens: int = 1024
    page_size: int = 50
    citation_max_number: int = 999
    worker_health_interval: int = 30

    llm_timeout: int = 120
    llm_max_retries: int = 2

    embed_batch: int = 32
    ingest_progress_ttl: int = 86400
    ingest_chunk_size: int = 1000
    ingest_chunk_overlap: int = 150
    ingest_parser: str = "docling"
    docling_artifacts_path: str = ""
    docling_threads: int = 4
    docling_document_timeout: int = 600
    docling_page_window: int = 20
    ingest_job_timeout: int = 3600
    max_upload_bytes: int = 50 * 1024 * 1024

    rag_rrf_k: int = 60
    rag_pool: int = 4
    rag_default_top_k: int = 10
    rag_company_boost: float = 1.5
    rag_max_searches: int = 5
    rag_max_terms: int = 12
    web_search_max_searches: int = 3
    read_url_max_reads: int = 3
    mcp_max_calls: int = 5
    rag_rerank_candidates: int = 40
    rag_rerank_timeout: float = 10.0
    rag_rerank_max_retries: int = 2
    read_url_timeout: int = 15
    read_url_max_bytes: int = 2_000_000
    read_url_max_chars: int = 6000
    read_url_max_redirects: int = 5
    office_max_chars: int = 200_000
    preview_snippet_chars: int = 600

    public_key_prefix: str = "aref_pk_"
    public_rate_limit_per_minute: int = 30

    drive_timeout: int = 60
    drive_max_folders: int = 200
    drive_max_files: int = 2000
    connector_state_ttl: int = 600

    eval_max_questions: int = 50
    eval_job_timeout: int = 7200
    eval_stale_seconds: int = 300

    worker_max_jobs: int = 4
    worker_job_timeout: int = 900
    stuck_job_seconds: int = 600
    requeue_after_seconds: int = 180
    requeue_batch: int = 20
    usage_rollup_hour: int = 1
    usage_rollup_ttl_days: int = 40

    outbound_proxy: str = ""
    ca_bundle: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
