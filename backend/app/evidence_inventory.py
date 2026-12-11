"""Inspect explicitly selected personal project evidence without importing it."""

import argparse
from collections import Counter, deque
from collections.abc import Sequence
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from typing import BinaryIO, Literal, TypedDict

from backend.app.domain.candidate_evidence import is_quarantined_evidence_name
from backend.app.services.document_parser import ALLOWED_EXTENSIONS, MAX_DOCUMENT_SIZE_BYTES


MANIFEST_FORMAT = "hire-steward-evidence-inventory-v2"
_LEGACY_MANIFEST_FORMAT = "hire-steward-evidence-inventory-v1"
MAX_DEPTH = 8
MAX_ENTRIES = 5_000
MAX_FILES = 300
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
_EXCLUDED_WORDS = frozenset({
    "archive", "archived", "archives", "artifact", "artifacts", "backup", "backups", "brave", "browser", "build", "cache",
    "chrome", "chromium", "company", "confidential", "corporate", "coverage", "dependency", "dependencies", "dist", "edge",
    "employer", "firefox", "fixtures", "generated", "logs", "out", "playwright", "private", "proprietary", "pycache",
    "quarantine", "scratch", "secret", "secrets", "target", "tests", "tmp", "vendor", "venv", "work", "workreport", "workreports",
})
_EXCLUDED_NAMES = frozenset({
    "bowercomponents", "evidencestorage", "nodemodules", "referencerepos", "sitepackages", "testreports", "testresults",
})
_SENSITIVE_WORDS = frozenset({"credential", "credentials", "password", "passwords", "keyring", "keychain", "token", "tokens"})
_EVIDENCE_WORDS = frozenset({
    "resume", "résumé", "cv", "certificate", "certification", "certified", "diploma", "degree", "transcript",
})
_TECHNICAL_WORDS = frozenset({
    "readme", "architecture", "design", "requirements", "spec", "specification", "runbook", "whitepaper", "documentation",
})


class Candidate(TypedDict):
    path: str
    bytes: int
    sha256: str
    change: Literal["new", "current", "changed"]
    duplicate: bool


class Summary(TypedDict):
    entries_examined: int
    candidates: int
    bytes_hashed: int
    new: int
    current: int
    changed: int
    removed: int | None
    duplicate_candidates: int
    unavailable: int
    complete: bool
    limits_reached: list[str]


class Preview(TypedDict):
    format: str
    root_fingerprint: str
    segment: str
    shallow: bool
    summary: Summary
    candidates: list[Candidate]
    removed_paths: list[str] | None


def _words(name: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", name.casefold()))


def _excluded(name: str) -> bool:
    words = _words(name)
    compact_name = re.sub(r"[^a-z]", "", name.casefold())
    return bool(
        name.startswith((".", "~$")) or name.endswith((".", " ")) or ":" in name or "\\" in name
        or compact_name in _EXCLUDED_NAMES or is_quarantined_evidence_name(name)
        or words & (_EXCLUDED_WORDS | _SENSITIVE_WORDS)
        or {"api", "key"} <= words or {"api", "keys"} <= words
    )


def _eligible_document(path: Path) -> bool:
    if path.suffix.casefold() not in ALLOWED_EXTENSIONS:
        return False
    words = _words(path.stem)
    return bool(
        words & (_EVIDENCE_WORDS | _TECHNICAL_WORDS)
        or "technical" in words and words & {"document", "doc", "notes", "report", "manual"}
        or "project" in words and words & {"report", "summary", "portfolio", "proposal"}
        or {"implementation", "plan"} <= words
    )


def _unlinked(info: os.stat_result) -> bool:
    return not (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _visible(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return not attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)


def _local_absolute(path: Path) -> Path:
    absolute = Path(os.path.abspath(path))
    if str(absolute).startswith(("\\\\", "//")) or any(":" in part for part in absolute.parts[1:]):
        raise ValueError("NONLOCAL_PATH")
    if any(_excluded(part) for part in absolute.parts[1:]):
        raise ValueError("EXCLUDED_PATH")
    return absolute


def _check_directories(path: Path) -> None:
    for directory in (*reversed(path.parents), path):
        info = directory.lstat()
        if not _unlinked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("LINKED_OR_INVALID_DIRECTORY")


def _relative_selection(name: str) -> PurePosixPath:
    relative = PurePosixPath(name)
    if (
        not relative.parts or relative.is_absolute() or relative.as_posix() != name
        or "\x00" in name or any(_excluded(part) for part in relative.parts)
    ):
        raise ValueError("INVALID_SELECTION")
    return relative


def _selected_directory(root: Path, relative: PurePosixPath) -> Path:
    directory = root
    for part in relative.parts:
        directory /= part
        info = directory.lstat()
        if not _unlinked(info) or not stat.S_ISDIR(info.st_mode) or not _visible(info):
            raise ValueError("LINKED_OR_INVALID_DIRECTORY")
    return directory


def _project_scope(root: Path, segment: str | None) -> tuple[Path, PurePosixPath, str]:
    root = _local_absolute(root)
    _check_directories(root)
    scope = _relative_selection(segment) if segment is not None else PurePosixPath()
    fingerprint = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()
    return root, scope, fingerprint


def _regular_file(info: os.stat_result) -> bool:
    return _unlinked(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and _visible(info)


def _same_file(left: os.stat_result, right: os.stat_result) -> bool:
    return os.path.samestat(left, right) and left.st_size == right.st_size and left.st_mtime_ns == right.st_mtime_ns


def _open_windows_without_following(path: Path) -> int:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = create_file(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise OSError("Could not open candidate without following its path")
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        close_handle(handle)
        raise


def _open_candidate(path: Path, expected: os.stat_result) -> BinaryIO:
    _check_directories(path.parent)
    current = path.lstat()
    if not _regular_file(current) or not _same_file(expected, current):
        raise ValueError("CANDIDATE_CHANGED")
    fd = (
        _open_windows_without_following(path) if os.name == "nt"
        else os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    )
    try:
        opened = os.fstat(fd)
        _check_directories(path.parent)
        current = path.lstat()
        if not _regular_file(opened) or not _regular_file(current) or not _same_file(expected, opened) or not _same_file(expected, current):
            raise ValueError("CANDIDATE_CHANGED")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _hash_candidate(path: Path, info: os.stat_result) -> str:
    digest = hashlib.sha256()
    remaining = info.st_size
    with _open_candidate(path, info) as stream:
        while remaining:
            block = stream.read(min(remaining, 64 * 1024))
            if not block:
                raise ValueError("CANDIDATE_CHANGED")
            digest.update(block)
            remaining -= len(block)
        if not _same_file(info, os.fstat(stream.fileno())):
            raise ValueError("CANDIDATE_CHANGED")
    return digest.hexdigest()


def _load_manifest(path: Path, root_fingerprint: str, scope: PurePosixPath, *, shallow: bool) -> dict[str, str]:
    filename = _local_absolute(path)
    if filename.suffix.casefold() != ".json":
        raise ValueError("INVALID_PRIOR_MANIFEST")
    _check_directories(filename.parent)
    info = filename.lstat()
    if not _regular_file(info) or info.st_size > MAX_MANIFEST_BYTES:
        raise ValueError("INVALID_PRIOR_MANIFEST")
    with _open_candidate(filename, info) as stream:
        raw = stream.read(info.st_size)
        if len(raw) != info.st_size or not _same_file(info, os.fstat(stream.fileno())):
            raise ValueError("INVALID_PRIOR_MANIFEST")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("root_fingerprint") != root_fingerprint:
        raise ValueError("INVALID_PRIOR_MANIFEST")
    if payload.get("format") == _LEGACY_MANIFEST_FORMAT:
        matches_scope = not scope.parts and not shallow
    else:
        matches_scope = (
            payload.get("format") == MANIFEST_FORMAT
            and payload.get("segment") == scope.as_posix() and payload.get("shallow") is shallow
        )
    if not matches_scope:
        raise ValueError("INVALID_PRIOR_MANIFEST")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or len(candidates) > MAX_FILES:
        raise ValueError("INVALID_PRIOR_MANIFEST")
    manifest: dict[str, str] = {}
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError("INVALID_PRIOR_MANIFEST")
        name, digest = item.get("path"), item.get("sha256")
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("INVALID_PRIOR_MANIFEST")
        try:
            relative = _relative_selection(name)
            within_scope = relative.relative_to(scope)
        except ValueError:
            raise ValueError("INVALID_PRIOR_MANIFEST") from None
        if (
            not within_scope.parts or shallow and len(within_scope.parts) != 1
            or name in manifest or not _eligible_document(Path(relative.name))
        ):
            raise ValueError("INVALID_PRIOR_MANIFEST")
        manifest[name] = digest
    return manifest


def preview_inventory(
    root: Path, *, segment: str | None = None, shallow: bool = False, prior_manifest: Path | None = None,
) -> Preview:
    """Hash bounded, allowlisted documents inside a personal project root."""
    root, scope, root_fingerprint = _project_scope(root, segment)
    directory = _selected_directory(root, scope)
    prior = _load_manifest(prior_manifest, root_fingerprint, scope, shallow=shallow) if prior_manifest is not None else {}
    prior_hashes = Counter(prior.values())
    limits: set[str] = set()
    pending = deque([(directory, 0)])
    candidates: list[Candidate] = []
    examined = attempts = reserved_bytes = unavailable = 0
    while pending and examined < MAX_ENTRIES and attempts < MAX_FILES:
        directory, depth = pending.popleft()
        entries: list[os.DirEntry[str]] = []
        try:
            _check_directories(directory)
            with os.scandir(directory) as scanner:
                while examined < MAX_ENTRIES:
                    entry = next(scanner, None)
                    if entry is None:
                        break
                    examined += 1
                    if not _excluded(entry.name):
                        entries.append(entry)
            _check_directories(directory)
        except (OSError, ValueError):
            unavailable += 1
            continue
        children: list[tuple[Path, int]] = []
        for entry in sorted(entries, key=lambda item: (item.name.casefold(), item.name)):
            try:
                path = Path(entry.path)
                # Windows directory-entry metadata leaves the hard-link count unspecified.
                info = path.lstat()
                if not _unlinked(info) or not _visible(info):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    if shallow:
                        continue
                    if depth < MAX_DEPTH:
                        children.append((path, depth + 1))
                    else:
                        limits.add("depth")
                    continue
                if not _regular_file(info) or not _eligible_document(path):
                    continue
                if info.st_size > MAX_DOCUMENT_SIZE_BYTES:
                    limits.add("file_bytes")
                    continue
                if info.st_size + reserved_bytes > MAX_TOTAL_BYTES:
                    limits.add("aggregate_bytes")
                    continue
                if attempts >= MAX_FILES:
                    break
                reserved_bytes += info.st_size
                attempts += 1
                digest = _hash_candidate(path, info)
                relative = path.relative_to(root).as_posix()
                change: Literal["new", "current", "changed"] = "new"
                if relative in prior:
                    change = "current" if prior[relative] == digest else "changed"
                candidates.append({"path": relative, "bytes": info.st_size, "sha256": digest, "change": change, "duplicate": False})
            except (OSError, ValueError):
                unavailable += 1
        pending.extend(children)
    if examined >= MAX_ENTRIES:
        limits.add("entries")
    if attempts >= MAX_FILES:
        limits.add("files")
    hashes = Counter(item["sha256"] for item in candidates)
    for candidate in candidates:
        digest = candidate["sha256"]
        candidate["duplicate"] = hashes[digest] > 1 or prior_hashes[digest] > (prior.get(candidate["path"]) == digest)
    changes = Counter(candidate["change"] for candidate in candidates)
    complete = not limits and unavailable == 0
    removed = sorted(prior.keys() - {item["path"] for item in candidates}) if complete and prior_manifest is not None else None
    return {
        "format": MANIFEST_FORMAT, "root_fingerprint": root_fingerprint, "segment": scope.as_posix(),
        "shallow": shallow, "candidates": candidates, "removed_paths": removed,
        "summary": {
            "entries_examined": examined, "candidates": len(candidates), "bytes_hashed": sum(item["bytes"] for item in candidates),
            "new": changes["new"], "current": changes["current"], "changed": changes["changed"],
            "removed": len(removed) if removed is not None else None,
            "duplicate_candidates": sum(item["duplicate"] for item in candidates), "unavailable": unavailable,
            "complete": complete, "limits_reached": sorted(limits),
        },
    }


def verify_candidate(
    root: Path, selection: str, *, prior_manifest: Path, segment: str | None = None, shallow: bool = False,
) -> None:
    """Confirm one candidate still matches the digest in its scoped inventory."""
    root, scope, fingerprint = _project_scope(root, segment)
    relative = _relative_selection(selection)
    prior = _load_manifest(prior_manifest, fingerprint, scope, shallow=shallow)
    expected_digest = prior.get(selection)
    if expected_digest is None:
        raise ValueError("CANDIDATE_NOT_IN_MANIFEST")
    path = _selected_directory(root, relative.parent) / relative.name
    info = path.lstat()
    if not _regular_file(info) or info.st_size > MAX_DOCUMENT_SIZE_BYTES:
        raise ValueError("CANDIDATE_UNAVAILABLE")
    if _hash_candidate(path, info) != expected_digest:
        raise ValueError("CANDIDATE_CHANGED")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Explicit personal project root")
    parser.add_argument("--segment", help="One folder within the project root, using forward slashes")
    parser.add_argument("--shallow", action="store_true", help="Inspect only files directly in the selected folder")
    parser.add_argument("--prior-manifest", type=Path, help="Prior inventory JSON for this root and scope")
    parser.add_argument("--check-file", help="Check one manifest candidate by its project-relative path")
    parser.add_argument("--counts-only", action="store_true", help="Omit candidate paths and fingerprints")
    args = parser.parse_args(argv)
    try:
        if args.check_file is not None:
            if args.prior_manifest is None:
                raise ValueError("PRIOR_MANIFEST_REQUIRED")
            verify_candidate(
                args.root, args.check_file, prior_manifest=args.prior_manifest, segment=args.segment, shallow=args.shallow,
            )
            print(json.dumps({"matches_manifest": True}))
            return 0
        result = preview_inventory(
            args.root, segment=args.segment, shallow=args.shallow, prior_manifest=args.prior_manifest,
        )
    except (OSError, ValueError, RecursionError):
        message = (
            "Selected file could not be matched to the inventory. Check the local file and its scoped manifest."
            if args.check_file is not None else "Inventory unavailable. Check the local personal root, scope and optional prior manifest."
        )
        print(message, file=sys.stderr)
        return 2
    print(json.dumps(result["summary"] if args.counts_only else result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
