"""Резервы и платежи (#19700)."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

SCHEMA = "ticketing"


def upgrade() -> None:
    op.create_table(
        "reservations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "event_id",
            sa.Uuid(),
            sa.ForeignKey("ticketing.ticket_sales_settings.event_id"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("total_amount", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("user_id", "idempotency_key"),
        sa.CheckConstraint("status IN ('pending','paid','expired','failed')", name="valid_status"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_reservations_status_expires_at", "reservations", ["status", "expires_at"], schema=SCHEMA
    )
    op.create_foreign_key(
        "fk_tickets_reservation_id_reservations",
        "tickets",
        "reservations",
        ["reservation_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.create_index("ix_tickets_reservation_id", "tickets", ["reservation_id"], schema=SCHEMA)
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "reservation_id",
            sa.Uuid(),
            sa.ForeignKey("ticketing.reservations.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("provider_payment_id", sa.String(), unique=True),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("confirmation_url", sa.String()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("payments", schema=SCHEMA)
    op.drop_constraint(
        "fk_tickets_reservation_id_reservations", "tickets", schema=SCHEMA, type_="foreignkey"
    )
    op.drop_index("ix_tickets_reservation_id", table_name="tickets", schema=SCHEMA)
    op.drop_table("reservations", schema=SCHEMA)
