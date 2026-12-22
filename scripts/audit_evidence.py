"""Run repeatable local release checks and write their measured results."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import sysconfig


def run(name: str, command: list[str], root: Path, env: dict[str, str], artifacts: Path):
    executable = ["cmd.exe", "/d", "/c", *command] if os.name == "nt" and command[0] == "npm.cmd" else command
    with (artifacts / f"{name}.log").open("wb") as output:
        result = subprocess.run(executable, cwd=root, env=env, stdout=output, stderr=subprocess.STDOUT)
    print(f"{name}: exit {result.returncode}", flush=True)
    return name, command, result.returncode


def summary(name: str, artifacts: Path) -> str:
    if name == "offline":
        log = (artifacts / "offline.log").read_text(encoding="utf-8", errors="replace")
        values = re.findall(r"\b(\d+ (?:passed|failed|skipped|deselected|warnings?))\b", log)
        coverage_path = artifacts / "coverage.json"
        if coverage_path.exists():
            totals = json.loads(coverage_path.read_text(encoding="utf-8"))["totals"]
            values.append(f'{totals["percent_covered"]:.2f}% line coverage ({totals["covered_lines"]}/{totals["num_statements"]})')
        return ", ".join(values)
    if name == "vitest" and (artifacts / "vitest.json").exists():
        totals = json.loads((artifacts / "vitest.json").read_text(encoding="utf-8"))
        return f'{totals["numPassedTests"]} passed, {totals["numFailedTests"]} failed, {totals["numPendingTests"]} pending'
    if name in {"collection", "playwright-list"}:
        log = (artifacts / f"{name}.log").read_text(encoding="utf-8", errors="replace")
        counts = re.findall(r"(?:\d+ tests? collected|Total: \d+ tests? in \d+ files?)", log)
        return counts[-1] if counts else ""
    if name == "pip-audit" and (artifacts / "pip-audit.json").exists():
        data = json.loads((artifacts / "pip-audit.json").read_text(encoding="utf-8"))
        dependencies = data["dependencies"]
        counts = [
            f'{package["name"]} {package["version"]} ({len(package["vulns"])})'
            for package in dependencies if package.get("vulns")
        ]
        skipped = sum("skip_reason" in package for package in dependencies)
        return f"{len(dependencies) - skipped} packages checked, {skipped} skipped. " + (", ".join(counts) or "No advisories reported")
    return ""


def source_snapshot(root: Path) -> tuple[str, str, str]:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    diff = subprocess.check_output(["git", "diff", "--binary", "HEAD", "--"], cwd=root)
    status = subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=normal"], cwd=root)
    return head, hashlib.sha256(diff + status).hexdigest(), "present" if status.strip() else "none"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("docs/EVIDENCE.md"))
    parser.add_argument("--label", required=True)
    parser.add_argument("--advisories", action="store_true", help="Query package advisories through pip-audit")
    args = parser.parse_args()
    root = args.root.resolve()
    head, fingerprint, changes = source_snapshot(root)
    artifacts = args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=False)
    output = args.output.resolve()
    report_root = output.parent
    report_root.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("E2E_BASE_URL", None)
    env.pop("JOBPILOT_TEST_DATABASE_URL", None)
    env.pop("JOBPILOT_TEST_REDIS_URL", None)
    env.update(
        COVERAGE_FILE=str(artifacts / ".coverage"),
        ENABLE_BACKGROUND_SERVICES="false",
        LIVE_DISCOVERY_ENABLED="false",
        # Collection does not connect to a database. The runner requires a DSN to list cases.
        JOBPILOT_E2E_DATABASE_URL="postgresql+psycopg://jobpilot@127.0.0.1:5432/jobpilot_e2e",
    )
    python = sys.executable
    site_packages = sysconfig.get_path("purelib")
    npm = "npm.cmd" if os.name == "nt" else "npm"
    checks = {
        "offline": [python, "-m", "coverage", "run", "--source=backend/app", "-m", "pytest",
                    "-m", "not postgres and not redis", "-q"],
        "collection": [python, "-m", "pytest", "--collect-only", "-q"],
        "typecheck": [npm, "run", "typecheck", "--prefix", "frontend"],
        "vitest": [npm, "run", "test", "--prefix", "frontend", "--", "--reporter=json",
                   f"--outputFile={artifacts / 'vitest.json'}"],
        "build": [npm, "run", "build", "--prefix", "frontend"],
        "playwright-list": [npm, "run", "test:e2e", "--prefix", "frontend", "--", "--list",
                            "--project=chromium", "--reporter=list"],
        "lockfile": ["uv", "lock", "--check", "--offline"],
        "compile": [python, "-m", "compileall", "-q", "backend/app", "backend/migrations"],
    }
    if args.advisories:
        checks["pip-audit"] = [python, "-m", "pip_audit", "--path", site_packages,
                               "--format", "json", "--output", str(artifacts / "pip-audit.json"),
                               "--progress-spinner", "off"]
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(run, name, command, root, env, artifacts) for name, command in checks.items()]
        results = [future.result() for future in futures]
    if (artifacts / ".coverage").exists():
        results.append(run("coverage", [python, "-m", "coverage", "json", "-o", str(artifacts / "coverage.json")],
                           root, env, artifacts))
    same_source = source_snapshot(root) == (head, fingerprint, changes)
    rows = [
        "# Hire-Steward verification evidence", "", f"Run label `{args.label}`.",
        "", f"Source HEAD `{head}`. Local source changes at start: {changes}.",
        f"Source snapshot after checks: {'unchanged' if same_source else 'changed during checks'}.",
        "", "PostgreSQL, Redis, live provider calls and browser execution require separate acceptance runs.",
        "", "| Check | Exit code | Observed result |", "|---|---:|---|",
    ]
    rows.extend(f"| {name} | {code} | {summary(name, artifacts)} |" for name, _, code in results)
    rows.extend(["", "## Regeneration", "",
                 "Use the project Python environment with coverage installed and the locked frontend dependencies.",
                 "Provide a fresh local artifact directory. Add `--advisories` with pip-audit installed for the dependency check.",
                 "This run lists browser tests without executing them.", "",
                 "```text",
                 "python scripts/audit_evidence.py --label local --artifacts test-results/evidence-local",
                 "```", "", "## Commands", ""])
    for name, command, _ in results:
        parts = [
            "python" if part == python else "<site-packages>" if part == site_packages
            else part.replace(str(artifacts), "<artifacts>")
            for part in command
        ]
        rows.append(f"- {name} — `{shlex.join(parts)}`")
    output.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return int(not same_source or any(code for _, _, code in results))


if __name__ == "__main__":
    raise SystemExit(main())
