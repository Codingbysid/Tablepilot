from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.channels import WhatsAppInboundMessage
from app.adapters.db import set_tenant_context
from app.adapters.sse import notify_outlet_revision
from app.adapters.whatsapp import hash_phone, mask_phone_ref, send_whatsapp_message
from app.core.clock import effective_now_utc, format_local_12h
from app.core.config import get_settings
from app.core.errors import AppError
from app.services.booking_service import (
    confirm_guest_hold,
    create_guest_hold,
    get_public_availability,
    resolve_outlet_by_slug,
    verify_staff_membership,
)
from app.services.operations_service import join_public_queue
from app.services.tx import Actor, record_event

IST = ZoneInfo("Asia/Kolkata")
OPT_OUT_WORDS = {"stop", "unsubscribe", "opt out", "optout", "cancel updates"}
AFFIRM_WORDS = {"yes", "y", "confirm", "confirmed", "ok", "haan", "ha"}
HUMAN_WORDS = {"human", "manager", "host", "person", "staff", "call me"}
ALLERGY_WORDS = {"allergy", "allergic", "peanut", "shellfish", "nut", "gluten", "celiac", "anaphylaxis"}


def _parse_booking_intent(text_body: str, default_date: date) -> dict[str, Any] | None:
    low = text_body.lower()
    # Match party size: "for 4", "4 people", "4 guests", "party of 4"
    m_size = re.search(r"(?:for|party of)\s+(\d{1,2})|(\d{1,2})\s+(?:people|guests|pax|persons)", low)
    if not m_size:
        return None
    party_size = int(m_size.group(1) or m_size.group(2))

    # Match date YYYY-MM-DD
    m_date = re.search(r"(202\d-\d{2}-\d{2})", low)
    sdate = date.fromisoformat(m_date.group(1)) if m_date else default_date

    # Match time HH:MM or H pm/am
    m_time24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", low)
    m_time12 = re.search(r"\b(1[0-2]|0?[1-9])\s*(am|pm)\b", low)
    hour: int | None = None
    minute = 0
    if m_time24:
        hour = int(m_time24.group(1))
        minute = int(m_time24.group(2))
    elif m_time12:
        h = int(m_time12.group(1))
        ampm = m_time12.group(2)
        if ampm == "pm" and h != 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        hour = h
    if hour is None:
        return None

    req: list[str] = []
    if "step-free" in low or "step free" in low or "step_free" in low or "wheelchair" in low:
        req.append("step_free")
    if "high chair" in low or "highchair" in low or "high_chair" in low:
        req.append("high_chair")

    prefs: list[str] = []
    for p in ("rooftop", "window", "indoor", "quiet"):
        if p in low:
            prefs.append(p)

    # Extract name after "name" if provided
    m_name = re.search(r"name\s+(?:is\s+)?([a-zA-Z][a-zA-Z\s]{1,30})", text_body, re.IGNORECASE)
    guest_name = m_name.group(1).strip() if m_name else "WhatsApp Guest"

    return {
        "service_date": sdate,
        "hour": hour,
        "minute": minute,
        "party_size": party_size,
        "required_features": req,
        "optional_preferences": prefs,
        "guest_name": guest_name,
    }


async def _escalate_thread(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    thread_id: str,
    reason: str,
    captured_context: dict[str, Any],
    now_utc: datetime,
) -> None:
    state = (
        await session.execute(
            text("SELECT revision FROM outlet_state WHERE outlet_id = :oid FOR UPDATE"),
            {"oid": outlet_id},
        )
    ).mappings().one()
    rev = int(state["revision"]) + 1
    await session.execute(
        text(
            """
            UPDATE whatsapp_threads
            SET escalated = true,
                escalation_reason = :reason,
                captured_context = CAST(:ctx AS jsonb),
                last_message_at = :now
            WHERE outlet_id = :oid AND thread_id = :tid
            """
        ),
        {
            "oid": outlet_id,
            "tid": thread_id,
            "reason": reason,
            "ctx": json.dumps(captured_context, default=str),
            "now": now_utc,
        },
    )
    await session.execute(
        text("UPDATE outlet_state SET revision = :rev, updated_at = :now WHERE outlet_id = :oid"),
        {"oid": outlet_id, "rev": rev, "now": now_utc},
    )
    await record_event(
        session,
        outlet_id=outlet_id,
        revision=rev,
        actor=Actor(user_id="system:whatsapp", role="system", outlet_id=outlet_id),
        source="whatsapp",
        action="WHATSAPP_ESCALATED",
        entity_type="WHATSAPP_THREAD",
        entity_id=None,
        reason=reason,
        occurred_at=now_utc,
        metadata={"thread_id": thread_id},
    )


async def handle_inbound_whatsapp(
    session: AsyncSession,
    *,
    msg: WhatsAppInboundMessage,
    force_fake_parser: bool = False,
) -> dict[str, Any]:
    """Process one inbound WhatsApp message with deduplication, opt-out, read-back, and escalation."""
    outlet = await resolve_outlet_by_slug(session, msg.outlet_slug)
    oid: UUID = outlet["id"]
    outlet_code = str(outlet["code"])
    outlet_name = str(outlet["name"])
    phone_hash = hash_phone(msg.from_phone_e164)
    phone_ref = mask_phone_ref(msg.from_phone_e164)
    thread_id = f"wa:{phone_hash[:16]}"
    payload_hash = hashlib.sha256(msg.text.encode("utf-8")).hexdigest()

    async with session.begin():
        await set_tenant_context(session, oid)
        state_row = (
            await session.execute(
                text("SELECT demo_clock_utc, revision FROM outlet_state WHERE outlet_id = :oid"),
                {"oid": oid},
            )
        ).mappings().one()
        now_utc = effective_now_utc(state_row["demo_clock_utc"])
        current_rev = int(state_row["revision"])

        # 1. Deduplicate webhook retries
        dup = await session.scalar(
            text(
                """
                SELECT 1 FROM provider_webhooks
                WHERE outlet_id = :oid AND provider = 'whatsapp' AND provider_event_id = :eid
                """
            ),
            {"oid": oid, "eid": msg.provider_message_id},
        )
        if dup is not None:
            return {"status": "DUPLICATE_IGNORED", "provider_message_id": msg.provider_message_id}

        await session.execute(
            text(
                """
                INSERT INTO provider_webhooks (id, outlet_id, provider, provider_event_id, payload_hash, received_at)
                VALUES (:id, :oid, 'whatsapp', :eid, :ph, :now)
                """
            ),
            {
                "id": uuid4(),
                "oid": oid,
                "eid": msg.provider_message_id,
                "ph": payload_hash,
                "now": now_utc,
            },
        )

        # Ensure thread exists
        thread = (
            await session.execute(
                text("SELECT * FROM whatsapp_threads WHERE outlet_id = :oid AND thread_id = :tid"),
                {"oid": oid, "tid": thread_id},
            )
        ).mappings().first()
        if thread is None:
            await session.execute(
                text(
                    """
                    INSERT INTO whatsapp_threads (
                        id, outlet_id, thread_id, guest_phone_ref, state_json, last_message_at
                    ) VALUES (:id, :oid, :tid, :pref, '{}'::jsonb, :now)
                    """
                ),
                {"id": uuid4(), "oid": oid, "tid": thread_id, "pref": phone_ref, "now": now_utc},
            )
            t_state: dict[str, Any] = {}
            pending_hold_id: UUID | None = None
        else:
            t_state = dict(thread["state_json"] or {})
            pending_hold_id = thread["pending_hold_id"]

        # Record inbound message
        await session.execute(
            text(
                """
                INSERT INTO whatsapp_messages (
                    id, outlet_id, thread_id, direction, provider_message_id, body, delivery_status, created_at
                ) VALUES (:id, :oid, :tid, 'INBOUND', :pmid, :body, 'RECEIVED', :now)
                """
            ),
            {
                "id": uuid4(),
                "oid": oid,
                "tid": thread_id,
                "pmid": msg.provider_message_id,
                "body": msg.text,
                "now": now_utc,
            },
        )

        # Ensure consent row exists
        await session.execute(
            text(
                """
                INSERT INTO channel_consents (id, outlet_id, phone_hash, channel, opted_in, updated_at)
                VALUES (:id, :oid, :ph, 'whatsapp', true, :now)
                ON CONFLICT (outlet_id, phone_hash, channel) DO NOTHING
                """
            ),
            {"id": uuid4(), "oid": oid, "ph": phone_hash, "now": now_utc},
        )

    cleaned = msg.text.strip()
    low = cleaned.lower()
    reply_text = ""
    outcome_status = "REPLIED"
    booking_ref: str | None = None
    settings = get_settings()

    # 2. Immediate STOP / opt-out handling
    if low in OPT_OUT_WORDS:
        async with session.begin():
            await set_tenant_context(session, oid)
            await session.execute(
                text(
                    """
                    UPDATE channel_consents
                    SET opted_in = false, opted_out_at = :now, updated_at = :now
                    WHERE outlet_id = :oid AND phone_hash = :ph AND channel = 'whatsapp'
                    """
                ),
                {"oid": oid, "ph": phone_hash, "now": now_utc},
            )
            reply_text = (
                f"You have been opted out of WhatsApp updates from {outlet_name}. "
                "You can still book anytime on our web page."
            )
            await send_whatsapp_message(
                session,
                outlet_id=oid,
                thread_id=thread_id,
                to_phone_e164=msg.from_phone_e164,
                body=reply_text,
                delivery_key=f"optout:{msg.provider_message_id}",
                now_utc=now_utc,
                bypass_opt_out=True,
                current_revision=current_rev,
            )
        return {"status": "OPTED_OUT", "thread_id": thread_id, "reply": reply_text}

    # 3. Check explicit affirmative reply to pending read-back hold
    if pending_hold_id is not None and t_state.get("awaiting_confirmation") and low in AFFIRM_WORDS:
        guest_name = str(t_state.get("guest_name") or "WhatsApp Guest")
        actor = Actor(
            user_id=f"whatsapp:{phone_hash[:12]}",
            role="guest",
            outlet_id=oid,
            grant_resource_type="BOOKING",
            grant_resource_id=pending_hold_id,
        )
        try:
            conf = await confirm_guest_hold(
                session,
                booking_id=pending_hold_id,
                actor=actor,
                guest_display_name=guest_name,
                contact_method="whatsapp",
                contact_value=msg.from_phone_e164,
                service_notes=t_state.get("service_notes"),
                idempotency_key=f"wa-conf-{msg.provider_message_id}",
            )
            booking_ref = str(conf.body["reference_code"])
            reply_text = (
                f"Confirmed! Your reservation reference is {booking_ref} at {outlet_name} "
                f"for {conf.body['party_size']} guests on {conf.body['service_date']}. "
                "No food safety guarantee is implied by any notes."
            )
            outcome_status = "BOOKING_CONFIRMED"
            async with session.begin():
                await set_tenant_context(session, oid)
                await session.execute(
                    text(
                        """
                        UPDATE whatsapp_threads
                        SET pending_hold_id = NULL,
                            state_json = CAST(:st AS jsonb),
                            last_message_at = :now
                        WHERE outlet_id = :oid AND thread_id = :tid
                        """
                    ),
                    {
                        "oid": oid,
                        "tid": thread_id,
                        "st": json.dumps({"last_confirmed_ref": booking_ref}),
                        "now": now_utc,
                    },
                )
        except AppError as exc:
            reply_text = f"Sorry, that hold could not be confirmed: {exc.message} Replying to connect you with our host."
            outcome_status = "ESCALATED"
            async with session.begin():
                await set_tenant_context(session, oid)
                await _escalate_thread(
                    session,
                    outlet_id=oid,
                    thread_id=thread_id,
                    reason=exc.code,
                    captured_context={"pending_hold_id": str(pending_hold_id), "message": cleaned},
                    now_utc=now_utc,
                )

    # 4. Human handoff or severe allergy note -> escalate immediately
    elif any(w in low for w in HUMAN_WORDS) or any(w in low for w in ALLERGY_WORDS):
        reason = "ALLERGY_NEEDS_STAFF_REVIEW" if any(w in low for w in ALLERGY_WORDS) else "GUEST_REQUESTED_HUMAN"
        reply_text = (
            f"I've shared your message with the host desk at {outlet_name} for personal follow-up. "
            "We never confirm severe allergy safety automatically."
        )
        outcome_status = "ESCALATED"
        async with session.begin():
            await set_tenant_context(session, oid)
            await _escalate_thread(
                session,
                outlet_id=oid,
                thread_id=thread_id,
                reason=reason,
                captured_context={"message": cleaned, "phone_ref": phone_ref},
                now_utc=now_utc,
            )

    # 5. Deterministic waitlist request
    elif "waitlist" in low or "queue" in low:
        m_size = re.search(r"(\d{1,2})", low)
        psize = int(m_size.group(1)) if m_size else 2
        q_out = await join_public_queue(
            session,
            slug=msg.outlet_slug,
            guest_display_name="WhatsApp Walk-in",
            contact_method="whatsapp",
            contact_value=msg.from_phone_e164,
            party_size=max(1, min(12, psize)),
            required_features=["step_free"] if "step" in low else [],
            optional_preferences=[],
            service_notes=None,
            idempotency_key=f"wa-q-{msg.provider_message_id}",
        )
        w_lo = q_out.body.get("wait_low_minutes")
        w_hi = q_out.body.get("wait_high_minutes")
        if w_lo is not None and w_hi is not None:
            reply_text = f"Added to {outlet_name} waitlist (ref {q_out.body['reference_code']}). Current estimate: {w_lo}–{w_hi} min."
        else:
            reply_text = f"Added to {outlet_name} waitlist (ref {q_out.body['reference_code']}). Host checking exact wait time."
        outcome_status = "WAITLIST_JOINED"

    # 6. Structured booking intent -> check availability + create hold + EXPLICIT READ-BACK
    else:
        parsed = _parse_booking_intent(cleaned, now_utc.astimezone(IST).date())
        if parsed is not None:
            sdate: date = parsed["service_date"]
            slot_dt = datetime(
                sdate.year, sdate.month, sdate.day, parsed["hour"], parsed["minute"], tzinfo=IST
            )
            slot_utc = slot_dt.astimezone(UTC)
            try:
                # Always verify availability via the deterministic planner first
                avail = await get_public_availability(
                    session,
                    slug=msg.outlet_slug,
                    service_date=sdate,
                    party_size=parsed["party_size"],
                    required_features=parsed["required_features"],
                    optional_preferences=parsed["optional_preferences"],
                )
                target_hhmm = f"{parsed['hour']:02d}:{parsed['minute']:02d}"
                slot_exists = any(s["local_time"] == target_hhmm for s in avail.get("slots", []))
                if not slot_exists:
                    raise AppError(409, "SLOT_UNAVAILABLE", "Requested time is unavailable.")

                hold_out = await create_guest_hold(
                    session,
                    slug=msg.outlet_slug,
                    start_utc=slot_utc,
                    party_size=parsed["party_size"],
                    required_features=parsed["required_features"],
                    optional_preferences=parsed["optional_preferences"],
                    service_notes=None,
                    idempotency_key=f"wa-hold-{msg.provider_message_id}",
                    actor_key=phone_hash[:12],
                    source="WHATSAPP",
                )
                hold_id = UUID(str(hold_out.body["id"]))
                req_label = ", ".join(parsed["required_features"]) if parsed["required_features"] else "standard seating"
                local_lbl = format_local_12h(slot_utc, "Asia/Kolkata")
                reply_text = (
                    f"I have held a table pending your confirmation. Please confirm these details:\n"
                    f"• Venue: {outlet_name} ({outlet_code})\n"
                    f"• Date: {sdate.isoformat()}\n"
                    f"• Time: {local_lbl} IST\n"
                    f"• Party size: {parsed['party_size']} guests\n"
                    f"• Verified requirements: {req_label}\n"
                    f"Reply YES to confirm this reservation (hold expires in 3 minutes)."
                )
                outcome_status = "AWAITING_CONFIRMATION"
                new_state = {
                    "awaiting_confirmation": True,
                    "guest_name": parsed["guest_name"],
                    "required_features": parsed["required_features"],
                    "service_date": sdate.isoformat(),
                    "local_time": local_lbl,
                    "party_size": parsed["party_size"],
                }
                async with session.begin():
                    await set_tenant_context(session, oid)
                    await session.execute(
                        text(
                            """
                            UPDATE whatsapp_threads
                            SET pending_hold_id = :hid,
                                state_json = CAST(:st AS jsonb),
                                last_message_at = :now
                            WHERE outlet_id = :oid AND thread_id = :tid
                            """
                        ),
                        {"oid": oid, "tid": thread_id, "hid": hold_id, "st": json.dumps(new_state), "now": now_utc},
                    )
            except AppError as exc:
                reply_text = (
                    f"That slot isn't available right now ({exc.message}). "
                    "I have notified the host desk with your request so they can offer alternatives."
                )
                outcome_status = "ESCALATED"
                async with session.begin():
                    await set_tenant_context(session, oid)
                    await _escalate_thread(
                        session,
                        outlet_id=oid,
                        thread_id=thread_id,
                        reason=exc.code,
                        captured_context={"message": cleaned, "parsed": {**parsed, "service_date": sdate.isoformat()}},
                        now_utc=now_utc,
                    )
        else:
            # Optional live Gemini phrasing for unclear message (never invents availability!)
            if not force_fake_parser and settings.PROVIDER_MODE == "live" and settings.gemini_configured:
                try:
                    from app.adapters.gemini_assistant import run_guest_assistant

                    ai_res = await run_guest_assistant(session, slug=msg.outlet_slug, message=cleaned)
                    reply_text = ai_res["reply"] or "I've escalated your message to our host team for assistance."
                except Exception:
                    reply_text = "I didn't catch the exact date, time, or party size. I've escalated this to our host desk."
            else:
                reply_text = (
                    f"I couldn't confirm availability from '{cleaned}'. "
                    "Please share party size, date (YYYY-MM-DD), and time (e.g. 'Book for 4 on 2027-01-09 at 21:30'), "
                    "or our host desk will follow up."
                )
            outcome_status = "ESCALATED"
            async with session.begin():
                await set_tenant_context(session, oid)
                await _escalate_thread(
                    session,
                    outlet_id=oid,
                    thread_id=thread_id,
                    reason="UNCLEAR_INTENT",
                    captured_context={"message": cleaned},
                    now_utc=now_utc,
                )

    # 7. Deliver reply through consent-aware, usage-cap-enforced sender
    async with session.begin():
        await set_tenant_context(session, oid)
        send_res = await send_whatsapp_message(
            session,
            outlet_id=oid,
            thread_id=thread_id,
            to_phone_e164=msg.from_phone_e164,
            body=reply_text,
            delivery_key=f"reply:{msg.provider_message_id}",
            now_utc=now_utc,
            current_revision=current_rev,
        )

    await notify_outlet_revision(oid, current_rev + 1)
    return {
        "status": outcome_status,
        "thread_id": thread_id,
        "reply": reply_text,
        "delivery_status": send_res.status,
        "reference_code": booking_ref,
    }


async def get_whatsapp_dashboard(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
) -> dict[str, Any]:
    async with session.begin():
        await set_tenant_context(session, outlet_id)
        await verify_staff_membership(session, actor, outlet_id, min_role="host")
        state = (
            await session.execute(
                text("SELECT demo_clock_utc FROM outlet_state WHERE outlet_id = :oid"),
                {"oid": outlet_id},
            )
        ).mappings().one()
        now_utc = effective_now_utc(state["demo_clock_utc"])
        period_month = now_utc.strftime("%Y-%m")

        cap = (
            await session.execute(
                text(
                    """
                    SELECT limit_count, used_count, period_month
                    FROM channel_usage_caps
                    WHERE outlet_id = :oid AND channel = 'whatsapp' AND period_month = :pm
                    """
                ),
                {"oid": outlet_id, "pm": period_month},
            )
        ).mappings().first()

        opted_in_cnt = int(
            await session.scalar(
                text(
                    "SELECT count(*) FROM channel_consents WHERE outlet_id = :oid AND channel = 'whatsapp' AND opted_in = true"
                ),
                {"oid": outlet_id},
            )
            or 0
        )
        opted_out_cnt = int(
            await session.scalar(
                text(
                    "SELECT count(*) FROM channel_consents WHERE outlet_id = :oid AND channel = 'whatsapp' AND opted_in = false"
                ),
                {"oid": outlet_id},
            )
            or 0
        )
        threads = [
            {
                "thread_id": r["thread_id"],
                "guest_phone_ref": r["guest_phone_ref"],
                "escalated": bool(r["escalated"]),
                "escalation_reason": r["escalation_reason"],
                "captured_context": r["captured_context"],
                "awaiting_confirmation": bool((r["state_json"] or {}).get("awaiting_confirmation")),
                "last_message_at": r["last_message_at"].isoformat(),
            }
            for r in (
                await session.execute(
                    text(
                        """
                        SELECT thread_id, guest_phone_ref, escalated, escalation_reason,
                               captured_context, state_json, last_message_at
                        FROM whatsapp_threads
                        WHERE outlet_id = :oid
                        ORDER BY last_message_at DESC
                        LIMIT 20
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
        ]
        messages = [
            {
                "thread_id": r["thread_id"],
                "direction": r["direction"],
                "body": r["body"],
                "delivery_status": r["delivery_status"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in (
                await session.execute(
                    text(
                        """
                        SELECT thread_id, direction, body, delivery_status, created_at
                        FROM whatsapp_messages
                        WHERE outlet_id = :oid
                        ORDER BY created_at DESC
                        LIMIT 30
                        """
                    ),
                    {"oid": outlet_id},
                )
            ).mappings().all()
        ]

    return {
        "period_month": period_month,
        "usage_cap": {
            "limit_count": int(cap["limit_count"]) if cap else 0,
            "used_count": int(cap["used_count"]) if cap else 0,
        },
        "consents": {"opted_in": opted_in_cnt, "opted_out": opted_out_cnt},
        "threads": threads,
        "escalated_count": sum(1 for t in threads if t["escalated"]),
        "messages": list(reversed(messages)),
    }
