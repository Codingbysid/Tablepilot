from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.gemini_assistant import run_guest_assistant, run_staff_assistant
from app.api.v1.auth import require_staff_actor
from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.services.tx import Actor

router = APIRouter(tags=["assistant"])
_assistant_rl = rate_limit_dependency(
    "assistant", lambda: get_settings().RATE_LIMIT_ASSISTANT_PER_MINUTE
)


class AssistantMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


@router.post("/public/{slug}/assistant", dependencies=[Depends(_assistant_rl)])
async def guest_assistant_endpoint(
    slug: str,
    body: AssistantMessageRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_guest_assistant(db, slug=slug, message=body.message.strip())


@router.post("/outlets/{outlet_id}/assistant", dependencies=[Depends(_assistant_rl)])
async def staff_assistant_endpoint(
    outlet_id: UUID,
    body: AssistantMessageRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await run_staff_assistant(
        db,
        outlet_id=outlet_id,
        actor=actor,
        message=body.message.strip(),
    )
