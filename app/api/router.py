from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.carbon import router as carbon_router
from app.api.v1.chat import router as chat_router
from app.api.v1.environmental_activities import router as environmental_activities_router
from app.api.v1.households import router as households_router
from app.api.v1.sustainability import router as sustainability_router


router = APIRouter()
router.include_router(auth_router)
router.include_router(carbon_router)
router.include_router(environmental_activities_router)
router.include_router(chat_router)
router.include_router(households_router)
router.include_router(sustainability_router)
