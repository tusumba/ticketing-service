"""GET /internal/events/stats: участники и продажи для статистики секции (#19707)."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RegistrationSource, RegistrationStatus, Reservation, TicketSalesSettings
from tests.conftest import SERVICE_TOKEN
from tests.test_participants import add_participant

URL = "/internal/events/stats"
INTERNAL = {"X-Service-Token": SERVICE_TOKEN}


async def add_sale(
    session: AsyncSession, event_id: uuid.UUID, *, status: str, quantity: int, total: int
) -> None:
    if await session.get(TicketSalesSettings, event_id) is None:
        session.add(
            TicketSalesSettings(
                event_id=event_id, price_amount=50000, currency="RUB", quantity=30, sales_open=True
            )
        )
        await session.flush()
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
    await session.flush()


def stats(
    event_id: uuid.UUID, participants: int, tickets_sold: int, amount: int
) -> dict[str, object]:
    return {
        "event_id": str(event_id),
        "participants": participants,
        "tickets_sold": tickets_sold,
        "revenue": {"amount": amount, "currency": "RUB"},
    }


async def test_participants_and_sales_by_event(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    paid, free, empty, other = (uuid.uuid4() for _ in range(4))
    # Контрольная покупка из #18101: 2 билета по 500 - продано 2, сумма 1000.
    await add_sale(session, paid, status="paid", quantity=2, total=100000)
    await add_participant(session, paid, source=RegistrationSource.TICKET)
    for status in ("pending", "failed", "expired"):
        await add_sale(session, paid, status=status, quantity=1, total=50000)
    await add_participant(session, free)
    await add_participant(session, free, status=RegistrationStatus.INTERESTED)
    await add_sale(session, other, status="paid", quantity=3, total=150000)
    await add_participant(session, other)

    response = await client.get(
        URL, params=[("event_id", str(e)) for e in (paid, free, empty, paid)], headers=INTERNAL
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            stats(paid, participants=1, tickets_sold=2, amount=100000),
            stats(free, participants=2, tickets_sold=0, amount=0),
            stats(empty, participants=0, tickets_sold=0, amount=0),
        ]
    }


async def test_participants_match_participants_list(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    event = uuid.uuid4()
    await add_participant(session, event, source=RegistrationSource.TICKET)
    await add_participant(session, event, status=RegistrationStatus.INTERESTED)
    response = await client.get(URL, params={"event_id": str(event)}, headers=INTERNAL)
    assert response.json()["items"][0]["participants"] == 2


async def test_requires_service_token(client: httpx2.AsyncClient) -> None:
    params = {"event_id": str(uuid.uuid4())}
    assert (await client.get(URL, params=params)).status_code == 403
    wrong = {"X-Service-Token": "wrong"}
    assert (await client.get(URL, params=params, headers=wrong)).status_code == 403


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"event_id": "not-a-uuid"},
        {"event_id": [str(uuid.uuid4()) for _ in range(101)]},
    ],
)
async def test_invalid_event_ids(
    client: httpx2.AsyncClient, params: dict[str, str | list[str]]
) -> None:
    response = await client.get(URL, params=params, headers=INTERNAL)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_database_unavailable(
    client: httpx2.AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session, "execute", AsyncMock(side_effect=ConnectionError()))
    response = await client.get(URL, params={"event_id": str(uuid.uuid4())}, headers=INTERNAL)
    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "sales_stats_unavailable",
        "message": "Статистика временно недоступна.",
    }
