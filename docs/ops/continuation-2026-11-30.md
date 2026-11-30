# Completion audit and operation plan

This continues the 2026-11-30 audit. Live inventory was refreshed after midnight on 2026-12-01 in Asia/Singapore. The initial main was `64665a63c0cf7e4c16f29c1d72caf26714a064a2`; a concurrent, already-authorized merge of #18 advanced it to `1198a8dc1ab4092e06f3324ebcc3d69d6bb47ba0`. Both histories are retained in the isolated integration branch. Existing shared checkouts and their uncommitted work were not overwritten.

## Repository and settings evidence

- GitHub connector metadata identifies the public repository `48ytw4q7zg-sudo/Q-PET`, default branch `main`, with administrator access for the owner. The connector itself does not expose the administration write API; local `gh` is unauthenticated.
- The authenticated Settings > Actions > General page was inspected directly: **Allow GitHub Actions to create and approve pull requests is checked**. Default workflow permissions remain read-only contents/packages. No permission increase was necessary.
- Settings > Branches displays no protection rule; the rulesets API returned an empty list. Add protection only against actual complete-suite checks, retaining no-force-push and no-deletion safeguards. Do not change the default branch name.
- Live inventory: 12 branches, including main; seven open PRs (#14, #16, #19–#23); no closed-unmerged PR in #1–#23. No release tag is a cleanup candidate.
- Existing release tags remain `q-pet-2026.11.29`, `q-pet-suite-2026.11.30-fdfe4a4`, `q-pet-suite-2026.11.30-dfbc6cc`, and `q-pet-suite-2026.11.30-9d62439`. Publication order is not a compatibility or quality ranking.

## PR decisions before changes

| PR / exact head | Review finding | Integration decision |
| --- | --- | --- |
| [#14](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/14) `57e399c0effea98d8da2aaf6d2942dc98d416987` | Real Git leases, exact plan hash, immutable archive tags and automatic read-only execution are valuable. | Retain the implementation and history; retain both automatic-event policy regressions from parallel work. |
| [#16](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/16) `d5f15e343229882463838f2c51688886d5c2c753` | Finalizing a tested upstream merge must not implicitly delete its branch. | Retain the no-cleanup finalizer and awaiting-confirmation state. |
| [#19](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/19) `04176c69bc44ccf276a1a53a01f4e23372171023` | Reconciles rule-only reports, compatible persistence, private settings and notices. | Preserve these safeguards and history together with newer preview and native-event code. |
| [#20](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/20) `8612757374436d3b06eee129140cb494b4b5b668` | Whole-suite endpoint bypasses preview; release metadata alone does not prove CI; installer boundary assertions fail; desktop-running switch coverage is missing. | Requires repair before merge. Reuse its program-generation transaction within the newer confirmed-plan protocol; no direct empty-body upgrade bypass. |
| [#21](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/21) `f8b2f0a31032f7063493ea19d857a3b4ef4c89b3` | Independent review found scoped native event dispatch, real AstrBot types, scope checks and reply deduplication sound. | Retain code and history while preserving #15/#17 unknown-field/schema and API-write safeguards. |
| [#22](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/22) `0c021a40d5febe03d0dd738cd4d948bc3441f3db` | Independent notifier, immutable report commit on publication failure and same-week baseline retention are stronger than #23. | Preserve orchestration and its regressions. |
| [#23](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/23) `5e42a239924d1630599418c93f6d4da1755f74e6` | Adds Singapore weeks, independent documentation sources and verified history, but can erase same-week docs impact, repeat old preview notices and reintroduce finalizer deletion. | Reconcile collector improvements with #22's protections; retain one producer, not competing reporting paths. |

All seven PR review-thread queries returned empty lists at audit time. A failed quota-limited automated review is not successful code-review evidence. Final combined code must be reviewed and tested independently of these original-head results.

## Four original risks

The [original PR #10 review](https://github.com/48ytw4q7zg-sudo/Q-PET/pull/10#pullrequestreview-6109207455) was read directly. R1 is moving-clock report persistence; R2 is launching the wrong generation during activation/rollback; R3 is new managed files overwriting private files; R4 is silently restoring intentionally deleted managed source. Their existing #11/#12 fixes remain; the exact regression locations are in [audit.md](audit.md). Do not manufacture duplicate repairs or remove their tests.

## Personal-data and licensing decisions

Keep one stable Q-PET data home, private component stores, credential references, unknown same-schema fields and user-provided assets. Program-generation switches must not restore stale user databases over later data. Component-only updates must not claim that the Q-PET program itself has advanced.

The existing [data inventory](data-storage-audit.md), [license matrix](license-audit.md) and [third-party notices](../../THIRD_PARTY_NOTICES.md) remain authoritative. This work repairs the established independent-process and protocol integration. It does not mix GPL-2.0-only code into a v3-licensed single program or invent a root LICENSE. Undeclared Q-PET/bridge licensing and third-party character/native redistribution rights remain unresolved; no new offline redistribution permission is inferred.

## Authorized operations and rollback, recorded before execution

1. Prepare and review a single integration tree retaining all useful remote PR parent histories. Publish a dedicated PR through the GitHub connector; compare its tree SHA with the locally reviewed tree. No default-branch force push.
2. Complete whole-suite plan/apply and weekly-report repairs with failing regressions first. Run full Windows/Linux suite CI on the exact final candidate, including real source installation, native component runtime, program/component switch, settings preservation and failure rollback.
3. Merge only after exact-head CI succeeds and independent review has no blocker. Roll back code with a normal revert PR under the same checks, never by resetting main.
4. Enable main protection requiring complete-suite CI and equivalent independent validation, plus resolved conversations; do not permit force push or branch deletion, and do not bypass a failed gate.
5. Dispatch a no-model-key weekly check and verify the immutable Markdown report and notification behavior. Model summaries cannot choose risk, update source, commands, permissions or compatibility success.
6. Refresh every branch SHA and ahead/behind/patch-equivalence evidence. Archive only branches whose valuable content and commit history are preserved in main. Read back every archive tag, write the exact branch/SHA/tag plan, then ask Q to approve deletion. **Do not execute deletion before that final confirmation.** Recreate a deleted branch from its archived SHA if a later authorized recovery is needed. Release tags are never removed.

## Evidence collected in this continuation

- Combined pre-repair baseline: `python -B -m unittest discover -s tools/upstream/tests` — 155 tests, 153 passed, two Windows-specific cases skipped on Linux.
- Combined pre-repair configuration/archive tests: `python -B -m unittest discover -s tools/suite/tests -p 'test_*.py'` — 51 passed.
- Combined frontend/desktop regressions: five Node suites — 64 passed.
- Original #21 native bridge: 38 configuration tests, 24 UI tests and seven actual pinned AstrBot 4.29.4 runtime tests passed independently. [Exact-head CI](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46450544824) completed all five jobs successfully.
- Original #20 upstream tests: 119 total, 117 passed and two platform skips. [Original CI](https://github.com/48ytw4q7zg-sudo/Q-PET/actions/runs/46450400716) has two failed installer boundary jobs; it is not a mergeable green candidate.
- Initial current-tree secret-pattern inspection read 6,014 text files. All nine matches are explicit synthetic/redaction test inputs; values were not printed. Bundled provider defaults and recorded webhook credentials have specific fail-closed regressions. This is a current-tree check, not an assertion that all Git history or users' private machines contain no secrets.

Final acceptance results belong in STATE.md and the final exact-head PR review; these baseline results cannot substitute for testing the repaired combined tree.

## Concurrent PR updates and reconciliation

A final remote refresh found #22 at `3fd3e9c4667f6fa398fadf74ee2caae46916bbf9`
and #20 at `99ac0e28657bfbe5c7c06168319619e3f1679a99`. Main remained
`1198a8dc1ab4092e06f3324ebcc3d69d6bb47ba0`. These heads are reviewed additions
to the inventory, not permission to overwrite another contributor's work.

The #22 merge contributes useful publication-error handling, a paused-notifier
guard, and a small provider-message framing allowance. Its other report changes
are superseded by the more complete identity, same-week baseline, escaped-link
history, bot-authenticity, no-deletion and exact-main dispatch protections in this
integration. Retain that remote parent history with the reconciled tree.

The new #20 merge proposes a competing program resolver and preview protocol.
Retain one reviewed program/component transaction and its independent stable
proof rather than installing both protocols. Preserve the useful external
`Q_PET_DATA_DIR` backup/validation and conservative backup-retention protections
within that transaction. Keep current-data rollback, the fixed shortcut path,
and the real Electron/assembly/process smoke checks. The alternate architecture
is intentionally superseded; its remote commit remains in the integration
ancestry and eventual exact-SHA archive plan.

The privileged attestation policy and whole-suite transaction were separately
reviewed by agents who did not author the respective changes. No concrete
source-authorization or transaction blocker remained in those reviews. The
strict workflow-maintenance boundary is documented in
[independent-suite-proof.md](independent-suite-proof.md); it is not an implicit
exception to branch protection.

The standard scanner's 13 redacted findings were independently adjudicated as
test inputs, documentation examples, identifiers or a public invitation link.
See [security-scan.md](security-scan.md) for the exact scope and dispositions;
the raw scanner did not report zero candidates.
