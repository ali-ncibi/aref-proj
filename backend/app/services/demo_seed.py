"""Seed the default organization with demo PDFs, an agent and an eval set."""

from __future__ import annotations

import asyncio
import logging
import textwrap
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.queue import enqueue_ingest
from app.core.tenant import reset_scope, scoped_session, set_platform
from app.db.models import (
    Agent,
    Document,
    EvalQuestion,
    Grant,
    KnowledgeBase,
    ProviderConfig,
    Tenant,
    User,
)
from app.db.session import get_sessionmaker
from app.llm.vendors import missing_labels
from app.services import agents as agent_service
from app.services.documents import (
    DocumentStorageError,
    store_document,
    write_document_file,
)

log = logging.getLogger(__name__)

DEMO_KB_NAME = "Demo Knowledge Base"
DEMO_AGENT_NAME = "Demo Assistant"
DEMO_PROMPT = (
    "You are the Aref demo assistant. Answer questions from the attached company "
    "documents. Use the knowledge search tool before you answer. Cite each fact with "
    "its source. If the documents do not hold the answer, say so clearly."
)

# Each item is (filename, title, lines). The seed stores a small, valid PDF with a
# text layer for each one, so ingestion and answers have clear facts to find.
DEMO_DOCUMENTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "employee-handbook.pdf",
        "Aref Demo Employee Handbook",
        (
            "Standard working hours are 09:00 to 17:00, Monday to Friday.",
            "Employees receive 25 days of paid annual leave each year.",
            "Remote work is allowed up to three days per week with manager approval.",
            "Sick leave must be reported to the line manager before 10:00 on the first day.",
            "The probation period for new hires is three months.",
        ),
    ),
    (
        "security-policy.pdf",
        "Aref Demo Security Policy",
        (
            "Passwords must be at least 14 characters long.",
            "Multi-factor authentication is required for all company accounts.",
            "Security incidents must be reported to security@aref-demo.com "
            "within one hour of discovery.",
            "Company laptops must be locked after five minutes of inactivity.",
            "Company data must never be stored on personal cloud accounts.",
        ),
    ),
    (
        "expense-policy.pdf",
        "Aref Demo Expense Policy",
        (
            "Economy class air travel is required for flights under six hours.",
            "Hotel stays are reimbursed up to 180 euros per night.",
            "Expense claims must be submitted within 30 days of the purchase.",
            "Receipts are required for every expense above 20 euros.",
            "Meals during business travel are reimbursed up to 60 euros per day.",
        ),
    ),
    (
        "product-guide.pdf",
        "Aref Demo Product Guide",
        (
            "The Starter plan includes 10 GB of storage and 3 team members.",
            "The Growth plan includes 100 GB of storage and 25 team members.",
            "The Enterprise plan includes unlimited storage and single sign-on.",
            "All plans include email support during business hours.",
            "The Growth plan and the Enterprise plan include priority support.",
        ),
    ),
    (
        "onboarding-checklist.pdf",
        "Aref Demo Onboarding Checklist",
        (
            "New employees must complete security training during the first week.",
            "The IT team creates all accounts on the first day.",
            "New hires meet their assigned buddy during the first week.",
            "The onboarding checklist must be signed by the line manager after 30 days.",
            "The first performance review takes place at the end of the probation period.",
        ),
    ),
)

DEMO_QUESTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "How many days of paid annual leave do employees receive?",
        "25 days",
        "employee-handbook.pdf",
    ),
    (
        "What is the minimum password length?",
        "At least 14 characters",
        "security-policy.pdf",
    ),
    (
        "Within how many days must expense claims be submitted?",
        "30 days",
        "expense-policy.pdf",
    ),
    (
        "How much storage does the Growth plan include?",
        "100 GB",
        "product-guide.pdf",
    ),
    (
        "How long is the probation period for new hires?",
        "Three months",
        "onboarding-checklist.pdf",
    ),
)


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_demo_pdf(title: str, lines: tuple[str, ...] | list[str]) -> bytes:
    """Build a small valid single-page PDF with a Helvetica text layer."""
    text_lines = [title, ""]
    for line in lines:
        text_lines.extend(textwrap.wrap(line, width=88) or [""])
    stream = (
        "BT\n/F1 12 Tf\n50 760 Td\n16 TL\n"
        + "".join(f"({_escape_pdf_text(line)}) Tj T*\n" for line in text_lines)
        + "ET\n"
    ).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{number} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


async def _default_ids() -> tuple[uuid.UUID, uuid.UUID] | None:
    if not settings.default_admin_email or not settings.default_admin_password:
        return None
    email = settings.default_admin_email.strip().lower()
    async with get_sessionmaker()() as db:
        try:
            await set_platform(db)
            tenant = await db.scalar(select(Tenant).where(Tenant.slug == "default"))
            if tenant is None or tenant.status != "active":
                return None
            admin = await db.scalar(
                select(User).where(
                    User.tenant_id == tenant.id,
                    func.lower(User.email) == email,
                )
            )
            if admin is None:
                return None
            return tenant.id, admin.id
        finally:
            await reset_scope(db)


async def _embedding_ready(db: AsyncSession) -> bool:
    provider = await db.scalar(
        select(ProviderConfig).where(ProviderConfig.kind == "embedding").limit(1)
    )
    return provider is not None and not missing_labels(provider)


async def _upload_with_retry(
    db: AsyncSession, document: Document, data: bytes
) -> bool:
    """Store one demo file, retrying transient object-store failures."""
    for attempt in range(3):
        try:
            await write_document_file(db, document, data)
            return True
        except DocumentStorageError:
            if attempt < 2:
                log.warning(
                    "demo PDF upload failed for %s; retry %s", document.filename, attempt + 2
                )
                await asyncio.sleep(1)
    log.error("demo PDF upload failed for %s: %s", document.filename, document.error)
    return False


async def _seed_documents(
    db: AsyncSession, tenant_id: uuid.UUID, kb: KnowledgeBase
) -> tuple[dict[str, Document], bool]:
    documents: dict[str, Document] = {}
    queue_ids: list[uuid.UUID] = []
    provider_ready = await _embedding_ready(db)
    for filename, title, lines in DEMO_DOCUMENTS:
        data = make_demo_pdf(title, lines)
        document = await db.scalar(
            select(Document).where(
                Document.knowledge_base_id == kb.id,
                Document.filename == filename,
            )
        )
        needs_queue = False
        if document is None:
            try:
                document = await store_document(
                    db,
                    knowledge_base_id=kb.id,
                    title=title,
                    filename=filename,
                    content_type="application/pdf",
                    data=data,
                    source="upload",
                    tenant_id=tenant_id,
                    enqueue=False,
                )
            except DocumentStorageError:
                document = await db.scalar(
                    select(Document).where(
                        Document.knowledge_base_id == kb.id,
                        Document.filename == filename,
                    )
                )
                if document is None:  # pragma: no cover - defensive
                    continue
            else:
                needs_queue = provider_ready
        else:
            error = (document.error or "").lower()
            upload_failed = error.startswith("upload to the object store failed")
            provider_missing = "embedding provider is not configured" in error
            if upload_failed or not document.s3_key:
                if await _upload_with_retry(db, document, data):
                    needs_queue = provider_ready
            elif provider_missing:
                document.status = "pending"
                document.error = None
                needs_queue = provider_ready
            elif document.status == "pending":
                needs_queue = provider_ready
        if needs_queue:
            queue_ids.append(document.id)
        documents[filename] = document

    await db.commit()
    # Refresh pending docs on later starts after an embedding provider is set.
    for document_id in dict.fromkeys(queue_ids):
        await enqueue_ingest(document_id)
    if queue_ids and not provider_ready:
        log.info("demo PDFs stay pending until an embedding provider is configured")
    return documents, provider_ready


async def _seed_agent(
    db: AsyncSession, tenant_id: uuid.UUID, admin_id: uuid.UUID, kb: KnowledgeBase
) -> Agent:
    agent = await db.scalar(select(Agent).where(Agent.name == DEMO_AGENT_NAME))
    if agent is None:
        detail = await agent_service.create_agent(
            db,
            name=DEMO_AGENT_NAME,
            description="Answers questions from the demo knowledge base.",
            created_by=admin_id,
            initial=agent_service.AgentVersionInput(prompt=DEMO_PROMPT, model=""),
            publish=True,
        )
        agent = await db.get(Agent, detail.id)
        if agent is None:  # pragma: no cover - just created
            raise RuntimeError("The demo agent could not be created.")
    published = await agent_service.ensure_published_version(
        db,
        agent,
        admin_id=admin_id,
        default_prompt=DEMO_PROMPT,
    )
    current_draft = await agent_service.draft(db, agent)
    if not current_draft.prompt.strip() and published.prompt.strip():
        current_draft.prompt = published.prompt
    for version in (published, current_draft):
        for name in ("search_knowledge_base", "web_search"):
            await agent_service.ensure_tool(
                db, version.id, agent_service.AgentToolSpec(name=name)
            )
        await agent_service.ensure_scope(
            db, version.id, knowledge_base_id=kb.id
        )
    grant = await db.scalar(
        select(Grant).where(Grant.user_id == admin_id, Grant.agent_id == agent.id)
    )
    if grant is None:
        db.add(
            Grant(
                tenant_id=tenant_id,
                subject_type="user",
                user_id=admin_id,
                agent_id=agent.id,
                created_by=admin_id,
            )
        )
    await db.commit()
    await db.refresh(agent)
    return agent


async def _seed_questions(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    agent: Agent,
    documents: dict[str, Document],
) -> None:
    rows = (
        await db.scalars(select(EvalQuestion).where(EvalQuestion.agent_id == agent.id))
    ).all()
    by_text = {row.text: row for row in rows}
    for text, reference, filename in DEMO_QUESTIONS:
        document = documents.get(filename)
        row = by_text.get(text)
        if row is None:
            db.add(
                EvalQuestion(
                    tenant_id=tenant_id,
                    agent_id=agent.id,
                    lang="en",
                    text=text,
                    reference_answer=reference,
                    expected_document_id=document.id if document is not None else None,
                    selected=True,
                )
            )
        elif row.expected_document_id is None and document is not None:
            row.expected_document_id = document.id
    await db.commit()


async def seed_demo_default() -> None:
    """Create and repair the demo knowledge base, PDFs, agent and eval set."""
    ids = await _default_ids()
    if ids is None:
        return
    tenant_id, admin_id = ids
    async with scoped_session(tenant_id) as db:
        kb = await db.scalar(
            select(KnowledgeBase).where(KnowledgeBase.name == DEMO_KB_NAME)
        )
        if kb is None:
            kb = KnowledgeBase(
                tenant_id=tenant_id,
                name=DEMO_KB_NAME,
                description="Five demo policy and product PDFs.",
            )
            db.add(kb)
            await db.commit()
            await db.refresh(kb)
        documents, provider_ready = await _seed_documents(db, tenant_id, kb)
        agent = await _seed_agent(db, tenant_id, admin_id, kb)
        await _seed_questions(db, tenant_id, agent, documents)
        log.info(
            "demo organization seed ready: %s documents, agent %s, embedding ready: %s",
            len(documents),
            agent.id,
            provider_ready,
        )
