from __future__ import annotations

from fastapi import APIRouter

from app.core.rbac import CurrentUser, DbSession
from app.schemas import GrantedAgent
from app.services import quota
from app.services.grants import granted_agents

router = APIRouter(tags=["chat"])


@router.get("/agents", response_model=list[GrantedAgent])
async def list_granted_agents(user: CurrentUser, db: DbSession) -> list[GrantedAgent]:
    out: list[GrantedAgent] = []
    for agent, grant in await granted_agents(db, user.id):
        # Read use only for a limit that exists: a user with no limit needs no count.
        messages = (
            await quota.messages_used_today(db, user.id, agent.id)
            if grant.daily_message_limit is not None
            else 0
        )
        tokens = (
            await quota.tokens_used_this_month(db, user.id, agent.id)
            if grant.monthly_token_limit is not None
            else 0
        )
        out.append(
            GrantedAgent(
                id=agent.id,
                name=agent.name,
                description=agent.description,
                daily_message_limit=grant.daily_message_limit,
                monthly_token_limit=grant.monthly_token_limit,
                expires_at=grant.expires_at,
                messages_used_today=messages,
                tokens_used_this_month=tokens,
            )
        )
    return out
