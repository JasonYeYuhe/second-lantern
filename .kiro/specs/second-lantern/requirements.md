# Requirements: Second Lantern

An agent says "it's live". A second lantern goes and looks.

Second Lantern keeps a short list of **claims** per project. Each claim is one sentence plus one read-only check. The app re-runs the checks and shows each claim as true, false, stale or not checked yet, with the evidence.

## User stories and acceptance criteria

### R1. Claims
As the owner, I keep claims per project.
1. A claim has a project, a sentence, a check type, the check's settings and a check interval.
2. The check types are `url`, `git_sync`, `gh_checks` and `file`.
3. The app rejects a claim with an unknown type, a missing setting, a bad URL scheme, a bad branch or repository name, or an interval outside 60 to 86400 seconds.
4. Only the dashboard owner can add, change or remove a claim. An agent cannot.

### R2. Checks
1. `url`: GET or HEAD a URL the owner entered. It compares the status, optionally the content type, optionally that the body is JSON with a given field, optionally that the body contains a text.
2. `git_sync`: local `main` equals remote `main`, and the working tree is clean.
3. `gh_checks`: the latest GitHub check runs on a branch all passed.
4. `file`: a file exists, and contains or does not contain a given text.
5. Every check is read-only. The app starts no command that a user or an agent wrote.
6. A check never throws. Whatever happens, it returns a result with `ok`, a summary and evidence.

### R3. Untrusted input
1. A response body is read up to 64 KiB and for at most 10 seconds.
2. Evidence is plain text with control characters removed and a length cap.
3. Redirects are not followed unless the claim says so. Then they stay on the same host and stop after 5 hops.

### R4. Status
1. A claim with no result is `unchecked`.
2. A result older than the claim's interval is `stale`, whether it was ok or not.
3. Otherwise a claim is `true` when its last result was ok and `false` when it was not.

### R5. Scheduling
1. Checks run on demand and on a timer. The timer starts a check when 80% of the interval has passed.
2. No check uses model credits.

### R6. Notification
1. When a claim goes from true to false, the owner gets one notification.
2. A claim that stays false does not notify again. A claim that goes true and then false again does.
3. If the notification could not be delivered, the app tries again on the next tick.

### R7. Agent tool
1. An agent can call `second_lantern_state` to read the claims for a project, optionally after a fresh check.
2. The answer has no response bodies. It has only the status, the facts the app measured and the age of each result.
3. The answer says `allTrue` only when every claim is true and fresh.

### R8. Safety
1. Requests go only to URLs the owner entered.
2. No secrets are stored. GitHub reads use the existing `gh` sign-in.
3. The app asks for network access and storage, and nothing that controls chats.

## Correctness properties

- **P1 (stale is never true).** For any result and any time, if `now - checkedAt > interval` then the status is `stale`, never `true`.
- **P2 (notify once).** For any sequence of results, the number of notifications equals the number of steps where the previous result was ok and the next one is not ok.
- **P3 (evidence is kept).** For any sequence of results, the state keeps the latest result, the latest ok result and the latest failed result, and never loses one once seen.
- **P4 (total evaluation).** For any response (any status, content type, body, delay, redirect), evaluating a `url` check returns a result and does not raise.
- **P5 (bounded).** For any response, the bytes read are at most the cap and the run time is at most the limit plus a small margin.
- **P6 (read only).** Every process the app starts is `git` or `gh` with a fixed argument list. The list holds only validated values.
