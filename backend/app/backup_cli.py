"""Command-line interface for Hire-Steward personal data backup and restore drills."""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import sys

from psycopg import Error as PostgresError
from sqlalchemy.exc import SQLAlchemyError

from backend.app.db.test_target import load_test_database_url
from backend.app.services.data_backup import (
    DEFAULT_WORKSPACE_DB,
    create_workspace_backup,
    execute_restore_drill,
    restore_to_target_database,
)


def _resolve_passphrase(
    env_name: str | None,
    prompt_if_missing: bool = False,
    prompt_text: str = "Enter passphrase (hidden): ",
) -> str | None:
    """Safely resolve passphrase from environment variable or secure interactive prompt without CLI exposure."""
    val = None
    if env_name:
        val = os.getenv(env_name)
    if not val:
        val = os.getenv("HIRE_STEWARD_BACKUP_PASSPHRASE")
    if not val and prompt_if_missing:
        try:
            if sys.stdin.isatty():
                val = getpass.getpass(prompt_text)
        except Exception:
            val = None
    return val


def cmd_backup(args: argparse.Namespace) -> int:
    if args.drill:
        if args.database == DEFAULT_WORKSPACE_DB:
            raise ValueError("Run the personal backup and the isolated recovery drill as separate operations.")
        load_test_database_url()
    passphrase = _resolve_passphrase(
        args.passphrase_env,
        prompt_if_missing=args.encrypt,
        prompt_text="Enter passphrase for backup encryption (hidden): ",
    )
    print(f"Starting data backup for database: {args.database} (Encrypted: {bool(passphrase)})...")
    if args.encrypt and not passphrase:
        raise ValueError("An encryption passphrase is required for this backup.")
    backup_dir = create_workspace_backup(
        database_name=args.database,
        passphrase=passphrase,
        evidence_dir=args.evidence_dir,
        backup_root=args.backup_root,
        source_schema=args.source_schema,
    )
    print(f"[PASS] Backup created at: {backup_dir}")

    manifest_path = backup_dir / "backup_manifest.json"
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    db_dump = manifest["database_dump"]
    ev_storage = manifest["evidence_storage"]
    enc_info = manifest.get("encryption", {})

    print(f"  Format: {manifest.get('format_version')}")
    print(f"  Encryption Status: {enc_info.get('status')}")
    if enc_info.get("status") == "ENCRYPTED":
        print(f"  Cipher: {enc_info.get('cipher')} + {enc_info.get('mac')} ({enc_info.get('kdf')})")
        print(f"  Iterations: {enc_info.get('kdf_iterations')}")
    print(f"  Timestamp: {manifest.get('created_at')}")
    print(f"  Database Dump: {db_dump['filename']} ({db_dump['size_bytes']} bytes)")
    print(f"  Dump Hash: {db_dump.get('ciphertext_sha256') or db_dump.get('sha256')}")
    print(f"  Alembic Head: {db_dump['alembic_version']}")
    print(f"  Evidence Files: {ev_storage['total_files']} files ({ev_storage['total_bytes']} bytes)")

    if args.drill:
        print("\nExecuting immediate recovery drill...")
        drill_report = execute_restore_drill(backup_dir, passphrase=passphrase)
        print(json.dumps(drill_report, indent=2))
        if drill_report.get("drill_schema_cleaned"):
            print(f"[PASS] Recovery drill succeeded in {drill_report['duration_seconds']}s.")
            return 0
        else:
            print("[FAIL] Recovery drill failed verification checks.")
            return 1
    return 0


def cmd_restore_drill(args: argparse.Namespace) -> int:
    backup_path = Path(args.backup_dir)
    if not backup_path.is_dir():
        print(f"[FAIL] Backup directory does not exist: {backup_path}")
        return 1

    passphrase = _resolve_passphrase(args.passphrase_env)
    manifest_file = backup_path / "backup_manifest.json"
    if manifest_file.exists() and not passphrase:
        try:
            with open(manifest_file, "r", encoding="utf-8") as f:
                manifest_data = json.load(f)
            if manifest_data.get("encryption", {}).get("status") == "ENCRYPTED":
                passphrase = _resolve_passphrase(
                    args.passphrase_env,
                    prompt_if_missing=True,
                    prompt_text="Backup is encrypted. Enter passphrase (hidden): ",
                )
        except Exception:
            pass

    print(f"Executing restore drill from: {backup_path}")
    report = execute_restore_drill(backup_path, passphrase=passphrase)
    print(json.dumps(report, indent=2))
    if (
        report.get("manifest_verified")
        and report.get("dump_sha256_verified")
        and report.get("database_restored")
        and report.get("alembic_version_verified")
        and report.get("table_counts_matched")
        and report.get("referential_integrity_verified")
        and report.get("alembic_head_verified")
        and report.get("drill_schema_cleaned")
        and report.get("evidence_restored_and_verified")
    ):
        print("\n[SUCCESS] Restore drill passed all verification checks!")
        return 0
    else:
        print("\n[FAILURE] Restore drill failed verification checks.")
        return 1


def cmd_restore_target(args: argparse.Namespace) -> int:
    passphrase = _resolve_passphrase(
        args.passphrase_env,
        prompt_if_missing=True,
        prompt_text="Enter the synthetic backup passphrase (hidden): ",
    )
    report = restore_to_target_database(
        args.backup_dir,
        args.target_database,
        passphrase=passphrase,
        evidence_dir=args.evidence_dir,
    )
    print(json.dumps(report, indent=2))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Hire-Steward Data Backup and Restore CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_backup = subparsers.add_parser("backup", help="Create a workspace backup")
    p_backup.add_argument("--database", required=True, help="Explicit source database name")
    p_backup.add_argument("--source-schema", default="public", help="Source schema in the configured database")
    p_backup.add_argument("--evidence-dir", type=Path, help="Evidence directory to back up")
    p_backup.add_argument("--backup-root", type=Path, help="Backup output directory")
    p_backup.add_argument("--drill", action="store_true", help="Run immediate recovery drill")
    p_backup.add_argument("--encrypt", action="store_true", help="Prompt for encryption passphrase if not in environment")
    p_backup.add_argument("--passphrase-env", default=None, help="Environment variable name holding passphrase")

    p_drill = subparsers.add_parser("drill", help="Run recovery drill on a backup")
    p_drill.add_argument("--backup-dir", required=True, help="Path to the archive to verify")
    p_drill.add_argument("--passphrase-env", default=None, help="Environment variable name holding passphrase")

    p_restore = subparsers.add_parser("restore", help="Restore an authenticated synthetic backup into a new recovery database")
    p_restore.add_argument("--target-database", required=True, help="Explicit disposable recovery database name")
    p_restore.add_argument("--backup-dir", type=Path, required=True, help="Path to the authenticated synthetic archive")
    p_restore.add_argument("--evidence-dir", type=Path, required=True, help="New directory for restored evidence")
    p_restore.add_argument("--passphrase-env", default=None, help="Environment variable name holding passphrase")

    args = parser.parse_args()
    command = {"backup": cmd_backup, "drill": cmd_restore_drill, "restore": cmd_restore_target}[args.command]
    try:
        return_code = command(args)
    except (PostgresError, SQLAlchemyError):
        print("[FAIL] PostgreSQL rejected the backup or recovery operation. Check the database and archive.", file=sys.stderr)
        return_code = 1
    except (OSError, RuntimeError, ValueError) as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return_code = 1
    sys.exit(return_code)


if __name__ == "__main__":
    main()
