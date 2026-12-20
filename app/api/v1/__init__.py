from fastapi import APIRouter

from app.api.v1 import (
    friends_going,
    participants,
    purchases,
    registrations,
    sales_stats,
    ticket_settings,
    tickets,
)

router = APIRouter(prefix="/v1")
router.include_router(registrations.router)
router.include_router(participants.router)
router.include_router(friends_going.router)
router.include_router(ticket_settings.router)
router.include_router(purchases.router)
router.include_router(sales_stats.router)
router.include_router(tickets.router)
