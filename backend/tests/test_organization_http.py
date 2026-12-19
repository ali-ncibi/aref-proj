"""HTTP tests for /api/admin/organization against the running stack.

The tests create two temporary tenants and purge them at the end. They use the
API at AREF_TEST_API_URL (default http://localhost/api) and the bootstrap
platform admin from the root .env file.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings


def _client(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=20.0)


@pytest.fixture(scope="module")
def stack() -> Iterator[SimpleNamespace]:
    base_url = os.environ.get("AREF_TEST_API_URL", "http://localhost/api")
    email = settings.bootstrap_admin_email
    password = settings.bootstrap_admin_password
    if not email or not password:
        pytest.skip("Set BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD to run the HTTP tests.")

    clients: list[httpx.Client] = []
    tenant_ids: list[str] = []

    platform = _client(base_url)
    clients.append(platform)
    try:
        try:
            platform.get("/health").raise_for_status()
        except httpx.TransportError:
            pytest.skip(f"The API at {base_url} is not running.")
        login = platform.post("/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text
        assert login.json()["is_platform_admin"] is True

        def sign_in(user_email: str, user_password: str) -> httpx.Client:
            client = _client(base_url)
            clients.append(client)
            response = client.post(
                "/auth/login", json={"email": user_email, "password": user_password}
            )
            assert response.status_code == 200, response.text
            return client

        def new_tenant(label: str) -> tuple[str, str, str, str]:
            slug = f"orgtest-{label}-{uuid.uuid4().hex[:8]}"
            domain = f"{slug}.com"
            created = platform.post(
                "/platform/tenants",
                json={"name": f"Org test {label}", "slug": slug, "domains": [domain]},
            )
            assert created.status_code == 201, created.text
            tenant_id = created.json()["id"]
            tenant_ids.append(tenant_id)
            admin_email = f"admin@{domain}"
            admin_password = "TestPass123!"
            admin = platform.post(
                f"/platform/tenants/{tenant_id}/admins",
                json={"email": admin_email, "password": admin_password, "name": "Admin"},
            )
            assert admin.status_code == 201, admin.text
            return tenant_id, domain, admin_email, admin_password

        tenant_a_id, domain_a, admin_a_email, admin_a_password = new_tenant("a")
        tenant_b_id, _domain_b, admin_b_email, admin_b_password = new_tenant("b")
        admin_a = sign_in(admin_a_email, admin_a_password)
        admin_b = sign_in(admin_b_email, admin_b_password)

        member_email = f"member@{domain_a}"
        member_password = "MemberPass123!"
        created = admin_a.post(
            "/admin/identity/users",
            json={
                "email": member_email,
                "name": "Member",
                "password": member_password,
                "role": "member",
            },
        )
        assert created.status_code == 201, created.text
        member_a = sign_in(member_email, member_password)

        yield SimpleNamespace(
            platform=platform,
            admin_a=admin_a,
            admin_b=admin_b,
            member_a=member_a,
            tenant_a_id=tenant_a_id,
            tenant_b_id=tenant_b_id,
        )
    finally:
        for tenant_id in tenant_ids:
            response = platform.post(
                f"/platform/tenants/{tenant_id}/purge", json={"confirm": True}
            )
            assert response.status_code == 200, response.text
        for client in clients:
            client.close()


def test_member_gets_403(stack: SimpleNamespace) -> None:
    before = stack.admin_a.get("/admin/organization")
    assert before.status_code == 200, before.text
    for response in (
        stack.member_a.get("/admin/organization"),
        stack.member_a.patch("/admin/organization", json={"name": "Member Name"}),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["code"] == "admin_required"
    after = stack.admin_a.get("/admin/organization")
    assert after.status_code == 200, after.text
    assert after.json() == before.json()


def test_platform_admin_gets_403(stack: SimpleNamespace) -> None:
    before = stack.admin_a.get("/admin/organization")
    assert before.status_code == 200, before.text
    for response in (
        stack.platform.get("/admin/organization"),
        stack.platform.patch("/admin/organization", json={"name": "Platform Name"}),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["code"] == "admin_required"
    after = stack.admin_a.get("/admin/organization")
    assert after.status_code == 200, after.text
    assert after.json() == before.json()


def test_platform_admin_can_change_the_description(stack: SimpleNamespace) -> None:
    response = stack.platform.patch(
        f"/platform/tenants/{stack.tenant_b_id}",
        json={"description": "  Platform wrote this.  "},
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"] == "Platform wrote this."

    listed = {row["id"]: row for row in stack.platform.get("/platform/tenants").json()}
    assert listed[stack.tenant_b_id]["description"] == "Platform wrote this."
    organization = stack.admin_b.get("/admin/organization")
    assert organization.status_code == 200, organization.text
    assert organization.json()["description"] == "Platform wrote this."
    assert organization.json()["agent_context"].endswith(
        "Organization description: Platform wrote this."
    )


def test_partial_patch_keeps_the_unset_field(stack: SimpleNamespace) -> None:
    both = stack.admin_a.patch(
        "/admin/organization",
        json={"name": "Partial Org", "description": "First description."},
    )
    assert both.status_code == 200, both.text
    assert both.json() == {
        "name": "Partial Org",
        "description": "First description.",
        "agent_context": (
            "Organization: Partial Org\nOrganization description: First description."
        ),
    }

    name_only = stack.admin_a.patch("/admin/organization", json={"name": "Renamed Org"})
    assert name_only.status_code == 200, name_only.text
    assert name_only.json() == {
        "name": "Renamed Org",
        "description": "First description.",
        "agent_context": (
            "Organization: Renamed Org\nOrganization description: First description."
        ),
    }

    description_only = stack.admin_a.patch(
        "/admin/organization", json={"description": "Second description."}
    )
    assert description_only.status_code == 200, description_only.text
    assert description_only.json() == {
        "name": "Renamed Org",
        "description": "Second description.",
        "agent_context": (
            "Organization: Renamed Org\nOrganization description: Second description."
        ),
    }


def test_another_tenant_cannot_read_or_change_the_organization(stack: SimpleNamespace) -> None:
    a_update = stack.admin_a.patch(
        "/admin/organization",
        json={"name": "Alpha Org", "description": "Alpha only."},
    )
    assert a_update.status_code == 200, a_update.text
    assert a_update.json() == {
        "name": "Alpha Org",
        "description": "Alpha only.",
        "agent_context": "Organization: Alpha Org\nOrganization description: Alpha only.",
    }

    b_get = stack.admin_b.get("/admin/organization", params={"tenant_id": stack.tenant_a_id})
    assert b_get.status_code == 200, b_get.text
    assert b_get.json()["name"] != "Alpha Org"
    assert b_get.json()["description"] != "Alpha only."

    b_update = stack.admin_b.patch(
        "/admin/organization",
        json={
            "name": "Beta Org",
            "description": "Beta only.",
            "tenant_id": stack.tenant_a_id,
        },
    )
    assert b_update.status_code == 200, b_update.text
    assert b_update.json() == {
        "name": "Beta Org",
        "description": "Beta only.",
        "agent_context": "Organization: Beta Org\nOrganization description: Beta only.",
    }

    a_get = stack.admin_a.get("/admin/organization")
    assert a_get.status_code == 200, a_get.text
    assert a_get.json() == {
        "name": "Alpha Org",
        "description": "Alpha only.",
        "agent_context": "Organization: Alpha Org\nOrganization description: Alpha only.",
    }
    b_get = stack.admin_b.get("/admin/organization")
    assert b_get.status_code == 200, b_get.text
    assert b_get.json() == {
        "name": "Beta Org",
        "description": "Beta only.",
        "agent_context": "Organization: Beta Org\nOrganization description: Beta only.",
    }
