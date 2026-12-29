from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from app.adapters.db import get_session_factory, set_tenant_context
from app.adapters.sse import broker
from app.api.v1.auth import require_booking_actor, require_staff_actor
from app.core.errors import AppError
from app.services.booking_service import verify_staff_membership
from app.services.tx import Actor

router = APIRouter(tags=["events"])


@router.get("/outlets/{outlet_id}/events")
async def outlet_events_stream(
    outlet_id: UUID,
    request: Request,
    actor: Actor = Depends(require_staff_actor),
) -> StreamingResponse:
    # Release the pooled connection before streaming; SSE otherwise holds it for the whole shift.
    factory = get_session_factory()
    async with factory() as db:
        async with db.begin():
            await set_tenant_context(db, outlet_id)
            await verify_staff_membership(db, actor, outlet_id, min_role="cleaner")
            rev = int(
                await db.scalar(
                    text("SELECT revision FROM outlet_state WHERE outlet_id = :oid"),
                    {"oid": outlet_id},
                )
                or 0
            )

    queue = broker.subscribe(outlet_id)

    async def _gen() -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        last_check = loop.time()
        try:
            yield f"data: {json.dumps({'type': 'connected', 'revision': rev})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    parsed = json.loads(msg)
                    if parsed.get("type") == "revocation_check":
                        target_uid = str(parsed.get("user_id") or "")
                        if target_uid in {actor.user_id, "*"}:
                            last_check = loop.time()
                            try:
                                async with factory() as check_db:
                                    async with check_db.begin():
                                        await set_tenant_context(check_db, outlet_id)
                                        await verify_staff_membership(
                                            check_db, actor, outlet_id, min_role="cleaner"
                                        )
                            except AppError:
                                yield f"event: revoked\ndata: {json.dumps({'reason': 'session_revoked'})}\n\n"
                                break
                        continue
                    yield f"data: {msg}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
                if loop.time() - last_check >= 30.0:
                    last_check = loop.time()
                    try:
                        async with factory() as check_db:
                            async with check_db.begin():
                                await set_tenant_context(check_db, outlet_id)
                                await verify_staff_membership(check_db, actor, outlet_id, min_role="cleaner")
                    except AppError:
                        yield f"event: revoked\ndata: {json.dumps({'reason': 'session_revoked'})}\n\n"
                        break
        finally:
            broker.unsubscribe(outlet_id, queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/guest/events")
async def guest_events_stream(
    request: Request,
    actor: Actor = Depends(require_booking_actor),
) -> StreamingResponse:
    if actor.outlet_id is None:
        raise AppError(401, "UNAUTHORIZED", "Missing guest outlet scope.")
    oid = actor.outlet_id
    factory = get_session_factory()
    async with factory() as db:
        async with db.begin():
            await set_tenant_context(db, oid)
            rev = int(
                await db.scalar(
                    text("SELECT revision FROM outlet_state WHERE outlet_id = :oid"),
                    {"oid": oid},
                )
                or 0
            )

    queue = broker.subscribe(oid)

    async def _gen() -> AsyncGenerator[str, None]:
        try:
            yield f"data: {json.dumps({'type': 'connected', 'revision': rev})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    # Only send generic revision hint, never other party data
                    data = json.loads(msg)
                    yield f"data: {json.dumps({'type': 'refresh', 'revision': data.get('revision')})}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(oid, queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
