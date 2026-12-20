import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError

from app.clients.events import EventsClient
from app.models.tickets import Ticket
from app.schemas.purchases import IssuedTicket
from app.schemas.ticket_settings import Money
from app.schemas.tickets import TicketDetail, TicketPage


def _issued_ticket(ticket: Ticket) -> IssuedTicket:
    if ticket.code is None or ticket.price_amount is None or ticket.sold_at is None:
        raise ApiError(503, "service_unavailable", "Билет временно недоступен. Повторите попытку.")
    return IssuedTicket(
        id=ticket.id,
        event_id=ticket.event_id,
        code=ticket.code,
        price=Money(amount=ticket.price_amount, currency="RUB"),
        purchased_at=ticket.sold_at,
    )


async def list_mine(
    session: AsyncSession, user_id: uuid.UUID, *, event_id: uuid.UUID | None, page: int, size: int
) -> TicketPage:
    query = select(Ticket).where(Ticket.owner_id == user_id, Ticket.status == "sold")
    if event_id is not None:
        query = query.where(Ticket.event_id == event_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = await session.scalars(
        query.order_by(Ticket.sold_at.desc(), Ticket.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    return TicketPage(
        items=[_issued_ticket(row) for row in rows], total=total or 0, page=page, size=size
    )


async def get_mine(
    session: AsyncSession, events: EventsClient, user_id: uuid.UUID, ticket_id: uuid.UUID
) -> TicketDetail:
    row = await session.scalar(
        select(Ticket).where(
            Ticket.id == ticket_id, Ticket.owner_id == user_id, Ticket.status == "sold"
        )
    )
    if row is None:
        raise ApiError(404, "ticket_not_found", "Билет не найден.")
    ticket = _issued_ticket(row)
    event = await events.get_ticket_event(ticket.event_id)
    return TicketDetail(**ticket.model_dump(), event=event)
