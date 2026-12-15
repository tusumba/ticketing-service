import uuid
from typing import Annotated, Literal

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, HttpUrl, ValidationError

from app.clients.yookassa import YOOKASSA_API
from app.settings import Settings


class ProviderError(Exception):
    pass


class Confirmation(BaseModel):
    confirmation_url: HttpUrl


class CreatedPayment(BaseModel):
    id: str
    confirmation: Confirmation


class ProviderPayment(BaseModel):
    id: uuid.UUID
    status: Literal["pending", "waiting_for_capture", "succeeded", "canceled"]


class PaymentProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def create(
        self, payment_id: uuid.UUID, purchase_id: uuid.UUID, amount: int
    ) -> CreatedPayment:
        config = self.settings
        if not (config.payment_shop_id and config.payment_secret_key and config.payment_return_url):
            raise ProviderError("Payment provider is not configured")
        try:
            async with httpx.AsyncClient(
                auth=(config.payment_shop_id, config.payment_secret_key.get_secret_value())
            ) as client:
                response = await client.post(
                    f"{YOOKASSA_API}payments",
                    headers={"Idempotence-Key": str(payment_id)},
                    json={
                        "amount": {
                            "value": f"{amount // 100}.{amount % 100:02d}",
                            "currency": "RUB",
                        },
                        "capture": False,
                        "confirmation": {
                            "type": "redirect",
                            "return_url": config.payment_return_url.replace(
                                "{purchase_id}", str(purchase_id)
                            ),
                        },
                        "metadata": {"purchase_id": str(purchase_id)},
                    },
                )
                response.raise_for_status()
                return CreatedPayment.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError) as exc:
            raise ProviderError("Payment creation failed") from exc


    async def get_payment(self, provider_id: str) -> ProviderPayment:
        return await self._payment_request("GET", f"payments/{provider_id}", provider_id)

    async def capture(self, provider_id: str, payment_id: uuid.UUID) -> ProviderPayment:
        return await self._change_payment(provider_id, payment_id, "capture")

    async def cancel(self, provider_id: str, payment_id: uuid.UUID) -> ProviderPayment:
        return await self._change_payment(provider_id, payment_id, "cancel")

    async def _change_payment(
        self, provider_id: str, payment_id: uuid.UUID, action: Literal["capture", "cancel"]
    ) -> ProviderPayment:
        return await self._payment_request(
            "POST", f"payments/{provider_id}/{action}", provider_id, f"{payment_id}-{action}"
        )

    async def _payment_request(
        self, method: str, path: str, provider_id: str, key: str | None = None
    ) -> ProviderPayment:
        config = self.settings
        if not config.payment_shop_id or not config.payment_secret_key:
            raise ProviderError("Payment provider is not configured")
        try:
            async with httpx.AsyncClient(
                base_url=YOOKASSA_API,
                auth=(config.payment_shop_id, config.payment_secret_key.get_secret_value()),
                timeout=5,
            ) as client:
                response = await client.request(
                    method, path, headers={"Idempotence-Key": key} if key else None
                )
                response.raise_for_status()
                result = ProviderPayment.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError) as exc:
            raise ProviderError("Could not reconcile payment") from exc
        if str(result.id) != provider_id:
            raise ProviderError("Unexpected payment ID")
        return result


def get_payment_provider(request: Request) -> PaymentProvider:
    return PaymentProvider(request.app.state.settings)


Provider = Annotated[PaymentProvider, Depends(get_payment_provider)]
