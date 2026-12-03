"""git_sync, gh_checks and file checks on temporary repositories and fake runners."""

import json
import os
import subprocess
import tempfile
import unittest

from backend import checks
from backend.checks import check_file, check_gh_checks, check_git_sync, run_check
from backend.model import validate_claim


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True, env=env)


class GitSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.remote = os.path.join(root, "remote.git")
        self.work = os.path.join(root, "work")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.remote], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        git(self.work, "remote", "add", "origin", self.remote)
        with open(os.path.join(self.work, "a.txt"), "w") as fh:
            fh.write("a")
        git(self.work, "add", ".")
        git(self.work, "commit", "-q", "-m", "one")
        git(self.work, "push", "-q", "origin", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def spec(self, **extra):
        return {"path": self.work, "branch": "main", "remote": "origin", "requireClean": True, **extra}

    def test_in_sync_and_clean(self):
        r = check_git_sync(self.spec(), 1.0)
        self.assertTrue(r.ok, r.summary)
        self.assertEqual(r.facts["local"], r.facts["remote"])

    def test_dirty_tree(self):
        with open(os.path.join(self.work, "new.txt"), "w") as fh:
            fh.write("x")
        r = check_git_sync(self.spec(), 1.0)
        self.assertFalse(r.ok)
        self.assertEqual(r.facts["dirtyFiles"], 1)
        self.assertTrue(check_git_sync(self.spec(requireClean=False), 1.0).ok)

    def test_local_ahead(self):
        with open(os.path.join(self.work, "a.txt"), "w") as fh:
            fh.write("b")
        git(self.work, "commit", "-q", "-am", "two")
        r = check_git_sync(self.spec(), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("is not remote", r.summary)

    def test_not_a_repo_and_missing_branch_and_remote(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertFalse(check_git_sync(self.spec(path=empty), 1.0).ok)
        self.assertFalse(check_git_sync(self.spec(branch="nope"), 1.0).ok)
        self.assertFalse(check_git_sync(self.spec(remote="missing"), 1.0).ok)
        self.assertFalse(check_git_sync(self.spec(path="/no/such/dir"), 1.0).ok)

    def test_does_not_modify_the_repo(self):
        before = subprocess.run(["git", "-C", self.work, "for-each-ref"], capture_output=True, text=True).stdout
        check_git_sync(self.spec(), 1.0)
        after = subprocess.run(["git", "-C", self.work, "for-each-ref"], capture_output=True, text=True).stdout
        self.assertEqual(before, after)

    def test_every_process_is_git_with_a_list(self):
        seen = []

        def spy(argv, timeout):
            seen.append(argv)
            return checks._run(argv, timeout)

        check_git_sync(self.spec(), 1.0, runner=spy)
        self.assertTrue(seen)
        for argv in seen:
            self.assertIsInstance(argv, list)
            self.assertTrue(os.path.basename(argv[0]) == "git")
            self.assertTrue(any(a in ("rev-parse", "ls-remote", "status") for a in argv))


def fake(runs, status=None, code=0):
    def runner(argv, timeout):
        url = argv[-1]
        if code:
            return code, "", "gh: not logged in"
        if "check-runs" in url:
            return 0, json.dumps({"check_runs": runs}), ""
        return 0, json.dumps(status or {"state": "pending", "total_count": 0}), ""
    return runner


class GhChecks(unittest.TestCase):
    spec = {"repo": "o/r", "branch": "main"}

    def run_with(self, **kw):
        return check_gh_checks(self.spec, 1.0, runner=fake(**kw))

    def test_all_passed(self):
        r = self.run_with(runs=[{"status": "completed", "conclusion": "success", "name": "a"},
                                {"status": "completed", "conclusion": "skipped", "name": "b"}])
        self.assertTrue(r.ok, r.summary)

    def test_failed_running_and_none(self):
        r = self.run_with(runs=[{"status": "completed", "conclusion": "failure", "name": "unit\x00"}])
        self.assertFalse(r.ok)
        self.assertIn("1 failed", r.summary)
        self.assertFalse(self.run_with(runs=[{"status": "in_progress", "name": "a"}]).ok)
        none = self.run_with(runs=[])
        self.assertFalse(none.ok)
        self.assertIn("no checks reported", none.summary)

    def test_legacy_status_only(self):
        self.assertTrue(self.run_with(runs=[], status={"state": "success", "total_count": 2}).ok)
        self.assertFalse(self.run_with(runs=[], status={"state": "failure", "total_count": 2}).ok)

    def test_gh_failure_and_garbage(self):
        self.assertFalse(self.run_with(runs=[], code=1).ok)
        garbage = check_gh_checks(self.spec, 1.0, runner=lambda a, t: (0, "<html>", ""))
        self.assertFalse(garbage.ok)

    def test_uses_get_endpoints_only(self):
        seen = []

        def spy(argv, timeout):
            seen.append(argv)
            return 0, json.dumps({"check_runs": []}), ""

        check_gh_checks(self.spec, 1.0, runner=spy)
        for argv in seen:
            self.assertEqual(argv[1], "api")
            self.assertNotIn("-X", argv)
            self.assertNotIn("--method", argv)
            self.assertNotIn("-f", argv)
            self.assertNotIn("-F", argv)


class FileCheck(unittest.TestCase):
    def test_cases(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.txt")
            with open(path, "w") as fh:
                fh.write("hello lantern")
            self.assertTrue(check_file({"path": path}, 1.0).ok)
            self.assertTrue(check_file({"path": path, "contains": "lantern", "notContains": "oni"}, 1.0).ok)
            self.assertFalse(check_file({"path": path, "contains": "nope"}, 1.0).ok)
            self.assertFalse(check_file({"path": path, "notContains": "hello"}, 1.0).ok)
            self.assertFalse(check_file({"path": os.path.join(d, "missing")}, 1.0).ok)
            self.assertFalse(check_file({"path": d}, 1.0).ok)

    def test_big_file_cannot_prove_absence(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "big")
            with open(path, "wb") as fh:
                fh.write(b"a" * (checks.MAX_FILE_BYTES + 10))
            self.assertFalse(check_file({"path": path, "notContains": "zzz"}, 1.0).ok)

    def test_run_check_never_raises_on_odd_claims(self):
        claim, _ = validate_claim({"project": "p", "text": "t", "type": "file", "spec": {"path": "/dev/null"}})
        self.assertIsInstance(run_check(claim, 1.0).ok, bool)
        broken = type(claim)(claim.id, "p", "t", "git_sync", {}, 300)  # a spec with missing keys
        self.assertFalse(run_check(broken, 1.0).ok)


if __name__ == "__main__":
    unittest.main()
