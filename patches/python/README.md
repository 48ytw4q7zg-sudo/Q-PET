# Python dependency locks

These overlays preserve the upstream `vendor/` bytes. They complement PR #33's
LLBot locks and reuse `deploy/components.lock.json`'s toolchain; they do not
replace or regenerate any LLBot lock.

## Reviewed inputs and targets

| Scope | Interpreter | Runtime closure | Build backend |
| --- | --- | --- | --- |
| AstrBot 4.29.4 | CPython 3.12.16 | Windows x64 153 packages; Linux x64 150 packages | hatchling 1.33.0 |
| MaiBot 1.4.9 | CPython 3.13.18 | Windows x64 101 packages; Linux x64 95 packages | setuptools 84.2.1 |
| Local MaiBot Dashboard 1.10.9 | CPython 3.13.18 | No Python runtime dependencies | setuptools 84.2.1, wheel 0.48.0 |

Runtime locks include the complete resolver closure for one target platform,
with an exact version and SHA-256 hashes for every registry distribution.
MaiBot additionally includes the already fixed `maibot-plugin-sdk==2.23.0` and
the bundled OneBot adapter's `silk-python>=0.2.8` requirement. Its lock records
Dashboard 1.10.9, but the installer replaces that entry with the locally built
wheel and its SHA-256; it must not fall back to the registry Dashboard wheel.

`build-constraints.lock.txt` has eight exact packages: hatchling 1.33.0,
setuptools 84.2.1, wheel 0.48.0, packaging 26.4, pathspec 1.1.1, pluggy 1.7.0,
tomlkit 0.15.3, and trove-classifiers 2026.9.21.13. The same complete hashed
backend closure applies to all three wheel entry points and any runtime sdist
build. An unreviewed new backend must fail hash enforcement and trigger review.

`lock-inputs.json` binds the original manifests, AstrBot's build hook, MaiBot
Dashboard metadata, the bundled OneBot manifest, overlay inputs, target Python
patch versions, uv 0.13.10, and every overlay lock hash. Changing unrelated LLBot
metadata does not force a Python lock refresh. A changed Python input does.

## Install/build contract

Validate inputs before/after building and before recording success:

```powershell
python -B tools/suite/python_dependencies.py plan .
python -B tools/suite/python_dependencies.py verify . "$stagedSources"
uv --no-config --no-cache build --python 3.12.16 --wheel `
  --build-constraints patches/python/build-constraints.lock.txt `
  --require-hashes --require-build-hashes `
  --default-index https://pypi.org/simple --out-dir "$wheelDirectory" "$astrbotSource"
```

The production wrapper isolates package-manager environment overrides and
preserves their prior values. Copying these commands alone does not perform
that environment isolation; use `Build-QPetSources.ps1` for the production
workflow.

Materialize a full install requirement file using local core/Dashboard wheel
metadata and byte hashes, then use `uv pip install`, not `uv tool install`:

```powershell
python -B tools/suite/python_dependencies.py requirements . maibot "$installLock" `
  --platform windows --wheel "$maiWheel" --dashboard-wheel "$dashboardWheel"
uv --no-config --no-cache pip install --python "$environmentPython" `
  --require-hashes --require-build-hashes --no-deps --reinstall `
  --build-constraints patches/python/build-constraints.lock.txt `
  --default-index https://pypi.org/simple -r "$installLock"
& "$environmentPython" -I -B tools/suite/python_dependencies.py check-installed . maibot `
  --platform windows --wheel "$maiWheel" --dashboard-wheel "$dashboardWheel"
uv --no-config pip check --python "$environmentPython"
```

`uv 0.13.10 tool install --with-requirements` was observed to install a package
even when that file contained an intentionally wrong hash. It is therefore
unsuitable for this hash-enforced path. Do not add unsupported `--no-deps` or
`--require-hashes` flags to `uv tool install`.

The managed environment update uses `pip install`, not `pip sync`, so unknown
plugin distributions remain. Instance configuration/plugin data are outside
these generated program paths. `check-installed` checks versions of locked
distributions, allows extra packages, and requires exact Python patch versions.
It does not claim byte identity for installed `site-packages`. `pip check`
detects incompatible installed package metadata. Full interpreter file identity
is a separate check.

## Explicit upstream refresh

```powershell
python -B tools/suite/refresh_python_locks.py . --uv "$managedUv"
python -B tools/suite/python_dependencies.py matrix .
python -B -m unittest discover -s tools/suite/tests -p test_python_dependencies.py -v
python -B tools/suite/python_build_audit.py --uv "$managedUv" --install --output .runtime/python-audit/evidence.json
```

The refresh command requires the fixed uv version and regenerates both OS
closures. It retains compatible existing versions unless `--upgrade` is
explicitly provided. Backend upgrades require an explicit edit to
`build-requirements.in`. Review the generated lock/input changes, native build
and install results, both OS CI evidence, and upstream API/plugin compatibility
before accepting a new receipt. A new receipt alone is not a test pass.

## Evidence scope

`python_build_audit.py` copies real vendored Python source into two independent
staging trees, substitutes an explicitly labeled minimal frontend CI fixture,
and builds all three Python wheels twice with fixed backend hashes and
`SOURCE_DATE_EPOCH`. It records native exit codes, command/log hashes, source
fingerprints, dependency proofs, artifact hashes, repeat comparisons and actual
interpreter versions. `--install` adds hash-enforced local wheel installs and
version/closure checks, without starting AstrBot or MaiBot. Deliberately
incorrect backend/runtime hashes must fail native execution.

The fixture comparison proves only the declared Python packaging scope for the
observed platform. It does not prove identical production frontend bundles,
Windows/Linux cross-platform wheel equality, the full project, real QQ/model
accounts or a user's computer. The existing complete Windows source suite is
still the production-frontend and installation/lifecycle gate. Keep unexecuted,
failed, blocked or stale evidence separate from verified results.
