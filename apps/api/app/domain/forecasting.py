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


def compute_staffing_recommendations(
    sections: list[SectionStaffState],
    *,
    points_per_server: int = 6,
) -> dict[str, Any]:
    """Compute section staffing requirements and donor moves (O04).

    - required = max(min_coverage, ceil(workload_points / points_per_server))
    - Moves proposed ONLY from surplus sections (assigned > required) with eligible donors.
    - Source section surplus is decremented after each proposed move.
    - Uncovered positions are explicitly flagged when donors run out.
    """
    if points_per_server <= 0:
        raise ValueError("points_per_server must be > 0")

    state: dict[str, dict[str, int]] = {}
    section_report: list[dict[str, Any]] = []

    for sec in sections:
        req = max(sec.min_coverage, int(ceil(sec.workload_points / points_per_server)) if sec.workload_points > 0 else sec.min_coverage)
        state[sec.section_code] = {
            "workload_points": sec.workload_points,
            "required": req,
            "assigned": sec.assigned_servers,
            "donors": sec.eligible_donors,
            "min_coverage": sec.min_coverage,
        }

    moves: list[dict[str, Any]] = []
    uncovered: list[dict[str, Any]] = []

    # Sort deterministically by deficit descending, then section code
    for target_code in sorted(state.keys()):
        target = state[target_code]
        deficit = target["required"] - target["assigned"]
        while deficit > 0:
            # Find a donor section with strict surplus > 0 and eligible_donors > 0
            donor_code = None
            for cand_code in sorted(state.keys()):
                if cand_code == target_code:
                    continue
                cand = state[cand_code]
                surplus = cand["assigned"] - max(cand["required"], cand["min_coverage"])
                if surplus > 0 and cand["donors"] > 0:
                    donor_code = cand_code
                    break
            if donor_code is None:
                uncovered.append(
                    {
                        "section_code": target_code,
                        "uncovered_count": deficit,
                        "reason": "NO_ELIGIBLE_SURPLUS_DONOR",
                    }
                )
                break
            # Perform virtual move and recalculate source surplus immediately
            state[donor_code]["assigned"] -= 1
            state[donor_code]["donors"] -= 1
            target["assigned"] += 1
            deficit -= 1
            moves.append(
                {
                    "from_section": donor_code,
                    "to_section": target_code,
                    "count": 1,
                    "source_remaining_assigned": state[donor_code]["assigned"],
                    "source_required": state[donor_code]["required"],
                    "reason": f"{target_code} needs {target['required']} servers ({target['workload_points']} pts / {points_per_server} budget); {donor_code} has surplus.",
                }
            )

    for code in sorted(state.keys()):
        s = state[code]
        section_report.append(
            {
                "section_code": code,
                "workload_points": s["workload_points"],
                "required_servers": s["required"],
                "projected_assigned": s["assigned"],
                "min_coverage": s["min_coverage"],
                "eligible_donors_remaining": s["donors"],
            }
        )

    return {
        "points_per_server": points_per_server,
        "sections": section_report,
        "proposed_moves": moves,
        "uncovered_positions": uncovered,
        "total_uncovered": sum(u["uncovered_count"] for u in uncovered),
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
