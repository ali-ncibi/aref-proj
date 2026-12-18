from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.base import ORMModel


class AuditEventOut(ORMModel):
    id: uuid.UUID
    actor_email: str
    action: str
    target: str
    detail: str
    created_at: datetime


class AuditEventPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int
