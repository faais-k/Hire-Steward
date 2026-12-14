"""Read a bounded, commit-pinned file from an approved public GitHub repository."""

import base64
import binascii
from dataclasses import dataclass
from hashlib import sha1
import json
import os
import re
from urllib.parse import quote

from pydantic import SecretStr

import httpx

from backend.app.domain.candidate_evidence import CandidateEvidenceError, GitHubEvidenceSource, is_quarantined_evidence_name


REPOSITORY_PATTERN = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}"
COMMIT_SHA_PATTERN = r"[0-9a-f]{40}"
_README_PATH = re.compile(r"(?:(?:docs|\.github)/)?readme(?:\.(?:md|markdown|txt))?", re.IGNORECASE | re.ASCII)
_MAX_README_BYTES = 64 * 1024
_MAX_RESPONSE_BYTES = 128 * 1024


def _selected_path(path: str) -> bool:
    parts = path.split("/")
    return (len(path) <= 180 and len(parts) <= 4 and all(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", part) and not part.endswith(".")
        and not re.search(r"(?:^|[_.-])(?:secrets?|tokens?|credentials?|passwords?|node_modules|vendor|private|build|dist|env)(?:$|[_.-])", part, re.I)
        for part in parts
    ) and not is_quarantined_evidence_name(path)
        and parts[-1].lower().endswith((".md", ".txt", ".toml", ".json", ".py", ".ts", ".tsx", ".yml", ".yaml")))


def canonical_github_source(repository: str, commit: str, path: str) -> GitHubEvidenceSource | None:
    if (not re.fullmatch(REPOSITORY_PATTERN, repository) or repository.rsplit("/", 1)[1] in {".", ".."}
            or is_quarantined_evidence_name(repository) or not re.fullmatch(COMMIT_SHA_PATTERN, commit)
            or not (_README_PATH.fullmatch(path) or _selected_path(path))):
        return None
    return {
        "repository": repository, "commit_sha": commit, "path": path,
        "source_url": f"https://github.com/{repository}/blob/{commit}/{quote(path)}",
    }


def configured_github_repositories() -> tuple[str, ...]:
    repositories: dict[str, str] = {}
    for item in os.getenv("EVIDENCE_GITHUB_REPOSITORIES", "").split(","):
        name = item.strip()
        if (re.fullmatch(REPOSITORY_PATTERN, name) and name.rsplit("/", 1)[1] not in {".", ".."}
                and not is_quarantined_evidence_name(name)):
            repositories.setdefault(name.lower(), name)
    return tuple(repositories.values())


def configured_github_files() -> dict[str, list[str]]:
    owners = {name.lower(): name for name in configured_github_repositories()}
    files: dict[str, list[str]] = {}
    for value in os.getenv("EVIDENCE_GITHUB_FILES", "").split(",")[:64]:
        repo, _, path = value.strip().partition(":")
        if repo.lower() in owners and _selected_path(path):
            paths = files.setdefault(owners[repo.lower()], [])
            if path not in paths:
                paths.append(path)
    return files


@dataclass(frozen=True)
class GitHubReadme:
    source: GitHubEvidenceSource
    body: bytes

    @property
    def filename(self) -> str:
        name = self.source["path"].rsplit("/", 1)[-1]
        if name.lower().endswith((".md", ".txt")):
            return name
        if _README_PATH.fullmatch(self.source["path"]):
            return name.split(".", 1)[0] + ".md"
        return name + ".txt"


def registered_github_selection(repository: str, paths: list[str]) -> str:
    """Normalize a candidate-approved owner/repository and exact paths."""
    repository = repository.strip()
    if (not re.fullmatch(REPOSITORY_PATTERN, repository) or repository.rsplit("/", 1)[1] in {".", ".."}
            or is_quarantined_evidence_name(repository)):
        raise CandidateEvidenceError("GITHUB_REPOSITORY_INVALID", 422)
    if not 1 <= len(paths) <= 5 or len(set(paths)) != len(paths) or not all(
        _README_PATH.fullmatch(path) or _selected_path(path) for path in paths
    ):
        raise CandidateEvidenceError("GITHUB_FILE_SELECTION_INVALID", 422)
    return repository


def private_repository_token(repository: str) -> SecretStr:
    allowed = {name.strip().casefold() for name in os.getenv("EVIDENCE_GITHUB_PRIVATE_REPOSITORIES", "").split(",")}
    value = os.getenv("EVIDENCE_GITHUB_PRIVATE_TOKEN", "").strip()
    if repository.casefold() not in allowed or not re.fullmatch(r"github_pat_[0-9A-Za-z_]{32,250}", value):
        raise CandidateEvidenceError("GITHUB_PRIVATE_AUTHORIZATION_REQUIRED", 403)
    return SecretStr(value)


@dataclass(frozen=True)
class GitHubRevision:
    commit: str
    # None means the authorized default branch did not change.
    files: dict[str, bytes] | None


class GitHubEvidenceClient:
    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self.transport = transport

    def read_readme(self, repository: str, expected_commit: str | None = None, *, path: str | None = None) -> GitHubReadme:
        canonical = next((name for name in configured_github_repositories() if name.lower() == repository.lower()), None)
        if canonical is None:
            raise CandidateEvidenceError("GITHUB_REPOSITORY_NOT_ALLOWED", 403)
        if path is not None and path not in configured_github_files().get(canonical, []):
            raise CandidateEvidenceError("GITHUB_FILE_NOT_ALLOWED", 403)

        root = f"/repos/{canonical}"
        with httpx.Client(
            base_url="https://api.github.com", follow_redirects=False, trust_env=False, timeout=5,
            headers={"Accept": "application/vnd.github+json", "Accept-Encoding": "identity", "User-Agent": "hire-steward"},
            transport=self.transport,
        ) as client:
            metadata = self._read_json(client, root)
            if (not isinstance(metadata, dict) or not isinstance(metadata.get("full_name"), str)
                    or metadata["full_name"].lower() != canonical.lower() or metadata.get("private") is not False
                    or metadata.get("visibility") != "public"):
                raise CandidateEvidenceError("GITHUB_REPOSITORY_NOT_PUBLIC", 403)
            commits = self._read_json(client, f"{root}/commits", {"per_page": "1"})
            commit = commits[0].get("sha") if isinstance(commits, list) and commits and isinstance(commits[0], dict) else None
            if not isinstance(commit, str) or not re.fullmatch(COMMIT_SHA_PATTERN, commit):
                raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
            if expected_commit is not None and expected_commit != commit:
                raise CandidateEvidenceError("GITHUB_PREVIEW_CHANGED", 409)
            if path is not None:
                source = canonical_github_source(canonical, commit, path)
                assert source is not None
                body = self._read_tree_file(client, root, commits[0], path)
                return GitHubReadme(source, body)
            readme = self._read_json(client, f"{root}/readme", {"ref": commit})

        path = readme.get("path") if isinstance(readme, dict) else None
        source = canonical_github_source(canonical, commit, path) if isinstance(path, str) and _README_PATH.fullmatch(path) else None
        if source is None:
            raise CandidateEvidenceError("GITHUB_README_UNSUPPORTED", 422)
        size, content = readme.get("size"), readme.get("content")
        if (type(size) is not int or not 0 < size <= _MAX_README_BYTES or readme.get("encoding") != "base64"
                or readme.get("type") != "file" or not isinstance(content, str)):
            raise CandidateEvidenceError("GITHUB_README_UNSUPPORTED", 422)
        try:
            body = base64.b64decode(content.replace("\n", "").replace("\r", ""), validate=True)
            decoded = body.decode("utf-8")
        except (ValueError, binascii.Error):
            raise CandidateEvidenceError("GITHUB_README_UNSUPPORTED", 422) from None
        if len(body) != size or not decoded.strip() or "\x00" in decoded:
            raise CandidateEvidenceError("GITHUB_README_UNSUPPORTED", 422)
        return GitHubReadme(source, body)

    def read_registered_revision(
        self, repository: str, paths: list[str], *, private: bool, previous: str | None,
    ) -> GitHubRevision:
        repository = registered_github_selection(repository, paths)
        headers = {"Accept": "application/vnd.github+json", "Accept-Encoding": "identity", "User-Agent": "hire-steward"}
        if private:
            secret = private_repository_token(repository)
            headers["Authorization"] = f"Bearer {secret.get_secret_value()}"
        root = f"/repos/{repository}"
        with httpx.Client(
            base_url="https://api.github.com", follow_redirects=False, trust_env=False,
            timeout=5, headers=headers, transport=self.transport,
        ) as client:
            metadata = self._read_json(client, root)
            if (not isinstance(metadata, dict) or not isinstance(metadata.get("full_name"), str)
                    or metadata["full_name"].casefold() != repository.casefold()
                    or metadata.get("private") is not private
                    or metadata.get("visibility") != ("private" if private else "public")):
                raise CandidateEvidenceError("GITHUB_VISIBILITY_NOT_AUTHORIZED", 403)
            commits = self._read_json(client, f"{root}/commits", {"per_page": "1"})
            latest = commits[0] if isinstance(commits, list) and commits and isinstance(commits[0], dict) else {}
            commit = latest.get("sha")
            if not isinstance(commit, str) or not re.fullmatch(COMMIT_SHA_PATTERN, commit):
                raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
            if previous == commit:
                return GitHubRevision(commit, None)
            files: dict[str, bytes] = {}
            for path in paths:
                try:
                    files[path] = self._read_tree_file(client, root, latest, path, missing_code="GITHUB_SELECTED_FILE_REMOVED")
                except CandidateEvidenceError as error:
                    if error.code != "GITHUB_SELECTED_FILE_REMOVED":
                        raise
            return GitHubRevision(commit, files)

    def _read_tree_file(
        self, client: httpx.Client, root: str, selected_commit: dict, path: str,
        *, missing_code: str = "GITHUB_EVIDENCE_NOT_FOUND",
    ) -> bytes:
        commit = selected_commit.get("commit")
        tree = commit.get("tree") if isinstance(commit, dict) else None
        oid = tree.get("sha") if isinstance(tree, dict) else None
        parts = path.split("/")
        for index, part in enumerate(parts):
            if not isinstance(oid, str) or not re.fullmatch(COMMIT_SHA_PATTERN, oid):
                raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
            tree_data = self._read_json(client, f"{root}/git/trees/{oid}")
            entries = tree_data.get("tree") if isinstance(tree_data, dict) and tree_data.get("sha") == oid and tree_data.get("truncated") is False else None
            if not isinstance(entries, list):
                raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
            matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("path") == part]
            if not matches:
                raise CandidateEvidenceError(missing_code, 404)
            if len(matches) != 1:
                raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
            entry = matches[0]
            allowed = {("040000", "tree")} if index < len(parts) - 1 else {("100644", "blob"), ("100755", "blob")}
            if (entry.get("mode"), entry.get("type")) not in allowed:
                raise CandidateEvidenceError("GITHUB_FILE_UNSUPPORTED", 422)
            oid = entry.get("sha")
        size = entry.get("size")
        if not isinstance(oid, str) or not re.fullmatch(COMMIT_SHA_PATTERN, oid) or type(size) is not int or not 0 < size <= _MAX_README_BYTES:
            raise CandidateEvidenceError("GITHUB_FILE_UNSUPPORTED", 422)
        blob = self._read_json(client, f"{root}/git/blobs/{oid}")
        if (not isinstance(blob, dict) or blob.get("sha") != oid or blob.get("size") != size
                or blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str)):
            raise CandidateEvidenceError("GITHUB_FILE_UNSUPPORTED", 422)
        try:
            body = base64.b64decode(blob["content"].replace("\n", "").replace("\r", ""), validate=True)
            content = body.decode("utf-8")
        except (ValueError, binascii.Error):
            raise CandidateEvidenceError("GITHUB_FILE_UNSUPPORTED", 422) from None
        if (len(body) != size or not content.strip() or "\x00" in content or content.startswith("version https://git-lfs.github.com/spec/")
                or sha1(f"blob {size}\0".encode() + body, usedforsecurity=False).hexdigest() != oid):
            raise CandidateEvidenceError("GITHUB_FILE_UNSUPPORTED", 422)
        return body

    @staticmethod
    def _read_json(client: httpx.Client, path: str, params: dict[str, str] | None = None) -> object:
        client.cookies.clear()
        try:
            with client.stream("GET", path, params=params) as response:
                if response.status_code == 404:
                    raise CandidateEvidenceError("GITHUB_EVIDENCE_NOT_FOUND", 404)
                if response.status_code == 429 or (response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0"):
                    raise CandidateEvidenceError("GITHUB_RATE_LIMITED", 429)
                if response.status_code != 200 or response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=16 * 1024):
                    if len(content) + len(chunk) > _MAX_RESPONSE_BYTES:
                        raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502)
                    content.extend(chunk)
                return json.loads(content)
        except (httpx.HTTPError, ValueError, RecursionError):
            raise CandidateEvidenceError("GITHUB_EVIDENCE_UNAVAILABLE", 502) from None
