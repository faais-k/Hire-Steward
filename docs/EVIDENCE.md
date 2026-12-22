# Hire-Steward verification evidence

Run label `baseline`.

Source HEAD `2b930b4379aee28ccb62842839f376fde180a812`. Tracked changes at report time: none.

PostgreSQL, Redis, live provider calls and browser execution require separate acceptance runs.

| Check | Exit code | Observed result |
|---|---:|---|
| offline | 0 | 1812 passed, 1 skipped, 157 deselected, 9 warnings, 86.99% line coverage (20930/24060) |
| collection | 0 | 1970 tests collected |
| typecheck | 0 |  |
| vitest | 0 | 130 passed, 0 failed, 0 pending |
| build | 0 |  |
| playwright-list | 0 | Total: 577 tests in 69 files |
| lockfile | 0 |  |
| compile | 0 |  |
| pip-audit | 1 | 103 packages checked, 0 skipped. chromadb 1.5.9 (5), filelock 4.2.12 (30), opentelemetry-api 1.45.1 (1), orjson 3.13.0 (8), pillow 13.0.0 (1), pytest 8.4.2 (2), starlette 0.52.1 (10) |
| coverage | 0 |  |

## Regeneration

Use the project Python environment with coverage installed and the locked frontend dependencies.
Provide a fresh local artifact directory. Add `--advisories` with pip-audit installed for the dependency check.
This run lists browser tests without executing them.

```text
python scripts/audit_evidence.py --label local --artifacts test-results/evidence-local
```

## Commands

- offline — `python -m coverage run --source=backend/app -m pytest -m 'not postgres and not redis' -q`
- collection — `python -m pytest --collect-only -q`
- typecheck — `npm.cmd run typecheck --prefix frontend`
- vitest — `npm.cmd run test --prefix frontend -- --reporter=json '--outputFile=<artifacts>\vitest.json'`
- build — `npm.cmd run build --prefix frontend`
- playwright-list — `npm.cmd run test:e2e --prefix frontend -- --list --project=chromium --reporter=list`
- lockfile — `uv lock --check --offline`
- compile — `python -m compileall -q backend/app backend/migrations`
- pip-audit — `python -m pip_audit --path '<site-packages>' --format json --output '<artifacts>\pip-audit.json' --progress-spinner off`
- coverage — `python -m coverage json -o '<artifacts>\coverage.json'`
