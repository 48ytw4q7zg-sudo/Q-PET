# Reviewed whole-suite update transaction

## Change and rollback plan

The integrated update keeps PR #20's separate program generations and recovery journal, but replaces its immediate empty-body entry with the existing preview/confirmation protocol. A full update includes the Q-PET panel, Electron desktop and six vendored sources. The default stable source is the exact Q-PET main commit accepted by full-suite CI and independent maintenance evidence; publication of another ZIP is not a prerequisite. The release package verifier remains available for package consumers and does not grant installation authority by itself.

The program source commit is separate from the component source commit. Component-only updates retain `qpetProgramCommit` and `wholeSuiteProgram`. A later full update therefore rebuilds Q-PET even when the component source already matches the candidate. The preview binds the actual program owner and source commit, immutable source bytes and modes, active component generation, CI evidence, update scope and expiration. The worker consumes one matching plan once. Client-selected flags cannot override the scope at apply time.

The candidate is built with `-StageQPet -NoBind -NoStart` in its own directory. It cannot update shortcuts or the live user home during build. Before switching, managed processes stop gracefully and personal data is copied and hash-verified. A durable journal records both program and component generations. Recovery restores the old program and component pointer while retaining newer user records. The fixed desktop shortcut path remains valid.

An explicit `Q_PET_DATA_DIR` is validated before building and bound into the private preview and recovery journal. It must be an existing absolute directory, without links or an overlap with the suite installation. Data inside switchable program directories (`desktop`, its temporary switch directories, `program-generations`, or `builds`) is refused before building. Ordinary data nested inside the Q-PET home is covered once by the home snapshot; data outside it receives a separate stopped, hash-verified snapshot. This directory stays in place during update and rollback, including records created after activation. Its private path is not included in the public report.

After successful activation, the updater retains the newest three verified completed backups. It may remove an older backup child only when its inventory and bound completion receipt match and every byte has a verified copy in a retained backup or an inactive component generation. Live panel data alone is not evidence of redundancy because it can change after activation. Unique, modified, unrecognized and interrupted snapshots remain protected even when that exceeds three backups. Cleanup failure is reported without reversing a healthy update; program generations, source checkouts and user originals are never pruned by this policy.

No force push, branch deletion, repository setting change, release publication or upstream license change is part of this implementation. Rollback of the code change uses an ordinary reviewed revert. Installed-generation rollback uses the retained program and component state, not a source reset over user data.

## Required verification

- Whole-plan regression tests first reproduced the missing integration. They cover preview-only behavior, missing confirmation, failed post-switch health, real directory rollback, private-file retention, separate program provenance, changed program identity and missing CI evidence.
- The installer mode matrix exercises accepted component-only and full-program staging plans, and rejects seven incomplete/conflicting argument combinations before creating an installation directory.
- The existing Windows source-suite update step now starts a real Electron desktop. It checks renderer startup, the exact panel assembly process, backend executable paths, old desktop process termination, full program switching and rollback. Local Linux unit tests do not establish this Windows evidence.
- External-data regression tests cover stopped snapshots, unknown fields, path/link rejection before build, preview and recovery identity binding, and newer records surviving rollback. Retention tests cover the three-backup target, unique and modified snapshots, incomplete receipts, unexpected files, and cleanup failure after the verified commit point.
- Full Linux/Windows CI and the independent verification workflow must pass for the final combined commit before stable acceptance. A source snapshot without those proofs is refused.

## Known limits

The user must install a version containing the preview and whole-program protocols before the new button is available. Original accounts and credentials remain local; CI does not log into QQ or send user messages. Existing independent plugin data is retained, while incompatible or locally edited managed source blocks replacement. Retained program/component generations and protected unique backups are not automatically pruned.
