"""Bounded local evidence reads, using the same link and file checks as inventory."""

from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from backend.app.evidence_inventory import (
    MAX_DEPTH, MAX_ENTRIES, MAX_FILES, MAX_TOTAL_BYTES, _check_directories, _excluded,
    _open_candidate, _regular_file, _same_file, _unlinked, _visible,
)
from backend.app.evaluation.credentials import _is_local_absolute_path
from backend.app.services.document_parser import ALLOWED_EXTENSIONS, MAX_DOCUMENT_SIZE_BYTES

CODE_EXTENSIONS = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".cs",
                             ".toml", ".json", ".yaml", ".yml", ".sql", ".sh", ".ps1"})
_SENSITIVE_TEXT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|"
    rb"github_pat_[A-Za-z0-9_]{25,}|AIza[A-Za-z0-9_-]{30,}|gsk_[A-Za-z0-9]{30,}|"
    rb"sk-(?:proj-)?[A-Za-z0-9_-]{26,}|(?:api[_-]?key|client[_-]?secret|password)\s*[:=]\s*['\"][^'\"\s]{16,}['\"]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScannedFile:
    relative_path: str
    signature: str
    info: os.stat_result


@dataclass(frozen=True)
class FolderScan:
    files: list[ScannedFile]
    complete: bool
    errors: int


def validate_root(value: str) -> Path:
    root = Path(value)
    if (not _is_local_absolute_path(root) or len(root.parts) < 3 or ".." in root.parts or str(root).startswith(("\\\\", "//"))
            or any(":" in part or _excluded(part) and not (
                part == root.name and part.casefold() == "work-reports" and root.parent.name.casefold() == "portfolio-data"
            ) for part in root.parts[1:])):
        raise ValueError("EVIDENCE_ROOT_NOT_ALLOWED")
    _check_directories(root)
    if not _visible(root.lstat()):
        raise ValueError("EVIDENCE_ROOT_NOT_ALLOWED")
    return root


def allowed_extensions(kind: str) -> frozenset[str]:
    return frozenset(ALLOWED_EXTENSIONS) | (CODE_EXTENSIONS if kind == "LOCAL_GIT" else frozenset())


def scan_folder(root: Path, extensions: set[str]) -> FolderScan:
    pending = deque([(root, 0)])
    files: list[ScannedFile] = []
    examined = bytes_seen = errors = 0
    while pending:
        directory, depth = pending.popleft()
        try:
            _check_directories(directory)
            with os.scandir(directory) as scan:
                for entry in scan:
                    examined += 1
                    if examined > MAX_ENTRIES:
                        return FolderScan(files, False, errors + 1)
                    if _excluded(entry.name):
                        continue
                    path = Path(entry.path)
                    try:
                        info = path.lstat()
                    except OSError:
                        errors += 1
                        continue
                    if not _unlinked(info) or not _visible(info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if depth < MAX_DEPTH:
                            pending.append((path, depth + 1))
                        else:
                            errors += 1
                        continue
                    if path.suffix.casefold() not in extensions or not _regular_file(info):
                        continue
                    relative = path.relative_to(root).as_posix()
                    if (not 0 < info.st_size <= MAX_DOCUMENT_SIZE_BYTES or len(relative) > 700
                            or any(ord(char) < 32 for char in relative)):
                        errors += 1
                        continue
                    bytes_seen += info.st_size
                    if len(files) >= MAX_FILES or bytes_seen > MAX_TOTAL_BYTES:
                        return FolderScan(files, False, errors + 1)
                    signature = f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"
                    files.append(ScannedFile(relative, signature, info))
            _check_directories(directory)
        except (OSError, ValueError):
            errors += 1
    return FolderScan(sorted(files, key=lambda item: item.relative_path), not errors, errors)


def read_scanned_file(root: Path, item: ScannedFile) -> tuple[bytes, str]:
    with _open_candidate(root / item.relative_path, item.info) as stream:
        data = stream.read(item.info.st_size + 1)
        if len(data) != item.info.st_size or not _same_file(item.info, os.fstat(stream.fileno())):
            raise ValueError("EVIDENCE_FILE_CHANGED_DURING_READ")
    return data, sha256(data).hexdigest()


def contains_credential_marker(data: bytes) -> bool:
    return _SENSITIVE_TEXT.search(data) is not None


def git_revision(root: Path) -> str:
    """Read only HEAD and its ref. No Git hooks, filters or repository commands run."""
    git = root / ".git"
    _check_directories(git)
    def read_metadata(path: Path) -> str:
        info = path.lstat()
        if info.st_size > 262_144:
            raise ValueError("GIT_METADATA_UNSUPPORTED")
        # .git itself may be hidden, but safe files must be plain and unlinked.
        with _open_candidate(path, info) as stream:
            return stream.read(info.st_size + 1).decode("ascii").strip()

    head = read_metadata(git / "HEAD")
    if head.startswith("ref: "):
        ref = head[5:]
        if not re.fullmatch(r"refs/heads/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+", ref) or ".." in ref:
            raise ValueError("GIT_METADATA_UNSUPPORTED")
        try:
            head = read_metadata(git / ref)
        except FileNotFoundError:
            head = next(
                (commit for line in read_metadata(git / "packed-refs").splitlines()
                 if not line.startswith(("#", "^")) and (parts := line.split()) and len(parts) == 2
                 for commit, name in [parts] if name == ref),
                "",
            )
    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", head):
        raise ValueError("GIT_METADATA_UNSUPPORTED")
    return head
