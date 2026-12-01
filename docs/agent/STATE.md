# Q-PET maintenance state

## 2026-12-01 continuation — round 3 source freeze

- Reviewed the later PR #30 head `1c5d0406c91daca4db0a18b64bc3ea0b44ddc9e0`: its normal parents and useful `Allow: POST`/empty-body HTTP assertions are retained. Its alternative GET/HEAD implementation has the same behavior already fixed in #31; older candidate-selection notes do not override the fuller current source-specific recovery and toolchain work. The final integration preserves these remote histories in one reviewed candidate before any main merge.
- PR #31 is published at `6c7cfa9a6ca956783e9e13b2008287f601f68a9e`, tree `24d673d76e08a4e78093bd5d648659354484f63a`, retaining the reviewed #28/#29/#30 histories. Its complete local checks passed 838 assertions and 279 upstream tests (277 passed, two Windows-only skips). The new exact CI must confirm the repaired GET/HEAD route and full installation; the earlier failed HTTP run is not acceptance evidence.
- The separate toolchain follow-up retains the reviewed `e61b98c` changes: Node 24.22.3, .NET SDK 10.0.404, uv 0.13.10, AstrBot CPython 3.12.16 and MaiBot CPython 3.13.18. Official archive identities, content receipts, legacy-directory comparison, actual component-venv version/private-base checks and PowerShell Legacy argument handling were independently reviewed. Plan remains read-only and existing personal data is not replaced.
- Both operating guides, the source notes and build-reproducibility document now describe the actual pinned behavior. Existing same-patch Python caches and all transitive dependencies are not claimed to have complete byte-for-byte reproducibility. Keep the trusted main suite workflow byte-identical, as required by the independent attestor; its broad auxiliary tool ranges remain extra coverage. The full Windows suite uses the exact installer pins, and the existing installer-check step executes the new toolchain regressions. No proof or CI gate is weakened.
- Only the final combined gates, ordinary reviewed merge, live no-key report, main protection and exact archive proposal remain in this bounded round. No optional redesign follows. Keep actual CI/merge evidence in the PRs and risk Page; branch deletion still requires Q's final exact-list confirmation.

## 2026-12-01 combined concurrent-fix verification

- Preserve the normal parent histories of PR #31 `9b1868d`, PR #30 `8b5c576` (including `12b5a7e` and #29 `3829ca4`), and #29 `bed70d6`. The latter explicitly rejects GET/HEAD on the notification claim route with 405 and `Allow: POST`, after both operating-system CI checks exposed the old fallback-route mismatch. Exact combined CI is still required.
- Keep source-specific semantic notifications, durable per-source recovery and the fuller desktop tests from #31. Retain the concurrent two-active-source ordering case and stable display order without restoring the older whole-report fingerprint.
- Documentation comparison recovery retains all four tests from #30. An additional real collector regression first failed for missing, exactly 400-character, and clipped non-Markdown patches in the documentation repository; those incomplete old report ranges now retain their baseline until covered.
- The following dated checkpoints describe their earlier source trees and test counts. They do not replace verification of the final combined source.

## 2026-12-01 follow-up — bounded acceptance continuation

- Audit fixes main at `de6b914`, PR #28 at `bf1062e7` (already includes #29 `928cef8`). See [current audit and repair plan](../ops/acceptance-followup-2026-12-01.md). Existing six historical rounds below remain historical.
- Current three objectives: complete reviewed guide candidate; persist desktop impact identity across weeks; retain documentation comparison baselines across failed/partial observations. No integration redesign or new distribution is authorized by this continuation.
- Documentation baseline repair: failure-first tests reproduce 11 failures; 42 weekly tests and 265 upstream tests pass, two Windows-only cases await their runner. Independent reverse-test review reproduces all nine partial-evidence failure variants. Source coverage caps remain explicit.
- Existing Space, Page and Monday 11:17 Singapore automation are verified active; no duplicate task. Actions create/approve switch is on with default read permission; main protection remains absent. Fourteen exact historic archive tags already exist; final branch deletion still awaits the user's exact-list confirmation.
- Next: independently review desktop repair, publish focused PRs, verify exact complete CI and ordinary merges, refresh Page evidence and final branch manifest. Root/bridge/asset/native redistribution licenses and actual user QQ/model/Windows acceptance remain open.

## 2026-12-01 continuation — rounds 1–2 of at most 6

- Round 1 audited current GitHub, exact PR heads, settings, all branch ancestry,
  existing Page and recurring task. It reproduced real consecutive-collection
  notification drift and local report-ID repetition. Original R1–R4 remain
  fixed; updater regressions passed 49/51 with two Windows-only cases, plus 32
  whole-plan/backup/credential checks.
- Remote heads advanced during the audit. Preserve `bf1062e` and its `928cef8`
  durable recovery boundary, including failed-notification retries. Cancelled
  earlier CI is not acceptance evidence for the new source.
- Round 2 has three bounded goals: source-specific report notification impacts
  with conservative incomplete-evidence handling; persistent desktop notice
  claims and semantic read state; exact verified build toolchain versions.
  Each fix has an isolated worktree and red/green regression evidence.
- Notification fixes are integrated locally. The upstream suite passed 274
  tests (272 passed, two Windows-only skips), retaining the concurrent recovery
  tests and adding per-source recovery across failed notification jobs. Desktop
  review checks passed 177 assertions and 29 frontend tests. Missing or clipped
  patch tails retain conservative evidence identity; delivery claims do not
  acknowledge the unread report. The local HTTP harness remains blocked before
  assertions by this container's Unix named-pipe permissions and must run in CI.
- Final integrated CI, ordinary merge, live rule-only weekly dispatch and main
  protection are pending. Page/schedule already exist and remain enabled at
  Monday 11:17 Asia/Singapore; do not create duplicates. Final branch deletion
  still requires Q's confirmation of the archived exact-SHA plan.

## 2026-12-01 combined documentation and weekly-notice follow-up

- Preserve both reviewed histories: PR #28 at `5a73495a70fb07f03e5c10e921fa60f58ee503a3` and concurrent PR #29, including its original `586fcf39231c56df89b99525fb0179c0f1a49e12` and reviewed recovery fix `928cef8b101037acb0d1c941f1a4a6a7c9c6277f`, on main `de6b914578fd31c49605c0952c9271c7c89acbe1`. Resolve only the actual documentation/state/ledger conflicts; keep the complete new installation and whole-suite update instructions.
- Independent review reproduced a new PR #29 blocker with validated reports: source outage A, one no-impact recovery week, then the same outage A produced `created / not-needed / unchanged`. Two production-path tests failed before the focused repair. The fixed outer `weeklyNotification.lastClearAt` persists the recovery boundary with notes; suppression verifies the old issue's immutable report and observation time. The versioned risk evidence, personal data and update transaction do not change.
- The focused fix passed 38 weekly tests, including seven independently repeated recovery/old-issue/same-week/lost-acknowledgement/notes-persistence regressions. Both the focused source and the combined candidate ran the complete 263-test upstream suite: 261 passed and two Windows-only checks skipped on Linux. All 6,711 resource entries and whitespace checks verify. The combined candidate still requires its own five-job suite and independent proof before merge.
- The active plan is [change-plan.md](../ops/change-plan.md). All older checkpoint statements below are source-freeze history. Latest exact head/tree, five-job suite, independent proof and merge outcome belong in the live PR closeout; previous green runs do not validate a later combined tree.
- Main protection is prepared with `qpet/upstream-integration`, strict freshness, conversation resolution and no administrator bypass. It has not been saved in this checkpoint. Actions create/approve is already enabled with read-only defaults.
- The final branch inventory must include both newly merged branches, each archived at its exact head before Q confirms deletion. No branch deletion is authorized by this integration.

## 2026-12-01 installation-guide follow-up

- The six-round implementation below has already converged through merged PR #27. Its exact main `de6b914578fd31c49605c0952c9271c7c89acbe1` passed [all five suite jobs](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46494253694) and [independent proof](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46500493252). [Rules-only weekly check](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46494517149) also succeeded. Historical pending gates below describe the source-freeze time; [PR #27 closeout](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/27#issuecomment-7290180902) records their subsequent execution.
- This follow-up has three bounded goals: synchronize the two operating guides with the merged UI; retain and verify PR #28's read-only installation diagnostics; repair its missing resource checksums. It does not reopen the updater design or introduce another lock/patch layout.
- A concurrent checksum-only correction advanced PR #28 to `f57a692d27820de34b6f27fb33199b99d28bbe44` before publication. Its four corrected hashes and commit are retained; this documentation follow-up descends from that head and regenerates only the final changed entries. No concurrent source change is overwritten.
- Updated instructions distinguish initial installation, old-program bootstrap, weekly evidence collection and confirmed whole-suite upgrades. They name the actual buttons, keep no-key rule reports, describe recovery and retained newer data, and preserve external-data/old-protocol refusal. The installer plan checks named directories and entry points; it is not proof of complete sources or runtime compatibility.
- Local validation: 250 upstream tests ran (248 passed, two Windows-only skips); all 68 frontend/desktop tests passed; PowerShell 7.5.4 installer boundaries passed, including 12 desktop-readiness and eight relocation checks. The final resource ledger, whitespace and guide links are checked before publication. No local Windows desktop or personal QQ/API session was tested.
- Independent review found no new source blocker in the four original PR #28 files other than the missing ledger update. The final head still requires its own complete five-job CI and independent proof before ordinary merge; see the live [PR #28](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/28) checks and closeout for the outcome without changing the verified tree merely to record it.
- Actions create/approve was read back enabled with repository-default read permissions. Main protection still requires completion of GitHub's Confirm access flow. All fourteen previous branch archives match their heads; closed-unmerged alternatives are main ancestors. No deletion is authorized. A final-main exact-SHA plan must include any newly merged branch before Q confirms deletion.
- Licence, native resources, source reproducibility and real-account Windows acceptance limits remain as recorded in `docs/ops/`. No new offline bundle or licence change is part of this repair. Ordinary revert PRs remain the repository rollback path.


## Concurrent PR #29 source-freeze checkpoint — 2026-12-01

- The live baseline is `main@de6b914578fd31c49605c0952c9271c7c89acbe1`, following merged PR #27. The original R1–R4 repairs remain present; this run re-executed seven focused activation, rollback, private-file collision and managed-deletion regressions successfully. The clock/restart checks remain in CoreChecks and run in the full CI suite.
- [The current audit and execution plan](../ops/audit-2026-12-01.md) supersedes earlier inventory snapshots below. PR #28's four-file resource-ledger failure was reproduced, then repaired as `f57a692d27820de34b6f27fb33199b99d28bbe44`; all 6,710 resource entries verify. Its exact new suite is [46544861017](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46544861017), whose live conclusion is the authority for that commit.
- Cross-week issue deduplication now compares substantive source/risk/evidence/validation advice, excluding week, collection time and the Q-PET-only base commit. It preserves each weekly report, accepts both historical bot issue formats and their old content digests, keeps closed unchanged issues closed, and compares the latest notice so a real change or reversion is not suppressed. Two red/green regression rounds preceded independent review; all 31 weekly-report tests passed. Validation advice is not an executed CI result.
- The existing [Q-PET project space](https://chatgpt.com/space/page_6b0e11e57c2881919b96f41fd69aafcd) and [risk report page](https://chatgpt.com/space/page_bfe64a2572a08191b7133312818d8c77) are the continuing operational record. The enabled page task runs every Monday at 11:17 Asia/Singapore, next scheduled for 2026-12-07. Preserve concurrent user edits and notify only a new impact, material risk change, validation change or new blocker.
- Browser inspection confirmed Actions may already create/approve PRs and default tokens remain read-only. The final protection plan requires `qpet/upstream-integration` with strict freshness, no force push or deletion, preserving the weekly reusable validation path. `qpet/suite-verified` remains an additional installed-source identity check and is not globally required from the weekly finalizer.
- Fourteen old branches have no unique commits and already have exact matching `archive/2026-12-01/...` tags. No branch has been deleted in this run; the final deletion still requires Q to confirm a fresh exact-SHA plan. Original license boundaries, user data, and the established update transaction remain unchanged.

The earlier six-round entries below are retained history, including their then-current pending states. Record final merge/protection/report-run evidence in the linked risk page and the corresponding live PRs rather than interpreting those historical pending lines as current failures.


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

- Stable/advanced preview and single-use confirmation are implemented; exact CI source identity, expiration, source changes and recovery-only behavior have regressions. Whole-program updates use that same transaction, with independent review of process/data ownership, startup leases, old entry points and persistent recovery. Default whole updates build the fully verified current main; an optional official-release mode retains strict artifact and source verification.
- Add a trusted main-only complete-suite attestor. It reads immutable Git/GitHub execution identities, checks all five jobs and required steps, revokes stale success and cannot execute candidate code or merge a PR. Thirteen attestor tests cover initial and independently found revocation races. Protection is still pending live validation; no gate is bypassed.
- Remove an inherited API-key-shaped vendor default and opaque webhook-test token values. Safe failing regressions preceded the repair; local patches are recorded. This removes the values from current source, does not claim historic values were revoked, and does not rewrite history.
- Combined local verification after final reconciliation: 755 CoreChecks assertions, 217 upstream tests (215 passed; two Windows-only skips), 57 source/configuration/redaction tests, 68 frontend/desktop tests and 13 actual AstrBot runtime tests. The PowerShell installer boundary suite passed. The weekly-only CoreChecks subset passes 136 assertions, included in the complete total. Final exact-head remote CI remains mandatory.

## Round 5 — exact-head CI, reconciliation and administration

- [PR #24](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/24) initially carried the combined integration. Its initial [run 46464186292](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46464186292) exposed a Linux CC Switch closed-stdin race and Windows test-fixture newline conversion. Neither failed result is accepted as a merge pass. The stdin protocol now matches the child command; raw Git blob fixtures preserve UTF-8, CRLF, LF and trailing bytes, with red/green regressions. Its separate complete Windows installation/real-component job passed, but that does not validate later trees.
- Backup retention runs only after verified health or verified committed recovery, while lifecycle/update locks remain held. It retains at least three verified backups and removes an older file only when another retained backup proves the same path, size and hash. Unknown/unique data is protected; cleanup failure does not roll back a healthy update. Four integration regressions and fifteen retention tests pass.
- Concurrent PR #20's latest production replacement still loses recovery, lifecycle leases, latest exact-head CI evidence and protocol probing. Preserve its history and useful raw-blob fixture correction, while retaining the reviewed unified updater. #21's additional native-streaming fix is independently retained: four failing regressions become part of 13 passing real AstrBot runtime tests, proving one complete reply and rejection of oversized, media or CQ streams before any HTTP delivery.
- The current tracked-text credential scan covered 6,030 UTF-8 files (62,064,338 bytes), with zero unresolved non-fixture candidates after one test literal was made explicitly synthetic. It excludes 669 binary assets and historic commits; it is not a credential-revocation claim.
- A parallel update moved #24 to `efd2339` during final preparation. Preserve that history and publish the reconciled result on `fix/final-verified-suite` to avoid competing writes to the same branch. Adopt value-free redaction replay before source merging, build-time rejection of reintroduced defaults, the installed helper dependency, extra settings projections and fixed-week documentation evidence. Retain the stronger startup/recovery leases, CC Switch stdin repair, latest-run attestation revocation and existing regression coverage. The source/configuration/redaction suite passes 57 tests.
- Re-read live administration settings: Actions create/approve remains enabled with repository-default read permissions; main still has no classic protection. The requested equivalent complete-suite gate will be validated before protection is added. No existing protection is weakened, no approving review is submitted by the PR author, and only one attestor implementation will publish the context.
- Official weekly evidence is now integrated into local deterministic risk and unread notices: exactly eight fixed sources, current Singapore ISO week, one fixed notes ref resolved to a commit, and a commit-bound Markdown link. Model summaries cannot reduce the inherited risk. Missing, stale or inconsistent metadata remains an evidence gap; saved historical reports remain readable. Boundary regressions also cover crossing into a new Singapore week during collection.
- Pending: final combined exact-head Windows/Linux suite, trusted main attestor observation, no-key weekly dispatch, main protection, and immutable branch archive proposal. No branch deletion is authorized.

## Round 6 — bounded CI and review corrections

- Publish the reconciled result as [PR #27](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/27). Its first exact-head [suite run 46473783347](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46473783347) passed Linux checks and both real MaiBot runtimes, but Windows backup-retention checks failed. That head is not mergeable evidence; the full Windows installation was still running when these corrections were prepared.
- Reproduce the Windows identity incompatibility without removing concurrency checks: path `stat` and handle `fstat` can assign different meanings to `ctime` ([CPython issue 157671](https://github.com/python/cpython/issues/157671)). Compare common file identity across APIs, then retain full before/after identity and change-time comparisons independently for each API. The original fifteen retention tests plus two new compatibility/mutation tests pass locally; the new exact-head Windows run must confirm the repair.
- Review PR #26 through `fc4af94dc838bde95d8992204823e533260631ae`. Retain its history and useful narrow corrections: whole-controller capability probes, fresh renderer startup checks, exact 40-character weekly SHA identities, escaped Markdown archive compatibility, actual-source binding for stable main verification, and independent main CI dispatch after bot merges. Preserve existing leases, post-build plan revalidation, safe backup proofs, current-week validation, source-only offline retries and failure-first attestor revocation.
- Stable evidence now requires all five jobs to bind the actual main SHA and rechecks the latest run/attempt after reading jobs. The separate post-merge dispatcher checks out the trusted pre-import controller, has only contents-read/actions-write, sends at most one fixed main dispatch, and reads back uncertain results. A queued dispatch is never counted as a passing validation.
- Preserve #26's additional redaction build-identity and source-plan regressions, copied-helper byte assertions, and strict bot identity tests across both issue marker formats. No alternative updater or second status publisher is introduced.
- The subsequent exact-head [run 46477152810](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46477152810) passed both Windows/Linux checks and both actual MaiBot runtimes, confirming the Windows stat repair. Additional cross-review still found a whole recovery/rollback capability boundary, so that head was held as draft rather than merged. The recovery fix has a real failing regression, 17 added assertions and independent review; pure component recovery remains compatible.
- Final remote-head reconciliation additionally includes #24 `ef2f40c` and #22/#23 `a572254`/`9425cb8`: retain the unique MaiBot port-reservation regression, nested active-link rejection, candidate publish without build servers and strict sibling-directory relocation. Update user-facing instructions to match no-key rules reporting, preview/confirmation, whole scope and confirmed-only branch deletion. All preserved histories remain normal merge parents.
- Current combined local evidence: 787 CoreChecks assertions; 235 upstream tests (233 passed, two Windows-only skips); 64 configuration/source/redaction tests; 30 package/archive tests (27 passed, three platform/dependency skips). PowerShell installer boundaries include 12 real PanelStart AST checks and eight filesystem rename cases; the Windows sharing-violation case remains for the Windows runner. All 68 frontend/desktop tests passed again; the 13 actual AstrBot runtime checks remain unchanged from the preceding verified tree.
- Exact-head [run 46480505957](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46480505957) exposed a Windows PowerShell 5.1 junction-cleanup exception in the new relocation test fixture, after its other source and core checks passed. The fixture now verifies the reparse point and removes only that link with nonrecursive .NET deletion, then proves the target sentinel is unchanged. All production relocation guards and nine Windows cases remain intact. A local injected provider exception reproduces the old failure; the corrected fixture and ordinary filesystem checks pass locally. Native Windows confirmation and complete final-head CI remain required; this failed run is not merge evidence.
- A final broader text scan enumerated 6,705 files: 6,036 UTF-8 text files (62,202,003 bytes) and 669 excluded binary assets, with no read errors. Its 107 heuristic matches are not reported as zero raw findings. Every match in a changed file was an explicit synthetic regression value; the remaining source files are byte-identical to the earlier reviewed scan. No new unresolved credential candidate was found. This remains a current-tree text review, not a binary/history scan or revocation claim.
- Remaining operational gates: complete exact-head CI, reviewed merge, live no-key reporting, trusted-main attestation and main protection, then immutable branch archives. This is the final repair round; no optional redesign follows. Branch deletion still requires Q's confirmation of the exact archived SHA list.

### Final bounded convergence within round 6

- Retain PR #27's lease-aware transaction after reproducing the competing candidate's linked archive deletion and missing post-build source/CI revalidation. Keep the safe refusal of unsupported external data bindings; do not restore the inactive-generation-as-backup-proof shortcut.
- One independently reviewed attestor now combines main/PR immutable full-suite proof with source-first revocation. A successful source run alone is insufficient installation authority; unavailable merge metadata cannot leave older head success intact. Thirty security/verification and twenty-four unchanged plan tests pass.
- Preserve both actual eight-source historical report shapes with strict rule versions 1/2, immutable Markdown bytes, and the original classification semantics. Current collection uses version 2 and keeps current-Singapore-week, collection-rollover and historical read/cadence protections.
- Retain every meaningful native pipeline regression from both candidates: sixteen real pinned AstrBot tests pass, including T2I/prefix/hook/preference boundaries and complete-stream rejection before any delivery. No production native behavior was replaced to manufacture a difference.
- Whole-candidate capability is checked before running the installer; actual Windows smoke verifies old Electron termination, the selected serving panel assembly and fresh renderer ownership through activation, injected recovery and rollback. MaiBot fixture ports remain reserved through preparation; source publishing avoids persistent private compiler servers, and relocation uses a same-volume directory rename without copy fallback.
- Concurrent PR #27 advances through `433aab4` were truly merged, preserving journal-derived recovery capabilities, strict sibling relocation and link-fixture cleanup. The incoming nested active-link regression is retained alongside all versioned archive cases. Independent review cleared the added recovery, relocation and report changes. The six H/D controller checks preserve the installed program home with separate private data; external-data whole updates remain refused.
- The UI defaults to whole-suite stable preview and its confirmation describes the actual scope. README and maintenance instructions describe no-key reports, manual branch-deletion confirmation, conservative backup retention, and safe legacy/external-data refusals.
- The final operator-documentation check found two remaining contradictory legacy passages in the capability matrix and cooperation guide. Correct them to describe the real opt-in native event path, no-key weekly report and confirmed whole-suite upgrade, including the one-time old-installer bootstrap and external-data refusal. This is a documentation/checksum-only correction; the published production, tests and workflows remain unchanged, and the corrected exact head still requires its own complete CI.
- The final main-context correction shares the existing full-suite verification and revocation loops across both fixed contexts, allowing the real completed bootstrap main run to expose the required protection gate. It changes no workflow permissions or pins. Independent review cleared it; 16 attestor and 16 stable-verifier tests pass, including failure, rerun and publication-race withdrawal.
- Combined local checkpoint: 804 CoreChecks assertions; 248 upstream tests (246 passed, two Windows-only skips); 68 frontend/desktop tests; sixteen actual AstrBot runtime tests. PowerShell installer boundaries passed, including 12 desktop-readiness and eight strict relocation assertions on this host. Gitleaks still reports the same thirteen reviewed non-live findings; no scanner suppression was introduced. Final exact remote CI remains required after publication.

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

R1–R4 regression coverage remains intact. Settings preservation, reporting and confirmed-only cleanup have passing local and earlier exact-head remote evidence. The combined whole-program transaction passes local tests; its final exact-head remote gate, live no-key weekly dispatch and protection configuration remain pending. See [build reproducibility boundaries](../ops/build-reproducibility.md) and [license audit](../ops/license-audit.md): a verified source installation is not a claim that every dependency is source-rebuildable, byte-reproducible or cleared for a new combined distribution. Final branch deletion remains explicitly unapproved.
