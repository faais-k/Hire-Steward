"""Fast Offline Cryptographic & Tamper Unit Test Suite (Milestone 2 - Feature 7).

Verifies:
1. derive_etm_keys: 64-byte key derivation, 32-byte split, domain separation, determinism
2. compute_file_hmac and compute_manifest_hmac: domain headers, canonical JSON sorting
3. encrypt_file_etm and decrypt_file_etm: AES-256-CBC round-trip with random IV
4. verify_backup_authenticity tampering paths: bit-flip, manifest tag, salt, IV, missing file, wrong passphrase
5. backup_cli argument parsing: CLI options and help messages
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest

from backend.app.backup_cli import main as backup_cli_main
from backend.app.services.data_backup import (
    BACKUP_FORMAT_VERSION_V2_ETM,
    _sha256_file,
    compute_file_hmac,
    compute_manifest_hmac,
    decrypt_file_etm,
    derive_etm_keys,
    encrypt_file_etm,
    verify_backup_authenticity,
)


def test_derive_etm_keys():
    """Verify 64-byte derivation, 32-byte encryption key, 32-byte auth key, domain separation, determinism."""
    passphrase = "super-secret-backup-passphrase-test"
    salt = os.urandom(32)
    iterations = 2000

    enc_key_1, auth_key_1 = derive_etm_keys(passphrase, salt, iterations=iterations)
    assert len(enc_key_1) == 32
    assert len(auth_key_1) == 32
    # Verify key separation: encryption key and authentication key must not be equal
    assert enc_key_1 != auth_key_1

    # Verify determinism: same input produces identical keys
    enc_key_2, auth_key_2 = derive_etm_keys(passphrase, salt, iterations=iterations)
    assert enc_key_1 == enc_key_2
    assert auth_key_1 == auth_key_2

    # Verify salt divergence: different salt produces completely distinct keys
    different_salt = os.urandom(32)
    enc_key_diff, auth_key_diff = derive_etm_keys(passphrase, different_salt, iterations=iterations)
    assert enc_key_diff != enc_key_1
    assert auth_key_diff != auth_key_1


def test_compute_file_hmac_and_manifest_hmac(tmp_path: Path):
    """Verify domain headers, canonical JSON sorting, and binding integrity."""
    auth_key = os.urandom(32)
    master_salt = os.urandom(32)
    iv = os.urandom(16)
    test_file = tmp_path / "test_cipher.bin"
    test_file.write_bytes(b"CIPHERTEXT_BYTES_CONTENT_1234567890")

    file_hmac_1 = compute_file_hmac(
        auth_key=auth_key,
        format_version=BACKUP_FORMAT_VERSION_V2_ETM,
        iterations=1000,
        master_salt=master_salt,
        iv=iv,
        relative_path="dump.sql.enc",
        plain_sha256="0" * 64,
        ciphertext_path=test_file,
    )
    assert isinstance(file_hmac_1, str)
    assert len(file_hmac_1) == 64

    # Different relative path must produce different HMAC
    file_hmac_diff_path = compute_file_hmac(
        auth_key=auth_key,
        format_version=BACKUP_FORMAT_VERSION_V2_ETM,
        iterations=1000,
        master_salt=master_salt,
        iv=iv,
        relative_path="evidence/file2.enc",
        plain_sha256="0" * 64,
        ciphertext_path=test_file,
    )
    assert file_hmac_1 != file_hmac_diff_path

    # Verify compute_manifest_hmac canonical JSON sorting
    # Dictionary keys ordered differently should yield identical HMAC
    manifest_dict_a = {
        "format_version": BACKUP_FORMAT_VERSION_V2_ETM,
        "database_dump": {"size": 100},
        "zebra": "value",
        "alpha": "value",
    }
    manifest_dict_b = {
        "alpha": "value",
        "zebra": "value",
        "database_dump": {"size": 100},
        "format_version": BACKUP_FORMAT_VERSION_V2_ETM,
    }
    hmac_a = compute_manifest_hmac(auth_key, manifest_dict_a)
    hmac_b = compute_manifest_hmac(auth_key, manifest_dict_b)
    assert hmac_a == hmac_b

    # Verify manifest_hmac_sha256 key itself is stripped when computing manifest HMAC
    manifest_with_tag = dict(manifest_dict_a)
    manifest_with_tag["manifest_hmac_sha256"] = "existing_signature"
    assert compute_manifest_hmac(auth_key, manifest_with_tag) == hmac_a


def test_encrypt_decrypt_file_etm_roundtrip(tmp_path: Path):
    """Verify AES-256-CBC encryption and decryption round-trip with random IV."""
    enc_key = os.urandom(32)
    iv = os.urandom(16)

    original_file = tmp_path / "original_doc.txt"
    plaintext_content = b"Candidate factual evidence and CV records - Confidential \x00\xff\xfe"
    original_file.write_bytes(plaintext_content)

    enc_file = tmp_path / "encrypted_doc.enc"
    dec_file = tmp_path / "decrypted_doc.txt"

    # Encrypt
    encrypt_file_etm(original_file, enc_file, enc_key, iv)
    assert enc_file.exists()
    assert enc_file.read_bytes() != plaintext_content

    # Decrypt
    decrypt_file_etm(enc_file, dec_file, enc_key, iv)
    assert dec_file.exists()
    assert dec_file.read_bytes() == plaintext_content


def test_backup_cipher_preserves_archive_bytes_without_child_process(tmp_path: Path, monkeypatch):
    def forbid_subprocess(*args, **kwargs):
        pytest.fail("Backup encryption keys must stay in the current process.")

    monkeypatch.setattr(subprocess, "run", forbid_subprocess)
    key = bytes(range(32))
    iv = bytes(range(16))
    plaintext = b"hire-steward backup fixture"
    ciphertext = bytes.fromhex("301e593e36dafd1b42f96c42f78f1facfa31862532fde36956c920b3b1a389c3")
    source = tmp_path / "source"
    encrypted = tmp_path / "encrypted"
    restored = tmp_path / "restored"
    source.write_bytes(plaintext)

    encrypt_file_etm(source, encrypted, key, iv)
    assert encrypted.read_bytes() == ciphertext
    decrypt_file_etm(encrypted, restored, key, iv)
    assert restored.read_bytes() == plaintext


@pytest.fixture(scope="module")
def offline_backup_key_material():
    """Derive fixture keys once. Validation still derives its own keys in each case."""
    passphrase = "test-strong-passphrase-2026"
    master_salt = os.urandom(32)
    iterations = 600_000
    enc_key, auth_key = derive_etm_keys(passphrase, master_salt, iterations=iterations)
    return passphrase, master_salt, iterations, enc_key, auth_key


@pytest.fixture
def offline_backup_fixture(tmp_path: Path, offline_backup_key_material):
    """Build an independent archive, including new random IVs, for each case."""
    backup_dir = tmp_path / "test_backup_dir"
    backup_dir.mkdir(parents=True)
    evidence_dir = backup_dir / "evidence"
    evidence_dir.mkdir()
    passphrase, master_salt, iterations, enc_key, auth_key = offline_backup_key_material

    # 1. Plaintext files
    dump_plain = tmp_path / "plain_dump.sql"
    dump_plain.write_bytes(b"CREATE TABLE test (id INT); INSERT INTO test VALUES (1);")
    dump_plain_hash = _sha256_file(dump_plain)

    ev_plain = tmp_path / "plain_ev.pdf"
    ev_plain.write_bytes(b"%PDF-1.4 candidate evidence verification document content")
    ev_plain_hash = _sha256_file(ev_plain)

    # 2. Encrypt files
    dump_iv = os.urandom(16)
    dump_enc = backup_dir / "database_dump.sql.enc"
    encrypt_file_etm(dump_plain, dump_enc, enc_key, dump_iv)
    dump_cipher_hash = _sha256_file(dump_enc)

    ev_iv = os.urandom(16)
    ev_enc = evidence_dir / "evidence_1.pdf.enc"
    encrypt_file_etm(ev_plain, ev_enc, enc_key, ev_iv)
    ev_cipher_hash = _sha256_file(ev_enc)

    # 3. Compute file HMAC tags
    dump_hmac = compute_file_hmac(
        auth_key,
        BACKUP_FORMAT_VERSION_V2_ETM,
        iterations,
        master_salt,
        dump_iv,
        "database_dump.sql.enc",
        dump_plain_hash,
        dump_enc,
    )
    ev_hmac = compute_file_hmac(
        auth_key,
        BACKUP_FORMAT_VERSION_V2_ETM,
        iterations,
        master_salt,
        ev_iv,
        "evidence_1.pdf.enc",
        ev_plain_hash,
        ev_enc,
    )

    manifest = {
        "format_version": BACKUP_FORMAT_VERSION_V2_ETM,
        "created_at": "2026-11-18T12:00:00Z",
        "database_dump": {
            "filename": "database_dump.sql.enc",
            "size_bytes": dump_enc.stat().st_size,
            "plaintext_sha256": dump_plain_hash,
            "ciphertext_sha256": dump_cipher_hash,
            "iv_hex": dump_iv.hex(),
            "hmac_sha256": dump_hmac,
            "alembic_version": "0013_user_settings_broadened",
        },
        "evidence_storage": {
            "total_files": 1,
            "total_bytes": ev_enc.stat().st_size,
            "files": [
                {
                    "relative_path": "evidence_1.pdf.enc",
                    "plaintext_sha256": ev_plain_hash,
                    "ciphertext_sha256": ev_cipher_hash,
                    "iv_hex": ev_iv.hex(),
                    "hmac_sha256": ev_hmac,
                }
            ],
        },
        "encryption": {
            "status": "ENCRYPTED",
            "cipher": "AES-256-CBC",
            "mac": "HMAC-SHA256",
            "kdf": "PBKDF2-HMAC-SHA256",
            "kdf_iterations": iterations,
            "master_salt_hex": master_salt.hex(),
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
    }


def test_verify_backup_authenticity_valid(offline_backup_fixture):
    """Test verify_backup_authenticity succeeds on untampered backup."""
    f = offline_backup_fixture
    derived_enc, derived_auth = verify_backup_authenticity(
        f["backup_dir"], f["manifest"], passphrase=f["passphrase"]
    )
    assert derived_enc == f["enc_key"]
    assert derived_auth == f["auth_key"]


def test_verify_backup_authenticity_tampered_ciphertext(offline_backup_fixture):
    """Tampering with 1 byte of ciphertext must raise RuntimeError."""
    f = offline_backup_fixture
    dump_enc: Path = f["dump_enc"]
    data = bytearray(dump_enc.read_bytes())
    data[0] ^= 0x01  # Flip 1 bit
    dump_enc.write_bytes(bytes(data))

    with pytest.raises(RuntimeError, match="checksum mismatch|HMAC tag mismatch|Authentication failed"):
        verify_backup_authenticity(f["backup_dir"], f["manifest"], passphrase=f["passphrase"])


def test_verify_backup_authenticity_tampered_manifest_tag(offline_backup_fixture):
    """Tampering with manifest HMAC signature must raise RuntimeError."""
    f = offline_backup_fixture
    tampered_manifest = json.loads(json.dumps(f["manifest"]))
    tampered_manifest["manifest_hmac_sha256"] = "0" * 64

    with pytest.raises(RuntimeError, match="Authentication failed: backup has been tampered with or passphrase is incorrect"):
        verify_backup_authenticity(f["backup_dir"], tampered_manifest, passphrase=f["passphrase"])


def test_verify_backup_authenticity_tampered_salt(offline_backup_fixture):
    """Tampering with master salt must raise RuntimeError."""
    f = offline_backup_fixture
    tampered_manifest = json.loads(json.dumps(f["manifest"]))
    tampered_manifest["encryption"]["master_salt_hex"] = os.urandom(32).hex()

    with pytest.raises(RuntimeError, match="Authentication failed: backup has been tampered with or passphrase is incorrect"):
        verify_backup_authenticity(f["backup_dir"], tampered_manifest, passphrase=f["passphrase"])


def test_verify_backup_authenticity_tampered_iv(offline_backup_fixture):
    """Tampering with file IV must raise RuntimeError."""
    f = offline_backup_fixture
    tampered_manifest = json.loads(json.dumps(f["manifest"]))
    tampered_manifest["database_dump"]["iv_hex"] = os.urandom(16).hex()

    with pytest.raises(RuntimeError, match="Authentication failed"):
        verify_backup_authenticity(f["backup_dir"], tampered_manifest, passphrase=f["passphrase"])


def test_verify_backup_authenticity_missing_file(offline_backup_fixture):
    """Missing backup dump file must raise FileNotFoundError."""
    f = offline_backup_fixture
    dump_enc: Path = f["dump_enc"]
    dump_enc.unlink()

    with pytest.raises(FileNotFoundError, match="Missing dump file"):
        verify_backup_authenticity(f["backup_dir"], f["manifest"], passphrase=f["passphrase"])


def test_verify_backup_authenticity_wrong_passphrase(offline_backup_fixture):
    """Providing wrong passphrase must fail authenticity verification with RuntimeError."""
    f = offline_backup_fixture
    with pytest.raises(RuntimeError, match="Authentication failed: backup has been tampered with or passphrase is incorrect"):
        verify_backup_authenticity(f["backup_dir"], f["manifest"], passphrase="completely-wrong-passphrase")


def test_backup_cli_argument_parsing(monkeypatch, capsys):
    """Verify backup_cli argument parsing, subcommands, and flags."""
    # Test --help
    res = subprocess.run(
        [sys.executable, "-m", "backend.app.backup_cli", "--help"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "Hire-Steward Data Backup and Restore CLI" in res.stdout
    assert "backup" in res.stdout
    assert "drill" in res.stdout
    assert "restore" in res.stdout

    # Keep the module entrypoint smoke above and exercise each parser in-process.
    subcommands = {
        "backup": ("--database", "--drill", "--encrypt", "--passphrase-env"),
        "drill": ("--backup-dir", "--passphrase-env"),
        "restore": ("--target-database", "--backup-dir", "--passphrase-env"),
    }
    for name, flags in subcommands.items():
        monkeypatch.setattr(sys, "argv", ["backup_cli", name, "--help"])
        with pytest.raises(SystemExit) as exited:
            backup_cli_main()
        assert exited.value.code == 0
        help_text = capsys.readouterr().out
        assert all(flag in help_text for flag in flags)
