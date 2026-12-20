import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tusumba_contracts import Money, TicketPurchased

from app.clients.payments import PaymentProvider, ProviderError
from app.events import enqueue_event
from app.models.purchases import Payment, Reservation
from app.models.registrations import (
    Registration,
    RegistrationSource,
    RegistrationStatus,
    Visibility,
)
from app.models.tickets import Ticket

logger = logging.getLogger(__name__)


async def _issue_tickets(session: AsyncSession, reservation: Reservation, payment: Payment) -> None:
    sold_at = datetime.now(UTC)
    tickets = (
        await session.scalars(
            select(Ticket)
            .where(Ticket.reservation_id == reservation.id, Ticket.status == "reserved")
            .with_for_update()
        )
    ).all()
    if len(tickets) != reservation.quantity:
        raise ProviderError("Purchase does not have its expected reserved tickets")

    for ticket in tickets:
        ticket.status = "sold"
        ticket.owner_id = reservation.user_id
        ticket.code = uuid.uuid4().hex
        ticket.price_amount = reservation.total_amount // reservation.quantity
        ticket.sold_at = sold_at
    registration = insert(Registration).values(
        event_id=reservation.event_id,
        user_id=reservation.user_id,
        status=RegistrationStatus.GOING,
        visibility=Visibility.PUBLIC,
        source=RegistrationSource.TICKET,
    )
    await session.execute(
        registration.on_conflict_do_update(
            index_elements=[Registration.event_id, Registration.user_id],
            set_={"status": RegistrationStatus.GOING, "source": RegistrationSource.TICKET},
        )
    )
    reservation.status = "paid"
    payment.status = "succeeded"
    enqueue_event(
        session,
        TicketPurchased(
            purchase_id=reservation.id,
            event_id=reservation.event_id,
            user_id=reservation.user_id,
            ticket_ids=[ticket.id for ticket in tickets],
            quantity=reservation.quantity,
            total=Money(amount=reservation.total_amount),
            purchased_at=sold_at,
        ),
    )


async def reconcile_payment(
    session: AsyncSession, reservation: Reservation, payment: Payment, provider: PaymentProvider
) -> None:
    if reservation.status == "paid":
        return

    provider_id = payment.provider_payment_id
    status = (await provider.get_payment(provider_id)).status if provider_id else "canceled"
    expired = datetime.now(UTC) >= reservation.expires_at
    if status == "waiting_for_capture" and provider_id is not None:
        if reservation.status == "pending" and not expired:
            status = (await provider.capture(provider_id, payment.id)).status
            if status != "succeeded":
                raise ProviderError("Capture outcome is not confirmed")
        else:
            status = (await provider.cancel(provider_id, payment.id)).status
            if status not in ("canceled", "succeeded"):
                raise ProviderError("Cancellation outcome is not confirmed")

    if reservation.status != "pending":
        return
    if status == "succeeded":
        await _issue_tickets(session, reservation, payment)
    elif expired or status == "canceled":
        reservation.status = "expired" if expired else "failed"
        payment.status = "cancelled"
        await session.execute(
            update(Ticket)
            .where(Ticket.reservation_id == reservation.id, Ticket.status == "reserved")
            .values(status="available", reservation_id=None)
        )


async def expire_reservations(
    sessions: async_sessionmaker[AsyncSession], provider: PaymentProvider
) -> None:
    deadline = datetime.now(UTC)
    async with sessions() as session:
        ids = (
            await session.scalars(
                select(Reservation.id).where(
                    Reservation.status == "pending", Reservation.expires_at <= deadline
                )
            )
        ).all()
    for reservation_id in ids:
        try:
            async with sessions.begin() as session:
                row = (
                    await session.execute(
                        select(Reservation, Payment)
                        .join(Payment)
                        .where(Reservation.id == reservation_id, Reservation.status == "pending")
                        .with_for_update(skip_locked=True)
                    )
                ).one_or_none()
                if row is not None:
                    await reconcile_payment(session, row[0], row[1], provider)
        except ProviderError:
            logger.warning("Не удалось сверить платёж для резерва %s", reservation_id)
