import uuid

import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.events import get_events_client
from app.clients.permissions import get_permissions_client
from app.models import Ticket
from tests.test_participants import FakePermissions, add_participant
from tests.test_registrations import FakeEvents, auth


@pytest.fixture
def sale(app: FastAPI) -> tuple[FakeEvents, FakePermissions, uuid.UUID, uuid.UUID]:
    events = FakeEvents()
    roles = FakePermissions()
    event = events.add(is_free=False)
    owner = uuid.uuid4()
    roles.roles[event] = {owner: "owner"}
    app.dependency_overrides[get_events_client] = lambda: events
    app.dependency_overrides[get_permissions_client] = lambda: roles
    return events, roles, event, owner


Sale = tuple[FakeEvents, FakePermissions, uuid.UUID, uuid.UUID]


def settings(quantity: int, amount: int = 0, sales_open: bool = True) -> dict[str, object]:
    return {
        "quantity": quantity,
        "price": {"amount": amount, "currency": "RUB"},
        "sales_open": sales_open,
    }


async def test_resize_inventory(
    client: httpx2.AsyncClient, session: AsyncSession, sale: Sale, private_key: str
) -> None:
    _, roles, event, owner = sale
    url = f"/v1/events/{event}/ticket-settings"
    headers = auth(private_key, owner)
    assert (await client.get(url, headers=headers)).json()["error"][
        "code"
    ] == "ticket_settings_not_found"
    for quantity in (2, 4, 4):
        body = settings(quantity)
        response = await client.put(url, headers=headers, json=body)
        assert response.json() == {**body, "available": quantity, "event_id": str(event)}
    tickets = list(await session.scalars(select(Ticket).where(Ticket.event_id == event)))
    assert len(tickets) == 4
    tickets[0].status = "reserved"
    tickets[1].status = "sold"
    await session.commit()
    admin = uuid.uuid4()
    roles.grant(event, admin, "admin")
    response = await client.put(url, headers=auth(private_key, admin), json=settings(1, 150))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "quantity_below_sold"
    reader = auth(private_key, uuid.uuid4())
    assert (await client.get(url, headers=reader)).json() == {
        **settings(4),
        "event_id": str(event),
        "available": 2,
    }
    body = settings(2, 100, False)
    response = await client.put(url, headers=auth(private_key, admin), json=body)
    assert response.json() == {**body, "event_id": str(event), "available": 0}
    assert set(await session.scalars(select(Ticket.status).where(Ticket.event_id == event))) == {
        "reserved",
        "sold",
    }


async def test_write_restrictions(
    client: httpx2.AsyncClient, session: AsyncSession, sale: Sale, private_key: str
) -> None:
    events, _, event, owner = sale
    url = f"/v1/events/{event}/ticket-settings"
    headers = auth(private_key, owner)
    body = settings(3)
    assert (await client.put(url, json=body)).status_code == 401
    assert (
        await client.put(url, headers=auth(private_key, uuid.uuid4()), json=body)
    ).status_code == 403
    events.events[event].is_free = True
    assert (await client.put(url, headers=headers, json=body)).json()["error"][
        "code"
    ] == "event_is_free"
    events.events[event].is_free = False
    invalid = await client.put(url, headers=headers, json=settings(0, -1))
    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"] == [
        {"field": "price.amount", "message": "Цена билета должна быть не меньше 0."},
        {"field": "quantity", "message": "Количество билетов должно быть больше 0."},
    ]
    await add_participant(session, event)
    response = await client.put(url, headers=headers, json=body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "event_has_registrations"
    assert (await client.get(url, headers=headers)).status_code == 404
