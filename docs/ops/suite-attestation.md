# Complete-suite commit-status attestation

The repository can require `qpet/upstream-integration` on `main` with strict
up-to-date checks, force pushes disabled and branch deletion disabled. The
existing upstream finalizer already publishes this context for its independently
validated candidate and the merge commit with that exact source tree. Ordinary
PRs obtain the same context through `suite-attest.yml`.

## Evidence and permissions

The attestor runs only from the fixed repository's current default `main`
controller. Its only write permission is `statuses: write`; contents, Actions
and pull requests are read-only. It never checks out the PR, executes candidate
code, downloads artifacts or logs, restores a cache, edits a PR, merges a branch,
changes protection, or calls an administrative bypass.

For an ordinary same-repository `pull_request` suite run it requires:

1. The fixed suite workflow path and ID, the latest same-repository PR run for
   the exact head, and that run's current attempt. A newer run on another branch
   with the same commit also prevents an older run from attesting success.
2. One unambiguous open PR associated with the exact commit; its current head,
   base, repository and branch must agree with the run and current `main`.
3. Current `main` is an ancestor of the tested head. GitHub's test-merge ref and
   PR merge SHA must agree, with exactly `[main, head]` as parents and the same
   Git tree as the tested head.
4. The suite workflow's actual regular Git blob is identical in trusted `main`
   and the candidate. Git tree metadata is used, so symlink resolution cannot
   disguise a different workflow file.
5. All five existing suite jobs and their required build, protocol, runtime,
   installation, preservation and rollback steps passed in that exact attempt.
   Each job must also have a successful pinned checkout step and a successful
   source-binding step naming the original event, base SHA and checked-out SHA.

The source-binding step is needed because GitHub run metadata can have an empty
`pull_requests` array. Its name is expanded from GitHub's event context by the
trusted workflow and read from GitHub's job-step API. The checkout uses the same
head expression. No file, log text or artifact produced by PR code is accepted
as source identity.

Once the latest run and current same-repository PR head are bound, the attestor
clears any older success before requiring mergeability. An incomplete run becomes
`pending`; failure or cancellation becomes `failure`, even while GitHub is
recalculating the PR's merge ref. It also revokes any merge SHA whose immutable
tree and exact parents can be proved; an unverified merge SHA is never written.
New success additionally requires all the merge, source and job evidence above.
Skipped required work or invalid job/source evidence becomes failure.

All identities are read again after evidence collection and around success
publication. A detected concurrent change revokes a partially posted success back
to pending, attempting every bound SHA independently if a status write fails.
Any write failure fails the controller; an unavailable GitHub API cannot guarantee
revocation. Stale events cannot sign a newer run or attempt. GitHub reads and
status writes are not one atomic API transaction; strict branch freshness remains
necessary alongside these checks.

## Main verification after an upstream merge

A merge made with the repository's `GITHUB_TOKEN` does not trigger an ordinary
push workflow. After a confirmed main ref update, the upstream controller emits
that exact commit before secondary report/PR writes. A separate least-privilege
job loads the trusted pre-import controller and requests the fixed main suite.
It has no candidate checkout input and never writes a success status. Existing
runs and uncertain acknowledgements are reconciled by bounded readback; reruns do
not repeat a possibly accepted dispatch. Main drift fails closed.

Main push and manual suite runs are also attested by the trusted controller. They publish both fixed contexts under the same evidence and revocation checks, so the integration gate becomes selectable after the verified bootstrap main run.
Stable update previews independently require all five successful jobs, each with
the actual main event/base/head source binding, and the same latest successful
run/attempt before and after job collection. The status is only a discovery
pointer: the installed verifier also checks the actual independent attestor run,
immutable policy and privileged workflow blobs, successful source/tree/run/attempt
proof step, current proof identity and repeated source evidence reads. A dispatch
acknowledgement, forged green context or older passing run cannot substitute for
those checks. Details and bootstrap limits are recorded in
[independent-suite-proof.md](independent-suite-proof.md).

## Missing events and workflow changes

`workflow_run` handles requested, in-progress and completed suite runs. A missed
event can be replayed through **Attest complete suite CI → Run workflow** on
`main`, supplying only the existing suite `run_id`. Manual dispatch repeats all
checks; it is not a manual-success override. A branch updated with current main
needs a new exact-head suite run. Fork runs are never attested by this controller.

Changing `suite.yml` deliberately blocks automatic ordinary-PR attestation until
an independent trusted-controller validation and review process has approved the
new workflow contract. This patch does not implement that separate bootstrap
process. Do not spoof the status, disable protection, use an administrator bypass,
or remove required checks to merge such a change. The initial introduction must
complete full validation and merge before this context is required by protection.
Ordinary source and dependency changes that retain the trusted suite workflow can
use the automatic path.

## Trust boundary

This gate verifies GitHub execution evidence and exact source identity. It does
not prove that every modified test is useful or that passing code has no bugs;
source review remains part of maintenance.

A commit-status context is not a cryptographic credential. Another credential or
same-repository workflow with `statuses: write` could publish the same context.
Repository-default read-only token permissions do not prevent a same-repository
workflow from explicitly requesting write permissions. To defend additionally
against malicious repository writers, use a dedicated GitHub App as the required
status source, with its credential restricted to a protected main environment,
or an applicable trusted required-workflow ruleset. Neither extra account setup
nor a claim that ordinary GitHub Actions status labels provide that isolation is
part of this change.
