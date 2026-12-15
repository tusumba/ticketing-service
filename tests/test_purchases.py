import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import date
from unittest.mock import AsyncMock

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.payments import (
    CreatedPayment,
    PaymentProvider,
    ProviderError,
    get_payment_provider,
)
from app.db import create_engine, create_sessionmaker, get_session
from app.settings import Settings
from tests.conftest import Sale
from tests.test_registrations import auth
from tests.test_ticket_settings import settings


class FakeProvider:
    calls = 0
    fail = False

    async def create(
        self, payment_id: uuid.UUID, purchase_id: uuid.UUID, amount: int
    ) -> CreatedPayment:
        self.calls += 1
        if self.fail:
            raise ProviderError()
        return CreatedPayment.model_validate(
            {
                "id": str(payment_id),
                "confirmation": {"confirmation_url": f"https://checkout.example/{purchase_id}"},
            }
        )


@pytest.fixture
def provider(app: FastAPI) -> FakeProvider:
    fake = FakeProvider()
    app.dependency_overrides[get_payment_provider] = lambda: fake
    return fake


async def test_reserve_read_and_replay(
    client: httpx2.AsyncClient, sale: Sale, private_key: str, provider: FakeProvider
) -> None:
    events, _, event, owner = sale
    events.events[event].date = date.max
    base = f"/v1/events/{event}"
    buyer = auth(private_key, uuid.uuid4())
    headers = {**buyer, "Idempotency-Key": str(uuid.uuid4())}
    admin = auth(private_key, owner)
    await client.put(base + "/ticket-settings", headers=admin, json=settings(3, 50000))
    response = await client.post(base + "/purchases", headers=headers, json={"quantity": 2})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["total"] == {"amount": 100000, "currency": "RUB"}
    assert body["confirmation_url"].endswith(body["id"])
    url = "/v1/purchases/" + body["id"]
    assert (await client.get(url, headers=buyer)).json() == body
    assert (await client.get(url, headers=admin)).status_code == 404
    assert (await client.get(url)).status_code == 401
    retry = {**buyer, "Idempotency-Key": str(uuid.uuid4())}
    rejected = await client.post(base + "/purchases", headers=retry, json={"quantity": 2})
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "tickets_sold_out"
    assert (await client.get(base + "/ticket-settings", headers=buyer)).json()["available"] == 1
    await client.put(base + "/ticket-settings", headers=admin, json=settings(3, 90000, False))
    replay = await client.post(base + "/purchases", headers=headers, json={"quantity": 2})
    assert replay.status_code == 200
    assert replay.json() == body
    changed = await client.post(base + "/purchases", headers=headers, json={"quantity": 1})
    assert changed.json()["error"]["code"] == "idempotency_key_reused"
    assert provider.calls == 1


async def test_purchase_restrictions_and_failed_checkout(
    client: httpx2.AsyncClient, sale: Sale, private_key: str, provider: FakeProvider
) -> None:
    events, _, event, owner = sale
    events.events[event].date = date.max
    base = f"/v1/events/{event}"
    headers = {**auth(private_key, owner), "Idempotency-Key": str(uuid.uuid4())}
    url = base + "/purchases"
    assert (await client.post(url, json={"quantity": 1})).status_code == 401
    assert (await client.post(url, headers=headers, json={"quantity": 11})).status_code == 422
    body = {"quantity": 1}
    closed = await client.post(url, headers=headers, json=body)
    assert closed.json()["error"]["code"] == "sales_closed"
    events.events[event].is_free = True
    assert (await client.post(url, headers=headers, json=body)).json()["error"][
        "code"
    ] == "event_is_free"
    events.events[event].is_free = False
    await client.put(base + "/ticket-settings", headers=headers, json=settings(1, 100))
    provider.fail = True
    failed = await client.post(url, headers=headers, json=body)
    assert failed.status_code == 502
    replay = await client.post(url, headers=headers, json=body)
    assert replay.status_code == 200
    assert replay.json()["status"] == "failed"
    assert "confirmation_url" not in replay.json()
    assert (await client.get(base + "/ticket-settings", headers=headers)).json()["available"] == 1


async def test_competing_buyers_and_concurrent_retry(
    app: FastAPI, client: httpx2.AsyncClient, sale: Sale, private_key: str, provider: FakeProvider
) -> None:
    events, _, event, owner = sale
    events.events[event].date = date.max
    engine = create_engine(app.state.settings)
    sessions = create_sessionmaker(engine)

    async def independent_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = independent_session
    try:
        base = f"/v1/events/{event}"
        admin = auth(private_key, owner)
        await client.put(base + "/ticket-settings", headers=admin, json=settings(2, 150))

        async def buy(headers: dict[str, str]) -> httpx2.Response:
            return await client.post(base + "/purchases", headers=headers, json={"quantity": 1})

        headers = {**admin, "Idempotency-Key": str(uuid.uuid4())}
        replies = await asyncio.gather(buy(headers), buy(headers))
        assert sorted(r.status_code for r in replies) == [200, 201]
        assert replies[0].json() == replies[1].json()
        competing = await asyncio.gather(
            *(
                buy({**auth(private_key, uuid.uuid4()), "Idempotency-Key": str(uuid.uuid4())})
                for _ in range(2)
            )
        )
        assert sorted(r.status_code for r in competing) == [201, 409]
        assert provider.calls == 2
    finally:
        await engine.dispose()


async def test_provider_redirect_request(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAYMENT_SHOP_ID", "test-shop")
    monkeypatch.setenv("PAYMENT_SECRET_KEY", "test-only")
    monkeypatch.setenv("PAYMENT_RETURN_URL", "https://app.example/orders/{purchase_id}")
    config = Settings(database_url=settings.database_url, rabbitmq_url=settings.rabbitmq_url)
    payment_id, purchase_id = uuid.uuid4(), uuid.uuid4()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.yookassa.ru"),
        json={
            "id": str(payment_id),
            "confirmation": {"confirmation_url": "https://checkout.example/pay"},
        },
    )
    post = AsyncMock(return_value=response)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    checkout = await PaymentProvider(config).create(payment_id, purchase_id, 12345)
    assert checkout.id == str(payment_id)
    args = post.await_args
    assert args is not None
    assert args.kwargs["headers"]["Idempotence-Key"] == str(payment_id)
    payload = args.kwargs["json"]
    assert payload["capture"] is False
    assert payload["amount"] == {"value": "123.45", "currency": "RUB"}
    assert payload["confirmation"]["return_url"].endswith(str(purchase_id))
