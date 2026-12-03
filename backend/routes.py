"""HTTP routes, served by the gateway under /api/apps/second-lantern/ while the app is enabled.

Reads are open to whoever may reach the app. Writes (add and remove a claim, run
the checks from the panel) need the dashboard owner: an agent cannot change what
gets checked. The agent tool is read-only; it may ask for a fresh check, which
only sends GET or HEAD requests to URLs the owner already entered.
"""

from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable

from aiohttp import web

from . import runtime
from .scheduler import check_now

MAX_BODY = 64 * 1024
TOOL_NAME = "second_lantern_state"
FRESH_ENOUGH_SECONDS = 10


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    handler: Callable


def _err(message: str, code: str, status: int) -> web.Response:
    return web.json_response({"error": message, "code": code}, status=status)


async def _json_body(request: web.Request) -> tuple[Any, web.Response | None]:
    if request.content_length is not None and request.content_length > MAX_BODY:
        return None, _err("body too large", "body_too_large", 413)
    raw = await request.content.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        return None, _err("body too large", "body_too_large", 413)
    if not raw.strip():
        return {}, None
    try:
        return json.loads(raw), None
    except (ValueError, RecursionError):
        return None, _err("body is not valid JSON", "bad_json", 400)


async def _owner(request: web.Request, ctx: Any, operation: str) -> web.Response | None:
    gate = getattr(ctx, "require_owner", None)
    if gate is None:
        return _err("owner authorization required", "owner_only", 403)
    return await gate(request, operation)


def _store() -> Any:
    return runtime.get_store()


def _not_started() -> web.Response:
    return _err("second-lantern is not running yet", "runtime_not_started", 503)


async def get_state(request: web.Request, ctx: Any) -> web.Response:
    store = _store()
    if store is None:
        return _not_started()
    return web.json_response(store.view())


async def add_claim(request: web.Request, ctx: Any) -> web.Response:
    denied = await _owner(request, ctx, "add_claim")
    if denied is not None:
        return denied
    store = _store()
    if store is None:
        return _not_started()
    body, bad = await _json_body(request)
    if bad is not None:
        return bad
    try:
        claim, errors = await asyncio.to_thread(store.add_claim, body)
    except OSError:
        return _err("could not save to disk", "store_write_failed", 503)
    if claim is None:
        return web.json_response({"error": "; ".join(errors), "code": "invalid_claim", "errors": errors}, status=400)
    # First look straight away, so the panel never shows a claim it has not looked at.
    asyncio.get_running_loop().run_in_executor(None, check_now, store, claim)
    return web.json_response({"ok": True, "id": claim.id}, status=201)


async def remove_claim(request: web.Request, ctx: Any) -> web.Response:
    denied = await _owner(request, ctx, "remove_claim")
    if denied is not None:
        return denied
    store = _store()
    if store is None:
        return _not_started()
    try:
        removed = await asyncio.to_thread(store.remove_claim, request.match_info.get("claim_id", ""))
    except OSError:
        return _err("could not save to disk", "store_write_failed", 503)
    if not removed:
        return _err("no such claim", "claim_not_found", 404)
    return web.json_response({"ok": True})


def _run_many(store: Any, claims: list[Any], skip_fresh: bool) -> None:
    now = time.time()
    todo = []
    for claim in claims:
        state = store.state_of(claim.id)
        if skip_fresh and state is not None and state.last is not None \
                and 0 <= now - state.last.checked_at < FRESH_ENOUGH_SECONDS:
            continue
        todo.append(claim)
    if not todo:
        return
    with ThreadPoolExecutor(max_workers=min(4, len(todo))) as pool:
        list(pool.map(lambda c: check_now(store, c), todo))


async def run_checks(request: web.Request, ctx: Any) -> web.Response:
    denied = await _owner(request, ctx, "run_checks")
    if denied is not None:
        return denied
    store = _store()
    if store is None:
        return _not_started()
    body, bad = await _json_body(request)
    if bad is not None:
        return bad
    claim_id = body.get("id") if isinstance(body, dict) else None
    if claim_id is not None:
        claim = store.get_claim(claim_id) if isinstance(claim_id, str) else None
        if claim is None:
            return _err("no such claim", "claim_not_found", 404)
        claims = [claim]
    else:
        claims = store.claims()
    await asyncio.to_thread(_run_many, store, claims, False)
    return web.json_response(store.view())


async def agent_tool(request: web.Request, ctx: Any) -> web.Response:
    store = _store()
    if store is None:
        return _not_started()
    body, bad = await _json_body(request)
    if bad is not None:
        return bad
    if not isinstance(body, dict) or body.get("tool") != TOOL_NAME:
        return _err("unknown tool", "unknown_tool", 400)
    args = body.get("arguments")
    args = args if isinstance(args, dict) else {}
    project = args.get("project")
    project = project if isinstance(project, str) and project else None
    if args.get("refresh") is True:
        await asyncio.to_thread(_run_many, store, store.claims(project), True)
    return web.json_response(store.agent(project))


def register_routes(ctx: Any) -> list[Route]:
    return [
        Route("GET", "/state", get_state),
        Route("POST", "/claims", add_claim),
        Route("DELETE", "/claims/{claim_id}", remove_claim),
        Route("POST", "/check", run_checks),
        Route("POST", "/agent-tools", agent_tool),
    ]
