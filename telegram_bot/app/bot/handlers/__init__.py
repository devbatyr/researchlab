from aiogram import Router

from .base import router as base_router
from .config import router as config_router
from .documents import router as documents_router
from .research import router as research_router


def get_main_router() -> Router:
    main_router = Router()
    main_router.include_router(base_router)
    main_router.include_router(config_router)
    main_router.include_router(documents_router)
    main_router.include_router(research_router)
    return main_router
