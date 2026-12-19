from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.agents.prompt import prompt_for
from app.data.models.identity import Tenant
from app.schemas.identity import OrganizationUpdate
from app.services import audit as audit_module
from app.services import organization as organization_module
from app.services.organization import OrganizationError, organization_for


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
    assert await organization_for(_FakeDb(tenant)) == (
        "Organization: Acme\nOrganization description: Makes widgets."
    )


async def test_organization_for_is_empty_without_a_tenant(monkeypatch) -> None:
    monkeypatch.setattr(organization_module, "current_tenant", lambda: None)
    assert await organization_for(_FakeDb(None)) == ""


def _env(monkeypatch) -> tuple[Tenant, _FakeDb, SimpleNamespace]:
    tenant_id = uuid.uuid4()
    tenant = Tenant(id=tenant_id, slug="acme", name="Acme", description="Old text")
    monkeypatch.setattr(organization_module, "current_tenant", lambda: tenant_id)
    monkeypatch.setattr(audit_module, "current_tenant", lambda: tenant_id)
    admin = SimpleNamespace(email="admin@acme.com", id=uuid.uuid4())
    return tenant, _FakeDb(tenant), admin


async def test_get_organization_returns_name_and_description(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.get_organization(db)
    assert result.name == "Acme"
    assert result.description == "Old text"
    assert result.agent_context == "Organization: Acme\nOrganization description: Old text"


async def test_agent_context_is_the_exact_text_agents_receive(monkeypatch) -> None:
    _tenant, db, admin = _env(monkeypatch)
    preview = await organization_module.get_organization(db)
    organization = await organization_for(db)
    assert (
        preview.agent_context
        == organization
        == ("Organization: Acme\nOrganization description: Old text")
    )
    prompt = prompt_for("Base prompt", "What does Acme do?", organization)
    assert organization in prompt


async def test_update_organization_trims_and_records_the_change(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.update_organization(
        db,
        OrganizationUpdate(name="  Globex  ", description="  Makes rockets.  "),
        admin.email,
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
    assert event.action == "organization.updated"
    assert event.target == "Globex"
    assert event.detail == "name changed; description changed"


async def test_update_organization_rejects_a_blank_name(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    with pytest.raises(OrganizationError) as exc:
        await organization_module.update_organization(
            db,
            OrganizationUpdate(name="   ", description="New text"),
            admin.email,
        )
    assert exc.value.code == "name_required"
    assert tenant.name == "Acme"
    assert db.commits == 0
    assert db.added == []


async def test_update_organization_keeps_the_description_when_it_is_omitted(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.update_organization(
        db,
        OrganizationUpdate(name="Globex"),
        admin.email,
    )
    assert result.name == "Globex"
    assert result.description == "Old text"
    assert result.agent_context == "Organization: Globex\nOrganization description: Old text"
    assert tenant.description == "Old text"
    assert len(db.added) == 1
    event = db.added[0]
    assert event.detail == "name changed"


async def test_update_organization_keeps_the_name_when_it_is_omitted(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.update_organization(
        db,
        OrganizationUpdate(description="New text"),
        admin.email,
    )
    assert result.name == "Acme"
    assert result.description == "New text"
    assert result.agent_context == "Organization: Acme\nOrganization description: New text"
    assert tenant.name == "Acme"
    assert len(db.added) == 1
    event = db.added[0]
    assert event.detail == "description changed"


async def test_update_organization_can_clear_the_description(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.update_organization(
        db,
        OrganizationUpdate(description="   "),
        admin.email,
    )
    assert result.name == "Acme"
    assert result.description == ""
    assert result.agent_context == "Organization: Acme"
    assert tenant.description == ""


async def test_update_organization_skips_an_empty_save(monkeypatch) -> None:
    tenant, db, admin = _env(monkeypatch)
    result = await organization_module.update_organization(
        db,
        OrganizationUpdate(name="Acme", description="Old text"),
        admin.email,
    )
    assert result.name == "Acme"
    assert db.commits == 0
    assert db.added == []
