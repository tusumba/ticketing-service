from fastapi import APIRouter

from app.api.v1 import friends_going, participants, registrations

router = APIRouter(prefix="/v1")
router.include_router(registrations.router)
router.include_router(participants.router)
router.include_router(friends_going.router)
