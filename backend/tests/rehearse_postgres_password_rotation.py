"""Rehearse Fieldwork credential rotation in a new, Windows-native PostgreSQL cluster.

Run from the repository with the locked Python environment. The script accepts
no connection options and preserves its synthetic fixtures and redacted receipt.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZipFile

import psycopg
from psycopg import sql


ROOT = Path(__file__).resolve().parents[2]
COMMIT = '6bd678159abcd9763de10fb74e54727fe6d85d84'
EXPECTED_HEAD = '0020_profile_revisions'
DATABASE = 'jobpilot_test'
if os.name != 'nt' or len(sys.argv) != 1:
    raise SystemExit('Run the no-argument rehearsal on Windows from the repository root.')
if not (ROOT / 'AGENTS.md').is_file() or Path.cwd().resolve() != ROOT:
    raise SystemExit('Run the rehearsal from the Hire-Steward repository root.')
postgres = shutil.which('postgres')
if not postgres:
    raise SystemExit('Add the native PostgreSQL bin directory to PATH.')
PG_BIN = Path(postgres).resolve().parent
SUFFIX = uuid4().hex[:12]
SCRATCH = ROOT / 'scratch'
SCRATCH.mkdir(exist_ok=True)
if SCRATCH.resolve() != SCRATCH:
    raise SystemExit('The scratch directory must be within the repository.')
WORK = SCRATCH / f'pg-password-rotation-{SUFFIX}'
ARCHIVED = WORK / 'fieldwork'
DATA = WORK / 'postgres'
LOG = WORK / 'postgres.log'
RECEIPT = WORK / 'receipt.txt'
ADMIN = f'rotation_admin_{SUFFIX}'
APP = f'rotation_app_{SUFFIX}'
NOTE = []
for key in list(os.environ):
    if key.upper().startswith((
        'PG', 'DATABASE_', 'POSTGRES_', 'JOBPILOT_', 'HIRE_STEWARD_', 'EVIDENCE_', 'VECTOR_',
        'PYTHONPATH', 'PYTHONSTARTUP',
    )) or key.upper().endswith('_API_KEY'):
        del os.environ[key]
BASE_ENV = dict(os.environ)


def report(message):
    print(message, flush=True)
    NOTE.append(message)
    RECEIPT.write_text('\n'.join(NOTE) + '\n', encoding='utf-8')


def run(args, *, env=None, cwd=ROOT, stdin=None, timeout=60):
    return subprocess.run([str(arg) for arg in args], input=stdin if stdin is not None else b'',
                          cwd=cwd, env=env if env is not None else BASE_ENV, capture_output=True,
                          timeout=timeout)


def checked(args, label, *, env=None, cwd=ROOT, stdin=None):
    outcome = run(args, env=env, cwd=cwd, stdin=stdin)
    if outcome.returncode:
        if label in ('initdb', 'pg_controldata'):
            report(outcome.stderr.decode(errors='replace').strip())
        raise RuntimeError(f'{label} failed (exit {outcome.returncode})')
    return outcome.stdout


def control_postgres(action, *options):
    output = WORK / f'pg_ctl-{action}.log'
    # A Windows postmaster can retain inherited pipe handles after pg_ctl exits.
    with output.open('wb') as stream:
        result = subprocess.run(
            [str(PG_BIN / 'pg_ctl.exe'), action, '-D', str(DATA), '-w', '-t', '20', *map(str, options)],
            cwd=WORK, env=BASE_ENV, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            timeout=30,
        )
    if result.returncode:
        report(output.read_text(encoding='utf-8', errors='replace').strip())
        raise RuntimeError(f'pg_ctl {action} failed (exit {result.returncode})')


def url(role, password, database=DATABASE):
    return f'postgresql+psycopg://{role}:{quote(password, safe="")}@127.0.0.1:{PORT}/{database}'


def connect(role, password, database=DATABASE, *, read_only=False, autocommit=False):
    return psycopg.connect(host='127.0.0.1', hostaddr='127.0.0.1', port=PORT, dbname=database, user=role,
                           password=password, connect_timeout=5, autocommit=autocommit,
                           options='-c default_transaction_read_only=on' if read_only else '')


def verify_identity(conn, database, role):
    identity = conn.execute(
        'SELECT current_database(), current_user, current_schema(), system_identifier::text, '
        'inet_server_addr()::text, inet_server_port() '
        'FROM pg_catalog.pg_control_system()').fetchone()
    database_name, user, schema, cluster, ip, port = identity
    assert (database_name, user, schema, cluster, ip.split('/')[0], port) == (database, role, 'public', CLUSTER, '127.0.0.1', PORT), identity
    if role == ADMIN:
        directory = conn.execute("SELECT current_setting('data_directory')").fetchone()[0]
        assert Path(directory).resolve() == DATA.resolve()
    return identity


def snapshot(conn):
    tables = conn.execute("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename").fetchall()
    rows = {}
    for table, owner in tables:
        count, data = conn.execute(sql.SQL('SELECT count(*), jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text)::text '
            'FROM public.{} AS t').format(sql.Identifier(table))).fetchone()
        rows[table] = (owner, count, data)
    assert rows['candidate_profiles'][1] == rows['candidate_profile_revisions'][1] == rows['alembic_version'][1] == 1
    assert conn.execute('SELECT version_num FROM public.alembic_version').fetchall() == [(EXPECTED_HEAD,)]
    role = conn.execute('SELECT oid, rolname, rolsuper, rolcanlogin FROM pg_roles WHERE rolname = current_user').fetchone()
    assert role[1:] == (APP, False, True)
    digest = hashlib.sha256(json.dumps([rows, role], sort_keys=True).encode()).hexdigest()
    return len(tables), sum(row[1] for row in rows.values()), digest


def archived_probe(password, cluster):
    env = {**BASE_ENV, 'DATABASE_URL': url(APP, password), 'HIRE_STEWARD_EXPECTED_CLUSTER': cluster}
    return run([sys.executable, '-'], env=env, cwd=ARCHIVED, stdin=PROBE)


def fresh_auth_rejected(password):
    try:
        with connect(APP, password, read_only=True):
            raise AssertionError('A fresh connection unexpectedly authenticated with a superseded password')
    except psycopg.OperationalError as error:
        assert 'password authentication failed' in str(error).lower()


def rotate(password, admin_password):
    with connect(ADMIN, admin_password, read_only=True) as connection:
        verify_identity(connection, DATABASE, ADMIN)
    # PostgreSQL's Windows prompt uses stdin in this terminal-compatibility mode.
    env = {**BASE_ENV, 'PGPASSWORD': admin_password, 'OSTYPE': 'msys'}
    checked([PG_BIN / 'psql.exe', '-X', '-w', '-h', '127.0.0.1', '-p', PORT, '-U', ADMIN,
             '-d', DATABASE, '-v', 'ON_ERROR_STOP=1', '-c', f'\\password {APP}'],
            'psql password prompt', env=env, stdin=f'{password}\n{password}\n'.encode())


WORK.mkdir(exist_ok=False)
report(f'Started UTC: {datetime.now(timezone.utc).isoformat()}')
report(f'Archived Fieldwork commit: {COMMIT}')
report(f'Synthetic instance path: {DATA}')
report(f'Synthetic database and application role: {DATABASE} / {APP}')
archived_bytes = checked(['git', 'archive', '--format=zip', COMMIT, 'backend', 'start-workspace.ps1'], 'git archive')
with ZipFile(io.BytesIO(archived_bytes)) as archive:
    archive.extractall(ARCHIVED)
source = (ARCHIVED / 'start-workspace.ps1').read_bytes()
report(f'Archived launcher SHA-256: {hashlib.sha256(source).hexdigest()}')
match = re.search(rb"\$dbCheckScript = @'\r?\n(.*?)\r?\n'@", source, re.DOTALL)
assert match is not None
probe_source = match[1]
assert probe_source.count(b'jobpilot_workspace') == 1
PROBE = probe_source.replace(b'jobpilot_workspace', DATABASE.encode()) + b'\n'

with socket.socket() as reserved:
    reserved.bind(('127.0.0.1', 0))
    PORT = reserved.getsockname()[1]
report(f'Native loopback port: {PORT}')
ADMIN_PASSWORD, OLD_PASSWORD, NEW_PASSWORD, RECOVERY_PASSWORD = [secrets.token_hex(32) for _ in range(4)]
assert len({ADMIN_PASSWORD, OLD_PASSWORD, NEW_PASSWORD, RECOVERY_PASSWORD}) == 4
checked([PG_BIN / 'initdb.exe', '-D', DATA, '-U', ADMIN, '--auth=scram-sha-256',
         '--pwprompt', '--locale=C', '--encoding=UTF8', '--no-clean'], 'initdb',
        env={**BASE_ENV, 'OSTYPE': 'msys'}, stdin=f'{ADMIN_PASSWORD}\n{ADMIN_PASSWORD}\n'.encode())
control = checked([PG_BIN / 'pg_controldata.exe', '-D', DATA], 'pg_controldata').decode()
CLUSTER = re.search(r'^Database system identifier:\s*(\d+)', control, re.MULTILINE)[1]
report(f'New physical cluster system identifier: {CLUSTER}')
with (DATA / 'postgresql.conf').open('a', encoding='utf-8') as file:
    file.write(f"\nlisten_addresses = '127.0.0.1'\nport = {PORT}\npassword_encryption = 'scram-sha-256'\n")

try:
    control_postgres('start', '-l', LOG)
    with connect(ADMIN, ADMIN_PASSWORD, 'postgres', autocommit=True) as admin:
        verify_identity(admin, 'postgres', ADMIN)
        report(f'Verified native cluster path and loopback identity before creating synthetic database: {admin.info.server_version}')
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN').format(sql.Identifier(APP)))
        admin.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(DATABASE), sql.Identifier(APP)))
    with connect(ADMIN, ADMIN_PASSWORD) as admin:
        verify_identity(admin, DATABASE, ADMIN)
        admin.execute(sql.SQL('GRANT EXECUTE ON FUNCTION pg_catalog.pg_control_system() TO {}').format(sql.Identifier(APP)))
    rotate(OLD_PASSWORD, ADMIN_PASSWORD)

    test_url = url(APP, OLD_PASSWORD)
    migration_env = {**BASE_ENV, 'DATABASE_URL': test_url, 'JOBPILOT_TEST_DATABASE_URL': test_url}
    checked([sys.executable, '-m', 'alembic', '-c', 'backend/alembic.ini', 'upgrade', EXPECTED_HEAD],
            'Alembic upgrade', env=migration_env, cwd=ARCHIVED)
    report(f'Applied archived Fieldwork migrations to synthetic database: {EXPECTED_HEAD}')
    with connect(APP, OLD_PASSWORD) as app:
        verify_identity(app, DATABASE, APP)
        profile = str(uuid4())
        app.execute('INSERT INTO candidate_profiles (id, name, revision) VALUES (%s, %s, 1)', (profile, 'Synthetic rotation rehearsal'))
        app.execute("INSERT INTO candidate_profile_revisions (profile_id, revision, snapshot, updated_at) "
                    "VALUES (%s, 1, json_build_object('name', 'Synthetic rotation rehearsal'), CURRENT_TIMESTAMP)", (profile,))

    before = archived_probe(OLD_PASSWORD, CLUSTER)
    assert before.returncode == 0 and before.stdout.strip() == b'HEAD'
    assert archived_probe(OLD_PASSWORD, '1').returncode == 1
    report('Fresh baseline login passed the adapted archived read-only host probe; wrong cluster identity was rejected.')
    with connect(APP, OLD_PASSWORD, read_only=True) as held:
        verify_identity(held, DATABASE, APP)
        table_count, row_count, digest = snapshot(held)
        rotate(NEW_PASSWORD, ADMIN_PASSWORD)
        report('Changed only the synthetic application role password via psql hidden prompts.')
        fresh_auth_rejected(OLD_PASSWORD)
        assert archived_probe(OLD_PASSWORD, CLUSTER).returncode == 1
        report('Fresh connections using the old password failed authentication, including the archived probe.')
        with connect(APP, NEW_PASSWORD, read_only=True) as fresh:
            verify_identity(fresh, DATABASE, APP)
            assert snapshot(fresh) == (table_count, row_count, digest)
        new_probe = archived_probe(NEW_PASSWORD, CLUSTER)
        assert new_probe.returncode == 0 and new_probe.stdout.strip() == b'HEAD'
        assert held.execute('SELECT 1').fetchone() == (1,)
        report('Fresh new-password login and adapted launcher probe passed. A session authenticated before rotation remained usable.')

    rotate(RECOVERY_PASSWORD, ADMIN_PASSWORD)
    fresh_auth_rejected(OLD_PASSWORD)
    fresh_auth_rejected(NEW_PASSWORD)
    with connect(APP, RECOVERY_PASSWORD, read_only=True) as recovered:
        verify_identity(recovered, DATABASE, APP)
        assert snapshot(recovered) == (table_count, row_count, digest)
    recovery_probe = archived_probe(RECOVERY_PASSWORD, CLUSTER)
    assert recovery_probe.returncode == 0 and recovery_probe.stdout.strip() == b'HEAD'
    report('Independent admin login set a fresh recovery credential. Both superseded passwords failed fresh authentication.')
    report(f'Unchanged across both rotations: role identity and login attributes, {table_count} public tables, {row_count} rows, database/schema/system ID, Alembic revision {EXPECTED_HEAD}.')
    report(f'Before/after canonical data SHA-256: {digest}')
finally:
    pid_path = DATA / 'postmaster.pid'
    if pid_path.is_file():
        with connect(ADMIN, ADMIN_PASSWORD, 'postgres', read_only=True) as admin:
            verify_identity(admin, 'postgres', ADMIN)
        lines = pid_path.read_text().splitlines()
        assert Path(lines[1]).resolve() == DATA and int(lines[3]) == PORT and lines[5] == '127.0.0.1'
        control_postgres('stop', '-m', 'fast')
    control = checked([PG_BIN / 'pg_controldata.exe', '-D', DATA], 'pg_controldata').decode()
    assert re.search(r'^Database cluster state:\s*shut down\s*$', control, re.MULTILINE)
    assert re.search(r'^Database system identifier:\s*(\d+)', control, re.MULTILINE)[1] == CLUSTER
    assert not pid_path.exists()
    report('Verified the synthetic cluster shut down and retained its scratch storage.')

report('PASS: synthetic PostgreSQL rotation and recovery rehearsal; owner launch and Docker path were outside this test.')
