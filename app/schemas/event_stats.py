import uuid

from pydantic import BaseModel

from app.schemas.purchases import Total


class EventStats(BaseModel):
    event_id: uuid.UUID
    participants: int
    tickets_sold: int
    revenue: Total


class EventStatsList(BaseModel):
    items: list[EventStats]
