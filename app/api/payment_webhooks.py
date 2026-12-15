import logging
from collections.abc import AsyncIterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request, Response
from tusumba_common import ApiError

from app.clients.yookassa import YOOKASSA_API, verify_notification
from app.settings import Settings

router = APIRouter(tags=["sales"])
logger = logging.getLogger(__name__)


async def get_yookassa_client(request: Request) -> AsyncIterator[httpx.AsyncClient]:
    settings: Settings = request.app.state.settings
    key = settings.yookassa_test_secret_key.get_secret_value()
    if not settings.yookassa_test_shop_id or not key:
        raise ApiError(500, "payment_provider_unavailable", "Тестовый магазин ЮKassa не настроен.")
    async with httpx.AsyncClient(
        base_url=YOOKASSA_API, auth=(settings.yookassa_test_shop_id, key), timeout=5
    ) as client:
        yield client


@router.post("/webhooks/payments", response_class=Response)
async def payment_webhook(
    request: Request,
    client: Annotated[httpx.AsyncClient, Depends(get_yookassa_client)],
) -> Response:
    payment = await verify_notification(client, await request.body())
    logger.info(
        "Принят тестовый вебхук ЮKassa: payment_id=%s status=%s", payment.id, payment.status
    )
    return Response()
