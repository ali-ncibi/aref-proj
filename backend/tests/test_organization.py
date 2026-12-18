from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.agents.prompt import prompt_for
from app.api.admin import organization as organization_api
from app.db.models import Tenant
from app.schemas import OrganizationUpdate
from app.services import audit as audit_module
from app.services import organization as organization_module
from app.services.organization import organization_for


class _FakeDb:
    def __init__(self, tenant: Tenant | None) -> None:
        self.tenant = tenant
        self.added: list[object] = []
        self.commits = 0

    async def get(self, model: object, key: object) -> Tenant | None:
        return self.tenant

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, obj: object) -> None:
        pass


async def test_organization_for_builds_the_block_from_the_current_tenant(
    monkeypatch,
) -> None:
    tenant_id = uuid.uuid4()
    tenant = Tenant(id=tenant_id, slug="acme", name="Acme", description="Makes widgets.")
    monkeypatch.setattr(organization_module, "current_tenant", lambda: tenant_id)
    assert await organization_for(_FakeDb(tenant)) == (  # type: ignore[arg-type]
        "Organization: Acme\nOrganization description: Makes widgets."
    )


async def test_organization_for_is_empty_without_a_tenant(monkeypatch) -> None:
    monkeypatch.setattr(organization_module, "current_tenant", lambda: None)
    assert await organization_for(_FakeDb(None)) == ""  # type: ignore[arg-type]


def _env(monkeypatch) -> tuple[Tenant, _FakeDb, SimpleNamespace]:
    tenant_id = uuid.uuid4()
    tenant = Tenant(id=tenant_id, slug="acme", name="Acme", description="Old text")
    monkeypatch.setattr(organization_api, "current_tenant", lambda: tenant_id)
    monkeypatch.setattr(organization_module, "current_tenant", lambda: tenant_id)
    monkeypatch.setattr(audit_module, "current_tenant", lambda: tenant_id)
    admin = SimpleNamespace(email="admin@acme.com", id=uuid.uuid4())
    return tenant, _FakeDb(tenant), admin


async def test_get_organization_returns_name_and_description(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.get_organization(admin, db)  # type: ignore[arg-type]
    assert result.name == "Acme"
    assert result.description == "Old text"
    assert result.agent_context == "Organization: Acme\nOrganization description: Old text"


async def test_agent_context_is_the_exact_text_agents_receive(monkeypatch) -> None:
    _tenant, db, admin = _env(monkeypatch)
    preview = await organization_api.get_organization(admin, db)  # type: ignore[arg-type]
    organization = await organization_for(db)  # type: ignore[arg-type]
    assert preview.agent_context == organization == (
        "Organization: Acme\nOrganization description: Old text"
    )
    prompt = prompt_for("Base prompt", "What does Acme do?", organization)
    assert organization in prompt


async def test_update_organization_trims_and_records_the_change(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.update_organization(
        OrganizationUpdate(name="  Globex  ", description="  Makes rockets.  "),
        admin,  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
    )
    assert result.name == "Globex"
    assert result.description == "Makes rockets."
    assert result.agent_context == (
        "Organization: Globex\nOrganization description: Makes rockets."
    )
    assert tenant.name == "Globex"
    assert tenant.description == "Makes rockets."
    assert db.commits == 1
    assert len(db.added) == 1
    event = db.added[0]
    assert event.action == "organization.updated"  # type: ignore[attr-defined]
    assert event.target == "Globex"  # type: ignore[attr-defined]
    assert event.detail == "name changed; description changed"  # type: ignore[attr-defined]


async def test_update_organization_rejects_a_blank_name(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await organization_api.update_organization(
            OrganizationUpdate(name="   ", description="New text"),
            admin,  # type: ignore[arg-type]
            db,  # type: ignore[arg-type]
        )
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "name_required"  # type: ignore[index]
    assert tenant.name == "Acme"
    assert db.commits == 0
    assert db.added == []


async def test_update_organization_keeps_the_description_when_it_is_omitted(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.update_organization(
        OrganizationUpdate(name="Globex"),
        admin,  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
    )
    assert result.name == "Globex"
    assert result.description == "Old text"
    assert result.agent_context == "Organization: Globex\nOrganization description: Old text"
    assert tenant.description == "Old text"
    assert len(db.added) == 1
    event = db.added[0]
    assert event.detail == "name changed"  # type: ignore[attr-defined]


async def test_update_organization_keeps_the_name_when_it_is_omitted(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.update_organization(
        OrganizationUpdate(description="New text"),
        admin,  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
    )
    assert result.name == "Acme"
    assert result.description == "New text"
    assert result.agent_context == "Organization: Acme\nOrganization description: New text"
    assert tenant.name == "Acme"
    assert len(db.added) == 1
    event = db.added[0]
    assert event.detail == "description changed"  # type: ignore[attr-defined]


async def test_update_organization_can_clear_the_description(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.update_organization(
        OrganizationUpdate(description="   "),
        admin,  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
    )
    assert result.name == "Acme"
    assert result.description == ""
    assert result.agent_context == "Organization: Acme"
    assert tenant.description == ""


async def test_update_organization_skips_an_empty_save(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_api.update_organization(
        OrganizationUpdate(name="Acme", description="Old text"),
        admin,  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
    )
    assert result.name == "Acme"
    assert db.commits == 0
    assert db.added == []
