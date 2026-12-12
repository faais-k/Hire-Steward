# Hire-steward — Operations and Deployment Runbook

**Release-candidate operating scope (2026-11-29).** The Windows host runs one FastAPI process with persistent Chroma storage. Compose provides PostgreSQL and Redis. The isolated test environments exercise migrations, durable work and recovery. Greenhouse, Lever and Ashby each have a recorded public read. Persistent recovery was verified in a new isolated pair of PostgreSQL clusters with synthetic fixtures. Installed Ollama inference, paid hosted inference and recovery of an owner workspace remain unverified. Consult the [release ledger](codex-execution/EVIDENCE.md) for the source revision and results of each check.

## 1. Deployment stages

### Local development

- Start the Compose PostgreSQL and Redis services. Run the API from the locked Python environment and build the React workbench with the frontend lockfile.
- Watch/reload features may be enabled only in development.
- PostgreSQL's host port binds to loopback. Run the API on `127.0.0.1` during local development.

### Stage 3 isolated browser and evidence setup

Install with `uv sync --locked` and `npm ci --prefix frontend`. The browser executor requires Node.js 24 and the installed Chrome channel. The runtime rejects browser destinations outside the exact configured loopback URL. Use `jobpilot_test`, `jobpilot_e2e` or an in-memory SQLite database for isolated execution. Keep the existing owner launcher and database outside this test.

Run `node --test frontend/tests/browser-executor.node.mjs` for the actual local employer network contract. Run `uv run --locked --no-env-file pytest backend/tests/integration/test_lever_dispatch_workflow.py -k browser_executor -m 'not postgres' -q` for exact FR-37 approval, receipt settlement, one-shot replay and cancellation with synthetic data. The first cut uses `HIRE_STEWARD_BROWSER_TEST_TARGET` and `HIRE_STEWARD_BROWSER_TEST_POSTING` only in a dedicated verification process. Set `HIRE_STEWARD_BROWSER_STOP=true` to fence the browser channel at startup. In Fieldwork, queued browser work can be cancelled from its delivery panel or System Health. For unknown outcomes, check the employer record and reconcile through the existing history action.

The interactive test contract loads the employer draft and its fixed documents step. If Fieldwork displays an assistance notification, follow the displayed employer link in a separate tab, complete the employer's step yourself and select **Reinspect employer draft**. Review the current form and authorize the exact packet again. While the worker is filling the form, **Cancel before submission** stops the task before durable submission intent. Once submission starts, use the receipt and the reconciliation path. [Interactive form contract](decisions/ADR-0045-interactive-loopback-application-contract.md).

Use the Evidence Library's personal project folder chooser to preview names locally. Approve individual file selections and privacy classifications before import. Public GitHub text files require their repository in `EVIDENCE_GITHUB_REPOSITORIES` and exact entries such as `owner/repo:docs/architecture.md` in `EVIDENCE_GITHUB_FILES`. Private company reports stay excluded. For PDFs, the saved preview provides page references and exact passage offsets. Image-only scans require a text-based export or separately approved OCR. [Browser scope](decisions/ADR-0043-reviewed-browser-form-execution.md) · [PDF extraction](decisions/ADR-0044-page-backed-pdf-evidence.md).

### Local daily-use profile

- Build frontend assets and serve through the intended local deployment path.
- Keep PostgreSQL and Redis in their named volumes. Keep evidence files in the configured private host directory.
- Run API/worker as non-root where practical.
- Configure restart policies, health checks and bounded resources.
- Do not mount editable source code in a production-like container unless development mode requires it.

### Remote/always-on host (future)

- Must use a separate production Compose overlay/config and threat-model review.
- Add authentication, TLS ingress, host firewall, encrypted backups, secret management, monitoring and restore rehearsal.
- Never expose PostgreSQL, browser debugging ports or internal worker ports to the public internet.

Use Compose overrides designed for the deployment environment. [Compose deployment guidance](https://docs.docker.com/compose/how-tos/production/).

## 2. Compose services

The root `compose.yaml` defines PostgreSQL `db` and Redis `redis`. Each has a health check, a dedicated named data volume, and a loopback-only published port. Compose reads the ignored root `.env` file. The API, scheduler and worker run in the host process.

The dedicated services used PostgreSQL 17.11 from `postgres@sha256:665dc7b37ac52a17e298511414c21d23ffa4e6a6ef6225b3e5d59c7afb35e994` and Redis 7.4.9 from `redis@sha256:6ab0b6e7381779332f97b8ca76193e45b0756f38d4c0dcda72dbb3c32061ab99`. Use these image references in a disposable Compose override to reproduce the service versions. The default Redis tag tracks the Redis 7 Alpine release line.

Set a unique base64url `HIRE_STEWARD_REDIS_PASSWORD` of 32 to 128 characters in the untracked environment file and use the same environment for Compose and Uvicorn. Set `HIRE_STEWARD_REDIS_PORT` to override port 6379. Redis persists accepted messages with the append-only log. The System status API reports whether Redis is configured and connected. The worker falls back to canonical PostgreSQL claiming through Redis downtime and resumes stream delivery when Redis recovers. See [ADR-0023](decisions/ADR-0023-redis-task-dispatch-and-cache.md).

The personal launcher disables the worker and scheduler at startup by default. Use `-EnableBackgroundServices` to run local background jobs. On the installed Fieldwork release, both modes keep live discovery disabled. The automation build adds a separate, exact-board opt-in documented below. System worker controls operate on the in-process worker, and an unavailable worker returns HTTP 503.

The manual and scheduled discovery paths use the same persisted provider caps and cooldown after throttling. A failed permit check prevents the outbound read. See [ADR-0026](decisions/ADR-0026-persist-public-source-request-caps.md).

## 3. Configuration

| Setting | Purpose |
| --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` | Compose initialization and the loopback host port. Keep these aligned with `DATABASE_URL` for a new deployment. |
| `DATABASE_URL` | The host application's PostgreSQL URL and Alembic target. |
| `HIRE_STEWARD_REDIS_PASSWORD`, `HIRE_STEWARD_REDIS_PORT` | Compose and host Redis configuration. The default port is 6379. |
| `EVIDENCE_STORAGE_ROOT`, `EVIDENCE_MAX_VERSION_BYTES`, `EVIDENCE_MAX_TOTAL_BYTES`, `EVIDENCE_MAX_CONCURRENT_UPLOADS`, `EVIDENCE_RECONCILIATION_GRACE_SECONDS` | Absolute private evidence directory and optional upload/reconciliation limits in `.env.example`. |
| `VECTOR_STORAGE_ROOT` | Absolute private directory for the derived Chroma collections. Defaults to the HireSteward workspace vector directory under platform application data. Use a separate root for each workspace and a single application process per root. |
| `ENABLE_BACKGROUND_SERVICES`, `LIVE_DISCOVERY_ENABLED` | Explicit background and external-discovery switches. Keep live discovery disabled during verification. |
| `HIRE_STEWARD_OLLAMA_BASE_URL` | Optional literal HTTP loopback base URL for Ollama. |
| `HIRE_STEWARD_OLLAMA_MODEL` | Model tag for optional local inference. Use `llama3.2:1b` for the lightweight configuration. |
| `HIRE_STEWARD_GROQ_API_KEY`, `HIRE_STEWARD_GEMINI_API_KEY`, `HIRE_STEWARD_OPENAI_API_KEY`, `HIRE_STEWARD_ANTHROPIC_API_KEY` | Hosted credential slots. The automation build permits only the separately enabled, individually approved Groq ranking action in the workbench. |

The committed `.env.example` must contain placeholders only. Start-up should fail with a clear safe message when critical configuration is missing. Do not print secret-bearing settings as part of diagnostic output.

Provider credentials belong in a private process environment or an owner-readable local JSON file outside the checkout. The Windows launcher runs with `--no-env-file`. It reads the PostgreSQL password from the workspace `.env` when needed and passes inherited process variables to Uvicorn. Hosted keys in `.env` require the explicit import switch below. AI diagnostics report configuration without returning key values.

### Opt-in automation configuration

These switches apply to the automation development checkout. The installed Fieldwork release uses `0020_profile_revisions`. Use the backed-up upgrade procedure before running a newer build against the personal database.

- **Provider file.** Create a UTF-8 JSON object in a private local directory. Use only `HIRE_STEWARD_GROQ_API_KEY`, `HIRE_STEWARD_GEMINI_API_KEY`, `HIRE_STEWARD_OPENAI_API_KEY`, `HIRE_STEWARD_ANTHROPIC_API_KEY`, `HIRE_STEWARD_OLLAMA_BASE_URL` or `HIRE_STEWARD_OLLAMA_MODEL`. Values are strings. Limit access to the Windows account running Hire-Steward. Supply its absolute path with `-ProviderConfigFile` or `HIRE_STEWARD_PROVIDER_CONFIG_FILE`. Individual variables in the process take precedence, including explicit empty values. The app rejects malformed files, unrecognized keys, duplicates, links and files over 16 KiB. A rejected file leaves inherited settings available and reports `INVALID_PROVIDER_CONFIG_FILE`.
- **Keys already in `.env`.** Use `-ImportProviderKeysFromDotEnv` by itself to pass the four hosted AI keys to the app child process. Keep the file private. This switch leaves the launcher database preflight and every external-action opt-in in force. [Credential setup](operations/PROVIDER_CONFIGURATION.md).
- **Discovery.** Set `HIRE_STEWARD_REDIS_PASSWORD` in the private launcher shell and confirm the existing Redis endpoint is healthy. Use `-EnableBackgroundServices -EnableLiveDiscovery -LiveDiscoveryBoards @('provider/approved-board')` with real, explicitly permitted employer handles. The argument shown is a template. Provider names are `greenhouse`, `lever` and `ashby`. Keep Ashby casing exact. In **Source Registry**, verify current terms, enable the provider and enable its board subscription. Removing a board from the launcher list prevents manual sync and worker polling after restart. The launcher defaults to workers and live discovery disabled.
- **Hosted ranking.** `-EnableHostedDrafts` adds an optional, per-request Groq action in **Preparation** when a key and budget are available. Use a posting from a recent successful observation on an authorized board. **Review Groq request** displays the estimate. **Send one Groq request** consumes the single-use approval. The app sends a limited vocabulary of public job requirements to `openai/gpt-oss-20b`, then assembles materials locally. Review the [Groq model card](https://console.groq.com/docs/model/openai/gpt-oss-20b), [service agreement](https://console.groq.com/docs/legal/services-agreement) and [data policy](https://console.groq.com/docs/your-data) before authorizing paid calls. If a request fails after dispatch and usage is unavailable, treat its reservation as outstanding and consult provider usage. Gemini, OpenAI and Anthropic credentials do not activate hosted tailoring.
- **Local Autopilot.** In **Autopilot**, enable the local campaign and choose the scan limit. Queue a scan or opt into the 11 p.m. India-time schedule. Both use a single scan for that local calendar day. Run a healthy worker to process the queue and refresh Autopilot to see outcomes. Ready drafts can be opened in Preparation. Select **Load Autopilot draft** only when you want to replace the current editor text. Review the frozen packet, then select Word or PDF and download each document. Word is available when the PDF font cannot render a character. Stop Autopilot to prevent pending work from advancing. [Campaign decision](decisions/ADR-0034-local-campaign.md).
- **Greenhouse form preview.** Open a recently observed Greenhouse opportunity in **Preparation** and choose **Load employer questions**. Live discovery, exact board permission, current terms and the shared request budget must all be valid. Review required or sensitive fields and data consent on the official employer portal. The preview does not send answers or attachments. [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html#retrieve-a-job).
- **Gmail connection.** Configure a dedicated Google Desktop OAuth client and private credential storage before using the connection controls. Application email separately requires `-EnableGmailSend`, an exact recipient allowlist, a qualifying current posting and individual confirmation. Keep that switch off during recovery or until the operator has verified the delivery ledger. [Gmail configuration](gmail-connection.md).
- **Controlled Lever submission.** `-EnableLeverSubmission` requires live discovery for the exact authorized Lever site and private operator configuration for its credential and approved posting fingerprints. Prepare and approve the exact packet. Review the application preview and separately confirm sending. Keep this switch off when the employer cannot verify the permitted form fields or during recovery. [Lever configuration and outcome handling](lever-postings-submission.md).

Use deterministic drafting for daily operation on this T480s. It works without model weights, an Ollama daemon or hosted AI keys. The December 1 preflight measured 0.56–0.60 GiB of available physical memory out of 15.88 GiB. The optional 1B model download alone is 1.3 GB, before inference buffers and the rest of the application. The operator left the model uninstalled. Real inference latency, model memory use and output quality on this laptop remain unmeasured. [Official Ollama model listing](https://ollama.com/library/llama3.2:1b).

For optional local inference on a host with sufficient memory, install Ollama separately, choose the model tag in `HIRE_STEWARD_OLLAMA_MODEL`, and confirm that exact tag is installed with `ollama list`. The default tag is `llama3.2:1b` and the default endpoint is `http://127.0.0.1:11434`. Set `OLLAMA_NO_CLOUD=1` in the Ollama daemon's environment and restart the daemon. Hire-Steward requires a daemon that reports cloud disabled through `/api/status` before sending a prompt. Select **Ollama (Local evidence selection)** in Settings, verify facts in Evidence, and generate a draft in Preparation. Ollama selects relevant fact IDs. The app renders the draft and still requires review and approval. If the daemon or model is unavailable, select deterministic drafting in Settings. See [ADR-0029](decisions/ADR-0029-ollama-evidence-selection.md).

`DATABASE_URL` is the single SQLAlchemy/Alembic URL. `backend/alembic.ini` does not contain a second fallback URL; Alembic receives the URL through the runtime environment. Keep the URL host port, database, username, and password aligned with the corresponding Compose `POSTGRES_*` values. Never commit `.env` or use its development password outside a local environment.

## 4. Local database and API commands

Install Python 3.12, uv, Node.js with npm, and Docker Desktop with Compose. Put matching PostgreSQL client tools on `PATH` for native backup and restore drills. The Windows environment used Python 3.12.13, Chroma 1.5.9, uv 0.11.28, Node.js 24.14.1, and npm 10.8.2. Use a new Compose project for a new installation. Run the commands in PowerShell from the repository root.

```powershell
uv lock --check
uv sync --locked --python 3.12
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
npm ci --prefix frontend
npm run build --prefix frontend
```

For a new deployment, edit the template for the intended database and set unique PostgreSQL and Redis passwords. Set `EVIDENCE_STORAGE_ROOT` and `VECTOR_STORAGE_ROOT` to separate absolute, private paths outside the checkout. Set a unique `COMPOSE_PROJECT_NAME` for a new deployment. The template initializes the development database `jobpilot`. Select `jobpilot_workspace` in both `POSTGRES_DB` and `DATABASE_URL` if this is a new personal deployment managed with the native backup command. Reserve that database for personal use. Verify the database name, port, and credentials in `DATABASE_URL` before migrations. Leave live discovery and hosted credentials unset for local verification.

Generate each password separately with the following command. The hexadecimal output is accepted by Redis and needs no escaping in `DATABASE_URL`. Keep the values in the ignored `.env` file. Use a fresh PowerShell session for setup so existing environment variables do not override that file.

```powershell
$secretBytes = New-Object byte[] 32
$randomSource = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $randomSource.GetBytes($secretBytes) } finally { $randomSource.Dispose() }
[BitConverter]::ToString($secretBytes).Replace('-', '')
```

The Compose configuration check validates the file without printing secrets.

The following Compose and migration commands are for a **new installation** on its own project and storage. The existing personal workspace has a separate restart procedure below.

```powershell
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d --wait db redis
docker compose --env-file .env ps
uv run --locked --env-file .env alembic -c backend/alembic.ini upgrade head
uv run --locked --env-file .env alembic -c backend/alembic.ini current
uv run --locked --env-file .env uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

`GET /health` checks process liveness. `GET /ready` checks the database connection, required tables and columns, applied Alembic heads, and the singleton INR/year preference. When background services are enabled, readiness also requires a registered local worker, a durable heartbeat less than 60 seconds old, and live execution and heartbeat threads. A deliberately paused worker continues to send heartbeats and keeps the API ready. For `503 BACKGROUND_WORKER_NOT_READY`, check System Diagnostics for the recorded heartbeat and worker status, restore database connectivity if needed, and check readiness after the next heartbeat. If the worker failed to start or its thread exited, restart the API. Stop the API with `Ctrl+C`.

Use one API process for each Chroma vector root. Keep `--workers 1` on the workspace startup command even if the shell has a global worker-count setting. Stop the prior instance before starting another process with the same root.

The offline suite runs unit and SQLite integration tests. For fast iteration, select the impacted test modules. See the [release evidence](codex-execution/EVIDENCE.md) for the full suite and benchmark results.

```powershell
uv run --locked pytest -m "not postgres" -q
```

For PostgreSQL integration tests, use a dedicated disposable Compose deployment and create `jobpilot_test` once. Replace the username in `createdb` if it differs. Set the test URL in the test shell to the actual username, URL-encoded password and published port of that deployment.

```powershell
docker compose --env-file .env exec db createdb -U jobpilot jobpilot_test
$env:JOBPILOT_TEST_DATABASE_URL = "postgresql+psycopg://<user>:<encoded-password>@127.0.0.1:<host-port>/jobpilot_test"
uv run --locked pytest -m postgres -q
```

The fixture requires the exact `jobpilot_test` database name and creates a unique temporary schema per test. It removes that schema on teardown and never drops the database. Do not set `JOBPILOT_TEST_DATABASE_URL` to a normal development or user database. CI uses the same PostgreSQL image and creates its own disposable service database.

Common connection errors: if the port is occupied, choose another `POSTGRES_PORT` and change the `DATABASE_URL` port; if credentials or database names change after a data volume was initialized, update both Compose settings and the URL to match the existing database; if tables are missing, apply Alembic migrations before starting the API. Do not delete a data volume to resolve a connection problem unless its data is disposable.

Stop the host API with Ctrl+C. Then run `docker compose --env-file .env stop db redis` for the intended Compose project. The service volumes remain available on the next start.

### Restart the existing personal workspace on Windows

Keep the current `.env`, evidence and vector paths, credentials, Compose project and volumes together. The existing `.env` may point to the development database `jobpilot`. The personal launcher obtains the PostgreSQL credential from your environment or `.env` and builds its connection for `jobpilot_workspace` on the verified loopback port of `autonomous-job-search-agent-db-1`. It compares the underlying PostgreSQL cluster identity over the container and host connections, requires the `public` schema and the current migration head, and refuses to launch on a mismatch. The database check uses read-only connections. The launcher can use the existing installed dependency cache and keeps live discovery disabled.

1. Start Docker Desktop. Check that the existing named PostgreSQL container is healthy. To resume the existing stopped container after a reboot, use `docker start autonomous-job-search-agent-db-1` and wait for health. Use the existing Redis container when operating local background jobs.
2. Run `./start-workspace.ps1 -CheckOnly` from the repository root for a database and migration preflight. It does not launch an application or migrate the database.
3. Run `./start-workspace.ps1`. Once ready, open `http://127.0.0.1:8000/workbench`. Use `-EnableBackgroundServices` only when you want the local worker and scheduler active. If the port is occupied by a manually started process, verify that process separately before deciding how to stop it.
4. Run `./verify-workspace.ps1` for the direct personal database preflight and the responding loopback application's liveness, readiness, storage and deterministic zero-spend status. For a manually started server, independently confirm which database it uses. HTTP readiness describes the database in that process and does not identify it by name.
5. Run `./stop-workspace.ps1` for a server started by the launcher. A foreground server stops with `Ctrl+C`. The PostgreSQL and Redis services keep their volumes for the next startup.

For a separately authorized migration, stop personal workspace writes, take an encrypted backup with the **currently installed** version, record its location and verify the recovery drill in a separate authorized test environment. Follow section 6. Identify the actual owner database and use a deliberate operator connection for the migration. Retest launcher preflight after the upgrade.

### Rotate the installed Fieldwork PostgreSQL password

Schedule an owner-approved credential maintenance window. The verified target is the existing `jobpilot_workspace` database on `autonomous-job-search-agent-db-1`, using the `jobpilot` role and the archived Fieldwork launcher at `0020_profile_revisions`. This role's password is cluster-wide. Inventory every client using it on that cluster, including any client that uses the same role to connect to a different database. Prepare a new random password in the owner's password manager and identify where each affected client reads its credentials.

1. From the archived Fieldwork release, run `./start-workspace.ps1 -CheckOnly` before changing credentials. Record the verified container ID, mounted PostgreSQL volume, published loopback port, system identifier and Alembic revision. Establish independent administrative access to the same cluster and retain that session through the window. If the verified container uses local socket authentication, open it as shown below. If socket access fails, use an independently verified administrative connection. Proceed only once the database, role and cluster identity are confirmed and that session can change the `jobpilot` password.
2. Pause writes and background jobs, take the encrypted backup in section 6, and record the database revision and the read-only data and evidence checks relevant to the workspace. Stop the verified app and other clients that use the role and confirm they have stopped. PostgreSQL password rotation affects fresh logins. Sessions established before the change can continue to use their original authentication.
3. In the retained `psql` session, run `\password jobpilot` and enter the new password at both hidden prompts. Keep secrets out of PowerShell commands, SQL literals, history and transcripts. [PostgreSQL `psql` password command](https://www.postgresql.org/docs/17/app-psql.html#APP-PSQL-META-COMMAND-PASSWORD).
4. Update the designated private `POSTGRES_PASSWORD` source and the password component of every affected `DATABASE_URL`, preserving each URL's username, host, port and database name. Use URL encoding for the password component when needed. The archived launcher reads a process-level `POSTGRES_PASSWORD` before the release directory's `.env` and can fall back to a password from `DATABASE_URL`. Start from a fresh private shell with inherited overrides cleared or deliberately updated. Update the Compose environment for future maintenance. With an initialized volume, the PostgreSQL role holds the active password, and the credential change takes effect without restarting or replacing the container. [Official PostgreSQL image initialization](https://hub.docker.com/_/postgres#environment-variables).
5. From the host, use a fresh `psql` process with the former password once and require a password authentication failure on the verified loopback binding. Then run the archived Fieldwork launcher with `-CheckOnly` using the new private credential. Require confirmation of the same cluster, `public` schema and `0020_profile_revisions`. A Compose health check only confirms that PostgreSQL is accepting connections. [PostgreSQL `pg_isready` notes](https://www.postgresql.org/docs/17/app-pg-isready.html#APP-PG-ISREADY-NOTES).
6. Start the same verified Fieldwork release with the established evidence and vector roots and the default disabled background and live discovery settings. Check `/health` and `/ready`, then verify the recorded data and evidence checks before resuming the intended clients. Keep the maintenance window open if any check fails. Recheck the credential source, URL encoding, inherited settings and verified cluster identity. If necessary, use the retained admin session to set a fresh recovery password, update the private clients and repeat the checks. Keep recovery at the same database revision and avoid reusing a published or superseded password.

For the local administrative session, confirm that `current_user` is the intended role and the returned system identifier matches the recorded cluster before issuing `\password`.

```powershell
docker exec -it autonomous-job-search-agent-db-1 psql -X -w -v ON_ERROR_STOP=1 -U jobpilot -d jobpilot_workspace
```

```sql
SELECT current_database(), current_user, system_identifier::text
FROM pg_catalog.pg_control_system();
```

Use the previously verified loopback port for the explicit fresh login check and supply the credential only at the prompt.

```powershell
psql -X -W -h 127.0.0.1 -p $verifiedPostgresPort -U jobpilot -d jobpilot_workspace -c 'SELECT 1'
```

Run the isolated rehearsal from the repository root on Windows with the native PostgreSQL 18 tools on PATH. It creates a new loopback-only cluster and generates synthetic credentials. It applies the archived Fieldwork migration head, verifies the launcher identity probe across rotation and recovery, and compares every fixture row before and after. A successful run verifies cluster shutdown and retains a redacted receipt under `scratch/pg-password-rotation-*`.

```powershell
uv run --offline --locked --no-env-file python backend/tests/rehearse_postgres_password_rotation.py
```

## 5. Startup and upgrade procedure

1. Confirm Docker/Compose versions, free disk space and the target deployment.
2. Quiesce the host API and background work, then back up the database and evidence store.
3. Build the reviewed source and verify the dependency lock.
4. Start PostgreSQL and Redis and wait for their health checks.
5. Run the migration once in a controlled step and verify the resulting revision.
6. Start the host API with its configured in-process worker and scheduler.
7. Check `/health`, `/ready`, worker heartbeat, migration version and source status.
8. Run a safe no-side-effect diagnostic and source dry-run.
9. Keep external submission disabled during upgrade verification.
10. Re-enable only after checking pending `SUBMITTING`/`CONFIRMATION_UNKNOWN` records and source configuration.

Never auto-retry a pending submission after an upgrade merely because the worker restarted.

### Workbench check

Open `http://127.0.0.1:8000/workbench` after local readiness returns 200. Confirm the profile and evidence views open, then use a synthetic document and job in an isolated test workspace. Verify an evidence fact, search for the saved role, and check that the result shows its actual requirements. Track the job, save a follow-up, and reload Pipeline to confirm the date and notes persist. Review the tailored materials and inspect the exact approved handoff bundle without visiting an employer portal. A rehearsal receipt records a simulation. Recording an actual submission is a separate candidate action.

The [execution evidence](codex-execution/EVIDENCE.md) lists the exact isolated PostgreSQL, Redis and Chromium commands. The [completion matrix](PRODUCT_COMPLETION_MATRIX.md) identifies which hosted capabilities remain fenced.

### Controlled Fieldwork rollout

1. Verify successful hosted checks for the exact release commit and build that commit in a separate release directory using the locked dependencies. Keep the previous source, assets, and launcher available for rollback.
2. Identify the loopback listener and its process ancestry. Check the existing PostgreSQL and Redis container IDs, loopback bindings and data mounts. Preserve the existing volumes and verify the protected evidence and vector directories. The default vector directory is `%LOCALAPPDATA%\HireSteward\workspace\vector_store`.
3. Verify the owner database and application revision read-only with `start-workspace.ps1 -CheckOnly`. Check the size and SHA-256 of every database-referenced evidence blob and retain only the check results in the release record. With workspace writes quiesced, use the verified owner database URL and evidence directory to take a fresh encrypted backup. Retain the backup passphrase securely and independently. Run the isolated `restore-data.ps1 -Drill` procedure in section 6 before activating the candidate.
4. Stop the verified prior application instance orderly if running and confirm its listener and related processes have exited. Start with `start-workspace.ps1` from the approved release directory and the verified evidence and vector roots in the private process environment. Use the default switches with background services and live discovery disabled. Launch one process against the vector root.
5. Verify the new listener belongs to the launched instance, the database revision and evidence checks still match, and liveness, readiness, Redis, static assets, navigation, profile and evidence views pass. Record the commit, exact private backup location, recovery result and CI run in the operator's private release record.
6. If activation fails, stop the candidate and verify the listener and any process using the vector root have exited. Relaunch the previous verified source and assets against the same stores after confirming schema compatibility. Keep the new backup and diagnostic records. Database recovery requires its own authorization and procedure.

### Upgrade an existing Fieldwork installation to the automation candidate

Use this procedure only after the candidate has exact-commit CI and the owner authorizes migration. The archived Fieldwork executable expects `0020_profile_revisions`. The automation candidate expects `0029_integration_connections`. Keep the Fieldwork release directory, its built assets and private configuration until the upgrade has been accepted. Review the [multi-channel acceptance report](codex-execution/MULTICHANNEL_FINAL_ACCEPTANCE.md) before scheduling owner maintenance.

1. Verify the owner target and its current revision from the archived Fieldwork launcher using `-CheckOnly`. Verify the running listener, container identity and storage roots. Check referenced evidence hashes and pause writes before taking the encrypted backup in section 6. If the current database uses a published example password, follow the [separate credential maintenance procedure](#rotate-the-installed-fieldwork-postgresql-password) before the upgrade.
2. Verify backup recovery in an isolated test environment. Rehearse the `0020_profile_revisions` to `0029_integration_connections` upgrade there using the candidate's locked dependencies and compiled assets. Record the prior source and archive identity before proceeding. Agree on a compatible owner recovery target and restore method before migrating. The repository's full-database restore command currently accepts synthetic test archives. A passing synthetic drill establishes recovery compatibility on its fixture. Owner recovery requires an approved operation for the protected archive and a separately identified target.
3. Stop the owner API and confirm it released its listener and Chroma root. In a dedicated PowerShell window, set `DATABASE_URL` to the independently verified owner database through private configuration. From the candidate directory, run `uv run --locked --no-env-file alembic -c backend/alembic.ini upgrade 0029_integration_connections`. Check the revision before clearing the temporary connection setting. Keep the terminal history free of credentials.
4. Start the candidate with the release assets and the existing private storage paths. Leave live discovery, background services and hosted inference off on first start. Verify health, readiness, Redis, navigation, saved profile, evidence previews and prior tracking data with the owner. In **AI & Usage**, check that Chroma is healthy. If the release requires a rebuild, use the local rebuild from verified PostgreSQL records after confirming the API has exclusive use of the vector root. Record the exact revision, commit and CI run.
5. On failure, stop the candidate and preserve the database, files, archive and diagnostics. A Fieldwork rollback needs a separately authorized return to the compatible `0020` database and evidence state from the pre-upgrade archive. Avoid pointing the archived Fieldwork binary at the upgraded database. Recovered database and evidence must be validated before switching the launcher.

### Daily use

1. Complete **Candidate Profile** and review targeting, location and compensation in **Settings & Policy**. Open **Evidence Library** and select **Upload Evidence Document** to add a resume or other source. Review the source excerpt before verifying each claim.
2. Use **Add Job** for a posting you already have. Search and filter in **Opportunities**, inspect the matched requirements and save the job to **Pipeline**. Review permissions for each board in **Source Registry** before enabling discovery. Credentials alone do not activate a source or hosted inference.
3. In **Preparation**, edit the documents, create a frozen plan, inspect its documents and answers, then choose **Record Packet Review**. Choose **Approve Reviewed Packet** separately. Successful approval requires intact materials, current verified facts and consent, trusted compensation and a clear cooldown. Read Handoff before copying materials. After submitting elsewhere, confirm against the same reviewed packet. Use **Record a Past Submission** to save a historical date and notes. Use **Pipeline** to track later status and follow-ups.
4. Use **Interview Prep** to practice and review saved attempts. In **Answer Bank**, grant reuse only for answers you want used for the exact saved question. Withdraw the permission there before preparing another packet.
5. Use **AI & Usage** to check provider mode and refresh the local index. Use **Activity Log** and **System Health** to check worker outcomes and retry an eligible local task. Use **Export & Import** for a portable JSON bundle and the encrypted operator backup for database recovery.

In **Settings & Policy**, check the current delivery connection before reviewing a packet. Revoking a delivery connection stops future authorized writes from that connection. After an encrypted restore, review prior attempts and reconcile any unknown outcomes before reauthorizing connections. A campaign Stop prevents further dispatch on its automatically prepared packets at the authorization boundary. An attempt that may already have reached a destination requires reconciliation.

Migration `0018_approval_provenance` preserves recorded submissions. Prepare and review a new packet before using an older approval for handoff. With employer permission and a reviewed Ashby board, a fresh discovery run can refresh supported INR salary evidence. Missing structured salary, conflicting ranges, unsupported currency or proof older than 24 hours requires review. If the API restarts between generating a draft and freezing it, generate a fresh draft. Keep a copy of any manual edits before regeneration.

### Search index

Chroma runs embedded inside FastAPI. It needs no separate server or downloaded embedding model. The application creates local fact and job collections on demand. Open **AI & Usage → Local search index → Rebuild search index** after an upgrade or when diagnosing stale results. For an operator using PowerShell against the running loopback workspace, the same operation is:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/ai/vector/rebuild -Headers @{ Origin = 'http://127.0.0.1:8000' }
```

The response reports indexed fact and job counts. A rebuild reads canonical PostgreSQL data and repairs derived state. If a Chroma generation is damaged, the application writes a new generation inside the same private root. Keep retired derived data and the legacy SQLite file protected by the same access controls until the operator decides how long to retain them. See [ADR-0030](decisions/ADR-0030-persistent-chroma.md).

## 6. Backup and restore

Back up:

- PostgreSQL data including policy/audit/application state.
- Evidence file store and its hashes/manifests.
- Relevant non-secret configuration and model/prompt/policy versions.

Do not put raw provider secrets or browser sessions in ordinary backups. If secrets require backup, use a separate encrypted process and do not store the recovery key beside the backup.

For an operator-initiated workspace backup, pause workspace writes so the evidence snapshot and database references agree. Configure `DATABASE_URL` and `EVIDENCE_STORAGE_ROOT` for the running workspace in a separate operator shell, then run `./backup-data.ps1 -Database jobpilot_workspace -Encrypt`. The native command accepts the personal database and the dedicated test targets. Use the hidden passphrase prompt or supply the passphrase through a private environment variable. The command requires authenticated encryption for personal backups and produces a timestamped archive under the configured backup root. Resume workspace writes after the archive is created.

To rehearse a selected archive, configure `JOBPILOT_TEST_DATABASE_URL` for a dedicated loopback `jobpilot_test` database and run `./restore-data.ps1 -Drill -BackupDir <archive-path> -PromptPassphrase`. The drill authenticates a local copy of the archive before decrypting it. It restores native archive rows into a transaction-scoped schema, validates file hashes, table counts, recorded row-content hashes, foreign keys and upgrade to the current Alembic head, then rolls back the schema. Older schema-compatible archives without row fingerprints report that check as unavailable. Legacy encrypted archives without authenticated encryption require a separate migration or recovery procedure.

Use matching PostgreSQL client tools on the host when the test endpoint uses a non-default port. Test backup commands require explicit evidence and output directories. The recovery drill leaves the archive and source database untouched. Full database restoration requires separate authorization and an approved recovery environment.

### Restore a synthetic workspace to a new database

Use a newly provisioned, isolated PostgreSQL cluster, with new storage and a loopback-only binding. Identify its container ID, volume, published port and PostgreSQL role before creating any database. Give the synthetic source the dedicated name `jobpilot_test`. Give the empty destination a unique name such as the value generated below. Keep a record of the exact names and IDs so that restart and cleanup apply only to the resources created for this drill.

```powershell
$recoveryName = 'hire_steward_recovery_' + [guid]::NewGuid().ToString('N')
```

Point `JOBPILOT_TEST_DATABASE_URL` at the synthetic source and `JOBPILOT_RECOVERY_DATABASE_URL` at the new destination. Both URLs use `postgresql+psycopg://` with an explicit loopback host, port, role and database name. Supply credentials through a private process environment. Before the backup, check `current_database()` and `current_user` on each connection and confirm the destination has no application tables. Supply an existing backup output directory and a synthetic evidence root. Choose a new, absent directory for recovered evidence under an existing private parent.

```powershell
./backup-data.ps1 -Database jobpilot_test -EvidenceDir $sourceEvidence -BackupRoot $backupRoot -Encrypt
./restore-data.ps1 -BackupDir $selectedArchive -TargetDatabase $recoveryName -EvidenceDir $recoveredEvidence -PromptPassphrase
```

Select the exact timestamped archive printed by the backup command. Stop further writes, restart only the new PostgreSQL instance, then reconnect to the recovery database. Compare row counts and canonical hashes, revision history, frozen packet hashes, application events, sequences, foreign-key definitions and stored evidence bytes with the source fixture. Start a separate loopback API using the **recovery** database and evidence path, a fresh Chroma root and disabled live discovery. Verify readiness and retrieve the recovered records through the API before closing the drill. Preserve an uncertain result for inspection; use a fresh empty target for another attempt.

## 7. Health and failure response

### Source failures

Disable or pause the affected source after access-policy warnings, repeated authorization errors, CAPTCHA/anti-bot barriers, unrecognized schema changes or repeated throttling. Preserve last successful checkpoint; retry within documented limits. Other sources continue.

### Provider quota/outage

Use an approved fallback only if privacy, budget and task quality policies permit it. Otherwise defer the task and notify. Never rotate accounts/keys to evade quotas. Keep matching/preparation incomplete rather than generating fabricated content.

### Database unavailable

Do not execute external side effects without durable state and attempt logging. Stop submission worker, preserve local logs safely, recover database, then reconcile attempts.

### Evidence storage unavailable

The System diagnostics page reports unavailable evidence storage as degraded and keeps the other diagnostics accessible. Check the configured directory, its permissions and the drive before retrying uploads. If the drive is full, pause document ingestion until sufficient space is available. The System API reports unknown AI budget and spend as `null` when it cannot read the accounting ledger.

For stale storage reservations after a crash, the operator can explicitly apply the evidence reconciler with `uv run --locked --env-file .env python -m backend.app.reconcile_evidence_storage --apply`. Confirm the target database and storage directory and back up the evidence first. The reconciler preserves blobs referenced by the database.

A logical import can publish a hash-addressed file before the final database commit. If the commit fails, the file can appear in the reconciler's `unexpected_files` count. The reservation reconciler leaves unexpected files in place. Pause the API and worker before investigating an unexpected file, take a verified backup of the database and evidence root, then compare the file's key and digest with committed blob records and active reservations for that root. Keep the file if its ownership is uncertain. If the original import is still intended, preview the original bundle again. A successful import can reuse an existing blob after verifying its size and digest.

### Browser/ATS drift

Disable the adapter's submission capability immediately. Discovery may continue only if safe and separately permitted. Provide manual handoff. Re-enable only after contract/browser tests pass.

## 8. Versioning and rollback

Record the source revision, lockfile hash and applied Alembic revision with the built assets. Retain the prior build and a verified pre-upgrade backup. If a rollback is necessary, stop the host API and check whether the prior code can read the installed schema. Rehearse any schema downgrade or data restoration against a dedicated test target before acting on workspace data. Preserve history and reconcile uncertain attempts before enabling work again.

For a build-only rollback, use the retained build and its locked environment from a separate directory. Before starting it, run the read-only `alembic current` command from the current release and compare the result with `alembic heads` from the retained release. If the heads agree, start the retained release on loopback and check `/health`, `/ready`, the worker and the workbench. If the heads differ, keep the workspace paused while the corresponding recovery plan is rehearsed. The scoped restore drill provides a recovery check for the backup without changing the workspace schema.

## 9. Operational maintenance

- Review source terms/capabilities and provider privacy/quota metadata periodically and whenever errors indicate a change.
- Check backup recency and run restore drills.
- Review dependency and container image security advisories.
- Check stale checkpoints, worker queue/backlog, disk use, error rates and provider spend.
- Review manual corrections and evaluation regressions before changing model prompts/scoring.
- Update `memory.md` after a release, incident, source capability change, provider change, or architecture decision.

## 10. Developer diagnostics

Provide `doctor`/diagnostic output that reports safe actionable facts: Docker available, DB connectivity, migration status, storage writable, worker heartbeat, timezone, upcoming run, source permission state, provider configuration present (not values), quota/budget mode, backup age, and unresolved uncertain submissions. Redact environment variable values and credentials.
