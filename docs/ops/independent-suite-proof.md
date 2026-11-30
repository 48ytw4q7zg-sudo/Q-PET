# Independent suite proof and stable installation

## Problem and trust boundary

A candidate-controlled workflow can use familiar job names and return green
without checking the intended source. A commit status by itself can also be
written by unrelated jobs. Neither is sufficient authority for a stable local
installation.

The suite now records the event, immutable base and actual checkout head in a
GitHub step name. Ordinary PR jobs explicitly test the PR head; the independent
controller requires current main to be its ancestor and GitHub's current test
merge to have the identical tree. It therefore never borrows evidence from a
different source or an old merge base.

`suite-attest.yml` runs from main after suite events, or by manual dispatch with
an existing run ID. It checks out only its own standard-library-only policy and
the trusted suite workflow. It does not run candidate code, download artifacts,
read candidate logs, restore candidate caches, create or approve a PR, or merge
anything. Its only write permission is `statuses: write`; reads are restricted
to fixed GitHub repository metadata endpoints.

## Evidence checked

- Official repository, workflow ID and path, event type, source commit and
  branch, latest suite run, and latest exact attempt.
- Every required Windows/Linux job and every installation, real component,
  cooperation, update/rollback and relocation step; skipped steps do not pass.
- The exact source/base checkout binding and successful pinned checkout step.
- A regular Git blob for `suite.yml` identical to the controller's trusted
  main version. A PR changing its own workflow cannot approve itself.
- For ordinary PRs: unique current same-repository PR, current base/head,
  mergeability, main ancestry, exact test-merge parents and identical tree.
- Identity rereads before and after success publication; partial success is
  revoked on both already-bound targets if evidence changes. Revocation still
  attempts the second target if the first write fails.
- Revoke the previous head status from minimal trusted source identity before
  reading merge metadata. A temporarily missing merge ref or an advanced main
  cannot leave an older success in force; failure publication stays source-bound.

Ordinary PR and fully verified main results both write `qpet/upstream-integration`
for the complete integration gate, alongside `qpet/suite-verified`. This makes
the tested gate available for initial branch-protection setup after bootstrap.
Both contexts share every source check and failure/rerun/drift revocation. The
weekly reusable validation/finalizer retains its existing integration context;
do not require `qpet/suite-verified` globally for that path.

## Local stable verification

`stable_release.verified_main(client, expected=None)` selects current main.
`verified_commit(client, commit, expected=None)` supports an immutable official
release commit that remains an ancestor of main. Both return an opaque evidence
object for the preview; apply passes that object back as `expected`.

The `qpet/suite-verified` status is only a pointer. The installed verifier reads
the linked independent workflow run and checks its source, workflow identity,
attempt, successful policy step and exact source/tree/suite-run/attempt proof
step. It checks the controller's Git blobs against the installed policy and
pinned privileged workflow. It independently rereads the complete source jobs
and latest source/attestor attempts. A forged green marker, foreign workflow,
candidate artifact, old attempt or skipped runtime step cannot authorize an
installation. Evidence failure leaves the active program and user data alone.

Git objects are reused only within this read operation because their IDs are
immutable. Mutable refs, runs, attempts and status pointers are read again.
There is no persistent unverified proof cache.

## Bootstrap and future policy changes

This change introduces the privileged controller and changes the suite checkout
contract. It cannot manufacture proof under the prior controller. The initial
combined PR needs independent source review and the complete exact-source suite
CI. After that reviewed merge, main suite CI and the new independent controller
can emit the first stable-installation proof. No author-bot approval or temporary
weakening of a required check is introduced.

Normal application/source changes that leave `suite.yml` unchanged can use the
ordinary PR gate. Main protection must require that gate strictly, including an
up-to-date base. A green status on an obsolete head is not authority to merge
against a different main.

Changing any byte of `suite.yml`, including adding checks or changing a comment,
is deliberately outside the ordinary gate: the candidate workflow must equal
the trusted main workflow. Human approval or redispatching the same attestor
does not create an exception. Such maintenance needs an explicitly reviewed
controller-policy transition first; no automatic transition or protection
bypass is implemented here. The installed consumer can accept an already
reviewed main suite workflow without pinning every business-test change, but
that does not itself authorize merging the workflow change.

Historical release proofs remain usable after main advances. Changing the small
privileged `suite-attest.yml` or
`attest_suite.py` policy is a trust-policy change: an installed older verifier
refuses an unknown controller. Such a change needs an explicitly reviewed
updater bootstrap. It is not silently inherited from an upstream candidate.

The ordinary PR path accepts same-repository PRs targeting current main. A fork
or a partial failed-job rerun does not gain an automatic equivalence exception;
collect a complete suite attempt. Main moving while an attestor is queued, or
a later event replacing its pending concurrency entry, can leave proof pending.
Dispatch the attestor from current main with the existing exact suite run ID to
recheck it. A missing proof blocks stable installation without changing local
programs or settings.

## Validation record

The regression asserting that green candidate CI without independent proof is
insufficient was observed failing against the old verifier (`Blocked not
raised`). The new policy and consumer tests exercise source identity, forged
markers, fork/workflow substitution, skipped jobs/steps, stale/new attempts,
workflow drift, historical main ancestry, tree file modes, bounded pagination,
and races before/during status publication. Fixture writes are isolated; these
tests do not change repository settings, statuses, PRs or user data.
