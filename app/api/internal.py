"""Пути /internal для других сервисов: только с верным X-Service-Token, иначе 403."""

from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from tusumba_common import ApiError, require_service

from app.api.health import Health
from app.db import Session
from app.models import Reservation, Ticket

router = APIRouter(prefix="/internal", tags=["internal"], dependencies=[Depends(require_service)])


@router.get("/example/ping")
async def example_ping() -> Health:
    return Health()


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
