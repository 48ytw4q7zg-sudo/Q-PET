"""Accept exact official main source only with independent full-suite proof.

A status is a discovery pointer, never authority. The verifier checks the
attestor's immutable controller files, source-bound proof step, complete source
jobs and latest attempts. Candidate workflows/artifacts are never executed.
"""
from __future__ import annotations

from pathlib import Path
import re

import attest_suite as policy
from upstream_lib import API, Blocked, OfficialClient, checked_sha

PROJECT = policy.PROJECT
WORKFLOW = policy.WORKFLOW
REQUIRED_JOBS = policy.REQUIRED_JOBS
number = policy.number
# Only the small privileged controller is pinned. Ordinary suite/source changes
# do not require an updater trust rotation; changing this policy does.
ATTESTOR_WORKFLOW_BLOB = "0b177321c65d5ec87279e794a74300bef249c907"


class Reader:
    def __init__(self, client):
        self.client = client
        self.immutable = {}

    def request(self, method, path, body=None):
        if method != "GET" or body is not None or not path.startswith("/") and path != "":
            raise policy.AttestationError("Stable verification is read-only.")
        immutable = re.fullmatch(r"/git/(?:commits|trees)/[0-9a-f]{40}|/compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}\?per_page=1", path)
        if immutable and path in self.immutable:
            return self.immutable[path]
        value = self.client.get_json(API + "repos/" + PROJECT + path)
        if immutable:
            self.immutable[path] = value
        return value


def policy_blob() -> str:
    source = Path(policy.__file__)
    if source.stat().st_size > 128 * 1024:
        raise policy.AttestationError("Installed verification policy exceeds its size bound.")
    return policy.blob_sha(source.read_bytes())


def latest_proof_status(api, commit: str) -> dict:
    statuses = []
    for page in range(1, 11):
        rows = api.request("GET", f"/commits/{commit}/statuses?per_page=100&page={page}")
        if not isinstance(rows, list):
            raise policy.AttestationError("Independent status evidence is incomplete.")
        statuses.extend(row for row in rows if isinstance(row, dict) and row.get("context") == policy.CONTEXT)
        if len(rows) < 100:
            break
    else:
        raise policy.AttestationError("Independent status history exceeds its bounded limit.")
    if not statuses or any(not number(row.get("id")) for row in statuses):
        raise policy.AttestationError("The exact source has no independent suite proof.")
    latest = max(statuses, key=lambda row: row["id"])
    if latest.get("state") != "success":
        raise policy.AttestationError("The latest independent suite proof is not successful.")
    return latest


def verified_jobs(client: OfficialClient, run: dict, commit: str, extra_steps: tuple[str, ...] = ()) -> None:
    if checked_sha(commit) != run.get("head_sha"):
        raise Blocked("The suite source identity changed.")
    try:
        policy.verified_jobs(Reader(client), run, extra_steps)
    except policy.AttestationError as exc:
        raise Blocked(str(exc)) from None


def verified_main(client: OfficialClient, expected: dict | None = None) -> dict:
    prefix = API + "repos/" + PROJECT
    commit = checked_sha(client.get_json(prefix + "/commits/main").get("sha"))
    result = verified_commit(client, commit, expected)
    if client.get_json(prefix + "/commits/main").get("sha") != commit:
        raise Blocked("Q-PET main changed during verification; generate a new preview.")
    return result


def verified_commit(client: OfficialClient, commit: str, expected: dict | None = None) -> dict:
    """Verify current or historical main for a stable, official suite release."""
    commit = checked_sha(commit)
    if expected is not None and expected.get("commit") != commit:
        raise Blocked("The previewed Q-PET source changed; generate a new preview.")
    api = Reader(client)
    try:
        repository = policy.get(api, "")
        if not policy.same_repo(repository) or repository.get("default_branch") != "main":
            raise policy.AttestationError("Stable updates require the official Q-PET main repository.")
        main = policy.sha(policy.obj(policy.get(api, "/git/ref/heads/main").get("object")).get("sha"))
        policy.ancestor(api, commit, main)
        source = policy.get(api, "/git/commits/" + commit)
        if source.get("sha") != commit:
            raise policy.AttestationError("Stable source identity changed.")
        source_tree = policy.sha(policy.obj(source.get("tree")).get("sha"))
        run = policy.latest_suite_run(api, commit, "main")
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            raise policy.AttestationError("The latest exact-source suite run has not completed successfully.")
        if expected is not None and any(expected.get(key) != run[field] for key, field in
                                        (("runId", "id"), ("runAttempt", "run_attempt"), ("workflowId", "workflow_id"))):
            raise policy.AttestationError("The previewed source validation changed; generate a new preview.")
        policy.verified_jobs(api, run, (policy.binding_step(run["event"], commit, commit),))

        status = latest_proof_status(api, commit)
        pointer = re.fullmatch(r"https://github\.com/" + re.escape(PROJECT) + r"/actions/runs/([1-9][0-9]*)", status.get("target_url", ""))
        if pointer is None:
            raise policy.AttestationError("Independent proof does not identify an official attestor run.")
        proof_id = int(pointer[1])
        proof = policy.get(api, f"/actions/runs/{proof_id}")
        workflow = policy.get(api, "/actions/workflows/suite-attest.yml")
        controller = policy.sha(proof.get("head_sha"))
        if (proof.get("id") != proof_id or not number(proof.get("run_attempt")) or
                not number(workflow.get("id")) or workflow.get("path") != policy.ATTESTOR or
                proof.get("workflow_id") != workflow["id"] or proof.get("path") != policy.ATTESTOR or
                proof.get("head_branch") != "main" or proof.get("event") not in {"workflow_run", "workflow_dispatch"} or
                not policy.same_repo(proof.get("repository")) or not policy.same_repo(proof.get("head_repository")) or
                proof.get("status") != "completed" or proof.get("conclusion") != "success"):
            raise policy.AttestationError("The proof is not a completed official main attestor run.")
        if expected is not None:
            old = policy.obj(expected.get("attestation"))
            if old.get("runId") != proof_id or old.get("runAttempt") != proof["run_attempt"] or old.get("statusId") != status["id"]:
                raise policy.AttestationError("The previewed independent proof changed; generate a new preview.")
        policy.ancestor(api, commit, controller)
        policy.ancestor(api, controller, main)
        trusted_policy = policy_blob()
        if (policy.path_blob(api, controller, policy.ATTESTOR) != ATTESTOR_WORKFLOW_BLOB or
                policy.path_blob(api, controller, policy.POLICY) != trusted_policy):
            raise policy.AttestationError("The independent controller changed; install an explicitly reviewed verification policy.")
        suite_blob = policy.path_blob(api, commit, WORKFLOW)
        if policy.path_blob(api, controller, WORKFLOW) != suite_blob:
            raise policy.AttestationError("The attested source workflow differs from its trusted controller.")
        proof_name = policy.proof_step(commit, source_tree, run["id"], run["run_attempt"], suite_blob)
        policy.check_job(policy.jobs_for(api, proof), proof, policy.PROOF_JOB,
                         ("Read the exact trusted main controller", policy.PROOF_STEP, proof_name))
        evidence = {"commit": commit, "sourceTree": source_tree, "workflowBlob": suite_blob,
                    "workflowId": run["workflow_id"], "runId": run["id"], "runAttempt": run["run_attempt"],
                    "url": f"https://github.com/{PROJECT}/actions/runs/{run['id']}",
                    "attestation": {"runId": proof_id, "runAttempt": proof["run_attempt"],
                        "workflowId": workflow["id"], "controller": controller, "policyBlob": trusted_policy,
                        "workflowBlob": ATTESTOR_WORKFLOW_BLOB, "statusId": status["id"], "url": status["target_url"]}}
        if expected is not None and expected != evidence:
            raise policy.AttestationError("The previewed independent evidence changed; generate a new preview.")
        # No API sequence is atomic. Fail closed if the source run/attempt,
        # attestor run/attempt or latest proof pointer changed during collection.
        if (policy.latest_suite_run(api, commit, "main") != run or
                policy.get(api, f"/actions/runs/{proof_id}") != proof or
                latest_proof_status(api, commit) != status):
            raise policy.AttestationError("Independent evidence changed while it was being verified.")
        current_main = policy.sha(policy.obj(policy.get(api, "/git/ref/heads/main").get("object")).get("sha"))
        policy.ancestor(api, controller, current_main)
        return evidence
    except (policy.AttestationError, OSError, ValueError, TypeError, KeyError) as exc:
        raise Blocked("Stable Q-PET verification refused: " + str(exc) if isinstance(exc, policy.AttestationError)
                      else "Stable Q-PET verification evidence is incomplete.") from None
