from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Reservation, Ticket, TicketSalesSettings
from tests.conftest import SERVICE_TOKEN


async def test_ticket_codes_require_paid_purchase_and_matching_owner(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    event_id, buyer_id = uuid4(), uuid4()
    now = datetime.now(UTC)
    session.add(
        TicketSalesSettings(
            event_id=event_id, price_amount=100, currency="RUB", quantity=1, sales_open=True
        )
    )
    await session.flush()
    purchase = Reservation(
        event_id=event_id,
        user_id=buyer_id,
        status="pending",
        quantity=1,
        total_amount=100,
        idempotency_key=uuid4(),
        expires_at=now + timedelta(minutes=15),
    )
    session.add(purchase)
    await session.flush()
    ticket = Ticket(event_id=event_id, reservation_id=purchase.id, status="reserved")
    session.add(ticket)
    await session.flush()

    path = f"/internal/purchases/{purchase.id}/ticket-codes"
    params = {"user_id": str(buyer_id)}
    headers = {"X-Service-Token": SERVICE_TOKEN}
    assert (await client.get(path, params=params)).status_code == 403
    assert (await client.get(path, params=params, headers=headers)).status_code == 404

    purchase.status = "paid"
    ticket.status = "sold"
    ticket.owner_id = buyer_id
    ticket.sold_at = now
    ticket.price_amount = 100
    ticket.code = "test-admission-code"
    await session.flush()

    response = await client.get(path, params=params, headers=headers)
    assert response.status_code == 200
    assert response.json() == [{"id": str(ticket.id), "code": ticket.code}]
    assert response.headers["Cache-Control"] == "no-store"
    foreign = await client.get(path, params={"user_id": str(uuid4())}, headers=headers)
    assert foreign.status_code == 404
