import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Reservation, TicketSalesSettings
from tests.conftest import Sale
from tests.test_registrations import auth


async def test_sales_totals(
    client: httpx2.AsyncClient, session: AsyncSession, sale: Sale, private_key: str
) -> None:
    _, roles, event, owner = sale
    url = f"/v1/events/{event}/sales-stats"
    headers = auth(private_key, owner)
    empty = await client.get(url, headers=headers)
    assert empty.json() == {
        "event_id": str(event),
        "tickets_sold": 0,
        "revenue": {"amount": 0, "currency": "RUB"},
    }

    other_event = uuid.uuid4()
    for event_id in (event, other_event):
        session.add(
            TicketSalesSettings(
                event_id=event_id, price_amount=90000, currency="RUB", quantity=30, sales_open=False
            )
        )
    await session.flush()
    for event_id, status, quantity, total in (
        (event, "paid", 2, 100000),
        (event, "pending", 1, 50000),
        (event, "failed", 1, 50000),
        (event, "expired", 1, 50000),
        (other_event, "paid", 3, 150000),
    ):
        session.add(
            Reservation(
                event_id=event_id,
                user_id=uuid.uuid4(),
                idempotency_key=uuid.uuid4(),
                quantity=quantity,
                total_amount=total,
                status=status,
                expires_at=datetime.now(UTC),
            )
        )
    await session.commit()
    admin = uuid.uuid4()
    roles.grant(event, admin, "admin")
    response = await client.get(url, headers=auth(private_key, admin))
    assert response.json() == {
        "event_id": str(event),
        "tickets_sold": 2,
        "revenue": {"amount": 100000, "currency": "RUB"},
    }


async def test_sales_access(client: httpx2.AsyncClient, sale: Sale, private_key: str) -> None:
    events, roles, event, owner = sale
    url = f"/v1/events/{event}/sales-stats"
    headers = auth(private_key, owner)
    assert (await client.get(url)).status_code == 401
    outsider = uuid.uuid4()
    roles.grant(roles.add_event(), outsider, "owner")
    assert (await client.get(url, headers=auth(private_key, outsider))).status_code == 403
    missing = await client.get(f"/v1/events/{uuid.uuid4()}/sales-stats", headers=headers)
    assert missing.status_code == 404
    events.events[event].is_free = True
    assert (await client.get(url, headers=headers)).status_code == 409
    roles.unavailable = True
    response = await client.get(url, headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Не удалось загрузить данные. Попробуйте позже."


async def test_statistics_unavailable(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    sale: Sale,
    private_key: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, event, owner = sale
    monkeypatch.setattr(session, "execute", AsyncMock(side_effect=ConnectionError()))
    response = await client.get(f"/v1/events/{event}/sales-stats", headers=auth(private_key, owner))
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Статистика временно недоступна."
