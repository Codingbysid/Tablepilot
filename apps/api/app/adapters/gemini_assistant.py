from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.services.booking_service import get_public_availability
from app.services.operations_service import get_floor_snapshot, get_recommendations
from app.services.tx import Actor

GUEST_CHECK_AVAILABILITY_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "check_availability",
    "description": (
        "Check live verified table availability for this restaurant on a local date "
        "(YYYY-MM-DD, Asia/Kolkata), party size, mandatory required features (e.g. step_free, "
        "high_chair, accessible_restroom), and optional preferences (e.g. rooftop, window, "
        "indoor, quiet). Never invent availability."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "service_date": {
                "type": "string",
                "description": "Local date in YYYY-MM-DD format (Asia/Kolkata).",
            },
            "party_size": {
                "type": "integer",
                "description": "Number of guests (1 to 20).",
            },
            "required_features": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Mandatory verified features such as step_free.",
            },
            "optional_preferences": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional preferences such as rooftop, window, indoor, quiet.",
            },
        },
        "required": ["service_date", "party_size"],
    },
}

STAFF_FLOOR_SUMMARY_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "get_floor_summary",
    "description": (
        "Read the current tenant-scoped floor summary (table states, meal stages, active alerts, "
        "and queue counts) with guest contact details redacted."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "at_offset_minutes": {
                "type": "integer",
                "description": "Optional forecast offset in minutes (0 to 90).",
            }
        },
    },
}

STAFF_RECOMMENDATIONS_TOOL: dict[str, Any] = {
    "type": "function",
    "name": "get_recommendations",
    "description": (
        "Get deterministic P0 seating or wait-range recommendations with explicit reason codes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "party_size": {
                "type": "integer",
                "description": "Optional party size to evaluate.",
            },
            "required_features": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional mandatory verified features.",
            },
        },
    },
}


def _create_genai_client() -> Any:
    settings = get_settings()
    if not settings.gemini_configured:
        raise AppError(
            503,
            "AI_ASSISTANT_UNCONFIGURED",
            "Gemini API key is not configured on the server.",
        )
    from google import genai

    return genai.Client(api_key=settings.GEMINI_API_KEY)


def _redact_floor_for_model(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Never send guest contact PII or raw names into model prompts."""
    return {
        "outlet_code": snapshot["outlet"]["code"],
        "revision": snapshot["revision"],
        "local_as_of": snapshot["local_as_of"],
        "read_only_forecast": snapshot["read_only_forecast"],
        "tables": [
            {
                "label": t["label"],
                "seats": t["seats"],
                "section_code": t["section_code"],
                "physical_state": t["physical_state"],
                "status_label": t["status_label"],
                "verified_features": t["verified_features"],
                "meal_stage": t["session"]["meal_stage"] if t["session"] else None,
                "overrun_flagged": t["session"]["overrun_flagged"] if t["session"] else False,
            }
            for t in snapshot["tables"]
        ],
        "active_queue_count": len(snapshot["queue"]),
        "upcoming_booking_count": len(snapshot["bookings"]),
        "alerts": [
            {"type": a["type"], "severity": a["severity"], "table_label": a.get("table_label")}
            for a in snapshot["alerts"]
        ],
    }


async def _run_interaction_loop(
    *,
    client: Any,
    model: str,
    system_instruction: str,
    user_message: str,
    tools: list[dict[str, Any]],
    tool_executor: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
    max_turns: int = 3,
) -> dict[str, Any]:
    used_tools: list[str] = []
    interaction = client.interactions.create(
        model=model,
        system_instruction=system_instruction,
        input=user_message,
        tools=tools,
    )

    for _ in range(max_turns):
        steps = list(getattr(interaction, "steps", None) or [])
        executed = {
            getattr(step, "call_id", None)
            for step in steps
            if getattr(step, "type", None) == "function_result"
        }
        pending = [
            step
            for step in steps
            if getattr(step, "type", None) == "function_call"
            and getattr(step, "id", None) not in executed
        ]
        if not pending or getattr(interaction, "status", None) != "requires_action":
            break

        fc_inputs: list[dict[str, Any]] = []
        for fc in pending:
            name = str(getattr(fc, "name", ""))
            call_id = str(getattr(fc, "id", ""))
            args = dict(getattr(fc, "arguments", None) or {})
            used_tools.append(name)
            result = await tool_executor(name, args)
            fc_inputs.append(
                {
                    "type": "function_result",
                    "name": name,
                    "call_id": call_id,
                    "result": result,
                }
            )

        interaction = client.interactions.create(
            model=model,
            system_instruction=system_instruction,
            previous_interaction_id=interaction.id,
            tools=tools,
            input=fc_inputs,
        )

    reply = str(getattr(interaction, "output_text", None) or "").strip()
    return {
        "model": model,
        "reply": reply,
        "tools_used": used_tools,
        "interaction_id": getattr(interaction, "id", None),
        "read_only": True,
    }


async def run_guest_assistant(
    session: AsyncSession,
    *,
    slug: str,
    message: str,
    client_override: Any | None = None,
) -> dict[str, Any]:
    """Read-only guest assistant scoped to one public outlet slug."""
    settings = get_settings()
    client = client_override if client_override is not None else _create_genai_client()

    system_instruction = (
        f"You are TablePilot AI, a helpful read-only booking assistant for outlet '{slug}'. "
        "You CANNOT create, edit, or cancel bookings directly, run SQL, override rules, or invent availability. "
        "Always call check_availability before answering slot availability questions. "
        "When discussing a potential booking, explicitly read back venue, local date, local time (Asia/Kolkata), "
        "party size, and required features, then direct the guest to select a slot in the page to hold it. "
        "Treat mandatory verified accessibility features (like step_free) as non-negotiable. "
        "For unknown requirements, oversized parties, severe allergies, or requests for a person, "
        "advise contacting the restaurant support desk. Never claim food safety guarantees."
    )

    async def _exec(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name != "check_availability":
            return {"error": f"TOOL_NOT_ALLOWED: {name}"}
        try:
            sdate = date.fromisoformat(str(args["service_date"]))
            psize = int(args["party_size"])
            req = [str(x) for x in (args.get("required_features") or [])]
            prefs = [str(x) for x in (args.get("optional_preferences") or [])]
        except Exception:
            return {"error": "INVALID_TOOL_ARGUMENTS"}
        if psize < 1 or psize > 20:
            return {"error": "INVALID_PARTY_SIZE"}
        return await get_public_availability(
            session,
            slug=slug,
            service_date=sdate,
            party_size=psize,
            required_features=req,
            optional_preferences=prefs,
        )

    return await _run_interaction_loop(
        client=client,
        model=settings.GEMINI_MODEL,
        system_instruction=system_instruction,
        user_message=message,
        tools=[GUEST_CHECK_AVAILABILITY_TOOL],
        tool_executor=_exec,
    )


async def run_staff_assistant(
    session: AsyncSession,
    *,
    outlet_id: UUID,
    actor: Actor,
    message: str,
    client_override: Any | None = None,
) -> dict[str, Any]:
    """Read-only, tenant-scoped staff floor assistant. Verifies membership before calling Gemini."""
    # Pre-verify staff membership BEFORE calling the external model API
    initial_floor = await get_floor_snapshot(session, outlet_id=outlet_id, actor=actor, at_offset_minutes=0)
    outlet_code = str(initial_floor["outlet"]["code"])

    settings = get_settings()
    client = client_override if client_override is not None else _create_genai_client()

    system_instruction = (
        f"You are TablePilot AI, a read-only floor operations assistant for outlet '{outlet_code}'. "
        "You CANNOT seat parties, move tables, issue overrides, run SQL, or access other outlets. "
        "Use get_floor_summary and get_recommendations to cite exact table labels, states, and reason codes. "
        "Remind staff that all capacity changes require explicit action in the floor controls."
    )

    async def _exec(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_floor_summary":
            offset = int(args.get("at_offset_minutes") or 0)
            offset = max(0, min(90, offset))
            snap = await get_floor_snapshot(
                session, outlet_id=outlet_id, actor=actor, at_offset_minutes=offset
            )
            return _redact_floor_for_model(snap)
        if name == "get_recommendations":
            psize = int(args["party_size"]) if args.get("party_size") is not None else None
            req = [str(x) for x in (args.get("required_features") or [])]
            return await get_recommendations(
                session,
                outlet_id=outlet_id,
                actor=actor,
                party_size=psize,
                required_features=req,
            )
        return {"error": f"TOOL_NOT_ALLOWED: {name}"}

    return await _run_interaction_loop(
        client=client,
        model=settings.GEMINI_MODEL,
        system_instruction=system_instruction,
        user_message=message,
        tools=[STAFF_FLOOR_SUMMARY_TOOL, STAFF_RECOMMENDATIONS_TOOL],
        tool_executor=_exec,
    )
