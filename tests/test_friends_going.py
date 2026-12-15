"""Кто из друзей идёт - с подменой HTTP-ответов Identity (требование #18118)."""

import datetime as dt
import uuid
from collections.abc import AsyncIterator

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError, InternalClient
from tusumba_common.testing import make_token

from app.clients.events import EVENT_NOT_FOUND, EventInfo, get_events_client
from app.clients.friends import FriendsClient, get_friends
from app.models import Registration, RegistrationSource, RegistrationStatus, Visibility
from app.settings import Settings
from tests.conftest import SERVICE_TOKEN

START = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)


class FakeEvents:
    """Известные мероприятия; неизвестное - 404 event_not_found, как у events-service."""

    def __init__(self) -> None:
        self.known: set[uuid.UUID] = set()

    def add(self) -> uuid.UUID:
        event_id = uuid.uuid4()
        self.known.add(event_id)
        return event_id

    async def get_event(self, event_id: uuid.UUID) -> EventInfo:
        if event_id not in self.known:
            raise ApiError(404, *EVENT_NOT_FOUND)
        return EventInfo(id=event_id, date=dt.date(2026, 12, 20), is_free=True, status="confirmed")


@pytest.fixture
def events(app: FastAPI) -> FakeEvents:
    fake = FakeEvents()
    app.dependency_overrides[get_events_client] = lambda: fake
    return fake


@pytest.fixture
def user_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def friend_ids() -> list[uuid.UUID]:
    return [uuid.uuid4() for _ in range(3)]


@pytest.fixture
async def identity_requests(
    app: FastAPI, settings: Settings, user_id: uuid.UUID, friend_ids: list[uuid.UUID]
) -> AsyncIterator[list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        ids = friend_ids if request.url.path == f"/internal/users/{user_id}/friends" else []
        return httpx.Response(
            200,
            json={
                "items": [{"id": str(friend_id), "nickname": friend_id.hex} for friend_id in ids]
            },
        )

    http = InternalClient(base_url=settings.identity_url, transport=httpx.MockTransport(handler))
    friends = FriendsClient(settings.identity_url, client=http)
    app.dependency_overrides[get_friends] = lambda: friends
    try:
        yield requests
    finally:
        await friends.aclose()


@pytest.fixture
def headers(private_key: str, user_id: uuid.UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(private_key, user_id=str(user_id))}"}


async def register(
    session: AsyncSession,
    event_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    minutes: int = 0,
    status: RegistrationStatus = RegistrationStatus.GOING,
    visibility: Visibility = Visibility.PUBLIC,
    source: RegistrationSource = RegistrationSource.FREE_SIGNUP,
) -> Registration:
    registration = Registration(
        event_id=event_id,
        user_id=user_id,
        status=status,
        visibility=visibility,
        source=source,
        created_at=START + dt.timedelta(minutes=minutes),
    )
    session.add(registration)
    await session.flush()
    return registration


async def friends_going(
    client: httpx2.AsyncClient, event_id: uuid.UUID, headers: dict[str, str], **params: int
) -> httpx2.Response:
    return await client.get(f"/v1/events/{event_id}/friends-going", params=params, headers=headers)


async def test_friends_going_interested_and_with_ticket(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    friend_ids: list[uuid.UUID],
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    going, interested, with_ticket = friend_ids
    await register(session, event_id, with_ticket, minutes=2, source=RegistrationSource.TICKET)
    await register(session, event_id, going, minutes=0)
    await register(session, event_id, interested, minutes=1, status=RegistrationStatus.INTERESTED)
    await register(session, event_id, uuid.uuid4())
    await register(session, events.add(), going)

    response = await friends_going(client, event_id, headers)

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"user_id": str(going), "status": "going", "source": "free_signup"},
            {"user_id": str(interested), "status": "interested", "source": "free_signup"},
            {"user_id": str(with_ticket), "status": "going", "source": "ticket"},
        ],
        "total": 3,
        "page": 1,
        "size": 20,
    }


async def test_control_event_returns_only_visible_friends(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    friend_ids: list[uuid.UUID],
    user_id: uuid.UUID,
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    going, interested, anonymous = friend_ids
    no_registration, other_event, stranger, pending, declined = (uuid.uuid4() for _ in range(5))
    friend_ids[:0] = [uuid.uuid4() for _ in range(20)]
    friend_ids.extend((no_registration, other_event, going))
    await register(session, event_id, going, minutes=1)
    await register(
        session,
        event_id,
        interested,
        minutes=2,
        status=RegistrationStatus.INTERESTED,
        visibility=Visibility.FRIENDS_ONLY,
    )
    await register(session, event_id, anonymous, visibility=Visibility.ANONYMOUS)
    await register(session, events.add(), other_event)
    for non_friend in (stranger, pending, declined):
        await register(session, event_id, non_friend)

    response = await friends_going(client, event_id, headers)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {"user_id": str(going), "status": "going", "source": "free_signup"},
            {"user_id": str(interested), "status": "interested", "source": "free_signup"},
        ],
        "total": 2,
        "page": 1,
        "size": 20,
    }
    assert len(identity_requests) == 1
    request = identity_requests[0]
    assert request.method == "GET"
    assert request.url.path == f"/internal/users/{user_id}/friends"
    assert not request.url.query
    assert request.headers["X-Service-Token"] == SERVICE_TOKEN

    second = await friends_going(client, event_id, headers, page=2, size=1)
    assert second.json() == {
        "items": [{"user_id": str(interested), "status": "interested", "source": "free_signup"}],
        "total": 2,
        "page": 2,
        "size": 1,
    }

    beyond = await friends_going(client, event_id, headers, page=3, size=1)
    assert beyond.json() == {"items": [], "total": 2, "page": 3, "size": 1}


async def test_own_registration_is_not_in_list(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    friend_ids: list[uuid.UUID],
    user_id: uuid.UUID,
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    friend_ids.append(user_id)
    await register(session, event_id, user_id)

    response = await friends_going(client, event_id, headers)

    assert response.json()["items"] == []


async def test_no_friend_goes(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    await register(session, event_id, uuid.uuid4())

    response = await friends_going(client, event_id, headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "size": 20}


async def test_user_without_friends(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    headers: dict[str, str],
    friend_ids: list[uuid.UUID],
) -> None:
    friend_ids.clear()
    event_id = events.add()
    await register(session, event_id, uuid.uuid4())

    response = await friends_going(client, event_id, headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "size": 20}


async def test_unknown_event_is_not_found(
    client: httpx2.AsyncClient,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    headers: dict[str, str],
) -> None:
    response = await friends_going(client, uuid.uuid4(), headers)

    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "event_not_found",
        "message": "Мероприятие недоступно.",
    }
    assert identity_requests == []


async def test_requires_token(
    client: httpx2.AsyncClient, events: FakeEvents, identity_requests: list[httpx.Request]
) -> None:
    response = await client.get(f"/v1/events/{events.add()}/friends-going")

    assert response.status_code == 401
    assert identity_requests == []


async def test_invalid_page_size(
    client: httpx2.AsyncClient,
    events: FakeEvents,
    identity_requests: list[httpx.Request],
    headers: dict[str, str],
) -> None:
    response = await friends_going(client, events.add(), headers, size=101)

    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == ["size"]
    assert identity_requests == []


async def test_identity_unavailable_is_not_an_empty_page(
    client: httpx2.AsyncClient, app: FastAPI, events: FakeEvents, headers: dict[str, str]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    transport = httpx.MockTransport(handler)
    async with InternalClient(base_url="http://identity", transport=transport) as http:
        friends = FriendsClient("http://identity", client=http)
        app.dependency_overrides[get_friends] = lambda: friends
        response = await friends_going(client, events.add(), headers)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
