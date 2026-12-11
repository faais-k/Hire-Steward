"""Exercise the checked-in Compose stack on a disposable GitHub-hosted VM."""

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4
from xml.etree import ElementTree

import psycopg
from redis import Redis
from redis.exceptions import AuthenticationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import AuditEvent, BackgroundTask
from backend.app.db.test_target import confirm_postgres_database, load_test_database_url, postgres_connect_args
from backend.app.services.background_worker import BackgroundWorker, enqueue_task
from backend.app.services.redis_queue import RedisQueue
from backend.app.services.redis_runtime import redis_runtime_from_environment
from backend.tests.integration.conftest import PostgresDatabase, upgrade


def restart_stopped_service(compose, service):
    container_id = compose("ps", "-a", "-q", service, capture=True).strip()
    assert container_id
    # Compose 2.38.2 supports --wait on up, but not on start. Keep the exact container.
    compose("up", "-d", "--no-deps", "--no-recreate", "--pull", "never", "--wait", "--wait-timeout", "60", service)
    assert compose("ps", "-q", service, capture=True).strip() == container_id


def verify_runtime(compose, pg_port, redis_password, redis_port):
    db_url = load_test_database_url()
    engine = create_engine(db_url, connect_args=postgres_connect_args(db_url), pool_pre_ping=True, hide_parameters=True)
    runtime = redis_runtime_from_environment(db_url)
    assert runtime is not None
    client = runtime.client
    queue = RedisQueue(client, namespace=runtime.namespace, reclaim_idle_ms=0)
    try:
        try:
            with psycopg.connect(host="127.0.0.1", port=pg_port, dbname="jobpilot_test", user="stage0_fixture",
                                 password=secrets.token_hex(20), connect_timeout=3):
                raise AssertionError("PostgreSQL accepted an incorrect password")
        except psycopg.OperationalError as error:
            assert "password authentication failed" in str(error)
        for password in (None, secrets.token_urlsafe(32)):
            with Redis(host="127.0.0.1", port=redis_port, password=password, socket_timeout=1) as unauthorized:
                try:
                    unauthorized.ping()
                except AuthenticationError:
                    pass
                else:
                    raise AssertionError("Redis accepted missing or incorrect credentials")
        os.environ["HIRE_STEWARD_REDIS_PASSWORD"] = secrets.token_urlsafe(32)
        wrong_runtime = redis_runtime_from_environment(db_url)
        assert wrong_runtime is not None
        try:
            assert not wrong_runtime.available() and wrong_runtime.read_counts() is None
        finally:
            wrong_runtime.client.close()
            os.environ["HIRE_STEWARD_REDIS_PASSWORD"] = redis_password

        with engine.connect() as connection:
            confirm_postgres_database(connection, "jobpilot_test")
            assert connection.exec_driver_sql("SELECT current_user").scalar_one() == "stage0_fixture"
            assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == "170011"
            assert not connection.exec_driver_sql("SELECT tablename FROM pg_tables WHERE schemaname='public'").all()
        assert runtime.available()
        version = client.info("server")["redis_version"]
        assert version.startswith("7.")
        assert client.config_get("appendonly", "appendfsync", "protected-mode") == {
            "appendonly": "yes", "appendfsync": "always", "protected-mode": "yes",
        }
        print(f"PostgreSQL 17.11 and Redis {version} authenticated; invalid credentials rejected", flush=True)

        factory = sessionmaker(engine, expire_on_commit=False)
        upgrade(PostgresDatabase(engine, factory, "public"))
        worker = BackgroundWorker(factory, worker_id="compose-recovery", dispatch_queue=queue,
                                  on_queue_changed=runtime.invalidate_queue_counts)

        def record_effect(payload, db):
            db.add(AuditEvent(id=payload["id"], event_type="COMPOSE_RECOVERY", entity_type="BACKGROUND_TASK",
                              entity_id=payload["id"], payload_json={}))
            return {"recovered": True}

        def enqueue():
            with factory.begin() as session:
                task, _ = enqueue_task(session, "COMPOSE_RECOVERY", payload={"id": str(uuid4())})
            return task.id

        worker.register_handler("COMPOSE_RECOVERY", record_effect)
        client.config_set("save", "")
        client.set("compose:aof-probe", "synthetic")
        queue.publish("compose-pending", "generation-1")
        queue.publish("compose-pending", "generation-1")
        assert client.xlen(f"{runtime.namespace}:dispatch") == 1
        pending = queue.receive("before-redis-stop")
        assert pending is not None
        compose("exec", "-T", "redis", "sh", "-ec", "test -s /data/appendonlydir/appendonly.aof.manifest && test ! -e /data/dump.rdb")
        compose("stop", "redis")
        assert not runtime.available() and runtime.read_counts() is None
        first = enqueue()
        assert worker.run_once(), "Canonical database fallback did not settle work during Redis outage"

        restart_stopped_service(compose, "redis")
        assert client.get("compose:aof-probe") == "synthetic"
        assert queue.receive("after-redis-start") == pending
        queue.acknowledge(pending)
        print("Redis AOF restored the value and original pending delivery to the existing client", flush=True)

        # The existing worker defers Redis reconnects for five seconds after an outage.
        # Observe a new Stream delivery to prove this run used Redis again.
        sleep(5.1)
        second = enqueue()
        runtime.write_counts({"PENDING": 1})
        assert runtime.read_counts() == {"PENDING": 1}
        assert worker.run_once()
        assert runtime.read_counts() is None
        assert not worker.run_once()
        assert client.xlen(f"{runtime.namespace}:dispatch") == 0
        group, = client.xinfo_groups(f"{runtime.namespace}:dispatch")
        assert group["last-delivered-id"] != pending.message_id and group["pending"] == 0

        compose("stop", "db")
        restart_stopped_service(compose, "db")
        with factory() as session:
            assert session.connection().exec_driver_sql("SELECT current_database()").scalar_one() == "jobpilot_test"
            for task_id in (first, second):
                task = session.get(BackgroundTask, task_id)
                assert task.status == "COMPLETED" and task.result_json == {"recovered": True}
            effects = session.scalars(select(AuditEvent).where(AuditEvent.event_type == "COMPOSE_RECOVERY")).all()
            assert len(effects) == 2 and len({effect.entity_id for effect in effects}) == 2
        print("PostgreSQL restart retained both completed tasks and their single effects; original engine reconnected", flush=True)
    finally:
        queue.close()
        engine.dispose()


def main():
    if (sys.platform != "linux" or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise SystemExit("Compose recovery requires a disposable GitHub-hosted Linux runner")
    for name in tuple(os.environ):
        if name.startswith(("COMPOSE_", "DOCKER_", "PG")) or name == "DATABASE_URL":
            os.environ.pop(name)
    project = f"hire-stage0-{uuid4().hex}"
    with socket.socket() as postgres_socket, socket.socket() as redis_socket:
        postgres_socket.bind(("127.0.0.1", 0))
        redis_socket.bind(("127.0.0.1", 0))
        pg_port, redis_port = postgres_socket.getsockname()[1], redis_socket.getsockname()[1]
    pg_password, redis_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    for password in (pg_password, redis_password):
        print(f"::add-mask::{password}", flush=True)
    os.environ.update(
        POSTGRES_DB="jobpilot_test", POSTGRES_USER="stage0_fixture", POSTGRES_PASSWORD=pg_password,
        POSTGRES_PORT=str(pg_port), HIRE_STEWARD_REDIS_PASSWORD=redis_password, HIRE_STEWARD_REDIS_PORT=str(redis_port),
        JOBPILOT_TEST_DATABASE_URL=f"postgresql+psycopg://stage0_fixture:{pg_password}@127.0.0.1:{pg_port}/jobpilot_test",
        JOBPILOT_TEST_REDIS_URL=f"redis://:{redis_password}@127.0.0.1:{redis_port}/0",
        ENABLE_BACKGROUND_SERVICES="false", LIVE_DISCOVERY_ENABLED="false",
    )

    def docker(*args, capture=False):
        return subprocess.run(["docker", "--host", "unix:///var/run/docker.sock", *args], check=True, text=True,
                              stdout=subprocess.PIPE if capture else None, timeout=180).stdout

    def compose(*args, capture=False):
        return docker("compose", "--env-file", "/dev/null", "-f", "compose.yaml", "-p", project, *args, capture=capture)

    label = f"label=com.docker.compose.project={project}"
    assert not docker("ps", "-aq", "--filter", label, capture=True).strip()
    assert not docker("volume", "ls", "-q", "--filter", label, capture=True).strip()
    assert not docker("network", "ls", "-q", "--filter", label, capture=True).strip()
    docker("compose", "version")
    compose("config", "--quiet")
    try:
        compose("up", "-d", "--pull", "always", "--wait", "--wait-timeout", "75")
        for service, image, target, port, volume in (
            ("db", "postgres:17.11-bookworm", "5432/tcp", pg_port, "postgres-data"),
            ("redis", "redis:7-alpine", "6379/tcp", redis_port, "redis-data"),
        ):
            container_id = compose("ps", "-q", service, capture=True).strip()
            container, = json.loads(docker("container", "inspect", container_id, capture=True))
            assert container["Config"]["Labels"]["com.docker.compose.project"] == project
            assert container["Config"]["Image"] == image
            assert container["NetworkSettings"]["Ports"][target] == [{"HostIp": "127.0.0.1", "HostPort": str(port)}]
            assert list(container["NetworkSettings"]["Networks"]) == [f"{project}_default"]
            assert [(mount["Type"], mount.get("Name")) for mount in container["Mounts"]] == [("volume", f"{project}_{volume}")]
            assert container["State"]["Health"]["Status"] == "healthy"
            image_info, = json.loads(docker("image", "inspect", container["Image"], capture=True))
            assert image_info["RepoDigests"]
            print(f"{service}: {image}; registry digests {image_info['RepoDigests']}; image ID {container['Image']}", flush=True)

        verify_runtime(compose, pg_port, redis_password, redis_port)
        with TemporaryDirectory(prefix="hire-steward-compose-results-") as directory:
            report = Path(directory) / "redis.xml"
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "--show-capture=no", f"--junitxml={report}",
                            "backend/tests/integration/test_redis_queue.py"], check=True, timeout=120)
            cases = ElementTree.parse(report).findall(".//testcase")
            assert len(cases) == 7 and all(len(case) == 0 for case in cases), "All seven real Redis cases must execute"
    finally:
        compose("down", "--timeout", "15")
        assert not docker("ps", "-aq", "--filter", label, capture=True).strip()
        assert not docker("network", "ls", "-q", "--filter", label, capture=True).strip()
        print("Disposable Compose containers and network stopped; volumes left to hosted VM disposal", flush=True)


if __name__ == "__main__":
    main()
