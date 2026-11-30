"""Plan and publish a single reviewed Q-PET release request without overwrites.

The publisher runs from the request commit in a separate trusted job. It never
executes the packaged source with a write token. A source commit, safe version,
main ancestry, unchanged request and exact artifact bytes are checked before
the only permitted writes: creating a new tag and creating its new release.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
import zipfile

REPOSITORY = "48ytw4q7zg-sudo/Q-PET"
REQUEST_PATH = "deploy/release-request.json"
SHA = re.compile(r"[0-9a-f]{40}\Z")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
REQUEST_TAG = re.compile(r"q-pet-suite-(\d{4}\.\d{2}\.\d{2})-([0-9a-f]{7,12})(?:\.([1-9][0-9]{0,2}))?\Z")


class ReleaseError(RuntimeError):
    pass


def checked_sha(value) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ReleaseError("A complete immutable commit/blob SHA is required.")
    return value


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ReleaseError("Duplicate JSON fields are not allowed.")
        result[name] = value
    return result


def parse_request(raw: bytes) -> dict:
    if len(raw) > 4096:
        raise ReleaseError("The release request exceeds its size limit.")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(value, dict) or set(value) != {"schemaVersion", "tag", "sourceCommit"} or type(value["schemaVersion"]) is not int or value["schemaVersion"] != 1:
        raise ReleaseError("Release requests accept only schemaVersion, tag and sourceCommit.")
    source = checked_sha(value["sourceCommit"])
    tag = value["tag"]
    match = REQUEST_TAG.fullmatch(tag) if isinstance(tag, str) else None
    if not match or not source.startswith(match[2]) or not VERSION.fullmatch(tag):
        raise ReleaseError("Request tags must be q-pet-suite-YYYY.MM.DD-<source SHA prefix>, optionally followed by .N.")
    try:
        dt.datetime.strptime(match[1], "%Y.%m.%d")
    except ValueError:
        raise ReleaseError("The request tag contains an invalid calendar date.") from None
    return value


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "-C", str(root), "-c", "core.hooksPath=" + os.devnull,
        "-c", "core.fsmonitor=false", *args], capture_output=True, timeout=90, env=environment)
    if check and result.returncode:
        raise ReleaseError("A release Git identity or ancestry check failed.")
    return result


def commit(root: Path, ref: str) -> str:
    result = git(root, "rev-parse", "--verify", ref + "^{commit}").stdout.decode().strip()
    return checked_sha(result)


def ancestor(root: Path, older: str, newer: str) -> None:
    if git(root, "merge-base", "--is-ancestor", checked_sha(older), checked_sha(newer), check=False).returncode:
        raise ReleaseError("The selected source/request is not an ancestor of the reviewed main history.")


def validate_request_at(root: Path, request_commit: str, current_main: str) -> tuple[dict, str]:
    ancestor(root, request_commit, current_main)
    raw = git(root, "show", request_commit + ":" + REQUEST_PATH).stdout
    request = parse_request(raw)
    source = request["sourceCommit"]
    if source == request_commit or commit(root, source) != source:
        raise ReleaseError("The request must select an already-existing source commit.")
    ancestor(root, source, request_commit)
    ancestor(root, source, current_main)
    # GITHUB_TOKEN cannot acquire Workflows:write. Require the requested source
    # to contain the already-merged workflow tree rather than trying to tag a
    # historical workflow change through a broader credential or alternate ref.
    if git(root, "diff", "--name-only", source, current_main, "--", ".github/workflows").stdout:
        raise ReleaseError("Source and current main must have identical workflow files for GITHUB_TOKEN publication.")
    blob = checked_sha(git(root, "rev-parse", request_commit + ":" + REQUEST_PATH).stdout.decode().strip())
    current_blob = git(root, "rev-parse", current_main + ":" + REQUEST_PATH).stdout.decode().strip()
    if blob != current_blob:
        raise ReleaseError("The release request changed while this run was building; no release was created.")
    return request, blob


def plan(root: Path, event: dict, context: dict) -> dict:
    if context.get("repository") != REPOSITORY or event.get("repository", {}).get("full_name") != REPOSITORY:
        raise ReleaseError("This release workflow is restricted to its reviewed repository.")
    event_name, ref = context.get("event_name"), context.get("ref", "")
    head = checked_sha(context.get("sha"))
    if commit(root, "HEAD") != head:
        raise ReleaseError("The release controller checkout does not match the triggering commit.")
    mode, version, source, blob = "verify", "", head, ""
    if event_name == "push" and ref == "refs/heads/main":
        if event.get("ref") != ref or event.get("after") != head or event.get("deleted") is True:
            raise ReleaseError("The request was not introduced by an ordinary main push.")
        before = checked_sha(event.get("before"))
        ancestor(root, before, head)
        changed = git(root, "diff", "--name-only", before, head, "--", REQUEST_PATH).stdout.decode().splitlines()
        if changed != [REQUEST_PATH]:
            raise ReleaseError("This main push did not change the dedicated release request.")
        request, blob = validate_request_at(root, head, commit(root, "refs/remotes/origin/main"))
        mode, version, source = "request", request["tag"], request["sourceCommit"]
    elif event_name == "push" and ref.startswith("refs/tags/q-pet-suite-"):
        version = ref[len("refs/tags/"):]
        if event.get("ref") != ref or not VERSION.fullmatch(version) or event.get("deleted") is True or commit(root, ref) != head:
            raise ReleaseError("The version tag does not match the checked-out source.")
        mode = "tag"
    elif event_name in {"pull_request", "workflow_dispatch"}:
        version = context.get("requested_version") or ""
        if version and not VERSION.fullmatch(version):
            raise ReleaseError("Invalid verification package version.")
    else:
        raise ReleaseError("This event is not an approved release or verification entry point.")
    version = version or "q-pet-suite-" + dt.datetime.now(dt.timezone.utc).strftime("%Y.%m.%d") + "-" + source[:7]
    return {"mode": mode, "version": version, "source_commit": source, "control_commit": head, "request_blob": blob}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHub:
    def __init__(self, token: str):
        if not token:
            raise ReleaseError("The publication job requires its repository token.")
        self.token = token
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(), NoRedirect())

    def request(self, method: str, path: str, body=None, *, missing=False):
        if not path.startswith("/") or ".." in path or any(char in path for char in "\r\n"):
            raise ReleaseError("Invalid fixed-repository API path.")
        request = Request("https://api.github.com/repos/" + REPOSITORY + path,
            data=None if body is None else json.dumps(body).encode(), method=method,
            headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Q-PET-release-request"})
        try:
            with self.opener.open(request, timeout=45) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise ReleaseError("GitHub returned an oversized release response.")
                return json.loads(raw) if raw else None
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            raise ReleaseError(f"GitHub did not confirm {method} (HTTP {error.code}); no overwrite or blind retry was attempted.") from None
        except OSError:
            raise ReleaseError("GitHub did not acknowledge the operation; inspect this exact tag/release before making another request.") from None


def require_tag_source(api: GitHub, reference, source: str) -> None:
    # Annotated legacy tags are resolved without changing their immutable
    # tag objects. The final peeled commit must still be the tested source.
    current = reference.get("object", {}) if reference else {}
    for _ in range(8):
        if current.get("type") != "tag":
            break
        current = api.request("GET", "/git/tags/" + checked_sha(current.get("sha"))).get("object", {})
    if current.get("type") != "commit" or current.get("sha") != source:
        raise ReleaseError("The existing version tag no longer identifies the tested source.")


def require_unused(api: GitHub, tag: str, source: str, create_tag: bool) -> None:
    reference = api.request("GET", "/git/ref/tags/" + quote(tag, safe=""), missing=True)
    if create_tag and reference is not None:
        raise ReleaseError("The requested tag already exists; it will never be reused or replaced.")
    if not create_tag:
        require_tag_source(api, reference, source)
    if api.request("GET", "/releases/tags/" + quote(tag, safe=""), missing=True) is not None:
        raise ReleaseError("A release already exists for this tag; its assets will not be changed.")
    # The list endpoint includes drafts for this write-capable token. A draft
    # may not be returned by the published-release-by-tag endpoint.
    for page in range(1, 101):
        entries = api.request("GET", f"/releases?per_page=100&page={page}")
        if not isinstance(entries, list):
            raise ReleaseError("GitHub did not return a complete release list.")
        if any(item.get("tag_name") == tag for item in entries):
            raise ReleaseError("A published or draft release already reserves this tag.")
        if len(entries) < 100:
            return
    raise ReleaseError("Release pagination exceeded the bounded publication check.")


def prove_archive_commit(root: Path, archive: Path, source: str, generated: set[str]) -> None:
    expected = {}
    for entry in git(root, "ls-tree", "-rz", source).stdout.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind, blob = metadata.decode().split()
        if kind != "blob" or mode not in {"100644", "100755", "120000"}:
            raise ReleaseError("The selected release commit contains unsupported Git entries.")
        expected[name.decode("utf-8")] = {"mode": mode, "blob": blob}
    with zipfile.ZipFile(archive) as package:
        entries = {entry.filename[len("Q-PET-Suite/"):]: entry for entry in package.infolist() if not entry.is_dir()}
        if set(entries) - generated != set(expected):
            raise ReleaseError("The release archive file list differs from the selected Git commit.")
        for name, identity in expected.items():
            entry = entries[name]
            value = hashlib.sha1(b"blob " + str(entry.file_size).encode() + b"\0")
            with package.open(entry) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    value.update(chunk)
            if value.hexdigest() != identity["blob"]:
                raise ReleaseError("The release archive bytes differ from the selected Git commit.")
        if "RELEASE-GIT-INDEX.json" in entries:
            index = json.loads(package.read(entries["RELEASE-GIT-INDEX.json"]).decode("utf-8"))
            if index.get("files") != expected:
                raise ReleaseError("The release archive modes differ from the selected Git commit.")


def assets_at(root: Path, directory: Path, source: str, version: str) -> tuple[list[Path], Path, dict]:
    base = "Q-PET-Suite-" + version + "-Windows-x64"
    names = {base + ".zip", base + ".manifest.json", base + ".sha256", base + "-RELEASE-NOTES.md"}
    files = list(directory.iterdir())
    if {path.name for path in files} != names or any(path.is_symlink() or not path.is_file() for path in files):
        raise ReleaseError("Only the four exact tested release assets may be published.")
    archive = directory / (base + ".zip")
    if archive.stat().st_size > 1024 * 1024 * 1024:
        raise ReleaseError("The source release exceeds its supported size.")
    metadata = json.loads((directory / (base + ".manifest.json")).read_text("utf-8-sig"))
    if metadata.get("commit") != source or metadata.get("version") != version or metadata.get("sourceMode") != "Vendor":
        raise ReleaseError("Release assets do not match the exact tested source/version.")
    with zipfile.ZipFile(archive) as package:
        if json.loads(package.read("Q-PET-Suite/RELEASE-MANIFEST.json").decode("utf-8-sig")) != metadata:
            raise ReleaseError("The release manifest sidecar differs from the tested ZIP manifest.")
    with archive.open("rb") as stream:
        archive_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if (directory / (base + ".sha256")).read_text("utf-8-sig").strip() != archive_digest + "  " + archive.name:
        raise ReleaseError("Downloaded release artifact SHA-256 verification failed.")
    verifier_path = root / "tools/suite/release_package.py"
    spec = importlib.util.spec_from_file_location("qpet_trusted_release_verifier", verifier_path)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    verifier.verify(archive, source, version)
    prove_archive_commit(root, archive, source, verifier.GENERATED)
    hashes = {}
    for path in files:
        with path.open("rb") as stream:
            hashes[path.name] = {"size": path.stat().st_size, "digest": "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()}
    return sorted(files), directory / (base + "-RELEASE-NOTES.md"), hashes


def publish(root: Path, directory: Path, selection: dict, api: GitHub, run=subprocess.run) -> dict:
    if selection["mode"] not in {"request", "tag"}:
        raise ReleaseError("Verification-only events cannot publish a release.")
    source, tag = checked_sha(selection["source_commit"]), selection["version"]
    files, notes, hashes = assets_at(root, directory, source, tag)
    if selection["mode"] == "request":
        current = checked_sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"])
        # Fetch a fixed immutable object from the repository's fixed official
        # URL; the request cannot choose a remote, path, URL or Git argument.
        git(root, "fetch", "--no-tags", "https://github.com/" + REPOSITORY + ".git", current)
        request, blob = validate_request_at(root, checked_sha(selection["control_commit"]), current)
        if request["sourceCommit"] != source or request["tag"] != tag or blob != selection["request_blob"]:
            raise ReleaseError("Publication parameters differ from the tested release request.")
    require_unused(api, tag, source, selection["mode"] == "request")
    if selection["mode"] == "request":
        if checked_sha(api.request("GET", "/git/ref/heads/main")["object"]["sha"]) != current:
            raise ReleaseError("Main changed during final publication checks; review the request again before creating its tag.")
        created = api.request("POST", "/git/refs", {"ref": "refs/tags/" + tag, "sha": source})
        if created.get("ref") != "refs/tags/" + tag or created.get("object", {}).get("sha") != source:
            raise ReleaseError("GitHub did not confirm the exact new release tag.")
    # Re-read before invoking gh. Never PATCH refs, reuse a tag, --clobber an
    # asset, delete a release, or retry a write after an ambiguous acknowledgement.
    require_unused(api, tag, source, False)
    result = run(["gh", "release", "create", tag, *[str(path) for path in files], "--repo", REPOSITORY,
        "--verify-tag", "--latest", "--title", "Q-PET Suite " + tag, "--notes-file", str(notes)],
        capture_output=True, text=True, timeout=600)
    if result.returncode:
        raise ReleaseError("GitHub release creation/upload was not confirmed; existing resources were not overwritten. Inspect the exact tag before retrying.")
    require_tag_source(api, api.request("GET", "/git/ref/tags/" + quote(tag, safe="")), source)
    released = api.request("GET", "/releases/tags/" + quote(tag, safe=""))
    uploaded = released.get("assets", [])
    if (released.get("tag_name") != tag or released.get("draft") is not False or released.get("prerelease") is not False
            or {asset.get("name") for asset in uploaded} != set(hashes)
            or any(asset.get("size") != hashes[asset["name"]]["size"] or asset.get("digest") != hashes[asset["name"]]["digest"]
                   or asset.get("state") != "uploaded" for asset in uploaded)):
        raise ReleaseError("The new release exists but its published asset verification did not pass.")
    return {"published": True, "tag": tag, "sourceCommit": source,
            "url": "https://github.com/" + REPOSITORY + "/releases/tag/" + tag, "assets": hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "publish"))
    parser.add_argument("--repository", type=Path, default=Path("."))
    parser.add_argument("--artifacts", type=Path)
    args = parser.parse_args()
    try:
        root = args.repository.resolve()
        event_path = Path(os.environ["GITHUB_EVENT_PATH"])
        if event_path.stat().st_size > 8 * 1024 * 1024:
            raise ReleaseError("Oversized workflow event.")
        event = json.loads(event_path.read_text("utf-8"))
        context = {"repository": os.environ["GITHUB_REPOSITORY"], "event_name": os.environ["GITHUB_EVENT_NAME"],
            "ref": os.environ["GITHUB_REF"], "sha": os.environ["GITHUB_SHA"], "requested_version": os.environ.get("QPET_REQUESTED_VERSION", "")}
        selection = plan(root, event, context)
        if args.command == "plan":
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8", newline="\n") as stream:
                for key, value in selection.items():
                    if "\n" in value or "\r" in value:
                        raise ReleaseError("Unsafe workflow output.")
                    stream.write(key + "=" + value + "\n")
            print(json.dumps(selection))
            return 0
        if not args.artifacts:
            raise ReleaseError("Publication requires the artifact from the successful Windows package job.")
        for key in ("mode", "version", "source_commit", "control_commit", "request_blob"):
            if selection[key] != os.environ.get("QPET_RELEASE_" + key.upper(), ""):
                raise ReleaseError("The publication plan differs from the completed Windows job.")
        print(json.dumps(publish(root, args.artifacts.resolve(), selection, GitHub(os.environ.get("GH_TOKEN", "")))))
        return 0
    except (ReleaseError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print(str(error) if isinstance(error, ReleaseError) else "Release metadata, artifact or local verification failed; no overwrite was attempted.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
