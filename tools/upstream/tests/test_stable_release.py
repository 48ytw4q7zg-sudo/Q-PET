from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stable_release as stable
from upstream_lib import Blocked


class Client:
    def __init__(self):
        self.sha = "a" * 40
        self.run = {"id": 91, "run_attempt": 2, "workflow_id": 17,
                    "path": ".github/workflows/suite.yml", "head_sha": self.sha,
                    "head_branch": "main", "event": "push", "status": "completed", "conclusion": "success",
                    "repository": {"full_name": stable.PROJECT}, "head_repository": {"full_name": stable.PROJECT}}
        self.jobs = [{"id": index + 1, "name": name, "run_id": 91, "run_attempt": 2,
                      "head_sha": self.sha, "status": "completed", "conclusion": "success",
                      "steps": [{"name": step, "status": "completed", "conclusion": "success"} for step in steps]}
                     for index, (name, steps) in enumerate(stable.REQUIRED_JOBS.items())]
        self.calls = []

    def get_json(self, url):
        self.calls.append(url)
        prefix = stable.API + "repos/" + stable.PROJECT
        assert url.startswith(prefix), url
        path = url[len(prefix):]
        if path == "/commits/main": return {"sha": self.sha}
        if path == "/actions/workflows/suite.yml": return {"id": 17, "path": ".github/workflows/suite.yml", "state": "active"}
        if path.startswith("/actions/workflows/suite.yml/runs?"): return {"workflow_runs": [self.run]}
        if path == "/actions/runs/91": return self.run
        if path == "/actions/runs/91/attempts/2/jobs?per_page=100&page=1": return {"total_count": len(self.jobs), "jobs": self.jobs}
        raise AssertionError(url)


class StableReleaseTests(unittest.TestCase):
    def test_accepts_exact_main_with_all_real_suite_jobs_and_steps(self):
        client = Client()
        evidence = stable.verified_main(client)
        self.assertEqual(evidence["commit"], client.sha)
        self.assertEqual(evidence["runId"], 91)
        self.assertEqual(evidence["runAttempt"], 2)
        self.assertEqual(evidence["url"], f"https://github.com/{stable.PROJECT}/actions/runs/91")
        self.assertTrue(any("attempts/2/jobs" in url for url in client.calls))

    def test_rejects_failed_skipped_missing_or_wrong_commit_jobs(self):
        for change in ("skipped", "failure", "missing", "other_sha", "step_skipped", "step_missing", "old_attempt"):
            with self.subTest(change=change):
                client = Client()
                if change in {"skipped", "failure"}: client.jobs[-1]["conclusion"] = change
                elif change == "missing": client.jobs.pop()
                elif change == "other_sha": client.jobs[-1]["head_sha"] = "b" * 40
                elif change == "step_skipped": client.jobs[-1]["steps"][-1]["conclusion"] = "skipped"
                elif change == "step_missing": client.jobs[-1]["steps"].pop()
                else: client.jobs[-1]["run_attempt"] = 1
                with self.assertRaises(Blocked): stable.verified_main(client)

    def test_rejects_fork_pr_other_workflow_or_unverified_head(self):
        for patch in ({"head_sha": "b" * 40}, {"event": "pull_request"}, {"head_branch": "feature"},
                      {"workflow_id": 18}, {"path": ".github/workflows/other.yml"}, {"conclusion": "failure"},
                      {"head_repository": {"full_name": "other/Q-PET"}}):
            client = Client(); client.run.update(patch)
            with self.subTest(patch=patch), self.assertRaises(Blocked): stable.verified_main(client)

    def test_recheck_binds_same_head_and_latest_attempt(self):
        client = Client()
        evidence = stable.verified_main(client)
        client.run["run_attempt"] = 3
        with self.assertRaises(Blocked): stable.verified_main(client, expected=evidence)
        client = Client(); evidence = stable.verified_main(client)
        client.sha = "b" * 40
        with self.assertRaises(Blocked): stable.verified_main(client, expected=evidence)

    def test_historical_commit_verification_does_not_substitute_current_main(self):
        client = Client()
        historical = client.sha
        client.sha = "b" * 40
        evidence = stable.verified_commit(client, historical)
        self.assertEqual(evidence["commit"], historical)
        self.assertFalse(any(url.endswith("/commits/main") for url in client.calls))
        with self.assertRaises(Blocked): stable.verified_main(client)
        client.run["run_attempt"] = 3
        with self.assertRaises(Blocked): stable.verified_commit(client, historical, expected=evidence)


if __name__ == "__main__": unittest.main()
