"""Участники и продажи по мероприятиям для статистики секции в events-service (#18105)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError

from app.models import Registration, Reservation
from app.schemas.event_stats import EventStats
from app.schemas.purchases import Total


async def event_stats(session: AsyncSession, event_ids: list[uuid.UUID]) -> list[EventStats]:
    """Показатели в порядке запроса, повторные id не дублируются; нет записей и продаж - нули.

    Участники считаются так же, как в GET /v1/events/{id}/participants: все записи мероприятия,
    бесплатные и по купленному билету. Продажи - как в GET /v1/events/{id}/sales-stats:
    только покупки в статусе paid по цене на момент покупки.
    """
    ids = list(dict.fromkeys(event_ids))
    participants_query = (
        select(Registration.event_id, func.count())
        .where(Registration.event_id.in_(ids))
        .group_by(Registration.event_id)
    )
    sales_query = (
        select(
            Reservation.event_id,
            func.sum(Reservation.quantity),
            func.sum(Reservation.total_amount),
        )
        .where(Reservation.event_id.in_(ids), Reservation.status == "paid")
        .group_by(Reservation.event_id)
    )
    try:
        participants = {
            event_id: count for event_id, count in await session.execute(participants_query)
        }
        sales = {
            event_id: (int(tickets), int(amount))
            for event_id, tickets, amount in await session.execute(sales_query)
        }
    except (DBAPIError, PoolTimeout, OSError, TimeoutError) as exc:
        raise ApiError(503, "sales_stats_unavailable", "Статистика временно недоступна.") from exc
    items = []
    for event_id in ids:
        tickets, amount = sales.get(event_id, (0, 0))
        items.append(
            EventStats(
                event_id=event_id,
                participants=participants.get(event_id, 0),
                tickets_sold=tickets,
                revenue=Total(amount=amount),
            )
        )
    return items
