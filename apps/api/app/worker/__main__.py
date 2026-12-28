from __future__ import annotations

import argparse
import asyncio
import logging
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_engine
from app.worker.retention import run_retention_job
from app.worker.runner import run_worker_once

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tablepilot.worker")


async def worker_once(*, run_retention: bool = False) -> dict[str, Any]:
    engine = get_engine()
    try:
        async with AsyncSession(engine) as session:
            summary = await run_worker_once(session)
            if run_retention:
                retention = await run_retention_job(session)
                summary["retention"] = retention
            logger.info("Worker once complete: %s", summary)
            return summary
    finally:
        await engine.dispose()


async def worker_loop(interval_seconds: int = 10, retention_interval_seconds: int = 3600) -> None:
    engine = get_engine()
    logger.info(
        "Starting TablePilot worker loop (interval=%ss, retention_interval=%ss)",
        interval_seconds,
        retention_interval_seconds,
    )
    last_retention = 0.0
    try:
        while True:
            try:
                async with AsyncSession(engine) as session:
                    summary = await run_worker_once(session)
                    if summary["expired"] or summary["recomputed"] or summary["outbox_processed"]:
                        logger.info("Worker tick: %s", summary)
                    now_mono = time.monotonic()
                    if last_retention == 0.0 or (now_mono - last_retention) >= retention_interval_seconds:
                        retention = await run_retention_job(session)
                        last_retention = now_mono
                        if retention["notes_deleted"] or retention["contacts_purged"]:
                            logger.info("Worker retention: %s", retention)
            except Exception:
                logger.exception("Worker tick error")
            await asyncio.sleep(interval_seconds)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="TablePilot AI background worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single sweep/recompute/outbox tick and exit.",
    )
    parser.add_argument(
        "--retention",
        action="store_true",
        help="Run data retention purge (notes/contacts) with --once.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=10,
        help="Loop interval in seconds (default: 10).",
    )
    parser.add_argument(
        "--retention-interval",
        type=int,
        default=3600,
        help="Retention job interval in seconds (default: 3600).",
    )
    args = parser.parse_args()
    if args.once:
        asyncio.run(worker_once(run_retention=args.retention))
    else:
        asyncio.run(
            worker_loop(
                interval_seconds=args.interval,
                retention_interval_seconds=args.retention_interval,
            )
        )


if __name__ == "__main__":
    main()
