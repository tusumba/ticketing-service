import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUserId
from app.clients.events import Events
from app.db import Session
from app.schemas.tickets import TicketDetail, TicketPage
from app.services import tickets

router = APIRouter(tags=["tickets"])


@router.get("/me/tickets", operation_id="listMyTickets", summary="Мои билеты")
async def list_my_tickets(
    user_id: CurrentUserId,
    session: Session,
    event_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TicketPage:
    return await tickets.list_mine(session, user_id, event_id=event_id, page=page, size=size)


@router.get("/tickets/{id}", operation_id="getTicket", summary="Билет")
async def get_ticket(
    id: uuid.UUID, user_id: CurrentUserId, session: Session, events: Events
) -> TicketDetail:
    return await tickets.get_mine(session, events, user_id, id)
