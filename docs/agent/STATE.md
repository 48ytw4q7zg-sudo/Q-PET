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

## Decisions

- Keep the existing `vendor/`, `deploy/components.lock.json`, `third_party/upstream-snapshots.json` and patch export/replay architecture; do not create duplicate competing lock files.
- Existing R1–R4 fixes remain in place and are revalidated; new fixes get focused regression tests.
- Keep original license files. Q-PET license and character redistribution authorization remain undeclared/uncertain; no new offline bundle or relicensing.
- No branch deletion before Q confirms the concrete exact-SHA plan. New fix branches will remain until that confirmation.
- Model text is untrusted optional summary, never update authorization or compatibility proof.

## Blockers / limitations

- .NET SDK 10.0.404 is now available locally. CoreChecks passed 555 assertions for the rules-report branch. Windows lifecycle/source installation remains a real GitHub Actions gate.
- Github App administration endpoint is unavailable; authenticated browser UI is available for settings.
- Actual user QQ login, paid API behavior and native Windows desktop interaction require the user's own account environment; CI uses controlled providers and real component processes.

## Acceptance tracking

R1–R4 regression coverage remains intact. New report and deletion tests pass locally; stable preview and real settings preservation remain in review. Complete Windows source CI must pass for each final candidate; pending or OS-inapplicable skipped checks are not a complete Windows install success. Licensing and final branch deletion remain explicitly tracked limits.
