"""Admin-only endpoints. Everyone else gets 404, as for /health/details."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.health import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.services import evaluation

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/metrics", response_model=evaluation.EvaluationMetrics)
async def metrics(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> evaluation.EvaluationMetrics:
    return await evaluation.compute(db, settings)
