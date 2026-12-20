"""Пути /internal для других сервисов: только с верным X-Service-Token, иначе 403."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import select
from tusumba_common import ApiError, require_service

from app.api.health import Health
from app.db import Session
from app.models import Reservation, Ticket
from app.schemas.event_stats import EventStatsList
from app.services.event_stats import event_stats

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(require_service)])


@router.get("/example/ping")
async def example_ping() -> Health:
    return Health()


@router.get("/events/stats", operation_id="getEventStatsInternal")
async def get_event_stats(
    session: Session,
    event_id: Annotated[list[UUID], Query(min_length=1, max_length=100)],
) -> EventStatsList:
    """Events собирает по ним статистику секции (#19707)."""
    return EventStatsList(items=await event_stats(session, event_id))


class InternalTicketCode(BaseModel):
    id: UUID
    code: str


@router.get("/purchases/{id}/ticket-codes", operation_id="getPurchasedTicketCodesInternal")
async def get_purchased_ticket_codes(
    id: UUID, user_id: UUID, session: Session, response: Response
) -> list[InternalTicketCode]:
    rows = await session.execute(
        select(Ticket.id, Ticket.code)
        .join(Reservation, Ticket.reservation_id == Reservation.id)
        .where(
            Reservation.id == id,
            Reservation.user_id == user_id,
            Reservation.status == "paid",
            Ticket.owner_id == user_id,
            Ticket.status == "sold",
        )
        .order_by(Ticket.id)
    )
    codes = [InternalTicketCode(id=ticket_id, code=code) for ticket_id, code in rows if code]
    if not codes:
        raise ApiError(404, "purchase_not_found", "Оплаченная покупка не найдена.")
    response.headers["Cache-Control"] = "no-store"
    return codes
