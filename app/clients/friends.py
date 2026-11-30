"""Друзья пользователя для «кто из друзей идёт» (#18118).

Источник друзей - identity-service, GET /internal/users/{id}/friends (openapi-internal Identity).
Эндпоинт там появится в Спринте 3, до этого сервис работает на заглушке StubFriends.
Клиент Identity в Спринте 3 реализует тот же протокол FriendsSource, остальной код не меняется.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Annotated, Protocol

from fastapi import Depends, Request


class FriendsSource(Protocol):
    async def friend_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """id друзей пользователя. Нет друзей - пустое множество."""
        ...


class StubFriends:
    """Друзья из настройки FRIENDS_STUB: {"<user_id>": ["<friend_id>", ...]}.

    Дружба взаимная, как в Identity: достаточно указать пару в одну сторону.
    Пользователь, которого нет в настройке, без друзей.
    """

    def __init__(self, friends: Mapping[uuid.UUID, Sequence[uuid.UUID]]) -> None:
        self._friends: dict[uuid.UUID, set[uuid.UUID]] = {}
        for user_id, friend_ids in friends.items():
            for friend_id in friend_ids:
                if friend_id != user_id:
                    self._friends.setdefault(user_id, set()).add(friend_id)
                    self._friends.setdefault(friend_id, set()).add(user_id)

    async def friend_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        return set(self._friends.get(user_id, ()))


def get_friends(request: Request) -> FriendsSource:
    friends: FriendsSource = request.app.state.friends
    return friends


Friends = Annotated[FriendsSource, Depends(get_friends)]
