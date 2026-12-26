from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.core.errors import AppError
from app.services.booking_service import verify_staff_membership
from app.services.tx import (
    Actor,
    CommandContext,
    CommandOutcome,
    execute_capacity_command,
    record_event,
)

MAX_BACKGROUND_IMAGE_CHARS = 2_800_000  # ~2 MB binary image encoded as base64 data URL
ALLOWED_SHAPES = {"square", "rect", "circle", "booth", "communal", "bar"}
DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg);base64,[A-Za-z0-9+/=]+$")


def _validate_layout_metadata(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw:
        return {}
    out: dict[str, Any] = dict(raw)
    bg = out.get("background_image")
    if bg is not None:
        if not isinstance(bg, dict):
            raise AppError(422, "INVALID_BACKGROUND_IMAGE", "Background image configuration must be an object.")
        data_url = bg.get("data_url")
        if data_url:
            if not isinstance(data_url, str):
                raise AppError(422, "INVALID_BACKGROUND_IMAGE", "Background image data_url must be a string.")
            if len(data_url) > MAX_BACKGROUND_IMAGE_CHARS:
                raise AppError(422, "BACKGROUND_IMAGE_TOO_LARGE", "Background floor plan image exceeds 2 MB limit.")
            if not DATA_URL_RE.match(data_url):
                raise AppError(
                    422,
                    "INVALID_BACKGROUND_IMAGE_TYPE",
                    "Only PNG or JPEG floor-plan images are supported.",
                )
        opacity = float(bg.get("opacity", 0.35))
        if opacity < 0.0 or opacity > 1.0:
            raise AppError(422, "INVALID_BACKGROUND_IMAGE", "Background opacity must be between 0 and 1.")
    return out


def _validate_draft_payload(
    *,
    sections: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    combinations: list[dict[str, Any]],
) -> tuple[list[str], set[str]]:
    sec_codes = [str(s["code"]).strip().upper() for s in sections]
    if not sec_codes:
        raise AppError(422, "INVALID_FLOOR", "At least one section is required.")
    if len(sec_codes) != len(set(sec_codes)):
        raise AppError(422, "DUPLICATE_SECTION", "Duplicate section codes are not allowed.")

    labels = [str(t["label"]).strip().upper() for t in tables]
    if len(labels) != len(set(labels)):
        raise AppError(
            422,
            "DUPLICATE_TABLE_LABEL",
            "Duplicate table labels are not allowed within a floor.",
        )

    for t in tables:
        seats = int(t["seats"])
        min_party = int(t.get("min_party_size", 1))
        if seats <= 0 or seats > 40:
            raise AppError(422, "INVALID_SEATS", f"Table {t['label']} must have between 1 and 40 seats.")
        if min_party < 1 or min_party > seats:
            raise AppError(
                422,
                "INVALID_MIN_PARTY",
                f"Table {t['label']} minimum party size must be between 1 and {seats}.",
            )
        if str(t["section_code"]).strip().upper() not in sec_codes:
            raise AppError(
                422,
                "UNKNOWN_SECTION",
                f"Unknown section '{t['section_code']}' for table {t['label']}.",
            )
        x = int(t.get("x", 0))
        y = int(t.get("y", 0))
        if x < 0 or y < 0 or x > 5000 or y > 5000:
            raise AppError(
                422,
                "OUT_OF_BOUNDS",
                f"Table {t['label']} coordinates ({x}, {y}) are outside permitted canvas bounds (0-5000).",
            )
        shape = str(t.get("shape", "rect")).strip().lower()
        if shape not in ALLOWED_SHAPES:
            raise AppError(422, "INVALID_SHAPE", f"Unsupported table shape '{shape}' for {t['label']}.")

    combo_labels = [str(c["label"]).strip().upper() for c in combinations]
    if len(combo_labels) != len(set(combo_labels)):
        raise AppError(422, "DUPLICATE_COMBINATION_LABEL", "Duplicate combination labels are not allowed.")
    label_set = set(labels)
    for c in combinations:
        members = [str(m).strip().upper() for m in (c.get("member_labels") or [])]
        if len(members) < 2:
            raise AppError(422, "INVALID_COMBINATION", f"Combination {c['label']} must include at least 2 tables.")
        if len(members) != len(set(members)):
            raise AppError(422, "INVALID_COMBINATION", f"Combination {c['label']} contains duplicate member tables.")
        missing = [m for m in members if m not in label_set]
        if missing:
            raise AppError(
                422,
                "INVALID_COMBINATION",
                f"Combination {c['label']} references unknown tables: {', '.join(missing)}.",
            )
        if int(c["effective_seats"]) <= 0:
            raise AppError(422, "INVALID_SEATS", f"Combination {c['label']} must have positive effective seats.")

    return sec_codes, label_set


async def _load_floor_version_data(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    floor_version_id: UUID,
) -> dict[str, Any]:
    fv = (
        await session.execute(
            text(
                """
                SELECT id, version_number, status, draft_revision, layout_metadata, notes,
                       created_by, created_at, published_at
                FROM floor_versions
                WHERE outlet_id = :oid AND id = :fid
                """
            ),
            {"oid": outlet_id, "fid": floor_version_id},
        )
    ).mappings().one()

    sec_rows = (
        await session.execute(
            text(
                """
                SELECT id, code, name, min_coverage, sort_order, floor_name, color, unavailable
                FROM sections
                WHERE outlet_id = :oid AND floor_version_id = :fid
                ORDER BY sort_order, code
                """
            ),
            {"oid": outlet_id, "fid": floor_version_id},
        )
    ).mappings().all()

    tbl_rows = (
        await session.execute(
            text(
                """
                SELECT t.physical_table_id, t.label, s.code AS section_code, t.seats,
                       t.min_party_size, t.shape, t.rotation, t.floor_name,
                       t.x, t.y, t.width, t.height,
                       t.verified_features, t.optional_attributes, t.active, t.locked, t.notes
                FROM tables t
                JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                WHERE t.outlet_id = :oid AND t.floor_version_id = :fid
                ORDER BY t.label
                """
            ),
            {"oid": outlet_id, "fid": floor_version_id},
        )
    ).mappings().all()
    pid_to_label = {str(r["physical_table_id"]): r["label"] for r in tbl_rows}

    combo_rows = (
        await session.execute(
            text(
                """
                SELECT id, label, effective_seats, verified_features, optional_attributes, approved
                FROM combinations
                WHERE outlet_id = :oid AND floor_version_id = :fid
                ORDER BY label
                """
            ),
            {"oid": outlet_id, "fid": floor_version_id},
        )
    ).mappings().all()
    combos: list[dict[str, Any]] = []
    for cr in combo_rows:
        mids = (
            await session.execute(
                text(
                    "SELECT physical_table_id FROM combination_members WHERE outlet_id = :oid AND combination_id = :cid"
                ),
                {"oid": outlet_id, "cid": cr["id"]},
            )
        ).scalars().all()
        combos.append(
            {
                "id": str(cr["id"]),
                "label": cr["label"],
                "effective_seats": int(cr["effective_seats"]),
                "member_table_ids": [str(m) for m in mids],
                "member_labels": sorted(pid_to_label[str(m)] for m in mids if str(m) in pid_to_label),
                "verified_features": list(cr["verified_features"] or []),
                "optional_attributes": list(cr["optional_attributes"] or []),
                "approved": bool(cr["approved"]),
            }
        )

    return {
        "floor_version_id": str(fv["id"]),
        "version_number": int(fv["version_number"]),
        "status": str(fv["status"]),
        "draft_revision": int(fv["draft_revision"] or 1),
        "notes": fv["notes"],
        "created_by": str(fv["created_by"]),
        "created_at": fv["created_at"].isoformat() if fv["created_at"] else None,
        "published_at": fv["published_at"].isoformat() if fv["published_at"] else None,
        "layout_metadata": dict(fv["layout_metadata"] or {}),
        "sections": [
            {
                "id": str(r["id"]),
                "code": r["code"],
                "name": r["name"],
                "min_coverage": int(r["min_coverage"]),
                "floor_name": r["floor_name"] or "Ground Floor",
                "color": r["color"] or "#0F766E",
                "unavailable": bool(r["unavailable"]),
            }
            for r in sec_rows
        ],
        "tables": [
            {
                "physical_table_id": str(r["physical_table_id"]),
                "label": r["label"],
                "section_code": r["section_code"],
                "seats": int(r["seats"]),
                "min_party_size": int(r["min_party_size"] or 1),
                "shape": r["shape"] or "rect",
                "rotation": int(r["rotation"] or 0),
                "floor_name": r["floor_name"] or "Ground Floor",
                "x": int(r["x"]),
                "y": int(r["y"]),
                "width": int(r["width"]),
                "height": int(r["height"]),
                "verified_features": list(r["verified_features"] or []),
                "optional_attributes": list(r["optional_attributes"] or []),
                "active": bool(r["active"]),
                "locked": bool(r["locked"]),
                "notes": r["notes"],
            }
            for r in tbl_rows
        ],
        "combinations": combos,
    }


async def _write_floor_children(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    floor_version_id: UUID,
    sections: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    combinations: list[dict[str, Any]],
) -> None:
    await session.execute(
        text(
            """
            DELETE FROM combination_members
            WHERE outlet_id = :oid AND combination_id IN (
                SELECT id FROM combinations WHERE outlet_id = :oid AND floor_version_id = :fid
            )
            """
        ),
        {"oid": outlet_id, "fid": floor_version_id},
    )
    await session.execute(
        text("DELETE FROM combinations WHERE outlet_id = :oid AND floor_version_id = :fid"),
        {"oid": outlet_id, "fid": floor_version_id},
    )
    await session.execute(
        text("DELETE FROM tables WHERE outlet_id = :oid AND floor_version_id = :fid"),
        {"oid": outlet_id, "fid": floor_version_id},
    )
    await session.execute(
        text("DELETE FROM sections WHERE outlet_id = :oid AND floor_version_id = :fid"),
        {"oid": outlet_id, "fid": floor_version_id},
    )

    sec_id_by_code: dict[str, UUID] = {}
    for idx, s in enumerate(sections):
        scode = str(s["code"]).strip().upper()
        sid = uuid4()
        sec_id_by_code[scode] = sid
        await session.execute(
            text(
                """
                INSERT INTO sections (
                    id, outlet_id, floor_version_id, code, name, min_coverage, sort_order,
                    floor_name, color, unavailable
                )
                VALUES (:id, :oid, :fid, :code, :name, :mc, :ord, :floor_name, :color, :unavail)
                """
            ),
            {
                "id": sid,
                "oid": outlet_id,
                "fid": floor_version_id,
                "code": scode,
                "name": str(s["name"]).strip(),
                "mc": int(s.get("min_coverage", 1)),
                "ord": idx + 1,
                "floor_name": str(s.get("floor_name") or "Ground Floor").strip(),
                "color": str(s.get("color") or "#0F766E").strip(),
                "unavail": bool(s.get("unavailable", False)),
            },
        )

    existing_pt = {
        r["label"].upper(): r["id"]
        for r in (
            await session.execute(
                text("SELECT id, label FROM physical_tables WHERE outlet_id = :oid"),
                {"oid": outlet_id},
            )
        ).mappings().all()
    }
    explicit_pids: set[UUID] = set()
    for t in tables:
        if t.get("physical_table_id"):
            raw_pid = UUID(str(t["physical_table_id"]))
            if raw_pid in explicit_pids:
                raise AppError(
                    422,
                    "DUPLICATE_PHYSICAL_TABLE",
                    f"Duplicate physical table identity referenced by table {t['label']}.",
                )
            explicit_pids.add(raw_pid)

    used_pids: set[UUID] = set()
    pt_id_by_label: dict[str, UUID] = {}
    for t in tables:
        label = str(t["label"]).strip().upper()
        if t.get("physical_table_id"):
            pid = UUID(str(t["physical_table_id"]))
        elif t.get("is_new"):
            pid = uuid4()
        else:
            candidate = existing_pt.get(label)
            if candidate is not None and candidate not in explicit_pids and candidate not in used_pids:
                pid = candidate
            else:
                pid = uuid4()

        if pid in used_pids:
            raise AppError(
                422,
                "DUPLICATE_PHYSICAL_TABLE",
                f"Duplicate physical table identity referenced by table {label}.",
            )
        used_pids.add(pid)

        exists_pid = await session.scalar(
            text("SELECT 1 FROM physical_tables WHERE outlet_id = :oid AND id = :pid"),
            {"oid": outlet_id, "pid": pid},
        )
        if not exists_pid:
            await session.execute(
                text("INSERT INTO physical_tables (outlet_id, id, label) VALUES (:oid, :pid, :label)"),
                {"oid": outlet_id, "pid": pid, "label": label},
            )
        else:
            await session.execute(
                text("UPDATE physical_tables SET label = :label WHERE outlet_id = :oid AND id = :pid"),
                {"oid": outlet_id, "pid": pid, "label": label},
            )
        pt_id_by_label[label] = pid

        seats = int(t["seats"])
        shape = str(t.get("shape", "rect")).strip().lower()
        if shape not in ALLOWED_SHAPES:
            shape = "rect"
        rotation = int(t.get("rotation", 0)) % 360
        min_party = max(1, min(int(t.get("min_party_size", 1)), seats))

        await session.execute(
            text(
                """
                INSERT INTO tables (
                    id, outlet_id, floor_version_id, physical_table_id, section_id,
                    label, seats, min_party_size, shape, rotation, floor_name,
                    x, y, width, height,
                    verified_features, optional_attributes, active, locked, notes
                ) VALUES (
                    :id, :oid, :fid, :pid, :sid,
                    :label, :seats, :min_party, :shape, :rotation, :floor_name,
                    :x, :y, :w, :h,
                    CAST(:vf AS jsonb), CAST(:oa AS jsonb), :active, :locked, :notes
                )
                """
            ),
            {
                "id": uuid4(),
                "oid": outlet_id,
                "fid": floor_version_id,
                "pid": pid,
                "sid": sec_id_by_code[str(t["section_code"]).strip().upper()],
                "label": label,
                "seats": seats,
                "min_party": min_party,
                "shape": shape,
                "rotation": rotation,
                "floor_name": str(t.get("floor_name") or "Ground Floor").strip(),
                "x": int(t.get("x", 40)),
                "y": int(t.get("y", 40)),
                "w": max(32, int(t.get("width", 100))),
                "h": max(32, int(t.get("height", 80))),
                "vf": json.dumps(list(t.get("verified_features") or [])),
                "oa": json.dumps(list(t.get("optional_attributes") or [])),
                "active": bool(t.get("active", True)),
                "locked": bool(t.get("locked", False)),
                "notes": (str(t["notes"]).strip() or None) if t.get("notes") else None,
            },
        )

    for c in combinations:
        cid = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO combinations (
                    id, outlet_id, floor_version_id, label, effective_seats,
                    verified_features, optional_attributes, approved
                ) VALUES (
                    :id, :oid, :fid, :label, :seats,
                    CAST(:vf AS jsonb), CAST(:oa AS jsonb), :approved
                )
                """
            ),
            {
                "id": cid,
                "oid": outlet_id,
                "fid": floor_version_id,
                "label": str(c["label"]).strip().upper(),
                "seats": int(c["effective_seats"]),
                "vf": json.dumps(list(c.get("verified_features") or [])),
                "oa": json.dumps(list(c.get("optional_attributes") or [])),
                "approved": bool(c.get("approved", True)),
            },
        )
        for m_label in c.get("member_labels") or []:
            mpid = pt_id_by_label[str(m_label).strip().upper()]
            await session.execute(
                text(
                    """
                    INSERT INTO combination_members (outlet_id, combination_id, physical_table_id)
                    VALUES (:oid, :cid, :pid)
                    """
                ),
                {"oid": outlet_id, "cid": cid, "pid": mpid},
            )


async def get_floor_draft(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        pub_row = (
            await session.execute(
                text(
                    "SELECT id, version_number FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        draft_row = (
            await session.execute(
                text(
                    "SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' ORDER BY version_number DESC LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()

        if draft_row is not None:
            payload = await _load_floor_version_data(
                session, outlet_id=outlet_id, floor_version_id=draft_row["id"]
            )
            payload["has_saved_draft"] = True
        elif pub_row is not None:
            payload = await _load_floor_version_data(
                session, outlet_id=outlet_id, floor_version_id=pub_row["id"]
            )
            payload["floor_version_id"] = None
            payload["draft_revision"] = 0
            payload["status"] = "PUBLISHED_COPY"
            payload["has_saved_draft"] = False
        else:
            payload = {
                "floor_version_id": None,
                "version_number": 0,
                "status": "EMPTY",
                "draft_revision": 0,
                "notes": None,
                "layout_metadata": {},
                "sections": [],
                "tables": [],
                "combinations": [],
                "has_saved_draft": False,
            }

        payload["published_version_id"] = str(pub_row["id"]) if pub_row else None
        payload["published_version_number"] = int(pub_row["version_number"]) if pub_row else 0
        return payload


async def list_floor_versions(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        rows = (
            await session.execute(
                text(
                    """
                    SELECT fv.id, fv.version_number, fv.status, fv.draft_revision, fv.notes,
                           fv.created_by, fv.created_at, fv.published_at,
                           COUNT(t.id) AS tables_count,
                           COALESCE(SUM(CASE WHEN t.active THEN t.seats ELSE 0 END), 0) AS seats_count
                    FROM floor_versions fv
                    LEFT JOIN tables t ON t.outlet_id = fv.outlet_id AND t.floor_version_id = fv.id
                    WHERE fv.outlet_id = :oid
                    GROUP BY fv.id, fv.version_number, fv.status, fv.draft_revision, fv.notes,
                             fv.created_by, fv.created_at, fv.published_at
                    ORDER BY fv.version_number DESC
                    """
                ),
                {"oid": outlet_id},
            )
        ).mappings().all()
        return {
            "versions": [
                {
                    "id": str(r["id"]),
                    "version_number": int(r["version_number"]),
                    "status": str(r["status"]),
                    "draft_revision": int(r["draft_revision"] or 1),
                    "notes": r["notes"],
                    "created_by": str(r["created_by"]),
                    "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                    "published_at": r["published_at"].isoformat() if r["published_at"] else None,
                    "tables_count": int(r["tables_count"] or 0),
                    "seats_count": int(r["seats_count"] or 0),
                }
                for r in rows
            ]
        }


async def save_floor_draft(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    sections: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    combinations: list[dict[str, Any]],
    idempotency_key: str,
    layout_metadata: dict[str, Any] | None = None,
    expected_draft_revision: int | None = None,
    notes: str | None = None,
) -> CommandOutcome:
    """Validate and save a floor draft (F01 / R5) with concurrent edit detection."""

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        _validate_draft_payload(sections=sections, tables=tables, combinations=combinations)
        clean_meta = _validate_layout_metadata(layout_metadata)

        draft_row = (
            await session.execute(
                text(
                    "SELECT id, version_number, draft_revision FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()

        if draft_row is not None and expected_draft_revision is not None:
            current_rev = int(draft_row["draft_revision"] or 1)
            if current_rev != expected_draft_revision:
                raise AppError(
                    409,
                    "DRAFT_CONFLICT",
                    "Another manager updated this floor draft. Reload the latest draft before saving.",
                    {"current_draft_revision": current_rev, "expected_draft_revision": expected_draft_revision},
                )

        if draft_row is None:
            max_ver = int(
                await session.scalar(
                    text("SELECT COALESCE(MAX(version_number), 0) FROM floor_versions WHERE outlet_id = :oid"),
                    {"oid": outlet_id},
                )
                or 0
            )
            draft_id = uuid4()
            ver_num = max_ver + 1
            new_draft_rev = 1
            await session.execute(
                text(
                    """
                    INSERT INTO floor_versions (
                        id, outlet_id, version_number, status, created_by,
                        layout_metadata, draft_revision, notes
                    )
                    VALUES (:id, :oid, :ver, 'DRAFT', :by, CAST(:meta AS jsonb), :drev, :notes)
                    """
                ),
                {
                    "id": draft_id,
                    "oid": outlet_id,
                    "ver": ver_num,
                    "by": actor.user_id,
                    "meta": json.dumps(clean_meta),
                    "drev": new_draft_rev,
                    "notes": notes,
                },
            )
        else:
            draft_id = draft_row["id"]
            ver_num = int(draft_row["version_number"])
            new_draft_rev = int(draft_row["draft_revision"] or 1) + 1
            await session.execute(
                text(
                    """
                    UPDATE floor_versions
                    SET layout_metadata = CAST(:meta AS jsonb),
                        draft_revision = :drev,
                        notes = COALESCE(:notes, notes)
                    WHERE outlet_id = :oid AND id = :fid
                    """
                ),
                {
                    "oid": outlet_id,
                    "fid": draft_id,
                    "meta": json.dumps(clean_meta),
                    "drev": new_draft_rev,
                    "notes": notes,
                },
            )

        await _write_floor_children(
            session,
            outlet_id=outlet_id,
            floor_version_id=draft_id,
            sections=sections,
            tables=tables,
            combinations=combinations,
        )

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="manager",
            action="FLOOR_DRAFT_SAVED",
            entity_type="FLOOR_VERSION",
            entity_id=draft_id,
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={
                "version_number": ver_num,
                "draft_revision": new_draft_rev,
                "tables": len(tables),
                "combinations": len(combinations),
            },
        )
        return CommandOutcome(
            status_code=200,
            body={
                "draft_id": str(draft_id),
                "version_number": ver_num,
                "draft_revision": new_draft_rev,
                "status": "DRAFT",
                "tables_count": len(tables),
                "combinations_count": len(combinations),
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="save_floor_draft",
        idempotency_key=idempotency_key,
        target_id=str(outlet_id),
        expected_version=None,
        payload={
            "sections": sections,
            "tables": tables,
            "combinations": combinations,
            "layout_metadata": layout_metadata or {},
            "expected_draft_revision": expected_draft_revision,
        },
        handler=_handle,
        recheck_auth=_recheck,
    )


async def _compute_publish_preview_in_tx(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    draft_id: UUID,
) -> dict[str, Any]:
    draft = (
        await session.execute(
            text(
                "SELECT id, version_number, draft_revision FROM floor_versions WHERE outlet_id = :oid AND id = :fid AND status = 'DRAFT'"
            ),
            {"oid": outlet_id, "fid": draft_id},
        )
    ).mappings().first()
    if draft is None:
        raise AppError(404, "NO_DRAFT", "No draft floor version exists to preview.")

    pub = (
        await session.execute(
            text(
                "SELECT id, version_number FROM floor_versions WHERE outlet_id = :oid AND status = 'PUBLISHED' LIMIT 1"
            ),
            {"oid": outlet_id},
        )
    ).mappings().first()

    draft_tables = {
        r["physical_table_id"]: dict(r)
        for r in (
            await session.execute(
                text(
                    """
                    SELECT t.physical_table_id, t.label, t.seats, t.verified_features, t.active,
                           s.code AS section_code
                    FROM tables t
                    JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                    WHERE t.outlet_id = :oid AND t.floor_version_id = :fid
                    """
                ),
                {"oid": outlet_id, "fid": draft_id},
            )
        ).mappings().all()
    }
    pub_tables: dict[UUID, dict[str, Any]] = {}
    if pub is not None:
        pub_tables = {
            r["physical_table_id"]: dict(r)
            for r in (
                await session.execute(
                    text(
                        """
                        SELECT t.physical_table_id, t.label, t.seats, t.verified_features, t.active,
                               s.code AS section_code
                        FROM tables t
                        JOIN sections s ON s.outlet_id = t.outlet_id AND s.id = t.section_id
                        WHERE t.outlet_id = :oid AND t.floor_version_id = :fid
                        """
                    ),
                    {"oid": outlet_id, "fid": pub["id"]},
                )
            ).mappings().all()
        }

    tables_added: list[dict[str, Any]] = []
    tables_removed: list[dict[str, Any]] = []
    capacity_changes: list[dict[str, Any]] = []
    section_changes: list[dict[str, Any]] = []

    for pid, dt in draft_tables.items():
        pt = pub_tables.get(pid)
        if pt is None:
            if dt["active"]:
                tables_added.append({"label": dt["label"], "seats": int(dt["seats"]), "section_code": dt["section_code"]})
            continue
        if pt["active"] and not dt["active"]:
            tables_removed.append({"label": pt["label"], "seats": int(pt["seats"]), "section_code": pt["section_code"]})
        elif int(pt["seats"]) != int(dt["seats"]):
            capacity_changes.append(
                {"label": dt["label"], "from_seats": int(pt["seats"]), "to_seats": int(dt["seats"])}
            )
        if pt["section_code"] != dt["section_code"]:
            section_changes.append(
                {"label": dt["label"], "from_section": pt["section_code"], "to_section": dt["section_code"]}
            )

    for pid, pt in pub_tables.items():
        if pid not in draft_tables and pt["active"]:
            tables_removed.append({"label": pt["label"], "seats": int(pt["seats"]), "section_code": pt["section_code"]})

    # Validate active claims and live table sessions
    blocking_errors: list[str] = []
    affected_bookings: list[dict[str, Any]] = []

    protected_rows = (
        await session.execute(
            text(
                """
                SELECT DISTINCT c.table_id, pt.label, c.owner_type, c.owner_id
                FROM claims c
                JOIN physical_tables pt ON pt.outlet_id = c.outlet_id AND pt.id = c.table_id
                WHERE c.outlet_id = :oid AND c.active = true
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()

    for pr in protected_rows:
        claim_dt = draft_tables.get(pr["table_id"])
        if claim_dt is None or not claim_dt["active"]:
            blocking_errors.append(f"{pr['label']} ({pr['owner_type']})")
            continue
        if pr["owner_type"] in {"BOOKING", "HOLD"}:
            b = (
                await session.execute(
                    text(
                        """
                        SELECT reference_code, party_size, required_features, guest_display_name
                        FROM bookings WHERE outlet_id = :oid AND id = :bid
                        """
                    ),
                    {"oid": outlet_id, "bid": pr["owner_id"]},
                )
            ).mappings().first()
            if b is not None:
                req = set(b["required_features"] or [])
                lost_features = sorted(req - set(claim_dt["verified_features"] or []))
                if int(claim_dt["seats"]) < int(b["party_size"]):
                    blocking_errors.append(f"{pr['label']} (seats reduced below {b['party_size']})")
                if lost_features:
                    blocking_errors.append(
                        f"{pr['label']} (required feature removed: {', '.join(lost_features)})"
                    )
                affected_bookings.append(
                    {
                        "reference_code": b["reference_code"],
                        "guest_display_name": b["guest_display_name"],
                        "party_size": int(b["party_size"]),
                        "table_label": claim_dt["label"],
                    }
                )

    live_sessions = (
        await session.execute(
            text(
                """
                SELECT ts.table_id, pt.label, ts.party_size, ts.meal_stage
                FROM table_sessions ts
                JOIN physical_tables pt ON pt.outlet_id = ts.outlet_id AND pt.id = ts.table_id
                WHERE ts.outlet_id = :oid AND ts.reset_at IS NULL
                """
            ),
            {"oid": outlet_id},
        )
    ).mappings().all()
    for ls in live_sessions:
        sess_dt = draft_tables.get(ls["table_id"])
        if sess_dt is None or not sess_dt["active"]:
            blocking_errors.append(f"{ls['label']} (occupied session)")
        elif int(sess_dt["seats"]) < int(ls["party_size"]):
            blocking_errors.append(f"{ls['label']} (occupied party of {ls['party_size']} exceeds new capacity)")

    warnings: list[str] = []
    if not draft_tables:
        blocking_errors.append("Floor layout must contain at least one table.")
    if tables_removed:
        warnings.append(f"{len(tables_removed)} table(s) will be removed from live service.")
    if capacity_changes:
        warnings.append(f"{len(capacity_changes)} table(s) have updated seating capacity.")

    total_before = sum(int(t["seats"]) for t in pub_tables.values() if t["active"])
    total_after = sum(int(t["seats"]) for t in draft_tables.values() if t["active"])

    unique_blocking = sorted(set(blocking_errors))
    return {
        "draft_id": str(draft["id"]),
        "version_number": int(draft["version_number"]),
        "draft_revision": int(draft["draft_revision"] or 1),
        "published_version_number": int(pub["version_number"]) if pub else 0,
        "tables_added": tables_added,
        "tables_removed": tables_removed,
        "capacity_changes": capacity_changes,
        "section_changes": section_changes,
        "affected_bookings": affected_bookings,
        "total_seats_before": total_before,
        "total_seats_after": total_after,
        "blocking_errors": unique_blocking,
        "warnings": warnings,
        "can_publish": len(unique_blocking) == 0,
    }


async def preview_floor_publish(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="manager")
        draft_row = (
            await session.execute(
                text(
                    "SELECT id FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if draft_row is None:
            raise AppError(404, "NO_DRAFT", "No draft floor version exists to preview.")
        return await _compute_publish_preview_in_tx(
            session, outlet_id=outlet_id, draft_id=draft_row["id"]
        )


async def restore_floor_version(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    version_id: UUID,
    idempotency_key: str,
) -> CommandOutcome:
    """Copy a historical floor version into the DRAFT slot without modifying live service."""

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        src_row = (
            await session.execute(
                text(
                    "SELECT id, version_number FROM floor_versions WHERE outlet_id = :oid AND id = :vid"
                ),
                {"oid": outlet_id, "vid": version_id},
            )
        ).mappings().first()
        if src_row is None:
            raise AppError(404, "VERSION_NOT_FOUND", "Floor version not found.")

        src_data = await _load_floor_version_data(
            session, outlet_id=outlet_id, floor_version_id=version_id
        )
        draft_row = (
            await session.execute(
                text(
                    "SELECT id, version_number, draft_revision FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()

        if draft_row is None:
            max_ver = int(
                await session.scalar(
                    text("SELECT COALESCE(MAX(version_number), 0) FROM floor_versions WHERE outlet_id = :oid"),
                    {"oid": outlet_id},
                )
                or 0
            )
            draft_id = uuid4()
            ver_num = max_ver + 1
            new_drev = 1
            await session.execute(
                text(
                    """
                    INSERT INTO floor_versions (
                        id, outlet_id, version_number, status, created_by,
                        layout_metadata, draft_revision, notes
                    )
                    VALUES (:id, :oid, :ver, 'DRAFT', :by, CAST(:meta AS jsonb), :drev, :notes)
                    """
                ),
                {
                    "id": draft_id,
                    "oid": outlet_id,
                    "ver": ver_num,
                    "by": actor.user_id,
                    "meta": json.dumps(src_data["layout_metadata"]),
                    "drev": new_drev,
                    "notes": f"Restored from v{src_row['version_number']}",
                },
            )
        else:
            draft_id = draft_row["id"]
            ver_num = int(draft_row["version_number"])
            new_drev = int(draft_row["draft_revision"] or 1) + 1
            await session.execute(
                text(
                    """
                    UPDATE floor_versions
                    SET layout_metadata = CAST(:meta AS jsonb),
                        draft_revision = :drev,
                        notes = :notes
                    WHERE outlet_id = :oid AND id = :fid
                    """
                ),
                {
                    "oid": outlet_id,
                    "fid": draft_id,
                    "meta": json.dumps(src_data["layout_metadata"]),
                    "drev": new_drev,
                    "notes": f"Restored from v{src_row['version_number']}",
                },
            )

        await _write_floor_children(
            session,
            outlet_id=outlet_id,
            floor_version_id=draft_id,
            sections=src_data["sections"],
            tables=src_data["tables"],
            combinations=src_data["combinations"],
        )

        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="manager",
            action="FLOOR_VERSION_RESTORED_TO_DRAFT",
            entity_type="FLOOR_VERSION",
            entity_id=draft_id,
            reason=f"v{src_row['version_number']}",
            occurred_at=ctx.now_utc,
            metadata={"source_version_id": str(version_id), "draft_revision": new_drev},
        )
        return CommandOutcome(
            status_code=200,
            body={
                "draft_id": str(draft_id),
                "version_number": ver_num,
                "draft_revision": new_drev,
                "restored_from_version": int(src_row["version_number"]),
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="restore_floor_version",
        idempotency_key=idempotency_key,
        target_id=str(version_id),
        expected_version=None,
        payload={"version_id": str(version_id)},
        handler=_handle,
        recheck_auth=_recheck,
    )


async def publish_floor_draft(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    idempotency_key: str,
    draft_id: UUID | None = None,
    expected_draft_revision: int | None = None,
) -> CommandOutcome:
    """Publish draft floor only if NO active/future claim or live session would be stranded."""

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        draft = (
            await session.execute(
                text(
                    "SELECT id, version_number, draft_revision FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"
                ),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if draft is None:
            raise AppError(404, "NO_DRAFT", "No draft floor version exists to publish.")

        if draft_id is not None and draft["id"] != draft_id:
            raise AppError(
                409,
                "DRAFT_CONFLICT",
                "The draft you attempted to publish is no longer active. Reload before publishing.",
            )
        if expected_draft_revision is not None and int(draft["draft_revision"] or 1) != expected_draft_revision:
            raise AppError(
                409,
                "DRAFT_CONFLICT",
                "Another manager modified this draft since you saved. Preview and publish again.",
                {"current_draft_revision": int(draft["draft_revision"] or 1)},
            )

        preview = await _compute_publish_preview_in_tx(
            session, outlet_id=outlet_id, draft_id=draft["id"]
        )
        if not preview["can_publish"]:
            raise AppError(
                409,
                "FLOOR_PUBLISH_STRANDS_CLAIMS",
                "Cannot publish draft: it would remove or invalidate protected tables with active/future commitments.",
                {"stranded": preview["blocking_errors"]},
            )

        await session.execute(
            text(
                "UPDATE floor_versions SET status = 'ARCHIVED' WHERE outlet_id = :oid AND status = 'PUBLISHED'"
            ),
            {"oid": outlet_id},
        )
        await session.execute(
            text(
                """
                UPDATE floor_versions
                SET status = 'PUBLISHED', published_at = :now
                WHERE outlet_id = :oid AND id = :fid
                """
            ),
            {"oid": outlet_id, "fid": draft["id"], "now": ctx.now_utc},
        )
        rev = ctx.revision + 1
        await record_event(
            session,
            outlet_id=outlet_id,
            revision=rev,
            actor=actor,
            source="manager",
            action="FLOOR_PUBLISHED",
            entity_type="FLOOR_VERSION",
            entity_id=draft["id"],
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={
                "version_number": int(draft["version_number"]),
                "total_seats_after": preview["total_seats_after"],
            },
        )
        return CommandOutcome(
            status_code=200,
            body={
                "floor_version_id": str(draft["id"]),
                "version_number": int(draft["version_number"]),
                "status": "PUBLISHED",
                "total_seats_after": preview["total_seats_after"],
            },
            new_revision=rev,
        )

    return await execute_capacity_command(
        session,
        outlet_id=outlet_id,
        actor=actor,
        operation="publish_floor",
        idempotency_key=idempotency_key,
        target_id=str(outlet_id),
        expected_version=None,
        payload={
            "draft_id": str(draft_id) if draft_id else None,
            "expected_draft_revision": expected_draft_revision,
        },
        handler=_handle,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )
