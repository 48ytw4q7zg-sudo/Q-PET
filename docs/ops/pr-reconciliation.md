# Exact-head PR reconciliation checkpoint

This records the integration review on 2026-12-01 (Asia/Singapore). It is a
publication checkpoint, not an assertion that pending remote CI passed. Main at
the checkpoint is `1198a8dc1ab4092e06f3324ebcc3d69d6bb47ba0`.

| PR | Reviewed head | Scope and disposition | Exact-head CI at review |
| --- | --- | --- | --- |
| [#14](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/14) | `57e399c0effea98d8da2aaf6d2942dc98d416987` | Keep exact-SHA archive plans, leased deletion and automatic read-only planning. Both parallel automatic-event regressions remain. | [46445657667](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46445657667): success. GitHub mergeability was still unknown, not assumed clean. |
| [#16](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/16) | `d5f15e343229882463838f2c51688886d5c2c753` | Keep the no-delete finalizer and retained-candidate state. | [46446823086](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46446823086): success. GitHub mergeability was still unknown. |
| [#19](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/19) | `388c2e404cc41a8ead1243efaa3b763b808a505a` | Retain the stronger existing private-field, source-retry and bounded-summary code. Adapt the useful independent-documentation report projection to the current versioned report format; do not import the alternative attestor assumptions. | Prior `04176c6` [run](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46454195287) passed; that is not proof for the new head. New head is pending final combined validation. |
| [#20](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/20) | `0d2b65faecab36007e018020ea439491ef7c3d40` | Keep whole-program/component upgrade capability in one confirmed-plan transaction. Port validated external-data backup, H/D separation and conservative retention; supersede the competing program resolver/preview protocol. Retain the independent stable proof and current-data rollback. | [46463494387](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46463494387): running; original PR had a failing installer boundary test. Repaired combined CI is required. |
| [#21](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/21) | `c738cef1eea26c6f693f7854675d14d6d52294ae` | Keep scoped native event dispatch and actual AstrBot types. Retain both meaningful test sets, safe result decoration and one-receipt streaming, while preserving ordinary event settings and private configuration. | [46464169246](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46464169246): running. Local real-runtime reconciliation: 13 passed. |
| [#22](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/22) | `a572254104e41324dfd6ca6f162471b2161f124e` | Keep separate notifier permissions, paused-policy guard, durable publication failure, bounded framing, exact-main dispatch and no implicit deletion. | [46463486510](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46463486510): running. |
| [#23](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/23) | `9425cb8c0512c4b6d3ba9992ebf200854e2c5ac1` | Keep eight sources, documentation contract classification and historical identity checks, adapted to rules-version compatibility. Preserve stronger origin, same-week baseline, escaped-link, immutable history and bot-identity safeguards. | [46463473218](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46463473218): running. |
| [#24](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/24) | `f09300735acd90c0787b24e8993988771e8e7fb6` | Keep useful integration history, native pipeline coverage and honest source-build audit. Review returned it to draft because full-program upgrade and known report/data safeguards were still absent. The final reviewed tree supersedes its partial implementation. | [46464186292](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46464186292): running at review. |

The newer stacked PR heads were reported mergeable but unstable while checks
were running. Directly applying every competing implementation would reintroduce
removed guards and duplicate update protocols. The reconciled tree explicitly
selects one implementation, ports useful missing protections with regressions,
and retains the remote parent histories. A retained parent does not mean every
line from a superseded architecture remains active.

## Final merge and closure procedure

The final candidate must pass all five complete-suite jobs on its exact source
and have no independent-review blocker. Record its run and immutable tree before
merging. Then verify every reviewed branch head is an ancestor of main. If a
stacked/duplicate PR remains open despite that ancestry, retarget it to main
where appropriate and close it with an explicit already-included explanation;
do not pretend its original pending CI was successful.

Refresh a branch whose head changed after this checkpoint instead of overwriting
it. Only exact heads fully preserved by main may enter the archive plan. The
repository's automatic branch deletion setting was checked and is **false**.
All archive tags must be read back before Q is asked to confirm deletion. No
branch deletion is included in this checkpoint.

## Observed CI failures addressed before final publication

The completed #24 run `46464186292` passed both actual MaiBot jobs and the Windows source installation job, but failed Linux CoreChecks and Windows archive tests. Those successful jobs are context, not proof for this candidate.

- Linux: `LocalModel.Cli(list)` wrote a JSON body although the actual importer never reads stdin. The process could exit first, producing `Broken pipe`. A deterministic no-body wrapper still executes the real Python/SQLite importer; it reproduced the failure before the caller fix, then all 32 persistence assertions passed. Resolve requests retain their original JSON input.
- Windows: the test-only GitHub API used text-mode Git stdin/stdout, normalizing CRLF and trailing whitespace. Production's immutable blob hash check correctly refused the corrupted response. Raw binary fixture transport now preserves CRLF, missing final newlines, UTF-8, whitespace and binary bytes; the 15 focused archive/report tests passed. The production hash check was not weakened.

Final local candidate checks: 760 CoreChecks assertions, 234 upstream tests (232 passed and two Windows-only skips), 65 frontend/desktop tests, and 13 actual AstrBot runtime tests. Exact final remote CI remains the merge gate.

## Concurrent integration refresh after publication

[PR #26](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/26) initially published tree
`cb40d7b3fb7e44e8495e6146be59fa3e85387b86` at `eed1be9c87ca64260de0c58f868fa66b5f047eac`.
Independent source review found no blocker in the selected implementation.
Its [suite run 46472639967](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46472639967)
passed both actual MaiBot jobs and both operating-system checks, including the
real HTTP gates and Windows lifecycle tests; the full Windows source installation
was still running at this checkpoint. A subsequent candidate needs fresh CI.

PR #24 concurrently advanced to `efd2339ffd5abaf96ff05d8ab68bc69a09c85637`.
Its merge changes were reviewed separately from constituent histories already
retained here. The useful missing delta is narrowly scoped: reapply the recorded
MaiBot default-key redaction to both upstream merge inputs, refuse nonempty
defaults during source planning/builds, and ship the required helper with the
installed controller. Exact integer bot IDs are also required in weekly issue
identity checks; a new float-ID regression failed before the guard was added.

The public settings projection was already retained. This candidate keeps the
stronger existing private-field separation, home/data-directory binding,
bodyless CC Switch list call, exact Git-byte fixtures, native streaming guard,
and independently verified preview/program transaction. It does not replace
these with the competing updater/CI implementation or restore recorded
credential-like upstream fixture values. The concurrent head is retained as
history after these useful changes were ported and independently reviewed.
The narrow redaction port passed 8 redaction, 6 source-build and 28 source-merge
tests, plus the PowerShell installed-controller boundary checks. The actual
tracked provider source and its value-free redaction record also passed the
production checker. No removed credential value is stored in that record.
