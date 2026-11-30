"""Validate a GitHub-published Q-PET source package before staging any code."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import zipfile


if not __package__:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.release_request import REPOSITORY, SHA, parse_request, ReleaseError, unique_object
from tools.suite.release_package import PREFIX, verify


MAX_PACKAGE = 1024 * 1024 * 1024
MAX_EXPANDED = 2 * MAX_PACKAGE
MAX_ENTRIES = 100_000


@dataclass(frozen=True)
class SuiteRelease:
    tag: str
    commit: str
    name: str
    url: str
    size: int
    sha256: str


def select_release(release: dict, official_tag_commit: str, *, prerelease: bool = False) -> SuiteRelease:
    """Select the one official source ZIP, using a separately resolved tag SHA.

    The caller must obtain release and peeled tag from GitHub's fixed official
    repository API, not from user input, the ZIP, or a local remote.
    """
    if not isinstance(release, dict) or release.get("draft") is not False or (
        release.get("prerelease") is not False and not (prerelease and release.get("prerelease") is True)
    ):
        raise ReleaseError("A published stable release is required.")
    request = parse_request(json.dumps({"schemaVersion": 1, "tag": release.get("tag_name"),
        "sourceCommit": official_tag_commit}).encode("utf-8"))
    tag = request["tag"]
    name = f"Q-PET-Suite-{tag}-Windows-x64.zip"
    url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
    assets = release.get("assets")
    if not isinstance(assets, list) or any(not isinstance(item, dict) for item in assets):
        raise ReleaseError("GitHub did not return a release asset list.")
    matches = [asset for asset in assets if asset.get("name") == name]
    if len(matches) != 1:
        raise ReleaseError("The release has no unique integrated Windows source ZIP.")
    asset = matches[0]
    digest = asset.get("digest")
    size = asset.get("size")
    if (asset.get("state") != "uploaded" or asset.get("browser_download_url") != url
            or type(size) is not int or not 0 < size <= MAX_PACKAGE
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise ReleaseError("The source ZIP lacks an official locator, bounded size or GitHub SHA-256.")
    return SuiteRelease(tag, official_tag_commit, name, url, size, digest[7:])


def verify_package(archive: Path, release: SuiteRelease, trusted_index: dict) -> int:
    """Verify the exact publisher ZIP plus a separately obtained Git tree index.

    The index must be exported from the immutable official commit in an
    isolated repo. Its mode and blob map cannot be taken from the package.
    """
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size != release.size:
        raise ReleaseError("The downloaded source ZIP differs from the published size.")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != release.sha256:
            raise ReleaseError("The downloaded source ZIP differs from GitHub's SHA-256.")
    if (not SHA.fullmatch(release.commit) or not isinstance(trusted_index, dict)
            or trusted_index.get("schemaVersion") != 1 or trusted_index.get("commit") != release.commit
            or not isinstance(trusted_index.get("files"), dict)):
        raise ReleaseError("The source Git index does not match the resolved official commit.")
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        if (len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_EXPANDED
                or any(entry.flag_bits & 1 for entry in entries)):
            raise ReleaseError("The source ZIP exceeds safe processing limits.")
        entry = package.getinfo(PREFIX + "RELEASE-GIT-INDEX.json")
        if entry.file_size > 32 * 1024 * 1024:
            raise ReleaseError("The package Git index exceeds its size limit.")
        content = json.loads(package.read(entry).decode("utf-8"), object_pairs_hook=unique_object)
        if content != trusted_index:
            raise ReleaseError("The package does not match the official Git commit's complete tree.")
    return verify(archive, release.commit, release.tag)


def official_release(client) -> SuiteRelease:
    from tools.upstream.upstream_lib import API, resolve_tag

    release = client.get_json(f"{API}repos/{REPOSITORY}/releases/latest")
    tag = release.get("tag_name") if isinstance(release, dict) else None
    # Never interpolate untrusted tag data into another endpoint.
    if not isinstance(tag, str) or not re.fullmatch(r"q-pet-suite-\d{4}\.\d{2}\.\d{2}-[0-9a-f]{7,12}(?:\.[1-9][0-9]{0,2})?", tag):
        raise ReleaseError("GitHub did not return an integrated suite release tag.")
    return select_release(release, resolve_tag(client, REPOSITORY, tag))


def official_index(client, commit: str) -> dict:
    from tools.upstream.upstream_lib import API
    if not SHA.fullmatch(commit):
        raise ReleaseError("Invalid source commit.")
    base = f"{API}repos/{REPOSITORY}/git"
    identity = client.get_json(f"{base}/commits/{commit}")
    if not isinstance(identity, dict) or identity.get("sha") != commit:
        raise ReleaseError("GitHub did not confirm the selected commit.")
    tree = identity.get("tree")
    if not isinstance(tree, dict) or not isinstance(tree.get("sha"), str) or not SHA.fullmatch(tree["sha"]):
        raise ReleaseError("GitHub did not confirm the selected commit's tree.")
    tree_sha = tree["sha"]
    inventory = client.get_json(f"{base}/trees/{tree_sha}?recursive=1")
    if (not isinstance(inventory, dict) or inventory.get("sha") != tree_sha or inventory.get("truncated") is not False
            or not isinstance(inventory.get("tree"), list) or len(inventory["tree"]) > MAX_ENTRIES):
        raise ReleaseError("GitHub did not confirm a complete immutable source tree.")
    files, seen = {}, set()
    for item in inventory["tree"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ReleaseError("GitHub returned an invalid tree item.")
        path = item["path"]
        windows_source_path(path)
        if path.casefold() in seen:
            raise ReleaseError("The source tree contains conflicting Windows paths.")
        seen.add(path.casefold())
        if item.get("type") == "tree" and item.get("mode") == "040000":
            continue
        if (item.get("type") != "blob" or item.get("mode") not in {"100644", "100755", "120000"}
                or not isinstance(item.get("sha"), str) or not SHA.fullmatch(item["sha"])):
            raise ReleaseError("The source tree contains an unsupported Git object.")
        files[path] = {"mode": item["mode"], "blob": item["sha"]}
    return {"schemaVersion": 1, "commit": commit, "files": files}


def require_successor(client, current: str, candidate: str) -> None:
    """A stable full replacement may rebuild the same commit, never downgrade."""
    from tools.upstream.upstream_lib import API
    if not SHA.fullmatch(current) or not SHA.fullmatch(candidate):
        raise ReleaseError("The current installation has no verified official source identity.")
    if current == candidate: return
    relation = client.get_json(f"{API}repos/{REPOSITORY}/compare/{current}...{candidate}")
    if (not isinstance(relation, dict) or relation.get("status") != "ahead" or relation.get("behind_by") != 0
            or type(relation.get("ahead_by")) is not int or relation["ahead_by"] <= 0
            or not isinstance(relation.get("base_commit"), dict) or relation["base_commit"].get("sha") != current
            or not isinstance(relation.get("merge_base_commit"), dict) or relation["merge_base_commit"].get("sha") != current):
        raise ReleaseError("The published release is not a verified descendant of the installed source; no automatic downgrade is allowed.")


def windows_source_path(path: str) -> None:
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
        prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"}
    if not path or re.search(r'[\\<>:"|?*\x00-\x1f]', path):
        raise ReleaseError("Unsafe Windows path in release source.")
    for part in path.split("/"):
        if (not part or part.endswith((" ", ".")) or part.split(".")[0].upper() in reserved
                or part.casefold() in {".git", ".runtime"}):
            raise ReleaseError("Unsafe Windows path in release source.")


def download_release(release: SuiteRelease, target: Path) -> None:
    """Stream the official package without forwarding credentials or cookies."""
    import time
    from urllib.error import HTTPError
    from urllib.parse import urljoin, urlsplit
    from urllib.request import Request, build_opener
    from tools.upstream.upstream_lib import _NoRedirect

    allowed = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
               "github-releases.githubusercontent.com"}
    opener = build_opener(_NoRedirect())
    url = release.url
    deadline = time.monotonic() + 900
    for _ in range(6):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in allowed or parsed.username
                or parsed.password or parsed.port not in (None, 443)):
            raise ReleaseError("The release download redirect left official GitHub asset hosting.")
        try:
            response = opener.open(Request(url, headers={"User-Agent": "Q-PET-suite-update/1.0",
                                                       "Accept-Encoding": "identity"}), timeout=60)
        except HTTPError as error:
            if error.code in (301, 302, 303, 307, 308) and error.headers.get("Location"):
                url = urljoin(url, error.headers["Location"])
                continue
            raise ReleaseError(f"GitHub source download returned HTTP {error.code}.") from None
        with response:
            advertised = response.headers.get("Content-Length")
            if response.status != 200 or (advertised is not None and advertised != str(release.size)):
                raise ReleaseError("Source download response size does not match the release.")
            created = False
            digest = hashlib.sha256()
            total = 0
            try:
                with target.open("xb") as stream:
                    created = True
                    while data := response.read(1024 * 1024):
                        total += len(data)
                        if total > release.size or time.monotonic() >= deadline:
                            raise ReleaseError("Source download exceeded its size or time limit.")
                        digest.update(data)
                        stream.write(data)
                if total != release.size or digest.hexdigest() != release.sha256:
                    raise ReleaseError("Source download does not match the official size and SHA-256.")
            except BaseException:
                if created:
                    target.unlink(missing_ok=True)
                raise
        return
    raise ReleaseError("Source download exceeded GitHub's redirect limit.")


def staged_source(archive: Path, destination: Path, release: SuiteRelease, trusted_index: dict) -> None:
    """Extract verified release source to a fresh private destination.

    Git symlinks are materialized as ordinary Git-target placeholder files,
    matching release-source extraction on Windows; nothing is executable here.
    Caller owns the new destination and must discard it on failure.
    """
    import shutil

    verify_package(archive, release, trusted_index)
    with zipfile.ZipFile(archive) as package:
        entries = [entry for entry in package.infolist() if not entry.is_dir()]
        names = [entry.filename.removeprefix(PREFIX) for entry in entries]
        for name in names:
            windows_source_path(name)
        destination.mkdir()
        for entry, name in zip(entries, names):
            target = destination.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(entry) as origin, target.open("xb") as sink:
                shutil.copyfileobj(origin, sink, 1024 * 1024)
