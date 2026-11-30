# Q-PET maintenance state

## Goal

One integrated source installation; weekly upstream evidence and optional model summaries; previewed safe updates preserving all personal settings; reviewed PRs and one protected main branch. Follow the user's six-round maximum; stop only for a concrete license conflict, final branch deletion confirmation, or an observed access blocker.

## Earlier integration — parallel PRs #18 and #19

- Preserved the complete #13/#15/#17/#18 merge history, personal-setting compatibility changes, license notices and detailed baseline audits.
- Kept #19's rules-first report, summary-only schema, bounded model input and durable 30-minute source retry. Added #18's optional v1-compatible rules result, read acknowledgements and fixed desktop bubble without interrupting chat/media.
- Added independent regressions for renamed sensitive paths, license directories, migrations, deleted build files, major releases and diverged history. Prior classifications remain readable. A direct-rule state from the parallel candidate migrates under the existing lease without repeating collection or billing.
- The legacy downgrade display cache is retained when it fits. If keeping both an old model result and a fresh rule result would exceed the old reader's 512 KiB limit, the obsolete display cache is evicted; the fresh report, settings, acknowledgement and attempt schedule remain readable. This overflow was reproduced before its fix.
- Kept #14's exact-head archive/confirmation cleanup with the policy enabled for manual plans. Automatic events have no write authority; the former policy-disable test now asserts that behavior.
- Validation: full CoreChecks **628 assertions**, Node frontend/desktop **62 tests**, branch cleanup **30 tests**, configuration **42 tests**, real configuration update preservation **5 tests**, and clean whitespace checks passed locally. The earlier v1 compatibility regression was observed failing before the integration fix.
- The actual HTTP harness could not start its Unix named-pipe client in this environment: `SocketException (13): Permission denied` before HTTP assertions. The production asset route and HTTP regression are included; Windows/Linux CI must complete that gate. No test or protection was weakened.
- Pending in the parent integration: recompute the resource checksum ledger; integrate the separately reviewed stable update preview and recovery UI; complete exact-head CI and repository publication. No branch was deleted and no LICENSE was changed.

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

## Round 3 — resumed exact-state audit and reconciliation

- Live main advanced from `64665a6` to `1198a8d` while the continuation was running; the isolated integration branch retains both histories. Seven open PRs and twelve branches were inventoried; all open review-thread queries were read. See [continuation audit and operation plan](../ops/continuation-2026-11-30.md).
- Exact-head native bridge review passed; its conflict resolution retains private settings protections. Original whole-suite PR #20 is blocked by preview/CI-proof bypass and a failing installer boundary gate; repair is underway, not declared complete.
- Round objectives (three): reconcile eight-source weekly evidence; complete confirmed whole-suite program/component transactions; bind stable updates to independently verified full CI. No branch deletion, license change or new offline distribution is authorized by this state file.
- Pre-repair combined checks: upstream 155 total (153 pass, two Windows skips); suite configuration/archive 51 pass; frontend/desktop 64 pass. Final exact combined CI remains required.

### Round 3 results

- Reconciled eight upstream source/documentation streams and preserved original within-week baselines, immutable report archives, scoped notices and no-model fallback. An independent review reproduced a generated escaped-link history failure; the round-trip regression now passes. Exact-main CI dispatch is a separate least-privileged job after bot merges.
- Whole-suite preview now covers Q-PET panel/Electron plus components and binds the exact program owner/source, candidate, CI evidence and confirmation. Separate program provenance prevents a component-only update from pretending the desktop was upgraded. The independent transaction review found no blocker; Windows process assertions still require remote execution.
- Added trusted-main full-suite attestation. A separate review found no authorization bypass and documented its strict workflow-maintenance boundary. It never creates, approves or merges its own PR.
- Combined local verification before final concurrent-head safeguards: CoreChecks **696 assertions**; upstream **203 tests, 201 passed and two Windows skips**; frontend/desktop **64 passed**. After the historical-link and dispatch repairs, focused weekly **22/22** and workflow **44/44** passed.
- The local actual-HTTP harness is still blocked before assertions by Unix named-pipe `SocketException (13): Permission denied`. This environment limitation is not a passed HTTP gate; unchanged real Windows/Linux CI remains mandatory.
- A final remote refresh discovered #22 `3fd3e9c` and #20 `99ac0e2`. Their useful additional data/publication protections are being reconciled while retaining the remote histories; neither old nor competing candidate is declared final.

## Round 4 — final publication and repository verification

Three objectives: publish the reviewed combined tree and complete exact-source Windows/Linux CI; verify the no-key weekly run and independent stable proof with strict main protection; prepare verified branch archives and the exact deletion-confirmation list.

Local candidate evidence: **760 CoreChecks assertions**, **234 upstream tests (232 passed, two Windows-only skips)**, **65 frontend/desktop tests**, and **13 real AstrBot 4.29.4 runtime tests**. New native response tests first reproduced default decoration/streaming failures, then passed with single-receipt buffering while preserving content checks and ordinary-event settings. The final data and weekly patches also passed independent reviews. The eight-source published report now also drives app unread notices and canonical archive links, including independent LLBot/MaiBot documentation risks without a model key. Full remote CI is still pending.

The integration retains the original and newly reconciled PR histories. The additional #24 candidate was reviewed and returned to draft because the requested whole-program completion and known report/data guards were not yet in that tree. Its useful native pipeline tests and source-build audit are retained. See the exact-head PR reconciliation record.

Strict byte-reproducible builds remain unproven: not all runtime patch identities and transitive dependencies are fully frozen, and NTQQ native resources still come from a verified official binary. This is documented in [build-reproducibility.md](../ops/build-reproducibility.md); a successful Windows install is not relabeled as full source reproducibility.

The parallel #24 run exposed two real integration failures before this publication: a body sent to the bodyless CC Switch list process raced its exit on Linux, and a simulated GitHub blob transport normalized Windows newline bytes. The production caller now sends input only for resolve; the byte-level fixture is corrected while immutable blob validation is unchanged. Both regressions failed before their fixes and passed afterwards.

Published PR #26 at `eed1be9` (tree `cb40d7b`); independent source review cleared that tree. Its diagnostic run `46472639967` passed both real MaiBot jobs and both OS checks, including the previously environment-blocked HTTP gates. Windows CoreChecks passed 763 assertions. Before merge, concurrent #24 head `efd2339` added a useful persistent source-redaction/build safeguard; its history and useful changes are now retained with installer dependency copying and strict integer issue-author identity. The redaction port passed 8 redaction, 6 source-build and 28 merge tests plus PowerShell installer boundaries, and an independent review. The float-author regression failed before its guard and passed afterwards. The stronger reviewed transaction, attestor, private-field and native-streaming implementations remain. A fresh full CI run is required for the resulting head.

Pending gates are recorded as pending. No default-branch force push, branch deletion, root-license change or new offline release has occurred. The integration operation and normal-revert recovery plan are recorded before remote writes in the continuation audit.

## Decisions

- Keep the existing `vendor/`, `deploy/components.lock.json`, `third_party/upstream-snapshots.json` and patch export/replay architecture; do not create duplicate competing lock files.
- Existing R1–R4 fixes remain in place and are revalidated; new fixes get focused regression tests.
- Keep original license files. Q-PET license and character redistribution authorization remain undeclared/uncertain; no new offline bundle or relicensing.
- No branch deletion before Q confirms the concrete exact-SHA plan. New fix branches will remain until that confirmation.
- Model text is untrusted optional summary, never update authorization or compatibility proof.

## Blockers / limitations

- .NET SDK 10.0.404 is available locally. The published candidate passed 760 local CoreChecks and 763 on Windows CI; real HTTP gates passed on both remote operating systems. The latest reconciled head still requires its own full five-job suite, including complete Windows source installation and installed program switching.
- Github App administration endpoint is unavailable; authenticated browser UI is available for settings.
- Actual user QQ login, paid API behavior and native Windows desktop interaction require the user's own account environment; CI uses controlled providers and real component processes.

## Acceptance tracking

R1–R4 regression coverage remains intact. New reporting and deletion guards pass locally; stable preview and whole-program transactions have passed independent review. Complete Windows source CI must pass for the final candidate; pending or OS-inapplicable skipped checks are not a complete Windows install success. Licensing and final branch deletion remain explicitly tracked limits.
