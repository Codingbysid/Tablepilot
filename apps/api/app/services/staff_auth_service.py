from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_system_bypass
from app.core.errors import AppError
from app.core.passwords import hash_password, verify_password
from app.core.security import generate_token, hash_token
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor

DEMO_FIXTURE_PASSWORD = "tablepilot-demo"

PERMISSION_MATRIX: dict[str, list[str]] = {
    "owner": [
        "floor.read",
        "queue.manage",
        "reservations.manage",
        "staff.manage",
        "layout.publish",
        "analytics.read",
        "integrations.manage",
        "onboarding.manage",
    ],
    "manager": [
        "floor.read",
        "queue.manage",
        "reservations.manage",
        "staff.manage",
        "layout.publish",
        "analytics.read",
        "integrations.read",
    ],
    "host": ["floor.read", "queue.manage", "reservations.manage"],
    "captain": ["floor.read", "queue.manage", "reservations.manage", "service.update"],
    "server": ["floor.read.section", "service.update"],
    "cleaner": ["floor.read", "cleaning.complete"],
}


async def record_staff_audit(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor_user_id: str,
    action: str,
    target_user_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO staff_audit_events (id, outlet_id, actor_user_id, action, target_user_id, details)
            VALUES (:id, :oid, :actor, :action, :target, CAST(:details AS jsonb))
            """
        ),
        {
            "id": uuid4(),
            "oid": outlet_id,
            "actor": actor_user_id,
            "action": action,
            "target": target_user_id,
            "details": json.dumps(details or {}),
        },
    )


async def authenticate_staff_password(
    session: AsyncSession,
    *,
    outlet_code: str,
    user_id: str,
    password: str,
) -> dict[str, Any]:
    await set_system_bypass(session)
    outlet = (
        await session.execute(
            text("SELECT id, code, slug, name FROM outlets WHERE upper(code) = upper(:code) AND active = true"),
            {"code": outlet_code},
        )
    ).mappings().first()
    if outlet is None:
        raise AppError(401, "INVALID_CREDENTIALS", "Staff sign-in failed.")
    cred = (
        await session.execute(
            text(
                """
                SELECT c.password_hash, c.locked_until, m.user_id, m.display_name, m.role,
                       m.section_scope, m.active, m.session_version
                FROM staff_credentials c
                JOIN memberships m ON m.outlet_id = c.outlet_id AND m.user_id = c.user_id
                WHERE c.outlet_id = :oid AND c.user_id = :uid
                """
            ),
            {"oid": outlet["id"], "uid": user_id},
        )
    ).mappings().first()
    now = datetime.now(UTC)
    if cred is None or not cred["active"]:
        raise AppError(401, "INVALID_CREDENTIALS", "Staff sign-in failed.")
    if cred["locked_until"] is not None and cred["locked_until"] > now:
        raise AppError(423, "ACCOUNT_LOCKED", "This staff account is temporarily locked.")
    if not verify_password(password, str(cred["password_hash"])):
        await session.execute(
            text(
                """
                UPDATE staff_credentials
                SET failed_attempts = failed_attempts + 1,
                    locked_until = CASE WHEN failed_attempts + 1 >= 8 THEN :lock ELSE locked_until END
                WHERE outlet_id = :oid AND user_id = :uid
                """
            ),
            {"oid": outlet["id"], "uid": user_id, "lock": now + timedelta(minutes=15)},
        )
        # Return a sentinel so the caller commits the incremented lockout counter before raising 401.
        return {"__invalid_credentials__": True}
    await session.execute(
        text(
            """
            UPDATE staff_credentials
            SET failed_attempts = 0, locked_until = NULL
            WHERE outlet_id = :oid AND user_id = :uid
            """
        ),
        {"oid": outlet["id"], "uid": user_id},
    )
    return {
        "user_id": cred["user_id"],
        "display_name": cred["display_name"],
        "role": cred["role"],
        "section_scope": cred["section_scope"],
        "session_version": int(cred["session_version"] or 1),
        "outlet_id": outlet["id"],
        "outlet_code": outlet["code"],
        "outlet_slug": outlet["slug"],
        "outlet_name": outlet["name"],
    }


async def invite_staff(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    email: str,
    display_name: str,
    role: str,
    section_scope: str | None,
) -> dict[str, Any]:
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    if role not in PERMISSION_MATRIX:
        raise AppError(422, "INVALID_ROLE", "Unknown staff role.")
    raw = generate_token()
    invite_id = uuid4()
    expires = datetime.now(UTC) + timedelta(days=7)
    await session.execute(
        text(
            """
            INSERT INTO staff_invitations (
                id, outlet_id, email, display_name, role, section_scope,
                token_digest, invited_by, status, expires_at
            ) VALUES (
                :id, :oid, :email, :name, :role, :scope,
                :digest, :by, 'PENDING', :exp
            )
            """
        ),
        {
            "id": invite_id,
            "oid": outlet_id,
            "email": email.strip().lower(),
            "name": display_name.strip(),
            "role": role,
            "scope": section_scope,
            "digest": hash_token(raw),
            "by": actor.user_id,
            "exp": expires,
        },
    )
    await record_staff_audit(
        session,
        outlet_id=outlet_id,
        actor_user_id=actor.user_id,
        action="STAFF_INVITED",
        details={"email": email.strip().lower(), "role": role},
    )
    return {
        "invitation_id": str(invite_id),
        "email": email.strip().lower(),
        "role": role,
        "expires_at": expires.isoformat(),
        "invitation_token": raw,
    }


async def accept_invitation(
    session: AsyncSession,
    *,
    token: str,
    user_id: str,
    password: str,
) -> dict[str, Any]:
    await set_system_bypass(session)
    digest = hash_token(token)
    invite = (
        await session.execute(
            text("SELECT * FROM staff_invitations WHERE token_digest = :d AND status = 'PENDING' FOR UPDATE"),
            {"d": digest},
        )
    ).mappings().first()
    if invite is None:
        raise AppError(404, "INVITATION_NOT_FOUND", "Invitation is invalid or already used.")
    if invite["expires_at"] <= datetime.now(UTC):
        await session.execute(
            text("UPDATE staff_invitations SET status = 'EXPIRED' WHERE outlet_id = :oid AND id = :id"),
            {"oid": invite["outlet_id"], "id": invite["id"]},
        )
        raise AppError(410, "INVITATION_EXPIRED", "Invitation has expired.")
    membership_id = uuid4()
    await session.execute(
        text(
            """
            INSERT INTO memberships (id, outlet_id, user_id, display_name, role, section_scope, active)
            VALUES (:id, :oid, :uid, :name, :role, :scope, true)
            """
        ),
        {
            "id": membership_id,
            "oid": invite["outlet_id"],
            "uid": user_id,
            "name": invite["display_name"],
            "role": invite["role"],
            "scope": invite["section_scope"],
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO staff_credentials (id, outlet_id, user_id, password_hash)
            VALUES (:id, :oid, :uid, :ph)
            ON CONFLICT (outlet_id, user_id) DO UPDATE SET password_hash = EXCLUDED.password_hash
            """
        ),
        {
            "id": uuid4(),
            "oid": invite["outlet_id"],
            "uid": user_id,
            "ph": hash_password(password),
        },
    )
    await session.execute(
        text(
            """
            UPDATE staff_invitations
            SET status = 'ACCEPTED', accepted_at = now()
            WHERE outlet_id = :oid AND id = :id
            """
        ),
        {"oid": invite["outlet_id"], "id": invite["id"]},
    )
    return {
        "outlet_id": str(invite["outlet_id"]),
        "user_id": user_id,
        "role": invite["role"],
    }


async def deactivate_staff(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    user_id: str,
) -> dict[str, Any]:
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    existing = (
        await session.execute(
            text(
                """
                SELECT id FROM memberships
                WHERE outlet_id = :oid AND user_id = :uid AND active = true
                """
            ),
            {"oid": outlet_id, "uid": user_id},
        )
    ).mappings().first()
    if existing is None:
        raise AppError(404, "MEMBERSHIP_NOT_FOUND", "Active staff membership not found.")
    await session.execute(
        text(
            """
            UPDATE memberships
            SET active = false, revoked_at = now(), session_version = session_version + 1
            WHERE outlet_id = :oid AND user_id = :uid AND active = true
            """
        ),
        {"oid": outlet_id, "uid": user_id},
    )
    await record_staff_audit(
        session,
        outlet_id=outlet_id,
        actor_user_id=actor.user_id,
        action="STAFF_DEACTIVATED",
        target_user_id=user_id,
    )
    return {"user_id": user_id, "active": False}


async def change_staff_role(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    user_id: str,
    role: str,
    section_scope: str | None,
) -> dict[str, Any]:
    member = await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    if role not in PERMISSION_MATRIX:
        raise AppError(422, "INVALID_ROLE", "Unknown staff role.")
    if role == "owner" and member["role"] != "owner":
        raise AppError(403, "FORBIDDEN", "Only an owner can assign the owner role.")
    await session.execute(
        text(
            """
            UPDATE memberships
            SET role = :role, section_scope = :scope, session_version = session_version + 1
            WHERE outlet_id = :oid AND user_id = :uid AND active = true
            """
        ),
        {"oid": outlet_id, "uid": user_id, "role": role, "scope": section_scope},
    )
    await record_staff_audit(
        session,
        outlet_id=outlet_id,
        actor_user_id=actor.user_id,
        action="STAFF_ROLE_CHANGED",
        target_user_id=user_id,
        details={"role": role, "section_scope": section_scope},
    )
    return {"user_id": user_id, "role": role, "section_scope": section_scope}


async def list_staff(session: AsyncSession, *, outlet_id: UUID, actor: Actor) -> dict[str, Any]:
    await verify_staff_membership(session, actor, outlet_id, min_role="manager")
    rows = (
        await session.execute(
            text(
                """
                SELECT user_id, display_name, role, section_scope, active, revoked_at, created_at
                FROM memberships
                WHERE outlet_id = :oid
                ORDER BY role, display_name
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    invites = (
        await session.execute(
            text(
                """
                SELECT id, email, display_name, role, status, expires_at
                FROM staff_invitations
                WHERE outlet_id = :oid
                ORDER BY created_at DESC
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    return {
        "staff": [dict(r) | {"revoked_at": r["revoked_at"].isoformat() if r["revoked_at"] else None,
                             "created_at": r["created_at"].isoformat()} for r in rows],
        "invitations": [
            dict(i) | {"id": str(i["id"]), "expires_at": i["expires_at"].isoformat()} for i in invites
        ],
        "permission_matrix": PERMISSION_MATRIX,
    }


async def seed_demo_credentials(session: AsyncSession, outlet_id: UUID) -> None:
    members = (
        await session.execute(
            text("SELECT user_id FROM memberships WHERE outlet_id = :oid AND active = true"),
            {"oid": outlet_id},
        )
    ).scalars().all()
    password_hash = hash_password(DEMO_FIXTURE_PASSWORD)
    for uid in members:
        await session.execute(
            text(
                """
                INSERT INTO staff_credentials (id, outlet_id, user_id, password_hash)
                VALUES (:id, :oid, :uid, :ph)
                ON CONFLICT (outlet_id, user_id) DO NOTHING
                """
            ),
            {"id": uuid4(), "oid": outlet_id, "uid": uid, "ph": password_hash},
        )
