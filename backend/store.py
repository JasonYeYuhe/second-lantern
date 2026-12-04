"""Claims and their evidence, kept in two small JSON files in the app's data folder.

Everything the app remembers is a claim (written by the owner) or the result of a
check (written by the app). No secrets, no response bodies beyond a 240 character
snippet. Writes are atomic: a crash leaves the old file, never half of a new one.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .model import (
    MAX_CLAIMS,
    Claim,
    ClaimState,
    Result,
    agent_view,
    claim_from_stored,
    claim_view,
    is_due,
    reduce_state,
    validate_claim,
)

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 2 * 1024 * 1024


def _read_json(path: Path) -> Any:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            logger.warning("second-lantern: %s is too large, ignoring it", path.name)
            return None
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        logger.warning("second-lantern: could not read %s", path.name)
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Store:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time) -> None:
        self._dir = Path(data_dir)
        self._clock = clock
        self._lock = threading.RLock()
        self._claims: dict[str, Claim] = {}
        self._states: dict[str, ClaimState] = {}
        self._running: set[str] = set()
        self._claims_stamp: tuple[int, int] | None = None
        self.load()

    # ---- persistence

    def _stamp(self) -> tuple[int, int] | None:
        try:
            st = (self._dir / "claims.json").stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def reload_if_changed(self) -> bool:
        """Pick up a hand edit of claims.json. Our own writes update the stamp."""
        with self._lock:
            if self._stamp() == self._claims_stamp:
                return False
            keep = dict(self._states)
            self.load()
            self._states = {k: v for k, v in keep.items() if k in self._claims} | {
                k: v for k, v in self._states.items() if k not in keep and k in self._claims}
            return True

    def load(self) -> None:
        with self._lock:
            self._claims_stamp = self._stamp()
            raw = _read_json(self._dir / "claims.json")
            claims: dict[str, Claim] = {}
            if isinstance(raw, dict) and isinstance(raw.get("claims"), list):
                for item in raw["claims"][:MAX_CLAIMS]:
                    claim = claim_from_stored(item)
                    if claim is not None:
                        claims[claim.id] = claim
            self._claims = claims
            raw_states = _read_json(self._dir / "states.json")
            states: dict[str, ClaimState] = {}
            if isinstance(raw_states, dict) and isinstance(raw_states.get("states"), dict):
                for cid, item in raw_states["states"].items():
                    if cid in claims:
                        states[cid] = ClaimState.from_json(item)
            self._states = states

    def _save_claims(self) -> None:
        _write_json(self._dir / "claims.json", {"claims": [c.to_json() for c in self._claims.values()]})
        self._claims_stamp = self._stamp()

    def _save_states(self) -> None:
        _write_json(self._dir / "states.json", {"states": {k: v.to_json() for k, v in self._states.items()}})

    # ---- claims

    def add_claim(self, raw: Any) -> tuple[Claim | None, list[str]]:
        with self._lock:
            if len(self._claims) >= MAX_CLAIMS:
                return None, [f"at most {MAX_CLAIMS} claims"]
            claim, errors = validate_claim(raw)
            if claim is None:
                return None, errors
            self._claims[claim.id] = claim
            try:
                self._save_claims()
            except OSError:
                del self._claims[claim.id]
                raise
            return claim, []

    def remove_claim(self, claim_id: str) -> bool:
        with self._lock:
            if claim_id not in self._claims:
                return False
            claim = self._claims.pop(claim_id)
            state = self._states.pop(claim_id, None)
            try:
                self._save_claims()
                self._save_states()
            except OSError:
                self._claims[claim_id] = claim
                if state is not None:
                    self._states[claim_id] = state
                raise
            return True

    def get_claim(self, claim_id: str) -> Claim | None:
        with self._lock:
            return self._claims.get(claim_id)

    def claims(self, project: str | None = None) -> list[Claim]:
        with self._lock:
            return [c for c in self._claims.values() if project is None or c.project == project]

    # ---- results

    def begin(self, claim_id: str) -> bool:
        """Mark a check as running. False when one is already running."""
        with self._lock:
            if claim_id in self._running or claim_id not in self._claims:
                return False
            self._running.add(claim_id)
            return True

    def is_running(self, claim_id: str) -> bool:
        with self._lock:
            return claim_id in self._running

    def end(self, claim_id: str) -> None:
        with self._lock:
            self._running.discard(claim_id)

    def record(self, claim_id: str, result: Result) -> tuple[ClaimState | None, bool]:
        """Fold a result into the claim's state and save it. Returns (state, notify)."""
        with self._lock:
            if claim_id not in self._claims:
                return None, False  # removed while the check ran
            state, notify = reduce_state(self._states.get(claim_id, ClaimState()), result)
            self._states[claim_id] = state
            try:
                self._save_states()
            except OSError:
                logger.warning("second-lantern: could not save the result (the new state is kept in memory)")
            return state, notify

    def state_of(self, claim_id: str) -> ClaimState | None:
        with self._lock:
            return self._states.get(claim_id)

    def due(self) -> list[Claim]:
        now = self._clock()
        with self._lock:
            return [c for c in self._claims.values()
                    if c.id not in self._running and is_due(self._states.get(c.id), c.interval, now)]

    def pending_notifications(self) -> list[tuple[Claim, ClaimState]]:
        with self._lock:
            return [(c, self._states[c.id]) for c in self._claims.values()
                    if c.id in self._states and self._states[c.id].pending_notify]

    def mark_notified(self, claim_id: str) -> None:
        with self._lock:
            state = self._states.get(claim_id)
            if state is None or not state.pending_notify:
                return
            self._states[claim_id] = ClaimState(state.last, state.last_ok, state.last_fail, False)
            try:
                self._save_states()
            except OSError:
                logger.warning("second-lantern: could not save the notified flag")

    # ---- views

    def view(self) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            rows = [claim_view(c, self._states.get(c.id), now) for c in self._claims.values()]
        counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("true", "false", "stale", "unchecked")}
        return {"now": now, "counts": counts, "claims": rows}

    def agent(self, project: str | None) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            return agent_view(list(self._claims.values()), dict(self._states), now, project)
