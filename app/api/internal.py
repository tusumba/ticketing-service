"""Пути /internal для других сервисов: только с верным X-Service-Token, иначе 403."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from tusumba_common import require_service

from app.api.health import Health
from app.db import Session
from app.schemas.event_stats import EventStatsList
from app.services.event_stats import event_stats

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(require_service)])


@router.get("/example/ping")
async def example_ping() -> Health:
    return Health()


@router.get("/events/stats", operation_id="getEventStatsInternal")
async def get_event_stats(
    session: Session,
    event_id: Annotated[list[uuid.UUID], Query(min_length=1, max_length=100)],
) -> EventStatsList:
    """Events собирает по ним статистику секции (#19707)."""
    return EventStatsList(items=await event_stats(session, event_id))
