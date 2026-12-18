"""Platform console: the tenants of this instance and their limits.

Every route here needs a platform admin, and the dependency sets the platform
database scope, so these queries read across tenants on purpose.
"""

from __future__ import annotations

import asyncio
import re
import uuid

import boto3
from botocore.config import Config
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import delete_threads
from app.api.admin.health import system_health
from app.api.platform.schemas import (
    PurgeRequest,
    TenantAdminCreate,
    TenantCounts,
    TenantCreate,
    TenantLimits,
    TenantOidc,
    TenantOut,
    TenantUpdate,
)
from app.core.config import settings
from app.core.rbac import DbSession, PlatformUser
from app.core.redis import get_redis
from app.core.security import encrypt_secret, hash_password
from app.db.models import (
    Agent,
    Conversation,
    Document,
    KnowledgeBase,
    Tenant,
    TenantDomain,
    User,
)
from app.llm.vendors import PROVIDER_KINDS
from app.schemas import AdminHealthOut
from app.services.audit import record
from app.services.providers import new_provider_row

router = APIRouter(prefix="/platform", tags=["platform"])

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _bad(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": code, "message": message},
    )


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": code, "message": message},
    )


def _clean_slug(value: str) -> str:
    slug = value.strip().lower()
    if not _SLUG.match(slug):
        raise _bad(
            "bad_slug",
            "Use 2 to 63 lower-case letters, digits or hyphens, starting with a letter or digit.",
        )
    return slug


def _clean_domains(values: list[str]) -> list[str]:
    out: list[str] = []
    for raw in values:
        domain = raw.strip().lower().removeprefix("@")
        if not domain or " " in domain or "." not in domain:
            raise _bad("bad_domain", f"'{raw}' is not an email domain.")
        if domain in out:
            raise _bad("duplicate_domain", f"'{domain}' is listed twice.")
        out.append(domain)
    return out


def _out(tenant: Tenant, domains: list[str], counts: TenantCounts) -> TenantOut:
    return TenantOut(
        id=tenant.id,
        slug=tenant.slug,
        name=tenant.name,
        description=tenant.description,
        status=tenant.status,
        domains=domains,
        limits=TenantLimits(
            users=tenant.limit_users,
            storage_bytes=tenant.limit_storage_bytes,
            monthly_tokens=tenant.limit_monthly_tokens,
            daily_messages=tenant.limit_daily_messages,
            agents=tenant.limit_agents,
            knowledge_bases=tenant.limit_knowledge_bases,
        ),
        counts=counts,
        oidc=TenantOidc(
            issuer=tenant.oidc_issuer,
            client_id=tenant.oidc_client_id,
            redirect_url=tenant.oidc_redirect_url,
            admin_group=tenant.oidc_admin_group,
            scope=tenant.oidc_scope,
        ),
        has_oidc_secret=bool(tenant.oidc_client_secret_encrypted),
        created_at=tenant.created_at,
    )


async def _domains_by_tenant(db: AsyncSession) -> dict[uuid.UUID, list[str]]:
    rows = (await db.execute(select(TenantDomain.tenant_id, TenantDomain.domain))).all()
    found: dict[uuid.UUID, list[str]] = {}
    for tenant_id, domain in rows:
        found.setdefault(tenant_id, []).append(domain)
    return {key: sorted(value) for key, value in found.items()}


async def _counts_by_tenant(db: AsyncSession) -> dict[uuid.UUID, TenantCounts]:
    found: dict[uuid.UUID, TenantCounts] = {}
    users = (await db.execute(select(User.tenant_id, func.count()).group_by(User.tenant_id))).all()
    for tenant_id, count in users:
        if tenant_id is not None:
            found.setdefault(tenant_id, TenantCounts()).users = int(count)
    for model, field in ((Agent, "agents"), (KnowledgeBase, "knowledge_bases")):
        rows = (
            await db.execute(select(model.tenant_id, func.count()).group_by(model.tenant_id))
        ).all()
        for tenant_id, count in rows:
            if tenant_id is not None:
                setattr(found.setdefault(tenant_id, TenantCounts()), field, int(count))
    rows = (
        await db.execute(
            select(
                Document.tenant_id,
                func.count(),
                func.coalesce(func.sum(Document.size_bytes), 0),
            ).group_by(Document.tenant_id)
        )
    ).all()
    for tenant_id, count, size in rows:
        if tenant_id is not None:
            counts = found.setdefault(tenant_id, TenantCounts())
            counts.documents = int(count)
            counts.storage_bytes = int(size)
    return found


def _s3():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _purge_objects(tenant_id: uuid.UUID) -> int:
    """Remove every stored file of one tenant. Blocking: call in a thread."""
    client = _s3()
    removed = 0
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.s3_bucket, Prefix=f"tenants/{tenant_id}/"):
        keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        if keys:
            client.delete_objects(Bucket=settings.s3_bucket, Delete={"Objects": keys})
            removed += len(keys)
    return removed


async def _purge_redis(patterns: list[str]) -> int:
    redis = get_redis()
    removed = 0
    for pattern in patterns:
        cursor = 0
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=500)
            if keys:
                removed += len(keys)
                await redis.delete(*keys)
            if cursor == 0:
                break
    return removed


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(user: PlatformUser, db: DbSession) -> list[TenantOut]:
    tenants = (await db.scalars(select(Tenant).order_by(Tenant.name))).all()
    domains = await _domains_by_tenant(db)
    counts = await _counts_by_tenant(db)
    return [
        _out(tenant, domains.get(tenant.id, []), counts.get(tenant.id, TenantCounts()))
        for tenant in tenants
    ]


@router.post("/tenants", response_model=TenantOut, status_code=201)
async def create_tenant(body: TenantCreate, user: PlatformUser, db: DbSession) -> TenantOut:
    slug = _clean_slug(body.slug)
    domains = _clean_domains(body.domains)
    if await db.scalar(select(Tenant.id).where(Tenant.slug == slug)) is not None:
        raise _conflict("slug_taken", "Another tenant uses this slug.")
    if domains:
        taken = (
            await db.scalars(select(TenantDomain.domain).where(TenantDomain.domain.in_(domains)))
        ).all()
        if taken:
            raise _conflict(
                "domain_taken", f"{', '.join(sorted(taken))} belongs to another tenant."
            )
    tenant = Tenant(
        slug=slug,
        name=body.name.strip() or slug,
        description=body.description.strip(),
    )
    db.add(tenant)
    await db.flush()
    for domain in domains:
        db.add(TenantDomain(tenant_id=tenant.id, domain=domain))
    for kind in PROVIDER_KINDS:
        db.add(new_provider_row(tenant.id, kind))
    await record(
        db,
        user.email,
        "tenant.created",
        tenant.name,
        f"slug: {slug}; domains: {', '.join(domains)}",
    )
    await db.commit()
    await db.refresh(tenant)
    return _out(tenant, sorted(domains), TenantCounts())


@router.patch("/tenants/{tenant_id}", response_model=TenantOut)
async def update_tenant(
    tenant_id: uuid.UUID, body: TenantUpdate, user: PlatformUser, db: DbSession
) -> TenantOut:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Tenant not found."},
        )
    changes: list[str] = []
    if body.name is not None and body.name.strip() != tenant.name:
        changes.append(f"name: {tenant.name} -> {body.name.strip()}")
        tenant.name = body.name.strip() or tenant.slug
    if body.description is not None:
        description = body.description.strip()
        if description != tenant.description:
            tenant.description = description
            changes.append("description changed")
    if body.status is not None and body.status != tenant.status:
        if body.status not in ("active", "disabled"):
            raise _bad("bad_status", "Use 'active' or 'disabled'.")
        changes.append(f"status: {tenant.status} -> {body.status}")
        tenant.status = body.status
    if body.limits is not None:
        limits = body.limits
        values = {
            "limit_users": limits.users,
            "limit_storage_bytes": limits.storage_bytes,
            "limit_monthly_tokens": limits.monthly_tokens,
            "limit_daily_messages": limits.daily_messages,
            "limit_agents": limits.agents,
            "limit_knowledge_bases": limits.knowledge_bases,
        }
        for field, value in values.items():
            if value is not None and value < 0:
                raise _bad("bad_limit", "A limit cannot be negative.")
            if getattr(tenant, field) != value:
                setattr(tenant, field, value)
        changes.append("limits set")
    if body.oidc is not None:
        for field in ("issuer", "client_id", "redirect_url", "admin_group", "scope"):
            value = getattr(body.oidc, field)
            if value is not None and getattr(tenant, f"oidc_{field}") != value.strip():
                setattr(tenant, f"oidc_{field}", value.strip())
        changes.append("sso set")
    if body.oidc_client_secret is not None:
        tenant.oidc_client_secret_encrypted = (
            encrypt_secret(body.oidc_client_secret) if body.oidc_client_secret else None
        )
        changes.append("sso secret replaced" if body.oidc_client_secret else "sso secret cleared")
    if body.domains is not None:
        domains = _clean_domains(body.domains)
        taken = (
            await db.scalars(
                select(TenantDomain.domain).where(
                    TenantDomain.domain.in_(domains), TenantDomain.tenant_id != tenant.id
                )
            )
        ).all()
        if taken:
            raise _conflict(
                "domain_taken", f"{', '.join(sorted(taken))} belongs to another tenant."
            )
        await db.execute(
            delete(TenantDomain).where(
                TenantDomain.tenant_id == tenant.id, TenantDomain.domain.not_in(domains)
            )
        )
        current = set(
            (
                await db.scalars(
                    select(TenantDomain.domain).where(TenantDomain.tenant_id == tenant.id)
                )
            ).all()
        )
        for domain in domains:
            if domain not in current:
                db.add(TenantDomain(tenant_id=tenant.id, domain=domain))
        changes.append(f"domains: {', '.join(domains) or 'none'}")
    if changes:
        await record(db, user.email, "tenant.updated", tenant.name, "; ".join(changes))
    await db.commit()
    await db.refresh(tenant)
    domains = sorted(
        (
            await db.scalars(
                select(TenantDomain.domain).where(TenantDomain.tenant_id == tenant.id)
            )
        ).all()
    )
    counts = await _counts_by_tenant(db)
    return _out(tenant, domains, counts.get(tenant.id, TenantCounts()))


@router.post("/tenants/{tenant_id}/admins", status_code=201)
async def create_tenant_admin(
    tenant_id: uuid.UUID, body: TenantAdminCreate, user: PlatformUser, db: DbSession
) -> dict:
    """Create the first admin of a company, so it can sign in and add its people."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Tenant not found."},
        )
    email = body.email.strip().lower()
    if "@" not in email:
        raise _bad("bad_email", "This email is not valid.")
    if len(body.password) < 8:
        raise _bad("weak_password", "Use at least 8 characters for the password.")
    exists = await db.scalar(
        select(User).where(User.tenant_id == tenant_id, User.email == email)
    )
    if exists is not None:
        raise _conflict("duplicate_email", "This email is already used in this company.")
    row = User(
        tenant_id=tenant_id,
        email=email,
        name=body.name.strip() or email,
        password_hash=hash_password(body.password),
        role="admin",
        is_active=True,
        is_platform_admin=False,
    )
    db.add(row)
    await record(db, user.email, "tenant.admin_created", tenant.name, email)
    await db.commit()
    return {"ok": True, "user": {"id": str(row.id), "email": email}}


@router.post("/tenants/{tenant_id}/purge")
async def purge_tenant(
    tenant_id: uuid.UUID, body: PurgeRequest, user: PlatformUser, db: DbSession
) -> dict:
    """Remove one tenant, its files and its cached counters. Not reversible."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Tenant not found."},
        )
    if not body.confirm:
        raise _bad("confirm_required", "Send confirm=true to delete this tenant and its data.")
    name = tenant.name
    user_ids = list(await db.scalars(select(User.id).where(User.tenant_id == tenant_id)))
    document_ids = list(
        await db.scalars(select(Document.id).where(Document.tenant_id == tenant_id))
    )
    conversation_ids = list(
        await db.scalars(select(Conversation.id).where(Conversation.tenant_id == tenant_id))
    )
    patterns = [f"tenant:{tenant_id}:*"]
    patterns += [f"quota:{tenant_id}:pub:*", f"ratelimit:{tenant_id}:pub:*"]
    patterns += [f"quota:msg:{item}:*" for item in user_ids]
    patterns += [f"quota:tokens:{item}:*" for item in user_ids]
    patterns += [f"ingest:progress:{item}" for item in document_ids]
    files = await asyncio.to_thread(_purge_objects, tenant_id)
    keys = await _purge_redis(patterns)
    await db.delete(tenant)
    await record(
        db,
        user.email,
        "tenant.purged",
        name,
        f"{len(user_ids)} users, {len(document_ids)} documents, {files} files, {keys} cached keys.",
    )
    await db.commit()
    await delete_threads(conversation_ids)
    return {
        "ok": True,
        "tenant": {"id": str(tenant_id), "name": name},
        "removed": {
            "users": len(user_ids),
            "documents": len(document_ids),
            "files": files,
            "cached_keys": keys,
        },
    }


@router.get("/health", response_model=AdminHealthOut)
async def platform_health(user: PlatformUser, db: DbSession) -> AdminHealthOut:
    """The service checks, for the platform console only."""
    return await system_health(user, db)
