"""Adversarial Stress Test Suite for Authenticated Encrypt-then-MAC Backup & Recovery Drill Safety.

Author: Challenger 2 (Milestone 2 - Backup & Recovery Drill Challenger)
Verification Objective:
1. Verify-before-decrypt enforcement and bit-flip tampering across all backup segments:
   - Ciphertext byte mutation (dump and evidence)
   - Manifest HMAC mutation
   - Master salt mutation
   - IV mutation (dump and evidence)
   - Passphrase variations: wrong, empty, truncated, appended, unicode
   - Truncated files, missing files, missing metadata
   - Zero decrypted bytes or unverified disk writes on verification failure
2. Recovery Drill Safety:
   - Protected databases rejection (jobpilot, jobpilot_test, jobpilot_e2e, jobpilot_workspace, case/whitespace variations)
   - Disposable files are cleaned if decoding the database archive fails
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
import pytest

from backend.app.services.data_backup import (
    BACKUP_FORMAT_VERSION_V2_ETM,
    _sha256_file,
    compute_file_hmac,
    compute_manifest_hmac,
    decrypt_file_etm,
    derive_etm_keys,
    encrypt_file_etm,
    execute_restore_drill,
    restore_to_target_database,
    verify_backup_authenticity,
)


@pytest.fixture
def adversarial_backup_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Generate a syntactically valid Encrypt-then-MAC v2 backup structure."""
    backup_dir = tmp_path / "adv_backup"
    backup_dir.mkdir(parents=True)
    ev_dir = backup_dir / "evidence"
    ev_dir.mkdir(parents=True)

    passphrase = "Challenger2_Vault_Passphrase_#2026$!₹"
    master_salt = os.urandom(32)
    iterations = 2000
    monkeypatch.setattr("backend.app.services.data_backup.PBKDF2_ITERATIONS", iterations)
    enc_key, auth_key = derive_etm_keys(passphrase, master_salt, iterations=iterations)

    # 1. Plaintext payloads
    plain_dump = tmp_path / "plain_dump.sql"
    plain_dump.write_bytes(b"CREATE TABLE users (id serial PRIMARY KEY, username text);\n" * 20)
    dump_plain_hash = _sha256_file(plain_dump)

    plain_ev = tmp_path / "plain_doc.pdf"
    plain_ev.write_bytes(b"%PDF-1.7 Empirical evidence verification document payload\n" * 15)
    ev_plain_hash = _sha256_file(plain_ev)

    # 2. Encrypt with OpenSSL AES-256-CBC
    dump_iv = os.urandom(16)
    dump_enc = backup_dir / "workspace_db.dump.enc"
    encrypt_file_etm(plain_dump, dump_enc, enc_key, dump_iv)
    dump_ct_hash = _sha256_file(dump_enc)

    ev_iv = os.urandom(16)
    ev_enc = ev_dir / "candidate_evidence_1.pdf.enc"
    encrypt_file_etm(plain_ev, ev_enc, enc_key, ev_iv)
    ev_ct_hash = _sha256_file(ev_enc)

    # 3. Compute HMAC tags
    dump_hmac = compute_file_hmac(
        auth_key,
        BACKUP_FORMAT_VERSION_V2_ETM,
        iterations,
        master_salt,
        dump_iv,
        "workspace_db.dump.enc",
        dump_plain_hash,
        dump_enc,
    )
    ev_hmac = compute_file_hmac(
        auth_key,
        BACKUP_FORMAT_VERSION_V2_ETM,
        iterations,
        master_salt,
        ev_iv,
        "candidate_evidence_1.pdf.enc",
        ev_plain_hash,
        ev_enc,
    )

    manifest = {
        "format_version": BACKUP_FORMAT_VERSION_V2_ETM,
        "created_at": "2026-11-18T14:30:00Z",
        "source_database": "jobpilot_test",
        "encryption": {
            "status": "ENCRYPTED",
            "cipher": "AES-256-CBC",
            "mac": "HMAC-SHA256",
            "construction": "Encrypt-then-MAC",
            "kdf": "PBKDF2-HMAC-SHA256",
            "kdf_iterations": iterations,
            "master_salt_hex": master_salt.hex(),
        },
        "database_dump": {
            "filename": "workspace_db.dump.enc",
            "is_encrypted": True,
            "size_bytes": dump_enc.stat().st_size,
            "plaintext_sha256": dump_plain_hash,
            "ciphertext_sha256": dump_ct_hash,
            "iv_hex": dump_iv.hex(),
            "hmac_sha256": dump_hmac,
            "alembic_version": "0013_user_settings_broadened",
            "table_counts": {"alembic_version": 1, "users": 20},
        },
        "evidence_storage": {
            "total_files": 1,
            "total_bytes": ev_enc.stat().st_size,
            "files": [
                {
                    "relative_path": "candidate_evidence_1.pdf.enc",
                    "is_encrypted": True,
                    "plaintext_sha256": ev_plain_hash,
                    "ciphertext_sha256": ev_ct_hash,
                    "iv_hex": ev_iv.hex(),
                    "hmac_sha256": ev_hmac,
                    "size_bytes": ev_enc.stat().st_size,
                }
            ],
        },
    }

    manifest["manifest_hmac_sha256"] = compute_manifest_hmac(auth_key, manifest)
    manifest_file = backup_dir / "backup_manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return {
        "backup_dir": backup_dir,
        "manifest": manifest,
        "passphrase": passphrase,
        "enc_key": enc_key,
        "auth_key": auth_key,
        "dump_enc": dump_enc,
        "ev_enc": ev_enc,
        "master_salt": master_salt,
        "dump_iv": dump_iv,
        "ev_iv": ev_iv,
    }


# ==============================================================================
# OBJECTIVE 1: BIT-FLIP TAMPERING & VERIFY-BEFORE-DECRYPT ADVERSARIAL TESTS
# ==============================================================================


@pytest.mark.parametrize("byte_offset", [0, "middle", -1])
def test_adversarial_bitflip_dump_ciphertext(adversarial_backup_bundle, byte_offset):
    """Mutating any byte (first, middle, last) of DB dump ciphertext must fail before decryption."""
    bundle = adversarial_backup_bundle
    dump_enc: Path = bundle["dump_enc"]
    raw = bytearray(dump_enc.read_bytes())

    idx = 0 if byte_offset == 0 else (len(raw) - 1 if byte_offset == -1 else len(raw) // 2)
    raw[idx] ^= 0x01
    dump_enc.write_bytes(bytes(raw))

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="checksum mismatch|HMAC tag mismatch|Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()


@pytest.mark.parametrize("byte_offset", [0, "middle", -1])
def test_adversarial_bitflip_evidence_ciphertext(adversarial_backup_bundle, byte_offset):
    """Mutating any byte of evidence file ciphertext must fail before decryption."""
    bundle = adversarial_backup_bundle
    ev_enc: Path = bundle["ev_enc"]
    raw = bytearray(ev_enc.read_bytes())

    idx = 0 if byte_offset == 0 else (len(raw) - 1 if byte_offset == -1 else len(raw) // 2)
    raw[idx] ^= 0x01
    ev_enc.write_bytes(bytes(raw))

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="checksum mismatch|HMAC tag mismatch|Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()


def test_adversarial_tamper_manifest_hmac_signature(adversarial_backup_bundle):
    """Mutating manifest HMAC signature must immediately fail authenticity check."""
    bundle = adversarial_backup_bundle
    manifest = copy.deepcopy(bundle["manifest"])

    # 1. Flip last character of HMAC
    original_hmac = manifest["manifest_hmac_sha256"]
    tampered_hmac = original_hmac[:-1] + ("0" if original_hmac[-1] != "0" else "1")
    manifest["manifest_hmac_sha256"] = tampered_hmac

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="Authentication failed: backup has been tampered with or passphrase is incorrect"):
            verify_backup_authenticity(bundle["backup_dir"], manifest, passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()

    # 2. Missing manifest HMAC
    manifest_no_hmac = copy.deepcopy(bundle["manifest"])
    del manifest_no_hmac["manifest_hmac_sha256"]
    with pytest.raises(RuntimeError, match="missing HMAC signature"):
        verify_backup_authenticity(bundle["backup_dir"], manifest_no_hmac, passphrase=bundle["passphrase"])


def test_adversarial_tamper_master_salt(adversarial_backup_bundle):
    """Mutating master salt hex must fail manifest authenticity check."""
    bundle = adversarial_backup_bundle
    manifest = copy.deepcopy(bundle["manifest"])

    # 1. Mutate salt
    salt_bytes = bytearray(bytes.fromhex(manifest["encryption"]["master_salt_hex"]))
    salt_bytes[0] ^= 0xFF
    manifest["encryption"]["master_salt_hex"] = bytes(salt_bytes).hex()

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], manifest, passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()

    # 2. Missing master salt
    manifest_no_salt = copy.deepcopy(bundle["manifest"])
    manifest_no_salt["encryption"]["master_salt_hex"] = None
    with pytest.raises(RuntimeError, match="missing master salt"):
        verify_backup_authenticity(bundle["backup_dir"], manifest_no_salt, passphrase=bundle["passphrase"])


def test_adversarial_tamper_dump_and_evidence_ivs(adversarial_backup_bundle):
    """Mutating IV hex in manifest metadata must fail authenticity verification."""
    bundle = adversarial_backup_bundle

    # 1. Mutate dump IV
    manifest_dump_iv = copy.deepcopy(bundle["manifest"])
    iv_bytes = bytearray(bytes.fromhex(manifest_dump_iv["database_dump"]["iv_hex"]))
    iv_bytes[0] ^= 0x01
    manifest_dump_iv["database_dump"]["iv_hex"] = bytes(iv_bytes).hex()

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], manifest_dump_iv, passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()

    # 2. Mutate evidence IV
    manifest_ev_iv = copy.deepcopy(bundle["manifest"])
    ev_iv_bytes = bytearray(bytes.fromhex(manifest_ev_iv["evidence_storage"]["files"][0]["iv_hex"]))
    ev_iv_bytes[0] ^= 0x01
    manifest_ev_iv["evidence_storage"]["files"][0]["iv_hex"] = bytes(ev_iv_bytes).hex()

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], manifest_ev_iv, passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()


@pytest.mark.parametrize(
    "bad_passphrase,expected_exc,exc_pattern",
    [
        ("WrongPassword_2026!", RuntimeError, "Authentication failed: backup has been tampered with or passphrase is incorrect"),
        ("Challenger2_Vault_Passphrase_#2026$!₹"[:-1], RuntimeError, "Authentication failed"),  # Truncated by 1 char
        ("Challenger2_Vault_Passphrase_#2026$!₹" + "X", RuntimeError, "Authentication failed"),  # Appended by 1 char
        ("", ValueError, "Backup is encrypted. Passphrase must be provided"),  # Empty string
        (None, ValueError, "Backup is encrypted. Passphrase must be provided"),  # None with no env var
    ],
)
def test_adversarial_passphrase_variations(
    adversarial_backup_bundle, bad_passphrase, expected_exc, exc_pattern, monkeypatch
):
    """Passphrase edge cases (wrong, truncated, appended, empty, None) must fail before decrypt."""
    bundle = adversarial_backup_bundle
    monkeypatch.delenv("HIRE_STEWARD_BACKUP_PASSPHRASE", raising=False)

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(expected_exc, match=exc_pattern):
            verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bad_passphrase)
        mock_decrypt.assert_not_called()


def test_adversarial_truncated_ciphertext_files(adversarial_backup_bundle):
    """Truncated ciphertext files must fail verification with RuntimeError."""
    bundle = adversarial_backup_bundle

    # Truncate dump file to 16 bytes
    dump_enc: Path = bundle["dump_enc"]
    original_bytes = dump_enc.read_bytes()
    dump_enc.write_bytes(original_bytes[:16])

    with patch("backend.app.services.data_backup.decrypt_file_etm") as mock_decrypt:
        with pytest.raises(RuntimeError, match="checksum mismatch|HMAC tag mismatch|Authentication failed"):
            verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])
        mock_decrypt.assert_not_called()


def test_adversarial_missing_files_detection(adversarial_backup_bundle):
    """Missing backup files must fail immediately with FileNotFoundError."""
    bundle = adversarial_backup_bundle

    # 1. Missing dump file
    dump_enc: Path = bundle["dump_enc"]
    dump_enc.unlink()
    with pytest.raises(FileNotFoundError, match="Missing dump file"):
        verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])

    # Recreate empty dump to test missing evidence
    dump_enc.write_bytes(b"temp")
    ev_enc: Path = bundle["ev_enc"]
    ev_enc.unlink()
    with pytest.raises(FileNotFoundError, match="Missing evidence file"):
        verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])


def test_verify_before_decrypt_guarantee_zero_leakage(adversarial_backup_bundle, tmp_path):
    """Ensure that under failed authentication, zero bytes are decrypted or written."""
    bundle = adversarial_backup_bundle

    # Corrupt dump ciphertext
    dump_enc: Path = bundle["dump_enc"]
    raw = bytearray(dump_enc.read_bytes())
    raw[0] ^= 0xAA
    dump_enc.write_bytes(bytes(raw))

    # Record files in directory
    files_before = set(bundle["backup_dir"].rglob("*"))

    with pytest.raises(RuntimeError):
        verify_backup_authenticity(bundle["backup_dir"], bundle["manifest"], passphrase=bundle["passphrase"])

    files_after = set(bundle["backup_dir"].rglob("*"))
    # Verify no new decrypted plaintext or temporary files were created
    assert files_before == files_after


# ==============================================================================
# OBJECTIVE 2: RECOVERY DRILL & RESTORE SAFETY ADVERSARIAL TESTS
# ==============================================================================


@pytest.mark.parametrize(
    "forbidden_db",
    [
        "jobpilot",
        "jobpilot_test",
        "jobpilot_e2e",
        "jobpilot_workspace",
        "JOBPILOT",
        "JOBPILOT_WORKSPACE",
        "jobpilot_Test",
        "  jobpilot_workspace  ",
        "  jobpilot_test  ",
    ],
)
def test_adversarial_restore_protected_database_rejection(adversarial_backup_bundle, forbidden_db):
    """Attempting to restore to any protected database (and case/whitespace variations) must raise ValueError."""
    bundle = adversarial_backup_bundle

    with patch("backend.app.services.data_backup._run_postgres_cmd") as mock_pg:
        with pytest.raises(ValueError, match="Safety violation: Cannot restore over protected database"):
            restore_to_target_database(
                backup_dir=bundle["backup_dir"],
                target_database=forbidden_db,
                passphrase=bundle["passphrase"],
            )
        # Assert ZERO postgres commands were executed
        mock_pg.assert_not_called()


def test_adversarial_restore_unknown_database_rejected_without_catalog_query(adversarial_backup_bundle):
    with patch("backend.app.services.data_backup._run_postgres_cmd") as mock_pg:
        with pytest.raises(PermissionError, match="not authorized"):
            restore_to_target_database(adversarial_backup_bundle["backup_dir"], "my_custom_db")
    mock_pg.assert_not_called()


def test_adversarial_drill_cleans_decrypted_files_after_archive_failure(
    adversarial_backup_bundle, tmp_path, monkeypatch
):
    bundle = adversarial_backup_bundle
    monkeypatch.setenv("JOBPILOT_TEST_DATABASE_URL", "postgresql+psycopg://jobpilot@127.0.0.1/jobpilot_test")
    monkeypatch.setattr(
        "backend.app.services.data_backup.TemporaryDirectory",
        lambda **kwargs: TemporaryDirectory(dir=tmp_path, **kwargs),
    )

    def decode_archive(tool, args, **kwargs):
        assert tool == "pg_restore"
        assert args == ["--data-only", "--strict-names", "--schema=public", "--file=-"]
        assert _sha256_file(Path(kwargs["stdin"].name)) == bundle["manifest"]["database_dump"]["plaintext_sha256"]
        return MagicMock(returncode=1)

    before = set(tmp_path.iterdir())
    with patch("backend.app.services.data_backup._run_postgres_cmd", side_effect=decode_archive):
        with patch("backend.app.services.data_backup.create_engine") as create_engine:
            with pytest.raises(RuntimeError, match="archive decoding failed"):
                execute_restore_drill(bundle["backup_dir"], passphrase=bundle["passphrase"])
            create_engine.assert_not_called()
    assert set(tmp_path.iterdir()) == before
