"""Подтверждённые друзья пользователя из GET /internal/users/{id}/friends в Identity."""

import logging
import uuid
from typing import Annotated, Protocol

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ValidationError
from tusumba_common import ApiError, InternalClient

logger = logging.getLogger(__name__)

UNAVAILABLE = ("service_unavailable", "Сервис временно недоступен. Попробуйте позже.")


class FriendsSource(Protocol):
    async def friend_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """id друзей пользователя. Нет друзей - пустое множество."""
        ...


class _PublicUser(BaseModel):
    id: uuid.UUID
    nickname: str


class _FriendList(BaseModel):
    items: list[_PublicUser]


class FriendsClient:
    def __init__(self, base_url: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._http = client or InternalClient(base_url=base_url)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def friend_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        path = f"/internal/users/{user_id}/friends"
        try:
            response = await self._http.get(path)
        except httpx.HTTPError:
            logger.warning("identity-service не ответил на %s", path, exc_info=True)
            raise ApiError(503, *UNAVAILABLE) from None
        if response.status_code != 200:
            logger.error("identity-service ответил %s на %s", response.status_code, path)
            raise ApiError(503, *UNAVAILABLE)
        try:
            friends = _FriendList.model_validate_json(response.content)
        except ValidationError:
            logger.error("identity-service вернул неожиданный ответ на %s", path)
            raise ApiError(503, *UNAVAILABLE) from None
        return {friend.id for friend in friends.items}


def get_friends(request: Request) -> FriendsSource:
    friends: FriendsSource = request.app.state.friends
    return friends


Friends = Annotated[FriendsSource, Depends(get_friends)]
