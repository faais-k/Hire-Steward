"""Launch a persistent, dedicated workspace. Does not use the owner .env or services."""
from __future__ import annotations

from argparse import ArgumentParser
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
DATABASE = "jobpilot_test"
ROLE = "hire_steward_manual"
ALLOWED_BOARD = re.compile(r"(?:greenhouse|lever|ashby)/[a-zA-Z0-9][a-zA-Z0-9-]{0,99}")
BROWSER_ROOT = "C:/Program Files/Google/Chrome/Application/chrome.exe"


def postgres_bin(explicit: str | None) -> Path:
    if explicit:
        choices = [Path(explicit)]
    else:
        installed = Path(os.environ["ProgramFiles"]) / "PostgreSQL"
        choices = sorted(
            (item / "bin" for item in installed.iterdir() if item.name.isdecimal()),
            key=lambda item: int(item.parent.name),
            reverse=True,
        ) if installed.is_dir() else []
        on_path = shutil.which("pg_ctl")
        if on_path:
            choices.insert(0, Path(on_path).parent)
    for item in choices:
        if all((item / f"{name}.exe").is_file() for name in ("pg_ctl", "initdb", "psql", "createdb")):
            return item.resolve()
    raise ValueError("Install native PostgreSQL or specify its bin directory with -PostgresBin.")


def free_port() -> int:
    with socket.socket() as endpoint:
        endpoint.bind((HOST, 0))
        return endpoint.getsockname()[1]


def workspace_port(mode: str, requested: int | None) -> int:
    if requested is None:
        return 8796 if mode == "controlled" else 8797
    if mode == "controlled":
        raise ValueError("Controlled mode uses port 8796 for Chrome extension pairing.")
    if not 1024 <= requested <= 65535 or requested == 8796:
        raise ValueError("Choose a Manual port from 1024 to 65535. Port 8796 belongs to Controlled mode.")
    return requested


def require_available(port: int) -> None:
    with socket.socket() as endpoint:
        try:
            endpoint.bind((HOST, port))
        except OSError:
            raise ValueError(
                f"Loopback port {port} is busy. Choose a free -Port for Manual mode, "
                "or close the other Controlled workspace before opening another on port 8796."
            ) from None


def scoped_environment(
    root: Path, mode: str, boards: list[str], allow_private_github: bool = False,
    enable_ai_configuration: bool = False, enable_gmail_drafts: bool = False, enable_standing_lever: bool = False,
    enable_candidate_forms: bool = False,
) -> None:
    allowed: set[str] = set()
    if mode == "manual" and allow_private_github:
        allowed.update({"EVIDENCE_GITHUB_PRIVATE_REPOSITORIES", "EVIDENCE_GITHUB_PRIVATE_TOKEN"})
    if mode == "manual" and enable_ai_configuration:
        allowed.update({
            "HIRE_STEWARD_PROVIDER_VAULT_DIR", "HIRE_STEWARD_PROVIDER_VAULT_KEY",
            "HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", "HIRE_STEWARD_ENABLE_HOSTED_NATIVE_TOOLS", "HIRE_STEWARD_LOCAL_NATIVE_TOOLS",
        })
    if mode == "manual" and enable_gmail_drafts:
        allowed.update(f"HIRE_STEWARD_GMAIL_DRAFT_{suffix}" for suffix in (
            "CLIENT_ID", "CLIENT_SECRET", "TOKEN_KEY", "TOKEN_DIR", "MAILBOX",
        ))
    if mode == "manual" and enable_standing_lever:
        allowed.update(f"HIRE_STEWARD_LEVER_SUBMISSION_{suffix}" for suffix in ("SITE", "KEY", "POSTINGS"))
    if mode == "manual" and enable_candidate_forms:
        allowed.update({"HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS", "HIRE_STEWARD_BROWSER_STOP"})
    for key in tuple(os.environ):
        upper = key.upper()
        if upper in allowed:
            continue
        if upper.startswith((
            "PG", "HIRE_STEWARD_", "JOBPILOT_", "POSTGRES_", "DATABASE_", "REDIS_", "VECTOR_", "EVIDENCE_",
            "OPENAI_", "ANTHROPIC_", "GEMINI_", "GROQ_", "GOOGLE_", "OLLAMA_", "CHROMA_", "UVICORN_",
        )) or upper.endswith(("_PROXY", "_API_KEY")):
            os.environ.pop(key)
    (root / "tmp").mkdir(exist_ok=True)
    from backend.app.domain.public_board_catalog import PUBLIC_BOARDS

    permitted = list(dict.fromkeys([*boards, *(f"{board.source}/{board.board}" for board in PUBLIC_BOARDS)])) if mode == "manual" else []
    os.environ.update({
        "EVIDENCE_STORAGE_ROOT": str(root / "evidence"),
        "VECTOR_STORAGE_ROOT": str(root / "vectors"),
        "LOCALAPPDATA": str(root / "appdata"),
        "XDG_DATA_HOME": str(root / "appdata"),
        "TMP": str(root / "tmp"), "TEMP": str(root / "tmp"), "TMPDIR": str(root / "tmp"),
        "NO_PROXY": "*", "HF_HUB_OFFLINE": "1", "ANONYMIZED_TELEMETRY": "false",
        "ENABLE_BACKGROUND_SERVICES": "true", "HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS": "true",
        "LIVE_DISCOVERY_ENABLED": "true" if permitted else "false",
        "HIRE_STEWARD_LIVE_DISCOVERY_BOARDS": ",".join(permitted),
    })
    if mode != "manual" or not enable_ai_configuration:
        os.environ["HIRE_STEWARD_OLLAMA_BASE_URL"] = "http://127.0.0.1:1"
    if mode == "manual" and enable_gmail_drafts:
        os.environ["HIRE_STEWARD_ENABLE_GMAIL_DRAFTS"] = "true"
    if mode == "manual":
        os.environ["HIRE_STEWARD_CANDIDATE_WORKSPACE"] = "true"
    if mode == "manual" and enable_standing_lever:
        os.environ.update(HIRE_STEWARD_ENABLE_LEVER_SUBMISSION="true", HIRE_STEWARD_ENABLE_STANDING_LEVER="true")


@contextmanager
def workspace_lock(root: Path):
    from msvcrt import LK_NBLCK, LK_UNLCK, locking

    with (root / "workspace.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            locking(lock.fileno(), LK_NBLCK, 1)
        except OSError:
            raise ValueError("This manual workspace is already open.") from None
        try:
            yield
        finally:
            lock.seek(0)
            locking(lock.fileno(), LK_UNLCK, 1)


class LocalPostgres:
    def __init__(self, root: Path, binaries: Path) -> None:
        self.root = root
        self.data = root / "postgres"
        self.binaries = binaries
        if self.data.is_symlink() or self.data.is_junction():
            raise ValueError("Manual PostgreSQL storage must be inside its workspace.")
        config = root / "postgres.json"
        if config.is_symlink() or config.is_junction():
            raise ValueError("Manual PostgreSQL configuration must be a private local file.")
        if not config.exists():
            if self.data.exists():
                raise ValueError("PostgreSQL storage exists without the manual workspace configuration.")
            with config.open("x", encoding="utf-8") as stream:
                json.dump({"password": secrets.token_hex(32)}, stream)
        self.password = json.loads(config.read_text(encoding="utf-8"))["password"]
        if not isinstance(self.password, str) or not re.fullmatch(r"[a-f0-9]{64}", self.password):
            raise ValueError("Manual PostgreSQL configuration is invalid.")
        self.port = free_port()

    def run(self, name: str, *args: str, capture: bool = False) -> str:
        environment = {**os.environ, "PGPASSWORD": self.password, "PGCONNECT_TIMEOUT": "5"}
        with (self.root / "postgres-tools.log").open("a", encoding="utf-8") as log:
            process = subprocess.run(
                [str(self.binaries / f"{name}.exe"), *args], env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else log, stderr=log, text=True, encoding="utf-8",
                errors="replace", timeout=60, check=False, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        if process.returncode:
            raise ValueError(f"Isolated PostgreSQL {name} failed. See postgres-tools.log in the manual workspace.")
        return process.stdout.strip() if capture else ""

    def query(self, database: str, statement: str) -> str:
        return self.run("psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1",
                        "-h", HOST, "-p", str(self.port), "-U", ROLE, "-d", database, "-c", statement, capture=True)

    @contextmanager
    def running(self):
        if not (self.data / "PG_VERSION").is_file():
            # Only initialize an empty path. Never overwrite or erase a failed initialization.
            if self.data.exists():
                raise ValueError("The manual PostgreSQL directory is incomplete. Choose a new workspace name to retry.")
            secret_file = self.root / "init-password"
            with secret_file.open("x", encoding="ascii") as stream:
                stream.write(self.password)
            try:
                self.run("initdb", "-D", str(self.data), "-U", ROLE, "--pwfile", str(secret_file),
                         "--auth=scram-sha-256", "--encoding=UTF8")
            finally:
                secret_file.unlink(missing_ok=True)
        self.run("pg_ctl", "-D", str(self.data), "-l", str(self.root / "postgres.log"),
                 "-o", f'-h {HOST} -p {self.port} -c shared_buffers=32MB', "-w", "start")
        try:
            if Path(self.query("postgres", "SHOW data_directory")).resolve() != self.data.resolve():
                raise ValueError("The active PostgreSQL server does not belong to this workspace.")
            exists = self.query("postgres", "SELECT 1 FROM pg_database WHERE datname = 'jobpilot_test'")
            if exists != "1":
                self.run("createdb", "-w", "-h", HOST, "-p", str(self.port), "-U", ROLE, DATABASE)
            if self.query(DATABASE, "SELECT current_database() || ':' || current_user") != f"{DATABASE}:{ROLE}":
                raise ValueError("Database identity mismatch.")
            yield f"postgresql+psycopg://{ROLE}:{quote(self.password)}@{HOST}:{self.port}/{DATABASE}"
        finally:
            if (self.data / "postmaster.pid").is_file():
                self.run("pg_ctl", "-D", str(self.data), "-w", "stop", "-m", "fast")


def serve(
    root: Path, mode: str, binaries: Path, port: int, boards: list[str], allow_private_github: bool = False,
    enable_ai_configuration: bool = False, enable_gmail_drafts: bool = False, enable_standing_lever: bool = False,
    enable_candidate_forms: bool = False,
) -> None:
    scoped_environment(root, mode, boards, allow_private_github, enable_ai_configuration, enable_gmail_drafts,
                       enable_standing_lever, enable_candidate_forms)
    with LocalPostgres(root, binaries).running() as url:
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import inspect, text

        os.environ["DATABASE_URL"] = url
        from backend.app.db.session import make_session_factory

        factory = make_session_factory(url)
        engine = factory.kw["bind"]
        try:
            with engine.begin() as connection:
                if connection.scalar(text("select current_database()")) != DATABASE:
                    raise ValueError("Migration refused because the database identity changed.")
                fresh = not inspect(connection).has_table("alembic_version")
                config = Config(str(ROOT / "backend/alembic.ini"))
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
            if mode == "manual" and fresh:
                from backend.app.services.user_settings import get_or_create_settings_record

                with factory.begin() as session:
                    get_or_create_settings_record(session).daily_application_cap = 5

            from backend.app.main import create_app
            import uvicorn

            if mode == "controlled":
                from backend.manual_e2e.synthetic_employer import BOARD, controlled_employer, seed_fixture

                seed_fixture(factory, root / "postgres")
                os.environ["HIRE_STEWARD_MANUAL_CONTROLLED_BOARD"] = BOARD
                # Authorization checks still validate the exact fixture board when
                # discovery itself is disabled. The worker only scans stored data.
                os.environ["HIRE_STEWARD_LIVE_DISCOVERY_BOARDS"] = f"lever/{BOARD}"
                with controlled_employer(root) as target:
                    os.environ["HIRE_STEWARD_BROWSER_TEST_TARGET"] = target
                    print(f"CONTROLLED SYNTHETIC WORKSPACE at http://{HOST}:{port}", flush=True)
                    print(f"Synthetic receiver and receipt count at {target}/receipts", flush=True)
                    app = create_app(session_factory=factory)
                    app.state.workspace_mode = "controlled"
                    uvicorn.run(app, host=HOST, port=port, proxy_headers=False)
            else:
                print(f"CANDIDATE MANUAL WORKSPACE at http://{HOST}:{port}", flush=True)
                app = create_app(session_factory=factory)
                app.state.workspace_mode = "candidate"
                uvicorn.run(app, host=HOST, port=port, proxy_headers=False)
        finally:
            engine.dispose()


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("controlled", "manual"), default="controlled")
    parser.add_argument("--workspace", default="default")
    parser.add_argument("--postgres-bin")
    parser.add_argument("--port", type=int)
    parser.add_argument("--allow-private-github", action="store_true")
    parser.add_argument("--enable-ai-configuration", action="store_true")
    parser.add_argument("--enable-gmail-drafts", action="store_true")
    parser.add_argument("--enable-standing-lever", action="store_true")
    parser.add_argument("--enable-candidate-forms", action="store_true")
    parser.add_argument("--board", action="append", default=[])
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    try:
        if os.name != "nt":
            raise ValueError("This launcher uses the Windows native PostgreSQL distribution.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", args.workspace):
            raise ValueError("Choose a workspace name with up to 32 lowercase letters, digits or hyphens.")
        if len(args.board) > 20 or any(not ALLOWED_BOARD.fullmatch(board) for board in args.board):
            raise ValueError("Use up to 20 exact provider/board entries for Greenhouse, Lever or Ashby.")
        if (args.board or args.allow_private_github or args.enable_ai_configuration or args.enable_gmail_drafts
                or args.enable_standing_lever or args.enable_candidate_forms) and args.mode != "manual":
            raise ValueError("Live and private integrations belong to Manual mode.")
        port = workspace_port(args.mode, args.port)
        bins = postgres_bin(args.postgres_bin)
        chrome = (Path(BROWSER_ROOT).is_file()
                  or (Path(os.environ["LOCALAPPDATA"]) / "Google/Chrome/Application/chrome.exe").is_file())
        assets = (ROOT / "frontend/dist/index.html").is_file()
        executor = (ROOT / "frontend/node_modules/playwright/package.json").is_file()
        print(f"Mode {args.mode}. PostgreSQL tools available. Frontend built: {assets}. Chrome: {chrome}. Executor: {executor}.")
        print("Redis is optional here. The worker uses durable PostgreSQL polling.")
        print("Lever delivery requires an authorized contract and exact review." if args.enable_standing_lever
              else "Credentialed sends are off.")
        if args.check_only:
            require_available(port)
            if not assets or (args.mode == "controlled" and not (chrome and executor)):
                raise ValueError("Run with -Setup and install Google Chrome for controlled browser delivery.")
            return
        if not assets or (args.mode == "controlled" and not (chrome and executor)):
            raise ValueError("Run with -Setup and install Google Chrome for controlled browser delivery.")
        private = Path(os.environ["LOCALAPPDATA"]).resolve(strict=True)
        root = private / "HireStewardManualE2E" / f"{args.mode}-{args.workspace}"
        if root.resolve() != root or ROOT in root.parents:
            raise ValueError("Manual workspace storage must be a separate local directory.")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in ("postgres", "evidence", "vectors", "appdata", "tmp", "workspace.lock"):
            path = root / name
            if path.resolve() != path or path.is_symlink() or path.is_junction():
                raise ValueError("Manual workspace storage cannot contain linked runtime paths.")
        with workspace_lock(root):
            require_available(port)
            serve(root, args.mode, bins, port, args.board, args.allow_private_github,
                  args.enable_ai_configuration, args.enable_gmail_drafts, args.enable_standing_lever, args.enable_candidate_forms)
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
