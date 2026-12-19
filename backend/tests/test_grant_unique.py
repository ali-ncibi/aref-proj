"""A subject can hold only one grant per agent.

Run against a migrated database:
    TEST_DATABASE_URL=postgresql+asyncpg://user:pass@host:port/db uv run pytest tests
"""

import os
import uuid

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.data.models.agents import Agent
from app.data.models.grants import Grant
from app.data.models.identity import Group, User

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run database tests"
)


@pytest.fixture
async def env():
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    group_id = uuid.uuid4()

    async with factory() as db:
        db.add(User(id=user_id, email=f"grant-{user_id}@test.local", name="Grant test"))
        await db.flush()
        db.add(Agent(id=agent_id, name=f"Grant test {agent_id}", created_by=user_id))
        db.add(Group(id=group_id, name=f"Grant group {group_id}"))
        await db.commit()

    yield {
        "factory": factory,
        "user_id": user_id,
        "agent_id": agent_id,
        "group_id": group_id,
    }

    async with factory() as db:
        await db.execute(delete(Grant).where(Grant.agent_id == agent_id))
        await db.execute(delete(Agent).where(Agent.id == agent_id))
        await db.execute(delete(Group).where(Group.id == group_id))
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
    await engine.dispose()


async def test_second_user_grant_is_rejected(env) -> None:
    async with env["factory"]() as db:
        db.add(
            Grant(
                subject_type="user",
                user_id=env["user_id"],
                agent_id=env["agent_id"],
                daily_message_limit=5,
            )
        )
        await db.commit()

        db.add(
            Grant(
                subject_type="user",
                user_id=env["user_id"],
                agent_id=env["agent_id"],
                daily_message_limit=99,
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_second_group_grant_is_rejected(env) -> None:
    async with env["factory"]() as db:
        db.add(
            Grant(
                subject_type="group",
                group_id=env["group_id"],
                agent_id=env["agent_id"],
            )
        )
        await db.commit()

        db.add(
            Grant(
                subject_type="group",
                group_id=env["group_id"],
                agent_id=env["agent_id"],
            )
        )
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_user_and_group_grants_can_coexist(env) -> None:
    async with env["factory"]() as db:
        db.add(
            Grant(
                subject_type="user",
                user_id=env["user_id"],
                agent_id=env["agent_id"],
            )
        )
        db.add(
            Grant(
                subject_type="group",
                group_id=env["group_id"],
                agent_id=env["agent_id"],
            )
        )
        await db.commit()
