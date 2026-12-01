"""Offline CycloneDX 1.6 inventory from Q-PET's committed build inputs.

This is a pre-build inventory, not a scan of a user's installed environment.
No package manager, upstream code, network request, or plugin directory is run.
Unknown licenses and relationships remain explicit coverage gaps.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote
import xml.etree.ElementTree as ET

import llbot_dependencies
import python_dependencies
import source_build

SCHEMA = "https://cyclonedx.org/schema/bom-1.6.schema.json"
FORMAT_VERSION = "1"
REPOSITORY_URL = "https://github.com/48ytw4q7zg-sudo/Q-PET"
NPM_LOCKS = {
    "llbot-webui": ("patches/llbot/dependencies/webui.package-lock.json", "llbot"),
    "llbot-ntqq": ("vendor/llbot-ntqq/package-lock.json", "ntqq"),
    "llbot-onebot11": ("vendor/llbot-onebot11/package-lock.json", "onebot11"),
    "desktop": ("desktop/package-lock.json", None),
}
PNPM_LOCKS = {
    "astrbot-dashboard": ("vendor/astrbot/dashboard/pnpm-lock.yaml", "astrbot"),
}


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path.name}")
    return value


def properties(values: dict) -> list[dict]:
    return [{"name": name, "value": value if isinstance(value, str) else canonical_json(value).decode()}
            for name, value in sorted(values.items()) if value is not None]


def property_map(component: dict) -> dict:
    return {item["name"]: item["value"] for item in component.get("properties", [])}


def purl(ecosystem: str, name: str, version: str) -> str:
    return f"pkg:{ecosystem}/{quote(name, safe='/')}@{quote(version, safe='')}"


def archive_hashes(artifact: dict) -> list[dict]:
    result = []
    for key, algorithm, length in (("sha256", "SHA-256", 64), ("sha512", "SHA-512", 128)):
        if key in artifact:
            if not re.fullmatch(r"[0-9a-f]{" + str(length) + r"}", artifact[key]):
                raise ValueError("Invalid recorded archive hash")
            result.append({"alg": algorithm, "content": artifact[key]})
    return result


def integrity_hashes(integrity: str) -> list[dict]:
    result = []
    algorithms = {"sha256": ("SHA-256", 32), "sha384": ("SHA-384", 48), "sha512": ("SHA-512", 64),
                  "sha1": ("SHA-1", 20)}
    for token in integrity.split():
        algorithm, separator, encoded = token.partition("-")
        if not separator or algorithm not in algorithms:
            raise ValueError("Unsupported locked package integrity algorithm")
        try:
            payload = base64.b64decode(encoded, validate=True)
        except ValueError as error:
            raise ValueError("Invalid locked package integrity") from error
        label, length = algorithms[algorithm]
        if len(payload) != length:
            raise ValueError("Invalid locked package integrity length")
        result.append({"alg": label, "content": payload.hex()})
    return result


def yaml_scalar(value: str) -> str:
    """Read a string in generated lockfile YAML; never interpret tags or aliases."""
    value = value.strip()
    if value.startswith('"'):
        decoded = json.loads(value)
        if not isinstance(decoded, str):
            raise ValueError("Expected a quoted lock string")
        return decoded
    if value.startswith("'"):
        if not value.endswith("'"):
            raise ValueError("Unterminated lockfile string")
        return value[1:-1].replace("''", "'")
    if value.startswith(("!", "&", "*", "|", ">")):
        raise ValueError("Unsupported executable/indirect or multiline lockfile scalar")
    return value


def jsonc_object(payload: bytes) -> dict:
    """Bun's text lock is JSON with comments/trailing commas, never executable JS."""
    text, output = payload.decode("utf-8-sig"), []
    position, quoted, escaped = 0, False, False
    while position < len(text):
        character = text[position]
        if quoted:
            output.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
            output.append(character)
        elif text.startswith("//", position):
            end = text.find("\n", position)
            position = len(text) if end < 0 else end
            output.append("\n")
            continue
        elif text.startswith("/*", position):
            end = text.find("*/", position + 2)
            if end < 0:
                raise ValueError("Unterminated Bun lock comment")
            position = end + 2
            output.append(" ")
            continue
        else:
            output.append(character)
        position += 1
    clean, result = "".join(output), []
    quoted = escaped = False
    for position, character in enumerate(clean):
        if not quoted and character == "," and clean[position + 1:].lstrip().startswith(("}", "]")):
            continue
        result.append(character)
        if escaped:
            escaped = False
        elif quoted and character == "\\":
            escaped = True
        elif character == '"':
            quoted = not quoted
    value = json.loads("".join(result), object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError("Bun lock must be an object")
    return value


def locator_name(locator: str) -> str:
    position = locator.find("@", 1 if locator.startswith("@") else 0)
    if position < 1:
        raise ValueError("Invalid package locator")
    return locator[:position]


def yaml_pair(line: str) -> tuple[str, str]:
    # Only a colon followed by whitespace/end, outside quotes, is a key separator.
    quoted = None
    escaped = False
    for position, character in enumerate(line):
        if escaped:
            escaped = False
            continue
        if quoted == '"' and character == "\\":
            escaped = True
        elif quoted and character == quoted:
            quoted = None
        elif not quoted and character in "\"'":
            quoted = character
        elif not quoted and character == ":" and (position + 1 == len(line) or line[position + 1].isspace()):
            return yaml_scalar(line[:position]), line[position + 1:].strip()
    raise ValueError("Unsupported generated lockfile mapping")


def yaml_records(text: str, indent: int) -> dict[str, list[str]]:
    """Keep record bodies opaque, reading only exact generated mapping levels."""
    records: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        leading = len(line) - len(line.lstrip(" "))
        if "\t" in line[:leading + 1]:
            raise ValueError("Tabs in generated lockfile indentation")
        if leading < indent:
            current = None
        elif leading == indent:
            key, value = yaml_pair(line.strip())
            if key in records:
                raise ValueError(f"Duplicate lockfile mapping: {key}")
            records[key] = [] if value in {"", "{}"} else [" " * (indent + 2) + "__scalar: " + value]
            current = key
        elif current is not None:
            records[current].append(line)
    return records


def scalar_fields(lines: list[str], indent: int) -> dict[str, str]:
    result = {}
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip(" ")) == indent:
            key, value = yaml_pair(line.strip())
            if key in result:
                raise ValueError(f"Duplicate lockfile field: {key}")
            result[key] = yaml_scalar(value) if value else ""
    return result


def child_map(lines: list[str], key: str, indent: int) -> dict[str, str]:
    children = yaml_records("\n".join(lines), indent).get(key, [])
    return scalar_fields(children, indent + 2)


class Inventory:
    def __init__(self, repo: Path, commit: str, version: str, index: dict):
        self.repo, self.commit, self.version, self.index = repo, commit, version, index
        self.components: dict[str, dict] = {}
        self.edges: dict[str, set[str]] = {}
        self.gaps: list[dict] = []
        self.inputs: dict[str, str] = {}
        self.root = f"qpet:release:{commit}:{quote(version, safe='')}"
        self.lock = self.json("deploy/components.lock.json")
        self.plan = source_build.plan(repo)  # Reuse all reviewed receipt/redaction gates.

    def read(self, path: str) -> bytes:
        payload = (self.repo / path).read_bytes()
        self.inputs[path] = sha256(payload)
        return payload

    def json(self, path: str) -> dict:
        value = json.loads(self.read(path).decode("utf-8-sig"), object_pairs_hook=unique_object)
        if not isinstance(value, dict):
            raise ValueError(f"Expected an object: {path}")
        return value

    def gap(self, code: str, scope: str, detail: str) -> None:
        value = {"code": code, "scope": scope, "detail": detail}
        if value not in self.gaps:
            self.gaps.append(value)

    def add(self, ref: str, name: str, version: str, *, kind="library", paths=(), props=None,
            license=None, ecosystem=None, hashes=None, references=None, optional=False) -> str:
        if ref in self.components:
            raise ValueError(f"Duplicate SBOM component identity: {ref}")
        declared = license if isinstance(license, str) and license not in {"", "NOASSERTION", "NONE"} else None
        attributes = {"qpet:license:status": "declared-not-legally-reviewed" if declared else "unknown", **(props or {})}
        value = {"bom-ref": ref, "type": kind, "name": name, "version": str(version),
                 "scope": "optional" if optional else "required", "properties": properties(attributes)}
        if declared:
            # Preserve the source declaration exactly; do not infer an SPDX id.
            value["licenses"] = [{"license": {"name": declared}}]
        if ecosystem:
            value["purl"] = purl(ecosystem, name, str(version))
        if hashes:
            value["hashes"] = hashes
        if references:
            value["externalReferences"] = references
        if paths:
            value["evidence"] = {"occurrences": [{"location": path} for path in sorted(set(paths))]}
        self.components[ref] = value
        return ref

    def link(self, parent: str, *children: str) -> None:
        self.edges.setdefault(parent, set()).update(children)

    def declared_requirements(self, entry: dict) -> dict:
        return {key: entry[key] for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
                if entry.get(key)}

    def vendored(self) -> None:
        snapshots = self.json("third_party/upstream-snapshots.json")["components"]
        for key, actual in self.plan["sources"].items():
            entry, snapshot = self.lock["components"][key], snapshots[key]
            if (snapshot["directory"] != actual["directory"] or snapshot["sourceCommit"] != entry["sourceCommit"]
                    or snapshot["version"] != entry["version"]):
                raise ValueError(f"Upstream source metadata is stale: {key}")
            license = entry.get("license", {})
            declared = license.get("sourceSpdx", license.get("spdx"))
            refs = [{"type": "vcs", "url": entry["repository"] + "/tree/" + entry["sourceCommit"]}]
            if snapshot.get("sourceArchiveSha256"):
                refs.append({"type": "distribution", "url": snapshot["sourceArchiveUrl"],
                             "hashes": archive_hashes({"sha256": snapshot["sourceArchiveSha256"]}),
                             "comment": "Recorded upstream archive; vendored source has separately identified local changes."})
            self.add(f"qpet:source:{key}", key, actual["version"], kind="application", paths=[actual["directory"]],
                     license=declared, references=refs, props={
                         "qpet:component:kind": "vendored-source", "qpet:source:commit": actual["upstreamCommit"],
                         "qpet:source:fingerprintSha256": actual["sha256"], "qpet:source:fileCount": actual["files"],
                         "qpet:source:fingerprintAlgorithm": "source_build.fingerprint(relative-path,NUL,SHA256-file-bytes)",
                         "qpet:source:recordedUpstreamGitTree": snapshot.get("upstreamGitTree"),
                         "qpet:source:recordedLocalChanges": snapshot.get("localChanges", []),
                         "qpet:source:excludedPaths": snapshot.get("excludedPaths", []),
                         "qpet:license:evidence": license.get("sourceUrl", ""),
                     })
            self.link(self.root, f"qpet:source:{key}")

    def toolchains(self) -> None:
        entries = {**self.lock["dependencies"], **self.lock["bootstrap"]}
        for name, entry in sorted(entries.items()):
            if name in {"python", "maiPluginSdk"}:
                continue
            artifact = entry.get("artifact", {})
            hashes = archive_hashes(artifact)
            if not hashes:
                self.gap("toolchain-archive-hash-missing", name, "No archive digest in the committed component lock.")
            self.add(f"qpet:tool:{name}", name, entry["version"], kind="application",
                     paths=["deploy/components.lock.json"], license=entry.get("license", {}).get("spdx"), hashes=hashes,
                     references=[{"type": "distribution", "url": artifact["url"]}] if artifact.get("url") else [],
                     props={"qpet:component:kind": "toolchain", "qpet:platform": "windows-x64",
                            "qpet:scope": "build/bootstrap", "qpet:hash:meaning": "locked download archive",
                            "qpet:artifact:filename": artifact.get("filename")})
            self.link(self.root, f"qpet:tool:{name}")
        self.add("qpet:tool:npm", "npm", llbot_dependencies.MANAGERS["npm"], kind="application",
                 paths=[llbot_dependencies.RECORD], props={"qpet:component:kind": "toolchain",
                    "qpet:scope": "build", "qpet:artifact:providedBy": "qpet:tool:node",
                    "qpet:hash:meaning": "Bundled executable files are covered by the Node archive, not individually listed."})
        self.link("qpet:tool:npm", "qpet:tool:node")
        self.link(self.root, "qpet:tool:npm")
        runtimes = entries["python"]["runtimes"]
        for version in sorted(set(self.plan["pythonDependencies"]["python"].values())):
            for platform in ("windows", "linux"):
                artifact = runtimes[version] if platform == "windows" else {}
                ref = f"qpet:python:{platform}:{version}"
                self.add(ref, "CPython", version, kind="application", paths=["deploy/components.lock.json"],
                         hashes=archive_hashes(artifact),
                         references=[{"type": "distribution", "url": artifact["url"]}] if artifact else [],
                         props={"qpet:component:kind": "interpreter", "qpet:platform": platform + "-x64",
                                "qpet:scope": "build/runtime", "qpet:provider": "uv-managed-cpython",
                                "qpet:archive:build": artifact.get("build"),
                                "qpet:hash:meaning": "recorded download archive; installed full-file identity is separate runtime evidence"})
                self.link(self.root, ref)
                if not artifact:
                    self.gap("linux-interpreter-archive-not-in-component-lock", ref,
                             "Exact Python version is locked; this Windows installer lock has no Linux archive hash. CI evidence is separate.")
        self.gap("toolchain-contained-components", "toolchain",
                 "The fixed archives are identified; their complete bundled/native component and license inventories are not expanded.")

    def npm(self, scope: str, path: str, owner: str | None) -> None:
        lock = self.json(path)
        if lock.get("lockfileVersion") not in {2, 3} or "" not in lock.get("packages", {}):
            raise ValueError(f"Unsupported npm package lock: {path}")
        packages, refs = lock["packages"], {}
        for location, entry in sorted(packages.items()):
            name = entry.get("name") or location.rsplit("node_modules/", 1)[-1]
            if entry.get("link") or not name or not entry.get("version"):
                self.gap("npm-unresolved-entry", path, f"Unresolved/link entry {location!r}; source is retained but no version invented.")
                continue
            ref = f"qpet:npm:{scope}:{quote(location or '$root', safe='')}"
            refs[location] = ref
            hashes = integrity_hashes(entry["integrity"]) if entry.get("integrity") else []
            self.add(ref, name, entry["version"], kind="application" if location == "" else "library",
                     paths=[path + "#packages/" + location], license=entry.get("license"),
                     ecosystem="npm" if location else None, hashes=hashes, optional=bool(entry.get("optional")),
                     references=[{"type": "distribution", "url": entry["resolved"]}]
                        if entry.get("resolved", "").startswith(("https://", "http://")) else [],
                     props={"qpet:component:kind": "npm-package", "qpet:lock:path": path,
                            "qpet:lock:sha256": self.inputs[path], "qpet:lock:packageLocation": location,
                            "qpet:scope": "development/build" if entry.get("dev") else "runtime-or-build",
                            "qpet:requirements": self.declared_requirements(entry),
                            "qpet:platform:os": entry.get("os"), "qpet:platform:cpu": entry.get("cpu"),
                            "qpet:hash:meaning": "npm locked distribution archive; not installed file bytes"})
            if location and not hashes:
                self.gap("npm-integrity-missing", path, location)
        if "" not in refs:
            raise ValueError(f"Missing npm root identity: {path}")
        self.link(f"qpet:source:{owner}" if owner else self.root, refs[""])
        for location, ref in refs.items():
            entry = packages[location]
            for phase in ("dependencies", "optionalDependencies", "devDependencies"):
                for name in entry.get(phase, {}):
                    candidate = location
                    found = None
                    while True:
                        key = f"{candidate}/node_modules/{name}" if candidate else f"node_modules/{name}"
                        if key in refs:
                            found = refs[key]
                            break
                        if not candidate:
                            break
                        candidate = candidate.rsplit("/", 1)[0] if "/" in candidate else ""
                    if found:
                        self.link(ref, found)
                    else:
                        self.gap("npm-edge-unresolved", path, f"{location or '$root'} {phase}: {name}")
            if entry.get("peerDependencies"):
                self.gap("npm-peer-binding-not-proven", path,
                         "Peer requirements are recorded; host bindings are not inferred from a version range.")

    def yarn(self) -> None:
        path = "patches/llbot/dependencies/yarn.lock"
        records = yaml_records(self.read(path).decode(), 0)
        if scalar_fields(records.get("__metadata", []), 2).get("version") != "10":
            raise ValueError("Unsupported reviewed Yarn lock format")
        refs, selectors, entries = {}, {}, {}
        for descriptor, lines in sorted(records.items()):
            if descriptor == "__metadata":
                continue
            entry = scalar_fields(lines, 2)
            resolution, version = entry.get("resolution", ""), entry.get("version", "")
            name, separator, locator = resolution.rpartition("@")
            # Patch locators include '@' in their encoded payload; use the descriptor's name.
            name = locator_name(descriptor.split(", ")[0])
            if not name or not separator or not version:
                raise ValueError("Unidentified reviewed Yarn package")
            ref = "qpet:yarn:" + sha256(resolution.encode())[:24]
            license = None
            evidence = [path + "#" + descriptor]
            if "@workspace:" in resolution:
                workspace = resolution.split("@workspace:", 1)[1]
                manifest_path = (Path("vendor/llbot-core") / workspace / "package.json").as_posix()
                manifest = self.json(manifest_path)
                name, version, license = manifest["name"], manifest["version"], manifest.get("license")
                evidence.append(manifest_path)
            refs[descriptor], entries[descriptor] = ref, entry
            for selector in descriptor.split(", "):
                if selector in selectors:
                    raise ValueError("Ambiguous Yarn descriptor")
                selectors[selector] = ref
            deps = child_map(lines, "dependencies", 2)
            peers = child_map(lines, "peerDependencies", 2)
            self.add(ref, name, version, paths=evidence, license=license,
                     ecosystem="npm" if "@npm:" in resolution and "@patch:" not in resolution else None,
                     optional=bool(entry.get("conditions")), props={
                         "qpet:component:kind": "yarn-package", "qpet:lock:path": path,
                         "qpet:lock:sha256": self.inputs[path], "qpet:lock:selectors": descriptor.split(", "),
                         "qpet:lock:resolution": resolution, "qpet:scope": "build/runtime lock, including optional platform packages",
                         "qpet:requirements": {"dependencies": deps, "peerDependencies": peers},
                         "qpet:yarn:cacheChecksum": entry.get("checksum"),
                         "qpet:hash:meaning": "Yarn checksum is cache-format identity, not a registry tarball hash",
                         "qpet:platform:conditions": entry.get("conditions"),
                     })
            if peers:
                self.gap("yarn-peer-binding-not-proven", path,
                         "Peer ranges are recorded; Yarn virtual peer bindings are not reconstructed offline.")
            if "@patch:" in resolution:
                self.gap("yarn-built-in-patch", resolution,
                         "Patched locator/version retained; no unpatched npm artifact identity is substituted.")
        for descriptor, lines in records.items():
            if descriptor not in refs:
                continue
            for name, value in child_map(lines, "dependencies", 2).items():
                target = selectors.get(f"{name}@{value}")
                if target:
                    self.link(refs[descriptor], target)
                else:
                    self.gap("yarn-edge-unresolved", path, f"{descriptor} -> {name}@{value}")
            if "@workspace:" in entries[descriptor]["resolution"]:
                self.link("qpet:source:llbot", refs[descriptor])

    def pnpm(self, scope: str, path: str, owner: str) -> None:
        text = self.read(path).decode()
        if scalar_fields(text.splitlines(), 0).get("lockfileVersion") != "9.0":
            raise ValueError(f"Unsupported pnpm lockfile version: {path}")
        sections = yaml_records(text, 0)
        package_records = yaml_records("\n".join(sections.get("packages", [])), 2)
        snapshots = yaml_records("\n".join(sections.get("snapshots", [])), 2)
        importers = yaml_records("\n".join(sections.get("importers", [])), 2)
        if not package_records or not snapshots or set(importers) != {"."}:
            raise ValueError(f"Unreviewed pnpm workspace layout: {path}")
        manifest_path = str(Path(path).with_name("package.json")).replace("\\", "/")
        manifest = self.json(manifest_path)
        root = f"qpet:pnpm:{scope}:root"
        self.add(root, manifest["name"], manifest["version"], kind="application", paths=[path, manifest_path],
                 license=manifest.get("license"), props={"qpet:component:kind": "frontend",
                    "qpet:scope": "production frontend build inputs; includes development and optional packages",
                    "qpet:lock:path": path, "qpet:lock:sha256": self.inputs[path],
                    "qpet:requirements": self.declared_requirements(manifest)})
        self.link(f"qpet:source:{owner}", root)
        refs = {}
        represented = set()
        for key, lines in sorted(snapshots.items()):
            base = key.split("(", 1)[0]
            name, separator, version = base.rpartition("@")
            if not separator or not name or not version:
                raise ValueError(f"Unidentified pnpm snapshot: {key}")
            package = package_records.get(base)
            if package is None:
                self.gap("pnpm-metadata-missing", path, key)
                package = []
            else:
                represented.add(base)
            fields = scalar_fields(package, 4)
            integrity = re.search(r"(?:^|[ {,])integrity:\s*([^,} ]+)", fields.get("resolution", ""))
            hashes = integrity_hashes(yaml_scalar(integrity[1])) if integrity else []
            ref = f"qpet:pnpm:{scope}:" + sha256(key.encode())[:24]
            refs[key] = ref
            self.add(ref, name, version, paths=[path + "#snapshots/" + key], ecosystem="npm", hashes=hashes,
                     props={"qpet:component:kind": "pnpm-package", "qpet:lock:path": path,
                            "qpet:lock:sha256": self.inputs[path], "qpet:lock:snapshot": key,
                            "qpet:lock:peerContext": key[len(base):],
                            "qpet:scope": "frontend build/runtime closure",
                            "qpet:requirements:peers": child_map(package, "peerDependencies", 4),
                            "qpet:platform:os": fields.get("os"), "qpet:platform:cpu": fields.get("cpu"),
                            "qpet:hash:meaning": "pnpm locked distribution archive; not installed file bytes"})
            if not hashes:
                self.gap("pnpm-integrity-missing", path, key)
        for key in sorted(set(package_records) - represented):
            name, separator, version = key.rpartition("@")
            if not separator:
                raise ValueError("Unidentified pnpm package record")
            self.add(f"qpet:pnpm:{scope}:metadata:" + sha256(key.encode())[:24], name, version,
                     paths=[path + "#packages/" + key], ecosystem="npm",
                     props={"qpet:component:kind": "pnpm-unbound-metadata", "qpet:scope": "unbound lock metadata"})
            self.gap("pnpm-snapshot-missing", path, key)
        for key, lines in snapshots.items():
            for phase in ("dependencies", "optionalDependencies"):
                for name, value in child_map(lines, phase, 4).items():
                    target = value.removeprefix("npm:") if value.startswith("npm:") else f"{name}@{value}"
                    if target in refs:
                        self.link(refs[key], refs[target])
                    else:
                        self.gap("pnpm-edge-unresolved", path, f"{key} -> {target}")
        importer = yaml_records("\n".join(importers["."]), 4)
        for phase in ("dependencies", "devDependencies", "optionalDependencies"):
            for name, lines in yaml_records("\n".join(importer.get(phase, [])), 6).items():
                fields = scalar_fields(lines, 8)
                value = fields.get("version", "")
                target = value.removeprefix("npm:") if value.startswith("npm:") else f"{name}@{value}"
                if target in refs:
                    self.link(root, refs[target])
                else:
                    self.gap("pnpm-importer-edge-unresolved", path, f"{phase}: {target}")

    def bun(self) -> None:
        path = "vendor/maibot/dashboard/bun.lock"
        lock = jsonc_object(self.read(path))
        if lock.get("lockfileVersion") != 1 or set(lock.get("workspaces", {})) != {""}:
            raise ValueError("Unsupported production Bun lock layout")
        manifest_path = "vendor/maibot/dashboard/package.json"
        manifest = self.json(manifest_path)
        root = "qpet:bun:maibot-dashboard:root"
        self.add(root, manifest["name"], manifest["version"], kind="application", paths=[path, manifest_path],
                 license=manifest.get("license"), props={"qpet:component:kind": "frontend",
                    "qpet:scope": "production frontend build inputs; includes development and optional packages",
                    "qpet:lock:path": path, "qpet:lock:sha256": self.inputs[path],
                    "qpet:requirements": self.declared_requirements(lock["workspaces"][""]),
                    "qpet:transport:ciPolicy": "QPetSourceBuild rewrites the two recorded mirrors to registry.npmjs.org; pinned versions and integrity remain unchanged."})
        self.link("qpet:source:maibot", root)
        refs, declarations = {"": root}, {"": lock["workspaces"][""]}
        for location, record in sorted(lock.get("packages", {}).items()):
            if (not isinstance(record, list) or len(record) != 4 or not isinstance(record[0], str)
                    or not isinstance(record[2], dict) or not isinstance(record[3], str)):
                self.gap("bun-unidentified-entry", path, location)
                continue
            name = locator_name(record[0])
            version = record[0][len(name) + 1:]
            if not version or version.startswith(("git", "file:", "workspace:")):
                self.gap("bun-unresolved-version", path, location)
                continue
            ref = "qpet:bun:maibot-dashboard:" + quote(location, safe="")
            refs[location], declarations[location] = ref, record[2]
            hashes = integrity_hashes(record[3]) if record[3] else []
            self.add(ref, name, version, paths=[path + "#packages/" + location], ecosystem="npm", hashes=hashes,
                     references=[{"type": "distribution", "url": record[1]}]
                         if isinstance(record[1], str) and record[1].startswith(("https://", "http://")) else [],
                     props={"qpet:component:kind": "bun-package", "qpet:scope": "frontend build/runtime closure",
                            "qpet:lock:path": path, "qpet:lock:sha256": self.inputs[path],
                            "qpet:lock:packageLocation": location, "qpet:requirements": self.declared_requirements(record[2]),
                            "qpet:platform:os": record[2].get("os"), "qpet:platform:cpu": record[2].get("cpu"),
                            "qpet:hash:meaning": "Bun locked distribution archive; not installed file bytes"})
            if not hashes:
                self.gap("bun-integrity-missing", path, location)
        for location, declaration in declarations.items():
            for phase in ("dependencies", "devDependencies", "optionalDependencies"):
                for name in declaration.get(phase, {}):
                    prefix = location
                    while True:
                        candidate = prefix + "/" + name if prefix else name
                        if candidate in refs:
                            self.link(refs[location], refs[candidate])
                            break
                        if not prefix:
                            self.gap("bun-edge-unresolved", path, f"{location or '$root'} {phase}: {name}")
                            break
                        parts = prefix.split("/")
                        prefix = "/".join(parts[:-2] if len(parts) > 1 and parts[-2].startswith("@") else parts[:-1])
            if declaration.get("peerDependencies"):
                self.gap("bun-peer-binding-not-proven", path,
                         "Peer ranges are recorded; runtime host bindings are not inferred from version ranges.")
        # Keep the unused alternative manifests visible as evidence, without
        # adding their different closures to the production dependency graph.
        for alternative in ("pnpm-lock.yaml", "package-lock.json"):
            candidate = "vendor/maibot/dashboard/" + alternative
            if (self.repo / candidate).is_file():
                self.read(candidate)

    def python(self) -> None:
        proof = self.plan["pythonDependencies"]
        matrix = python_dependencies.matrix(self.repo)
        for path in sorted(python_dependencies.INPUTS | python_dependencies.LOCKS | {python_dependencies.RECORD}):
            self.read(path)
        contexts = [(component, platform, path, proof["python"][component])
                    for component, platforms in python_dependencies.RUNTIME_LOCKS.items()
                    for platform, path in platforms.items()]
        # Both production Python versions/platforms consume this same backend lock.
        contexts.append(("build-backends", "windows+linux", python_dependencies.BUILD_CONSTRAINTS,
                         "+".join(sorted(set(proof["python"].values())))))
        for component, platform, path, version in contexts:
            payload = self.read(path)
            packages = python_dependencies.parse_lock(payload)
            group = f"qpet:python-env:{component}:{platform}"
            self.add(group, component + " Python closure", version, kind="application", paths=[path],
                     props={"qpet:component:kind": "python-environment", "qpet:python": version,
                            "qpet:platform": platform, "qpet:scope": "build" if component == "build-backends" else "runtime",
                            "qpet:lock:path": path, "qpet:lock:sha256": self.inputs[path],
                            "qpet:lock:dependencyFingerprint": proof["fingerprint"],
                            "qpet:graph:source": "uv compile via annotations; ranges remain in original manifests"})
            self.link(self.root, group)
            if component != "build-backends":
                self.link(group, f"qpet:source:{component}", f"qpet:python:{platform}:{version}")
            refs = {}
            for name, entry in sorted(packages.items()):
                ref = f"qpet:pypi:{component}:{platform}:{name}@{entry['version']}"
                refs[name] = ref
                local_dashboard = name == "maibot-dashboard" and component == "maibot"
                props = {"qpet:component:kind": "python-package", "qpet:python": version, "qpet:platform": platform,
                         "qpet:scope": "build" if component == "build-backends" else "runtime",
                         "qpet:lock:path": path, "qpet:lock:sha256": self.inputs[path],
                         "qpet:hash:meaning": "Allowed distribution alternatives, not the identity of one installed file"}
                if local_dashboard:
                    props.update({"qpet:artifact:kind": "local-built-dashboard-wheel",
                                  "qpet:lock:replacement": "Original PyPI Dashboard hash alternatives are replaced by the local wheel SHA256 at install.",
                                  "qpet:source:directory": "vendor/maibot/dashboard"})
                    self.gap("local-built-wheel-hash-not-in-prebuild-sbom", ref,
                             "The local Dashboard wheel hash belongs to build evidence; upstream wheel hashes are not claimed as installed.")
                else:
                    props["qpet:lock:allowedDistributionSha256"] = entry["hashes"]
                self.add(ref, name, entry["version"], paths=[path + "#" + name], ecosystem="pypi", props=props)
            current = None
            for line in payload.decode().splitlines():
                pin = python_dependencies.PIN.fullmatch(line)
                if pin:
                    current = python_dependencies.canonical(pin[1])
                    continue
                comment = re.fullmatch(r"\s+# (?:via (.+)|  (.+))", line)
                if not comment or current is None:
                    continue
                parent = comment[1] or comment[2]
                candidate = python_dependencies.canonical(parent.split(" ", 1)[0].split("[", 1)[0])
                if candidate in refs:
                    self.link(refs[candidate], refs[current])
                elif candidate == component or parent.startswith("-r "):
                    self.link(group, refs[current])
                else:
                    self.gap("python-via-edge-unresolved", path, f"{current}: {parent}")
            if component != "build-backends":
                direct = matrix[component]["direct"]
                for declaration in direct:
                    name = python_dependencies.canonical(re.split(r"[ <>=!~;\[]", declaration, 1)[0])
                    if name in refs:
                        self.link(group, refs[name])
                if component == "maibot":
                    for name in ("maibot-plugin-sdk", "silk-python"):
                        self.link(group, refs[name])
        self.gap("python-distribution-license-and-filenames", "python-locks",
                 "Hash locks record package/version and allowed archives, not archive filenames, license declarations or installed site-packages identities.")
        self.gap("python-marker-and-extra-edge-detail", "python-locks",
                 "OS/Python closures and annotated edges are included; complete per-edge upstream ranges/extra markers require distribution metadata.")

    def panel(self) -> None:
        path = "panel/QPet.Panel.csproj"
        tree = ET.fromstring(self.read(path))
        targets = [element.text for element in tree.iter() if element.tag.split("}")[-1] in {"TargetFramework", "TargetFrameworks"}]
        self.add("qpet:panel", "QPet.Panel", self.version, kind="application", paths=[path],
                 props={"qpet:component:kind": "panel", "qpet:scope": "runtime/build",
                        "qpet:dotnet:sdk": tree.attrib.get("Sdk"), "qpet:dotnet:targetFrameworks": targets})
        self.link(self.root, "qpet:panel")
        self.link("qpet:panel", "qpet:tool:dotnet")
        for element in tree.iter():
            if element.tag.split("}")[-1] != "PackageReference":
                continue
            name, version = element.attrib.get("Include"), element.attrib.get("Version")
            if not version:
                version = next((child.text for child in element if child.tag.split("}")[-1] == "Version"), None)
            if name and version:
                ref = f"qpet:nuget:declared:{name}"
                self.add(ref, name, version, paths=[path], props={"qpet:component:kind": "nuget-declaration",
                    "qpet:scope": "declared-unresolved", "qpet:requirements:version": version})
                self.link("qpet:panel", ref)
                self.gap("nuget-unresolved-package-reference", path, name + " " + version)
            else:
                self.gap("nuget-unresolved-package-reference", path, "PackageReference uses central or computed identity.")
        self.gap("dotnet-implicit-framework-inventory", path,
                 "Project declarations are inventoried; implicit SDK/framework/native assemblies require a restore/publish SBOM and are not enumerated here.")

    def finish(self) -> dict:
        self.vendored()
        self.toolchains()
        self.yarn()
        for scope, (path, owner) in NPM_LOCKS.items():
            self.npm(scope, path, owner)
        for scope, (path, owner) in PNPM_LOCKS.items():
            self.pnpm(scope, path, owner)
        self.bun()
        self.python()
        self.panel()
        for path in (llbot_dependencies.RECORD, "third_party/upstream-snapshots.json"):
            self.read(path)
        unknown = sum(property_map(item).get("qpet:license:status") == "unknown" for item in self.components.values())
        self.gap("unknown-license-declarations", "all", f"{unknown} component records have no authoritative license declaration in the selected inputs.")
        self.gap("electron-binary-download", "desktop/package-lock.json",
                 "The npm Electron installer closure is inventoried; its downloaded Electron/Chromium binary and bundled third-party notices need separate release evidence.")
        self.gap("private-and-dynamic-plugins-excluded", "runtime",
                 "Personal configuration, user-installed plugins and dynamic runtime downloads are deliberately not read or inventoried.")
        self.gap("prebuild-scope", "all",
                 "This is a committed-source/build-input SBOM. It does not claim a complete installed product or a vulnerability/license clearance.")
        known = set(self.components) | {self.root}
        for ref, children in self.edges.items():
            if ref not in known or not children.issubset(known):
                raise ValueError("SBOM dependency graph contains an unidentified component")
        counts = {}
        for item in self.components.values():
            kind = property_map(item).get("qpet:component:kind", "other")
            counts[kind] = counts.get(kind, 0) + 1
        root_component = {"type": "application", "bom-ref": self.root, "name": "Q-PET Suite", "version": self.version,
                          "externalReferences": [{"type": "vcs", "url": REPOSITORY_URL + "/tree/" + self.commit}]}
        return {
            "$schema": SCHEMA, "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
            # Omit optional timestamp/serial for byte-reproducible offline generation.
            "metadata": {"lifecycles": [{"phase": "pre-build"}], "component": root_component,
                "tools": {"components": [{"type": "application", "name": "Q-PET offline SBOM inventory", "version": FORMAT_VERSION}]},
                "properties": properties({"qpet:sbom:generatorFormat": FORMAT_VERSION,
                    "qpet:source:commit": self.commit, "qpet:source:kind": "immutable-git-snapshot",
                    "qpet:source:gitIndexSha256": sha256(canonical_json(self.index)),
                    "qpet:source:buildId": self.plan["buildId"],
                    "qpet:dependency:pythonFingerprint": self.plan["pythonDependencies"]["fingerprint"],
                    "qpet:dependency:llbotFingerprint": self.plan["llbotDependencies"]["fingerprint"],
                    "qpet:sbom:inputSha256": dict(sorted(self.inputs.items())),
                    "qpet:sbom:componentCounts": counts,
                    "qpet:sbom:coverageGaps": sorted(self.gaps, key=lambda item: (item["code"], item["scope"], item["detail"])),
                    "qpet:sbom:exclusions": ["private .runtime/configuration/plugins", "vendor/astrbot/docs",
                        "vendor/llbot-onebot11/test/api", "MaiBot pet-clients and other non-suite entry points",
                        "MaiBot Dashboard non-selected npm/pnpm locks (production uses Bun)",
                        "generated build output and installed-file inventories"],
                    "qpet:sbom:graphSemantics": "Only evidenced edges are emitted; omitted graph entries are unknown, not dependency-free."})},
            "components": [self.components[ref] for ref in sorted(self.components)],
            "dependencies": [{"ref": ref, "dependsOn": sorted(children)} for ref, children in sorted(self.edges.items())],
            "compositions": [{"aggregate": "incomplete", "assemblies": [self.root]}],
        }


def create(repo: Path, commit: str, version: str, index: dict) -> dict:
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or index.get("commit") != commit or index.get("schemaVersion") != 1:
        raise ValueError("SBOM requires an immutable commit and its Git index")
    if not isinstance(version, str) or not version or any(ord(character) < 32 for character in version):
        raise ValueError("Invalid release version")
    return Inventory(repo, commit, version, index).finish()
