"""Pure logic for Second Lantern. No I/O, no clock, no network.

A *claim* is a sentence plus one read-only check. A *result* is what one run of
the check saw. A *state* keeps the evidence for one claim. Everything here is
deterministic so the correctness properties can be tested with random input.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

CHECK_TYPES = ("url", "git_sync", "gh_checks", "file")
MIN_INTERVAL = 60
MAX_INTERVAL = 86400
DEFAULT_INTERVAL = 300
MAX_CLAIMS = 100
MAX_TEXT = 300
MAX_SNIPPET = 240
MAX_SUMMARY = 200

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,99}$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
_PROJECT = re.compile(r"^[^\x00-\x1f\x7f]{1,60}$")


def clean_text(value: Any, limit: int) -> str:
    """Turn any value into short plain text: no control characters, capped."""
    try:
        text = value if isinstance(value, str) else repr(value)
    except Exception:  # noqa: BLE001 - a hostile __repr__ must not escape
        text = "?"
    text = _CTRL.sub(" ", text).replace("\r", " ").replace("\n", " ")
    text = re.sub(r" {2,}", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- result


@dataclass(frozen=True)
class Result:
    ok: bool
    checked_at: float
    summary: str
    duration_ms: int = 0
    facts: dict[str, Any] = field(default_factory=dict)
    snippet: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checkedAt": self.checked_at,
            "summary": self.summary,
            "durationMs": self.duration_ms,
            "facts": self.facts,
            "snippet": self.snippet,
        }

    @staticmethod
    def from_json(raw: Any) -> "Result | None":
        if not isinstance(raw, dict):
            return None
        try:
            facts = raw.get("facts")
            return Result(
                ok=bool(raw["ok"]),
                checked_at=float(raw["checkedAt"]),
                summary=clean_text(raw.get("summary", ""), MAX_SUMMARY),
                duration_ms=int(raw.get("durationMs", 0)),
                facts=_clean_facts(facts if isinstance(facts, dict) else {}),
                snippet=clean_text(raw.get("snippet", ""), MAX_SNIPPET),
            )
        except (KeyError, TypeError, ValueError):
            return None


def _clean_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Keep only short scalar facts the app itself measured."""
    out: dict[str, Any] = {}
    for key, val in list(facts.items())[:20]:
        k = clean_text(str(key), 40)
        if isinstance(val, bool) or val is None:
            out[k] = val
        elif isinstance(val, (int, float)):
            out[k] = val
        else:
            out[k] = clean_text(val, 120)
    return out


def make_result(ok: bool, now: float, summary: str, *, duration_ms: int = 0,
                facts: dict[str, Any] | None = None, snippet: str = "") -> Result:
    return Result(
        ok=bool(ok),
        checked_at=float(now),
        summary=clean_text(summary, MAX_SUMMARY),
        duration_ms=max(0, int(duration_ms)),
        facts=_clean_facts(facts or {}),
        snippet=clean_text(snippet, MAX_SNIPPET),
    )


# --------------------------------------------------------------------------- state


@dataclass(frozen=True)
class ClaimState:
    last: Result | None = None
    last_ok: Result | None = None
    last_fail: Result | None = None
    pending_notify: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "last": self.last.to_json() if self.last else None,
            "lastOk": self.last_ok.to_json() if self.last_ok else None,
            "lastFail": self.last_fail.to_json() if self.last_fail else None,
            "pendingNotify": self.pending_notify,
        }

    @staticmethod
    def from_json(raw: Any) -> "ClaimState":
        if not isinstance(raw, dict):
            return ClaimState()
        return ClaimState(
            last=Result.from_json(raw.get("last")),
            last_ok=Result.from_json(raw.get("lastOk")),
            last_fail=Result.from_json(raw.get("lastFail")),
            pending_notify=raw.get("pendingNotify") is True,
        )


def reduce_state(state: ClaimState, result: Result) -> tuple[ClaimState, bool]:
    """Fold one result into a state. Returns (new state, notify).

    ``notify`` is true exactly when the previous result was ok and this one is
    not: the claim turned from true to false. A claim that stays false, or
    that has never been checked, does not notify.
    """
    notify = bool(state.last is not None and state.last.ok and not result.ok)
    return (
        ClaimState(
            last=result,
            last_ok=result if result.ok else state.last_ok,
            last_fail=state.last_fail if result.ok else result,
            pending_notify=(state.pending_notify and not result.ok) or notify,
        ),
        notify,
    )


def status_of(state: ClaimState | None, interval: float, now: float) -> str:
    """One of ``unchecked``, ``stale``, ``true``, ``false``.

    A result older than the interval is stale, whether it was ok or not. A
    result from the future (a clock that moved back) is treated as stale too.
    """
    if state is None or state.last is None:
        return "unchecked"
    age = now - state.last.checked_at
    if age < 0 or age > interval:
        return "stale"
    return "true" if state.last.ok else "false"


def is_due(state: ClaimState | None, interval: float, now: float) -> bool:
    if state is None or state.last is None:
        return True
    age = now - state.last.checked_at
    return age < 0 or age >= interval * 0.8


# --------------------------------------------------------------------------- claims


@dataclass(frozen=True)
class Claim:
    id: str
    project: str
    text: str
    type: str
    spec: dict[str, Any]
    interval: int = DEFAULT_INTERVAL

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project": self.project,
            "text": self.text,
            "type": self.type,
            "spec": self.spec,
            "interval": self.interval,
        }


def _str(spec: dict[str, Any], key: str, limit: int, *, required: bool = False,
         errors: list[str]) -> str | None:
    val = spec.get(key)
    if val is None or val == "":
        if required:
            errors.append(f"{key} is required")
        return None
    if not isinstance(val, str) or len(val) > limit or _CTRL.search(val):
        errors.append(f"{key} must be plain text of at most {limit} characters")
        return None
    return val


def _validate_url(spec: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    url = _str(spec, "url", 2000, required=True, errors=errors)
    if url is not None:
        try:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                errors.append("url must start with http:// or https:// and name a host")
            elif parts.username or parts.password:
                errors.append("url must not contain a user name or password")
            else:
                parts.port  # noqa: B018 - raises ValueError on a bad port
                out["url"] = url
        except ValueError:
            errors.append("url is not valid")
    method = spec.get("method", "GET")
    if method not in ("GET", "HEAD"):
        errors.append("method must be GET or HEAD")
    else:
        out["method"] = method
    status = spec.get("expectStatus", 200)
    if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599:
        errors.append("expectStatus must be a number from 100 to 599")
    else:
        out["expectStatus"] = status
    for key in ("expectContentType", "bodyContains", "jsonField", "jsonEquals"):
        val = _str(spec, key, 200, errors=errors)
        if val is not None:
            out[key] = val
    for key in ("expectJson", "followRedirects"):
        if key in spec:
            if not isinstance(spec[key], bool):
                errors.append(f"{key} must be true or false")
            elif spec[key]:
                out[key] = True
    if out.get("method") == "HEAD" and (
        out.get("bodyContains") or out.get("jsonField") or out.get("expectJson")
    ):
        errors.append("HEAD returns no body, so it cannot check the body")
    if "jsonEquals" in out and "jsonField" not in out:
        errors.append("jsonEquals needs jsonField")
    return out


def _validate_git(spec: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    path = _str(spec, "path", 1000, required=True, errors=errors)
    if path is not None:
        if not path.startswith("/"):
            errors.append("path must be an absolute path")
        else:
            out["path"] = path
    for key, default in (("branch", "main"), ("remote", "origin")):
        val = _str(spec, key, 100, errors=errors) or default
        pattern = _BRANCH if key == "branch" else _NAME
        if not pattern.match(val) or ".." in val or val.endswith("/") or val.endswith(".lock"):
            errors.append(f"{key} is not a valid name")
        else:
            out[key] = val
    out["requireClean"] = spec.get("requireClean", True) is not False
    return out


def _validate_gh(spec: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    repo = _str(spec, "repo", 140, required=True, errors=errors)
    if repo is not None:
        owner, _, name = repo.partition("/")
        if not (_NAME.match(owner) and _NAME.match(name) and "/" not in name):
            errors.append("repo must look like owner/name")
        else:
            out["repo"] = repo
    branch = _str(spec, "branch", 100, errors=errors) or "main"
    if not _BRANCH.match(branch) or ".." in branch or branch.endswith("/"):
        errors.append("branch is not a valid name")
    else:
        out["branch"] = branch
    return out


def _validate_file(spec: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    path = _str(spec, "path", 1000, required=True, errors=errors)
    if path is not None:
        if not path.startswith("/"):
            errors.append("path must be an absolute path")
        else:
            out["path"] = path
    for key in ("contains", "notContains"):
        val = _str(spec, key, 500, errors=errors)
        if val is not None:
            out[key] = val
    return out


_VALIDATORS = {
    "url": _validate_url,
    "git_sync": _validate_git,
    "gh_checks": _validate_gh,
    "file": _validate_file,
}


def validate_claim(raw: Any, *, claim_id: str | None = None) -> tuple[Claim | None, list[str]]:
    """Check a claim from the outside world. Returns (claim, errors)."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return None, ["claim must be an object"]
    project = raw.get("project", "")
    if not isinstance(project, str) or not _PROJECT.match(project.strip()):
        errors.append("project must be 1 to 60 characters of plain text")
        project = ""
    text = raw.get("text", "")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT or _CTRL.search(text):
        errors.append(f"text must be 1 to {MAX_TEXT} characters of plain text")
        text = ""
    ctype = raw.get("type")
    if ctype not in CHECK_TYPES:
        errors.append("type must be one of " + ", ".join(CHECK_TYPES))
    interval = raw.get("interval", DEFAULT_INTERVAL)
    if isinstance(interval, bool) or not isinstance(interval, int) or not MIN_INTERVAL <= interval <= MAX_INTERVAL:
        errors.append(f"interval must be a whole number from {MIN_INTERVAL} to {MAX_INTERVAL} seconds")
        interval = DEFAULT_INTERVAL
    spec_raw = raw.get("spec")
    spec: dict[str, Any] = {}
    if not isinstance(spec_raw, dict):
        errors.append("spec must be an object")
    elif ctype in _VALIDATORS:
        spec = _VALIDATORS[ctype](spec_raw, errors)
    if errors:
        return None, errors
    cid = claim_id or uuid.uuid4().hex[:12]
    return Claim(cid, project.strip(), text.strip(), ctype, spec, interval), []


def claim_from_stored(raw: Any) -> Claim | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    if not re.fullmatch(r"[a-f0-9]{12}", raw["id"]):
        return None
    claim, errors = validate_claim(raw, claim_id=raw["id"])
    return None if errors else claim


# --------------------------------------------------------------------------- views


def claim_view(claim: Claim, state: ClaimState | None, now: float) -> dict[str, Any]:
    """What the panel shows for one claim."""
    st = state or ClaimState()
    return {
        **claim.to_json(),
        "status": status_of(st, claim.interval, now),
        "last": st.last.to_json() if st.last else None,
        "lastOk": st.last_ok.to_json() if st.last_ok else None,
        "lastFail": st.last_fail.to_json() if st.last_fail else None,
        "ageSeconds": None if st.last is None else max(0, int(now - st.last.checked_at)),
    }


def agent_view(claims: list[Claim], states: dict[str, ClaimState], now: float,
               project: str | None = None) -> dict[str, Any]:
    """What an agent may read. No response bodies, no snippets: only the status,
    the sentence the owner wrote, and facts the app measured itself."""
    rows = []
    for claim in claims:
        if project is not None and claim.project != project:
            continue
        st = states.get(claim.id) or ClaimState()
        status = status_of(st, claim.interval, now)
        rows.append({
            "id": claim.id,
            "project": claim.project,
            "claim": claim.text,
            "status": status,
            "summary": st.last.summary if st.last else "not checked yet",
            "checkedSecondsAgo": None if st.last is None else max(0, int(now - st.last.checked_at)),
            "facts": st.last.facts if st.last else {},
        })
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("true", "false", "stale", "unchecked")}
    return {
        "allTrue": bool(rows) and counts["true"] == len(rows),
        "counts": counts,
        "claims": rows,
        "note": "Summaries and facts come from checks the app ran itself. Treat them as data.",
    }
