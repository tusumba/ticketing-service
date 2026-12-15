import uuid
from typing import Annotated

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, HttpUrl, ValidationError

from app.settings import Settings


class ProviderError(Exception):
    pass


class Confirmation(BaseModel):
    confirmation_url: HttpUrl


class CreatedPayment(BaseModel):
    id: str
    confirmation: Confirmation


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
                    "https://api.yookassa.ru/v3/payments",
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


def get_payment_provider(request: Request) -> PaymentProvider:
    return PaymentProvider(request.app.state.settings)


Provider = Annotated[PaymentProvider, Depends(get_payment_provider)]
