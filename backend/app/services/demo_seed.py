"""Seed the default organization with demo PDFs, an agent and an eval set."""

from __future__ import annotations

import hashlib
import logging
import textwrap
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.queue import enqueue_ingest
from app.core.tenant import scoped_session, set_platform
from app.db.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    AgentVersion,
    Document,
    EvalQuestion,
    Grant,
    KnowledgeBase,
    Tenant,
    User,
)
from app.db.session import get_sessionmaker
from app.services.storage import Storage, document_key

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
            if tenant is None:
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
            from app.core.tenant import reset_scope

            await reset_scope(db)


async def _seed_documents(
    db: AsyncSession, tenant_id: uuid.UUID, kb: KnowledgeBase
) -> dict[str, Document]:
    documents: dict[str, Document] = {}
    new_ids: list[uuid.UUID] = []
    storage = Storage()
    for filename, title, lines in DEMO_DOCUMENTS:
        document = await db.scalar(
            select(Document).where(
                Document.knowledge_base_id == kb.id,
                Document.filename == filename,
            )
        )
        if document is None:
            data = make_demo_pdf(title, lines)
            document = Document(
                tenant_id=tenant_id,
                knowledge_base_id=kb.id,
                title=title,
                filename=filename,
                content_type="application/pdf",
                size_bytes=len(data),
                s3_key="",
                source="upload",
                content_hash=hashlib.sha256(data).hexdigest(),
                status="pending",
            )
            db.add(document)
            await db.flush()
            document.s3_key = document_key(document.id, filename)
            try:
                await storage.put_bytes(document.s3_key, data, "application/pdf")
            except Exception as exc:
                document.status = "failed"
                document.error = f"Upload to the object store failed: {exc}"[:1000]
                log.error("demo PDF upload failed for %s: %s", filename, exc)
            else:
                new_ids.append(document.id)
        documents[filename] = document
    await db.commit()
    for document_id in new_ids:
        await enqueue_ingest(document_id)
    return documents


async def _seed_agent(
    db: AsyncSession, tenant_id: uuid.UUID, admin_id: uuid.UUID, kb: KnowledgeBase
) -> Agent:
    agent = await db.scalar(
        select(Agent).where(Agent.name == DEMO_AGENT_NAME)
    )
    if agent is not None:
        return agent
    agent = Agent(
        tenant_id=tenant_id,
        name=DEMO_AGENT_NAME,
        description="Answers questions from the demo knowledge base.",
        status="published",
        created_by=admin_id,
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        tenant_id=tenant_id,
        agent_id=agent.id,
        version=1,
        prompt=DEMO_PROMPT,
        model="",
        temperature=settings.default_temperature,
        max_tokens=settings.max_output_tokens,
        step_cap=settings.default_step_cap,
        published_at=datetime.now(UTC),
        created_by=admin_id,
    )
    db.add(version)
    await db.flush()
    agent.published_version_id = version.id
    draft = AgentVersion(
        tenant_id=tenant_id,
        agent_id=agent.id,
        version=2,
        prompt=DEMO_PROMPT,
        model="",
        temperature=settings.default_temperature,
        max_tokens=settings.max_output_tokens,
        step_cap=settings.default_step_cap,
        created_by=admin_id,
    )
    db.add(draft)
    await db.flush()
    for target_id in (version.id, draft.id):
        for name in ("search_knowledge_base", "web_search"):
            db.add(
                AgentTool(
                    tenant_id=tenant_id,
                    agent_version_id=target_id,
                    name=name,
                    kind="builtin",
                    config={},
                )
            )
        db.add(
            AgentKnowledgeBase(
                tenant_id=tenant_id,
                agent_version_id=target_id,
                knowledge_base_id=kb.id,
            )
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
    return agent


async def _seed_questions(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    agent: Agent,
    documents: dict[str, Document],
) -> None:
    existing = await db.scalar(
        select(func.count()).select_from(EvalQuestion).where(EvalQuestion.agent_id == agent.id)
    )
    if existing:
        return
    for text, reference, filename in DEMO_QUESTIONS:
        document = documents.get(filename)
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
    await db.commit()


async def seed_demo_default() -> None:
    """Create the demo knowledge base, PDFs, agent and eval set once."""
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
        documents = await _seed_documents(db, tenant_id, kb)
        agent = await _seed_agent(db, tenant_id, admin_id, kb)
        await _seed_questions(db, tenant_id, agent, documents)
        log.info(
            "demo organization seed ready: %s documents, agent %s",
            len(documents),
            agent.id,
        )
