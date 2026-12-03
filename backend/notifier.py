"""One notification through the gateway, with the app's own token.

The gateway accepts a push only for a channel the manifest declares (`alerts`),
only while the app is enabled, and it limits the rate. This module sends the
text the app itself built from the owner's own claim and the app's own summary,
never raw response text.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.request
from typing import Any

from .model import Claim, ClaimState, clean_text

logger = logging.getLogger(__name__)

CHANNEL = "alerts"


def build_payload(claim: Claim, state: ClaimState) -> dict[str, Any]:
    reason = state.last.summary if state.last else "the check failed"
    return {
        "channel": CHANNEL,
        "title": clean_text(f"Second Lantern: {claim.project}", 80),
        "body": clean_text(f"No longer true: {claim.text}. Now: {reason}", 300),
        "group_key": f"claim-{claim.id}",
    }


def send(ctx: Any, loop: asyncio.AbstractEventLoop, claim: Claim, state: ClaimState) -> bool:
    """Blocking. Returns True when the gateway accepted the push."""
    try:
        origin = ctx.gateway_origin()
        if not origin:
            logger.warning("second-lantern: the gateway gives no loopback origin, notification waits")
            return False
        token = asyncio.run_coroutine_threadsafe(ctx.app_token(), loop).result(15)
        if not token:
            return False
        body = json.dumps(build_payload(claim, state)).encode()
        req = urllib.request.Request(
            origin.rstrip("/") + "/api/notifications/push", data=body, method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - loopback origin from the gateway
            return 200 <= resp.status < 300
    except Exception as exc:  # noqa: BLE001 - a failed push is retried on the next tick
        logger.warning("second-lantern: notification not delivered (%s)", exc.__class__.__name__)
        return False
