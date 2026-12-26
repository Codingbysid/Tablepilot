from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EvaluationResult:
    model_version: str
    baseline_version: str
    sample_size: int
    mae_minutes: float
    baseline_mae_minutes: float
    interval_coverage_pct: float
    worst_section: str | None
    stale_inputs: bool
    promoted: bool
    decision_reason: str
    active_model: str


def evaluate_predictor_vs_baseline(
    *,
    model_version: str,
    baseline_version: str = "baseline-v1",
    observations: list[dict[str, Any]],
    stale_inputs: bool = False,
    min_sample_size: int = 10,
) -> EvaluationResult:
    """I03 forward evaluation gate.

    Promotes a learned predictor ONLY when inputs are fresh, sample size meets threshold,
    and MAE strictly improves on baseline. Reverts automatically to baseline when stale.
    """
    if not observations:
        return EvaluationResult(
            model_version=model_version,
            baseline_version=baseline_version,
            sample_size=0,
            mae_minutes=0.0,
            baseline_mae_minutes=0.0,
            interval_coverage_pct=0.0,
            worst_section=None,
            stale_inputs=stale_inputs,
            promoted=False,
            decision_reason="INSUFFICIENT_SAMPLES",
            active_model=baseline_version,
        )

    abs_errs: list[float] = []
    base_errs: list[float] = []
    covered = 0
    sec_errs: dict[str, list[float]] = {}

    for obs in observations:
        actual = float(obs["actual"])
        pred = float(obs["predicted"])
        base = float(obs["baseline"])
        lo = float(obs["low"])
        hi = float(obs["high"])
        err = abs(actual - pred)
        abs_errs.append(err)
        base_errs.append(abs(actual - base))
        if lo <= actual <= hi:
            covered += 1
        sec = str(obs.get("section_code") or "UNKNOWN")
        sec_errs.setdefault(sec, []).append(err)

    n = len(observations)
    mae = round(sum(abs_errs) / n, 3)
    base_mae = round(sum(base_errs) / n, 3)
    coverage = round((covered / n) * 100.0, 2)
    worst_section = max(
        sec_errs.keys(), key=lambda s: sum(sec_errs[s]) / len(sec_errs[s])
    )

    if stale_inputs:
        promoted = False
        reason = "STALE_INPUTS_REVERTED_TO_BASELINE"
    elif n < min_sample_size:
        promoted = False
        reason = f"SAMPLE_BELOW_MINIMUM_{min_sample_size}"
    elif mae >= base_mae:
        promoted = False
        reason = "MAE_DID_NOT_IMPROVE_BASELINE"
    else:
        promoted = True
        reason = "PROMOTED_BEATS_BASELINE"

    return EvaluationResult(
        model_version=model_version,
        baseline_version=baseline_version,
        sample_size=n,
        mae_minutes=mae,
        baseline_mae_minutes=base_mae,
        interval_coverage_pct=coverage,
        worst_section=worst_section,
        stale_inputs=stale_inputs,
        promoted=promoted,
        decision_reason=reason,
        active_model=model_version if promoted else baseline_version,
    )
