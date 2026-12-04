# Second Lantern

When an agent says "it's live", a second lantern goes and looks.

Second Lantern is a Kiro Crew app. You keep a short list of claims per project. A claim is one sentence plus one read-only check. The app runs the checks on a timer and on demand, and shows each claim as true, false, stale or not checked yet, with the evidence and the time. The checks use no model credits.

## Why it exists

On the night of 3 December 2026 a crew finished [Onibi](https://github.com/JasonYeYuhe/onibi). Every test was green, and the crew reported the API as live. It was not. A Git-triggered deployment had shipped with no functions, and the API answered 404 for more than 13 hours, until someone opened the site.

The tests checked the code. Nobody checked the claim. Second Lantern checks the claim.

## Install

```sh
kirocrew app install https://github.com/JasonYeYuhe/second-lantern.git
```

`--ref <branch or tag>` installs a different branch or tag. Then open the Kiro Crew dashboard, enable Second Lantern, and approve its agent tool `second_lantern_state`. The panel is at `/apps/second-lantern`.

## What it does

### Four check types

| Type | What it checks |
|---|---|
| `url` | A GET or HEAD to a URL you entered. It compares the status code (default 200), and optionally the content type, a field in a JSON body, or a text in the body. Redirects are not followed unless the claim says so. Then they stay on the same host and stop after 5 hops. The body is read up to 64 KiB and for at most 10 seconds. |
| `git_sync` | A local branch equals the same branch on the remote, and the working tree is clean. The branch defaults to `main`, the remote to `origin`, and the clean-tree rule can be turned off. It runs `git rev-parse`, `git ls-remote` and `git status --porcelain`. |
| `gh_checks` | The latest GitHub check runs on a branch all passed, plus the legacy commit status if there is one. It uses `gh api` with GET requests and your existing `gh` sign-in. |
| `file` | A file exists, and contains or does not contain a given text. |

Every check is read-only. The only programs the app starts are `git` and `gh`, with fixed argument lists, no shell, and only validated values. A check never throws. Whatever happens, it returns a result with `ok`, a one-line summary and the facts it measured.

Each claim has an interval from 60 to 86400 seconds (default 300). The timer starts a check once 80% of the interval has passed.

### States

- **true**: the last result passed and is younger than the interval.
- **false**: the last result failed and is younger than the interval.
- **not checked yet**: there is no result.
- **stale**: the last result is older than the interval, whether it passed or failed. A stale claim is never shown as true.

### One notification per change from true to false

When a claim goes from true to false, the app sends one notification on its `alerts` channel ("Claim turned false"). A claim that stays false does not notify again. A claim that goes true and then false again notifies again. If the push could not be delivered, the app tries again on the next tick.

### The agent tool

`second_lantern_state` lets an agent read the claims for a project, optionally with `refresh: true` to run the checks first. The answer holds `allTrue` and one row per claim with its status, the facts the app measured and the age of the result. It holds no response bodies. `allTrue` is true only when every claim is true and fresh. The included skill (`skills/second-lantern/SKILL.md`) tells agents to call the tool before they say something is live, deployed, pushed or passing.

The tool is read-only. Only the dashboard owner can add or remove claims, or run checks from the panel. The routes refuse anyone else with 403.

## Permissions

From `app.json`:

| Permission | Why |
|---|---|
| `api`: `/api/apps/second-lantern`, `/api/apps/second-lantern/*` | Its own routes only: state, claims, checks and the agent tool. |
| `storage: true` | Claims and results are kept as JSON files in the app's data folder. |
| `network: true` | The `url` checks, and `git ls-remote` and `gh api` for the other checks. Requests go only to URLs and repositories the owner entered. |
| Notification channel `alerts` | The one notification when a claim turns false. |
| Agent tool `second_lantern_state` | Read-only access to the claims for agents. |

It stores no secrets. It asks for nothing that controls chats.

## First real run

The app was first installed in Kiro Crew on 3 December 2026 at 15:51 JST and last updated on 4 December at 13:27 JST (from `installed.json`). Two fixes came out of using it:

- [PR #2](https://github.com/JasonYeYuhe/second-lantern/pull/2): the timer now reloads `claims.json` when it is edited by hand.
- [PR #3](https://github.com/JasonYeYuhe/second-lantern/pull/3): an update kept the old timer and an empty store. Now every enable stops any old timer and loads the claims from disk.

At about 13:20 JST, right after PR #3 was merged, it checked seven claims about Onibi. Six were true. One was false: the local `main` was behind the remote `main`. Running `git` and `gh` by hand confirmed it. The gateway log shows the timer starting with 7 claims at 13:27:51 JST.

The seven claims are: the Onibi page is live, its service worker is served, the board API is live, the pull API is live, local `main` equals remote `main` with a clean tree, the GitHub checks on `main` passed, and the repository has an MIT licence file.

Later that night it caught a real failure. At 23:49 JST the board API answered 503 (`store_unavailable`), and the claim "The board API is live" turned false. The app tried to send the notification, but the gateway refused the push. The log has 47 lines of "notification not delivered (HTTPError)", one every 5 seconds, from 23:49:16 to 23:53:10. They stop when the claim turned true again. So no notification arrived for that failure.

## Tests

The tests use only the standard library, except `tests/test_app_flow.py`, which needs `aiohttp`. The Kiro Crew gateway ships `aiohttp`, so run the tests with its Python:

```sh
/Applications/KiroCrew.app/Contents/Resources/backend-dist/kirocrew-backend-arm64/bin/python3.12 -s -B -m unittest discover -s tests -t .
```

On 5 December 2026 this ran 54 tests, and all 54 passed.

With a Python that has no `aiohttp`, the 48 other tests pass, and `test_app_flow` fails to import. Its docstring says it is skipped in that case, but it is not.

The tests cover the status rules and the notify-once rule with seeded random sequences, `url` checks against a local server that misbehaves (404 with HTML, wrong content type, timeouts, huge and slow bodies, bad JSON, redirect loops, connection resets), `git_sync` on temporary repositories, `gh_checks` with a fake runner, and an end-to-end flow with a fake gateway.

## Limitations

- **The notification is covered by tests only.** A test with a fake gateway shows one push when a claim goes from true to false. In the real gateway, the one true-to-false change in the log (23:49 JST on 4 December) ended in 47 refused pushes with HTTPError. The log does not say why. Nobody has confirmed that a notification ever arrived through the real gateway.
- **The panel was not seen working.** On 4 December at 13:10 and 13:27 JST the dashboard log shows "Failed to fetch dynamically imported module" for `/apps/second-lantern/ui/dist/index.mjs`. I found no later log line that shows the panel loading. The timer, the checks and the stored results work without it.
- **There is no edit in the panel.** You can add and remove claims there. To change a claim, edit `claims.json` by hand or remove and add it.
- **Automated review findings are still open.** Codex reviewed each pull request after it was merged. Its findings are not fixed:
  - `gh_checks` reads only the first 100 check runs.
  - `gh_checks` treats a failed commit-status request as "no legacy statuses", which can pass a claim it should fail.
  - If a check is still running when the app is disabled or updated, the old timer can outlive the 2-second wait and run next to the new one. Codex reproduced the old timer overwriting a newer result in `states.json`.
  - A hand edit that changes a claim's check but keeps its ID keeps the old evidence, so the claim can show true for a target that was never checked.
  - A reload that reads malformed `claims.json` drops every active claim until the file is valid again.
- A `gh_checks` claim passes on a legacy commit status alone. The Onibi claim is true with 0 check runs and 1 legacy status, and its summary reads "0 check runs passed on main".
- The checks run on the computer where Kiro Crew runs, with its network and its `gh` sign-in. A page can look fine from there and broken somewhere else.
- No screenshot yet.

## Licence

MIT. See [LICENSE](LICENSE).
