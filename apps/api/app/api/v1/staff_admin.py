from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db, set_tenant_context
from app.adapters.gemini_probe import probe_gemini_connection
from app.adapters.sse import notify_staff_revocation
from app.api.v1.auth import _set_cookie, require_staff_actor
from app.core.clock import effective_now_utc
from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.core.security import STAFF_COOKIE_NAME, sign_session
from app.services.booking_service import verify_staff_membership
from app.services.integrity_service import integrity_repair_preview, operational_integrity_report
from app.services.onboarding_service import (
    activate_outlet,
    get_onboarding,
    save_onboarding_step,
    start_onboarding,
)
from app.services.queue_fairness import apply_priority_override
from app.services.staff_auth_service import (
    PERMISSION_MATRIX,
    accept_invitation,
    change_staff_role,
    deactivate_staff,
    invite_staff,
    list_staff,
)
from app.services.tx import Actor, load_outlet_snapshot

router = APIRouter(tags=["staff-admin"])
_auth_rl = rate_limit_dependency("auth", lambda: get_settings().RATE_LIMIT_AUTH_PER_MINUTE)


class InviteRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    display_name: str = Field(..., min_length=1, max_length=120)
    role: str
    section_scope: str | None = None


class AcceptInviteRequest(BaseModel):
    token: str
    user_id: str = Field(..., min_length=2, max_length=80)
    password: str = Field(..., min_length=8, max_length=128)


class RoleChangeRequest(BaseModel):
    user_id: str
    role: str
    section_scope: str | None = None


class OnboardingStartRequest(BaseModel):
    restaurant_name: str
    outlet_name: str
    address: str = ""
    timezone: str = "Asia/Kolkata"
    owner_user_id: str
    owner_display_name: str
    password: str = Field(..., min_length=8)


class OnboardingStepRequest(BaseModel):
    step: int
    data: dict[str, Any] = Field(default_factory=dict)


@router.get("/staff/permission-matrix")
async def permission_matrix() -> dict[str, Any]:
    return {"roles": PERMISSION_MATRIX}


@router.get("/outlets/{outlet_id}/staff")
async def get_staff(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        return await list_staff(db, outlet_id=outlet_id, actor=actor)


@router.post("/outlets/{outlet_id}/staff/invitations")
async def create_invitation(
    outlet_id: UUID,
    body: InviteRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        return await invite_staff(
            db,
            outlet_id=outlet_id,
            actor=actor,
            email=body.email,
            display_name=body.display_name,
            role=body.role,
            section_scope=body.section_scope,
        )


@router.post("/auth/invitations/accept", dependencies=[Depends(_auth_rl)])
async def accept_staff_invitation(
    body: AcceptInviteRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        return await accept_invitation(
            db, token=body.token, user_id=body.user_id, password=body.password
        )


@router.post("/outlets/{outlet_id}/staff/deactivate")
async def deactivate_member(
    outlet_id: UUID,
    body: dict[str, str],
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target_uid = str(body.get("user_id") or "")
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        result = await deactivate_staff(
            db, outlet_id=outlet_id, actor=actor, user_id=target_uid
        )
    await notify_staff_revocation(outlet_id, target_uid)
    return result


@router.post("/outlets/{outlet_id}/staff/role")
async def update_member_role(
    outlet_id: UUID,
    body: RoleChangeRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        result = await change_staff_role(
            db,
            outlet_id=outlet_id,
            actor=actor,
            user_id=body.user_id,
            role=body.role,
            section_scope=body.section_scope,
        )
    await notify_staff_revocation(outlet_id, body.user_id)
    return result


@router.post("/onboarding/start", dependencies=[Depends(_auth_rl)])
async def onboarding_start(
    body: OnboardingStartRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        result = await start_onboarding(
            db,
            restaurant_name=body.restaurant_name,
            outlet_name=body.outlet_name,
            address=body.address,
            timezone=body.timezone,
            owner_user_id=body.owner_user_id,
            owner_display_name=body.owner_display_name,
            password=body.password,
        )
    payload = {
        "kind": "staff",
        "user_id": body.owner_user_id,
        "display_name": body.owner_display_name,
        "role": "owner",
        "outlet_id": str(result["outlet_id"]),
        "outlet_code": str(result["outlet_code"]),
        "outlet_slug": str(result["slug"]),
        "section_scope": None,
        "session_version": 1,
    }
    signed = sign_session(payload)
    _set_cookie(response, STAFF_COOKIE_NAME, signed)
    result["session_token"] = f"staff.{signed}"
    return result


@router.get("/outlets/{outlet_id}/onboarding")
async def onboarding_get(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        return await get_onboarding(db, outlet_id=outlet_id, actor=actor)


@router.post("/outlets/{outlet_id}/onboarding/step")
async def onboarding_step(
    outlet_id: UUID,
    body: OnboardingStepRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        return await save_onboarding_step(
            db, outlet_id=outlet_id, actor=actor, step=body.step, data=body.data
        )


@router.get("/outlets/{outlet_id}/integrity-report")
async def integrity_report(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="manager")
        return await operational_integrity_report(db, outlet_id)


@router.get("/outlets/{outlet_id}/integrity-repair")
async def integrity_repair(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="manager")
        return await integrity_repair_preview(db, outlet_id)


@router.get("/outlets/{outlet_id}/integrations/health")
async def integration_health(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        await verify_staff_membership(db, actor, outlet_id, min_role="manager")
        pending = int(
            await db.scalar(
                text(
                    """
                    SELECT COUNT(*) FROM external_commitments
                    WHERE outlet_id = :oid AND status = 'NEEDS_REVIEW'
                    """
                ),
                {"oid": outlet_id},
            )
            or 0
        )

    def _state(configured: bool, simulated: bool, live_verified: bool = False) -> str:
        if simulated:
            return "SIMULATED"
        if not configured:
            return "CONFIGURATION_REQUIRED"
        if not live_verified:
            return "DEGRADED"
        return "CONNECTED"

    whatsapp_live = settings.WHATSAPP_MODE.lower() == "live" and bool(settings.WHATSAPP_ACCESS_TOKEN)
    gemini_probe = await probe_gemini_connection()
    return {
        "outlet_id": str(outlet_id),
        "pending_reconciliation": pending,
        "integrations": [
            {
                "name": "WhatsApp",
                "state": _state(whatsapp_live, settings.WHATSAPP_MODE.lower() != "live"),
                "mode": settings.WHATSAPP_MODE,
            },
            {
                "name": "Gemini",
                "state": gemini_probe["state"],
                "mode": gemini_probe["mode"],
            },
            {
                "name": "Swiggy Dineout",
                "state": "SIMULATED" if settings.PROVIDER_MODE == "fake" else "CONFIGURATION_REQUIRED",
                "mode": settings.PROVIDER_MODE,
            },
            {
                "name": "Zomato",
                "state": "SIMULATED" if settings.PROVIDER_MODE == "fake" else "CONFIGURATION_REQUIRED",
                "mode": settings.PROVIDER_MODE,
            },
            {
                "name": "District",
                "state": "SIMULATED" if settings.PROVIDER_MODE == "fake" else "CONFIGURATION_REQUIRED",
                "mode": settings.PROVIDER_MODE,
            },
        ],
        "note": "Simulated integrations are never reported as connected. Gemini is CONNECTED only after a live probe succeeds.",
    }


class PriorityOverrideRequest(BaseModel):
    queue_entry_id: UUID
    reason: str = Field(..., min_length=8, max_length=400)
    table_id: UUID | None = None


@router.post("/outlets/{outlet_id}/queue/priority-override")
async def queue_priority_override(
    outlet_id: UUID,
    body: PriorityOverrideRequest,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        clock = await db.scalar(
            text("SELECT demo_clock_utc FROM outlet_state WHERE outlet_id = :oid"),
            {"oid": outlet_id},
        )
        now = effective_now_utc(clock)
        snapshot = await load_outlet_snapshot(db, outlet_id, now_utc=now)
        return await apply_priority_override(
            db,
            outlet_id=outlet_id,
            actor=actor,
            queue_entry_id=body.queue_entry_id,
            reason=body.reason,
            table_id=body.table_id,
            now=now,
            snapshot=snapshot,
        )


@router.post("/outlets/{outlet_id}/onboarding/activate")
async def onboarding_activate(
    outlet_id: UUID,
    actor: Actor = Depends(require_staff_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    async with db.begin():
        await set_tenant_context(db, outlet_id)
        return await activate_outlet(db, outlet_id=outlet_id, actor=actor)
