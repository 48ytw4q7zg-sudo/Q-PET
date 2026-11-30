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
                      "steps": [{"name": step, "status": "completed", "conclusion": "success"}
                                for step in (*steps, f"Bind Q-PET source push base {self.sha} head {self.sha}")]}
                     for index, (name, steps) in enumerate(stable.REQUIRED_JOBS.items())]
        self.calls, self.extra_runs, self.after_jobs = [], [], None

    def get_json(self, url):
        self.calls.append(url)
        prefix = stable.API + "repos/" + stable.PROJECT
        assert url.startswith(prefix), url
        path = url[len(prefix):]
        if path == "/commits/main": return {"sha": self.sha}
        if path == "/actions/workflows/suite.yml": return {"id": 17, "path": ".github/workflows/suite.yml", "state": "active"}
        if path.startswith("/actions/workflows/suite.yml/runs?"):
            return copy.deepcopy({"workflow_runs": [self.run, *self.extra_runs], "total_count": 1 + len(self.extra_runs)})
        for run in [self.run, *self.extra_runs]:
            if path == f"/actions/runs/{run['id']}": return copy.deepcopy(run)
        if path == "/actions/runs/91/attempts/2/jobs?per_page=100&page=1":
            value = copy.deepcopy({"total_count": len(self.jobs), "jobs": self.jobs})
            if self.after_jobs: self.after_jobs()
            return value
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

    def test_dispatch_binds_main_source_in_every_required_job(self):
        client = Client()
        client.run["event"] = "workflow_dispatch"
        for job in client.jobs:
            job["steps"][-1]["name"] = f"Bind Q-PET source workflow_dispatch base {client.sha} head {client.sha}"
        self.assertEqual(stable.verified_main(client)["commit"], client.sha)

    def test_every_main_job_requires_the_exact_successful_source_binding(self):
        for index in range(len(stable.REQUIRED_JOBS)):
            for change in ("missing", "other_head", "other_base", "other_event", "skipped", "duplicate"):
                with self.subTest(job=index, change=change):
                    client = Client()
                    steps = client.jobs[index]["steps"]
                    if change == "missing": steps.pop()
                    elif change == "other_head":
                        steps[-1]["name"] = f"Bind Q-PET source push base {client.sha} head {'b' * 40}"
                    elif change == "other_base":
                        steps[-1]["name"] = f"Bind Q-PET source push base {'b' * 40} head {client.sha}"
                    elif change == "other_event":
                        steps[-1]["name"] = f"Bind Q-PET source workflow_dispatch base {client.sha} head {client.sha}"
                    elif change == "skipped": steps[-1]["conclusion"] = "skipped"
                    else: steps.append(copy.deepcopy(steps[-1]))
                    with self.assertRaises(Blocked): stable.verified_main(client)

    def test_new_run_or_attempt_during_job_collection_invalidates_old_success(self):
        for change in ("attempt", "new_pending_run", "new_failed_run", "old_run_failed"):
            with self.subTest(change=change):
                client = Client()
                def drift():
                    if change == "attempt": client.run["run_attempt"] = 3
                    elif change == "old_run_failed": client.run["conclusion"] = "failure"
                    else:
                        client.extra_runs.append({**client.run, "id": 92,
                                                  "status": "queued" if change == "new_pending_run" else "completed",
                                                  "conclusion": None if change == "new_pending_run" else "failure"})
                client.after_jobs = drift
                with self.assertRaises(Blocked): stable.verified_main(client)

    def test_rejects_failed_skipped_missing_or_wrong_commit_jobs(self):
        for change in ("skipped", "failure", "missing", "other_sha", "step_skipped", "step_missing", "old_attempt"):
            with self.subTest(change=change):
                client = Client()
                if change in {"skipped", "failure"}: client.jobs[-1]["conclusion"] = change
                elif change == "missing": client.jobs.pop()
                elif change == "other_sha": client.jobs[-1]["head_sha"] = "b" * 40
                elif change == "step_skipped": client.jobs[-1]["steps"][0]["conclusion"] = "skipped"
                elif change == "step_missing": client.jobs[-1]["steps"].pop(0)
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
