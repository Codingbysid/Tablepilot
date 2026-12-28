from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from statistics import median
from typing import Any


@dataclass(frozen=True)
class SectionStaffState:
    section_code: str
    workload_points: int
    assigned_servers: int
    eligible_donors: int
    min_coverage: int
    active: bool = True


def compute_staffing_recommendations(
    sections: list[SectionStaffState],
    *,
    points_per_server: int = 6,
) -> dict[str, Any]:
    """Compute section staffing requirements and donor moves (O04 / R6).

    - required = max(min_coverage, ceil(workload_points / points_per_server)) for active sections.
    - Moves proposed ONLY from surplus active sections (assigned > max(required, min_coverage))
      with eligible donors (> 0) to active deficit sections.
    - Source section surplus is decremented after each proposed move.
    - Uncovered positions are explicitly flagged when donors run out.
    - 100% deterministic & independent of input section ordering.
    """
    if points_per_server <= 0:
        raise ValueError("points_per_server must be > 0")

    state: dict[str, dict[str, Any]] = {}
    section_report: list[dict[str, Any]] = []

    for sec in sections:
        if not sec.active:
            req = 0
        elif sec.workload_points > 0:
            req = max(sec.min_coverage, int(ceil(sec.workload_points / points_per_server)))
        else:
            req = sec.min_coverage
        state[sec.section_code] = {
            "workload_points": sec.workload_points,
            "required": req,
            "assigned": sec.assigned_servers,
            "donors": sec.eligible_donors,
            "min_coverage": sec.min_coverage if sec.active else 0,
            "active": sec.active,
        }

    moves: list[dict[str, Any]] = []
    uncovered: list[dict[str, Any]] = []

    # Sort deterministically by deficit descending, then section_code ascending
    active_codes = [c for c in sorted(state.keys()) if state[c]["active"]]
    active_codes.sort(key=lambda c: (-(state[c]["required"] - state[c]["assigned"]), c))

    for target_code in active_codes:
        target = state[target_code]
        deficit = int(target["required"]) - int(target["assigned"])
        while deficit > 0:
            # Choose eligible donor deterministically (largest surplus first, then section code)
            best_donor: str | None = None
            best_key: tuple[int, str] | None = None
            for cand_code in sorted(state.keys()):
                if cand_code == target_code:
                    continue
                cand = state[cand_code]
                surplus = int(cand["assigned"]) - max(int(cand["required"]), int(cand["min_coverage"]))
                if surplus > 0 and int(cand["donors"]) > 0:
                    key = (-surplus, cand_code)
                    if best_key is None or key < best_key:
                        best_key = key
                        best_donor = cand_code
            if best_donor is None:
                uncovered.append(
                    {
                        "section_code": target_code,
                        "uncovered_count": deficit,
                        "reason": "NO_ELIGIBLE_SURPLUS_DONOR",
                        "reason_label": "No eligible surplus staff available to transfer",
                    }
                )
                break
            state[best_donor]["assigned"] = int(state[best_donor]["assigned"]) - 1
            state[best_donor]["donors"] = int(state[best_donor]["donors"]) - 1
            target["assigned"] = int(target["assigned"]) + 1
            deficit -= 1
            moves.append(
                {
                    "from_section": best_donor,
                    "to_section": target_code,
                    "count": 1,
                    "source_remaining_assigned": int(state[best_donor]["assigned"]),
                    "source_required": int(state[best_donor]["required"]),
                    "reason": (
                        f"{target_code} needs {target['required']} servers "
                        f"({target['workload_points']} pts / {points_per_server} budget); "
                        f"{best_donor} retains safe coverage."
                    ),
                }
            )

    for code in sorted(state.keys()):
        s = state[code]
        section_report.append(
            {
                "section_code": code,
                "active": bool(s["active"]),
                "workload_points": int(s["workload_points"]),
                "required_servers": int(s["required"]),
                "projected_assigned": int(s["assigned"]),
                "min_coverage": int(s["min_coverage"]),
                "eligible_donors_remaining": int(s["donors"]),
            }
        )

    return {
        "points_per_server": points_per_server,
        "sections": section_report,
        "proposed_moves": moves,
        "uncovered_positions": uncovered,
        "total_uncovered": sum(int(u["uncovered_count"]) for u in uncovered),
    }


def compute_walkin_baseline(
    historical_counts: list[int],
    *,
    min_observations: int = 4,
    max_observations: int = 8,
) -> tuple[float | None, str, int]:
    """Return (median_walkins, mode, observations_used).

    Requires >= 4 complete comparable prior weekday observations; otherwise returns booked-only.
    """
    sample = historical_counts[:max_observations]
    if len(sample) < min_observations:
        return None, "booked-only", len(sample)
    return float(median(sample)), "booked+walkin-baseline", len(sample)
