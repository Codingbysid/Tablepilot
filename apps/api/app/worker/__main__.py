from __future__ import annotations

import argparse
import asyncio
import logging

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_engine
from app.worker.runner import run_worker_once

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tablepilot.worker")


async def worker_once() -> dict[str, Any]:
    engine = get_engine()
    try:
        async with AsyncSession(engine) as session:
            summary = await run_worker_once(session)
            logger.info("Worker once complete: %s", summary)
            return summary
    finally:
        await engine.dispose()


async def worker_loop(interval_seconds: int = 10) -> None:
    engine = get_engine()
    logger.info("Starting TablePilot worker loop (interval=%ss)", interval_seconds)
    try:
        while True:
            try:
                async with AsyncSession(engine) as session:
                    summary = await run_worker_once(session)
                    if summary["expired"] or summary["recomputed"] or summary["outbox_processed"]:
                        logger.info("Worker tick: %s", summary)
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
        "--interval",
        type=int,
        default=10,
        help="Loop interval in seconds (default: 10).",
    )
    args = parser.parse_args()
    if args.once:
        asyncio.run(worker_once())
    else:
        asyncio.run(worker_loop(interval_seconds=args.interval))


if __name__ == "__main__":
    main()
