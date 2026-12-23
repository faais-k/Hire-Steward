"""Exercise the subprocess boundary with synthetic protocol messages only."""

from queue import Empty, Queue
import shutil

import pytest

from backend.app.services import browser_dispatch


_PACKET = browser_dispatch.BrowserPacket(
    "test-posting", "test-application", 1, "http://127.0.0.1:18080/apply",
    "fixture-fingerprint", "", "", {"name": "private-fixture-value"},
)
_UNAVAILABLE = {"status": "ACTION_NEEDED", "reason": "BROWSER_EXECUTOR_UNAVAILABLE"}


def test_node_spawn_failure_reports_only_a_safe_category(monkeypatch):
    def unavailable(*args, **kwargs):
        raise FileNotFoundError("private-fixture-value")

    monkeypatch.setattr(browser_dispatch.subprocess, "Popen", unavailable)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, diagnostics=diagnostics) == _UNAVAILABLE
    assert any("stage=spawn category=node_spawn_failed" in event for event in diagnostics)
    assert "private-fixture-value" not in " ".join(diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
@pytest.mark.parametrize(("body", "category"), [
    ("process.exitCode = 1;", "process_exit_before_response"),
    ("process.exitCode = 0;", "no_protocol_response"),
    ("process.stdout.write('private-fixture-value\\n');", "malformed_protocol_response"),
    ("process.stdout.write('x'.repeat(65_537) + '\\n');", "malformed_protocol_response"),
])
def test_node_protocol_failures_do_not_disclose_stdout_or_stderr(monkeypatch, tmp_path, body, category):
    executor = tmp_path / "synthetic.mjs"
    executor.write_text(
        "await new Promise((resolve) => process.stdin.once('data', resolve));\n"
        "process.stdin.pause();\n"
        "process.stderr.write('private-fixture-value\\n"
        "HS_BROWSER_TRACE chrome_launch started 0\\n"
        "HS_BROWSER_TRACE chrome_launch private-fixture-value 1\\n');\n"
        + body,
        encoding="utf-8",
    )
    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, diagnostics=diagnostics) == _UNAVAILABLE
    assert any(f"category={category}" in event for event in diagnostics)
    assert "stage=chrome_launch category=started elapsed_ms=0" in diagnostics
    assert "private-fixture-value" not in " ".join(diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_trace_is_not_forwarded_without_an_explicit_test_collector(monkeypatch, tmp_path):
    executor = tmp_path / "synthetic.mjs"
    executor.write_text(
        "await new Promise((resolve) => process.stdin.once('data', resolve));\n"
        "process.stdin.pause();\n"
        "console.log(JSON.stringify({status: 'PREVIEW', traced: process.env.HIRE_STEWARD_TEST_BROWSER_TRACE === '1'}));\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    monkeypatch.setenv("HIRE_STEWARD_TEST_BROWSER_TRACE", "1")
    assert browser_dispatch._run(_PACKET) == {"status": "PREVIEW", "traced": False}


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_missing_module_is_classified_without_printing_its_filename(monkeypatch, tmp_path):
    executor = tmp_path / "synthetic.mjs"
    executor.write_text("import './private-fixture-value.mjs';\n", encoding="utf-8")
    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, diagnostics=diagnostics) == _UNAVAILABLE
    assert "stage=node_module category=module_load_failed" in diagnostics
    assert "private-fixture-value" not in " ".join(diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_no_review_response_within_deadline_has_its_own_category(monkeypatch, tmp_path):
    class ExpiredQueue(Queue):
        def get(self, *args, **kwargs):
            raise Empty

    executor = tmp_path / "synthetic.mjs"
    executor.write_text("await new Promise((resolve) => process.stdin.once('end', resolve));\n"
                        "process.stdin.resume();\n", encoding="utf-8")
    monkeypatch.setattr(browser_dispatch, "Queue", ExpiredQueue)
    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, diagnostics=diagnostics) == _UNAVAILABLE
    assert any("stage=read_preview category=protocol_timeout" in event for event in diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_closed_executor_input_is_reported_as_process_io_failure(monkeypatch, tmp_path):
    executor = tmp_path / "synthetic.mjs"
    executor.write_text("process.stdin.resume();\n", encoding="utf-8")
    spawn = browser_dispatch.subprocess.Popen

    def spawn_with_closed_input(*args, **kwargs):
        process = spawn(*args, **kwargs)
        assert process.stdin is not None
        process.stdin.close()
        return process

    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    monkeypatch.setattr(browser_dispatch.subprocess, "Popen", spawn_with_closed_input)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, diagnostics=diagnostics) == _UNAVAILABLE
    assert any("stage=write_input category=process_io_failed" in event for event in diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_response_loss_after_permit_keeps_uncertain_status(monkeypatch, tmp_path):
    executor = tmp_path / "synthetic.mjs"
    executor.write_text(
        "import {createInterface} from 'node:readline';\n"
        "const channel = createInterface({input: process.stdin});\n"
        "const input = channel[Symbol.asyncIterator]();\n"
        "await input.next();\n"
        "console.log(JSON.stringify({status: 'READY_TO_POST'}));\n"
        "await input.next();\n"
        "process.exitCode = 1;\n"
        "channel.close(); process.stdin.pause();\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    diagnostics = []
    result = browser_dispatch._run(_PACKET, "f" * 64, lambda: 1, diagnostics=diagnostics)
    assert result == {"status": "CONFIRMATION_UNKNOWN", "reason": "BROWSER_EXECUTOR_UNAVAILABLE"}
    assert any("stage=read_receipt category=process_exit_before_response" in event for event in diagnostics)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node subprocess diagnostics")
def test_denial_survives_scratch_cleanup_failure(monkeypatch, tmp_path, caplog):
    executor = tmp_path / "denied.mjs"
    executor.write_text(
        "import {createInterface} from 'node:readline';\n"
        "const channel = createInterface({input: process.stdin});\n"
        "const input = channel[Symbol.asyncIterator]();\n"
        "await input.next();\n"
        "console.log(JSON.stringify({status: 'READY_TO_POST'}));\n"
        "if (!(await input.next()).done) throw new Error('unexpected permit');\n",
        encoding="utf-8",
    )
    directory = browser_dispatch.TemporaryDirectory

    class FailingCleanup:
        def __init__(self, *args, **kwargs):
            self.directory = directory(*args, **kwargs)
            self.name = self.directory.name

        def cleanup(self):
            self.directory.cleanup()
            raise PermissionError(13, "fixture cleanup error", "private-fixture-value")

        def __enter__(self):
            return self.name

        def __exit__(self, *args):
            self.cleanup()

    calls = []

    def deny():
        calls.append("permit")
        raise browser_dispatch.BrowserDispatchError("CANDIDATE_PLAN_APPROVAL_REQUIRED")

    monkeypatch.setattr(browser_dispatch, "_EXECUTOR", executor)
    monkeypatch.setattr(browser_dispatch, "TemporaryDirectory", FailingCleanup)
    diagnostics = []
    assert browser_dispatch._run(_PACKET, "f" * 64, deny, diagnostics=diagnostics) == {
        "status": "ACTION_NEEDED", "reason": "CANDIDATE_PLAN_APPROVAL_REQUIRED",
    }
    assert calls == ["permit"]
    assert any("category=authorization_denied" in line for line in diagnostics)
    assert "exception=PermissionError errno=13" in caplog.text
    assert "path_category=executor_scratch" in caplog.text
    assert "private-fixture-value" not in caplog.text
