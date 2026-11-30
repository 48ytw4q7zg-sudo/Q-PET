"""Accept exact Q-PET commits validated by the complete main-branch suite CI.

Commit-status labels, PR runs, old attempts and a green workflow with skipped
runtime jobs are not installation authority. All URLs are constructed locally.
"""
from __future__ import annotations

from upstream_lib import API, Blocked, OfficialClient, checked_sha

PROJECT = "48ytw4q7zg-sudo/Q-PET"
WORKFLOW = ".github/workflows/suite.yml"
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


def number(value):
    return type(value) is int and value > 0


def verified_main(client: OfficialClient, expected: dict | None = None) -> dict:
    prefix = API + "repos/" + PROJECT
    commit = checked_sha(client.get_json(prefix + "/commits/main").get("sha"))
    return verified_commit(client, commit, expected)


def verified_commit(client: OfficialClient, commit: str, expected: dict | None = None) -> dict:
    """Verify an immutable historical main commit, including release candidates."""
    commit = checked_sha(commit)
    prefix = API + "repos/" + PROJECT
    if expected is not None and expected.get("commit") != commit:
        raise Blocked("The previewed Q-PET source commit changed; generate a new preview.")
    workflow = client.get_json(prefix + "/actions/workflows/suite.yml")
    if workflow.get("path") != WORKFLOW or not number(workflow.get("id")):
        raise Blocked("The complete Q-PET suite workflow could not be verified.")
    run = complete_main_run(client, commit, workflow["id"])
    evidence = {"commit": commit, "workflowId": workflow["id"], "runId": run["id"], "runAttempt": run["run_attempt"],
                "url": f"https://github.com/{PROJECT}/actions/runs/{run['id']}"}
    if expected is not None and any(expected.get(key) != value for key, value in evidence.items()):
        raise Blocked("The previewed Q-PET verification changed; generate a new preview.")
    # Main push and dispatch runs must prove the actual checked-out source in
    # every gate, including jobs that build/install real upstream runtimes.
    binding = f"Bind Q-PET source {run['event']} base {commit} head {commit}"
    verified_jobs(client, run, commit, (binding,))
    current = complete_main_run(client, commit, workflow["id"])
    if any(current.get(key) != run.get(key) for key in ("id", "run_attempt", "event")):
        raise Blocked("The Q-PET suite run or attempt changed during verification; generate a new preview.")
    return evidence


def complete_main_run(client: OfficialClient, commit: str, workflow_id: int) -> dict:
    """Read the latest exact-head main run before and after collecting its jobs."""
    prefix = API + "repos/" + PROJECT
    runs = client.get_json(prefix + "/actions/workflows/suite.yml/runs?branch=main&head_sha=" + commit + "&per_page=100").get("workflow_runs")
    if not isinstance(runs, list):
        raise Blocked("Q-PET suite verification did not return a run list.")
    # The newest exact-head run governs acceptance; never choose an older green
    # result after a newer attempt/run is pending or failed.
    candidates = [row for row in runs if isinstance(row, dict) and row.get("head_sha") == commit
                  and row.get("head_branch") == "main" and number(row.get("id"))]
    if not candidates:
        raise Blocked("The exact Q-PET main commit has no complete suite validation.")
    selected = max(candidates, key=lambda row: row["id"])
    run = client.get_json(prefix + f"/actions/runs/{selected['id']}")
    attempt = run.get("run_attempt")
    if (run.get("id") != selected["id"] or not number(attempt) or run.get("workflow_id") != workflow_id
            or run.get("path") != WORKFLOW or run.get("head_sha") != commit or run.get("head_branch") != "main"
            or run.get("event") not in {"push", "workflow_dispatch"}
            or run.get("repository", {}).get("full_name") != PROJECT
            or run.get("head_repository", {}).get("full_name") != PROJECT
            or run.get("status") != "completed" or run.get("conclusion") != "success"):
        raise Blocked("The exact Q-PET main commit has not passed the complete trusted suite workflow.")
    return run


def verified_jobs(client: OfficialClient, run: dict, commit: str, extra_steps: tuple[str, ...] = ()) -> None:
    """Verify complete exact-attempt suite jobs without executing candidate code."""
    prefix = API + "repos/" + PROJECT
    attempt = run.get("run_attempt")
    if not number(run.get("id")) or not number(attempt) or checked_sha(commit) != run.get("head_sha"):
        raise Blocked("Q-PET suite job identity is invalid.")
    jobs, total = [], None
    for page in range(1, 11):
        response = client.get_json(prefix + f"/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100&page={page}")
        rows, count = response.get("jobs"), response.get("total_count")
        if not isinstance(rows, list) or type(count) is not int or count < 0 or total is not None and count != total:
            raise Blocked("Q-PET suite job evidence is incomplete.")
        total = count
        jobs.extend(rows)
        if len(jobs) >= total: break
        if not rows: raise Blocked("Q-PET suite job evidence is incomplete.")
    if len(jobs) != total:
        raise Blocked("Q-PET suite job evidence is incomplete.")
    for name, required_steps in REQUIRED_JOBS.items():
        matches = [job for job in jobs if isinstance(job, dict) and job.get("name") == name]
        if len(matches) != 1:
            raise Blocked("A required Q-PET suite job is missing or ambiguous.")
        job = matches[0]
        if (job.get("run_id") != run["id"] or job.get("run_attempt") != attempt or job.get("head_sha") != commit
                or job.get("status") != "completed" or job.get("conclusion") != "success"):
            raise Blocked("A required Q-PET suite job did not pass for the exact previewed commit and attempt.")
        steps = job.get("steps")
        if not isinstance(steps, list): raise Blocked("Required Q-PET suite steps could not be verified.")
        for step_name in (*required_steps, *extra_steps):
            matches = [step for step in steps if isinstance(step, dict) and step.get("name") == step_name]
            if len(matches) != 1 or matches[0].get("status") != "completed" or matches[0].get("conclusion") != "success":
                raise Blocked("A required Q-PET runtime or preservation test did not complete successfully.")
