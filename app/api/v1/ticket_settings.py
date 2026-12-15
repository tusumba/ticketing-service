import uuid

from fastapi import APIRouter
from tusumba_common import ApiError

from app.api.deps import CurrentUserId
from app.clients.events import Events
from app.clients.permissions import Permissions
from app.db import Session
from app.schemas.ticket_settings import TicketSettings, TicketSettingsRequest
from app.services import ticket_settings

router = APIRouter(prefix="/events/{id}/ticket-settings", tags=["sales"])


@router.get("", operation_id="getTicketSettings")
async def get_settings(
    id: uuid.UUID, user_id: CurrentUserId, events: Events, session: Session
) -> TicketSettings:
    await events.get_event(id)
    return await ticket_settings.get_settings(session, id)


@router.put("", operation_id="updateTicketSettings")
async def update_settings(
    id: uuid.UUID,
    data: TicketSettingsRequest,
    user_id: CurrentUserId,
    permissions: Permissions,
    events: Events,
    session: Session,
) -> TicketSettings:
    if not (await permissions.event_permissions(id, user_id)).has_role("owner", "admin"):
        raise ApiError(403, "forbidden", "У вас нет прав на настройку билетов.")
    if (await events.get_event(id)).is_free:
        raise ApiError(409, "event_is_free", "Мероприятие бесплатное.")
    return await ticket_settings.save_settings(session, id, data)
