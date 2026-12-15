import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError

from app.clients.events import EventsClient, today_in_novosibirsk
from app.clients.payments import PaymentProvider, ProviderError
from app.models.purchases import Payment, Reservation
from app.models.tickets import Ticket, TicketSalesSettings
from app.schemas.purchases import IssuedTicket, Purchase, Total
from app.schemas.ticket_settings import Money


async def reserve(
    session: AsyncSession,
    events: EventsClient,
    event_id: uuid.UUID,
    user_id: uuid.UUID,
    key: uuid.UUID,
    quantity: int,
    ttl: int,
) -> tuple[uuid.UUID, bool]:
    # Serialize retries even before the first reservation row exists.
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"{user_id}/{key}", 0)))
    )
    existing = await session.scalar(
        select(Reservation).where(
            Reservation.user_id == user_id, Reservation.idempotency_key == key
        )
    )
    if existing is not None:
        if existing.event_id != event_id or existing.quantity != quantity:
            raise ApiError(
                409, "idempotency_key_reused", "Ключ уже использован для другой покупки."
            )
        await session.commit()
        return existing.id, False
    event = await events.get_event(event_id)
    if event.is_free:
        raise ApiError(409, "event_is_free", "Мероприятие бесплатное.")
    settings = await session.get(TicketSalesSettings, event_id, with_for_update=True)
    if not settings or not settings.sales_open or event.is_finished(today_in_novosibirsk()):
        raise ApiError(409, "sales_closed", "Продажа билетов закрыта.")
    tickets = (
        await session.scalars(
            select(Ticket)
            .where(Ticket.event_id == event_id, Ticket.status == "available")
            .order_by(Ticket.id)
            .limit(quantity)
            .with_for_update(skip_locked=True)
        )
    ).all()
    if len(tickets) < quantity:
        raise ApiError(409, "tickets_sold_out", "Недостаточно доступных билетов.")
    reservation = Reservation(
        event_id=event_id,
        user_id=user_id,
        idempotency_key=key,
        quantity=quantity,
        total_amount=settings.price_amount * quantity,
        status="pending",
        expires_at=datetime.now(UTC) + timedelta(minutes=ttl),
    )
    session.add(reservation)
    await session.flush()
    for ticket in tickets:
        ticket.status = "reserved"
        ticket.reservation_id = reservation.id
    session.add(
        Payment(
            reservation_id=reservation.id,
            amount=reservation.total_amount,
            currency="RUB",
            status="created",
            provider="yookassa",
        )
    )
    await session.commit()
    return reservation.id, True


async def create_checkout(
    session: AsyncSession, purchase_id: uuid.UUID, provider: PaymentProvider
) -> None:
    reservation, payment = (
        await session.execute(
            select(Reservation, Payment)
            .join(Payment)
            .where(Reservation.id == purchase_id)
            .with_for_update()
        )
    ).one()
    if reservation.status != "pending" or payment.status != "created":
        return
    expired = datetime.now(UTC) >= reservation.expires_at
    if not expired:
        try:
            checkout = await provider.create(payment.id, purchase_id, payment.amount)
        except ProviderError:
            pass
        else:
            payment.provider_payment_id = checkout.id
            payment.confirmation_url = str(checkout.confirmation.confirmation_url)
            payment.status = "pending"
            await session.commit()
            return
    reservation.status = "expired" if expired else "failed"
    payment.status = "failed"
    await session.execute(
        update(Ticket)
        .where(Ticket.reservation_id == purchase_id, Ticket.status == "reserved")
        .values(status="available", reservation_id=None)
    )
    await session.commit()
    if not expired:
        raise ApiError(502, "payment_provider_error", "Оплата не прошла. Попробуйте ещё раз.")


async def get_purchase(
    session: AsyncSession, purchase_id: uuid.UUID, user_id: uuid.UUID
) -> Purchase:
    row = (
        await session.execute(
            select(Reservation, Payment.confirmation_url)
            .join(Payment)
            .where(Reservation.id == purchase_id, Reservation.user_id == user_id)
        )
    ).one_or_none()
    if row is None:
        raise ApiError(404, "purchase_not_found", "Покупка не найдена.")
    reservation, url = row
    result = Purchase(
        id=reservation.id,
        event_id=reservation.event_id,
        status=reservation.status,
        quantity=reservation.quantity,
        total=Total(amount=reservation.total_amount),
        created_at=reservation.created_at,
        expires_at=reservation.expires_at,
        confirmation_url=url
        if reservation.status == "pending" and datetime.now(UTC) < reservation.expires_at
        else None,
    )
    if reservation.status == "paid":
        rows = await session.execute(
            select(Ticket.id, Ticket.event_id, Ticket.code, Ticket.price_amount, Ticket.sold_at)
            .where(Ticket.reservation_id == purchase_id, Ticket.status == "sold")
            .order_by(Ticket.id)
        )
        result.tickets = [
            IssuedTicket(
                id=t.id,
                event_id=t.event_id,
                code=t.code,
                price=Money(amount=t.price_amount, currency="RUB"),
                purchased_at=t.sold_at,
            )
            for t in rows
        ]
    return result
