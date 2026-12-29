from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db, set_system_bypass, set_tenant_context
from app.api.v1.schemas import (
    DemoLoginRequest,
    GuestExchangeRequest,
    StaffPasswordLoginRequest,
    SwitchOutletRequest,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import rate_limit_dependency
from app.core.security import (
    GUEST_COOKIE_NAME,
    STAFF_COOKIE_NAME,
    sign_session,
    verify_session,
)
from app.services.booking_service import resolve_guest_grant
from app.services.staff_auth_service import authenticate_staff_password
from app.services.tx import Actor

router = APIRouter(tags=["auth"])
_auth_rl = rate_limit_dependency("auth", lambda: get_settings().RATE_LIMIT_AUTH_PER_MINUTE)


def _set_cookie(response: Response, name: str, value: str, max_age: int = 86400) -> None:
    settings = get_settings()
    # SameSite=Lax is correct once the browser talks to a first-party /api proxy.
    # Cross-site Vercel -> Cloud Run cookies are dropped, which broke staff login.
    response.set_cookie(
        key=name,
        value=value,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=max_age,
        path="/",
    )


def _clear_cookie(response: Response, name: str) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=name,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )


async def _member_outlets(db: AsyncSession, *, user_id: str, organization_id: UUID) -> list[dict[str, str]]:
    """Outlets this staff ID can open. RLS is outlet-scoped, so the lookup uses the system bypass."""
    await set_system_bypass(db)
    rows = (
        await db.execute(
            text(
                """
                SELECT o.id, o.code, o.slug, o.name, m.role
                FROM memberships m
                JOIN outlets o ON o.id = m.outlet_id
                JOIN staff_credentials c
                  ON c.outlet_id = m.outlet_id AND c.user_id = m.user_id
                WHERE m.user_id = :uid
                  AND m.active = true
                  AND o.active = true
                  AND o.organization_id = :org
                ORDER BY o.code
                """
            ),
            {"uid": user_id, "org": organization_id},
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "code": r["code"],
            "slug": r["slug"],
            "name": r["name"],
            "role": r["role"],
        }
        for r in rows
    ]


def _staff_session_body(membership: dict[str, Any]) -> dict[str, object]:
    return {
        "user_id": membership["user_id"],
        "display_name": membership["display_name"],
        "role": membership["role"],
        "outlet_id": str(membership["outlet_id"]),
        "outlet_code": membership["outlet_code"],
        "outlet_slug": membership["outlet_slug"],
        "outlet_name": membership["outlet_name"],
        "section_scope": membership["section_scope"],
    }


def get_optional_staff_actor(request: Request) -> Actor | None:
    token = request.cookies.get(STAFF_COOKIE_NAME)
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer staff."):
            token = auth.removeprefix("Bearer staff.")
    if not token:
        return None
    data = verify_session(token)
    if not data or data.get("kind") != "staff":
        return None
    return Actor(
        user_id=str(data["user_id"]),
        role=str(data["role"]),
        outlet_id=UUID(str(data["outlet_id"])),
        section_scope=data.get("section_scope"),
        session_version=int(data["session_version"]) if data.get("session_version") is not None else None,
    )


def get_optional_guest_actor(request: Request) -> Actor | None:
    token = request.cookies.get(GUEST_COOKIE_NAME)
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer guest."):
            token = auth.removeprefix("Bearer guest.")
    if not token:
        return None
    data = verify_session(token)
    if not data or data.get("kind") != "guest":
        return None
    return Actor(
        user_id=f"grant:{data['grant_id']}",
        role="guest",
        outlet_id=UUID(str(data["outlet_id"])),
        grant_resource_type=str(data["resource_type"]),
        grant_resource_id=UUID(str(data["resource_id"])),
    )


async def require_staff_actor(request: Request) -> Actor:
    actor = get_optional_staff_actor(request)
    if actor is None:
        raise AppError(401, "UNAUTHORIZED", "Staff sign-in required.")
    return actor


async def require_booking_actor(request: Request) -> Actor:
    guest = get_optional_guest_actor(request)
    if guest is not None:
        return guest
    staff = get_optional_staff_actor(request)
    if staff is not None:
        return staff
    raise AppError(401, "UNAUTHORIZED", "Authentication or private management link required.")


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    await db.execute(text("SELECT 1"))
    settings = get_settings()
    return {
        "status": "ok",
        "app_env": settings.APP_ENV,
        "provider_mode": settings.PROVIDER_MODE,
        "demo_features_enabled": settings.demo_features_enabled,
        "gemini_configured": settings.gemini_configured,
    }


@router.post("/auth/demo-login", dependencies=[Depends(_auth_rl)])
async def demo_login(
    body: DemoLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    settings = get_settings()
    if settings.is_production or not settings.demo_features_enabled:
        raise AppError(404, "NOT_FOUND", "Demo authentication is disabled in production.")

    async with db.begin():
        await set_system_bypass(db)
        outlet = (
            await db.execute(
                text("SELECT id, code, slug, name FROM outlets WHERE upper(code) = upper(:code)"),
                {"code": body.outlet_code},
            )
        ).mappings().first()
        if outlet is None:
            raise AppError(404, "OUTLET_NOT_FOUND", "Outlet not found.")

        if body.user_id:
            membership = (
                await db.execute(
                    text(
                        """
                        SELECT user_id, display_name, role, section_scope
                        FROM memberships
                        WHERE outlet_id = :oid AND user_id = :uid AND role = :role AND active = true
                        LIMIT 1
                        """
                    ),
                    {"oid": outlet["id"], "uid": body.user_id, "role": body.role},
                )
            ).mappings().first()
        else:
            membership = (
                await db.execute(
                    text(
                        """
                        SELECT user_id, display_name, role, section_scope
                        FROM memberships
                        WHERE outlet_id = :oid AND role = :role AND active = true
                        ORDER BY created_at, user_id
                        LIMIT 1
                        """
                    ),
                    {"oid": outlet["id"], "role": body.role},
                )
            ).mappings().first()
        if membership is None:
            raise AppError(404, "MEMBERSHIP_NOT_FOUND", "No seeded staff account for this role.")

    payload = {
        "kind": "staff",
        "user_id": membership["user_id"],
        "display_name": membership["display_name"],
        "role": membership["role"],
        "outlet_id": str(outlet["id"]),
        "outlet_code": outlet["code"],
        "outlet_slug": outlet["slug"],
        "section_scope": membership["section_scope"],
    }
    signed = sign_session(payload)
    _set_cookie(response, STAFF_COOKIE_NAME, signed)
    return {
        "user_id": membership["user_id"],
        "display_name": membership["display_name"],
        "role": membership["role"],
        "outlet_id": str(outlet["id"]),
        "outlet_code": outlet["code"],
        "outlet_slug": outlet["slug"],
        "outlet_name": outlet["name"],
        "section_scope": membership["section_scope"],
        "session_token": f"staff.{signed}",
    }


@router.post("/auth/login", dependencies=[Depends(_auth_rl)])
async def staff_password_login(
    body: StaffPasswordLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    async with db.begin():
        membership = await authenticate_staff_password(
            db,
            outlet_code=body.outlet_code,
            user_id=body.user_id,
            password=body.password,
        )
    if membership.get("__invalid_credentials__"):
        raise AppError(401, "INVALID_CREDENTIALS", "Staff sign-in failed.")
    payload = {
        "kind": "staff",
        "user_id": membership["user_id"],
        "role": membership["role"],
        "outlet_id": str(membership["outlet_id"]),
        "outlet_code": membership["outlet_code"],
        "outlet_slug": membership["outlet_slug"],
        "section_scope": membership["section_scope"],
        "session_version": membership["session_version"],
    }
    signed = sign_session(payload)
    _set_cookie(response, STAFF_COOKIE_NAME, signed)
    return {
        "user_id": membership["user_id"],
        "display_name": membership["display_name"],
        "role": membership["role"],
        "outlet_id": str(membership["outlet_id"]),
        "outlet_code": membership["outlet_code"],
        "outlet_slug": membership["outlet_slug"],
        "outlet_name": membership["outlet_name"],
        "section_scope": membership["section_scope"],
        "session_token": f"staff.{signed}",
    }


@router.post("/auth/switch-outlet", dependencies=[Depends(_auth_rl)])
async def switch_outlet(
    body: SwitchOutletRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    actor = get_optional_staff_actor(request)
    if actor is None or actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Staff sign-in required.")
    async with db.begin():
        await set_system_bypass(db)
        current = (
            await db.execute(
                text(
                    """
                    SELECT m.session_version, o.organization_id
                    FROM memberships m
                    JOIN outlets o ON o.id = m.outlet_id
                    WHERE m.outlet_id = :oid AND m.user_id = :uid AND m.active = true
                    """
                ),
                {"oid": actor.outlet_id, "uid": actor.user_id},
            )
        ).mappings().first()
        if current is None:
            raise AppError(403, "MEMBERSHIP_REVOKED", "Your outlet access has been revoked.")
        if actor.session_version is not None and int(current["session_version"] or 1) != int(actor.session_version):
            raise AppError(401, "SESSION_REVOKED", "Your session has been revoked. Please sign in again.")
        target = (
            await db.execute(
                text(
                    """
                    SELECT m.user_id, m.display_name, m.role, m.section_scope, m.session_version,
                           o.id AS outlet_id, o.code AS outlet_code, o.slug AS outlet_slug, o.name AS outlet_name
                    FROM memberships m
                    JOIN outlets o ON o.id = m.outlet_id
                    JOIN staff_credentials c
                      ON c.outlet_id = m.outlet_id AND c.user_id = m.user_id
                    WHERE m.outlet_id = :target
                      AND m.user_id = :uid
                      AND m.active = true
                      AND o.active = true
                      AND o.organization_id = :org
                    """
                ),
                {"target": body.outlet_id, "uid": actor.user_id, "org": current["organization_id"]},
            )
        ).mappings().first()
    if target is None:
        raise AppError(403, "OUTLET_SWITCH_DENIED", "This staff ID cannot open that restaurant.")
    membership = dict(target)
    payload = {
        "kind": "staff",
        "user_id": membership["user_id"],
        "role": membership["role"],
        "outlet_id": str(membership["outlet_id"]),
        "outlet_code": membership["outlet_code"],
        "outlet_slug": membership["outlet_slug"],
        "section_scope": membership["section_scope"],
        "session_version": int(membership["session_version"] or 1),
    }
    signed = sign_session(payload)
    _set_cookie(response, STAFF_COOKIE_NAME, signed)
    body_out = _staff_session_body(membership)
    body_out["session_token"] = f"staff.{signed}"
    return body_out


@router.post("/auth/logout")
async def logout(response: Response) -> dict[str, str]:
    _clear_cookie(response, STAFF_COOKIE_NAME)
    _clear_cookie(response, GUEST_COOKIE_NAME)
    return {"status": "signed_out"}


@router.get("/auth/demo-outlets")
async def list_demo_outlets(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    settings = get_settings()
    if settings.is_production or not settings.demo_features_enabled:
        raise AppError(404, "NOT_FOUND", "Demo outlet directory is disabled in production.")
    async with db.begin():
        await set_system_bypass(db)
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id, code, slug, name, timezone
                    FROM outlets
                    WHERE active = true
                    ORDER BY code
                    """
                )
            )
        ).mappings().all()
    return {
        "outlets": [
            {
                "id": str(r["id"]),
                "code": r["code"],
                "slug": r["slug"],
                "name": r["name"],
                "timezone": r["timezone"],
            }
            for r in rows
        ]
    }


@router.get("/auth/me")
async def auth_me(request: Request, db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    actor = get_optional_staff_actor(request)
    if actor is None or actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Not signed in.")
    settings = get_settings()
    async with db.begin():
        await set_tenant_context(db, actor.outlet_id)
        row = (
            await db.execute(
                text(
                    """
                    SELECT m.user_id, m.display_name, m.role, m.section_scope, m.session_version,
                           o.id AS outlet_id, o.code AS outlet_code, o.slug AS outlet_slug,
                           o.name AS outlet_name, o.organization_id, org.name AS organization_name
                    FROM memberships m
                    JOIN outlets o ON o.id = m.outlet_id
                    JOIN organizations org ON org.id = o.organization_id
                    WHERE m.outlet_id = :oid AND m.user_id = :uid AND m.active = true
                    """
                ),
                {"oid": actor.outlet_id, "uid": actor.user_id},
            )
        ).mappings().first()
    if row is None:
        raise AppError(403, "MEMBERSHIP_REVOKED", "Your outlet access has been revoked.")
    if actor.session_version is not None and int(row["session_version"] or 1) != int(actor.session_version):
        raise AppError(401, "SESSION_REVOKED", "Your session has been revoked. Please sign in again.")
    async with db.begin():
        member_outlets = await _member_outlets(db, user_id=str(row["user_id"]), organization_id=row["organization_id"])
    return {
        "user_id": row["user_id"],
        "display_name": row["display_name"],
        "role": row["role"],
        "section_scope": row["section_scope"],
        "outlet_id": str(row["outlet_id"]),
        "outlet_code": row["outlet_code"],
        "outlet_slug": row["outlet_slug"],
        "outlet_name": row["outlet_name"],
        "organization_name": row["organization_name"],
        "demo_features_enabled": settings.demo_features_enabled,
        "member_outlets": member_outlets,
    }


@router.post("/guest/sessions/exchange", dependencies=[Depends(_auth_rl)])
async def exchange_guest_grant(
    body: GuestExchangeRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    grant = await resolve_guest_grant(db, body.token)
    payload = {
        "kind": "guest",
        "grant_id": str(grant["id"]),
        "outlet_id": str(grant["outlet_id"]),
        "resource_type": grant["resource_type"],
        "resource_id": str(grant["resource_id"]),
    }
    signed = sign_session(payload, ttl_seconds=86400 * 7)
    _set_cookie(response, GUEST_COOKIE_NAME, signed, max_age=86400 * 7)
    return {
        "resource_type": grant["resource_type"],
        "resource_id": str(grant["resource_id"]),
        "outlet_id": str(grant["outlet_id"]),
        "guest_session_token": f"guest.{signed}",
    }
