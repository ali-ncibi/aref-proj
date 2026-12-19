"""The member usage report shows only the current user's rows.

Run against a migrated database:
    TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host:port/db uv run pytest tests
"""

import os
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.data.models.agents import Agent
from app.data.models.identity import User
from app.data.models.usage import UsageEvent
from app.services import usage as usage_service

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run database tests"
)


async def test_summary_keeps_only_the_current_user() -> None:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    me_id, other_id = uuid.uuid4(), uuid.uuid4()
    my_agent, other_agent = uuid.uuid4(), uuid.uuid4()

    try:
        async with factory() as db:
            db.add(User(id=me_id, email=f"usage-me-{me_id}@test.local", name="Usage me"))
            db.add(
                User(id=other_id, email=f"usage-other-{other_id}@test.local", name="Usage other")
            )
            await db.flush()
            db.add(Agent(id=my_agent, name=f"Usage me {my_agent}", created_by=me_id))
            db.add(Agent(id=other_agent, name=f"Usage other {other_agent}", created_by=other_id))
            await db.flush()
            db.add(
                UsageEvent(
                    user_id=me_id,
                    agent_id=my_agent,
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                )
            )
            db.add(
                UsageEvent(
                    user_id=other_id,
                    agent_id=other_agent,
                    prompt_tokens=7,
                    completion_tokens=3,
                    total_tokens=10,
                )
            )
            await db.commit()

        async with factory() as db:
            data = await usage_service.summary(db, period="day", user_id=me_id)

        assert [row["user_id"] for row in data["by_user"]] == [str(me_id)]
        assert data["by_user"][0]["email"] == f"usage-me-{me_id}@test.local"
        assert data["by_user"][0]["runs"] == 1
        assert data["by_user"][0]["total_tokens"] == 150

        assert [row["agent_id"] for row in data["by_agent"]] == [str(my_agent)]
        assert data["by_agent"][0]["runs"] == 1
        assert data["by_agent"][0]["total_tokens"] == 150

        assert data["total_runs"] == 1
        assert data["total_tokens"] == 150
    finally:
        async with factory() as db:
            await db.execute(delete(UsageEvent).where(UsageEvent.user_id.in_([me_id, other_id])))
            await db.execute(delete(Agent).where(Agent.id.in_([my_agent, other_agent])))
            await db.execute(delete(User).where(User.id.in_([me_id, other_id])))
            await db.commit()
        await engine.dispose()
