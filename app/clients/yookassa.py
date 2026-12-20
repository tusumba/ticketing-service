from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, HttpUrl, StrictBool, ValidationError
from tusumba_common import ApiError

YOOKASSA_API = "https://api.yookassa.ru/v3/"


class _PaymentReference(BaseModel):
    id: UUID


class _Notification(BaseModel):
    type: Literal["notification"]
    event: Literal["payment.waiting_for_capture", "payment.succeeded", "payment.canceled"]
    object: _PaymentReference


class TestPayment(BaseModel):
    id: UUID
    status: Literal["pending", "waiting_for_capture", "succeeded", "canceled"]
    test: StrictBool


class _RedirectConfirmation(BaseModel):
    type: Literal["redirect"]
    confirmation_url: HttpUrl


class CreatedTestPayment(TestPayment):
    confirmation: _RedirectConfirmation


class InvalidTestPaymentError(Exception):
    """The requested payment is absent or is not a matching test payment."""


def _provider_error() -> ApiError:
    return ApiError(500, "payment_provider_unavailable", "Не удалось сверить платёж с ЮKassa.")


def _parse_payment[Payment: TestPayment](response: httpx.Response, model: type[Payment]) -> Payment:
    response.raise_for_status()
    return model.model_validate_json(response.content)


async def create_payment(
    client: httpx.AsyncClient,
    *,
    amount_kopecks: int,
    return_url: str,
    idempotence_key: UUID,
) -> CreatedTestPayment:
    """Use the same idempotence key when retrying the same payment."""
    if amount_kopecks <= 0:
        raise ValueError("Payment amount must be positive")
    rubles, kopecks = divmod(amount_kopecks, 100)
    try:
        response = await client.post(
            "payments",
            headers={"Idempotence-Key": str(idempotence_key)},
            json={
                "amount": {"value": f"{rubles}.{kopecks:02d}", "currency": "RUB"},
                "capture": False,
                "confirmation": {"type": "redirect", "return_url": return_url},
            },
        )
        payment = _parse_payment(response, CreatedTestPayment)
    except (httpx.HTTPError, ValidationError):
        raise _creation_error() from None
    if not payment.test:
        raise _creation_error()
    return payment


def _creation_error() -> ApiError:
    return ApiError(500, "payment_provider_unavailable", "Не удалось создать платёж в ЮKassa.")


async def get_payment(client: httpx.AsyncClient, payment_id: UUID) -> TestPayment:
    try:
        response = await client.get(f"payments/{payment_id}")
        if response.status_code == 404:
            raise InvalidTestPaymentError
        payment = _parse_payment(response, TestPayment)
    except (httpx.HTTPError, ValidationError):
        raise _provider_error() from None
    if payment.id != payment_id or not payment.test:
        raise InvalidTestPaymentError
    return payment


def _invalid_notification() -> ApiError:
    return ApiError(400, "invalid_signature", "Уведомление ЮKassa не прошло проверку.")


def notification_payment_id(body: bytes) -> UUID:
    try:
        return _Notification.model_validate_json(body).object.id
    except ValidationError:
        raise _invalid_notification() from None


async def verify_notification(client: httpx.AsyncClient, body: bytes) -> TestPayment:
    try:
        # Старое уведомление допустимо: журнал фиксирует текущий статус из API ЮKassa.
        return await get_payment(client, notification_payment_id(body))
    except InvalidTestPaymentError:
        raise _invalid_notification() from None
