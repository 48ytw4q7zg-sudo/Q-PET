"""The privileged CI attestor only accepts a fresh, complete, exact-tree proof."""
import copy
import io
import json
import pathlib
import unittest
import urllib.error
from unittest import mock

from tools.upstream import ci_gate as gate


BASE = "b" * 40
HEAD = "a" * 40
MERGE = "c" * 40
TREE = "d" * 40
BLOB = "e" * 40
REPO_ID = gate.REPOSITORY_ID
RUN_ID = 456
WORKFLOW_ID = 789
PREFIX = f"/repos/{gate.REPOSITORY}"


def repository():
    return {"id": REPO_ID, "full_name": gate.REPOSITORY, "default_branch": "main"}


def checkout_log(sha=MERGE, windows=False):
    executable = '"C:\\Program Files\\Git\\bin\\git.exe"' if windows else "/usr/bin/git"
    return ("\ufeff2026-11-30T15:05:08.0000000Z Complete job name: sample\n"
            f"2026-11-30T15:05:09.9748637Z ##[group]{gate.CHECKOUT_STEP}\n"
            "2026-11-30T15:05:22.5945836Z ##[endgroup]\n"
            f"2026-11-30T15:05:22.6364209Z [command]{executable} log -1 --format=%H\n"
            f"2026-11-30T15:05:22.6712490Z {sha}\n"
            "2026-11-30T15:05:22.6753128Z ##[group]Removing auth\n"
            "2026-11-30T15:05:22.9999000Z ##[endgroup]\n"
            "2026-11-30T15:05:22.9999990Z ##[group]Run next trusted step\n")


class FakeApi:
    def __init__(self, event="pull_request"):
        self.calls = []
        self.writes = []
        self.hooks = {}
        self.counts = {}
        self.run = {"id": RUN_ID, "workflow_id": WORKFLOW_ID,
                    "name": gate.WORKFLOW_NAME, "path": gate.WORKFLOW_PATH,
                    "run_attempt": 1, "head_sha": HEAD if event == "pull_request" else BASE,
                    "head_branch": "feature" if event == "pull_request" else "main",
                    "repository": repository(), "head_repository": repository(),
                    "event": event, "status": "completed", "conclusion": "success",
                    "pull_requests": [{"number": 7}] if event == "pull_request" else []}
        self.pr = {"number": 7, "state": "open", "merged": False,
                   "mergeable": True, "merge_commit_sha": MERGE,
                   "head": {"sha": HEAD, "ref": "feature", "repo": repository()},
                   "base": {"sha": BASE, "ref": "main", "repo": repository()}}
        self.main = BASE
        self.merge = MERGE
        self.parents = [BASE, HEAD]
        self.blobs = {BASE: BLOB, HEAD: BLOB, MERGE: BLOB}
        self.jobs = []
        self.logs = {}
        for index, (name, required) in enumerate(gate.REQUIRED_JOBS.items(), 1):
            steps = [{"name": "Set up job", "number": 1, "status": "completed", "conclusion": "success"},
                     {"name": gate.CHECKOUT_STEP, "number": 2, "status": "completed", "conclusion": "success",
                      "started_at": "2026-11-30T15:05:09Z", "completed_at": "2026-11-30T15:05:22Z"}]
            steps += [{"name": step, "number": number, "status": "completed", "conclusion": "success"}
                      for number, step in enumerate(required, 3)]
            self.jobs.append({"id": index, "run_id": RUN_ID, "run_attempt": 1,
                              "head_sha": self.run["head_sha"], "name": name,
                              "status": "completed", "conclusion": "success", "steps": steps})
            self.logs[index] = checkout_log(MERGE if event == "pull_request" else BASE,
                                            windows="Windows" in name or "windows" in name)
        self.event = {"action": "completed", "repository": repository(), "workflow_run": copy.deepcopy(self.run)}

    def get(self, path):
        self.calls.append(path)
        self.counts[path] = self.counts.get(path, 0) + 1
        if path in self.hooks:
            self.hooks[path](self.counts[path])
        if path == PREFIX:
            result = repository()
        elif path == f"{PREFIX}/actions/runs/{RUN_ID}":
            result = self.run
        elif path == f"{PREFIX}/actions/workflows/suite.yml":
            result = {"id": WORKFLOW_ID, "path": gate.WORKFLOW_PATH, "name": gate.WORKFLOW_NAME, "state": "active"}
        elif path == f"{PREFIX}/git/ref/heads/main":
            result = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.main}}
        elif path == f"{PREFIX}/pulls/7":
            result = self.pr
        elif path == f"{PREFIX}/git/ref/pull/7/merge":
            result = {"ref": "refs/pull/7/merge", "object": {"type": "commit", "sha": self.merge}}
        elif path == f"{PREFIX}/git/commits/{MERGE}":
            result = {"sha": MERGE, "tree": {"sha": TREE}, "parents": [{"sha": sha} for sha in self.parents]}
        elif path.startswith(f"{PREFIX}/contents/{gate.WORKFLOW_PATH}?ref="):
            sha = path.rsplit("=", 1)[1]
            result = {"type": "file", "path": gate.WORKFLOW_PATH, "sha": self.blobs[sha], "size": 1000}
        elif path == f"{PREFIX}/actions/runs/{RUN_ID}/attempts/1/jobs?per_page=100&page=1":
            result = {"total_count": len(self.jobs), "jobs": self.jobs}
        else:
            raise AssertionError("Unexpected API read: " + path)
        return copy.deepcopy(result)

    def log_prefix(self, job_id):
        return self.logs[job_id]

    def post(self, path, payload):
        self.writes.append((path, payload))
        return {"state": payload["state"]}


class AttestationTests(unittest.TestCase):
    def check(self, api, state="success", writes=1):
        result = gate.attest(api, api.event, BASE, BLOB, publish=True)
        self.assertEqual(state, result["state"], result)
        self.assertEqual(writes, len(api.writes), result)
        if writes:
            self.assertEqual(state, api.writes[0][1]["state"])
            self.assertEqual("qpet/upstream-integration", api.writes[0][1]["context"])
        return result

    def test_pr_attests_real_merge_but_sets_status_on_current_head(self):
        api = FakeApi()
        proof = self.check(api)
        self.assertEqual(MERGE, proof["testedSha"])
        self.assertEqual(HEAD, proof["targetSha"])
        self.assertEqual(BASE, proof["baseSha"])
        self.assertEqual(TREE, proof["testedTree"])
        self.assertEqual(f"{PREFIX}/statuses/{HEAD}", api.writes[0][0])
        self.assertEqual(5, len(proof["jobIds"]))

    def test_main_push_requires_current_exact_main_in_all_jobs(self):
        api = FakeApi("push")
        proof = self.check(api)
        self.assertEqual(BASE, proof["testedSha"])
        self.assertEqual(f"{PREFIX}/statuses/{BASE}", api.writes[0][0])

    def test_default_is_dry_run(self):
        api = FakeApi()
        result = gate.attest(api, api.event, BASE, BLOB)
        self.assertEqual("success", result["state"])
        self.assertFalse(api.writes)

    def test_fork_closed_missing_association_or_wrong_event_never_attested(self):
        cases = [lambda a: a.pr["head"]["repo"].update(full_name="attacker/Q-PET", id=12),
                 lambda a: a.pr.update(state="closed", merged=True),
                 lambda a: a.run.update(pull_requests=[]),
                 lambda a: a.run.update(pull_requests=[{"number": 7}, {"number": 8}]),
                 lambda a: a.run.update(event="workflow_dispatch"),
                 lambda a: a.run.update(path=".github/workflows/forged.yml"),
                 lambda a: a.run.update(workflow_id=999)]
        for mutation in cases:
            with self.subTest(mutation=mutation):
                api = FakeApi()
                mutation(api)
                self.check(api, "refused", 0)

    def test_head_base_ref_parent_or_attempt_mismatch_refuses(self):
        cases = [lambda a: a.pr["head"].update(sha="1" * 40),
                 lambda a: a.pr["base"].update(sha="1" * 40),
                 lambda a: setattr(a, "main", "1" * 40),
                 lambda a: setattr(a, "merge", "1" * 40),
                 lambda a: setattr(a, "parents", [HEAD, BASE]),
                 lambda a: a.run.update(run_attempt=2),
                 lambda a: a.run["repository"].update(id=124)]
        for mutation in cases:
            with self.subTest(mutation=mutation):
                api = FakeApi()
                mutation(api)
                self.check(api, "refused", 0)

    def test_all_five_job_identities_and_required_steps_must_succeed(self):
        cases = [lambda a: a.jobs.pop(),
                 lambda a: a.jobs.append(copy.deepcopy(a.jobs[0])),
                 lambda a: a.jobs[0].update(head_sha="1" * 40),
                 lambda a: a.jobs[0].update(run_id=999),
                 lambda a: a.jobs[0].update(run_attempt=2),
                 lambda a: a.jobs[0].update(conclusion="failure"),
                 lambda a: a.jobs[0]["steps"].pop(),
                 lambda a: a.jobs[0]["steps"][-1].update(conclusion="skipped"),
                 lambda a: a.jobs[0]["steps"][1].update(number=3)]
        for mutation in cases:
            with self.subTest(mutation=mutation):
                api = FakeApi()
                mutation(api)
                self.check(api, "failure")

    def test_only_intended_os_counterpart_may_be_skipped(self):
        api = FakeApi()
        for job in api.jobs:
            name = gate.ALLOWED_SKIPS.get(job["name"])
            if name:
                job["steps"].append({"name": name, "number": 50, "status": "completed", "conclusion": "skipped"})
        self.check(api)
        api = FakeApi()
        api.jobs[0]["steps"].append({"name": "Unreviewed bypass", "number": 50, "status": "completed", "conclusion": "skipped"})
        self.check(api, "failure")

    def test_run_failure_clears_previous_green_after_identity_is_rechecked(self):
        api = FakeApi()
        api.run["conclusion"] = api.event["workflow_run"]["conclusion"] = "failure"
        self.check(api, "failure")

    def test_same_head_workflow_changes_cannot_forge_checks(self):
        for sha in (HEAD, MERGE, BASE):
            with self.subTest(sha=sha):
                api = FakeApi()
                api.blobs[sha] = "f" * 40
                self.check(api, "failure")

    def test_all_jobs_must_have_tested_current_merge_not_metadata_head(self):
        for wrong in (HEAD, BASE, "1" * 40):
            with self.subTest(wrong=wrong):
                api = FakeApi()
                api.logs[1] = checkout_log(wrong)
                self.check(api, "failure")

    def test_final_recheck_rejects_reruns_closed_pr_head_or_base_movement(self):
        mutations = [lambda a: a.run.update(run_attempt=2),
                     lambda a: a.pr.update(state="closed", merged=True),
                     lambda a: a.pr["head"].update(sha="1" * 40),
                     lambda a: setattr(a, "main", "1" * 40),
                     lambda a: setattr(a, "merge", "1" * 40)]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                api = FakeApi()
                api.hooks[f"{PREFIX}/actions/runs/{RUN_ID}"] = lambda count: mutation(api) if count == 2 else None
                self.check(api, "refused", 0)

    def test_failed_run_is_not_written_to_head_that_changed(self):
        api = FakeApi()
        api.jobs[0]["conclusion"] = "failure"
        api.hooks[f"{PREFIX}/actions/runs/{RUN_ID}"] = lambda count: api.pr["head"].update(sha="1" * 40) if count == 2 else None
        self.check(api, "refused", 0)

    def test_rerun_started_during_final_pr_reads_cannot_receive_old_green(self):
        api = FakeApi()
        api.hooks[f"{PREFIX}/actions/runs/{RUN_ID}"] = lambda count: api.run.update(run_attempt=2) if count == 3 else None
        self.check(api, "refused", 0)

    def test_status_write_is_never_retried_after_unknown_delivery(self):
        api = FakeApi()
        def uncertain(path, payload):
            api.writes.append((path, payload))
            raise gate.ApiFailure("status delivery uncertain")
        api.post = uncertain
        with self.assertRaises(gate.ApiFailure):
            gate.attest(api, api.event, BASE, BLOB, publish=True)
        self.assertEqual(1, len(api.writes))


class CheckoutLogTests(unittest.TestCase):
    def setUp(self):
        self.step = FakeApi().jobs[0]["steps"][1]

    def test_real_linux_and_windows_checkout_formats(self):
        for windows in (False, True):
            self.assertEqual(MERGE, gate.checkout_sha(checkout_log(windows=windows), self.step))

    def test_api_step_timestamps_accept_documented_explicit_utc_offsets(self):
        self.step.update(started_at="2026-11-30T07:05:09.000-08:00",
                         completed_at="2026-11-30T07:05:22.000-08:00")
        self.assertEqual(MERGE, gate.checkout_sha(checkout_log(), self.step))

    def test_later_candidate_output_cannot_replace_first_checkout_sha(self):
        text = checkout_log() + (f"2026-11-30T15:05:22.9999995Z [command]/usr/bin/git log -1 --format=%H\n"
                                 f"2026-11-30T15:05:22.9999997Z {HEAD}\n")
        self.assertEqual(MERGE, gate.checkout_sha(text, self.step))

    def test_missing_duplicate_outside_time_or_truncated_logs_fail_closed(self):
        text = checkout_log()
        bad = [text.replace("[command]/usr/bin/git log -1 --format=%H", "untrusted output"),
               text.replace("##[group]Removing auth", f"[command]/usr/bin/git log -1 --format=%H\n2026-11-30T15:05:22.6753130Z {MERGE}"),
               text.replace("15:05:22.636", "15:05:29.636"),
               text.split("##[group]Run next")[0],
               text.replace(MERGE, "not-a-sha"),
               text.replace(gate.CHECKOUT_STEP, "Run untrusted-command")]
        for value in bad:
            with self.subTest(value=value[:40]):
                with self.assertRaises(gate.CheckFailure):
                    gate.checkout_sha(value, self.step)


class TransportTests(unittest.TestCase):
    def test_log_redirect_does_not_forward_github_authorization(self):
        api = gate.GitHubApi("secret-test-token")
        signed = "https://productionresultssa1.blob.core.windows.net/actions-results/job.txt?sig=opaque"
        redirect = urllib.error.HTTPError("https://api.github.com/log", 302, "Found", {"Location": signed}, None)
        response = io.BytesIO(checkout_log().encode())
        with mock.patch.object(api.opener, "open", side_effect=[redirect, response]) as opened:
            self.assertIn(MERGE, api.log_prefix(1))
        first, second = [call.args[0] for call in opened.call_args_list]
        self.assertEqual("Bearer secret-test-token", first.get_header("Authorization"))
        self.assertIsNone(second.get_header("Authorization"))
        self.assertEqual(signed, second.full_url)

    def test_log_redirects_to_untrusted_hosts_or_second_redirect_are_rejected(self):
        for url in ("http://production.blob.core.windows.net/a", "https://evil.example/a",
                    "https://api.github.com@evil.example/a", "https://blob.core.windows.net.evil.example/a"):
            with self.subTest(url=url):
                api = gate.GitHubApi("secret")
                redirect = urllib.error.HTTPError("https://api.github.com/log", 302, "Found", {"Location": url}, None)
                with mock.patch.object(api.opener, "open", side_effect=redirect) as opened:
                    with self.assertRaises(gate.ApiFailure):
                        api.log_prefix(1)
                self.assertEqual(1, opened.call_count)
        api = gate.GitHubApi("secret")
        first = urllib.error.HTTPError("https://api.github.com/log", 302, "Found", {
            "Location": "https://production.blob.core.windows.net/job.txt"}, None)
        second = urllib.error.HTTPError("https://production.blob.core.windows.net/job.txt", 302, "Found", {
            "Location": "https://evil.example/job.txt"}, None)
        with mock.patch.object(api.opener, "open", side_effect=[first, second]) as opened:
            with self.assertRaises(gate.ApiFailure):
                api.log_prefix(1)
        self.assertEqual(2, opened.call_count)
        self.assertIsNone(opened.call_args_list[1].args[0].get_header("Authorization"))

    def test_log_prefix_is_bounded_even_for_large_windows_build_logs(self):
        api = gate.GitHubApi("secret")
        response = io.BytesIO(checkout_log().encode() + b"x" * (gate.LOG_PREFIX_LIMIT * 2))
        with mock.patch.object(api.opener, "open", return_value=response):
            prefix = api.log_prefix(1)
        self.assertLessEqual(len(prefix.encode()), gate.LOG_PREFIX_LIMIT)

    def test_workflow_uses_trusted_checkout_and_no_candidate_artifacts(self):
        root = pathlib.Path(__file__).resolve().parents[3]
        text = (root / ".github/workflows/ci-attestation.yml").read_text()
        self.assertIn("workflow_run:", text)
        self.assertIn("workflows: [Unified companion suite]", text)
        self.assertIn("ref: ${{ github.sha }}", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("statuses: write", text)
        self.assertNotIn("pull_request_target", text)
        self.assertNotIn("download-artifact", text)
        self.assertNotIn("secrets: inherit", text)
        self.assertNotIn("github.event.workflow_run.head_sha }}", text)


if __name__ == "__main__":
    unittest.main()
