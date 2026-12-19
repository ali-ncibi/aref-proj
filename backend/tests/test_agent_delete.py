"""Deleting an agent must remove its runs and keep usage totals.

Run against a migrated database:
    TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host:port/db uv run pytest tests
"""

import os
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.data.models.agents import Agent, AgentVersion
from app.data.models.conversations import Conversation
from app.data.models.identity import User
from app.data.models.runs import Run, RunStep
from app.data.models.usage import UsageEvent

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run database tests"
)


async def test_deleting_an_agent_removes_runs_and_keeps_usage() -> None:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    user_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    run_id = uuid.uuid4()
    usage_id = uuid.uuid4()

    try:
        async with factory() as db:
            db.add(User(id=user_id, email=f"delete-{user_id}@test.local", name="Delete test"))
            await db.flush()
            db.add(Agent(id=agent_id, name=f"Delete test {agent_id}", created_by=user_id))
            version = AgentVersion(
                agent_id=agent_id, version=1, prompt="", model="stub", created_by=user_id
            )
            db.add(version)
            await db.flush()
            db.add(
                Conversation(
                    id=conversation_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    agent_version_id=version.id,
                )
            )
            db.add(
                Run(
                    id=run_id,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    agent_version_id=version.id,
                    status="succeeded",
                    config_snapshot={},
                    prompt_tokens=10,
                    completion_tokens=5,
                )
            )
            await db.flush()
            db.add(RunStep(run_id=run_id, kind="llm", name="stub", tokens=15))
            db.add(
                UsageEvent(
                    id=usage_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    run_id=run_id,
                    prompt_tokens=10,
                    completion_tokens=5,
                    total_tokens=15,
                )
            )
            await db.commit()

        async with factory() as db:
            agent = await db.get(Agent, agent_id)
            assert agent is not None
            await db.delete(agent)
            await db.commit()

        async with factory() as db:
            assert await db.get(Agent, agent_id) is None
            assert await db.get(Run, run_id) is None
            assert await db.get(Conversation, conversation_id) is None

            usage = await db.get(UsageEvent, usage_id)
            assert usage is not None
            assert usage.agent_id is None
            assert usage.total_tokens == 15

            await db.execute(delete(UsageEvent).where(UsageEvent.id == usage_id))
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
    finally:
        await engine.dispose()
