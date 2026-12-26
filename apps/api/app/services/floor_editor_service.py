from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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


async def save_floor_draft(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    sections: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    combinations: list[dict[str, Any]],
    idempotency_key: str,
) -> CommandOutcome:
    """Validate and save a floor draft (F01). Rejects duplicate labels and invalid combinations."""

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        # Validate sections
        sec_codes = [str(s["code"]).strip().upper() for s in sections]
        if not sec_codes:
            raise AppError(422, "INVALID_FLOOR", "At least one section is required.")
        if len(sec_codes) != len(set(sec_codes)):
            raise AppError(422, "DUPLICATE_SECTION", "Duplicate section codes are not allowed.")

        # Validate table labels (must be unique across the floor)
        labels = [str(t["label"]).strip().upper() for t in tables]
        if len(labels) != len(set(labels)):
            raise AppError(
                422,
                "DUPLICATE_TABLE_LABEL",
                "Duplicate table labels are not allowed within a floor.",
            )
        for t in tables:
            if int(t["seats"]) <= 0:
                raise AppError(422, "INVALID_SEATS", f"Table {t['label']} must have at least 1 seat.")
            if str(t["section_code"]).strip().upper() not in sec_codes:
                raise AppError(422, "UNKNOWN_SECTION", f"Unknown section '{t['section_code']}' for table {t['label']}.")

        # Validate combinations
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

        # Find or create DRAFT floor_version
        draft_row = (
            await session.execute(
                text("SELECT id, version_number FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"),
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
            await session.execute(
                text(
                    """
                    INSERT INTO floor_versions (id, outlet_id, version_number, status, created_by)
                    VALUES (:id, :oid, :ver, 'DRAFT', :by)
                    """
                ),
                {"id": draft_id, "oid": outlet_id, "ver": ver_num, "by": actor.user_id},
            )
        else:
            draft_id = draft_row["id"]
            ver_num = int(draft_row["version_number"])
            # Clear prior draft children
            await session.execute(
                text(
                    """
                    DELETE FROM combination_members
                    WHERE outlet_id = :oid AND combination_id IN (
                        SELECT id FROM combinations WHERE outlet_id = :oid AND floor_version_id = :fid
                    )
                    """
                ),
                {"oid": outlet_id, "fid": draft_id},
            )
            await session.execute(
                text("DELETE FROM combinations WHERE outlet_id = :oid AND floor_version_id = :fid"),
                {"oid": outlet_id, "fid": draft_id},
            )
            await session.execute(
                text("DELETE FROM tables WHERE outlet_id = :oid AND floor_version_id = :fid"),
                {"oid": outlet_id, "fid": draft_id},
            )
            await session.execute(
                text("DELETE FROM sections WHERE outlet_id = :oid AND floor_version_id = :fid"),
                {"oid": outlet_id, "fid": draft_id},
            )

        # Insert sections
        sec_id_by_code: dict[str, UUID] = {}
        for idx, s in enumerate(sections):
            scode = str(s["code"]).strip().upper()
            sid = uuid4()
            sec_id_by_code[scode] = sid
            await session.execute(
                text(
                    """
                    INSERT INTO sections (id, outlet_id, floor_version_id, code, name, min_coverage, sort_order)
                    VALUES (:id, :oid, :fid, :code, :name, :mc, :ord)
                    """
                ),
                {
                    "id": sid,
                    "oid": outlet_id,
                    "fid": draft_id,
                    "code": scode,
                    "name": str(s["name"]).strip(),
                    "mc": int(s.get("min_coverage", 1)),
                    "ord": idx + 1,
                },
            )

        # Reuse existing physical_table_ids by label or provided id
        existing_pt = {
            r["label"].upper(): r["id"]
            for r in (
                await session.execute(
                    text("SELECT id, label FROM physical_tables WHERE outlet_id = :oid"),
                    {"oid": outlet_id},
                )
            ).mappings().all()
        }
        pt_id_by_label: dict[str, UUID] = {}
        for t in tables:
            label = str(t["label"]).strip().upper()
            pid = (
                UUID(str(t["physical_table_id"]))
                if t.get("physical_table_id")
                else existing_pt.get(label)
            )
            if pid is None:
                pid = uuid4()
                await session.execute(
                    text("INSERT INTO physical_tables (outlet_id, id, label) VALUES (:oid, :pid, :label)"),
                    {"oid": outlet_id, "pid": pid, "label": label},
                )
            else:
                exists_pid = await session.scalar(
                    text("SELECT 1 FROM physical_tables WHERE outlet_id = :oid AND id = :pid"),
                    {"oid": outlet_id, "pid": pid},
                )
                if not exists_pid:
                    await session.execute(
                        text("INSERT INTO physical_tables (outlet_id, id, label) VALUES (:oid, :pid, :label)"),
                        {"oid": outlet_id, "pid": pid, "label": label},
                    )
            pt_id_by_label[label] = pid

            await session.execute(
                text(
                    """
                    INSERT INTO tables (
                        id, outlet_id, floor_version_id, physical_table_id, section_id,
                        label, seats, x, y, width, height, verified_features, optional_attributes, active
                    ) VALUES (
                        :id, :oid, :fid, :pid, :sid,
                        :label, :seats, :x, :y, :w, :h, CAST(:vf AS jsonb), CAST(:oa AS jsonb), :active
                    )
                    """
                ),
                {
                    "id": uuid4(),
                    "oid": outlet_id,
                    "fid": draft_id,
                    "pid": pid,
                    "sid": sec_id_by_code[str(t["section_code"]).strip().upper()],
                    "label": label,
                    "seats": int(t["seats"]),
                    "x": int(t.get("x", 40)),
                    "y": int(t.get("y", 40)),
                    "w": int(t.get("width", 100)),
                    "h": int(t.get("height", 80)),
                    "vf": json.dumps(list(t.get("verified_features") or [])),
                    "oa": json.dumps(list(t.get("optional_attributes") or [])),
                    "active": bool(t.get("active", True)),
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
                    "fid": draft_id,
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
            metadata={"version_number": ver_num, "tables": len(tables), "combinations": len(combinations)},
        )
        return CommandOutcome(
            status_code=200,
            body={
                "draft_id": str(draft_id),
                "version_number": ver_num,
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
        payload={"sections": sections, "tables": tables, "combinations": combinations},
        handler=_handle,
        recheck_auth=_recheck,
    )


async def publish_floor_draft(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    idempotency_key: str,
) -> CommandOutcome:
    """Publish draft floor only if NO active/future claim or live session would be stranded."""

    async def _recheck(s: AsyncSession, a: Actor, o: UUID) -> None:
        await verify_staff_membership(s, a, o, min_role="manager")

    async def _handle(ctx: CommandContext) -> CommandOutcome:
        draft = (
            await session.execute(
                text("SELECT id, version_number FROM floor_versions WHERE outlet_id = :oid AND status = 'DRAFT' LIMIT 1"),
                {"oid": outlet_id},
            )
        ).mappings().first()
        if draft is None:
            raise AppError(404, "NO_DRAFT", "No draft floor version exists to publish.")

        draft_id = draft["id"]
        draft_tables = {
            r["physical_table_id"]: r
            for r in (
                await session.execute(
                    text(
                        """
                        SELECT physical_table_id, label, seats, verified_features, active
                        FROM tables
                        WHERE outlet_id = :oid AND floor_version_id = :fid
                        """
                    ),
                    {"oid": outlet_id, "fid": draft_id},
                )
            ).mappings().all()
        }

        # Check all active claims (bookings/holds/offers/visits)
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

        stranded: list[str] = []
        for pr in protected_rows:
            dt = draft_tables.get(pr["table_id"])
            if dt is None or not dt["active"]:
                stranded.append(f"{pr['label']} ({pr['owner_type']})")
                continue
            if pr["owner_type"] in {"BOOKING", "HOLD"}:
                b = (
                    await session.execute(
                        text("SELECT party_size, required_features FROM bookings WHERE outlet_id = :oid AND id = :bid"),
                        {"oid": outlet_id, "bid": pr["owner_id"]},
                    )
                ).mappings().first()
                if b is not None:
                    if int(dt["seats"]) < int(b["party_size"]):
                        stranded.append(f"{pr['label']} (seats reduced below {b['party_size']})")
                    req = set(b["required_features"] or [])
                    if not req.issubset(set(dt["verified_features"] or [])):
                        stranded.append(f"{pr['label']} (required feature removed)")

        if stranded:
            raise AppError(
                409,
                "FLOOR_PUBLISH_STRANDS_CLAIMS",
                "Cannot publish draft: it would remove or invalidate protected tables with active/future commitments.",
                {"stranded": sorted(set(stranded))},
            )

        # Archive old published version and promote draft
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
            {"oid": outlet_id, "fid": draft_id, "now": ctx.now_utc},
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
            entity_id=draft_id,
            reason=None,
            occurred_at=ctx.now_utc,
            metadata={"version_number": int(draft["version_number"])},
        )
        return CommandOutcome(
            status_code=200,
            body={
                "floor_version_id": str(draft_id),
                "version_number": int(draft["version_number"]),
                "status": "PUBLISHED",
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
        payload={},
        handler=_handle,
        recheck_auth=_recheck,
        on_commit_notify=notify_outlet_revision,
    )
