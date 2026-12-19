from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.chat import GrantedAgent
from app.services.quota import granted_agents_with_usage

router = APIRouter(tags=["chat"])


@router.get("/agents", response_model=list[GrantedAgent])
async def list_granted_agents(user: CurrentUser, db: DbSession) -> list[GrantedAgent]:
    return [
        GrantedAgent(
            id=item.agent.id,
            name=item.agent.name,
            description=item.agent.description,
            daily_message_limit=item.grant.daily_message_limit,
            monthly_token_limit=item.grant.monthly_token_limit,
            expires_at=item.grant.expires_at,
            messages_used_today=item.messages_used_today,
            tokens_used_this_month=item.tokens_used_this_month,
        )
        for item in await granted_agents_with_usage(db, user.id)
    ]
