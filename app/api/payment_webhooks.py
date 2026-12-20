import logging
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from tusumba_common import ApiError

from app.clients.payments import Provider, ProviderError
from app.clients.yookassa import YOOKASSA_API, notification_payment_id, verify_notification
from app.db import Session
from app.models.purchases import Payment, Reservation
from app.services.payment_fulfillment import reconcile_payment
from app.settings import Settings

router = APIRouter(tags=["sales"])
logger = logging.getLogger(__name__)


async def get_yookassa_client(request: Request) -> AsyncIterator[httpx.AsyncClient | None]:
    settings: Settings = request.app.state.settings
    key = settings.yookassa_test_secret_key.get_secret_value()
    if not settings.yookassa_test_shop_id or not key:
        yield None
        return
    async with httpx.AsyncClient(
        base_url=YOOKASSA_API, auth=(settings.yookassa_test_shop_id, key), timeout=5
    ) as client:
        yield client


@router.post("/webhooks/payments", response_class=Response)
async def payment_webhook(
    request: Request,
    session: Session,
    provider: Provider,
    client: Annotated[httpx.AsyncClient | None, Depends(get_yookassa_client)],
) -> Response:
    body = await request.body()
    provider_id = str(notification_payment_id(body))
    row = (
        await session.execute(
            select(Reservation, Payment)
            .join(Payment)
            .where(Payment.provider == "yookassa", Payment.provider_payment_id == provider_id)
            .with_for_update()
        )
    ).one_or_none()
    if row is not None:
        try:
            await reconcile_payment(session, row[0], row[1], provider)
        except ProviderError:
            raise ApiError(
                500, "payment_provider_unavailable", "Не удалось сверить платёж с ЮKassa."
            ) from None
        await session.commit()
        return Response()

    if client is None:
        raise ApiError(500, "payment_provider_unavailable", "Тестовый магазин ЮKassa не настроен.")
    payment = await verify_notification(client, body)
    logger.info(
        "Принят тестовый вебхук ЮKassa: payment_id=%s status=%s", payment.id, payment.status
    )
    return Response()
