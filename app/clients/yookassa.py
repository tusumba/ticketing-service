from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, StrictBool, ValidationError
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


def _invalid_notification() -> ApiError:
    return ApiError(400, "invalid_signature", "Уведомление ЮKassa не прошло проверку.")


async def verify_notification(client: httpx.AsyncClient, body: bytes) -> TestPayment:
    try:
        notification = _Notification.model_validate_json(body)
    except ValidationError:
        raise _invalid_notification() from None
    payment_id = notification.object.id
    try:
        response = await client.get(f"payments/{payment_id}")
        if response.status_code == 404:
            raise _invalid_notification()
        response.raise_for_status()
        payment = TestPayment.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError):
        raise ApiError(
            500, "payment_provider_unavailable", "Не удалось сверить платёж с ЮKassa."
        ) from None
    if payment.id != payment_id or not payment.test:
        raise _invalid_notification()
    # Старое уведомление допустимо: журнал фиксирует текущий статус из API ЮKassa.
    return payment
