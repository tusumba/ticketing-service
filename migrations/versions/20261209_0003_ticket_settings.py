"""Настройки продажи и билеты (#19697)."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SCHEMA = "ticketing"


def upgrade() -> None:
    op.create_table(
        "ticket_sales_settings",
        sa.Column("event_id", sa.Uuid(), primary_key=True),
        sa.Column("price_amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("sales_open", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("price_amount >= 0", name="price_nonnegative"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("currency = 'RUB'", name="currency_rub"),
        schema=SCHEMA,
    )
    op.create_table(
        "tickets",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column(
            "event_id",
            sa.Uuid(),
            sa.ForeignKey("ticketing.ticket_sales_settings.event_id"),
            nullable=False,
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("reservation_id", sa.Uuid()),
        sa.Column("owner_id", sa.Uuid()),
        sa.Column("code", sa.String(), unique=True),
        sa.Column("price_amount", sa.Integer()),
        sa.Column("sold_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('available', 'reserved', 'sold')", name="valid_status"),
        schema=SCHEMA,
    )
    op.create_index("ix_tickets_event_id_status", "tickets", ["event_id", "status"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("tickets", schema=SCHEMA)
    op.drop_table("ticket_sales_settings", schema=SCHEMA)
