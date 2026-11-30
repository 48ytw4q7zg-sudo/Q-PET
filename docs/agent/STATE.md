# Q-PET maintenance state

## Goal

One integrated source installation; weekly upstream evidence and optional model summaries; previewed safe updates preserving all personal settings; reviewed PRs and one protected main branch. Follow the user's six-round maximum; stop only for a concrete license conflict, final branch deletion confirmation, or an observed access blocker.

## Round 1 — baseline audit

- Completed: live repository/PR/CI inventory, attached history comparison, actual R1–R4 identification, settings read, license and data boundary audit.
- Baseline: `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`; 12 merged PRs, no open PR, only main; existing CI green.
- Actions create/approve permission already enabled; main protection absent.
- Verified existing updater regressions: 35 run, 33 pass, 2 Windows-specific skips.
- Next three objectives: rules-only report fallback; explicit archive/confirmation cleanup; stable update preview with preserved settings.

## Round 2 — report, branch-retention and update transactions

- Branch cleanup: PR #14 implements read-only automatic planning, exact-SHA confirmation, immutable archive tags and leased deletion; 29 focused tests passed. No branch has been deleted.
- Local reports: rules work without a model key, bounded optional summaries cannot set risk, network-only failures defer without consuming a paid weekly attempt; CoreChecks passed 555 assertions.
- Repository reports: fixed ISO-week Markdown, historical archives, exact-commit conditional notices, stable release and default-branch evidence; weekly tests 9 passed, workflow tests 34 passed.
- Update preview: stable CI identity and explicit advanced confirmation are implemented and in independent review; recovery-only entry and UI tests are being checked.
- Concurrent PR #13 was discovered after the baseline audit. Its unique data/license/weekly audit material is retained; its policy-only pause will be reconciled with #14 rather than overwriting the confirmation protocol.
- Next objectives: preserve unknown fields through actual panel reads/writes; run exact combined CI; add branch protection and prepare the final archive manifest.

## Round 3 — reconcile private settings, eight report sources and real CI

- Preserve disk-only extension fields in suite settings, PetStore, SocialEngine, memory, Live2D and CC Switch imports. Public projections and recursive API write allowlists remain separate; future schemas cannot be downgraded by a patch.
- Reconcile PR #23 and the updated #22 with the existing implementation: retain all six source repositories, two independent documentation repositories, Singapore ISO weeks, verified Markdown history and idempotent impact issues. Preserve the stronger local report implementation, including persisted 30-minute source retries, summary-only model output and bounded old/new report state.
- New regression failures reproduced and repaired: legacy Markdown prevented publication; legacy issue markers created a second issue; ordinary source and protocol-document changes were reported too optimistically; an unverified bot identity could receive a write. Import-time trusted controller identity is retained on check-only and failed publication paths.
- Complete GitHub suite success observed for [#14 run 46445657667](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46445657667), [#19 run 46454195287](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46454195287), [#21 run 46450544824](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46450544824) and the earlier [#22 run 46451757580](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46451757580). These results cover those exact heads, not later integration commits.
- Concurrent main merges #13/#15/#17/#18 through `1198a8dc1ab4092e06f3324ebcc3d69d6bb47ba0` are preserved by a normal merge. No branch was deleted.

## Round 4 — whole-program transaction, complete-suite gate and credential defaults

- Stable/advanced preview and single-use confirmation are implemented; exact CI source identity, expiration, source changes and recovery-only behavior have regressions. Whole-program updates are being integrated into that same transaction and independently reviewed for process/data ownership and old entry points.
- Add a trusted main-only complete-suite attestor. It reads immutable Git/GitHub execution identities, checks all five jobs and required steps, revokes stale success and cannot execute candidate code or merge a PR. Thirteen attestor tests cover initial and independently found revocation races. Protection is still pending live validation; no gate is bypassed.
- Remove an inherited API-key-shaped vendor default and opaque webhook-test token values. Safe failing regressions preceded the repair; local patches are recorded. This removes the values from current source, does not claim historic values were revoked, and does not rewrite history.
- Combined local verification before final whole/report reconciliation: 692 CoreChecks assertions, 154 upstream tests (152 passed; two Windows-only skips), 51 configuration tests and 64 frontend/desktop tests. Later reconciled files still require the final complete exact-head CI.

## Remaining rounds

Round 5 is reserved for final exact-head CI/review/merge, live weekly/controller and main-protection validation, and an immutable archive/deletion proposal. Round 6 is available only for a concrete failing acceptance item; it is not permission for unbounded optional redesign. Final branch deletion must wait for Q's confirmation of the actual archived SHA list.

## Decisions

- Keep the existing `vendor/`, `deploy/components.lock.json`, `third_party/upstream-snapshots.json` and patch export/replay architecture; do not create duplicate competing lock files.
- Existing R1–R4 fixes remain in place and are revalidated; new fixes get focused regression tests.
- Keep original license files. Q-PET license and character redistribution authorization remain undeclared/uncertain; no new offline bundle or relicensing.
- No branch deletion before Q confirms the concrete exact-SHA plan. New fix branches will remain until that confirmation.
- Model text is untrusted optional summary, never update authorization or compatibility proof.

## Blockers / limitations

- .NET SDK 10.0.404 is available locally. The actual HTTP CLI harness is blocked before HTTP assertions by this environment's Unix named-pipe permission; unchanged Windows/Linux GitHub CI runs those tests successfully. This local limitation is not marked as a test pass.
- Github App administration endpoint is unavailable; authenticated browser UI is available for settings.
- Actual user QQ login, paid API behavior and native Windows desktop interaction require the user's own account environment; CI uses controlled providers and real component processes.

## Acceptance tracking

R1–R4 regression coverage remains intact. Settings preservation, reporting and confirmed-only cleanup have passing local and exact-head remote evidence. The final combined whole-program transaction, live no-key weekly dispatch and protection configuration remain pending. See [build reproducibility boundaries](../ops/build-reproducibility.md) and [license audit](../ops/license-audit.md): a verified source installation is not a claim that every dependency is source-rebuildable, byte-reproducible or cleared for a new combined distribution. Final branch deletion remains explicitly unapproved.
