"""Independent, standard-library-only verification of complete Q-PET suite CI.

The privileged workflow checks out trusted main, never candidate code. This
single policy file is the installed updater's trust anchor; changes to it need
an explicitly reviewed updater installation, not a candidate's success label.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request

PROJECT = "48ytw4q7zg-sudo/Q-PET"
API = "https://api.github.com/repos/" + PROJECT
WORKFLOW = ".github/workflows/suite.yml"
ATTESTOR = ".github/workflows/suite-attest.yml"
POLICY = "tools/upstream/attest_suite.py"
CONTEXT = "qpet/suite-verified"
INTEGRATION_CONTEXT = "qpet/upstream-integration"
PROOF_JOB = "Attest complete suite results"
PROOF_STEP = "Verify exact source and publish the independent status"
CHECKOUT_REF = "${{ inputs.checkout_ref || github.event.pull_request.head.sha || github.sha }}"
BINDING_TEMPLATE = "Bind Q-PET source ${{ github.event_name }} base ${{ github.event.pull_request.base.sha || github.sha }} head " + CHECKOUT_REF
SHA = re.compile(r"[0-9a-f]{40}\Z")
CORE_STEPS = (
    "Verify tracked resources", "Compile Q-PET", "Core and real loopback protocol checks",
    "Actual suite HTTP endpoints and request guards", "Component configuration and archive checks",
    "Actual MaiBot SDK and HTTP plugin contracts", "Parse PowerShell scripts",
)
MAI_STEPS = ("Build the actual backend with its pinned runtime dependencies",
             "Exercise real Host, Planner, tool discovery and gateway callbacks")
SOURCE_STEPS = (
    "Build vendored frontends and backends, install into one folder",
    "Verify actual installed source products without account login",
    "Exercise installed LLBot manager and local plugins without QQ login",
    "Exercise private Git, FFmpeg, ffprobe and actual AstrBot media processing",
    "Exercise installed AstrBot Agent, generated credentials and Q-PET tools",
    "Exercise installed MaiBot Host, Planner and duplex Q-PET gateway",
    "Exercise actual Q-PET, MaiBot and AstrBot as one desktop chain",
    "Update a real installed generation and roll back while preserving private data",
    "Move the complete project, repair paths and run actual components again",
)
REQUIRED_JOBS = {
    "check (ubuntu-latest)": (*CORE_STEPS, "Installer boundary checks"),
    "check (windows-latest)": (*CORE_STEPS, "Windows PowerShell and managed process lifecycle"),
    "Actual MaiBot source backend and SDK runtime (ubuntu-latest)": MAI_STEPS,
    "Actual MaiBot source backend and SDK runtime (windows-latest)": MAI_STEPS,
    "Build and install the complete Windows source suite": SOURCE_STEPS,
}


class AttestationError(RuntimeError):
    pass


def sha(value) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise AttestationError("GitHub source identity is not an immutable SHA.")
    return value


def number(value):
    return type(value) is int and value > 0


def obj(value) -> dict:
    if not isinstance(value, dict):
        raise AttestationError("Required GitHub metadata is incomplete.")
    return value


def get(api, path: str) -> dict:
    return obj(api.request("GET", path))


def same_repo(value) -> bool:
    return isinstance(value, dict) and value.get("full_name") == PROJECT


def blob_sha(payload: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(payload)).encode("ascii") + b"\0" + payload).hexdigest()


def binding_step(event: str, base: str, head: str) -> str:
    if event not in {"pull_request", "push", "workflow_dispatch"}:
        raise AttestationError("Unsupported suite event.")
    return "Bind Q-PET source " + event + " base " + sha(base) + " head " + sha(head)


def proof_step(head: str, tree: str, run: int, attempt: int, workflow: str) -> str:
    if not number(run) or not number(attempt):
        raise AttestationError("Invalid proof run identity.")
    return f"Attested Q-PET source {sha(head)} tree {sha(tree)} suite {run} attempt {attempt} workflow {sha(workflow)}"


def checkout_step(workflow: bytes) -> str:
    try:
        text = workflow.decode("utf-8")
    except UnicodeError:
        raise AttestationError("Trusted suite workflow cannot be read.") from None
    actions = re.findall(r"^\s+- uses: actions/checkout@([0-9a-f]{40})(?:\s+#.*)?$", text, re.MULTILINE)
    if (len(actions) != 3 or len(set(actions)) != 1 or
            len(re.findall(r"^\s+ref: " + re.escape(CHECKOUT_REF) + r"$", text, re.MULTILINE)) != 3 or
            len(re.findall(r"^\s+- name: " + re.escape(BINDING_TEMPLATE) + r"$", text, re.MULTILINE)) != 3):
        raise AttestationError("Trusted suite workflow lacks the supported exact-source contract.")
    return "Run actions/checkout@" + actions[0]


def path_blob(api, commit: str, path: str) -> str:
    """Read regular Git blobs by tree identity, not symlink-following Contents."""
    source = get(api, "/git/commits/" + sha(commit))
    if source.get("sha") != commit:
        raise AttestationError("Source commit identity changed.")
    tree = sha(obj(source.get("tree")).get("sha"))
    parts = path.split("/")
    for index, segment in enumerate(parts):
        value = get(api, "/git/trees/" + tree)
        rows = value.get("tree")
        if value.get("sha") != tree or value.get("truncated") is not False or not isinstance(rows, list):
            raise AttestationError("Git tree evidence is incomplete.")
        matches = [row for row in rows if isinstance(row, dict) and row.get("path") == segment]
        if len(matches) != 1:
            raise AttestationError("Trusted file path is missing or ambiguous.")
        entry = matches[0]
        if index < len(parts) - 1:
            if entry.get("type") != "tree" or entry.get("mode") != "040000":
                raise AttestationError("Trusted file directories must be Git trees.")
        elif entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            raise AttestationError("Trusted file must be a regular Git blob.")
        tree = sha(entry.get("sha"))
    return tree


def ancestor(api, before: str, after: str) -> None:
    before, after = sha(before), sha(after)
    if before == after:
        return
    comparison = get(api, f"/compare/{before}...{after}?per_page=1")
    if (comparison.get("status") not in {"ahead", "identical"} or
            obj(comparison.get("base_commit")).get("sha") != before or
            obj(comparison.get("merge_base_commit")).get("sha") != before):
        raise AttestationError("Required main ancestry could not be verified.")


def latest_suite_run(api, head: str, branch: str, event: str | None = None) -> dict:
    query = ("event=pull_request&" if event == "pull_request" else "branch=main&") + "head_sha=" + sha(head)
    runs, total = [], None
    for page in range(1, 11):
        result = get(api, f"/actions/workflows/suite.yml/runs?{query}&per_page=100&page={page}")
        rows, count = result.get("workflow_runs"), result.get("total_count")
        if (not isinstance(rows, list) or type(count) is not int or count < 0 or count > 1000 or
                total is not None and total != count):
            raise AttestationError("Suite run enumeration is incomplete.")
        total = count
        runs.extend(rows)
        if len(runs) >= total:
            break
        if not rows:
            raise AttestationError("Suite run enumeration is incomplete.")
    if len(runs) != total:
        raise AttestationError("Suite run enumeration is incomplete.")
    matching = [row for row in runs if isinstance(row, dict) and row.get("head_sha") == head and number(row.get("id"))]
    if not matching or len({row["id"] for row in matching}) != len(matching):
        raise AttestationError("Latest exact-source suite run is missing or ambiguous.")
    latest = max(matching, key=lambda row: row["id"])
    run = get(api, f"/actions/runs/{latest['id']}")
    workflow = get(api, "/actions/workflows/suite.yml")
    if (not number(workflow.get("id")) or workflow.get("path") != WORKFLOW or
            run.get("id") != latest["id"] or run.get("run_attempt") != latest.get("run_attempt") or
            not number(run.get("run_attempt")) or run.get("workflow_id") != workflow["id"] or
            run.get("path") != WORKFLOW or run.get("head_sha") != head or run.get("head_branch") != branch or
            run.get("event") not in ({"pull_request"} if event == "pull_request" else {"push", "workflow_dispatch"}) or
            not same_repo(run.get("repository")) or not same_repo(run.get("head_repository"))):
        raise AttestationError("Latest run is not the expected official suite source.")
    return run


def jobs_for(api, run: dict) -> list:
    jobs, total = [], None
    if not number(run.get("id")) or not number(run.get("run_attempt")):
        raise AttestationError("Invalid CI run identity.")
    for page in range(1, 11):
        response = get(api, f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100&page={page}")
        rows, count = response.get("jobs"), response.get("total_count")
        if (not isinstance(rows, list) or type(count) is not int or count < 0 or count > 1000 or
                total is not None and count != total):
            raise AttestationError("CI job evidence is incomplete.")
        total = count
        jobs.extend(rows)
        if len(jobs) >= total:
            break
        if not rows:
            raise AttestationError("CI job evidence is incomplete.")
    if len(jobs) != total:
        raise AttestationError("CI job evidence is incomplete.")
    return jobs


def check_job(jobs: list, run: dict, name: str, required_steps: tuple[str, ...]) -> None:
    matches = [job for job in jobs if isinstance(job, dict) and job.get("name") == name]
    if len(matches) != 1:
        raise AttestationError("Required CI job is missing or ambiguous.")
    job = matches[0]
    if (job.get("run_id") != run["id"] or job.get("run_attempt") != run["run_attempt"] or
            job.get("head_sha") != run["head_sha"] or job.get("status") != "completed" or job.get("conclusion") != "success"):
        raise AttestationError("Required CI job did not pass for this exact source and attempt.")
    steps = job.get("steps")
    if not isinstance(steps, list):
        raise AttestationError("Required CI steps could not be read.")
    for name in required_steps:
        found = [step for step in steps if isinstance(step, dict) and step.get("name") == name]
        if len(found) != 1 or found[0].get("status") != "completed" or found[0].get("conclusion") != "success":
            raise AttestationError("Required CI step did not complete successfully.")


def verified_jobs(api, run: dict, extra_steps: tuple[str, ...] = ()) -> None:
    jobs = jobs_for(api, run)
    for name, steps in REQUIRED_JOBS.items():
        check_job(jobs, run, name, (*steps, *extra_steps))


@dataclass(frozen=True)
class Identity:
    base: str
    head: str
    merge: str | None
    tree: str
    branch: str
    event: str
    pr: int | None
    attempt: int
    status: str
    conclusion: str | None


def source_identity(api, run_id: int, controller: str) -> tuple[Identity, dict, dict | None]:
    """Bind a latest official head before requiring test-merge metadata.

    Queued or failed reruns must revoke older head proof even while GitHub is
    recalculating its test merge. This minimal identity cannot issue success.
    """
    if not number(run_id):
        raise AttestationError("The source run identifier is invalid.")
    repository = get(api, "")
    if not same_repo(repository) or repository.get("default_branch") != "main":
        raise AttestationError("Attestation requires the fixed repository and main default branch.")
    base = sha(obj(get(api, "/git/ref/heads/main").get("object")).get("sha"))
    if base != sha(controller):
        raise AttestationError("Main advanced beyond this trusted controller; retry from current main.")
    proposed = get(api, f"/actions/runs/{run_id}")
    head = sha(proposed.get("head_sha"))
    branch, event = proposed.get("head_branch"), proposed.get("event")
    if not isinstance(branch, str) or event not in {"pull_request", "push", "workflow_dispatch"}:
        raise AttestationError("Unsupported source run event or branch.")
    if event != "pull_request" and branch != "main":
        raise AttestationError("Stable attestation requires an official main run.")
    run = latest_suite_run(api, head, branch, event)
    if run["id"] != run_id or run.get("status") not in {"queued", "in_progress", "completed", "waiting", "pending", "requested"}:
        raise AttestationError("A newer suite run governs this source.")
    number_, pr = None, None
    if event == "pull_request":
        associated = []
        for page in range(1, 11):
            rows = api.request("GET", f"/commits/{head}/pulls?per_page=100&page={page}")
            if not isinstance(rows, list):
                raise AttestationError("Commit pull-request association is incomplete.")
            associated.extend(rows)
            if len(rows) < 100:
                break
        else:
            raise AttestationError("Too many associated pull requests.")
        def matches(pr):
            return (isinstance(pr, dict) and number(pr.get("number")) and pr.get("state") == "open" and
                    isinstance(pr.get("head"), dict) and isinstance(pr.get("base"), dict) and
                    same_repo(pr["head"].get("repo")) and same_repo(pr["base"].get("repo")) and
                    pr["base"].get("ref") == "main" and pr["head"].get("sha") == head and pr["head"].get("ref") == branch)
        found = [pr for pr in associated if matches(pr)]
        if len(found) != 1:
            raise AttestationError("The run must identify one current same-repository PR.")
        number_ = found[0]["number"]
        pr = get(api, f"/pulls/{number_}")
        if not matches(pr) or pr.get("number") != number_ or pr["base"].get("sha") != base:
            raise AttestationError("PR source or main base changed.")
    return Identity(base, head, None, "", branch, event, number_, run["run_attempt"], run["status"], run.get("conclusion")), run, pr


def current_identity(api, run_id: int, controller: str) -> tuple[Identity, dict]:
    identity, run, pr = source_identity(api, run_id, controller)
    base, head = identity.base, identity.head
    source = get(api, "/git/commits/" + head)
    if source.get("sha") != head:
        raise AttestationError("Source identity changed.")
    tree = sha(obj(source.get("tree")).get("sha"))
    merge = None
    if identity.event == "pull_request":
        if pr.get("draft") is not False or pr.get("mergeable") is not True:
            raise AttestationError("The successful PR no longer has a valid current test merge.")
        merge = sha(pr.get("merge_commit_sha"))
        merge_commit = get(api, "/git/commits/" + merge)
        parents = merge_commit.get("parents")
        if (merge_commit.get("sha") != merge or obj(merge_commit.get("tree")).get("sha") != tree or
                not isinstance(parents, list) or [obj(parent).get("sha") for parent in parents] != [base, head]):
            raise AttestationError("Test merge is not the exact tested head tree on current main.")
        if sha(obj(get(api, f"/git/ref/pull/{identity.pr}/merge").get("object")).get("sha")) != merge:
            raise AttestationError("The successful PR no longer has a valid current test merge.")
        ancestor(api, base, head)
    else:
        ancestor(api, head, base)
    return replace(identity, merge=merge, tree=tree), run


def revocation_targets(api, identity: Identity, pr: dict | None) -> list[str]:
    """Always revoke the bound head; revoke only independently proven merges."""
    targets = [identity.head]
    if identity.event != "pull_request":
        return targets
    try:
        source = get(api, "/git/commits/" + identity.head)
        if source.get("sha") != identity.head:
            return targets
        tree = sha(obj(source.get("tree")).get("sha"))
    except AttestationError:
        return targets
    candidates = [pr.get("merge_commit_sha")]
    try:
        candidates.append(obj(get(api, f"/git/ref/pull/{identity.pr}/merge").get("object")).get("sha"))
    except AttestationError:
        pass
    for candidate in candidates:
        try:
            candidate = sha(candidate)
            if candidate in targets:
                continue
            merge = get(api, "/git/commits/" + candidate)
            parents = merge.get("parents")
            if (merge.get("sha") == candidate and obj(merge.get("tree")).get("sha") == tree and
                    isinstance(parents, list) and [obj(parent).get("sha") for parent in parents] == [identity.base, identity.head]):
                targets.append(candidate)
        except AttestationError:
            continue
    return targets


def attest(api, run_id: int, controller: str, trusted_workflow: bytes, attestor_run_id: int) -> dict:
    if not number(attestor_run_id):
        raise AttestationError("The independent attestor run is missing.")
    source, run, pr = source_identity(api, run_id, controller)
    targets = revocation_targets(api, source, pr)
    # Verified main runs also expose the required-check context for initial
    # branch-protection setup. Both contexts share every proof and revocation.
    contexts = (CONTEXT, INTEGRATION_CONTEXT)
    run_url = f"https://github.com/{PROJECT}/actions/runs/{attestor_run_id}"
    def publish(state, description, best_effort=False):
        errors = []
        for target in targets:
            for context in contexts:
                try:
                    api.request("POST", "/statuses/" + target, {"context": context, "state": state,
                        "target_url": run_url, "description": description})
                except AttestationError as exc:
                    errors.append(exc)
        if errors and not best_effort:
            raise errors[0]
    state = "failure" if source.status == "completed" and source.conclusion != "success" else "pending"
    publish(state, "Checking independent exact-source suite evidence." if state == "pending"
            else "The latest exact-source suite run did not pass.")
    workflow_blob = blob_sha(trusted_workflow)
    if source.status != "completed" or source.conclusion != "success":
        return {"state": state, "source_head": source.head, "source_tree": "", "source_run": run_id,
                "source_attempt": source.attempt, "workflow_blob": workflow_blob}
    identity, run = current_identity(api, run_id, controller)
    if replace(identity, merge=None, tree="") != source:
        raise AttestationError("Run, attempt, main or head changed before full verification.")
    if identity.merge and identity.merge not in targets:
        targets.append(identity.merge)
        publish("pending", "Checking independent exact-source suite evidence.")
    state = "failure"
    try:
        checkout = checkout_step(trusted_workflow)
        if path_blob(api, identity.base, WORKFLOW) != workflow_blob or path_blob(api, identity.head, WORKFLOW) != workflow_blob:
            raise AttestationError("Candidate suite workflow differs from trusted main.")
        source_base = identity.base if identity.event == "pull_request" else identity.head
        verified_jobs(api, run, (binding_step(identity.event, source_base, identity.head), checkout))
        state = "success"
    except AttestationError:
        state = "failure"
    def unchanged():
        current, _ = current_identity(api, run_id, controller)
        if current != identity:
            raise AttestationError("Run, attempt, main or test merge changed during verification.")
    try:
        unchanged()
        if state == "success":
            for target in targets:
                for context in contexts:
                    unchanged()
                    api.request("POST", "/statuses/" + target, {"context": context, "state": "success", "target_url": run_url,
                        "description": "Independent full-suite verification passed for this exact source and attempt."})
            unchanged()
        elif state == "failure":
            publish("failure", "Latest suite CI or source evidence failed independent verification.")
    except AttestationError:
        publish("pending", "Evidence changed; independent verification must be repeated.", best_effort=True)
        raise
    return {"state": state, "source_head": identity.head, "source_tree": identity.tree,
            "source_run": run_id, "source_attempt": identity.attempt, "workflow_blob": workflow_blob}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise AttestationError("GitHub evidence redirects are not allowed.")


class StatusAPI:
    """Only fixed-repository reads and two fixed status contexts can be written."""
    def __init__(self, token: str):
        self.token = token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def request(self, method: str, path: str, body=None):
        if method == "GET":
            if body is not None or not re.fullmatch(r"(?:|/git/ref/heads/main|/git/ref/pull/[1-9][0-9]*/merge|/git/(?:commits|trees)/[0-9a-f]{40}|"
                               r"/pulls/[1-9][0-9]*|/commits/[0-9a-f]{40}/pulls\?per_page=100&page=[1-9][0-9]*|"
                               r"/compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}\?per_page=1|/actions/runs/[1-9][0-9]*|"
                               r"/actions/workflows/suite\.yml|/actions/workflows/suite\.yml/runs\?(?:event=pull_request|branch=main)&head_sha=[0-9a-f]{40}&per_page=100&page=[1-9][0-9]*|"
                               r"/actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*/jobs\?per_page=100&page=[1-9][0-9]*)", path):
                raise AttestationError("Read is outside the fixed evidence API.")
        elif (method != "POST" or not re.fullmatch(r"/statuses/[0-9a-f]{40}", path) or
              obj(body).get("context") not in {CONTEXT, INTEGRATION_CONTEXT} or body.get("state") not in {"pending", "success", "failure"} or
              set(body) != {"context", "state", "target_url", "description"} or not isinstance(body.get("description"), str) or len(body["description"]) > 140 or
              not re.fullmatch(r"https://github\.com/" + re.escape(PROJECT) + r"/actions/runs/[1-9][0-9]*", body.get("target_url", ""))):
            raise AttestationError("Attestation cannot mutate content, PRs, settings or other statuses.")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Q-PET-suite-attestor"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = json.dumps(body, separators=(",", ":")).encode("utf-8") if body is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
                if len(payload) > 8 * 1024 * 1024:
                    raise AttestationError("GitHub evidence exceeds its size bound.")
            return json.loads(payload)
        except (OSError, ValueError, urllib.error.URLError):
            raise AttestationError("GitHub evidence request failed.") from None


def controller_identity(environment) -> str:
    if (environment.get("GITHUB_ACTIONS") != "true" or environment.get("GITHUB_REPOSITORY") != PROJECT or
            environment.get("GITHUB_REF") != "refs/heads/main" or environment.get("GITHUB_EVENT_NAME") not in {"workflow_run", "workflow_dispatch"} or
            environment.get("GITHUB_WORKFLOW_REF") != PROJECT + "/" + ATTESTOR + "@refs/heads/main"):
        raise AttestationError("The attestor may only run from its trusted main workflow.")
    return sha(environment.get("GITHUB_SHA"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        run_text, own_run = args.run_id, os.environ.get("GITHUB_RUN_ID", "")
        if not all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run_text, own_run)):
            raise AttestationError("Run IDs must be positive GitHub identifiers.")
        controller = controller_identity(os.environ)
        workflow = Path(__file__).resolve().parents[2] / WORKFLOW
        if workflow.stat().st_size > 128 * 1024:
            raise AttestationError("Trusted workflow exceeds its size bound.")
        result = attest(StatusAPI(os.environ.get("GH_TOKEN", "")), int(run_text), controller, workflow.read_bytes(), int(own_run))
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as stream:
                for key, value in result.items():
                    stream.write(f"{key}={value}\n")
        print(json.dumps(result, sort_keys=True))
        return 0 if result["state"] in {"success", "pending"} else 1
    except (AttestationError, OSError, ValueError, TypeError, KeyError):
        print("No new success proof was authorized. Recheck trusted main, exact source run and workflow contract.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
