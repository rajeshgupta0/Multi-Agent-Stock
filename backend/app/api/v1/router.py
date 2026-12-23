from fastapi import APIRouter

from app.api.v1 import (
    admin,
    agents,
    auth,
    health,
    reports,
    research,
    securities,
    user_data,
    workspace,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(admin.router)
api_router.include_router(auth.router)
api_router.include_router(securities.router)
api_router.include_router(research.router)
api_router.include_router(reports.router)
api_router.include_router(workspace.router)
api_router.include_router(user_data.router)
api_router.include_router(agents.router)
