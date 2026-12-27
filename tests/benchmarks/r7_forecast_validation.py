"""Chronological forecast validation against seeded outlet visits.

This uses fixture history only. It is not evidence of real-restaurant accuracy.
"""

from __future__ import annotations

import json
from collections import defaultdict
from statistics import mean

import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.scripts.seed_blr03 import BLR03_ID


async def run() -> dict:
    engine = create_async_engine("postgresql+asyncpg://tablepilot:tablepilot@localhost:5433/tablepilot")
    async with AsyncSession(engine) as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT service_date, COALESCE(SUM(party_size), 0) AS covers
                    FROM visits
                    WHERE outlet_id = :oid
                    GROUP BY service_date
                    ORDER BY service_date
                    """
                ),
                {"oid": BLR03_ID},
            )
        ).mappings().all()
    await engine.dispose()
    series = [(str(r["service_date"]), int(r["covers"])) for r in rows]
    if len(series) < 3:
        return {
            "observations": len(series),
            "mode": "COLD_START",
            "note": "Insufficient chronological history for MAE/WAPE. Fixture-only; not field evidence.",
        }
    # Expanding-window baseline: predict next day from prior median.
    errors = []
    actuals = []
    preds = []
    prior: list[int] = []
    for _, covers in series:
        if prior:
            ordered = sorted(prior)
            pred = ordered[len(ordered) // 2]
            errors.append(abs(pred - covers))
            actuals.append(covers)
            preds.append(pred)
        prior.append(covers)
    denom = sum(actuals) or 1
    return {
        "observations": len(series),
        "evaluated_points": len(errors),
        "mae": round(mean(errors), 3) if errors else None,
        "wape": round(sum(errors) / denom, 3) if errors else None,
        "bias": round(mean([p - a for p, a in zip(preds, actuals, strict=True)]), 3) if errors else None,
        "series": series,
        "note": "Chronological expanding-window median on seeded visits. Not a real-world accuracy claim.",
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), indent=2))
