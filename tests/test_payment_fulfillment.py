import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock

import httpx2
import pytest
from fastapi import FastAPI
from faststream.rabbit import RabbitBroker
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker
from tusumba_contracts import TicketPurchased

from app.clients.payments import PaymentProvider, ProviderPayment, get_payment_provider
from app.events import publish_pending
from app.models import OutboxMessage
from app.models.purchases import Reservation
from app.services.payment_fulfillment import expire_reservations
from tests.conftest import Sale
from tests.test_purchases import FakeProvider
from tests.test_registrations import auth
from tests.test_ticket_settings import settings


@pytest.mark.parametrize("expired", [False, True])
async def test_purchase_fulfillment(
    app: FastAPI,
    client: httpx2.AsyncClient,
    session: AsyncSession,
    sale: Sale,
    private_key: str,
    expired: bool,
) -> None:
    events, _, event_id, owner = sale
    events.events[event_id].date = date.max
    buyer = auth(private_key, uuid.uuid4())
    base = f"/v1/events/{event_id}"
    admin = auth(private_key, owner)
    configured = await client.put(base + "/ticket-settings", headers=admin, json=settings(2, 500))
    assert configured.is_success

    provider = AsyncMock(spec=PaymentProvider)
    provider.create.side_effect = FakeProvider().create
    app.dependency_overrides[get_payment_provider] = lambda: provider
    response = await client.post(
        base + "/purchases",
        headers={**buyer, "Idempotency-Key": str(uuid.uuid4())},
        json={"quantity": 2},
    )
    assert response.status_code == 201
    purchase_id = uuid.UUID(response.json()["id"])
    provider_id = provider.create.call_args.args[0]
    provider.get_payment.return_value = ProviderPayment(
        id=provider_id, status="waiting_for_capture"
    )
    purchase_url = f"/v1/purchases/{purchase_id}"
    connection = session.bind
    assert isinstance(connection, AsyncConnection)
    sessions = async_sessionmaker(
        connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )

    if expired:
        await session.execute(
            update(Reservation)
            .where(Reservation.id == purchase_id)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await session.commit()
        provider.cancel.return_value = ProviderPayment(id=provider_id, status="canceled")
        await expire_reservations(sessions, provider)
        provider.cancel.assert_awaited_once()
        provider.capture.assert_not_awaited()
        purchase = await client.get(purchase_url, headers=buyer)
        assert purchase.json()["status"] == "expired"
        remaining = await client.get(base + "/ticket-settings", headers=admin)
        assert remaining.json()["available"] == 2
    else:
        provider.capture.return_value = ProviderPayment(id=provider_id, status="succeeded")
        notification = {
            "type": "notification",
            "event": "payment.waiting_for_capture",
            "object": {"id": str(provider_id)},
        }
        for _ in range(2):
            assert (await client.post("/webhooks/payments", json=notification)).status_code == 200
        provider.capture.assert_awaited_once()
        purchase = await client.get(purchase_url, headers=buyer)
        assert purchase.json()["status"] == "paid"
        assert len(purchase.json()["tickets"]) == 2

    messages = (
        await session.scalars(
            select(OutboxMessage).where(OutboxMessage.routing_key == TicketPurchased.routing_key)
        )
    ).all()
    assert len(messages) == (0 if expired else 1)
    if not expired:
        message = messages[0]
        await session.commit()
        broker = AsyncMock(spec=RabbitBroker)
        assert await publish_pending(sessions, broker) == 1
        broker.publish.assert_awaited_once()
        assert broker.publish.call_args.kwargs["routing_key"] == TicketPurchased.routing_key
        assert broker.publish.call_args.args[0] == message.payload
