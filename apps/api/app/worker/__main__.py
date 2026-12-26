from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_engine
from app.worker.runner import run_worker_once

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tablepilot.worker")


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


if __name__ == "__main__":
    asyncio.run(worker_loop())
