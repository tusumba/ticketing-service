"""Кто из друзей идёт на мероприятие (#18118)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.events import EventsClient
from app.clients.friends import FriendsSource
from app.models import Registration, Visibility
from app.schemas.participants import FriendGoing, FriendGoingPage


async def list_friends_going(
    session: AsyncSession,
    events: EventsClient,
    friends: FriendsSource,
    *,
    event_id: uuid.UUID,
    user_id: uuid.UUID,
    page: int,
    size: int,
) -> FriendGoingPage:
    """Друзья с записью на мероприятие: «Пойду», «Интересно» или купленный билет, в порядке записи.

    Анонимные записи не показываются даже друзьям, friends_only показываются: смотрит друг.
    Нет мероприятия - 404 event_not_found от events-service.
    """
    await events.get_event(event_id)
    friend_ids = await friends.friend_ids(user_id)
    friend_ids.discard(user_id)
    if not friend_ids:
        return FriendGoingPage(items=[], total=0, page=page, size=size)

    visible = (
        Registration.event_id == event_id,
        Registration.user_id.in_(friend_ids),
        Registration.visibility != Visibility.ANONYMOUS,
    )
    total = await session.scalar(select(func.count()).select_from(Registration).where(*visible))
    rows = await session.scalars(
        select(Registration)
        .where(*visible)
        .order_by(Registration.created_at, Registration.id)
        .offset((page - 1) * size)
        .limit(size)
    )
    return FriendGoingPage(
        items=[
            FriendGoing(user_id=row.user_id, status=row.status, source=row.source) for row in rows
        ],
        total=total or 0,
        page=page,
        size=size,
    )
