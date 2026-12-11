import uuid

from sqlalchemy import delete, func, insert, literal, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError

from app.models import Registration, RegistrationSource
from app.models.tickets import Ticket, TicketSalesSettings
from app.schemas.ticket_settings import Money, TicketSettings, TicketSettingsRequest


async def get_settings(session: AsyncSession, event_id: uuid.UUID) -> TicketSettings:
    available = (
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.event_id == TicketSalesSettings.event_id, Ticket.status == "available")
        .scalar_subquery()
    )
    row = (
        await session.execute(
            select(TicketSalesSettings, available).where(TicketSalesSettings.event_id == event_id)
        )
    ).one_or_none()
    if row is None:
        raise ApiError(404, "ticket_settings_not_found", "Продажа билетов не настроена.")
    settings, count = row
    return TicketSettings(
        event_id=event_id,
        price=Money(amount=settings.price_amount, currency="RUB"),
        quantity=settings.quantity,
        sales_open=settings.sales_open,
        available=count,
    )


async def save_settings(
    session: AsyncSession, event_id: uuid.UUID, data: TicketSettingsRequest
) -> TicketSettings:
    details = []
    if data.price.amount < 0:
        details.append({"field": "price.amount", "message": "Цена билета должна быть не меньше 0."})
    if data.quantity < 1:
        details.append({"field": "quantity", "message": "Количество билетов должно быть больше 0."})
    if details:
        raise ApiError(422, "validation_error", "Проверьте введённые данные.", details=details)

    if await session.scalar(
        select(Registration.id)
        .where(
            Registration.event_id == event_id, Registration.source == RegistrationSource.FREE_SIGNUP
        )
        .limit(1)
    ):
        raise ApiError(409, "event_has_registrations", "На мероприятие уже есть бесплатные записи.")

    # UPSERT сериализует и первые, и повторные PUT одного мероприятия до конца транзакции.
    values = dict(
        quantity=data.quantity,
        price_amount=data.price.amount,
        currency=data.price.currency,
        sales_open=data.sales_open,
    )
    await session.execute(
        pg_insert(TicketSalesSettings)
        .values(event_id=event_id, **values)
        .on_conflict_do_update(
            index_elements=[TicketSalesSettings.event_id], set_={**values, "updated_at": func.now()}
        )
    )
    total = await session.scalar(
        select(func.count()).select_from(Ticket).where(Ticket.event_id == event_id)
    )
    delta = data.quantity - (total or 0)
    if delta > 0:
        rows = select(literal(event_id), literal("available")).select_from(
            func.generate_series(1, delta)
        )
        await session.execute(insert(Ticket).from_select(["event_id", "status"], rows))
    elif delta < 0:
        removable = (
            select(Ticket.id)
            .where(Ticket.event_id == event_id, Ticket.status == "available")
            .order_by(Ticket.id)
            .limit(-delta)
            .with_for_update()
        )
        removed = await session.scalars(
            delete(Ticket)
            .where(Ticket.id.in_(removable))
            .returning(Ticket.id)
            .execution_options(synchronize_session=False)
        )
        if len(removed.all()) < -delta:
            await session.rollback()
            raise ApiError(
                409,
                "quantity_below_sold",
                "Нельзя уменьшить количество билетов ниже уже проданного.",
            )
    result = await get_settings(session, event_id)
    await session.commit()
    return result
