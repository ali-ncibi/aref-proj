"""Pydantic schemas for the public API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.config import settings


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- identity -------------------------------------------------------------


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    external_id: str | None = None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    name: str = ""
    password: str | None = Field(default=None, min_length=8)
    role: Literal["admin", "member"] = "member"


class UserUpdate(BaseModel):
    name: str | None = None
    role: Literal["admin", "member"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8)


class GroupOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str


class GroupCreate(BaseModel):
    name: str
    description: str = ""


class GroupMembers(BaseModel):
    user_ids: list[uuid.UUID]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# --- grants ---------------------------------------------------------------


class GrantOut(ORMModel):
    id: uuid.UUID
    subject_type: str
    user_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    agent_id: uuid.UUID
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None


class GrantCreate(BaseModel):
    subject_type: Literal["user", "group"]
    user_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    agent_id: uuid.UUID
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class GrantUpdate(BaseModel):
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class GrantSummary(BaseModel):
    agent_id: uuid.UUID
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None


# --- public API keys -------------------------------------------------------


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    allowed_origins: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int = Field(
        default=settings.public_rate_limit_per_minute, ge=1, le=100000
    )
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None


class ApiKeyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    allowed_origins: list[str] | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=100000)
    daily_message_limit: int | None = Field(default=None, ge=0)
    monthly_token_limit: int | None = Field(default=None, ge=0)
    expires_at: datetime | None = None
    is_active: bool | None = None


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    name: str
    prefix: str
    previous_prefix: str | None = None
    previous_key_expires_at: datetime | None = None
    allowed_origins: list[str] = Field(default_factory=list)
    rate_limit_per_minute: int
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None
    is_active: bool
    last_used_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    messages_used_today: int = 0
    tokens_used_this_month: int = 0


class ApiKeyCreated(ApiKeyOut):
    # The full key is returned once, at create or rotate time. Store it now.
    key: str


class ApiKeyRotate(BaseModel):
    overlap_minutes: int = Field(default=1440, ge=1, le=43200)


class PublicAgentOut(BaseModel):
    # Stable across key rotation, so browsers keep the same chat storage.
    key_id: uuid.UUID
    name: str
    description: str = ""


class PublicCitation(BaseModel):
    title: str
    page: int | None = None
    snippet: str = ""
    number: int | None = None


class PublicChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: uuid.UUID | None = None
    # False returns one JSON body. True streams server-sent events.
    stream: bool = False


class PublicQuota(BaseModel):
    messages_used_today: int | None = None
    messages_limit: int | None = None
    tokens_used_this_month: int | None = None
    tokens_limit: int | None = None
    expires_at: datetime | None = None


class PublicChatResponse(BaseModel):
    conversation_id: uuid.UUID
    run_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    answer: str
    citations: list[PublicCitation] = Field(default_factory=list)
    quota: PublicQuota | None = None


class PublicFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    note: str = Field(default="", max_length=2000)


class PublicFeedbackOut(BaseModel):
    feedback: str = ""
    feedback_note: str = ""


class PublicMessage(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[PublicCitation] = Field(default_factory=list)
    feedback: str = ""


class PublicConversationOut(BaseModel):
    id: uuid.UUID
    messages: list[PublicMessage] = Field(default_factory=list)


class TenantSummary(BaseModel):
    id: uuid.UUID
    slug: str
    name: str


class OrganizationOut(BaseModel):
    name: str
    description: str
    # The exact text that is added to every agent's system prompt.
    agent_context: str


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class MeOut(BaseModel):
    user: UserOut
    grants: list[GrantSummary]
    tenant: TenantSummary | None = None
    is_platform_admin: bool = False


# --- providers ------------------------------------------------------------


class ProviderOut(ORMModel):
    id: uuid.UUID
    kind: str
    vendor: str
    base_url: str
    model: str
    embedding_dim: int | None = None
    # USD per 1M tokens, used by the cost report for the LLM and embedding rows.
    input_price: float | None = None
    output_price: float | None = None
    has_api_key: bool = False
    configured: bool = False
    missing: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdate(BaseModel):
    vendor: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    embedding_dim: int | None = Field(default=None, ge=1)
    input_price: float | None = Field(default=None, ge=0)
    output_price: float | None = Field(default=None, ge=0)
    extra: dict[str, Any] | None = None


class ProviderVendorOut(BaseModel):
    id: str
    label: str
    base_url: str = ""
    default_model: str = ""


class ProviderKindOut(BaseModel):
    kind: str
    label: str
    vendors: list[ProviderVendorOut] = Field(default_factory=list)


# --- knowledge ------------------------------------------------------------


class KnowledgeBaseOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str


class KnowledgeBaseCreate(BaseModel):
    name: str
    description: str = ""


class CategoryOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    name: str


class CategoryCreate(BaseModel):
    name: str


class DocumentProgress(BaseModel):
    """Where a running ingest is, so a long file does not look stuck."""

    stage: Literal["queued", "reading", "marking", "indexing"]
    # PDF pages: the window the parser reads now, and the page count.
    page_from: int | None = None
    page: int | None = None
    total_pages: int | None = None
    # Passages: how many are done, of how many.
    done: int | None = None
    total: int | None = None
    elapsed_seconds: int = 0


class DocumentOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    category_id: uuid.UUID | None = None
    title: str
    filename: str
    content_type: str
    size_bytes: int
    source: str
    status: str
    error: str | None = None
    # Only set while the document is pending and a worker is on it.
    progress: DocumentProgress | None = None
    created_at: datetime
    updated_at: datetime


class ReindexOut(BaseModel):
    queued: int


class ConnectorOut(ORMModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    kind: str
    name: str
    folder_id: str
    account_email: str
    enabled: bool
    has_credentials: bool = False
    last_sync_at: datetime | None = None
    last_error: str | None = None
    files_listed: int = 0
    files_copied: int = 0
    files_skipped: int = 0
    files_failed: int = 0


class ConnectorCreate(BaseModel):
    knowledge_base_id: uuid.UUID
    kind: Literal["drive"] = "drive"
    name: str = ""
    folder_id: str = Field(default="", max_length=200)


class ConnectorUpdate(BaseModel):
    name: str | None = None
    folder_id: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None


class ConnectorAppOut(ORMModel):
    kind: str
    client_id: str
    has_client_secret: bool = False
    scopes: str
    redirect_url: str
    enabled: bool


class ConnectorAppUpdate(BaseModel):
    client_id: str = ""
    client_secret: str | None = None
    redirect_url: str = ""
    enabled: bool = True


class AuditEventOut(ORMModel):
    id: uuid.UUID
    actor_email: str
    action: str
    target: str
    detail: str
    created_at: datetime


class AuditEventPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int


# --- evaluations ----------------------------------------------------------


class EvalQuestionOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    lang: str
    text: str
    company: str = ""
    reference_answer: str = ""
    selected: bool
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool = False
    created_at: datetime


class EvalQuestionCreate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"
    text: str = Field(min_length=1, max_length=2000)
    company: str = Field(default="", max_length=200)
    reference_answer: str = Field(default="", max_length=4000)
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool = False


class EvalQuestionUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    company: str | None = Field(default=None, max_length=200)
    reference_answer: str | None = Field(default=None, max_length=4000)
    selected: bool | None = None
    expected_document_id: uuid.UUID | None = None
    expect_absent: bool | None = None


class EvalSelectionUpdate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"
    selected: bool


class EvalResultOut(ORMModel):
    id: uuid.UUID
    question: str
    reference_answer: str = ""
    answer: str
    ok: bool
    correct: bool | None = None
    score_method: str = ""
    score_reason: str = ""
    retrieval_hit: bool | None = None
    duration_ms: int
    tools: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
    feedback: str
    notes: str
    created_at: datetime


class EvalResultPage(BaseModel):
    items: list[EvalResultOut]
    total: int
    limit: int
    offset: int


class EvalFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    notes: str = ""


class EvalRunOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    lang: str
    status: str
    total: int
    succeeded: int
    failed: int
    # Results with a reference answer that received a correctness verdict.
    scored: int = 0
    correct: int = 0
    # Results with an expected document and whether that document was retrieved.
    retrieval_total: int = 0
    retrieval_hits: int = 0
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class EvalRunPage(BaseModel):
    items: list[EvalRunOut]
    total: int
    limit: int
    offset: int


class EvalRunCreate(BaseModel):
    agent_id: uuid.UUID
    lang: Literal["en", "fr"] = "en"


# --- tools ----------------------------------------------------------------


class McpToolOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    enabled: bool
    used_by: list[str] = Field(default_factory=list)


class McpServerOut(ORMModel):
    id: uuid.UUID
    name: str
    url: str
    transport: str
    headers: dict[str, str] = Field(default_factory=dict)
    last_error: str | None = None
    tools: list[McpToolOut] = Field(default_factory=list)
    used_by: list[str] = Field(default_factory=list)


class McpServerCreate(BaseModel):
    name: str
    url: str
    transport: Literal["http", "sse"] = "http"
    headers: dict[str, str] = Field(default_factory=dict)


class McpServerUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    transport: Literal["http", "sse"] | None = None
    headers: dict[str, str] | None = None


class McpToolSelection(BaseModel):
    names: list[str] = Field(default_factory=list)


class BuiltinToolOut(BaseModel):
    name: str
    label: str
    description: str


class McpToolImpact(BaseModel):
    name: str
    agents: list[str] = Field(default_factory=list)


class McpRefreshOut(BaseModel):
    ok: bool
    detail: str = ""
    # Set when the refresh would remove tools that agents still use.
    code: str | None = None
    removed: list[McpToolImpact] = Field(default_factory=list)


class ToolCatalog(BaseModel):
    builtin: list[BuiltinToolOut] = Field(default_factory=list)
    servers: list[McpServerOut] = Field(default_factory=list)


# --- agents ---------------------------------------------------------------


class AgentToolOut(ORMModel):
    name: str
    kind: str
    config: dict[str, Any] = Field(default_factory=dict)


class KbScope(BaseModel):
    knowledge_base_id: uuid.UUID
    category_id: uuid.UUID | None = None


class AgentVersionOut(ORMModel):
    id: uuid.UUID
    version: int
    prompt: str
    model: str
    temperature: float
    max_tokens: int
    step_cap: int
    published_at: datetime | None = None
    created_at: datetime
    tools: list[AgentToolOut] = Field(default_factory=list)
    knowledge_bases: list[KbScope] = Field(default_factory=list)


class AgentOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    status: str
    private_conversations: bool = False
    published_version_id: uuid.UUID | None = None
    updated_at: datetime


class AgentDetail(AgentOut):
    draft_version_id: uuid.UUID
    prompt: str = ""
    model: str = ""
    temperature: float = settings.default_temperature
    max_tokens: int = settings.max_output_tokens
    step_cap: int = settings.default_step_cap
    tools: list[AgentToolOut] = Field(default_factory=list)
    knowledge_bases: list[KbScope] = Field(default_factory=list)
    versions: list[AgentVersionOut] = Field(default_factory=list)


class AgentCreate(BaseModel):
    name: str
    description: str = ""


class AgentUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1)
    step_cap: int | None = Field(default=None, ge=1, le=50)
    tools: list[AgentToolOut] | None = None
    knowledge_bases: list[KbScope] | None = None
    private_conversations: bool | None = None


class AgentVersionRestore(BaseModel):
    # Publish the restored content at once, or only load it into the draft.
    publish: bool = False


class PlaygroundRequest(BaseModel):
    message: str


class RunStepOut(ORMModel):
    kind: str
    name: str
    input: dict[str, Any]
    output: str
    latency_ms: int
    tokens: int
    created_at: datetime


class RunOut(ORMModel):
    id: uuid.UUID
    status: str
    error: str | None = None
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int = 0
    latency_ms: int
    started_at: datetime
    finished_at: datetime | None = None
    steps: list[RunStepOut] = Field(default_factory=list)


class PageHighlight(BaseModel):
    """One marked part of a page, in page points with the origin at the top left."""

    x: float
    y: float
    width: float
    height: float


class Citation(BaseModel):
    document_id: uuid.UUID
    title: str
    page: int | None = None
    snippet: str = ""
    # The number the model used in the answer, so the UI can link it.
    number: int | None = None
    # Where the passage sits on the page, saved at ingestion.
    boxes: list[PageHighlight] = Field(default_factory=list)


class DocumentPageOut(BaseModel):
    """One rendered PDF page and the boxes of the cited passage."""

    filename: str = ""
    page: int
    page_count: int
    width: float
    height: float
    # False for a scanned page: it has no text layer, so nothing can be marked.
    has_text: bool = True
    image: str
    highlights: list[PageHighlight] = Field(default_factory=list)


class DocumentTextOut(BaseModel):
    """The text of a Word, Excel, PowerPoint or plain text file."""

    filename: str = ""
    kind: str
    text: str


class PlaygroundResult(BaseModel):
    answer: str
    citations: list[Citation]
    run: RunOut


# --- chat -----------------------------------------------------------------


class GrantedAgent(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    daily_message_limit: int | None = None
    monthly_token_limit: int | None = None
    expires_at: datetime | None = None
    # Current use of the limits above, so a user sees a warning before the end.
    messages_used_today: int = 0
    tokens_used_this_month: int = 0


class ConversationCreate(BaseModel):
    agent_id: uuid.UUID
    title: str = "New conversation"


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationOut(ORMModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    feedback: str = ""
    feedback_note: str = ""
    created_at: datetime


class MessageFeedbackUpdate(BaseModel):
    feedback: Literal["up", "down", "none"]
    note: str = Field(default="", max_length=2000)


class ConversationDetail(ConversationOut):
    agent_name: str
    messages: list[ChatMessageOut]


class AdminConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    agent_id: uuid.UUID
    agent_name: str
    # Public API conversations have no internal user, only an API key.
    user_id: uuid.UUID | None = None
    user_name: str
    user_email: str
    api_key_name: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminConversationDetail(AdminConversationOut):
    messages: list[ChatMessageOut] = Field(default_factory=list)


class AdminConversationPage(BaseModel):
    items: list[AdminConversationOut] = Field(default_factory=list)
    total: int = 0
    # Count of all conversations for the filters, private agents included.
    total_including_private: int = 0
    # Count of the conversations above that have at least one message.
    total_with_messages: int = 0
    limit: int = settings.page_size
    offset: int = 0


class ConversationViewOut(ORMModel):
    id: uuid.UUID
    admin_email: str
    conversation_id: uuid.UUID | None = None
    conversation_title: str
    agent_name: str
    owner_email: str
    viewed_at: datetime


class ConversationViewPage(BaseModel):
    items: list[ConversationViewOut] = Field(default_factory=list)
    total: int = 0
    limit: int = settings.page_size
    offset: int = 0


class ConversationViewFilters(BaseModel):
    admins: list[str] = Field(default_factory=list)
    agents: list[str] = Field(default_factory=list)


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)


class QuotaOut(BaseModel):
    messages_used_today: int | None = None
    messages_limit: int | None = None
    tokens_used_this_month: int | None = None
    tokens_limit: int | None = None
    expires_at: datetime | None = None


# --- ops ------------------------------------------------------------------


class HealthOut(BaseModel):
    status: str
    version: str


class UsageBucket(BaseModel):
    period: str
    runs: int
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int = 0
    total_tokens: int


class UsageSummary(BaseModel):
    buckets: list[UsageBucket]
    total_runs: int
    total_tokens: int
    embedding_tokens: int = 0
    # None when no run had a model with a listed price.
    total_cost_usd: float | None = None
    by_agent: list[dict[str, Any]] = Field(default_factory=list)
    by_user: list[dict[str, Any]] = Field(default_factory=list)


class HealthCheck(BaseModel):
    name: str
    ok: bool
    detail: str = ""
    latency_ms: int | None = None


class AdminHealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    checks: list[HealthCheck]


