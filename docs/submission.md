# Second Lantern: features and functionality

When an agent says "it's live", a second lantern goes and looks.

Second Lantern is a Kiro Crew app. You keep a short list of claims per project. A claim is one sentence plus one read-only check:

- `url`: GET or HEAD a URL and compare the status code, and optionally the content type, a JSON field or a body text.
- `git_sync`: a local branch equals the remote branch, and the tree is clean.
- `gh_checks`: the latest GitHub checks on a branch passed.
- `file`: a file exists and contains, or does not contain, a text.

The checks run on a timer and on demand, with no model credits. Each claim shows as true, false, stale or not checked yet, with the evidence and the time. An old result is stale, never true.

When a claim turns from true to false, the app pushes one notification and retries until the gateway accepts it. Tests cover this with a fake gateway.

Agents get a read-only tool, `second_lantern_state`. A skill tells them to call it before they say something is live, deployed, pushed or passing. It answers `allTrue` only when every claim is true and fresh. Only the dashboard owner can add or remove claims.

The checks start only `git` and `gh`, with fixed arguments and no shell. Response bodies are capped at 64 KiB and 10 seconds. No secrets are stored.

On its first real run it found that Onibi's local `main` was behind the remote.
