# Weekly upstream report archive

The weekly controller writes `docs/upstream-reports/YYYY-Www.md` into the immutable report snapshots referenced by `refs/notes/qpet-upstream-status`. This keeps the repository's branch list focused on `main` and prevents an automated report writer from directly modifying protected application source. Earlier weekly markdown files are retained in subsequent report trees, and every previous report commit remains in the notes history.

Each Actions run's job summary links to the exact report commit. If a focused source path or incomplete comparison may affect integration, a single issue for that ISO week links to the same immutable markdown. Runs in the same week update that issue without opening duplicates or reopening a closed issue. An unchanged source does not create an issue.

To read the archive locally:

```bash
git fetch origin refs/notes/qpet-upstream-status:refs/notes/qpet-upstream-status
git show refs/notes/qpet-upstream-status:docs/upstream-reports/2026-W49.md
git log refs/notes/qpet-upstream-status -- docs/upstream-reports/
```

The archive includes the installed version, changes on each upstream's default branch, diff counts and focused paths, affected Q-PET modules, rule-based risk, official evidence links, and concrete validation commands. Prerelease code is reported but is not automatically installed. Missing, divergent or truncated evidence is marked unknown rather than “no impact.”

The repository-side report needs no model API key. The application may separately summarize the same official evidence with the locally configured API; its summary cannot approve an update or lower a rule-based risk. Neither the source diff nor the report is executed as an instruction.
