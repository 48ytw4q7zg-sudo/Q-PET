# Source-build evidence and reproducibility boundaries

Reviewed 2026-12-01 (Asia/Singapore). This records the actual implementation; it does not change upstream licenses, toolchain selection or existing release artifacts.

## What the current suite proves

The six business-source snapshots have exact commits in [components.lock.json](../../deploy/components.lock.json) and [upstream-snapshots.json](../../third_party/upstream-snapshots.json). The installer builds those managed sources, keeps local integration patches, verifies downloaded artifact hashes and exercises actual installed component processes. Complete-suite CI also tests the OneBot/cooperation contracts, personal-data preservation, update rollback and relocation. A source-tree identity and an artifact hash identify what was used or produced; neither alone proves that a second clean build will produce identical bytes.

| Input | Current boundary |
| --- | --- |
| LLBot, NTQQ, OneBot11, AstrBot, MaiBot and MaiBot adapter sources | Exact upstream commits and recorded local patches. |
| MinGit, FFmpeg, uv, Yarn, pnpm and Bun | Fixed versions/download identities in the existing locks and build scripts. |
| Electron | Exact package version and npm lock; still an official prebuilt runtime. |
| Node and .NET SDK | Installer chooses a current patch within the selected major line from official metadata; the repository does not freeze the entire patch/build identity. |
| Python | Minor lines are selected; the pinned uv release's embedded download catalog indirectly constrains clean resolution. Interpreter overrides and existing local interpreters remain additional inputs. |
| Python packages and build backends | Not all transitive packages/build backends have a complete hash lock. A source commit does not freeze these independently published bytes. |
| LLBot dependency installation | Existing `yarn install --no-immutable` and WebUI `npm install` without a complete frozen WebUI lock permit resolution differences. |
| NTQQ native production resources | Excluded from the public source snapshot and restored from a hash-locked official archive. They are not rebuilt from public source by Q-PET. |

Implementation references: [source build module](../../tools/suite/QPetSourceBuild.psm1), [source build helper](../../tools/suite/source_build.py), [source inventory](../../third_party/UPSTREAMS.md), [LLBot package](../../vendor/llbot-core/package.json), [license audit](license-audit.md).

## Acceptance still open

The stricter requirement “fully fixed toolchain, all transitive bytes and reproducible output” is not complete. Closing it requires a reviewed lock for the Windows runtime patch/build identities, every Python/build dependency and the WebUI dependency graph, plus two clean builds whose declared output manifests can actually be compared. It cannot be closed by renaming the build ID, pinning one backend or reporting a successful smoke test.

The request to merge all runtime content into a single newly distributed work also has unresolved licensing and closed/native-source boundaries. Existing independent-process integration is retained. No new root license or blanket redistribution permission is asserted, and this maintenance change does not publish a new offline combined bundle.
