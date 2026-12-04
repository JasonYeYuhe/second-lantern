"""The timer. A plain thread: no model, no credits.

Every 5 seconds it runs the claims that are due, one at a time, then tries to
deliver any notification that is still waiting.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from .checks import run_check
from .model import Claim, ClaimState
from .store import Store

logger = logging.getLogger(__name__)

TICK_SECONDS = 5.0


def check_now(store: Store, claim: Claim) -> tuple[ClaimState | None, bool]:
    """Run one claim's check and record it. Safe to call from any thread.

    Returns (state, ran). When a check of the same claim is already running, the
    call waits (at most 30 seconds) for that one to finish instead of starting
    another, and ``ran`` is False.
    """
    if not store.begin(claim.id):
        give_up = time.monotonic() + 30
        while store.is_running(claim.id) and time.monotonic() < give_up:
            time.sleep(0.1)
        return store.state_of(claim.id), False
    try:
        result = run_check(claim, time.time())
    finally:
        store.end(claim.id)
    state, _notify = store.record(claim.id, result)
    return state, True


class Scheduler:
    def __init__(self, store: Store, deliver: Callable[[Claim, ClaimState], bool]) -> None:
        self._store = store
        self._deliver = deliver
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="second-lantern", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2)
        self._thread = None

    def tick(self) -> None:
        self._store.reload_if_changed()
        for claim in self._store.due():
            if self._stop.is_set():
                return
            check_now(self._store, claim)
        for claim, state in self._store.pending_notifications():
            if self._stop.is_set():
                return
            if self._deliver(claim, state):
                self._store.mark_notified(claim.id)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the timer must outlive any one bad tick
                logger.exception("second-lantern: tick failed")
            self._stop.wait(TICK_SECONDS)
