"""Кто из друзей идёт: GET /v1/events/{id}/friends-going."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import CurrentUserId
from app.clients.events import Events
from app.clients.friends import Friends
from app.db import Session
from app.schemas.participants import FriendGoingPage
from app.services import friends_going

router = APIRouter(tags=["participants"])


@router.get(
    "/events/{id}/friends-going",
    operation_id="listFriendsGoing",
    summary="Кто из друзей идёт на мероприятие",
)
async def list_friends_going(
    user_id: CurrentUserId,
    event_id: Annotated[uuid.UUID, Path(alias="id", description="Идентификатор мероприятия")],
    session: Session,
    events: Events,
    friends: Friends,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> FriendGoingPage:
    """Если никто из друзей не идёт, ответ 200 с пустым items."""
    return await friends_going.list_friends_going(
        session, events, friends, event_id=event_id, user_id=user_id, page=page, size=size
    )
