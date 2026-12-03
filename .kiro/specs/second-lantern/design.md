# Design: Second Lantern

Kiro Crew app with in-gateway Python hooks (`backend.hooks`), standard library only, and a small React page.

```
ui page ──GET/POST──▶ routes.py ──▶ store.py ◀── scheduler thread (hooks.py on_startup)
agent ── second_lantern_state ──▶ routes.py       │
                                                  ▼
                                      checks.py  (url, git_sync, gh_checks, file)
                                                  │
                          model.py (pure: validate, status, reduce, notify decision)
                                                  │
                                  notifier.py ──▶ POST /api/notifications/push
```

## Modules

| File | Job |
|---|---|
| `backend/model.py` | Pure logic. Claim validation, `status_of`, `reduce_state`, `agent_view`. No I/O. |
| `backend/checks.py` | Check evaluators. Each returns a `Result` and never raises. |
| `backend/store.py` | Claims and states in JSON files under `ctx.data_dir`, atomic writes, one lock. |
| `backend/notifier.py` | One push through the gateway with the app token. |
| `backend/runtime.py` | The process-global store and scheduler (hook modules are loaded fresh per call). |
| `backend/hooks.py` | `on_startup`, `on_shutdown`: start and stop the timer. |
| `backend/routes.py` | `/state`, `/claims`, `/claims/{id}`, `/check`, `/agent-tools`. |
| `ui/src/App.tsx` | The panel: claims grouped by project, status, evidence, add form. |

## Data

`Result`: `ok`, `checkedAt` (epoch seconds), `durationMs`, `summary` (one line), `facts` (numbers and short tokens the app measured), `snippet` (untrusted text for the UI only).

`ClaimState`: `last`, `lastOk`, `lastFail`, `pendingNotify`.

## Rules

- `status_of(state, interval, now)`: `unchecked` if no `last`; `stale` if `now - last.checkedAt > interval`; else `true` or `false`.
- `reduce_state(state, result)` returns the new state and `notify`. `notify` is true only when `state.last.ok` was true and `result.ok` is false. Then `pendingNotify` is set. The notifier clears it after a delivered push.
- A check that raises is turned into a failed result by a wrapper around every evaluator.
- `url`: `http.client` with an explicit connection, no auto redirect, a read loop with a byte cap and a deadline.
- `git_sync`: `git -C <path> rev-parse`, `git ls-remote`, `git status --porcelain`. Fixed argument lists, no shell, `GIT_TERMINAL_PROMPT=0`.
- `gh_checks`: `gh api repos/<owner>/<repo>/commits/<branch>/check-runs`. A GET only.

## Permissions

`api` for its own namespace and `/api/notifications/own` is not needed. `network: true` for the checks. `storage: true`. A notification channel `alerts`. One agent tool, `second_lantern_state`.

## Test plan

- Property tests for P1 to P3 with random sequences (standard library, seeded).
- A local misbehaving server for P4 and P5: 404 with an HTML body, 200 with the wrong content type, a timeout, a huge body, invalid JSON, a redirect loop, a slow drip, a connection reset.
- Git tests on temporary repositories. File tests on temporary files.
