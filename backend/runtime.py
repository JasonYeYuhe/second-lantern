"""Process-global runtime. The gateway loads each hook file into a fresh module, so
state shared between ``hooks.py`` and ``routes.py`` lives here, imported by both."""

from __future__ import annotations

from typing import Any

store: Any = None
scheduler: Any = None


def get_store() -> Any:
    return store


def reset_for_tests() -> None:
    global store, scheduler
    store = None
    scheduler = None
