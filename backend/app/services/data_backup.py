"""Hire-Steward Personal Data Backup and Recovery Service.

Provides point-in-time logical database backup (pg_dump custom format) and
evidence storage backup with cryptographic integrity manifests, staging directory
consistency, low disk space detection, authenticated Encrypt-then-MAC (AES-256-CBC +
HMAC-SHA256 with PBKDF2-HMAC-SHA256, 600,000 iterations, independent keys),
and isolated recovery drills.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path, PureWindowsPath
import platform
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from psycopg import sql
from sqlalchemy import MetaData, Row, Table, create_engine, inspect, select
from sqlalchemy.engine import Connection, URL

from backend.app.db.test_target import (
    POSTGRES_TEST_DATABASE,
    TEST_DATABASE_ENV,
    confirm_postgres_database,
    load_test_database_url,
    parse_local_postgres_url,
    postgres_connect_args,
)


BACKUP_FORMAT_VERSION = "hire-steward-data-backup-v1"
BACKUP_FORMAT_VERSION_ENCRYPTED = "hire-steward-data-backup-v1-encrypted"
BACKUP_FORMAT_VERSION_V2_ETM = "hire-steward-data-backup-v2-etm"

DEFAULT_DOCKER_CONTAINER = os.getenv("JOBPILOT_DOCKER_CONTAINER", "autonomous-job-search-agent-db-1")
DEFAULT_WORKSPACE_DB = "jobpilot_workspace"
MIN_FREE_DISK_BYTES = 50 * 1024 * 1024  # 50 MB pre-flight check
PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 32
IV_BYTES = 16
PROTECTED_DATABASES = frozenset({"jobpilot", "jobpilot_test", "jobpilot_e2e", "jobpilot_workspace"})
RECOVERY_DATABASE_URL_ENV = "JOBPILOT_RECOVERY_DATABASE_URL"
_DISPOSABLE_RECOVERY_DATABASE = re.compile(r"hire_steward_recovery_[a-f0-9]{32}")
_SOURCE_SCHEMA = re.compile(r"public|(?:jobpilot_test|jobpilot_e2e|hire_steward_e2e)_[a-f0-9]{32}")
_SQL_IDENTIFIER = rb'"?([a-z_][a-z0-9_]*)"?'
_COPY_START = re.compile(rb'COPY ' + _SQL_IDENTIFIER + rb'\.' + _SQL_IDENTIFIER + rb' \(([^()]+)\) FROM stdin;')
_SEQUENCE_VALUE = re.compile(
    rb"SELECT pg_catalog\.setval\('"
    + _SQL_IDENTIFIER + rb"\." + _SQL_IDENTIFIER + rb"', (-?\d+), (true|false)\);"
)


def _run_postgres_cmd(
    tool: str,
    args: list[str],
    *,
    container_name: str | None,
    url: URL | None = None,
    stdin: Any = None,
    stdout: Any,
) -> subprocess.CompletedProcess[bytes]:
    """Execute a pinned dump or decode an archive with no database connection."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
    connection_arguments: list[str] = []
    if tool == "pg_dump" and url is not None:
        if any(
            arg not in {"-Fc", "--encoding=UTF8"}
            and not (arg.startswith("--schema=") and _SOURCE_SCHEMA.fullmatch(arg.removeprefix("--schema=")))
            and not re.fullmatch(r"--snapshot=[A-Fa-f0-9]+-[A-Fa-f0-9]+-\d+", arg)
            for arg in args
        ):
            raise ValueError("Unsupported PostgreSQL dump arguments.")
        connection_arguments = [
            "-h", url.host or "", "-p", str(url.port),
            "-U", url.username or "", "-d", url.database or "", "-w",
        ]
        if url.password:
            env["PGPASSWORD"] = url.password
    else:
        if tool != "pg_restore" or url is not None or not {"--file=-", "--data-only"}.issubset(args) or any(
            arg not in {"--data-only", "--strict-names", "--file=-"}
            and not (arg.startswith("--schema=") and _SOURCE_SCHEMA.fullmatch(arg.removeprefix("--schema=")))
            for arg in args
        ):
            raise ValueError("Only offline PostgreSQL archive decoding is supported.")

    direct_tool = shutil.which(tool)
    if direct_tool is not None:
        cmd = [direct_tool, *connection_arguments, *args]
    else:
        if url is not None:
            raise RuntimeError("Install pg_dump locally to back up the verified PostgreSQL endpoint.")
        if container_name is None:
            raise RuntimeError("Install pg_restore locally to restore a disposable recovery database.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", container_name):
            raise ValueError("Invalid PostgreSQL CLI container name.")
        docker_args = ["docker", "exec"]
        if stdin is not None:
            docker_args.append("-i")
        cmd = [*docker_args, container_name, tool, *args]
    return subprocess.run(cmd, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, env=env)


def _source_database_url(database_name: str | None) -> URL:
    if database_name is None:
        raise ValueError("Backup requires an explicit database selection.")
    if database_name in TEST_DATABASE_ENV:
        return load_test_database_url(database_name)
    if database_name != DEFAULT_WORKSPACE_DB or any(name in os.environ for name in TEST_DATABASE_ENV.values()):
        raise ValueError("Backup database target is outside the allowed workspace and test databases.")
    return parse_local_postgres_url(
        os.getenv("DATABASE_URL"), database=database_name, label="Workspace backup DATABASE_URL"
    )


def _table_counts(connection: Connection, schema: str) -> dict[str, int]:
    quote = connection.dialect.identifier_preparer.quote_identifier
    return {
        table: connection.exec_driver_sql(f"SELECT count(*) FROM {quote(schema)}.{quote(table)}").scalar_one()
        for table in sorted(inspect(connection).get_table_names(schema=schema))
    }


def _table_fingerprints(connection: Connection, schema: str) -> tuple[dict[str, int], dict[str, str]]:
    quote = connection.dialect.identifier_preparer.quote_identifier
    counts: dict[str, int] = {}
    hashes: dict[str, str] = {}
    for table in sorted(inspect(connection).get_table_names(schema=schema)):
        digest = hashlib.sha256()
        count = 0
        with connection.exec_driver_sql(
            f'SELECT pg_catalog.to_jsonb(row_data)::text COLLATE "C" FROM {quote(schema)}.{quote(table)} AS row_data '
            "ORDER BY 1",
            execution_options={"stream_results": True},
        ).yield_per(512) as rows:
            for row_text in rows.scalars():
                digest.update(row_text.encode("utf-8"))
                digest.update(b"\n")
                count += 1
        counts[table] = count
        hashes[table] = digest.hexdigest()
    return counts, hashes


def _archive_path(root: Path, relative_name: str) -> Path:
    parts = relative_name.split("/")
    if (
        any(
            not part or part in {".", ".."} or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
            for part in parts
        )
        or any(character in relative_name for character in "\\:\x00")
    ):
        raise ValueError("Invalid backup-relative path.")
    root = root.resolve()
    resolved = root.joinpath(*parts).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Invalid backup-relative path.")
    return resolved


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 checksum of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _verify_evidence_blobs(
    references: Iterable[Row[tuple[str, str, int]]], evidence_root: Path,
) -> None:
    for storage_key, content_hash, expected_size in references:
        path = _archive_path(evidence_root, storage_key)
        if not path.is_file() or path.stat().st_size != expected_size or _sha256_file(path) != content_hash:
            raise ValueError("Missing or mismatched evidence blob referenced by database rows.")


def derive_etm_keys(passphrase: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> tuple[bytes, bytes]:
    """Derive independent encryption and authentication keys using PBKDF2-HMAC-SHA256."""
    derived = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations, dklen=64)
    enc_key = derived[:32]
    auth_key = derived[32:]
    return enc_key, auth_key


def compute_file_hmac(
    auth_key: bytes,
    format_version: str,
    iterations: int,
    master_salt: bytes,
    iv: bytes,
    relative_path: str,
    plain_sha256: str,
    ciphertext_path: Path,
) -> str:
    """Compute HMAC-SHA256 tag binding header, KDF params, salt, IV, path, and ciphertext."""
    h = hmac.new(auth_key, digestmod=hashlib.sha256)
    h.update(b"HIRE_STEWARD_ETM_FILE_TAG_V2\n")
    h.update(format_version.encode("utf-8") + b"\n")
    h.update(f"iter:{iterations}\n".encode("utf-8"))
    h.update(b"salt:" + master_salt + b"\n")
    h.update(b"iv:" + iv + b"\n")
    h.update(f"path:{relative_path}\n".encode("utf-8"))
    h.update(f"plain_sha256:{plain_sha256}\n".encode("utf-8"))
    with open(ciphertext_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def compute_manifest_hmac(auth_key: bytes, manifest_dict: dict[str, Any]) -> str:
    """Compute HMAC-SHA256 master tag over canonical JSON representation of manifest metadata."""
    copy_dict = {k: v for k, v in manifest_dict.items() if k != "manifest_hmac_sha256"}
    canon_bytes = json.dumps(copy_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")
    h = hmac.new(auth_key, digestmod=hashlib.sha256)
    h.update(b"HIRE_STEWARD_ETM_MANIFEST_TAG_V2\n")
    h.update(canon_bytes)
    return h.hexdigest()


def encrypt_file_etm(plain_path: Path, enc_path: Path, enc_key: bytes, iv: bytes) -> None:
    """Encrypt in-process with the existing raw AES-256-CBC/PKCS7 format."""
    encryptor = Cipher(algorithms.AES256(enc_key), modes.CBC(iv)).encryptor()
    padder = padding.PKCS7(128).padder()
    with plain_path.open("rb") as source, enc_path.open("wb") as destination:
        while chunk := source.read(65536):
            destination.write(encryptor.update(padder.update(chunk)))
        destination.write(encryptor.update(padder.finalize()) + encryptor.finalize())


def decrypt_file_etm(enc_path: Path, dec_path: Path, enc_key: bytes, iv: bytes) -> None:
    """Decrypt an authenticated archive member without spawning a child process."""
    decryptor = Cipher(algorithms.AES256(enc_key), modes.CBC(iv)).decryptor()
    unpadder = padding.PKCS7(128).unpadder()
    try:
        with enc_path.open("rb") as source, dec_path.open("wb") as destination:
            while chunk := source.read(65536):
                destination.write(unpadder.update(decryptor.update(chunk)))
            destination.write(unpadder.update(decryptor.finalize()) + unpadder.finalize())
    except ValueError:
        raise RuntimeError("Backup ciphertext could not be decrypted.") from None


from backend.app.evidence_config import (
    _get_platform_data_dir,
    get_default_evidence_dir,
)


def get_default_backup_root() -> Path:
    """Get the default backups storage root outside checkout."""
    root = _get_platform_data_dir() / "HireSteward" / "backups"
    root.mkdir(parents=True, exist_ok=True)
    return root


def create_workspace_backup(
    database_name: str | None = None,
    evidence_dir: Path | None = None,
    backup_root: Path | None = None,
    container_name: str = DEFAULT_DOCKER_CONTAINER,
    db_user: str | None = None,
    passphrase: str | None = None,
    *,
    source_schema: str = "public",
) -> Path:
    """Create a point-in-time logical dump of the workspace database and evidence store.

    Uses a staging directory pattern to guarantee consistency and prevent partial backups.
    Checks for minimum free disk space before initiating the dump.
    Optionally encrypts files using authenticated Encrypt-then-MAC (AES-256-CBC + HMAC-SHA256)
    with PBKDF2-HMAC-SHA256 (600,000 iterations, 32-byte salt, independent derived keys).
    Returns the Path to the timestamped backup directory.
    """
    url = _source_database_url(database_name)
    if db_user is not None and db_user != url.username:
        raise ValueError("Backup database user must match the configured connection.")
    if database_name in TEST_DATABASE_ENV and (evidence_dir is None or backup_root is None):
        raise ValueError("Test backups require explicit evidence and backup paths.")
    if not _SOURCE_SCHEMA.fullmatch(source_schema):
        raise ValueError("Backup source schema is outside the supported workspace and test schemas.")
    effective_passphrase = passphrase or os.getenv("HIRE_STEWARD_BACKUP_PASSPHRASE")
    if database_name == DEFAULT_WORKSPACE_DB and not effective_passphrase:
        raise ValueError("Workspace backup requires a passphrase for authenticated encryption.")

    evidence_path = (evidence_dir or get_default_evidence_dir()).resolve()
    root = (backup_root or get_default_backup_root()).resolve()
    if root.is_relative_to(evidence_path):
        raise ValueError("Backup destination must be outside the evidence source.")

    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    free_bytes = shutil.disk_usage(root).free
    if free_bytes < MIN_FREE_DISK_BYTES:
        raise RuntimeError(
            f"Insufficient free disk space for backup: {free_bytes} bytes available, "
            f"{MIN_FREE_DISK_BYTES} bytes required."
        )

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = root / f"data_{timestamp}"
    staging_dir = root / f".staging_data_{timestamp}"
    if backup_dir.exists():
        raise FileExistsError(f"Target backup directory already exists: {backup_dir}")
    staging_dir.mkdir(mode=0o700, parents=True, exist_ok=False)

    try:
        raw_dump_filename = "workspace_db.dump"
        raw_dump_path = staging_dir / raw_dump_filename

        # pg_dump and manifest counts see the same consistent database snapshot.
        engine = create_engine(url, connect_args=postgres_connect_args(url), hide_parameters=True)
        try:
            with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                confirm_postgres_database(connection, url.database or "")
                postgres_version = connection.exec_driver_sql("SHOW server_version").scalar_one()
                connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
                table_counts, table_hashes = _table_fingerprints(connection, source_schema)
                blob_references: Iterable[Row[tuple[str, str, int]]] = ()
                if "candidate_document_blobs" in table_counts:
                    blob_references = connection.exec_driver_sql(
                        f'SELECT storage_key, content_hash, byte_size FROM "{source_schema}".candidate_document_blobs'
                    ).all()
                expected_version = table_counts.get("alembic_version")
                if expected_version != 1:
                    raise ValueError("Backup source schema requires one applied Alembic revision.")
                alembic_version = connection.exec_driver_sql(
                    f'SELECT version_num FROM "{source_schema}".alembic_version'
                ).scalar_one()
                snapshot = connection.exec_driver_sql("SELECT pg_catalog.pg_export_snapshot()").scalar_one()
                with raw_dump_path.open("wb") as dump_out:
                    result = _run_postgres_cmd(
                        "pg_dump",
                        ["-Fc", "--encoding=UTF8", f"--schema={source_schema}", f"--snapshot={snapshot}"],
                        container_name=container_name,
                        url=url,
                        stdout=dump_out,
                    )
                if result.returncode:
                    raise RuntimeError(f"pg_dump failed (exit {result.returncode}).")
        finally:
            engine.dispose()

        # 2. Copy evidence storage files
        evidence_backup_dir = staging_dir / "evidence"
        evidence_files_manifest = []

        if evidence_path.exists():
            for file_path in evidence_path.rglob("*"):
                if not file_path.is_file() or not file_path.resolve().is_relative_to(evidence_path):
                    continue
                rel = file_path.relative_to(evidence_path)
                if rel.parts and rel.parts[0] in ("staging", ".tmp", "temp"):
                    continue

                dest = evidence_backup_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file_path, dest)

                file_hash = _sha256_file(dest)
                file_size = dest.stat().st_size
                evidence_files_manifest.append({
                    "relative_path": str(rel).replace("\\", "/"),
                    "plaintext_sha256": file_hash,
                    "sha256": file_hash,  # Backward compatibility field
                    "size_bytes": file_size,
                    "is_encrypted": False,
                })
        _verify_evidence_blobs(blob_references, evidence_backup_dir)

        # 4. Optional Encryption: Authenticated Encrypt-then-MAC (v2-etm)
        is_encrypted = bool(effective_passphrase)
        final_dump_filename = raw_dump_filename
        dump_pt_sha256 = _sha256_file(raw_dump_path)

        encryption_meta: dict[str, Any] = {
            "status": "UNENCRYPTED",
            "cipher": None,
            "mac": None,
            "construction": None,
            "kdf": None,
            "kdf_iterations": None,
            "master_salt_hex": None,
            "note": "Unencrypted backup; awaiting user passphrase/key configuration",
        }
        dump_iv_hex = None
        dump_hmac_hex = None

        if is_encrypted:
            master_salt = secrets.token_bytes(SALT_BYTES)
            enc_key, auth_key = derive_etm_keys(effective_passphrase, master_salt, PBKDF2_ITERATIONS)

            enc_dump_filename = "workspace_db.dump.enc"
            enc_dump_path = staging_dir / enc_dump_filename
            dump_iv = secrets.token_bytes(IV_BYTES)
            dump_iv_hex = dump_iv.hex()

            encrypt_file_etm(raw_dump_path, enc_dump_path, enc_key, dump_iv)
            raw_dump_path.unlink()  # Safely wipe plain dump from staging

            final_dump_filename = enc_dump_filename
            dump_ct_sha256 = _sha256_file(enc_dump_path)
            dump_size = enc_dump_path.stat().st_size

            dump_hmac_hex = compute_file_hmac(
                auth_key,
                BACKUP_FORMAT_VERSION_V2_ETM,
                PBKDF2_ITERATIONS,
                master_salt,
                dump_iv,
                enc_dump_filename,
                dump_pt_sha256,
                enc_dump_path,
            )

            # Encrypt evidence files
            for item in evidence_files_manifest:
                item_raw_path = evidence_backup_dir / item["relative_path"]
                enc_rel_path = item["relative_path"] + ".enc"
                enc_item_path = item_raw_path.with_name(item_raw_path.name + ".enc")
                item_iv = secrets.token_bytes(IV_BYTES)

                encrypt_file_etm(item_raw_path, enc_item_path, enc_key, item_iv)
                item_raw_path.unlink()

                item_ct_sha256 = _sha256_file(enc_item_path)
                item_hmac_hex = compute_file_hmac(
                    auth_key,
                    BACKUP_FORMAT_VERSION_V2_ETM,
                    PBKDF2_ITERATIONS,
                    master_salt,
                    item_iv,
                    enc_rel_path,
                    item["plaintext_sha256"],
                    enc_item_path,
                )

                item["relative_path"] = enc_rel_path
                item["is_encrypted"] = True
                item["iv_hex"] = item_iv.hex()
                item["ciphertext_sha256"] = item_ct_sha256
                item["sha256"] = item_ct_sha256  # Backward compatibility field
                item["hmac_sha256"] = item_hmac_hex
                item["size_bytes"] = enc_item_path.stat().st_size

            encryption_meta = {
                "status": "ENCRYPTED",
                "cipher": "AES-256-CBC",
                "mac": "HMAC-SHA256",
                "construction": "Encrypt-then-MAC",
                "kdf": "PBKDF2-HMAC-SHA256",
                "kdf_iterations": PBKDF2_ITERATIONS,
                "master_salt_hex": master_salt.hex(),
                "note": (
                    "Authenticated Encrypt-then-MAC using AES-256-CBC and HMAC-SHA256 with "
                    "domain-separated independent keys and PBKDF2 (600,000 iterations)"
                ),
            }
        else:
            dump_ct_sha256 = dump_pt_sha256
            dump_size = raw_dump_path.stat().st_size

        # 5. Construct manifest
        manifest: dict[str, Any] = {
            "format_version": BACKUP_FORMAT_VERSION_V2_ETM if is_encrypted else BACKUP_FORMAT_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_database": database_name,
            "encryption": encryption_meta,
            "database_dump": {
                "filename": final_dump_filename,
                "is_encrypted": is_encrypted,
                "iv_hex": dump_iv_hex,
                "hmac_sha256": dump_hmac_hex,
                "ciphertext_sha256": dump_ct_sha256,
                "plaintext_sha256": dump_pt_sha256,
                "sha256": dump_ct_sha256,  # Backward compatibility field
                "size_bytes": dump_size,
                "alembic_version": alembic_version,
                "source_schema": source_schema,
                "table_counts": table_counts,
                "table_content_sha256": table_hashes,
            },
            "evidence_storage": {
                "total_files": len(evidence_files_manifest),
                "total_bytes": sum(f["size_bytes"] for f in evidence_files_manifest),
                "files": evidence_files_manifest,
            },
            "system_metadata": {
                "platform": platform.system(),
                "disk_encryption_verified": False,
                "postgresql_version": postgres_version,
            },
        }

        # 6. Authenticate Manifest if Encrypted
        if is_encrypted:
            manifest_hmac_hex = compute_manifest_hmac(auth_key, manifest)
            manifest["manifest_hmac_sha256"] = manifest_hmac_hex
            sig_path = staging_dir / "backup_manifest.sig"
            sig_path.write_text(manifest_hmac_hex, encoding="utf-8")

        manifest_path = staging_dir / "backup_manifest.json"
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)

        # 7. Atomic promote from staging to final backup directory
        staging_dir.rename(backup_dir)
        return backup_dir

    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def verify_backup_authenticity(
    backup_dir: Path,
    manifest: dict[str, Any],
    passphrase: str | None = None,
) -> tuple[bytes | None, bytes | None]:
    """Verify cryptographic authenticity of the backup BEFORE any decryption or database actions.

    For Encrypt-then-MAC (v2-etm) backups:
      1. Verifies manifest HMAC signature using derived auth_key.
      2. Verifies dump file ciphertext SHA-256 and HMAC-SHA256 tag.
      3. Verifies each evidence file ciphertext SHA-256 and HMAC-SHA256 tag.
    For legacy / unencrypted backups:
      Verifies file existence and SHA-256 hashes.

    Returns (enc_key, auth_key) if encrypted, or (None, None) if unencrypted.
    Raises RuntimeError on authentication failure, ValueError on missing passphrase or format error.
    """
    fmt = manifest.get("format_version")
    if fmt not in (BACKUP_FORMAT_VERSION, BACKUP_FORMAT_VERSION_ENCRYPTED, BACKUP_FORMAT_VERSION_V2_ETM):
        raise ValueError(f"Unsupported backup format: {fmt}")

    encryption = manifest.get("encryption", {})
    is_encrypted = encryption.get("status") == "ENCRYPTED"
    if fmt == BACKUP_FORMAT_VERSION_V2_ETM and not is_encrypted:
        raise ValueError("Authenticated backups require encrypted manifest metadata.")
    effective_passphrase = passphrase or os.getenv("HIRE_STEWARD_BACKUP_PASSPHRASE")

    if is_encrypted and not effective_passphrase:
        raise ValueError("Backup is encrypted. Passphrase must be provided to restore.")

    dump_info = manifest["database_dump"]
    dump_path = _archive_path(backup_dir, dump_info["filename"])
    if not dump_path.is_file():
        raise FileNotFoundError(f"Missing dump file: {dump_path}")

    evidence_backup_dir = _archive_path(backup_dir, "evidence")
    visited_paths: set[Path] = set()
    for item in manifest["evidence_storage"]["files"]:
        item_path = _archive_path(evidence_backup_dir, item["relative_path"])
        if item_path in visited_paths:
            raise ValueError("Duplicate evidence paths in backup manifest.")
        visited_paths.add(item_path)
        if not item_path.is_file():
            raise FileNotFoundError(f"Missing evidence file in backup: {item_path}")

    if is_encrypted and fmt == BACKUP_FORMAT_VERSION_V2_ETM:
        master_salt_hex = encryption.get("master_salt_hex")
        if not master_salt_hex:
            raise RuntimeError("Authentication failed: backup is missing master salt.")
        master_salt = bytes.fromhex(master_salt_hex)
        iterations = encryption.get("kdf_iterations", PBKDF2_ITERATIONS)
        if len(master_salt) != SALT_BYTES or iterations != PBKDF2_ITERATIONS:
            raise RuntimeError("Authentication failed: invalid backup key derivation parameters.")

        enc_key, auth_key = derive_etm_keys(effective_passphrase, master_salt, iterations)

        # 1. Verify Manifest HMAC
        expected_manifest_hmac = manifest.get("manifest_hmac_sha256")
        if not expected_manifest_hmac:
            raise RuntimeError("Authentication failed: backup manifest is missing HMAC signature.")
        computed_manifest_hmac = compute_manifest_hmac(auth_key, manifest)
        if not hmac.compare_digest(computed_manifest_hmac, expected_manifest_hmac):
            raise RuntimeError("Authentication failed: backup has been tampered with or passphrase is incorrect")

        # 2. Verify Database Dump Ciphertext Hash & HMAC Tag
        actual_dump_hash = _sha256_file(dump_path)
        expected_dump_hash = dump_info.get("ciphertext_sha256") or dump_info.get("sha256")
        if not hmac.compare_digest(actual_dump_hash, expected_dump_hash):
            raise RuntimeError("Authentication failed: database dump ciphertext checksum mismatch")

        dump_iv = bytes.fromhex(dump_info["iv_hex"])
        computed_dump_hmac = compute_file_hmac(
            auth_key,
            fmt,
            iterations,
            master_salt,
            dump_iv,
            dump_info["filename"],
            dump_info["plaintext_sha256"],
            dump_path,
        )
        if not hmac.compare_digest(computed_dump_hmac, dump_info["hmac_sha256"]):
            raise RuntimeError("Authentication failed: database dump HMAC tag mismatch")

        # 3. Verify Evidence Files Ciphertext Hash & HMAC Tags
        for item in manifest["evidence_storage"]["files"]:
            item_path = _archive_path(evidence_backup_dir, item["relative_path"])
            actual_item_hash = _sha256_file(item_path)
            expected_item_hash = item.get("ciphertext_sha256") or item.get("sha256")
            if not hmac.compare_digest(actual_item_hash, expected_item_hash):
                raise RuntimeError(f"Authentication failed: evidence file {item['relative_path']} checksum mismatch")

            item_iv = bytes.fromhex(item["iv_hex"])
            computed_item_hmac = compute_file_hmac(
                auth_key,
                fmt,
                iterations,
                master_salt,
                item_iv,
                item["relative_path"],
                item["plaintext_sha256"],
                item_path,
            )
            if not hmac.compare_digest(computed_item_hmac, item["hmac_sha256"]):
                raise RuntimeError(f"Authentication failed: evidence file {item['relative_path']} HMAC tag mismatch")

        return enc_key, auth_key

    elif is_encrypted:
        # Legacy v1 encrypted verification
        actual_dump_hash = _sha256_file(dump_path)
        if actual_dump_hash != dump_info["sha256"]:
            raise ValueError(f"Database dump SHA-256 mismatch! Expected {dump_info['sha256']}, got {actual_dump_hash}")
        for item in manifest["evidence_storage"]["files"]:
            item_path = _archive_path(evidence_backup_dir, item["relative_path"])
            if _sha256_file(item_path) != item["sha256"]:
                raise ValueError(f"Evidence file {item['relative_path']} SHA-256 mismatch!")
        return None, None

    else:
        # Unencrypted v1 verification
        actual_dump_hash = _sha256_file(dump_path)
        if actual_dump_hash != dump_info["sha256"]:
            raise ValueError(f"Database dump SHA-256 mismatch! Expected {dump_info['sha256']}, got {actual_dump_hash}")
        for item in manifest["evidence_storage"]["files"]:
            item_path = _archive_path(evidence_backup_dir, item["relative_path"])
            if _sha256_file(item_path) != item["sha256"]:
                raise ValueError(f"Evidence file {item['relative_path']} SHA-256 mismatch!")
        return None, None


def _restore_archive_files(
    backup_dir: Path,
    temporary_dir: Path,
    manifest: dict[str, Any],
    enc_key: bytes | None,
) -> Path:
    dump_info = manifest["database_dump"]
    source = _archive_path(backup_dir, dump_info["filename"])
    dump_path = source
    if enc_key is not None:
        dump_path = temporary_dir / "archive.dump"
        decrypt_file_etm(source, dump_path, enc_key, bytes.fromhex(dump_info["iv_hex"]))
    expected = dump_info.get("plaintext_sha256") or dump_info["sha256"]
    if _sha256_file(dump_path) != expected:
        raise ValueError("Restored database archive plaintext hash mismatch.")

    evidence_source = _archive_path(backup_dir, "evidence")
    evidence_target = temporary_dir / "evidence"
    for item in manifest["evidence_storage"]["files"]:
        relative_name = item["relative_path"]
        source = _archive_path(evidence_source, relative_name)
        if enc_key is not None and not relative_name.endswith(".enc"):
            raise ValueError("Encrypted evidence path is missing its encrypted suffix.")
        target = _archive_path(evidence_target, relative_name.removesuffix(".enc") if enc_key else relative_name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if enc_key is not None:
            decrypt_file_etm(source, target, enc_key, bytes.fromhex(item["iv_hex"]))
        else:
            shutil.copyfile(source, target)
        expected = item.get("plaintext_sha256") or item["sha256"]
        if _sha256_file(target) != expected:
            raise ValueError("Restored evidence plaintext hash mismatch.")
    return dump_path


def _stage_archive_files(backup_dir: Path, stage: Path, manifest: dict[str, Any]) -> None:
    dump_name = manifest["database_dump"]["filename"]
    source_evidence = _archive_path(backup_dir, "evidence")
    target_evidence = stage / "evidence"
    files = [(_archive_path(backup_dir, dump_name), _archive_path(stage, dump_name))]
    for item in manifest["evidence_storage"]["files"]:
        name = item["relative_path"]
        files.append((_archive_path(source_evidence, name), _archive_path(target_evidence, name)))
    for source, target in files:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("Duplicate archive file paths.")
        shutil.copyfile(source, target)


def _load_archive_rows(
    connection: Connection, payload: Path, *, source_schema: str, drill_schema: str
) -> None:
    """Use native COPY rows from a pg_restore data-only projection, never archive SQL."""
    inspector = inspect(connection)
    columns = {
        table: [column["name"] for column in inspector.get_columns(table, schema=drill_schema)]
        for table in inspector.get_table_names(schema=drill_schema)
    }
    sequences = set(inspector.get_sequence_names(schema=drill_schema))
    seen_tables: set[str] = set()
    seen_sequences: set[str] = set()
    temporarily_deferred: list[tuple[str, str]] = []

    with connection.connection.driver_connection.cursor() as cursor, payload.open("rb") as archive:
        relations = [sql.Identifier(drill_schema, table) for table in columns]
        # Migrations may seed records. The scratch tables must contain only archived rows.
        cursor.execute(sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(relations)))
        for table in columns:
            for key in inspector.get_foreign_keys(table, schema=drill_schema):
                if key["referred_schema"] not in (None, drill_schema):
                    raise ValueError("Recovery schema contains a cross-schema foreign key.")
                if not key["options"].get("deferrable", False):
                    cursor.execute(
                        sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} DEFERRABLE").format(
                            sql.Identifier(drill_schema, table), sql.Identifier(key["name"])
                        )
                    )
                    temporarily_deferred.append((table, key["name"]))
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")

        for line in archive:
            line = line.rstrip(b"\r\n")
            if copy_match := _COPY_START.fullmatch(line):
                schema, table = (part.decode("ascii") for part in copy_match.groups()[:2])
                column_names = [
                    name.strip().strip(b'"').decode("ascii") for name in copy_match[3].split(b",")
                ]
                if schema != source_schema or table in seen_tables or columns.get(table) != column_names:
                    raise ValueError("Archive table or columns do not match the migrated recovery schema.")
                seen_tables.add(table)
                copy_query = sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier(drill_schema, table),
                    sql.SQL(", ").join(sql.Identifier(name) for name in column_names),
                )
                with cursor.copy(copy_query) as copy:
                    for row in archive:
                        if row.rstrip(b"\r\n") == br"\.":
                            break
                        copy.write(row)
                    else:
                        raise ValueError("Archive COPY block is incomplete.")
            elif sequence_match := _SEQUENCE_VALUE.fullmatch(line):
                schema, name, value, used = sequence_match.groups()
                sequence = name.decode("ascii")
                if schema.decode("ascii") != source_schema or sequence not in sequences or sequence in seen_sequences:
                    raise ValueError("Archive sequence does not match the migrated recovery schema.")
                seen_sequences.add(sequence)
                # A generated schema and an introspected sequence are the only possible target.
                last_value, is_called = int(value), used == b"true"
                cursor.execute(
                    "SELECT pg_catalog.setval(%s::regclass, %s, %s)",
                    (f"{drill_schema}.{sequence}", last_value, is_called),
                )
                cursor.execute(
                    sql.SQL("SELECT last_value, is_called FROM {}").format(sql.Identifier(drill_schema, sequence))
                )
                if cursor.fetchone() != (last_value, is_called):
                    raise ValueError("Restored sequence state does not match the archive.")
            elif line.startswith((b"COPY ", b"INSERT ", b"SELECT pg_catalog.setval")):
                raise ValueError("Unsupported data record in database archive.")
        if seen_tables != columns.keys() or seen_sequences != sequences:
            raise ValueError("Missing table or sequence data in database archive.")
        # Check restored relationships before returning constraints to their migrated definitions.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for table, constraint in temporarily_deferred:
            cursor.execute(
                sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} NOT DEFERRABLE").format(
                    sql.Identifier(drill_schema, table), sql.Identifier(constraint)
                )
            )


def _restore_application_data(
    connection: Connection, payload: Path, *, dump_info: dict[str, Any], schema: str, recovered_evidence: Path,
) -> dict[str, Any]:
    source_schema = dump_info.get("source_schema", "public")
    if not _SOURCE_SCHEMA.fullmatch(source_schema):
        raise ValueError("Archive source schema is outside the supported workspace and test schemas.")
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    scripts = ScriptDirectory.from_config(config)
    head = scripts.get_current_head()
    archive_revision = dump_info.get("alembic_version")
    known_revisions = {revision.revision for revision in scripts.walk_revisions()}
    if archive_revision not in known_revisions:
        raise ValueError("Alembic version mismatch. The archive revision is unavailable.")

    connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    connection.exec_driver_sql("SET LOCAL client_encoding TO 'UTF8'")
    connection.exec_driver_sql("SET LOCAL DateStyle TO 'ISO, MDY'")
    connection.exec_driver_sql("SET LOCAL IntervalStyle TO 'postgres'")
    connection.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    config.attributes["connection"] = connection
    command.upgrade(config, archive_revision)
    _load_archive_rows(connection, payload, source_schema=source_schema, drill_schema=schema)

    restored_revision = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if restored_revision != archive_revision:
        raise ValueError("Alembic version mismatch after archive rows were restored.")
    expected_hashes = dump_info.get("table_content_sha256")
    if expected_hashes is None:
        counts = _table_counts(connection, schema)
    else:
        counts, hashes = _table_fingerprints(connection, schema)
    if counts != dump_info["table_counts"]:
        raise ValueError("Table count mismatch between restored rows and archive manifest.")
    if expected_hashes is not None and hashes != expected_hashes:
        raise ValueError("Table content hash mismatch between restored rows and archive manifest.")
    blob_references_verified = "candidate_document_blobs" in counts
    if blob_references_verified:
        records = connection.exec_driver_sql(
            "SELECT storage_key, content_hash, byte_size FROM candidate_document_blobs",
            execution_options={"stream_results": True},
        ).yield_per(512)
        with records:
            _verify_evidence_blobs(records, recovered_evidence)

    command.upgrade(config, "head")
    restored_head = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if restored_head != head:
        raise ValueError("Alembic head mismatch after validating the restored schema.")

    return {
        "database_restored": True,
        "alembic_version_verified": True,
        "restored_alembic_version": restored_revision,
        "alembic_head_verified": True,
        "restored_alembic_head": restored_head,
        "table_counts_matched": True,
        "restored_table_counts": counts,
        "row_content_hashes_verified": expected_hashes is not None,
        "referential_integrity_verified": True,
        "evidence_blob_references_verified": blob_references_verified,
    }


def _verify_database_recovery(
    url: URL, payload: Path, *, dump_info: dict[str, Any], drill_schema: str, recovered_evidence: Path,
) -> dict[str, Any]:
    engine = create_engine(url, connect_args=postgres_connect_args(url), hide_parameters=True)
    try:
        with engine.connect() as connection:
            with connection.begin() as transaction:
                confirm_postgres_database(connection, POSTGRES_TEST_DATABASE)
                connection.exec_driver_sql(f'CREATE SCHEMA "{drill_schema}"')
                verified = _restore_application_data(
                    connection, payload, dump_info=dump_info, schema=drill_schema, recovered_evidence=recovered_evidence,
                )
                transaction.rollback()
            remaining = connection.exec_driver_sql(
                "SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = %s", (drill_schema,)
            ).scalar()
            if remaining is not None:
                raise RuntimeError("Disposable recovery schema persisted after rollback.")
    finally:
        engine.dispose()
    return {**verified, "drill_schema_cleaned": True, "drill_db_cleaned": True}


def _read_backup_manifest(backup_dir: Path) -> dict[str, Any]:
    manifest_path = _archive_path(backup_dir, "backup_manifest.json")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing backup_manifest.json in {backup_dir}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _decode_archive(
    restore_dump_path: Path, payload_path: Path, source_schema: str, container_name: str | None,
) -> None:
    with restore_dump_path.open("rb") as archive, payload_path.open("wb") as payload:
        result = _run_postgres_cmd(
            "pg_restore",
            ["--data-only", "--strict-names", f"--schema={source_schema}", "--file=-"],
            container_name=container_name,
            stdin=archive,
            stdout=payload,
        )
    if result.returncode:
        raise RuntimeError(f"pg_restore archive decoding failed (exit {result.returncode}).")


def execute_restore_drill(
    backup_dir: Path,
    container_name: str = DEFAULT_DOCKER_CONTAINER,
    db_user: str | None = None,
    passphrase: str | None = None,
) -> dict[str, Any]:
    """Verify an archive and restore it into a transaction-scoped schema in jobpilot_test."""
    started = time.monotonic()
    manifest = _read_backup_manifest(backup_dir)
    encryption_status = manifest.get("encryption", {}).get("status", "UNENCRYPTED")
    dump_info = manifest["database_dump"]
    source_schema = dump_info.get("source_schema", "public")
    if not _SOURCE_SCHEMA.fullmatch(source_schema):
        raise ValueError("Archive source schema is outside the supported workspace and test schemas.")
    drill_schema = f"hire_steward_drill_{uuid4().hex}"

    with TemporaryDirectory(prefix="hire-steward-recovery-") as temp_directory:
        temporary_dir = Path(temp_directory)
        staged_archive = temporary_dir / "input"
        _stage_archive_files(backup_dir, staged_archive, manifest)
        enc_key, _ = verify_backup_authenticity(staged_archive, manifest, passphrase)
        if encryption_status == "ENCRYPTED" and enc_key is None:
            raise ValueError("Recovery drills require authenticated encryption for encrypted backups.")

        url = load_test_database_url()
        if db_user is not None and db_user != url.username:
            raise ValueError("Recovery database user must match the configured test database connection.")
        restore_dump_path = _restore_archive_files(staged_archive, temporary_dir, manifest, enc_key)
        payload_path = temporary_dir / "rows.sql"
        _decode_archive(restore_dump_path, payload_path, source_schema, container_name)
        verified = _verify_database_recovery(
            url, payload_path, dump_info=dump_info, drill_schema=drill_schema, recovered_evidence=temporary_dir / "evidence",
        )

    return {
        **verified,
        "drill_timestamp": datetime.now(timezone.utc).isoformat(),
        "drill_database": POSTGRES_TEST_DATABASE,
        "drill_schema": drill_schema,
        "backup_source": str(backup_dir),
        "format_version": manifest["format_version"],
        "encryption_status": encryption_status,
        "manifest_authenticated": enc_key is not None,
        "manifest_verified": True,
        "dump_sha256_verified": True,
        "evidence_files_verified": len(manifest["evidence_storage"]["files"]),
        "evidence_restored_and_verified": True,
        "drill_evidence_cleaned": True,
        "duration_seconds": round(time.monotonic() - started, 3),
    }


def _require_empty_recovery_database(connection: Connection, target_database: str) -> None:
    confirm_postgres_database(connection, target_database)
    if not connection.exec_driver_sql("SELECT pg_catalog.pg_try_advisory_xact_lock(3812650124708001956)").scalar_one():
        raise RuntimeError("Another restore is already active for this recovery database.")
    empty = connection.exec_driver_sql(
        """
        WITH user_schemas AS (
            SELECT oid, nspname FROM pg_catalog.pg_namespace
            WHERE left(nspname, 3) <> 'pg_' AND nspname <> 'information_schema'
        )
        SELECT EXISTS (SELECT 1 FROM user_schemas WHERE nspname = 'public')
          AND NOT EXISTS (SELECT 1 FROM user_schemas WHERE nspname <> 'public')
          AND NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_depend d JOIN user_schemas s ON d.refobjid = s.oid
            WHERE d.refclassid = 'pg_catalog.pg_namespace'::pg_catalog.regclass
          )
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_extension WHERE extname <> 'plpgsql')
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_largeobject_metadata)
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_publication)
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_event_trigger)
          AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_foreign_server)
        """
    ).scalar_one()
    if not empty:
        raise ValueError("Restore target must be a new, empty disposable recovery database.")


def _publish_recovered_evidence(staged: Path, destination: Path) -> None:
    # copytree applies the staging directory's permissions to the destination root.
    if os.name == "posix":
        staged.chmod(0o700)
    destination.mkdir(mode=0o700, exist_ok=False)
    owned_directory = destination.stat()
    try:
        shutil.copytree(staged, destination, dirs_exist_ok=True)
    except BaseException:
        if destination.resolve() == destination and os.path.samestat(destination.stat(), owned_directory):
            shutil.rmtree(destination)
        raise


def _require_connection_reauthorization(connection: Connection, schema: str) -> bool:
    if not inspect(connection).has_table("integration_connections", schema=schema):
        return False
    metadata = MetaData()
    if inspect(connection).has_table("registered_evidence_sources", schema=schema):
        sources = Table("registered_evidence_sources", metadata, schema=schema, autoload_with=connection)
        connection.execute(sources.update().values(active=False, task_id=None))
    connections = Table("integration_connections", metadata, schema=schema, autoload_with=connection)
    workspaces = Table("workspace_identity", metadata, schema=schema, autoload_with=connection)
    workspace_id = connection.execute(select(workspaces.c.id).where(workspaces.c.singleton == 1)).scalar_one()
    connection.execute(connections.update().where(connections.c.workspace_id == workspace_id)
                       .values(revoked=True, epoch=connections.c.epoch + 1))
    providers = set(connection.execute(select(connections.c.provider).where(connections.c.workspace_id == workspace_id)).scalars())
    for provider in {"GMAIL", "LEVER"} - providers:
        connection.execute(connections.insert().values(
            id=str(uuid4()), workspace_id=workspace_id, provider=provider, scope_sha256=None, revoked=True, epoch=1,
        ))
    return True


def restore_to_target_database(
    backup_dir: Path,
    target_database: str,
    container_name: str | None = None,
    db_user: str | None = None,
    passphrase: str | None = None,
    *,
    evidence_dir: Path | None = None,
) -> dict[str, Any]:
    """Restore a synthetic archive into an explicitly provisioned, empty recovery database."""
    if target_database.strip().lower() in PROTECTED_DATABASES:
        raise ValueError("Safety violation: Cannot restore over protected database.")
    if not _DISPOSABLE_RECOVERY_DATABASE.fullmatch(target_database):
        raise PermissionError("Full database restore is not authorized for this target name.")
    if container_name is not None:
        raise ValueError("Full database restore uses the host pg_restore executable.")
    url = parse_local_postgres_url(
        os.getenv(RECOVERY_DATABASE_URL_ENV), database=target_database, label=RECOVERY_DATABASE_URL_ENV,
    )
    if db_user is not None and db_user != url.username:
        raise ValueError("Recovery database user must match the configured disposable connection.")
    if evidence_dir is None:
        raise ValueError("Restore requires an explicit, absent evidence directory.")
    if evidence_dir.exists() or evidence_dir.is_symlink():
        raise FileExistsError("Restore requires a new evidence directory.")
    destination = evidence_dir.resolve()
    backup_dir = backup_dir.resolve()
    if destination.is_relative_to(backup_dir) or backup_dir.is_relative_to(destination):
        raise ValueError("Recovered evidence must be stored separately from the input archive.")
    if not destination.parent.is_dir():
        raise ValueError("The parent of the recovery evidence directory must already exist.")

    manifest = _read_backup_manifest(backup_dir)
    if manifest.get("source_database") not in TEST_DATABASE_ENV:
        raise PermissionError("Full database restore is authorized only for synthetic test archives.")
    if manifest.get("format_version") != BACKUP_FORMAT_VERSION_V2_ETM:
        raise ValueError("Full database restore requires an authenticated encrypted archive.")
    dump_info = manifest["database_dump"]
    source_schema = dump_info.get("source_schema", "public")
    if not _SOURCE_SCHEMA.fullmatch(source_schema) or not dump_info.get("table_content_sha256"):
        raise ValueError("Full database restore requires a supported archive schema and row fingerprints.")

    with TemporaryDirectory(prefix="hire-steward-full-recovery-") as temp_directory:
        temporary_dir = Path(temp_directory)
        staged_archive = temporary_dir / "input"
        _stage_archive_files(backup_dir, staged_archive, manifest)
        enc_key, _ = verify_backup_authenticity(staged_archive, manifest, passphrase)
        if enc_key is None:
            raise ValueError("Full database restore requires an authenticated encrypted archive.")
        restored_evidence = temporary_dir / "evidence"
        restored_evidence.mkdir(mode=0o700)
        restore_dump_path = _restore_archive_files(staged_archive, temporary_dir, manifest, enc_key)
        payload_path = temporary_dir / "rows.sql"
        # Full recovery always decodes locally, independent of any configured backup container.
        _decode_archive(restore_dump_path, payload_path, source_schema, container_name=None)
        engine = create_engine(url, connect_args=postgres_connect_args(url), hide_parameters=True)
        try:
            with engine.begin() as connection:
                _require_empty_recovery_database(connection, target_database)
                verified = _restore_application_data(
                    connection, payload_path, dump_info=dump_info, schema="public", recovered_evidence=restored_evidence,
                )
                # Verify archived bytes first, then close local delivery authority before exposing the restored workspace.
                requires_reauthorization = _require_connection_reauthorization(connection, "public")
                # Preserve published evidence if the subsequent commit has an uncertain outcome.
                _publish_recovered_evidence(restored_evidence, destination)
        finally:
            engine.dispose()

    return {
        **verified,
        "target_database": target_database,
        "connection_reauthorization_required": requires_reauthorization,
        "evidence_directory": str(destination),
        "evidence_restored_and_verified": True,
        "manifest_authenticated": True,
    }
