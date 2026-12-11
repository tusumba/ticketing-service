import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response

from app.api.deps import CurrentUserId
from app.clients.events import Events
from app.clients.payments import Provider
from app.db import Session
from app.schemas.purchases import Purchase, PurchaseRequest
from app.services import purchases

router = APIRouter(tags=["sales"])


@router.post(
    "/events/{id}/purchases",
    operation_id="createPurchase",
    status_code=201,
    response_model_exclude_none=True,
)
async def create_purchase(
    id: uuid.UUID,
    data: PurchaseRequest,
    idempotency_key: Annotated[uuid.UUID, Header()],
    user_id: CurrentUserId,
    events: Events,
    provider: Provider,
    session: Session,
    request: Request,
    response: Response,
) -> Purchase:
    purchase_id, created = await purchases.reserve(
        session,
        events,
        id,
        user_id,
        idempotency_key,
        data.quantity,
        request.app.state.settings.reservation_ttl_minutes,
    )
    await purchases.create_checkout(session, purchase_id, provider)
    response.status_code = 201 if created else 200
    return await purchases.get_purchase(session, purchase_id, user_id)


@router.get("/purchases/{id}", operation_id="getPurchase", response_model_exclude_none=True)
async def get_purchase(id: uuid.UUID, user_id: CurrentUserId, session: Session) -> Purchase:
    return await purchases.get_purchase(session, id, user_id)
