import uuid
from datetime import UTC, datetime, timedelta

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.events import EventsClient, get_events_client
from app.models.tickets import Ticket, TicketSalesSettings
from tests.test_registrations import auth


async def test_list_my_tickets(
    client: httpx2.AsyncClient, session: AsyncSession, private_key: str
) -> None:
    user_id = uuid.uuid4()
    headers = auth(private_key, user_id)
    endpoint = "/v1/me/tickets"
    empty = await client.get(endpoint, headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "total": 0, "page": 1, "size": 20}

    event_id, other_event_id = uuid.uuid4(), uuid.uuid4()
    session.add_all(
        TicketSalesSettings(
            event_id=id, price_amount=50000, currency="RUB", quantity=5, sales_open=True
        )
        for id in (event_id, other_event_id)
    )
    await session.flush()
    now = datetime.now(UTC)
    latest = _sold(event_id, user_id, now)
    earlier = _sold(other_event_id, user_id, now - timedelta(days=1))
    session.add_all(
        [
            latest,
            earlier,
            _sold(event_id, uuid.uuid4(), now),
            Ticket(event_id=event_id, owner_id=user_id, status="reserved"),
        ]
    )
    await session.flush()

    for page, ticket in enumerate((latest, earlier), start=1):
        response = await client.get(endpoint, headers=headers, params={"page": page, "size": 1})
        assert response.status_code == 200
        data = response.json()
        assert (data["total"], data["page"], data["size"]) == (2, page, 1)
        assert [item["id"] for item in data["items"]] == [str(ticket.id)]

    response = await client.get(endpoint, headers=headers, params={"event_id": str(other_event_id)})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [item["id"] for item in response.json()["items"]] == [str(earlier.id)]


@pytest.mark.parametrize("event_status", [200, 404, 503])
async def test_ticket_detail(
    app: FastAPI,
    client: httpx2.AsyncClient,
    session: AsyncSession,
    private_key: str,
    event_status: int,
) -> None:
    event_id, user_id = uuid.uuid4(), uuid.uuid4()
    session.add(
        TicketSalesSettings(
            event_id=event_id, price_amount=50000, currency="RUB", quantity=2, sales_open=True
        )
    )
    await session.flush()
    ticket = _sold(event_id, user_id, datetime.now(UTC))
    reserved = Ticket(event_id=event_id, owner_id=user_id, status="reserved")
    session.add_all([ticket, reserved])
    await session.flush()
    event = {
        "id": str(event_id),
        "title": "Концерт",
        "date": "2026-10-25",
        "place_address": "Новосибирск, ул. Пирогова, 1",
    }
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(event_status, json=event)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(base_url="http://events", transport=transport) as http:
        events = EventsClient("http://events", client=http)
        app.dependency_overrides[get_events_client] = lambda: events
        headers = auth(private_key, user_id)
        url = f"/v1/tickets/{ticket.id}"
        denied = await client.get(url, headers=auth(private_key, uuid.uuid4()))
        missing = await client.get(f"/v1/tickets/{uuid.uuid4()}", headers=headers)
        unissued = await client.get(f"/v1/tickets/{reserved.id}", headers=headers)
        for response in (denied, missing, unissued):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "ticket_not_found"
        assert denied.json() == missing.json()
        assert calls == []

        detail = await client.get(url, headers=headers)

    assert calls == [f"/internal/events/{event_id}"]
    if event_status == 503:
        assert detail.status_code == 503
        assert detail.json()["error"]["code"] == "service_unavailable"
    else:
        assert detail.status_code == 200
        assert detail.json()["event"] == (event if event_status == 200 else None)
        assert detail.json()["code"] == ticket.code
        assert detail.json()["price"] == {"amount": 50000, "currency": "RUB"}


def _sold(event_id: uuid.UUID, owner_id: uuid.UUID, purchased_at: datetime) -> Ticket:
    return Ticket(
        event_id=event_id,
        owner_id=owner_id,
        status="sold",
        code=uuid.uuid4().hex,
        price_amount=50000,
        sold_at=purchased_at,
    )
