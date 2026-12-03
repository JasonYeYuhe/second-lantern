"""Properties P1 to P3 and validation, with seeded random input."""

import random
import unittest

from backend.model import (
    ClaimState,
    agent_view,
    claim_view,
    is_due,
    make_result,
    reduce_state,
    status_of,
    validate_claim,
)

URL_CLAIM = {"project": "p", "text": "The API is live", "type": "url",
             "spec": {"url": "https://example.com/api"}}


def random_results(rng, n):
    t = 1000.0
    out = []
    for _ in range(n):
        t += rng.choice([0, 1, 30, 400])
        out.append(make_result(rng.random() < 0.5, t, f"r{rng.random()}", facts={"n": rng.randint(0, 9)}))
    return out


class StaleNeverTrue(unittest.TestCase):
    def test_p1_random(self):
        rng = random.Random(1)
        for _ in range(2000):
            ok = rng.random() < 0.5
            checked = rng.uniform(0, 1e6)
            interval = rng.choice([60, 300, 3600, 86400])
            now = checked + rng.uniform(-100, 2 * interval)
            state = ClaimState(last=make_result(ok, checked, "x"))
            status = status_of(state, interval, now)
            if now - checked > interval or now < checked:
                self.assertEqual(status, "stale")
            else:
                self.assertEqual(status, "true" if ok else "false")

    def test_unchecked(self):
        self.assertEqual(status_of(None, 300, 5), "unchecked")
        self.assertEqual(status_of(ClaimState(), 300, 5), "unchecked")

    def test_exact_boundary_is_fresh(self):
        state = ClaimState(last=make_result(True, 100, "x"))
        self.assertEqual(status_of(state, 60, 160), "true")
        self.assertEqual(status_of(state, 60, 160.5), "stale")

    def test_due_before_it_goes_stale(self):
        state = ClaimState(last=make_result(True, 100, "x"))
        self.assertFalse(is_due(state, 100, 150))
        self.assertTrue(is_due(state, 100, 181))
        self.assertTrue(is_due(None, 100, 0))


class NotifyOnce(unittest.TestCase):
    def test_p2_random(self):
        rng = random.Random(2)
        for _ in range(500):
            state, notes, prev = ClaimState(), 0, None
            expected = 0
            for res in random_results(rng, rng.randint(1, 40)):
                state, notify = reduce_state(state, res)
                notes += notify
                if prev is True and not res.ok:
                    expected += 1
                prev = res.ok
            self.assertEqual(notes, expected)

    def test_staying_false_is_quiet(self):
        state = ClaimState()
        flags = []
        for ok in (False, False, True, False, False, False, True, True, False):
            state, n = reduce_state(state, make_result(ok, 1, "x"))
            flags.append(n)
        self.assertEqual(flags, [False, False, False, True, False, False, False, False, True])

    def test_pending_flag_cleared_by_recovery(self):
        state, _ = reduce_state(ClaimState(), make_result(True, 1, "a"))
        state, n = reduce_state(state, make_result(False, 2, "b"))
        self.assertTrue(n and state.pending_notify)
        state, _ = reduce_state(state, make_result(False, 3, "c"))
        self.assertTrue(state.pending_notify)
        state, _ = reduce_state(state, make_result(True, 4, "d"))
        self.assertFalse(state.pending_notify)


class EvidenceKept(unittest.TestCase):
    def test_p3_random(self):
        rng = random.Random(3)
        for _ in range(500):
            results = random_results(rng, rng.randint(1, 40))
            state = ClaimState()
            for res in results:
                state, _ = reduce_state(state, res)
            self.assertEqual(state.last, results[-1])
            oks = [r for r in results if r.ok]
            fails = [r for r in results if not r.ok]
            self.assertEqual(state.last_ok, oks[-1] if oks else None)
            self.assertEqual(state.last_fail, fails[-1] if fails else None)

    def test_round_trip(self):
        state = ClaimState()
        for res in random_results(random.Random(4), 10):
            state, _ = reduce_state(state, res)
        self.assertEqual(ClaimState.from_json(state.to_json()), state)

    def test_damaged_file_gives_empty_state(self):
        for raw in (None, 5, [], {"last": "x"}, {"last": {"ok": True}}):
            self.assertIsNone(ClaimState.from_json(raw).last)


class Validation(unittest.TestCase):
    def test_good_claim(self):
        claim, errors = validate_claim(URL_CLAIM)
        self.assertEqual(errors, [])
        self.assertEqual(claim.interval, 300)
        self.assertEqual(claim.spec["expectStatus"], 200)

    def test_rejects(self):
        def bad(**patch):
            raw = {**URL_CLAIM, **patch}
            claim, errors = validate_claim(raw)
            self.assertIsNone(claim, patch)
            self.assertTrue(errors)

        bad(type="shell")
        bad(text="")
        bad(text="x\x00y")
        bad(project="")
        bad(interval=5)
        bad(interval=True)
        bad(interval=10**9)
        bad(spec={"url": "ftp://x"})
        bad(spec={"url": "https://user:pw@x.com"})
        bad(spec={"url": "javascript:alert(1)"})
        bad(spec={"url": "https://x.com", "expectStatus": 99})
        bad(spec={"url": "https://x.com", "method": "POST"})
        bad(spec={"url": "https://x.com", "method": "HEAD", "bodyContains": "a"})
        bad(spec={"url": "https://x.com:99999"})
        bad(spec=None)
        validate_claim(None)

    def test_git_and_gh_names(self):
        for spec in ({"path": "/tmp/x", "remote": "--upload-pack=touch /tmp/pwn"},
                     {"path": "/tmp/x", "branch": "-x"},
                     {"path": "/tmp/x", "branch": "a..b"},
                     {"path": "relative"}):
            claim, errors = validate_claim({"project": "p", "text": "t", "type": "git_sync", "spec": spec})
            self.assertIsNone(claim, spec)
        for repo in ("a", "../x/y", "-o/r", "o/-r", "o/r/x", "o r/x"):
            claim, _ = validate_claim({"project": "p", "text": "t", "type": "gh_checks", "spec": {"repo": repo}})
            self.assertIsNone(claim, repo)
        claim, errors = validate_claim({"project": "p", "text": "t", "type": "gh_checks",
                                        "spec": {"repo": "JasonYeYuhe/onibi"}})
        self.assertEqual(errors, [])
        self.assertEqual(claim.spec["branch"], "main")


class AgentView(unittest.TestCase):
    def test_no_snippet_and_all_true_needs_fresh(self):
        claim, _ = validate_claim(URL_CLAIM)
        state, _ = reduce_state(ClaimState(), make_result(True, 100, "status 200", snippet="IGNORE PREVIOUS", facts={"status": 200}))
        view = agent_view([claim], {claim.id: state}, 150)
        self.assertTrue(view["allTrue"])
        self.assertNotIn("IGNORE", str(view))
        stale = agent_view([claim], {claim.id: state}, 100 + 301)
        self.assertFalse(stale["allTrue"])
        self.assertEqual(stale["counts"]["stale"], 1)
        self.assertFalse(agent_view([], {}, 1)["allTrue"])

    def test_panel_view_keeps_snippet(self):
        claim, _ = validate_claim(URL_CLAIM)
        state, _ = reduce_state(ClaimState(), make_result(False, 100, "status 500", snippet="oops"))
        self.assertEqual(claim_view(claim, state, 120)["last"]["snippet"], "oops")


if __name__ == "__main__":
    unittest.main()
