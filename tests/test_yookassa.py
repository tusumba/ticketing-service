import json
from uuid import uuid4

import httpx
import pytest
from tusumba_common import ApiError

from app.clients.yookassa import YOOKASSA_API, create_payment, get_payment


async def test_create_payment_and_read_status() -> None:
    payment_id = uuid4()
    key = uuid4()
    return_url = "https://tickets.example/return"
    payment_url = "https://pay.example/checkout"
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        payment = {"id": str(payment_id), "test": True}
        if request.method == "POST":
            assert request.url == httpx.URL(f"{YOOKASSA_API}payments")
            assert request.headers["Idempotence-Key"] == str(key)
            assert json.loads(request.content) == {
                "amount": {"value": "12.03", "currency": "RUB"},
                "capture": False,
                "confirmation": {"type": "redirect", "return_url": return_url},
            }
            return httpx.Response(
                200,
                json={
                    **payment,
                    "status": "pending",
                    "confirmation": {"type": "redirect", "confirmation_url": payment_url},
                },
            )
        assert request.url == httpx.URL(f"{YOOKASSA_API}payments/{payment_id}")
        return httpx.Response(200, json={**payment, "status": "waiting_for_capture"})

    async with httpx.AsyncClient(
        base_url=YOOKASSA_API, transport=httpx.MockTransport(respond)
    ) as client:
        created = await create_payment(
            client, amount_kopecks=1203, return_url=return_url, idempotence_key=key
        )
        assert created.id == payment_id
        assert created.status == "pending"
        assert str(created.confirmation.confirmation_url) == payment_url
        assert (await get_payment(client, created.id)).status == "waiting_for_capture"
    assert requests == ["POST", "GET"]


async def test_create_payment_handles_provider_error() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(
        base_url=YOOKASSA_API, transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(ApiError) as raised:
            await create_payment(
                client,
                amount_kopecks=1203,
                return_url="https://tickets.example/return",
                idempotence_key=uuid4(),
            )

    assert (raised.value.status_code, raised.value.code) == (500, "payment_provider_unavailable")
