"""Кто из друзей идёт - на заглушке друзей (требование #18118)."""

import datetime as dt
import json
import uuid

import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession
from tusumba_common import ApiError
from tusumba_common.testing import make_token

from app.clients.events import EVENT_NOT_FOUND, EventInfo, get_events_client
from app.clients.friends import StubFriends, get_friends
from app.models import Registration, RegistrationSource, RegistrationStatus, Visibility
from app.settings import Settings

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
def friends(app: FastAPI, user_id: uuid.UUID, friend_ids: list[uuid.UUID]) -> StubFriends:
    stub = StubFriends({user_id: friend_ids})
    app.dependency_overrides[get_friends] = lambda: stub
    return stub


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
    friends: StubFriends,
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


async def test_anonymous_friend_is_hidden_friends_only_is_shown(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    friends: StubFriends,
    friend_ids: list[uuid.UUID],
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    await register(session, event_id, friend_ids[0], visibility=Visibility.ANONYMOUS)
    await register(session, event_id, friend_ids[1], visibility=Visibility.FRIENDS_ONLY)

    response = await friends_going(client, event_id, headers)

    assert [item["user_id"] for item in response.json()["items"]] == [str(friend_ids[1])]
    assert response.json()["total"] == 1


async def test_own_registration_is_not_in_list(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    friends: StubFriends,
    user_id: uuid.UUID,
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    await register(session, event_id, user_id)

    response = await friends_going(client, event_id, headers)

    assert response.json()["items"] == []


async def test_no_friend_goes(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    friends: StubFriends,
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    await register(session, event_id, uuid.uuid4())

    response = await friends_going(client, event_id, headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "size": 20}


async def test_user_without_friends(
    client: httpx2.AsyncClient, session: AsyncSession, events: FakeEvents, private_key: str
) -> None:
    """Заглушка по умолчанию (FRIENDS_STUB не задана): друзей нет ни у кого."""
    event_id = events.add()
    await register(session, event_id, uuid.uuid4())
    headers = {"Authorization": f"Bearer {make_token(private_key, user_id=str(uuid.uuid4()))}"}

    response = await friends_going(client, event_id, headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "size": 20}


async def test_pagination(
    client: httpx2.AsyncClient,
    session: AsyncSession,
    events: FakeEvents,
    friends: StubFriends,
    friend_ids: list[uuid.UUID],
    headers: dict[str, str],
) -> None:
    event_id = events.add()
    for minutes, friend_id in enumerate(friend_ids):
        await register(session, event_id, friend_id, minutes=minutes)

    second = await friends_going(client, event_id, headers, page=2, size=2)

    assert second.json()["total"] == 3
    assert [item["user_id"] for item in second.json()["items"]] == [str(friend_ids[2])]


async def test_unknown_event_is_not_found(
    client: httpx2.AsyncClient, events: FakeEvents, friends: StubFriends, headers: dict[str, str]
) -> None:
    response = await friends_going(client, uuid.uuid4(), headers)

    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "event_not_found",
        "message": "Мероприятие недоступно.",
    }


async def test_requires_token(client: httpx2.AsyncClient, events: FakeEvents) -> None:
    response = await client.get(f"/v1/events/{events.add()}/friends-going")

    assert response.status_code == 401


async def test_invalid_page_size(
    client: httpx2.AsyncClient, events: FakeEvents, friends: StubFriends, headers: dict[str, str]
) -> None:
    response = await friends_going(client, events.add(), headers, size=101)

    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == ["size"]


async def test_stub_friendship_is_mutual() -> None:
    user, friend, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    stub = StubFriends({user: [friend, user]})

    assert await stub.friend_ids(user) == {friend}
    assert await stub.friend_ids(friend) == {user}
    assert await stub.friend_ids(other) == set()


def test_friends_stub_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    user, friend = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setenv("FRIENDS_STUB", json.dumps({str(user): [str(friend)]}))

    settings = Settings(
        database_url="postgresql+asyncpg://user:password@localhost:5432/db",
        rabbitmq_url="amqp://guest:guest@localhost:5672/",
    )

    assert settings.friends_stub == {user: [friend]}
