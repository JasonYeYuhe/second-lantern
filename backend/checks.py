"""The four read-only checks.

Every evaluator returns a :class:`Result` and never raises: :func:`run_check`
wraps each one and turns any exception into a failed result. The only things
this module starts are GET and HEAD requests to a URL the owner entered, and
``git`` or ``gh`` with a fixed argument list. It never runs a command written
by a user or an agent.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

from .model import Claim, Result, clean_text, make_result

MAX_BODY_BYTES = 64 * 1024
URL_TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 5
MAX_FILE_BYTES = 1024 * 1024
GIT_TIMEOUT_SECONDS = 15
GH_TIMEOUT_SECONDS = 25
MAX_CMD_OUTPUT = 2 * 1024 * 1024

_EXTRA_PATH = ("/usr/bin", "/opt/homebrew/bin", "/usr/local/bin", "/bin")


def _now() -> float:
    return time.time()


# --------------------------------------------------------------------------- url


class _Fetched:
    __slots__ = ("status", "content_type", "body", "truncated", "hops", "stop")

    def __init__(self) -> None:
        self.status = 0
        self.content_type = ""
        self.body = b""
        self.truncated = False
        self.hops = 0
        self.stop = ""  # why the run ended early, if it did


def _connect(parts: Any, timeout: float) -> http.client.HTTPConnection:
    host = parts.hostname or ""
    port = parts.port
    if parts.scheme == "https":
        return http.client.HTTPSConnection(host, port, timeout=timeout,
                                           context=ssl.create_default_context())
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _kill(sock: "socket.socket | None", fired: threading.Event) -> None:
    """Called by the watchdog at the deadline: wake any blocked read."""
    fired.set()
    try:
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _fetch(spec: dict[str, Any], deadline: float, max_bytes: int) -> _Fetched:
    out = _Fetched()
    url = spec["url"]
    method = spec.get("method", "GET")
    follow = bool(spec.get("followRedirects"))
    first = urlsplit(url)
    seen: set[str] = set()
    while True:
        parts = urlsplit(url)
        if url in seen:
            out.stop = "redirect loop"
            return out
        seen.add(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            out.stop = "timed out"
            return out
        conn = _connect(parts, min(remaining, URL_TIMEOUT_SECONDS))
        fired = threading.Event()
        raw: "socket.socket | None" = None
        watchdog = threading.Timer(remaining, lambda: _kill(raw, fired))
        watchdog.daemon = True
        watchdog.start()
        location = None
        try:
            conn.connect()
            raw = conn.sock  # the response may close conn.sock, the watchdog keeps this one
            if fired.is_set():
                raw.shutdown(socket.SHUT_RDWR)
            target = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
            conn.request(method, target, headers={
                "User-Agent": "second-lantern/0.1 (read-only check)",
                "Accept": "*/*",
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            resp = conn.getresponse()
            out.status = resp.status
            out.content_type = clean_text(resp.getheader("Content-Type") or "", 100)
            location = resp.getheader("Location")
            chunks: list[bytes] = []
            total = 0
            if method != "HEAD":
                while total <= max_bytes:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        out.stop = "timed out while reading the body"
                        break
                    chunk = resp.read1(min(8192, max_bytes + 1 - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                if total > max_bytes:
                    out.truncated = True
            out.body = b"".join(chunks)[:max_bytes]
        except Exception:
            if fired.is_set():
                out.stop = out.stop or "timed out"
            else:
                raise
        finally:
            watchdog.cancel()
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        if fired.is_set() and not out.stop:
            out.stop = "timed out"
        if out.stop:
            return out
        if follow and out.status in (301, 302, 303, 307, 308) and location:
            if out.hops >= MAX_REDIRECTS:
                out.stop = f"more than {MAX_REDIRECTS} redirects"
                return out
            nxt = urljoin(url, location)
            nparts = urlsplit(nxt)
            if nparts.scheme not in ("http", "https") or nparts.hostname != first.hostname:
                out.stop = "redirected to another host (not followed)"
                return out
            out.hops += 1
            url = nxt
            continue
        return out


def _json_field(data: Any, path: str) -> tuple[bool, Any]:
    cur = data
    for key in path.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
            cur = cur[int(key)]
        else:
            return False, None
    return True, cur


def _scalar_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return str(value)


def check_url(spec: dict[str, Any], now: float, *, timeout: float = URL_TIMEOUT_SECONDS,
              max_bytes: int = MAX_BODY_BYTES) -> Result:
    started = time.monotonic()
    try:
        fetched = _fetch(spec, started + timeout, max_bytes)
    except (ssl.SSLError, ssl.CertificateError) as exc:
        return make_result(False, now, f"TLS problem: {clean_text(str(exc), 100)}")
    except TimeoutError:
        return make_result(False, now, "timed out")
    except OSError as exc:
        return make_result(False, now, f"could not connect: {clean_text(str(exc), 100)}")
    except http.client.HTTPException as exc:
        return make_result(False, now, f"bad HTTP answer: {exc.__class__.__name__}")
    ms = int((time.monotonic() - started) * 1000)
    text = fetched.body.decode("utf-8", errors="replace")
    facts: dict[str, Any] = {
        "status": fetched.status,
        "contentType": fetched.content_type,
        "bytes": len(fetched.body),
        "truncated": fetched.truncated,
        "redirects": fetched.hops,
    }
    snippet = text[:200]
    if fetched.stop:
        return make_result(False, now, f"{fetched.stop} (last status {fetched.status or 'none'})",
                           duration_ms=ms, facts=facts, snippet=snippet)
    problems: list[str] = []
    want = spec.get("expectStatus", 200)
    if fetched.status != want:
        problems.append(f"status {fetched.status}, expected {want}")
    ctype = spec.get("expectContentType")
    if ctype and ctype.lower() not in fetched.content_type.lower():
        problems.append(f"content type {fetched.content_type or 'none'}, expected {ctype}")
    needs_json = spec.get("expectJson") or spec.get("jsonField")
    if needs_json:
        if fetched.truncated:
            problems.append("body is larger than the read limit, cannot check JSON")
        else:
            try:
                data = json.loads(text)
            except (ValueError, RecursionError):
                problems.append("body is not valid JSON")
            else:
                field = spec.get("jsonField")
                if field:
                    found, value = _json_field(data, field)
                    if not found:
                        problems.append(f"JSON field {field} is missing")
                    elif "jsonEquals" in spec and _scalar_text(value) != spec["jsonEquals"]:
                        problems.append(f"JSON field {field} is {clean_text(_scalar_text(value), 40)}, "
                                        f"expected {spec['jsonEquals']}")
    needle = spec.get("bodyContains")
    if needle and needle not in text:
        problems.append("body does not contain the expected text"
                        + (" (body was cut at the read limit)" if fetched.truncated else ""))
    if problems:
        return make_result(False, now, "; ".join(problems), duration_ms=ms, facts=facts, snippet=snippet)
    return make_result(True, now, f"status {fetched.status}" + (f", {fetched.content_type}" if fetched.content_type else ""),
                       duration_ms=ms, facts=facts, snippet=snippet)


# --------------------------------------------------------------------------- processes


def _tool(name: str) -> str | None:
    path = os.pathsep.join([os.environ.get("PATH", ""), *_EXTRA_PATH])
    return shutil.which(name, path=path)


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), *_EXTRA_PATH])
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GH_PROMPT_DISABLED"] = "1"
    env["NO_COLOR"] = "1"
    env["LC_ALL"] = "C"
    return env


def _run(argv: list[str], timeout: float) -> tuple[int, str, str]:
    """Run a fixed argument list. No shell. Output is capped."""
    proc = subprocess.run(  # noqa: S603 - argv is built by this module from validated values
        argv, capture_output=True, timeout=timeout, env=_clean_env(),
        stdin=subprocess.DEVNULL, check=False,
    )
    return (proc.returncode,
            proc.stdout[:MAX_CMD_OUTPUT].decode("utf-8", errors="replace"),
            proc.stderr[:4096].decode("utf-8", errors="replace"))


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return clean_text(line, 120)
    return "no output"


# --------------------------------------------------------------------------- git


def check_git_sync(spec: dict[str, Any], now: float, *, runner: Callable[..., tuple[int, str, str]] = _run) -> Result:
    started = time.monotonic()
    git = _tool("git")
    if not git:
        return make_result(False, now, "git was not found on this computer")
    path, branch, remote = spec["path"], spec["branch"], spec["remote"]
    base = [git, "-c", "core.fsmonitor=false", "-C", path]
    code, out, err = runner([*base, "rev-parse", "--verify", "-q", f"refs/heads/{branch}^{{commit}}"], GIT_TIMEOUT_SECONDS)
    if code != 0:
        return make_result(False, now, f"no local branch {branch} in that folder ({_first_line(err)})")
    local = out.strip()
    code, out, err = runner([*base, "ls-remote", "--exit-code", remote, f"refs/heads/{branch}"], GIT_TIMEOUT_SECONDS)
    if code != 0:
        return make_result(False, now, f"could not read {remote}/{branch} ({_first_line(err)})",
                           facts={"local": local[:10]})
    remote_sha = out.split()[0] if out.split() else ""
    code, out, err = runner([*base, "status", "--porcelain", "--untracked-files=normal"], GIT_TIMEOUT_SECONDS)
    if code != 0:
        return make_result(False, now, f"git status failed ({_first_line(err)})")
    dirty = len([line for line in out.splitlines() if line.strip()])
    facts = {"local": local[:10], "remote": remote_sha[:10], "dirtyFiles": dirty, "branch": branch}
    ms = int((time.monotonic() - started) * 1000)
    problems = []
    if local != remote_sha:
        problems.append(f"local {branch} {local[:10]} is not remote {remote_sha[:10]}")
    if spec.get("requireClean", True) and dirty:
        problems.append(f"{dirty} changed or new files in the working tree")
    if problems:
        return make_result(False, now, "; ".join(problems), duration_ms=ms, facts=facts)
    return make_result(True, now, f"{branch} is {local[:10]} on both sides, tree clean" if not dirty
                       else f"{branch} is {local[:10]} on both sides", duration_ms=ms, facts=facts)


# --------------------------------------------------------------------------- gh


_GOOD = {"success", "neutral", "skipped"}


def check_gh_checks(spec: dict[str, Any], now: float, *, runner: Callable[..., tuple[int, str, str]] = _run) -> Result:
    started = time.monotonic()
    gh = _tool("gh")
    if not gh:
        return make_result(False, now, "gh was not found on this computer")
    repo, branch = spec["repo"], spec["branch"]
    base = [gh, "api", "-H", "Accept: application/vnd.github+json"]
    code, out, err = runner([*base, f"repos/{repo}/commits/{branch}/check-runs?per_page=100"], GH_TIMEOUT_SECONDS)
    if code != 0:
        return make_result(False, now, f"gh could not read the checks ({_first_line(err or out)})")
    try:
        runs_doc = json.loads(out)
        runs = [r for r in runs_doc.get("check_runs", []) if isinstance(r, dict)]
    except (ValueError, AttributeError, RecursionError):
        return make_result(False, now, "gh answered with something that is not JSON")
    code, out, err = runner([*base, f"repos/{repo}/commits/{branch}/status"], GH_TIMEOUT_SECONDS)
    state, status_count = "", 0
    if code == 0:
        try:
            doc = json.loads(out)
            state = str(doc.get("state", ""))
            status_count = int(doc.get("total_count", 0))
        except (ValueError, AttributeError, TypeError, RecursionError):
            pass
    ms = int((time.monotonic() - started) * 1000)
    running = [r for r in runs if r.get("status") != "completed"]
    bad = [r for r in runs if r.get("status") == "completed" and r.get("conclusion") not in _GOOD]
    facts = {"checkRuns": len(runs), "running": len(running), "failed": len(bad),
             "legacyStatuses": status_count, "branch": branch}
    if not runs and not status_count:
        return make_result(False, now, f"no checks reported on {branch}", duration_ms=ms, facts=facts)
    problems = []
    if bad:
        names = ", ".join(clean_text(r.get("name", "?"), 40) for r in bad[:3])
        problems.append(f"{len(bad)} failed: {names}")
    if running:
        problems.append(f"{len(running)} still running")
    if status_count and state != "success":
        problems.append(f"commit status is {clean_text(state, 20) or 'unknown'}")
    if problems:
        return make_result(False, now, "; ".join(problems), duration_ms=ms, facts=facts)
    return make_result(True, now, f"{len(runs)} check runs passed on {branch}", duration_ms=ms, facts=facts)


# --------------------------------------------------------------------------- file


def check_file(spec: dict[str, Any], now: float) -> Result:
    started = time.monotonic()
    path = spec["path"]
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return make_result(False, now, "the file does not exist")
    except OSError as exc:
        return make_result(False, now, f"cannot read the file ({exc.__class__.__name__})")
    if not os.path.isfile(path):
        return make_result(False, now, "the path is not a regular file")
    with open(path, "rb") as fh:
        data = fh.read(MAX_FILE_BYTES + 1)
    truncated = len(data) > MAX_FILE_BYTES
    text = data[:MAX_FILE_BYTES].decode("utf-8", errors="replace")
    facts = {"bytes": st.st_size, "truncated": truncated}
    problems = []
    needle, banned = spec.get("contains"), spec.get("notContains")
    if needle is not None and needle not in text:
        problems.append("the file does not contain the expected text"
                        + (" (only the first 1 MiB was read)" if truncated else ""))
    if banned is not None:
        if banned in text:
            problems.append("the file contains text it must not contain")
        elif truncated:
            problems.append("the file is larger than 1 MiB, so absence cannot be proved")
    ms = int((time.monotonic() - started) * 1000)
    if problems:
        return make_result(False, now, "; ".join(problems), duration_ms=ms, facts=facts)
    return make_result(True, now, f"file exists, {st.st_size} bytes", duration_ms=ms, facts=facts)


# --------------------------------------------------------------------------- entry


def run_check(claim: Claim, now: float | None = None) -> Result:
    """Run one claim's check. Never raises."""
    when = _now() if now is None else now
    try:
        if claim.type == "url":
            return check_url(claim.spec, when)
        if claim.type == "git_sync":
            return check_git_sync(claim.spec, when)
        if claim.type == "gh_checks":
            return check_gh_checks(claim.spec, when)
        if claim.type == "file":
            return check_file(claim.spec, when)
        return make_result(False, when, f"unknown check type {clean_text(claim.type, 20)}")
    except subprocess.TimeoutExpired:
        return make_result(False, when, "the check took too long and was stopped")
    except (ssl.SSLError, ssl.CertificateError) as exc:
        return make_result(False, when, f"TLS problem: {clean_text(str(exc), 100)}")
    except TimeoutError:
        return make_result(False, when, "timed out")
    except OSError as exc:
        return make_result(False, when, f"could not connect: {clean_text(str(exc), 100)}")
    except http.client.HTTPException as exc:
        return make_result(False, when, f"bad HTTP answer: {exc.__class__.__name__}")
    except Exception as exc:  # noqa: BLE001 - the contract is: never raise
        return make_result(False, when, f"the check failed: {exc.__class__.__name__}")
