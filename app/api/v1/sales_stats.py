import uuid

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from tusumba_common import ApiError

from app.api.deps import CurrentUserId
from app.clients.events import Events
from app.clients.permissions import Permissions
from app.db import Session
from app.models import Reservation
from app.schemas.purchases import Total

router = APIRouter(tags=["sales"])


class SalesStats(BaseModel):
    event_id: uuid.UUID
    tickets_sold: int
    revenue: Total


@router.get("/events/{id}/stats/sales", operation_id="getSalesStats")
async def get_sales_stats(
    id: uuid.UUID,
    user_id: CurrentUserId,
    permissions: Permissions,
    events: Events,
    session: Session,
) -> SalesStats:
    try:
        roles = await permissions.event_permissions(id, user_id)
        if not roles.has_role("owner", "admin"):
            raise ApiError(403, "forbidden", "Недостаточно прав.")
        event = await events.get_event(id)
    except ApiError as exc:
        if exc.status_code != 503:
            raise
        raise ApiError(
            503, "service_unavailable", "Не удалось загрузить данные. Попробуйте позже."
        ) from exc
    if event.is_free:
        raise ApiError(409, "event_is_free", "Мероприятие бесплатное.")

    query = select(func.sum(Reservation.quantity), func.sum(Reservation.total_amount)).where(
        Reservation.event_id == id, Reservation.status == "paid"
    )
    try:
        tickets, amount = (await session.execute(query)).one()
    except (DBAPIError, PoolTimeout, OSError, TimeoutError) as exc:
        raise ApiError(503, "sales_stats_unavailable", "Статистика временно недоступна.") from exc
    return SalesStats(
        event_id=id, tickets_sold=tickets or 0, revenue=Total(amount=int(amount or 0))
    )
