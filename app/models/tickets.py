import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TicketSalesSettings(Base):
    __tablename__ = "ticket_sales_settings"
    __table_args__ = (
        CheckConstraint("price_amount >= 0", name="price_nonnegative"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("currency = 'RUB'", name="currency_rub"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    price_amount: Mapped[int]
    currency: Mapped[str]
    quantity: Mapped[int]
    sales_open: Mapped[bool]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_event_id_status", "event_id", "status"),
        CheckConstraint("status IN ('available', 'reserved', 'sold')", name="valid_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ticketing.ticket_sales_settings.event_id")
    )
    status: Mapped[str]
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ticketing.reservations.id"), index=True
    )
    owner_id: Mapped[uuid.UUID | None]
    code: Mapped[str | None] = mapped_column(unique=True)
    price_amount: Mapped[int | None]
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
