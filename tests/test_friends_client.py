import uuid

import httpx
import pytest
from tusumba_common import ApiError, InternalClient

from app.clients.friends import FriendsClient


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(404),
        httpx.Response(500),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"items": None}),
        httpx.Response(200, json={"items": [{"id": "invalid", "nickname": "friend"}]}),
        httpx.Response(200, json={"items": [{"id": str(uuid.uuid4())}]}),
    ],
)
async def test_rejects_invalid_identity_answers(response: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda request: response)
    async with InternalClient(base_url="http://identity", transport=transport) as http:
        with pytest.raises(ApiError) as raised:
            await FriendsClient("http://identity", client=http).friend_ids(uuid.uuid4())

    assert (raised.value.status_code, raised.value.code) == (503, "service_unavailable")


async def test_identity_timeout_returns_service_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    transport = httpx.MockTransport(handler)
    async with InternalClient(base_url="http://identity", transport=transport) as http:
        with pytest.raises(ApiError) as raised:
            await FriendsClient("http://identity", client=http).friend_ids(uuid.uuid4())

    assert (raised.value.status_code, raised.value.code) == (503, "service_unavailable")
