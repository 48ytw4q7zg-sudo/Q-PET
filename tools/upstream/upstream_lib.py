"""Verified upstream snapshots and three-way source integration (stdlib + Git).

Only official, pinned sources are read. Imported code is never executed here.
The caller validates a candidate with the existing full Windows runtime CI.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import tomllib
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

STABLE = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
COMPONENT_IDS = frozenset(("llbot", "ntqq", "onebot11", "astrbot", "maibot", "maiOneBot"))
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
MAX_FILE = 128 * 1024 * 1024
API = "https://api.github.com/"
ALLOWED_HOSTS = frozenset(("api.github.com", "github.com", "codeload.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com", "github-releases.githubusercontent.com", "registry.npmjs.org", "pypi.org", "files.pythonhosted.org"))


class UpdateError(Exception):
    """A fixed diagnostic that never contains authentication headers."""


class Blocked(UpdateError):
    """A reviewable change the automatic importer must not guess about."""


class OfficialHTTPError(UpdateError):
    def __init__(self, status: int):
        self.status = status
        super().__init__(f"Official service returned HTTP {status}; no source was replaced.")


def stable_version(value: str) -> tuple[int, int, int] | None:
    match = STABLE.fullmatch(value) if isinstance(value, str) else None
    return tuple(map(int, match.groups())) if match else None


def version_text(value: str) -> str:
    parsed = stable_version(value)
    if parsed is None:
        raise Blocked("Upstream version is not a stable three-part release.")
    return ".".join(map(str, parsed))


def checked_sha(value: str) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise UpdateError("Upstream returned an invalid immutable commit/blob ID.")
    return value


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def safe_path(value: str) -> str:
    if (not isinstance(value, str) or not value or len(value) > 1024 or "\\" in value or ":" in value
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise Blocked("Source archive contains an unsafe path.")
    parts = PurePosixPath(value).parts
    if value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise Blocked("Source archive contains traversal or an absolute path.")
    for part in parts:
        if part.rstrip(". ") != part or part.casefold() == ".git" or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part):
            raise Blocked("Source path is not portable to Windows.")
    return value


def excluded(path: str, exclusions: list[str]) -> bool:
    return any(path == root or path.startswith(root + "/") for root in exclusions)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OfficialClient:
    """GitHub auth is sent only to api.github.com, never artifact redirects."""
    def __init__(self, cache: Path, token: str | None = None) -> None:
        self.cache = cache
        self.token = token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        self.opener = build_opener(_NoRedirect())

    def fetch(self, url: str, limit: int = MAX_ARCHIVE) -> bytes:
        current = url
        for _ in range(6):
            parsed = urlsplit(current)
            if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS or parsed.username or parsed.password or parsed.port not in (None, 443):
                raise UpdateError("Download URL is outside the official source/registry allowlist.")
            headers = {"User-Agent": "Q-PET-upstream-maintenance/1.0", "Accept-Encoding": "identity"}
            if parsed.hostname == "api.github.com":
                headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
                if self.token:
                    headers["Authorization"] = "Bearer " + self.token
            try:
                with self.opener.open(Request(current, headers=headers), timeout=60) as response:
                    if int(response.headers.get("Content-Length", "0")) > limit:
                        raise UpdateError("Official response exceeds the download size limit.")
                    data = response.read(limit + 1)
                    if len(data) > limit:
                        raise UpdateError("Official response exceeds the download size limit.")
                    return data
            except HTTPError as error:
                if error.code in (301, 302, 303, 307, 308) and error.headers.get("Location"):
                    current = urljoin(current, error.headers["Location"])
                    continue
                raise OfficialHTTPError(error.code) from None
            except (OSError, URLError, TimeoutError, ValueError):
                raise UpdateError("Official service could not be read; no source was replaced.") from None
        raise UpdateError("Official download exceeded the redirect limit.")

    def get_json(self, url: str) -> Any:
        try:
            return json.loads(self.fetch(url, 32 * 1024 * 1024))
        except (ValueError, UnicodeDecodeError):
            raise UpdateError("Official service returned invalid JSON.") from None

    def download(self, url: str, expected: str | None = None, algorithm: str = "sha256") -> tuple[bytes, str]:
        self.cache.mkdir(parents=True, exist_ok=True)
        target = self.cache / (hashlib.sha256(url.encode()).hexdigest() + ".bin")
        if target.is_symlink():
            raise UpdateError("Download cache contains an unsafe link.")
        data = target.read_bytes() if target.is_file() and target.stat().st_size <= MAX_ARCHIVE else self.fetch(url)
        digest = hashlib.new(algorithm, data).hexdigest()
        if expected and digest != expected.lower():
            raise UpdateError("Official artifact digest did not match registry/release metadata.")
        if not target.exists():
            with tempfile.NamedTemporaryFile(dir=self.cache, prefix=target.name + ".", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            try:
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return data, hashlib.sha256(data).hexdigest()


def resolve_tag(client: OfficialClient, repository: str, tag: str) -> str:
    ref = client.get_json(API + "repos/" + repository + "/git/ref/tags/" + quote(tag, safe=""))
    value = ref.get("object", {})
    for _ in range(8):
        ident = checked_sha(value.get("sha"))
        if value.get("type") == "commit":
            return ident
        if value.get("type") != "tag":
            raise UpdateError("Release tag does not resolve to a Git commit.")
        value = client.get_json(API + "repos/" + repository + "/git/tags/" + ident).get("object", {})
    raise UpdateError("Release tag nesting exceeds the supported depth.")


def paged(client: OfficialClient, repository: str, endpoint: str) -> list[dict]:
    rows = []
    for page in range(1, 11):
        result = client.get_json(API + f"repos/{repository}/{endpoint}?per_page=100&page={page}")
        if not isinstance(result, list):
            raise UpdateError("GitHub returned an unexpected release/tag list.")
        rows.extend(result)
        if len(result) < 100:
            return rows
    raise Blocked("More than 1000 upstream releases/tags require manual selection.")


def discover(client: OfficialClient, component_id: str, spec: dict, policy: dict) -> dict:
    repository = policy["repository"]
    release = None
    if policy["strategy"] == "npm-tags":
        package = policy["package"]
        metadata = client.get_json("https://registry.npmjs.org/" + quote(package, safe="@/"))
        names = [name for name, entry in metadata.get("versions", {}).items() if stable_version(name) is not None and not entry.get("deprecated")]
        if not names:
            raise UpdateError("npm has no supported stable version for a locked component.")
        latest = metadata.get("dist-tags", {}).get("latest")
        # Stable latest is authoritative. A prerelease advertised as latest
        # cannot hide the greatest actually published stable version.
        version = latest if latest in names else max(names, key=stable_version)
        tags = paged(client, repository, "tags")
        matches = [tag["name"] for tag in tags if stable_version(tag.get("name")) == stable_version(version)]
        if len(matches) != 1:
            raise Blocked("npm stable version does not have one unambiguous GitHub source tag.")
        tag = matches[0]
        release_url = "https://github.com/" + repository + "/tree/" + quote(tag, safe="")
    else:
        releases = paged(client, repository, "releases")
        stable = [item for item in releases if not item.get("draft") and not item.get("prerelease") and stable_version(item.get("tag_name")) is not None]
        if not stable:
            raise Blocked("Upstream has no stable GitHub release for the configured channel.")
        release = max(stable, key=lambda item: stable_version(item["tag_name"]))
        tag = release["tag_name"]
        version = version_text(tag)
        release_url = "https://github.com/" + repository + "/releases/tag/" + quote(tag, safe="")
    commit = resolve_tag(client, repository, tag)
    current = stable_version(spec["version"])
    candidate = stable_version(version)
    if current is None or candidate is None:
        raise UpdateError("Component lock has an invalid stable version.")
    if candidate < current:
        raise Blocked("Upstream stable channel is older than the pinned version; automatic downgrade refused.")
    if candidate == current and commit != spec["sourceCommit"]:
        raise Blocked("An existing release tag moved to another commit; automatic retag import refused.")
    return {"id": component_id, "repository": repository, "directory": policy["directory"],
            "currentVersion": spec["version"], "currentCommit": spec["sourceCommit"],
            "candidateVersion": version_text(version), "candidateCommit": commit,
            "tag": tag, "releaseUrl": release_url, "status": "available" if candidate > current else "current",
            **({"releaseId": release.get("id")} if release else {})}


# A tree is path -> (Git mode, exact blob bytes). Mode 120000 stores link text,
# which is identical in Windows placeholder checkouts and native Unix links.
Tree = dict[str, tuple[str, bytes]]


def validate_tree(tree: Tree) -> None:
    folded: dict[str, str] = {}
    total = 0
    if not tree or len(tree) > 50000:
        raise Blocked("Source snapshot is empty or contains too many files.")
    for path, (mode, data) in tree.items():
        safe_path(path)
        for count in range(1, len(path.split("/")) + 1):
            entry = "/".join(path.split("/")[:count])
            previous = folded.get(entry.casefold())
            if previous is not None and previous != entry:
                raise Blocked("Source contains a case-insensitive Windows path collision.")
            folded[entry.casefold()] = entry
        if path.casefold() in folded and folded[path.casefold()] != path:
            raise Blocked("Source contains a case-insensitive Windows path collision.")
        folded[path.casefold()] = path
        if mode not in ("100644", "100755", "120000") or path == ".gitmodules":
            raise Blocked("Submodules and unsupported Git entries cannot be vendored automatically.")
        if len(data) > MAX_FILE:
            raise Blocked("Source snapshot contains an oversized file.")
        total += len(data)
        for parent in PurePosixPath(path).parents:
            if str(parent) != "." and str(parent) in tree:
                raise Blocked("Source tree has a file/directory collision.")
    if total > MAX_EXPANDED:
        raise Blocked("Expanded source snapshot exceeds the size limit.")
    for path, (mode, payload) in tree.items():
        if mode != "120000":
            continue
        seen, current = set(), path
        while tree[current][0] == "120000":
            if current in seen or len(seen) > 32:
                raise Blocked("Source contains a cyclic symbolic link.")
            seen.add(current)
            try:
                target = tree[current][1].decode("utf-8")
            except UnicodeDecodeError:
                raise Blocked("Source link target is not UTF-8.") from None
            if not target or "\\" in target or ":" in target or target.startswith("/") or len(target) > 1024 or "\0" in target:
                raise Blocked("Source contains an unsafe symbolic link.")
            current = safe_path(posixpath.normpath(posixpath.join(posixpath.dirname(current), target)))
            if current not in tree:
                raise Blocked("Source link is dangling, external or points to a directory.")


def tree_digest(tree: Tree) -> str:
    digest = hashlib.sha256()
    for path in sorted(tree):
        mode, payload = tree[path]
        digest.update(mode.encode() + b"\0" + path.encode("utf-8") + b"\0" + hashlib.sha256(payload).digest())
    return digest.hexdigest()


def git_blob_sha(payload: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()


def exact_blob(client: OfficialClient, repository: str, expected_sha: str, exported: bytes | None = None) -> bytes:
    # GitHub archives can honor eol/export-subst/export-ignore attributes. The
    # import is the Git source, not the transformed archive. No normalization
    # is accepted unless its exact bytes reproduce the immutable blob ID.
    if exported is not None:
        for candidate in (exported, exported.replace(b"\r\n", b"\n")):
            if git_blob_sha(candidate) == expected_sha:
                return candidate
    value = client.get_json(API + f"repos/{repository}/git/blobs/{expected_sha}")
    if value.get("sha") != expected_sha or value.get("encoding") != "base64" or value.get("size", MAX_FILE + 1) > MAX_FILE:
        raise UpdateError("Immutable Git blob response did not match its source metadata.")
    try:
        payload = base64.b64decode("".join(value["content"].split()), validate=True)
    except (KeyError, ValueError):
        raise UpdateError("Immutable Git blob encoding is invalid.") from None
    if len(payload) != value.get("size") or git_blob_sha(payload) != expected_sha:
        raise UpdateError("Source bytes do not match the immutable Git tree blob.")
    return payload


def snapshot(client: OfficialClient, repository: str, commit: str, exclusions: list[str]) -> tuple[Tree, dict]:
    checked_sha(commit)
    commit_meta = client.get_json(API + f"repos/{repository}/git/commits/{commit}")
    if commit_meta.get("sha") != commit:
        raise UpdateError("GitHub commit lookup changed the immutable source commit.")
    root_sha = checked_sha(commit_meta.get("tree", {}).get("sha"))
    metadata = client.get_json(API + f"repos/{repository}/git/trees/{root_sha}?recursive=1")
    if metadata.get("sha") != root_sha or metadata.get("truncated"):
        raise Blocked("GitHub tree is truncated or does not match the immutable commit.")
    expected: dict[str, dict] = {}
    for item in metadata.get("tree", []):
        path = safe_path(item.get("path", ""))
        if excluded(path, exclusions) or item.get("type") == "tree":
            continue
        if item.get("type") != "blob" or item.get("mode") not in ("100644", "100755", "120000"):
            raise Blocked("Submodules or unsupported upstream Git entries require manual review.")
        checked_sha(item.get("sha"))
        expected[path] = item
    url = f"https://codeload.github.com/{repository}/zip/{commit}"
    archive, archive_sha = client.download(url)
    tree: Tree = {}
    prefix = repository.split("/")[-1] + "-" + commit + "/"
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            for entry in source.infolist():
                name = entry.filename
                if not name.startswith(prefix):
                    raise Blocked("Upstream archive root does not match its repository and immutable commit.")
                relative = name[len(prefix):].rstrip("/")
                if not relative:
                    continue
                safe_path(relative)
                if excluded(relative, exclusions) or entry.is_dir():
                    continue
                if relative in tree or relative not in expected:
                    raise Blocked("Upstream archive contains duplicate or unverified source entries.")
                if entry.file_size > MAX_FILE or entry.compress_size and entry.file_size > max(1024 * 1024, entry.compress_size * 500):
                    raise Blocked("Upstream archive entry exceeds expansion limits.")
                payload = source.read(entry)
                payload = exact_blob(client, repository, expected[relative]["sha"], payload)
                tree[relative] = (expected[relative]["mode"], payload)
    except zipfile.BadZipFile:
        raise UpdateError("Upstream source archive is not a valid ZIP.") from None
    for path in sorted(set(expected) - set(tree)):
        item = expected[path]
        tree[path] = item["mode"], exact_blob(client, repository, item["sha"])
    validate_tree(tree)
    return tree, {"sourceCommit": commit, "upstreamGitTree": root_sha, "sourceArchiveUrl": url,
                  "sourceArchiveSha256": archive_sha, "upstreamTreeSha256": tree_digest(tree), "files": len(tree)}


def git(repo: Path, *args: str, data: bytes | None = None, check: bool = True, isolated: bool = False) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if isolated:
        env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_AUTHOR_NAME": "Q-PET upstream merge", "GIT_AUTHOR_EMAIL": "upstream@q-pet.invalid",
                    "GIT_COMMITTER_NAME": "Q-PET upstream merge", "GIT_COMMITTER_EMAIL": "upstream@q-pet.invalid",
                    "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+0000"})
    result = subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=" + os.devnull,
                             "-c", "core.autocrlf=false", *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if check and result.returncode:
        raise UpdateError("Git operation failed (" + args[0] + "); no unverified source was installed.")
    return result


def read_git_tree(repo: Path, ref: str, prefix: str = "", *, isolated: bool = False) -> Tree:
    args = ("ls-tree", "-rz", "--full-tree", ref, "--", prefix) if prefix else ("ls-tree", "-rz", "--full-tree", ref)
    output = git(repo, *args, isolated=isolated).stdout
    entries = []
    for row in filter(None, output.split(b"\0")):
        detail, name = row.split(b"\t", 1)
        mode, kind, blob = detail.decode().split()
        path = name.decode("utf-8")
        if prefix:
            if not path.startswith(prefix + "/"):
                raise UpdateError("Git source prefix did not resolve to a directory.")
            path = path[len(prefix) + 1:]
        safe_path(path)
        if kind != "blob" or mode not in ("100644", "100755", "120000"):
            raise Blocked("Git source contains a submodule or unsupported entry.")
        entries.append((path, mode, blob))
    batch = git(repo, "cat-file", "--batch", data=("\n".join(row[2] for row in entries) + "\n").encode(), isolated=isolated).stdout if entries else b""
    tree: Tree = {}
    position = 0
    for path, mode, blob in entries:
        end = batch.find(b"\n", position)
        header = batch[position:end].decode().split()
        if len(header) != 3 or header[0] != blob or header[1] != "blob":
            raise UpdateError("Git blob batch did not match the requested source tree.")
        length = int(header[2]); position = end + 1
        tree[path] = mode, batch[position:position + length]
        position += length + 1
    validate_tree(tree)
    return tree


def merge_trees(base: Tree, local: Tree, incoming: Tree) -> Tree:
    """Use Git's actual rename/delete/content merge, never overwrite local edits."""
    for tree in (base, local, incoming):
        validate_tree(tree)
    with tempfile.TemporaryDirectory(prefix="qpet-merge-") as name:
        repository = Path(name)
        git(repository, "init", "--bare", "--quiet", isolated=True)
        stream = bytearray()
        for branch, tree in (("base", base), ("local", local), ("incoming", incoming)):
            stream.extend(f"commit refs/heads/{branch}\ncommitter Q-PET updater <upstream@q-pet.invalid> 946684800 +0000\ndata {len(branch)}\n{branch}\n".encode())
            if branch != "base":
                stream.extend(b"from refs/heads/base\n")
            stream.extend(b"deleteall\n")
            for path, (mode, payload) in sorted(tree.items()):
                stream.extend(f"M {mode} inline {json.dumps(path, ensure_ascii=False)}\ndata {len(payload)}\n".encode("utf-8"))
                stream.extend(payload + b"\n")
            stream.extend(b"\n")
        stream.extend(b"done\n")
        git(repository, "fast-import", "--quiet", data=bytes(stream), isolated=True)
        merged = git(repository, "merge-tree", "--write-tree", "refs/heads/local", "refs/heads/incoming", check=False, isolated=True)
        if merged.returncode == 1:
            raise Blocked("Three-way merge conflict: local edits overlap upstream changes/deletions; manual review required.")
        if merged.returncode:
            raise UpdateError("Git could not perform the three-way source merge.")
        tree_id = checked_sha(merged.stdout.splitlines()[0].decode())
        return read_git_tree(repository, tree_id, isolated=True)


def write_tree(tree: Tree, destination: Path) -> None:
    validate_tree(tree)
    if destination.exists() or destination.is_symlink():
        raise UpdateError("Source staging destination already exists.")
    destination.mkdir(parents=True)
    for path, (mode, payload) in sorted(tree.items()):
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000" and os.name != "nt":
            target.symlink_to(payload.decode("utf-8"))
        else:
            target.write_bytes(payload)
            if mode == "100755":
                target.chmod(0o755)


def stage_exact_tree(repo: Path, prefix: str, tree: Tree) -> None:
    """Stage verified bytes and Git modes without relying on host file modes."""
    safe_path(prefix)
    validate_tree(tree)
    # Upstream may track paths such as bin/ that the parent repository ignores.
    git(repo, "add", "--force", "--all", "--", prefix)
    indexed = {}
    for entry in git(repo, "ls-files", "--stage", "-z", "--", prefix).stdout.split(b"\0"):
        if not entry:
            continue
        details, name = entry.split(b"\t", 1)
        mode, blob, stage = details.decode().split()
        path = name.decode("utf-8")
        if stage != "0" or not path.startswith(prefix + "/"):
            raise UpdateError("The candidate index contains an unresolved source entry.")
        indexed[path[len(prefix) + 1:]] = mode, blob
    if set(indexed) != set(tree):
        raise Blocked("The staged source file list differs from the verified merged tree.")
    modes = bytearray()
    for path, (mode, payload) in sorted(tree.items()):
        staged_mode, blob = indexed[path]
        if blob != git_blob_sha(payload):
            # Git clean/eol attributes can otherwise transform bytes after
            # provenance was recorded. Do not label transformed source as the
            # exact verified merge or silently change its attributes to fit.
            raise Blocked("Git attributes changed verified source bytes while staging; review the source attributes explicitly.")
        if staged_mode != mode:
            modes.extend(f"{mode} {blob}\t{prefix}/{path}\0".encode("utf-8"))
    if modes:
        # Windows placeholders and core.filemode=false cannot represent all
        # Git modes on disk; the already verified blob remains unchanged.
        git(repo, "update-index", "-z", "--index-info", data=bytes(modes))
    # A clean index does not prove a fresh checkout has the same bytes:
    # text eol=crlf keeps an LF blob but rewrites it while checking out.
    # Export only the verified component paths into disposable directories.
    names = b"".join((prefix + "/" + path).encode("utf-8") + b"\0" for path in sorted(tree))
    for autocrlf in ("false", "true"):
        with tempfile.TemporaryDirectory(prefix="qpet-source-checkout-") as directory:
            destination = Path(directory)
            git(repo, "-c", "core.autocrlf=" + autocrlf, "checkout-index", "--prefix=" + destination.as_posix() + "/",
                "-z", "--stdin", data=names, isolated=True)
            for path, (mode, payload) in tree.items():
                checked = destination / prefix / path
                attributes = checked.lstat()
                if mode == "120000":
                    # Git for Windows can represent links as regular files
                    # containing the exact link target, as our ZIP verifier does.
                    if stat.S_ISLNK(attributes.st_mode):
                        actual = os.readlink(checked).encode("utf-8")
                    elif stat.S_ISREG(attributes.st_mode):
                        actual = checked.read_bytes()
                    else:
                        raise Blocked("Git checkout changed a verified source link type.")
                else:
                    if not stat.S_ISREG(attributes.st_mode):
                        raise Blocked("Git checkout changed a verified source file type.")
                    if os.name != "nt" and bool(attributes.st_mode & 0o111) != (mode == "100755"):
                        raise Blocked("Git checkout changed a verified source executable mode.")
                    actual = checked.read_bytes()
                if actual != payload:
                    raise Blocked("Git checkout changed verified source bytes; review the source attributes explicitly.")


def read_metadata(tree: Tree, path: str) -> dict:
    try:
        data = tree[path][1].decode("utf-8-sig")
        result = tomllib.loads(data) if path.endswith(".toml") else json.loads(data)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (KeyError, ValueError, UnicodeDecodeError):
        raise Blocked("Required upstream build metadata is missing or invalid.") from None


def license_contract(tree: Tree) -> dict:
    result = {path: hashlib.sha256(payload).hexdigest() for path, (_, payload) in tree.items()
              if re.match(r"(?i)^(licen[sc]e|copying|notice)(?:[._-].*)?$", PurePosixPath(path).name)}
    for path in ("package.json", "pyproject.toml", "_manifest.json"):
        if path not in tree:
            continue
        metadata = read_metadata(tree, path)
        result[path + ":license"] = (metadata.get("project", {}) if path.endswith("toml") else metadata).get("license")
    return result


def satisfies(version: str, expression: str) -> bool:
    """Conservative common Node/Python range evaluator; unknown syntax blocks."""
    actual = tuple(int(part) for part in version.split("."))
    actual = actual + (0,) * (3 - len(actual))
    if not isinstance(expression, str) or not expression.strip():
        return False
    for alternative in expression.split("||"):
        clauses = [clause for clause in re.split(r"[ ,]+", alternative.strip()) if clause]
        results = []
        for clause in clauses:
            match = re.fullmatch(r"(>=|<=|==|!=|>|<|=|\^|~)?(\d+(?:\.\d+){0,2})(?:\.(\*))?", clause)
            if not match:
                return False
            operator, raw, wildcard = match.groups()
            pieces = tuple(int(part) for part in raw.split("."))
            target = pieces + (0,) * (3 - len(pieces))
            if wildcard:
                if operator not in (None, "=", "==", "!="):
                    return False
                match_value = actual[:len(pieces)] == pieces
                results.append(not match_value if operator == "!=" else match_value)
            elif operator in (None, "=", "=="):
                results.append(actual == target)
            elif operator == "!=":
                results.append(actual != target)
            elif operator == ">=":
                results.append(actual >= target)
            elif operator == "<=":
                results.append(actual <= target)
            elif operator == ">":
                results.append(actual > target)
            elif operator == "<":
                results.append(actual < target)
            elif operator == "^":
                upper = (target[0] + 1, 0, 0) if target[0] else ((0, target[1] + 1, 0) if target[1] else (0, 0, target[2] + 1))
                results.append(target <= actual < upper)
            else:
                upper = (target[0] + 1, 0, 0) if len(pieces) == 1 else (target[0], target[1] + 1, 0)
                results.append(target <= actual < upper)
        if results and all(results):
            return True
    return False


def require_manifest_compatibility(manifest: dict, host_version: str, sdk_version: str) -> None:
    for field, actual in (("host_application", host_version), ("sdk", sdk_version)):
        bounds = manifest.get(field, {})
        lower, upper = stable_version(bounds.get("min_version")), stable_version(bounds.get("max_version"))
        current = stable_version(actual)
        if lower is None or upper is None or current is None or not lower <= current <= upper:
            raise Blocked("MaiBot or its pinned plugin SDK is outside an adapter/bridge compatibility range.")


def check_compatibility(component_id: str, policy: dict, lock: dict, old: Tree, incoming: Tree,
                        row: dict, proposed_versions: dict[str, str]) -> None:
    version = stable_version(row["candidateVersion"])
    if version is None or version[0] != policy["allowedMajor"]:
        raise Blocked("A new upstream major version requires explicit integration review.")
    if license_contract(old) != license_contract(incoming):
        raise Blocked("Upstream license/notice content or declaration changed; explicit review is required.")
    bootstrap = lock["bootstrap"]
    if component_id in ("llbot", "ntqq", "onebot11"):
        old_meta, meta = read_metadata(old, "package.json"), read_metadata(incoming, "package.json")
        node = lock["dependencies"]["node"].get("version", "")
        if stable_version(node) is None or not satisfies(node, meta.get("engines", {}).get("node", "")):
            raise Blocked("Upstream Node requirement is not compatible with the exact pinned Node version.")
        manager = meta.get("packageManager")
        if manager != old_meta.get("packageManager") or component_id == "llbot" and manager != "yarn@" + bootstrap["yarn"]["version"]:
            raise Blocked("Upstream package manager changed; update the source builder explicitly.")
        required = ("build", "build-webui") if component_id == "llbot" else ("check", "build")
        if any(name not in meta.get("scripts", {}) for name in required):
            raise Blocked("Required upstream source build commands changed.")
        if component_id != "llbot" and meta.get("version") != row["candidateVersion"]:
            raise Blocked("npm plugin source version does not match its release tag.")
    if component_id in ("astrbot", "maibot"):
        old_meta, meta = read_metadata(old, "pyproject.toml"), read_metadata(incoming, "pyproject.toml")
        project = meta.get("project", {})
        if project.get("version") != row["candidateVersion"]:
            raise Blocked("Python source version does not match its release tag.")
        if not satisfies(lock["components"][component_id]["python"], project.get("requires-python", "")):
            raise Blocked("Upstream Python requirement is incompatible with the pinned runtime.")
        if old_meta.get("build-system") != meta.get("build-system"):
            raise Blocked("Upstream Python build system changed; source-builder review is required.")
        if "dashboard/package.json" not in incoming:
            raise Blocked("Upstream no longer contains the required dashboard source.")
        if component_id == "maibot":
            requirements = [value for value in project.get("dependencies", []) if value.lower().startswith("maibot-plugin-sdk")]
            if len(requirements) != 1 or not satisfies(bootstrap["maiPluginSdk"]["version"], requirements[0][len("maibot-plugin-sdk"):]):
                raise Blocked("Upstream MaiBot SDK requirement changed beyond the pinned integration SDK.")
            for path in (".github/workflows/publish-webui-dist.yml", ".github/workflows/prepare-main-release.yml"):
                before = re.findall(rb"bun-version:\s*[\"']?([\d.]+)", old.get(path, ("", b""))[1])
                after = re.findall(rb"bun-version:\s*[\"']?([\d.]+)", incoming.get(path, ("", b""))[1])
                if before != after or any(value.decode() != bootstrap["bun"]["version"] for value in after):
                    raise Blocked("Upstream Bun source-build contract changed.")
        else:
            path = ".github/workflows/release.yml"
            pattern = rb"pnpm/action-setup[^\n]*\n\s*with:\s*\n\s*version:\s*[\"']?([\d.]+)"
            before = re.findall(pattern, old.get(path, ("", b""))[1])
            after = re.findall(pattern, incoming.get(path, ("", b""))[1])
            if not after or before != after or any(value.decode() != bootstrap["pnpm"]["version"] for value in after):
                raise Blocked("Upstream pnpm source-build contract changed.")
    if component_id == "maiOneBot":
        manifest = read_metadata(incoming, "_manifest.json")
        if manifest.get("version") != row["candidateVersion"]:
            raise Blocked("MaiBot adapter manifest does not match its release tag.")
        require_manifest_compatibility(manifest, proposed_versions["maibot"], bootstrap["maiPluginSdk"]["version"])


def verified_artifact(client: OfficialClient, url: str, filename: str, kind: str, digest: str | None = None,
                      *, algorithm: str = "sha256") -> dict:
    if safe_path(filename) != PurePosixPath(filename).name:
        raise UpdateError("Official artifact has an invalid filename.")
    _, sha256 = client.download(url, digest, algorithm)
    return {"url": url, "sha256": sha256, "kind": kind, "filename": filename}


def github_npm_artifact(client: OfficialClient, policy: dict, row: dict, incoming: Tree) -> tuple[dict, dict, str]:
    """Explicit NTQQ official-release channel when that version is absent on npm."""
    fallback = policy["releaseFallback"]
    metadata_url = API + "repos/" + policy["repository"] + "/releases/tags/" + quote(row["tag"], safe="")
    release = client.get_json(metadata_url)
    if release.get("id") != row.get("releaseId") or release.get("tag_name") != row["tag"] or release.get("draft") or release.get("prerelease"):
        raise UpdateError("Official npm fallback release identity changed.")
    if resolve_tag(client, policy["repository"], row["tag"]) != row["candidateCommit"]:
        raise Blocked("Official npm fallback release tag does not match its immutable source commit.")
    filename = fallback["assetNameTemplate"].replace("{version}", row["candidateVersion"])
    def asset(name: str) -> dict:
        matches = [entry for entry in release.get("assets", []) if entry.get("name") == name and entry.get("state", "uploaded") == "uploaded"]
        if len(matches) != 1 or not re.fullmatch(r"sha256:[0-9a-f]{64}", matches[0].get("digest", "") or ""):
            raise Blocked("Official npm fallback is missing its required uniquely SHA-256 verified assets.")
        return matches[0]
    declaration_asset = asset(fallback["sourceManifestAsset"])
    if declaration_asset.get("size", 0) > 64 * 1024:
        raise UpdateError("Official npm source declaration exceeds its size limit.")
    declaration_bytes, declaration_hash = client.download(declaration_asset["browser_download_url"], declaration_asset["digest"][7:])
    if len(declaration_bytes) > 64 * 1024:
        raise UpdateError("Official npm source declaration exceeds its size limit.")
    try:
        declaration = json.loads(declaration_bytes)
    except ValueError:
        raise UpdateError("Official npm source declaration is invalid JSON.") from None
    source_package = read_metadata(incoming, "package.json")
    github = declaration.get("github", {})
    if declaration.get("name") != policy["package"] or declaration.get("version") != row["candidateVersion"] or source_package.get("name") != policy["package"] or source_package.get("version") != row["candidateVersion"] or github.get("tag") != row["tag"] or github.get("asset") != filename:
        raise Blocked("Official npm source declaration does not match the selected package, tag and source.")
    if github.get("commit") and github["commit"] != row["candidateCommit"]:
        raise Blocked("Official npm source declaration names a different source commit.")
    integrity = github.get("integrity", "")
    if not re.fullmatch(r"sha512-[A-Za-z0-9+/]+=*", integrity):
        raise UpdateError("Official npm source declaration has no supported SHA-512 integrity proof.")
    try:
        sha512 = base64.b64decode(integrity[7:], validate=True)
    except ValueError:
        raise UpdateError("Official npm source integrity encoding is invalid.") from None
    if len(sha512) != 64:
        raise UpdateError("Official npm source integrity has an invalid SHA-512 length.")
    package_asset = asset(filename)
    payload, sha256 = client.download(package_asset["browser_download_url"], package_asset["digest"][7:])
    if hashlib.sha512(payload).digest() != sha512:
        raise UpdateError("Official npm artifact does not match its source declaration integrity.")
    # Read, never extract or run, package metadata. The installer's archive
    # validation remains responsible for complete runtime extraction.
    try:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            members, expanded = [], 0
            for count, entry in enumerate(archive):
                expanded += entry.size
                if count > 50000 or expanded > MAX_EXPANDED or entry.size > MAX_FILE:
                    raise UpdateError("Official npm artifact exceeds archive expansion limits.")
                if entry.name == "package/package.json":
                    members.append(entry)
            if len(members) != 1 or not members[0].isfile() or members[0].size > 1024 * 1024:
                raise UpdateError("Official npm artifact lacks one bounded package.json.")
            stream = archive.extractfile(members[0])
            package = json.load(stream) if stream is not None else {}
    except (tarfile.TarError, OSError, ValueError):
        raise UpdateError("Official npm artifact package metadata is invalid.") from None
    if package.get("name") != policy["package"] or package.get("version") != row["candidateVersion"]:
        raise Blocked("Official npm artifact package identity differs from its source release.")
    artifact = {"url": package_asset["browser_download_url"], "sha256": sha256, "kind": "tgz", "filename": filename, "integrity": integrity, "source": "github-release"}
    manifest = {"url": declaration_asset["browser_download_url"], "sha256": declaration_hash, "filename": declaration_asset["name"],
                "sourceCommitBinding": "verified-release-tag", "tag": row["tag"], "sourceCommit": row["candidateCommit"]}
    return artifact, manifest, metadata_url


def rebuild_component_lock(client: OfficialClient, current: dict, policy: dict, row: dict,
                           provenance: dict, incoming: Tree) -> dict:
    spec = copy.deepcopy(current)
    version, commit = row["candidateVersion"], row["candidateCommit"]
    spec.update({"version": version, "sourceCommit": commit, "sourceArchiveUrl": provenance["sourceArchiveUrl"], "releaseUrl": row["releaseUrl"]})
    spec["license"]["sourceUrl"] = spec["license"]["sourceUrl"].replace(current["sourceCommit"], commit)
    strategy = policy["artifactStrategy"]
    if strategy == "github-asset":
        metadata = client.get_json(API + "repos/" + policy["repository"] + "/releases/tags/" + quote(row["tag"], safe=""))
        if metadata.get("id") != row.get("releaseId") or metadata.get("tag_name") != row["tag"] or metadata.get("draft") or metadata.get("prerelease"):
            raise UpdateError("Release identity changed while preparing the update.")
        assets = [entry for entry in metadata.get("assets", []) if entry.get("name") == policy["assetName"] and entry.get("state", "uploaded") == "uploaded"]
        if len(assets) != 1:
            raise Blocked("Stable release does not contain exactly one required Windows artifact.")
        asset = assets[0]
        digest = asset.get("digest", "") or ""
        if digest and not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise UpdateError("GitHub release asset advertised an unsupported digest.")
        spec["artifact"] = verified_artifact(client, asset["browser_download_url"], asset["name"], "zip", digest.removeprefix("sha256:") or None)
    elif strategy == "npm":
        metadata_url = "https://registry.npmjs.org/" + quote(policy["package"], safe="@/") + "/" + version
        try:
            metadata = client.get_json(metadata_url)
        except OfficialHTTPError as error:
            if error.status != 404 or not policy.get("releaseFallback"):
                raise
            spec["artifact"], spec["sourceManifest"], spec["metadataUrl"] = github_npm_artifact(client, policy, row, incoming)
            return spec
        if metadata.get("version") != version or metadata.get("name") != policy["package"]:
            raise UpdateError("npm metadata does not match the requested component/version.")
        spec.pop("sourceManifest", None)
        if metadata.get("gitHead") and metadata["gitHead"] != commit:
            raise Blocked("npm package gitHead does not match its immutable GitHub release source.")
        integrity = metadata.get("dist", {}).get("integrity", "")
        if not re.fullmatch(r"sha512-[A-Za-z0-9+/]+=*", integrity):
            raise UpdateError("npm artifact has no supported SHA-512 integrity proof.")
        try:
            digest = base64.b64decode(integrity[7:], validate=True)
        except ValueError:
            raise UpdateError("npm integrity encoding is invalid.") from None
        if len(digest) != 64:
            raise UpdateError("npm integrity has an invalid SHA-512 length.")
        url = metadata["dist"]["tarball"]
        spec["artifact"] = verified_artifact(client, url, urlsplit(url).path.rsplit("/", 1)[-1], "tgz", digest.hex(), algorithm="sha512")
        spec["artifact"]["integrity"] = integrity
        spec["metadataUrl"] = metadata_url
    elif strategy == "pypi":
        metadata_url = "https://pypi.org/pypi/" + policy["package"] + "/" + version + "/json"
        metadata = client.get_json(metadata_url)
        if metadata.get("info", {}).get("version") != version or metadata.get("info", {}).get("name", "").lower() != policy["package"].lower():
            raise UpdateError("PyPI metadata does not match the requested component/version.")
        for field, package_type, suffix, kind in (("artifact", "bdist_wheel", "-py3-none-any.whl", "wheel"), ("sourceArtifact", "sdist", ".tar.gz", "sdist")):
            matches = [entry for entry in metadata.get("urls", []) if entry.get("packagetype") == package_type and entry.get("filename", "").endswith(suffix) and not entry.get("yanked")]
            if len(matches) != 1:
                raise Blocked("PyPI release does not have one unambiguous required wheel/source distribution.")
            entry = matches[0]
            digest = entry.get("digests", {}).get("sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise UpdateError("PyPI artifact has no valid SHA-256 proof.")
            spec[field] = verified_artifact(client, entry["url"], entry["filename"], kind, digest)
        spec["metadataUrl"] = metadata_url
    elif strategy == "source-archive":
        spec["commit"] = commit
        basename = policy["repository"].split("/")[-1]
        spec["archiveRoot"] = basename + "-" + commit
        spec["artifact"] = {"url": provenance["sourceArchiveUrl"], "sha256": provenance["sourceArchiveSha256"], "kind": "zip", "filename": basename + "-" + commit[:8] + ".zip"}
        manifest = read_metadata(incoming, "_manifest.json")
        bounds = manifest["host_application"]
        spec["compatibility"] = {"maibotMin": bounds["min_version"], "maibotMax": bounds["max_version"]}
    else:
        raise UpdateError("Unknown artifact strategy in the maintenance policy.")
    return spec
