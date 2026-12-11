import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

import pytest


@pytest.fixture
def tmp_path():
    # Inventory intentionally rejects every path under /tmp. On Windows, keep
    # the existing temporary root and its inherited permissions.
    parent = Path(tempfile.gettempdir() if os.name == "nt" else Path.home()).resolve()
    root = parent / f"hire-steward-inventory-test-{uuid4().hex}"
    root.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        yield root
    finally:
        assert root.resolve().parent == parent
        shutil.rmtree(root)


def _write(root, relative, contents):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return path


def test_preview_only_reads_relevant_personal_documents(tmp_path, monkeypatch):
    from backend.app import evidence_inventory

    allowed = {
        "Project/README.md": b"a concise personal project readme",
        "Project/docs/API Spec.md": b"an interface description",
        "Portfolio/Project Report.pdf": b"synthetic project report",
        "Career/Cloud Certification.pdf": b"synthetic credential",
    }
    for path, content in allowed.items():
        _write(tmp_path, path, content)
    blocked = [
        "Project/.git/README.md", "Project/.env", "Project/node_modules/README.md",
        "Project/Chrome Profile/README.md", "Archives/Resume.pdf", "Company/Work Reports/Project Report.pdf",
        "Project/docs/API keys.md", "Project/docs/Sensitive Credentials.md", "Project/docs/unrelated.csv",
        "reference-repos/Example/README.md", "Project/README.exe", "Project/README.zip",
        "Project/SWARM-LENS/README.md", "Project/docs/Swarm Lens Technical Notes.md",
    ]
    for path in blocked:
        _write(tmp_path, path, b"must never be opened")
    original = evidence_inventory._open_candidate
    opened = []

    def record(path, *args):
        opened.append(path.relative_to(tmp_path).as_posix())
        return original(path, *args)

    monkeypatch.setattr(evidence_inventory, "_open_candidate", record)
    result = evidence_inventory.preview_inventory(tmp_path)

    assert set(opened) == set(allowed)
    assert {item["path"]: item["sha256"] for item in result["candidates"]} == {
        path: hashlib.sha256(content).hexdigest() for path, content in allowed.items()
    }


def test_preview_manifest_distinguishes_unchanged_changed_and_duplicate_files(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    _write(tmp_path, "Same/README.md", b"same")
    _write(tmp_path, "Changed/README.md", b"original")
    prior = preview_inventory(tmp_path)
    manifest = _write(tmp_path, "prior-inventory.json", json.dumps(prior).encode())
    _write(tmp_path, "Changed/README.md", b"updated")
    _write(tmp_path, "Copy/README.md", b"same")
    result = preview_inventory(tmp_path, prior_manifest=manifest)

    assert {item["path"]: (item["change"], item["duplicate"]) for item in result["candidates"]} == {
        "Changed/README.md": ("changed", False), "Copy/README.md": ("new", True),
        "Same/README.md": ("current", True),
    }


def test_preview_never_reads_hardlinks_or_symlinks(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    root = tmp_path / "personal"
    root.mkdir()
    outside = _write(tmp_path, "company/README.md", b"must never be opened")
    os.link(outside, root / "README.md")
    try:
        (root / "linked-folder").symlink_to(outside.parent, target_is_directory=True)
        (root / "CV.pdf").symlink_to(outside)
    except OSError:
        pass  # Windows symlink creation can require a separate OS permission.

    assert preview_inventory(root)["candidates"] == []


def test_preview_limits_depth_bytes_and_prints_counts_only(tmp_path, monkeypatch, capsys):
    from backend.app import evidence_inventory

    _write(tmp_path, "README.md", b"1234")
    _write(tmp_path, "Portfolio/Resume.pdf", b"5678")
    _write(tmp_path, "Portfolio/Deep/README.md", b"beyond selected depth")
    monkeypatch.setattr(evidence_inventory, "MAX_DEPTH", 1)
    monkeypatch.setattr(evidence_inventory, "MAX_TOTAL_BYTES", 7)

    assert evidence_inventory.main(["--root", str(tmp_path), "--counts-only"]) == 0
    output = capsys.readouterr().out
    assert "README" not in output and "Resume" not in output and "sha256" not in output
    result = json.loads(output)
    assert result["candidates"] == 1 and result["bytes_hashed"] == 4
    assert set(result["limits_reached"]) == {"depth", "aggregate_bytes"}


def test_preview_honors_entry_and_file_caps(tmp_path, monkeypatch):
    from backend.app import evidence_inventory

    for name in ("Design.md", "Requirements.md", "README.md"):
        _write(tmp_path, name, b"example")
    monkeypatch.setattr(evidence_inventory, "MAX_ENTRIES", 2)
    monkeypatch.setattr(evidence_inventory, "MAX_FILES", 1)

    result = evidence_inventory.preview_inventory(tmp_path)

    assert result["summary"]["entries_examined"] == 2
    assert result["summary"]["candidates"] == 1
    assert set(result["summary"]["limits_reached"]) == {"entries", "files"}


def test_manifest_from_another_root_is_rejected(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    first = _write(tmp_path, "First/README.md", b"one").parent
    second = _write(tmp_path, "Second/README.md", b"another").parent
    manifest = _write(tmp_path, "prior-inventory.json", json.dumps(preview_inventory(first)).encode())

    with pytest.raises(ValueError, match="INVALID_PRIOR_MANIFEST"):
        preview_inventory(second, prior_manifest=manifest)


def test_segment_resume_is_scoped_and_reports_only_its_removed_candidates(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    removed = _write(tmp_path, "One/README.md", b"will be removed")
    _write(tmp_path, "One/docs/Design.md", b"original design")
    _write(tmp_path, "Two/README.md", b"sibling")
    baseline = preview_inventory(tmp_path, segment="One")
    assert [item["path"] for item in baseline["candidates"]] == ["One/README.md", "One/docs/Design.md"]
    manifest = _write(tmp_path, "inventory-one.json", json.dumps(baseline).encode())

    removed.unlink()
    _write(tmp_path, "One/docs/Design.md", b"updated design")
    current = preview_inventory(tmp_path, segment="One", prior_manifest=manifest)

    assert current["removed_paths"] == ["One/README.md"]
    assert current["summary"]["removed"] == 1
    assert current["summary"]["changed"] == 1
    for scope in ({}, {"segment": "Two"}, {"segment": "One", "shallow": True}):
        with pytest.raises(ValueError, match="INVALID_PRIOR_MANIFEST"):
            preview_inventory(tmp_path, prior_manifest=manifest, **scope)


def test_root_shallow_is_independent_of_capped_nested_folders(tmp_path, monkeypatch):
    from backend.app import evidence_inventory

    _write(tmp_path, "README.md", b"top-level document")
    for name in ("Design.md", "Requirements.md", "README.md"):
        _write(tmp_path, f"One/{name}", b"nested example")
    monkeypatch.setattr(evidence_inventory, "MAX_ENTRIES", 3)

    root = evidence_inventory.preview_inventory(tmp_path, shallow=True)

    assert root["summary"]["complete"] is True
    assert [item["path"] for item in root["candidates"]] == ["README.md"]


def test_incomplete_scan_does_not_announce_removals(tmp_path, monkeypatch):
    from backend.app import evidence_inventory

    _write(tmp_path, "One/README.md", b"a smaller document")
    _write(tmp_path, "One/Design.md", b"a document which exceeds the new scan cap")
    baseline = evidence_inventory.preview_inventory(tmp_path, segment="One")
    manifest = _write(tmp_path, "inventory-one.json", json.dumps(baseline).encode())
    monkeypatch.setattr(evidence_inventory, "MAX_TOTAL_BYTES", 20)

    result = evidence_inventory.preview_inventory(tmp_path, segment="One", prior_manifest=manifest)

    assert result["summary"]["complete"] is False
    assert result["summary"]["removed"] is None
    assert result["removed_paths"] is None


def test_legacy_manifest_is_usable_only_for_original_root_scope(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    _write(tmp_path, "One/README.md", b"legacy project")
    current = preview_inventory(tmp_path)
    legacy = {key: current[key] for key in ("root_fingerprint", "candidates")}
    legacy["format"] = "hire-steward-evidence-inventory-v1"
    manifest = _write(tmp_path, "legacy-inventory.json", json.dumps(legacy).encode())

    assert preview_inventory(tmp_path, prior_manifest=manifest)["summary"]["current"] == 1
    with pytest.raises(ValueError, match="INVALID_PRIOR_MANIFEST"):
        preview_inventory(tmp_path, prior_manifest=manifest, segment="One")


@pytest.mark.parametrize("segment", ["../personal", "One/../Two", "C:/personal", "company", "One/.git", "Swarm-Lens", "tmp"])
def test_segment_rejects_unsafe_selection(tmp_path, segment):
    from backend.app.evidence_inventory import preview_inventory

    with pytest.raises(ValueError, match="INVALID_SELECTION"):
        preview_inventory(tmp_path, segment=segment)


def test_preview_rejects_an_excluded_root_component(tmp_path):
    from backend.app.evidence_inventory import preview_inventory

    root = _write(tmp_path, "tmp/Personal/README.md", b"unreadable by policy").parent
    with pytest.raises(ValueError, match="^EXCLUDED_PATH$"):
        preview_inventory(root)


def test_selected_file_rechecks_same_manifest_bytes_without_printing_details(tmp_path, capsys):
    from backend.app import evidence_inventory

    selected = _write(tmp_path, "One/README.md", b"selected synthetic source")
    _write(tmp_path, "Two/Design.md", b"outside the selected segment")
    baseline = evidence_inventory.preview_inventory(tmp_path, segment="One")
    manifest = _write(tmp_path, "inventory-one.json", json.dumps(baseline).encode())
    args = ["--root", str(tmp_path), "--segment", "One", "--prior-manifest", str(manifest), "--check-file"]

    assert evidence_inventory.main([*args, "One/README.md"]) == 0
    assert json.loads(capsys.readouterr().out) == {"matches_manifest": True}
    assert evidence_inventory.main([*args, "Two/Design.md"]) == 2
    assert evidence_inventory.main([*args, "../One/README.md"]) == 2
    selected.write_bytes(b"changed synthetic source")
    assert evidence_inventory.main([*args, "One/README.md"]) == 2
    selected.unlink()
    assert evidence_inventory.main([*args, "One/README.md"]) == 2
    error_output = capsys.readouterr()
    assert not error_output.out
    assert all(value not in error_output.err for value in ("README", "Design", str(tmp_path), baseline["candidates"][0]["sha256"]))


def test_segment_counts_only_omits_removed_paths_and_scope(tmp_path, capsys):
    from backend.app import evidence_inventory

    removed = _write(tmp_path, "Portfolio/README.md", b"synthetic source")
    baseline = evidence_inventory.preview_inventory(tmp_path, segment="Portfolio")
    manifest = _write(tmp_path, "inventory-portfolio.json", json.dumps(baseline).encode())
    removed.unlink()

    assert evidence_inventory.main([
        "--root", str(tmp_path), "--segment", "Portfolio", "--prior-manifest", str(manifest), "--counts-only",
    ]) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["removed"] == 1
    assert all(value not in output for value in ("Portfolio", "README", "sha256", "fingerprint"))
