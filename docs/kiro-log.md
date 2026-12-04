# Kiro log

What Kiro did on Second Lantern, taken from `git log`, the three merged pull requests, the gateway log and the files in this repository. Times are JST.

## 0. Before the Kiro session: the brief

The brief was drafted with another AI assistant before the Kiro session. The code is Kiro's.

## 1. 3 December, 15:37 to 15:51: the first version (PR #1)

- Kiro wrote the spec in `.kiro/specs/second-lantern/`: `requirements.md` (R1 to R8), `design.md` and `tasks.md`. The requirements list six correctness properties, P1 to P6, such as "stale is never true" and "notify once".
- It wrote the backend (`model.py`, `checks.py`, `store.py`, `scheduler.py`, `notifier.py`, `routes.py`, `hooks.py`, `runtime.py`), the panel in `ui/src/App.tsx`, the skill and `app.json`.
- It wrote tests for P1 to P3 with seeded random sequences, a local misbehaving server for the `url` check, and temporary repositories for `git_sync`.
- [PR #1](https://github.com/JasonYeYuhe/second-lantern/pull/1) (`feat/app`) was merged at 15:38. `installed.json` records the install at 15:51.

What went wrong: Copilot could not review the pull request ("insufficient remaining quota"). Codex reviewed it two minutes after the merge and found three problems. None is fixed:

- `gh_checks` reads only the first 100 check runs.
- A failed commit-status request counts as "no legacy statuses", so a claim can pass that should fail.
- `Scheduler.stop()` gives up after 2 seconds but forgets the thread, so a second timer can start next to the old one.

## 2. 4 December, 13:11: hand edits (PR #2)

The timer did not see hand edits of `claims.json`. [PR #2](https://github.com/JasonYeYuhe/second-lantern/pull/2) (`feat/reload`) reloads the file when its time stamp or size changes, with tests.

Codex found two more problems after the merge. None is fixed:

- A hand edit that changes a claim's check but keeps its ID keeps the old evidence.
- A reload that reads malformed JSON drops every active claim.

## 3. 4 December, 13:19: start from disk (PR #3)

An update kept the old timer and an empty store. [PR #3](https://github.com/JasonYeYuhe/second-lantern/pull/3) (`fix/startup`) makes every enable stop any old timer and load the claims from disk. It also logs the number of claims at start.

Codex then reproduced the PR #1 timer problem for real: an old worker overwrote a newer failure in `states.json` with an older success. Not fixed.

## 4. 4 December, 13:20 to 13:27: the first real run

The app was updated at 13:27 (`installed.json`). The gateway log shows "timer started with 7 claims" at 13:27:51. The seven claims are about Onibi. At about 13:20 six were true and one was false: local `main` was behind remote `main`. `git` and `gh` confirmed it by hand.

## 5. 4 December, 23:49: a real failure, and a notification that never arrived

The Onibi board API answered 503 (`store_unavailable`). The claim "The board API is live" turned false, which is what the app is for. The notifier then failed 47 times with HTTPError, every 5 seconds from 23:49:16 to 23:53:10, until the claim turned true again. No notification arrived. The log does not say why the gateway refused.

## What was surprising

- The reviews came after the merges. Each pull request was merged before Codex finished, so every finding is still open.
- The panel did not load in the dashboard at 13:10 or 13:27 ("Failed to fetch dynamically imported module" for `ui/dist/index.mjs`). The timer and the checks ran anyway.
- `tests/test_app_flow.py` says it is skipped without `aiohttp`. It is not. It fails to import, because `backend/routes.py` imports `aiohttp` first.
- The Onibi `gh_checks` claim is true with 0 check runs and 1 legacy status. Its summary reads "0 check runs passed on main".
- The session stopped before task 10 (documents and screenshot). The boxes in `tasks.md` were never ticked, even for the finished tasks.

## 6. 5 December, from 01:44: this session

Kiro CLI, documents only. It read `app.json`, the backend, the skill, the spec, the tests, `git log`, the three pull requests with their review comments, `installed.json`, the stored claims and states, and the gateway log. It ran the tests with the gateway's Python: 54 ran, 54 passed. It wrote `README.md`, `docs/submission.md` and this log. It changed no app code. There is no `docs/panel.png`, so the README has no screenshot.
