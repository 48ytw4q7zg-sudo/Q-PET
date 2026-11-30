"""Attest exact ordinary-PR suite results using only trusted GitHub metadata.

Runs from main with statuses:write only. No candidate checkout, artifact, log,
cache, or candidate executable is consumed by this controller.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re

import stable_release as stable
from upstream_lib import API, Blocked, OfficialClient, UpdateError, git_blob_sha
from workflow import GitHub, WorkflowError

CONTEXT = "qpet/upstream-integration"
ATTESTOR = ".github/workflows/suite-attest.yml"
CHECKOUT_REF = "${{ inputs.checkout_ref || github.event.pull_request.head.sha || github.sha }}"
BINDING_TEMPLATE = "Bind Q-PET source ${{ github.event_name }} base ${{ github.event.pull_request.base.sha || github.sha }} head " + CHECKOUT_REF
SHA = re.compile(r"[0-9a-f]{40}\Z")


def sha(value) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise Blocked("GitHub source identity is not an immutable commit or blob SHA.")
    return value


def obj(value) -> dict:
    if not isinstance(value, dict): raise Blocked("Required GitHub metadata is incomplete.")
    return value


def get(api, path: str) -> dict:
    return obj(api.request("GET", path))


def same_repo(value) -> bool:
    return isinstance(value, dict) and value.get("full_name") == stable.PROJECT


def binding_step(base: str, head: str) -> str:
    return "Bind Q-PET source pull_request base " + sha(base) + " head " + sha(head)


def checkout_step(workflow: bytes) -> str:
    try: text = workflow.decode("utf-8")
    except UnicodeError: raise Blocked("Trusted suite workflow cannot be read.") from None
    actions = re.findall(r"^\s+- uses: actions/checkout@([0-9a-f]{40})(?:\s+#.*)?$", text, re.MULTILINE)
    if (len(actions) != 3 or len(set(actions)) != 1 or
            len(re.findall(r"^\s+ref: " + re.escape(CHECKOUT_REF) + r"$", text, re.MULTILINE)) != 3 or
            len(re.findall(r"^\s+- name: " + re.escape(BINDING_TEMPLATE) + r"$", text, re.MULTILINE)) != 3):
        raise Blocked("Trusted suite workflow does not declare the supported exact-head source contract.")
    return "Run actions/checkout@" + actions[0]


class StatusAPI:
    """Expose official reads and the single allowed status write capability."""
    def __init__(self, token: str):
        self.reader = OfficialClient(Path("."), token)  # get_json has no download/cache writes.
        self.writer = GitHub(stable.PROJECT, token)

    def request(self, method: str, path: str, body=None):
        if method == "GET":
            if not re.fullmatch(r"(?:|/git/ref/heads/main|/git/ref/pull/[1-9][0-9]*/merge|/git/(?:commits|trees)/[0-9a-f]{40}|"
                               r"/pulls/[1-9][0-9]*|/commits/[0-9a-f]{40}/pulls\?per_page=100&page=[1-9][0-9]*|"
                               r"/compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}\?per_page=1|/actions/runs/[1-9][0-9]*|"
                               r"/actions/workflows/suite\.yml|/actions/workflows/suite\.yml/runs\?event=pull_request&head_sha=[0-9a-f]{40}&per_page=100&page=[1-9][0-9]*|"
                               r"/actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*/jobs\?per_page=100&page=[1-9][0-9]*)", path):
                raise Blocked("Attestation read is outside the fixed evidence API.")
            return self.reader.get_json(API + "repos/" + stable.PROJECT + path)
        if method != "POST" or not re.fullmatch(r"/statuses/[0-9a-f]{40}", path) or obj(body).get("context") != CONTEXT:
            raise Blocked("Attestation cannot mutate repository contents, pull requests, or settings.")
        return self.writer.request(method, path, body)


class JobReader:
    def __init__(self, api): self.api = api

    def get_json(self, url):
        prefix = API + "repos/" + stable.PROJECT
        if not url.startswith(prefix + "/"): raise Blocked("Unexpected suite evidence source.")
        return self.api.request("GET", url[len(prefix):])


@dataclass(frozen=True)
class Identity:
    base: str
    head: str
    merge: str
    tree: str
    pr: int
    attempt: int
    status: str
    conclusion: str | None


def source_identity(api, run_id: int, controller: str) -> tuple[Identity, dict, dict]:
    """Bind the latest run to its current head before checking merge geometry.

    Failure or a running attempt must revoke an older success even while GitHub
    recalculates mergeability. No merge SHA is authorized by this minimal proof.
    """
    repository = get(api, "")
    if not same_repo(repository) or repository.get("default_branch") != "main":
        raise Blocked("Attestation requires the fixed repository and main default branch.")
    base = sha(obj(get(api, "/git/ref/heads/main").get("object")).get("sha"))
    if base != sha(controller): raise Blocked("Main advanced beyond this trusted controller; retry from current main.")
    workflow = get(api, "/actions/workflows/suite.yml")
    run = get(api, f"/actions/runs/{run_id}")
    if (not stable.number(run_id) or run.get("id") != run_id or not stable.number(workflow.get("id")) or
            workflow.get("path") != stable.WORKFLOW or run.get("workflow_id") != workflow["id"] or run.get("path") != stable.WORKFLOW or
            run.get("event") != "pull_request" or not same_repo(run.get("repository")) or not same_repo(run.get("head_repository")) or
            not stable.number(run.get("run_attempt")) or run.get("status") not in {"queued", "in_progress", "completed", "waiting", "pending", "requested"}):
        raise Blocked("Run is not an ordinary same-repository suite pull-request run.")
    head = sha(run.get("head_sha"))
    runs, total = [], None
    for page in range(1, 11):
        result = get(api, f"/actions/workflows/suite.yml/runs?event=pull_request&head_sha={head}&per_page=100&page={page}")
        rows, count = result.get("workflow_runs"), result.get("total_count")
        if (not isinstance(rows, list) or type(count) is not int or count < 0 or count > 1000 or
                total is not None and total != count): raise Blocked("Run enumeration is incomplete.")
        total = count
        runs.extend(rows)
        if len(runs) >= total: break
        if not rows: raise Blocked("Run enumeration is incomplete.")
    if len(runs) != total: raise Blocked("Run enumeration is incomplete.")
    matching = [row for row in runs if isinstance(row, dict) and row.get("head_sha") == head and
                row.get("event") == "pull_request" and
                same_repo(row.get("head_repository")) and stable.number(row.get("id"))]
    if not matching: raise Blocked("The suite run is not present in current GitHub evidence.")
    latest = max(matching, key=lambda row: row["id"])
    if latest["id"] != run_id or latest.get("run_attempt") != run["run_attempt"]:
        raise Blocked("A newer run or attempt governs this exact source; old events cannot attest it.")
    associated = []
    for page in range(1, 11):
        rows = api.request("GET", f"/commits/{head}/pulls?per_page=100&page={page}")
        if not isinstance(rows, list): raise Blocked("Commit pull-request association is incomplete.")
        associated.extend(rows)
        if len(rows) < 100: break
    else: raise Blocked("Commit pull-request association exceeds the bounded review limit.")
    def matches(pr):
        return (isinstance(pr, dict) and stable.number(pr.get("number")) and pr.get("state") == "open" and
                isinstance(pr.get("head"), dict) and isinstance(pr.get("base"), dict) and
                same_repo(pr["head"].get("repo")) and same_repo(pr["base"].get("repo")) and pr["base"].get("ref") == "main" and
                pr["head"].get("sha") == head and pr["head"].get("ref") == run.get("head_branch"))
    matches_now = [row for row in associated if matches(row)]
    if len(matches_now) != 1: raise Blocked("The run must identify exactly one current same-repository pull request.")
    number = matches_now[0]["number"]
    pr = get(api, f"/pulls/{number}")
    if not matches(pr) or pr.get("number") != number or pr["base"].get("sha") != base:
        raise Blocked("The pull request no longer has the current same-repository head and base.")
    return Identity(base, head, "", "", number, run["run_attempt"], run["status"], run.get("conclusion")), run, pr


def current_identity(api, run_id: int, controller: str) -> tuple[Identity, dict]:
    source, run, pr = source_identity(api, run_id, controller)
    base, head, number = source.base, source.head, source.pr
    if pr.get("draft") is not False or pr.get("mergeable") is not True:
        raise Blocked("Pull request draft or mergeability changed; no success is issued.")
    merged = sha(pr.get("merge_commit_sha"))
    if sha(obj(get(api, f"/git/ref/pull/{number}/merge").get("object")).get("sha")) != merged:
        raise Blocked("GitHub's current test-merge reference differs from the pull request.")
    commit = get(api, "/git/commits/" + head)
    merge = get(api, "/git/commits/" + merged)
    tree = sha(obj(commit.get("tree")).get("sha"))
    parents = merge.get("parents")
    if (commit.get("sha") != head or merge.get("sha") != merged or obj(merge.get("tree")).get("sha") != tree or
            not isinstance(parents, list) or [obj(parent).get("sha") for parent in parents] != [base, head]):
        raise Blocked("The test merge is not the exact tested tree with the current main and head parents.")
    comparison = get(api, f"/compare/{base}...{head}?per_page=1")
    if (comparison.get("status") not in {"ahead", "identical"} or obj(comparison.get("base_commit")).get("sha") != base or
            obj(comparison.get("merge_base_commit")).get("sha") != base):
        raise Blocked("Current main must be an ancestor of the tested head; update the branch and rerun CI.")
    return replace(source, merge=merged, tree=tree), run


def revocation_targets(api, source: Identity, pr: dict) -> list[str]:
    """Only revoke merge commits proven to be the same tree and exact parents.

    PR and merge-ref metadata may disagree temporarily. Each immutable commit
    can still be proved independently for revocation, never for new success.
    Missing merge metadata must not prevent clearing the bound head's status.
    """
    targets = [source.head]
    try:
        commit = get(api, "/git/commits/" + source.head)
        if commit.get("sha") != source.head: return targets
        tree = sha(obj(commit.get("tree")).get("sha"))
    except (Blocked, UpdateError, WorkflowError):
        return targets
    candidates = [pr.get("merge_commit_sha")]
    try:
        candidates.append(obj(get(api, f"/git/ref/pull/{source.pr}/merge").get("object")).get("sha"))
    except (Blocked, UpdateError, WorkflowError):
        pass
    for candidate in candidates:
        try:
            candidate = sha(candidate)
            if candidate in targets: continue
            merge = get(api, "/git/commits/" + candidate)
            parents = merge.get("parents")
            if (merge.get("sha") == candidate and obj(merge.get("tree")).get("sha") == tree and
                    isinstance(parents, list) and [obj(parent).get("sha") for parent in parents] == [source.base, source.head]):
                targets.append(candidate)
        except (Blocked, UpdateError, WorkflowError):
            continue
    return targets


def workflow_blob(api, commit: str) -> str:
    """Read the actual Git blob/mode, never the Contents API's symlink target."""
    source = get(api, "/git/commits/" + commit)
    if source.get("sha") != commit: raise Blocked("Workflow source commit identity changed.")
    tree = sha(obj(source.get("tree")).get("sha"))
    for index, segment in enumerate((".github", "workflows", "suite.yml")):
        value = get(api, "/git/trees/" + tree)
        rows = value.get("tree")
        if value.get("sha") != tree or value.get("truncated") is not False or not isinstance(rows, list):
            raise Blocked("Workflow tree evidence is incomplete.")
        matches = [row for row in rows if isinstance(row, dict) and row.get("path") == segment]
        if len(matches) != 1: raise Blocked("The trusted suite workflow path is missing or ambiguous.")
        entry = matches[0]
        if index < 2:
            if entry.get("type") != "tree" or entry.get("mode") != "040000": raise Blocked("Workflow directories must be real Git trees.")
        elif entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            raise Blocked("The suite workflow must be a regular Git blob.")
        tree = sha(entry.get("sha"))
    return tree


def attest(api, run_id: int, controller: str, trusted_workflow: bytes) -> dict:
    source, run, pr = source_identity(api, run_id, controller)
    targets = revocation_targets(api, source, pr)
    run_url = f"https://github.com/{stable.PROJECT}/actions/runs/{run_id}"
    def publish(state, description):
        # Revocation is best effort for every already-bound SHA. One unavailable
        # status write must not prevent attempting to clear the other target.
        error = None
        for target in targets:
            try:
                api.request("POST", "/statuses/" + target, {"context": CONTEXT, "state": state,
                    "target_url": run_url, "description": description})
            except (Blocked, UpdateError, WorkflowError) as failure:
                error = failure
        if error is not None: raise error
    state = "failure" if source.status == "completed" and source.conclusion != "success" else "pending"
    publish(state, "Verifying the latest exact-head suite run and current main integration." if state == "pending"
            else "The latest exact-head suite run did not pass.")
    if source.status != "completed" or source.conclusion != "success":
        return {"state": state, "head": source.head, "testMerge": targets[1] if len(targets) > 1 else "",
                "runId": run_id, "runAttempt": source.attempt}
    identity, run = current_identity(api, run_id, controller)
    if replace(identity, merge="", tree="") != source:
        raise Blocked("Run, attempt, main or head changed during attestation.")
    if identity.merge not in targets:
        targets.append(identity.merge)
        publish("pending", "Verifying the latest exact-head suite run and current main integration.")
    state = "failure"
    try:
        checkout = checkout_step(trusted_workflow)
        expected = git_blob_sha(trusted_workflow)
        if workflow_blob(api, identity.base) != expected or workflow_blob(api, identity.head) != expected:
            raise Blocked("Suite workflow changed; independent trusted controller validation is required.")
        stable.verified_jobs(JobReader(api), run, identity.head, (binding_step(identity.base, identity.head), checkout))
        state = "success"
    except (Blocked, UpdateError, WorkflowError):
        state = "failure"
    # Reads are not a transaction. Recheck after collecting all evidence, before
    # each success write, and after publication. Changed identities invalidate
    # any partially posted success on the original, already-bound commits.
    def unchanged():
        current, _ = current_identity(api, run_id, controller)
        if current != identity: raise Blocked("Run, attempt, main, head or test merge changed during attestation.")
    unchanged()
    if state == "success":
        try:
            for target in (identity.head, identity.merge):
                unchanged()
                api.request("POST", "/statuses/" + target, {"context": CONTEXT, "state": "success", "target_url": run_url,
                    "description": "Complete suite jobs and steps passed for this exact tree and current main."})
            unchanged()
        except (Blocked, UpdateError, WorkflowError):
            try:
                publish("pending", "Evidence changed during publication; current-main verification must be rerun.")
            except (Blocked, UpdateError, WorkflowError):
                pass  # Preserve the original failure after trying every revocation.
            raise
    elif state == "failure":
        publish("failure", "Latest suite CI or its exact source/step evidence did not pass trusted verification.")
    return {"state": state, "head": identity.head, "testMerge": identity.merge, "runId": run_id, "runAttempt": identity.attempt}


def controller_identity(environment) -> str:
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("GITHUB_REPOSITORY") != stable.PROJECT or
            environment.get("GITHUB_REF") != "refs/heads/main" or environment.get("GITHUB_EVENT_NAME") not in {"workflow_run", "workflow_dispatch"} or
            environment.get("GITHUB_WORKFLOW_REF") != stable.PROJECT + "/" + ATTESTOR + "@refs/heads/main"):
        raise Blocked("The attestor may run only from its trusted main workflow.")
    return sha(environment.get("GITHUB_SHA"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch(r"[1-9][0-9]{0,19}", args.run_id): raise Blocked("Run ID must be a positive GitHub run identifier.")
        controller = controller_identity(os.environ)
        workflow = Path(__file__).resolve().parents[2] / stable.WORKFLOW
        if workflow.stat().st_size > 128 * 1024: raise Blocked("Trusted workflow exceeds its bounded size.")
        result = attest(StatusAPI(os.environ.get("GH_TOKEN", "")), int(args.run_id), controller, workflow.read_bytes())
        print(json.dumps(result, sort_keys=True))
        return 0 if result["state"] in {"success", "pending"} else 1
    except (Blocked, UpdateError, WorkflowError, OSError, ValueError, TypeError, KeyError):
        print("No new success attestation was authorized. Recheck the current main, exact source run, and workflow contract.")
        return 1


if __name__ == "__main__": raise SystemExit(main())
