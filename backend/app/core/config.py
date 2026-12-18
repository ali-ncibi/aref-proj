from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Instance-level configuration, read once from the environment.

    Every tunable value lives here and in the root .env. Code reads it from
    ``settings``; a number is never written twice.
    """

    # The root .env is the one source, from the repo root or from backend/.
    # In a container neither file exists and Compose passes the values instead.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", case_sensitive=False
    )

    app_env: str = "dev"
    app_version: str = "0.1.0"
    public_url: str = "http://localhost:8080"

    # Secrets
    secret_key: str = "dev-secret-change-me"
    encryption_key: str = "dev-encryption-key-change-me"

    # Data stores
    # The app connects as aref_app, which row-level security applies to.
    database_url: str = "postgresql+asyncpg://aref_app:aref@localhost:5432/aref"
    # Migrations and backfills need the owner.
    database_url_sync: str = "postgresql+psycopg://aref:aref@localhost:5432/aref"
    app_db_password: str = "aref"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:8333"
    s3_bucket: str = "aref"
    s3_access_key: str = "any"
    s3_secret_key: str = "any"
    s3_region: str = "us-east-1"

    # Session
    session_cookie: str = "aref_session"
    # A readable hint cookie: the UI sees that somebody signed in without /me.
    signed_in_cookie: str = "aref_signed_in"
    session_ttl_hours: int = 12
    cookie_secure: bool = False

    # Bootstrap
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    # Easy demo admin in the default organization. Set an email or password to
    # empty to skip this seed.
    default_admin_email: str = "admin@default.com"
    default_admin_password: str = "admin1234"
    default_admin_name: str = "Default admin"

    # Sign-in through an identity provider is set per tenant; this only holds
    # the cookie and the time the browser may wait at the provider.
    oidc_state_cookie: str = "aref_oidc_state"
    oidc_state_ttl: int = 600

    # Runtime defaults
    vector_dim: int = 1536
    default_temperature: float = 0.2
    default_step_cap: int = 15
    max_output_tokens: int = 1024
    # Rows in one page of the admin lists. The UI reads this too, and it is also
    # the largest page the API answers.
    page_size: int = 50
    # The model numbers its sources [1]..[n]; this is the largest number.
    citation_max_number: int = 999
    # The worker writes a health key this often; ARQ keeps the key one second more.
    worker_health_interval: int = 30

    # LLM provider calls
    llm_timeout: int = 120
    llm_max_retries: int = 2

    # Ingestion
    embed_batch: int = 32
    # A saved progress line lives this long; the TTL only covers a dead worker.
    ingest_progress_ttl: int = 86400
    ingest_chunk_size: int = 1000
    ingest_chunk_overlap: int = 150
    # "docling" (default) or "legacy" (pypdf, text layer only)
    ingest_parser: str = "docling"
    docling_artifacts_path: str = ""
    docling_threads: int = 4
    # Stop one conversion after this many seconds; 0 disables the limit.
    docling_document_timeout: int = 600
    # Pages per Docling pass. A smaller window uses less memory.
    docling_page_window: int = 20
    # Ingest jobs run longer than the default job timeout.
    ingest_job_timeout: int = 3600
    max_upload_bytes: int = 50 * 1024 * 1024

    # Retrieval and the agent tools
    rag_rrf_k: int = 60
    rag_pool: int = 4
    rag_default_top_k: int = 10
    rag_company_boost: float = 1.5
    rag_max_searches: int = 5
    rag_max_terms: int = 12
    # Per-run caps for the other tools that call the network or a service.
    web_search_max_searches: int = 3
    read_url_max_reads: int = 3
    mcp_max_calls: int = 5
    # Reranker tuning. The vendor, URL, model, key and pacing come from the
    # reranker row in Admin -> Providers, never from this file.
    rag_rerank_candidates: int = 40
    rag_rerank_timeout: float = 10.0
    rag_rerank_max_retries: int = 2
    read_url_timeout: int = 15
    read_url_max_bytes: int = 2_000_000
    read_url_max_chars: int = 6000
    read_url_max_redirects: int = 5
    office_max_chars: int = 200_000
    preview_snippet_chars: int = 600

    # Public API keys
    public_key_prefix: str = "aref_pk_"
    public_rate_limit_per_minute: int = 30

    # Connectors
    drive_timeout: int = 60
    drive_max_folders: int = 200
    drive_max_files: int = 2000
    # How long a Drive sign-in may wait before the admin comes back.
    connector_state_ttl: int = 600

    # Evaluations: questions per run, the job timeout and the dead-run window.
    eval_max_questions: int = 50
    eval_job_timeout: int = 7200
    eval_stale_seconds: int = 300

    # Worker
    worker_max_jobs: int = 4
    worker_job_timeout: int = 900
    # A job that waits this long in the queue is stuck.
    stuck_job_seconds: int = 600
    # A pending document is queued again after this long, this many at a time.
    requeue_after_seconds: int = 180
    requeue_batch: int = 20
    usage_rollup_hour: int = 1
    usage_rollup_ttl_days: int = 40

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
