from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.payment_webhooks import get_yookassa_client
from app.clients.yookassa import YOOKASSA_API
from app.db import get_session
from app.main import create_app
from app.settings import Settings


@pytest.mark.parametrize(
    ("provider_code", "test_payment", "expected_code"),
    [(200, True, 200), (200, False, 400), (404, True, 400), (503, True, 500)],
)
async def test_payment_webhook_checks_test_shop(
    provider_code: int, test_payment: bool, expected_code: int, session: AsyncSession
) -> None:
    payment_id = str(uuid4())
    app = create_app(
        Settings(
            database_url="postgresql+asyncpg://db.test/ticketing",
            rabbitmq_url="amqp://rabbitmq.test",
        )
    )

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == httpx.URL(f"{YOOKASSA_API}payments/{payment_id}")
        return httpx.Response(
            provider_code, json={"id": payment_id, "test": test_payment, "status": "succeeded"}
        )

    async def provider() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(
            base_url=YOOKASSA_API, transport=httpx.MockTransport(respond)
        ) as client:
            yield client

    async def test_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = test_session
    app.dependency_overrides[get_yookassa_client] = provider
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://ticketing.test"
    ) as client:
        notification = {
            "type": "notification",
            "event": "payment.waiting_for_capture",
            "object": {"id": payment_id, "status": "pending"},
        }
        response = await client.post("/webhooks/payments", json=notification)
        assert response.status_code == expected_code
        if expected_code == 200:
            assert response.content == b""
            duplicate = await client.post("/webhooks/payments", json=notification)
            assert duplicate.status_code == 200
        invalid = await client.post("/webhooks/payments", json={"object": {"id": "invalid"}})
        assert invalid.status_code == 400
