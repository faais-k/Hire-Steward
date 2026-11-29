"""Adversarial stress-test harness for real-world dataset manifest verification and newline normalization.

Empirically probes:
1. Bidirectional Line Ending Symmetry (LF <-> CRLF across all 4 quadrants).
2. Adversarial Tamper Detection (single-byte edits, JSON semantic changes, non-newline whitespace, corruptions).
3. Newline Structural Tampering (bare CR, duplicate newlines, stripped newlines).
4. Manifest Self-Digest and Metadata Tamper Resistance (partition count, commit SHA, checksum mutations, rogue keys).
5. File boundary conditions (missing files, zero-byte files, empty checksums).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import pytest
import shutil

from backend.app.evaluation.real_world_dataset import (
    FIXTURES_ROOT,
    DatasetIntegrityError,
    compute_manifest_self_digest,
    compute_sha256,
    load_manifest,
    verify_dataset_manifest,
)


def _build_synthetic_dataset(
    tmp_path: Path,
    disk_line_ending: str,  # "LF" or "CRLF"
    manifest_line_ending: str,  # "LF" or "CRLF"
) -> Path:
    """Helper to construct an isolated fixture tree with specified line ending combinations."""
    target_root = tmp_path / f"ds_{disk_line_ending}_{manifest_line_ending}"
    target_root.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(FIXTURES_ROOT)
    manifest_checksums: dict[str, str] = {}

    for f in FIXTURES_ROOT.rglob("*"):
        if f.is_file():
            rel = f.relative_to(FIXTURES_ROOT)
            rel_str = str(rel).replace("\\", "/")
            dest = target_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)

            if f.suffix == ".json" and f.name != "manifest.json":
                raw = f.read_bytes()
                # Standardize to LF first
                base_lf = raw.replace(b"\r\n", b"\n")

                # Disk bytes
                disk_bytes = base_lf if disk_line_ending == "LF" else base_lf.replace(b"\n", b"\r\n")
                dest.write_bytes(disk_bytes)

                # Manifest expected hash
                manifest_bytes = base_lf if manifest_line_ending == "LF" else base_lf.replace(b"\n", b"\r\n")
                manifest_checksums[rel_str] = hashlib.sha256(manifest_bytes).hexdigest()
            elif f.name != "manifest.json":
                shutil.copy2(f, dest)
                # Compute hash for non-json if any
                manifest_checksums[rel_str] = compute_sha256(dest)

    # Construct manifest
    manifest_data = dict(manifest)
    manifest_data["fixture_checksums"] = manifest_checksums
    manifest_data["manifest_sha256"] = compute_manifest_self_digest(manifest_data)

    with open(target_root / "manifest.json", "w", encoding="utf-8") as mf:
        json.dump(manifest_data, mf, indent=2)

    return target_root


class TestBidirectionalLineEndingSymmetry:
    """Probe 1: Verify all 4 quadrants of disk vs manifest line endings pass 188/188."""

    def test_quadrant_1_disk_lf_manifest_lf(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        summary = verify_dataset_manifest(root)
        assert summary["status"] == "VERIFIED_VALID"
        assert summary["verified_file_count"] == 188

    def test_quadrant_2_disk_lf_manifest_crlf(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "CRLF")
        summary = verify_dataset_manifest(root)
        assert summary["status"] == "VERIFIED_VALID"
        assert summary["verified_file_count"] == 188

    def test_quadrant_3_disk_crlf_manifest_lf(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "CRLF", "LF")
        summary = verify_dataset_manifest(root)
        assert summary["status"] == "VERIFIED_VALID"
        assert summary["verified_file_count"] == 188

    def test_quadrant_4_disk_crlf_manifest_crlf(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "CRLF", "CRLF")
        summary = verify_dataset_manifest(root)
        assert summary["status"] == "VERIFIED_VALID"
        assert summary["verified_file_count"] == 188


class TestAdversarialTamperDetection:
    """Probe 2: Verify newline normalization NEVER masks data tampering."""

    @pytest.mark.parametrize("disk_le,manifest_le", [
        ("LF", "LF"),
        ("LF", "CRLF"),
        ("CRLF", "LF"),
        ("CRLF", "CRLF"),
    ])
    def test_single_byte_tampering_is_rejected_in_all_quadrants(
        self, tmp_path: Path, disk_le: str, manifest_le: str
    ):
        root = _build_synthetic_dataset(tmp_path, disk_le, manifest_le)
        target_file = root / "cases" / "frozen" / "rw_froz_001.json"
        content = target_file.read_bytes()

        # Flip a single character inside content ('1' -> '2')
        tampered = content.replace(b"rw_froz_001", b"rw_froz_002", 1)
        assert tampered != content
        target_file.write_bytes(tampered)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on cases/frozen/rw_froz_001.json" in str(exc_info.value)

    def test_semantic_json_tampering_is_rejected(self, tmp_path: Path):
        """Altering a candidate name inside a profile fixture is rejected."""
        root = _build_synthetic_dataset(tmp_path, "LF", "CRLF")
        profile_path = root / "profiles" / "frozen" / "P_froz_01.json"
        with open(profile_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["name"] = "Adversarial Injected Candidate Name"
        with open(profile_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on profiles/frozen/P_froz_01.json" in str(exc_info.value)

    def test_non_newline_whitespace_tampering_is_rejected(self, tmp_path: Path):
        """Replacing a regular space with a tab or removing space is rejected."""
        root = _build_synthetic_dataset(tmp_path, "CRLF", "LF")
        target_file = root / "postings" / "frozen" / "J_froz_01.json"
        raw = target_file.read_bytes()

        # Replace first space with tab
        tampered = raw.replace(b" ", b"\t", 1)
        assert tampered != raw
        target_file.write_bytes(tampered)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on postings/frozen/J_froz_01.json" in str(exc_info.value)

    def test_newline_structural_alterations_are_rejected(self, tmp_path: Path):
        """Altering line count or inserting extra newlines is rejected."""
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        target_file = root / "cases" / "frozen" / "rw_froz_005.json"
        raw = target_file.read_bytes()

        # Insert double newline
        tampered = raw.replace(b"\n", b"\n\n", 1)
        target_file.write_bytes(tampered)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on cases/frozen/rw_froz_005.json" in str(exc_info.value)

    def test_naked_carriage_return_is_rejected(self, tmp_path: Path):
        """A bare carriage return without newline is rejected as tampering."""
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        target_file = root / "cases" / "frozen" / "rw_froz_006.json"
        raw = target_file.read_bytes()

        # Insert bare \r inside a token (not adjacent to \n)
        tampered = raw.replace(b"case_id", b"case_\rid", 1)
        assert tampered != raw
        assert b"\r\n" not in tampered
        target_file.write_bytes(tampered)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on cases/frozen/rw_froz_006.json" in str(exc_info.value)

    def test_missing_fixture_file_raises_error(self, tmp_path: Path):
        """Deleting a fixture file raises missing file integrity error."""
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        target_file = root / "cases" / "frozen" / "rw_froz_010.json"
        target_file.unlink()

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Missing file: cases/frozen/rw_froz_010.json" in str(exc_info.value)

    def test_zero_byte_truncated_file_raises_error(self, tmp_path: Path):
        """Truncating a fixture file to 0 bytes raises hash mismatch error."""
        root = _build_synthetic_dataset(tmp_path, "CRLF", "CRLF")
        target_file = root / "cases" / "frozen" / "rw_froz_011.json"
        target_file.write_bytes(b"")

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on cases/frozen/rw_froz_011.json" in str(exc_info.value)


class TestManifestSelfDigestTamperResistance:
    """Probe 3: Verify manifest self-digest detects any metadata or structure change."""

    def test_mutating_dataset_partitions_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["dataset_partitions"]["frozen_benchmark_cases"] = 59  # Tampered count

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest self-digest verification failed"):
            verify_dataset_manifest(root)

    def test_mutating_commit_sha_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["baseline_source_commit_sha"] = "0000000000000000000000000000000000000000"

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest self-digest verification failed"):
            verify_dataset_manifest(root)

    def test_mutating_fixture_hash_without_self_digest_update_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        first_key = next(iter(data["fixture_checksums"]))
        data["fixture_checksums"][first_key] = "a" * 64

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest self-digest verification failed"):
            verify_dataset_manifest(root)

    def test_mutating_fixture_hash_WITH_self_digest_recomputed_trips_file_verification(self, tmp_path: Path):
        """If an attacker alters a hash AND recomputes manifest_sha256, fixture check catches it."""
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        first_key = next(iter(data["fixture_checksums"]))
        data["fixture_checksums"][first_key] = "f" * 64
        data["manifest_sha256"] = compute_manifest_self_digest(data)

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert f"Hash mismatch on {first_key}" in str(exc_info.value)

    def test_injecting_rogue_key_into_manifest_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["rogue_key"] = "adversarial_payload"

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest self-digest verification failed"):
            verify_dataset_manifest(root)

    def test_missing_manifest_sha256_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        del data["manifest_sha256"]

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest is missing manifest_sha256 field"):
            verify_dataset_manifest(root)

    def test_empty_manifest_sha256_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["manifest_sha256"] = ""

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest is missing manifest_sha256 field"):
            verify_dataset_manifest(root)

    def test_empty_fixture_checksums_dict_is_detected(self, tmp_path: Path):
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        manifest_path = root / "manifest.json"
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["fixture_checksums"] = {}
        data["manifest_sha256"] = compute_manifest_self_digest(data)

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        with pytest.raises(DatasetIntegrityError, match="Manifest contains no fixture checksums"):
            verify_dataset_manifest(root)


class TestMixedLineEndingsAndEdgeCases:
    """Probe 5: Examine mixed line endings and edge conditions."""

    def test_mixed_line_endings_when_manifest_expects_lf(self, tmp_path: Path):
        """When manifest expects LF, a file with mixed CRLF and LF is normalized cleanly to LF."""
        root = _build_synthetic_dataset(tmp_path, "LF", "LF")
        target_file = root / "cases" / "frozen" / "rw_froz_001.json"
        raw = target_file.read_bytes()
        # Convert first line to CRLF, keep rest LF
        lines = raw.split(b"\n")
        mixed = lines[0] + b"\r\n" + b"\n".join(lines[1:])
        target_file.write_bytes(mixed)

        # Because b"\r\n" in mixed, normalization replaces \r\n with \n -> matches LF manifest!
        summary = verify_dataset_manifest(root)
        assert summary["status"] == "VERIFIED_VALID"
        assert summary["verified_file_count"] == 188

    def test_mixed_line_endings_when_manifest_expects_crlf(self, tmp_path: Path):
        """When manifest expects CRLF, a file with mixed CRLF and LF fails because LF replacement does not yield CRLF."""
        root = _build_synthetic_dataset(tmp_path, "CRLF", "CRLF")
        target_file = root / "cases" / "frozen" / "rw_froz_001.json"
        raw = target_file.read_bytes()
        # Convert first line to LF, keep rest CRLF
        lines = raw.split(b"\r\n")
        mixed = lines[0] + b"\n" + b"\r\n".join(lines[1:])
        target_file.write_bytes(mixed)

        # In mixed, b"\r\n" is present, so elif b"\r\n" in raw triggers, converting \r\n to \n (LF).
        # But expected is CRLF! So it correctly fails hash mismatch.
        with pytest.raises(DatasetIntegrityError) as exc_info:
            verify_dataset_manifest(root)
        assert "Hash mismatch on cases/frozen/rw_froz_001.json" in str(exc_info.value)
