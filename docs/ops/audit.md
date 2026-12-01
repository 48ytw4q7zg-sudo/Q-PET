# Q-PET maintenance audit — 2026-11-30

> Historical audit. The 2026-12-01 continuation and newly reproduced desktop-notice/document-coverage defects are tracked in [acceptance-followup-2026-12-01.md](acceptance-followup-2026-12-01.md). Preserve this original baseline; do not read its pending status as the current outcome.

The installation snapshot below predates concurrent PR #29. Its cross-week notification review, recovered-risk regression and combined-source plan are recorded in [the 2026-12-01 audit](audit-2026-12-01.md), [change plan](change-plan.md) and the current [state checkpoint](../agent/STATE.md). Keep each historical inventory bound to its stated main and source head.

## 2026-12-01 follow-up: merged suite and installation instructions

This read-only snapshot was collected before the documentation/checksum repair. Baseline main: `de6b914578fd31c49605c0952c9271c7c89acbe1`; the only open PR was [#28](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/28), head `7b70bf9c87c861107cf941649335d2ab35e949a4`. Older sections below remain historical evidence, not a list of defects still present in this baseline.

- [PR #27](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/27) merged the whole-program updater, optional native AstrBot event bridge, eight-source weekly evidence and private-data preservation. Main's [five-job suite](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46494253694) and [independent attestation](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46500493252) succeeded. Both fixed verification contexts were successful for this exact main SHA.
- R1–R4 originated in [PR #10 review 6109207455](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455), and their fixes were re-reviewed in [PR #11 review 6110792920](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/11#pullrequestreview-6110792920). Current tests retain single-clock/restart reporting, exact-generation rollback, personal-file collision refusal and deleted-managed-file refusal. No duplicate four-fix PR series is needed.
- [Manual rules-only weekly run 46494517149](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46494517149) succeeded; report generation, publication and conditional notification passed without a model API request. Its check-only validation/merge skips are intentional. The repository cron remains Monday 03:17 UTC / 11:17 Asia/Singapore; local checks run when Q-PET is running and online.
- PR #28's [run 46543745689](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46543745689) failed resource verification for `README.md`, `INSTALL-WINDOWS.md`, `tools/Install-QPetSuite.ps1` and `tools/tests/suite-installer.tests.ps1`. Those files changed without regenerating `SHA256SUMS.txt`. Regenerate the ledger from the final tracked files; do not disable the check or accept the old run as evidence for a later head.
- `INSTALL-WINDOWS.md` still named removed report/update buttons and component-only rollback. `UPSTREAM-UPDATES.md` still recommended manual installation for Q-PET itself despite the merged whole-suite updater. Verify replacement wording against `panel/www/suite.mjs`, the installer and `docs/ops/whole-suite-update.md`; retain all legacy/external-data refusal boundaries.
- The authenticated Actions settings page was read on 2026-12-01: **Allow GitHub Actions to create and approve pull requests** was already checked; repository-default workflow token permissions were **read contents/packages**. No setting change was necessary. Main remained unprotected; the earlier protection save required GitHub Confirm access. This is an authentication gate, not permission to bypass it.
- All fourteen pre-existing non-main branch heads were main ancestors (zero unique commits), with matching `archive/2026-12-01/<branch>` tags. Closed-unmerged #19/#20/#21/#22/#26 are included through preserved ancestry. PR #28 alone had one unique commit; retain it until reviewed and verified. Branch deletion still needs Q's confirmation of a fresh exact-SHA plan after the final merge.
- Existing source/process and licence boundaries remain unchanged. The missing Q-PET root licence and material-specific redistribution rights are not resolved by this documentation repair; see [licence audit](license-audit.md) and [build boundaries](build-reproducibility.md). No combined offline distribution or relicensing is part of this follow-up.

Before merge, review the final diff, verify the resource ledger and installer regression checks, and require all five suite jobs plus independent proof for the final PR head. Preserve the existing commit; use an ordinary revert PR if this follow-up needs reversal. Do not delete branches, rewrite main, weaken gates or modify personal runtime directories.

## Scope and immutable baseline

Read-only audit completed before implementation. Repository: `48ytw4q7zg-sudo/Q-PET`.
Baseline main: `6cf5e1e96dd5264c06d3a00acc3847ec82e80ff9`.
Times in this document use Asia/Singapore unless a source explicitly uses UTC.
Attached session logs end on 2026-11-29 with PR #3 still open; live GitHub data supersedes that historical state.

## A1 — repository, PRs, CI and administration

- Default and only remote branch: `main`; ahead/behind against itself `0/0`. No other branch or unique branch commit exists at the audit baseline.
- PRs [#1–#12](https://github.com/48ytw4q7zg-sudo/Q-PET/pulls?q=is%3Apr+is%3Aclosed) are all merged. Open PRs: 0. Closed unmerged PRs: 0. No existing PR needs blind re-merging or closing.
- Latest main [suite run 46429241420](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241420): success. The suite includes Linux/Windows checks, both actual MaiBot runtimes and a complete Windows source installation, cooperation, update/rollback and relocation job.
- Latest manual [upstream run 46429837820](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429837820): success. Release package [46429241522](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46429241522): success.
- Four workflows: `suite.yml`, `upstream.yml`, `release-package.yml`, `cleanup-merged-branches.yml`. Upstream cron is `17 3 * * 1` UTC (Monday 11:17 Singapore).
- Published suite tags: `q-pet-suite-2026.11.30-fdfe4a4`, `q-pet-suite-2026.11.30-dfbc6cc`, `q-pet-suite-2026.11.30-9d62439`; older `q-pet-2026.11.29` retained. Latest verified package by publication time is [9d62439](https://github.com/48ytw4q7zg-sudo/Q-PET/releases/tag/q-pet-suite-2026.11.30-9d62439).
- Browser-observed Actions settings: **Allow GitHub Actions to create and approve pull requests is already checked**; default token permission is read contents/packages. No expansion to repository-wide default write permissions is needed.
- Branch REST inventory reports `main.protected=false`; rulesets API returns `[]`; Branches settings shows no classic protection. Add required CI after implementation validation; do not lower existing safeguards.
- Connected GitHub App can read/write repository content and PRs, but branch-protection API returns 403 administration unavailable. Local `gh` is unauthenticated. Settings operations use the authenticated GitHub UI, with no credential extraction.

## A2 — actual four review findings

Source: [PR #10 review 6109207455](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455). PR #10 and #11 currently have no inline review threads. An automated Codex review failed because of its review quota; that is not a successful independent review.

| ID | Trigger / severity | Location and repair already on main | Verification |
| --- | --- | --- | --- |
| R1 | Clock advances between attempt and due-time reads; restart discards a valid report / high | `panel/UpstreamReview.cs`: one timestamp per attempt and bounded legacy migration | `panel/tests/CoreChecks/UpstreamReviewChecks.cs`: moving-clock persistence, restart, legacy skew and cooldown |
| R2 | Activation wrapper follows old shared pointer and launches old components; port-only health falsely passes / high | `tools/upstream/local_update.py` and lifecycle wrappers: exact generation start and process provenance | `test_local_update.py`, real Windows `smoke_local_update.py`: selected generation, health, activation and rollback |
| R3 | A new managed plugin path collides with a private file / high | `preserve_personal` rejects collision before switching; old data remains | `test_local_update.py`: managed/new private-file collision cases |
| R4 | User deletes a managed LLBot/plugin file and updater silently restores it / high | Managed inventory treats deletion as a local modification and blocks switch | `test_deleted_managed_plugin_source_blocks_instead_of_silently_restoring_it`; `test_deleted_managed_llbot_file_blocks_switch_and_keeps_personal_deletion` |

These four repairs were integrated by PR #11, with report-publication fixes in PR #12. Reproduce their existing regression tests rather than manufacturing four duplicate PRs.

## A3 — gaps found against the new acceptance specification

1. **Rule-only report missing:** `UpstreamReview.TryStart` stops when model unavailable; model timeout/invalid JSON leaves only a failed attempt and old report. Model risk/impact currently influences the compatibility conclusion. Implement bounded deterministic evidence/risk, model-summary-only enrichment and failure fallback.
2. **Update preview/stable channel missing:** current local update directly discovers fresh upstream stable releases and builds them. It has no separate default channel selecting a Q-PET CI-verified commit, or files/risk preview before execution. Existing generation backup, actual runtime tests and journal rollback must be preserved.
3. **Unknown configuration extension handling:** strict validation rejects unknown fields and rolls back. This protects bytes but does not satisfy successful additive migration preserving unknown fields. Preserve extensions without using them as operational settings or exposing secrets.
4. **Branch cleanup conflicts with current instruction:** current workflow automatically deletes merged branches, with no per-branch archive tag or explicit confirmation plan. Change defaults to plan-only and require a reviewed exact-SHA plan for deletion.
5. **Weekly archive/notification gap:** current machine report is stored at `refs/notes/qpet-upstream-status`; requested `docs/upstream-reports/YYYY-Www.md` and impact-only issue publication need to be added without discarding notes history.
6. **No root LICENSE:** Q-PET's own license is undeclared. Do not invent or replace it. Record component notices and the unresolved asset rights separately.
7. **Reproducibility boundary:** direct source commits and artifact hashes are pinned, but Node/.NET patch versions and all transitive dependency bytes are not globally frozen. Existing docs correctly avoid claiming a fully offline, byte-identical build.

Initial local update verification: 35 tests run, 33 pass, 2 Windows-only cases skipped on Linux. Remote Windows evidence remains separately identified.

## A4 — personal data boundaries

| Data | Storage / protection |
| --- | --- |
| Unified API, QQ, ports, cooperation/persona settings | Active suite `config/suite.json`; credentials are never returned by public status APIs; copied/validated before activation |
| Q-PET settings, CC Switch imports, memory/decay, usage, speech preferences and desktop state | Stable `Q_PET_HOME`; suite default `.runtime/qpet`, standalone default `%LOCALAPPDATA%/Q-PET`; updater keeps this home stable |
| Windows OneBot credential | Windows credential store scoped to data directory; not committed |
| LLBot identity, QQ login and plugin state | Active suite LLBot data/instances; managed-file inventory separates private files and stops on collisions |
| AstrBot/MaiBot memory, SQLite DBs, attachments and plugins | Active suite component data; services stopped before copying; new/old generations retained separately |
| Live2D/user resources | User data/import locations; proprietary Core supplied by user; source asset rights remain as stated in `CREDITS.md` |
| Updater reports, backups and journals | Anchor `state/` and `updates/<job>/`; private local runtime content, excluded from repository and release packaging |

`.gitignore` includes `.runtime/`, `suite/`, `suite-runtime/`, `deploy/local/`, `deploy/suite.json`, `.env`/local variants, logs and local test outputs. No access to the user's actual Windows settings was claimed; this is a source-path and preservation-contract audit.

## A5 — license matrix and integration decision

| Component | Locked version / SHA | Declared license | Distribution boundary |
| --- | --- | --- | --- |
| Q-PET original code | audit baseline above | Undeclared / pending owner decision | Do not add or change LICENSE automatically |
| LLBot core | 9.0.8 / `42edd25a4cd06efcc2f51af020be81f038ea4ece` | GPL-2.0 | Keep source, notices and component identity; Desktop launcher is separately NOASSERTION |
| NTQQ | 1.0.6 / `ac7b1d6f12028f99a850c202c60adeded76d9a5d` | GPL-2.0 source | `native/production` excluded; official artifact download at install |
| OneBot11 | 1.0.4 / `e2b5d593071ab93a6e0a9494306f63b1ace5202d` | GPL-2.0 | Preserve original notices/source |
| AstrBot | 4.29.4 / `61335414433db721b3f7ecc93f90deafe0a59d78` | AGPL-3.0-or-later | Preserve license/source and applicable network-source obligations |
| MaiBot | 1.4.9 / `8bcdd666dc6e490b41cadf0dd31532882bdea623` | GPL-3.0 | Preserve original notices/source |
| MaiBot OneBot | 1.3.3 / `bc3e98d1bae330d8e6ef633ad4bf14b3d727b883` | Manifest GPL-v3.0-or-later | Preserve manifest and GPL text; no standalone upstream LICENSE in snapshot |

Authoritative pinned license links and original copies: [`third_party/UPSTREAMS.md`](../../third_party/UPSTREAMS.md), [`deploy/components.lock.json`](../../deploy/components.lock.json), [`CREDITS.md`](../../CREDITS.md). No definite conflict with an existing Q-PET license can be established because none is declared. Continue repairs to the established independent-process integration without copying code across component license boundaries. This is not a blanket redistribution clearance: QQ, Desktop launcher, NTQQ native files, Cubism Core and character art have separate/uncertain rights. Do not create a new combined offline binary distribution or relicense those assets.

## Planned irreversible/administrative operations and rollback

- Create small fix PRs, independently review and merge only exact heads whose complete required CI is green. Rollback: a normal revert PR of the relevant merge; never force-push main.
- Add main protection after observed check names exist: require full suite gates or an equivalent complete-suite gate, no deletion or force push. Preserve a settings description here so a future authorized adjustment is reviewable.
- Actions create/approve setting is already enabled; no change required. Workflows must not submit their own approving review.
- Branch deletion: **none authorized by this audit**. First persist `archive/<date>/<branch>` tags and a proposed exact-SHA deletion plan, present it to Q, then execute only the confirmed plan. Never delete release tags or rename main.

## Current-source credential verification

After the vendor default cleanup, a bounded scan of the current tracked working tree enumerated 6,699 paths: 6,030 UTF-8 text files (62,064,338 bytes) were inspected and 669 binary assets were outside the text scan. There were no read errors. Rules covered private-key markers, common service tokens, JWTs, authenticated URLs and hard-coded secret/key/password fields. Each of nine high-shape hits was checked against its actual use; a test path alone was not treated as an exemption. One input-rejection literal was replaced with an explicitly synthetic fixture while preserving the rejection assertion. No unresolved non-fixture candidate remained.

This verification did not inspect Git history or binary internals, read private user directories or environment credentials, or submit candidate values for online validation. The report contains no credential values. Removing an inherited value from current source does not revoke it or erase historical copies.


## Complementary audit retained from PR #13

The concurrent audit at the same baseline contributes the detailed [personal-data inventory](data-storage-audit.md), [license matrix](license-audit.md), [weekly/controller audit](weekly-and-policy-audit.md), and [operation/rollback plan](change-plan.md). Its exact commit `cc518eca9f33a216ab5f3133681769a701ab4ecd` is retained as a merge parent. These documents describe the original baseline; current repairs and CI evidence are tracked in [STATE](../agent/STATE.md).

Its policy-only cleanup pause is superseded by the stricter #14 automatic-read-only / manual-plan / archive / confirmation protocol. The original real-policy regression is retained with assertions that neither remote refs nor API writes can occur on an automatic event. No archive is treated as deletion consent.
