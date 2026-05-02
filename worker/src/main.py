"""
Worker entry point.

RUN_MODE=scoped   (default) — one-shot scoped load for SCOPED_FACILITY_ID
RUN_MODE=webhook             — placeholder, not yet implemented
LOG_LEVEL=INFO    (default) — standard Python log level name
"""
import asyncio
import logging
import os


async def _main() -> None:
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    logger = logging.getLogger(__name__)

    run_mode = os.environ.get("RUN_MODE", "scoped").lower()
    logger.info("Worker starting — RUN_MODE=%s", run_mode)

    try:
        if run_mode == "scoped":
            from src.scoped_loader import run
            await run()
        elif run_mode == "webhook":
            logger.info("Webhook mode not yet implemented — exiting cleanly")
        else:
            logger.error(
                "Unknown RUN_MODE=%r — valid values: scoped, webhook", run_mode
            )
    finally:
        from shared.db import close_pool
        await close_pool()
        logger.info("DB connection pool closed")


if __name__ == "__main__":
    asyncio.run(_main())
