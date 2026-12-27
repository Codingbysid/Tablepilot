"""Repeatable R6.1 vs compatible FIFO vs R7 allocation comparison.

Uses the deterministic dinner fixture and a fixed seed. Results are measurements,
not claims of field improvement.
"""

from __future__ import annotations

import json
import random
import time
from datetime import timedelta
from uuid import uuid4

from test_tablepilot_floor import dinner

from app.domain.operational_decisions import OperationalParty, compute_queue_decisions
from app.domain.planner import build_planning_window, evaluate_candidates


def _party(size: int, waited: int, now) -> OperationalParty:
    return OperationalParty(
        party_id=uuid4(),
        kind="QUEUE",
        party_size=size,
        required_features=(),
        optional_preferences=(),
        state="WAITING",
        joined_at=now - timedelta(minutes=waited),
        created_at=now - timedelta(minutes=waited),
    )


def _r61_choice(snapshot, party: OperationalParty):
    window = build_planning_window(snapshot.as_of_utc, snapshot.policy)
    plan = evaluate_candidates(
        snapshot,
        party_size=party.party_size,
        window=window,
        immediate=True,
        check_service_hours=True,
    )
    return plan.feasible[0] if plan.feasible else None


def run(seed: int = 7) -> dict:
    rng = random.Random(seed)
    snap = dinner()
    parties = [_party(rng.choice([2, 2, 4, 4, 6]), waited, snap.as_of_utc) for waited in (30, 22, 14, 9, 4)]
    started = time.perf_counter()
    r7 = compute_queue_decisions(snap, parties, now=snap.as_of_utc)
    r7_ms = (time.perf_counter() - started) * 1000

    fifo_ready = []
    r61_ready = []
    r7_ready = []
    for party in parties:
        choice = _r61_choice(snap, party)
        if choice:
            r61_ready.append(str(party.party_id))
        decision = r7[str(party.party_id)]
        if decision.status == "READY_NOW":
            r7_ready.append(str(party.party_id))
        earlier = [p for p in parties if p.joined_at < party.joined_at and p.party_size <= party.party_size]
        if choice and not earlier:
            fifo_ready.append(str(party.party_id))

    return {
        "seed": seed,
        "parties": len(parties),
        "r61_immediately_feasible": len(r61_ready),
        "compatible_fifo_ready": len(fifo_ready),
        "r7_ready_now": len(r7_ready),
        "r7_runtime_ms": round(r7_ms, 3),
        "note": "Fixture comparison only. Not evidence of live-restaurant improvement.",
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
