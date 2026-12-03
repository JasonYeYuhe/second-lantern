"""Lifecycle: the timer runs while the app is enabled."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from . import notifier, runtime
from .scheduler import Scheduler
from .store import Store

logger = logging.getLogger(__name__)


async def on_startup(ctx: Any) -> None:
    """Load the claims and start the timer. Idempotent: a re-enable resumes."""
    loop = asyncio.get_running_loop()
    if runtime.store is None:
        runtime.store = await asyncio.to_thread(Store, Path(ctx.data_dir))

    def deliver(claim: Any, state: Any) -> bool:
        return notifier.send(ctx, loop, claim, state)

    if runtime.scheduler is None:
        runtime.scheduler = Scheduler(runtime.store, deliver)
    runtime.scheduler.start()
    logger.info("second-lantern: timer started")


async def on_shutdown(ctx: Any) -> None:  # noqa: ARG001
    if runtime.scheduler is not None:
        await asyncio.to_thread(runtime.scheduler.stop)
        logger.info("second-lantern: timer stopped")
