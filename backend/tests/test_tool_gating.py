"""The model only gets the tools the agent enables.

Run against a migrated database:
    TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host:port/db uv run pytest tests
"""

import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agents.registry import build_tools
from app.agents.tools.base import ToolContext
from app.data.models.agents import Agent, AgentTool, AgentVersion
from app.data.models.identity import User

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run database tests"
)


class FakeGateway:
    """Only the provider row lookup is needed to build tool sets."""

    async def provider_row(self, kind: str) -> Any:
        return None


@dataclass
class Env:
    factory: async_sessionmaker[AsyncSession]
    user_id: uuid.UUID
    agent_id: uuid.UUID
    version_id: uuid.UUID


@pytest.fixture
async def env() -> AsyncIterator[Env]:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    version_id = uuid.uuid4()

    async with factory() as db:
        db.add(User(id=user_id, email=f"tools-{user_id}@test.local", name="Tool test"))
        await db.flush()
        db.add(Agent(id=agent_id, name=f"Tool test {agent_id}", created_by=user_id))
        db.add(
            AgentVersion(
                id=version_id,
                agent_id=agent_id,
                version=1,
                prompt="",
                model="stub",
                created_by=user_id,
            )
        )
        await db.commit()

    yield Env(factory=factory, user_id=user_id, agent_id=agent_id, version_id=version_id)

    async with factory() as db:
        await db.execute(delete(Agent).where(Agent.id == agent_id))
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
    await engine.dispose()


def make_ctx(env: Env, with_scopes: bool) -> ToolContext:
    async def embed(_text: str) -> list[float]:
        return [0.0] * 1536

    scopes = [(uuid.uuid4(), None)] if with_scopes else []
    return ToolContext(
        user_id=env.user_id,
        run_id=uuid.uuid4(),
        agent_id=env.agent_id,
        scopes=scopes,
        session_factory=env.factory,
        embed=embed,
    )


async def build(env: Env, with_scopes: bool) -> set[str]:
    async with env.factory() as db:
        version = await db.get(AgentVersion, env.version_id)
        assert version is not None
        tools = await build_tools(
            db=db,
            version=version,
            ctx=make_ctx(env, with_scopes),
            gateway=FakeGateway(),
        )
    return set(tools)


async def declare(env: Env, *names: str) -> None:
    async with env.factory() as db:
        for name in names:
            db.add(
                AgentTool(
                    agent_version_id=env.version_id,
                    name=name,
                    kind="builtin",
                    config={},
                )
            )
        await db.commit()


async def test_knowledge_search_needs_both_scopes_and_the_tool(env: Env) -> None:
    assert await build(env, with_scopes=True) == set()
    assert await build(env, with_scopes=False) == set()

    await declare(env, "search_knowledge_base")
    assert await build(env, with_scopes=True) == {"search_knowledge_base"}
    assert await build(env, with_scopes=False) == set()


async def test_calculator_is_off_until_declared(env: Env) -> None:
    assert "calculator" not in await build(env, with_scopes=False)

    await declare(env, "calculator")
    assert await build(env, with_scopes=False) == {"calculator"}


async def test_web_search_is_offered_until_declared(env: Env) -> None:
    assert "web_search" not in await build(env, with_scopes=False)

    await declare(env, "web_search")
    assert await build(env, with_scopes=False) == {"web_search"}
