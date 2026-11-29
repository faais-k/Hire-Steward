"""Loopback Redis client and short-lived operational counts."""

from __future__ import annotations

import hashlib
import json
import os
import re

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy.engine import URL

QUEUE_COUNTS_TTL_SECONDS = 3
CACHEABLE_STATUSES = frozenset({"PENDING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "PAUSED"})


class RedisRuntime:
    def __init__(self, client: Redis, namespace: str) -> None:
        self.client = client
        self.namespace = namespace
        self._counts_key = f"{namespace}:queue-counts:v1"

    def read_counts(self) -> dict[str, int] | None:
        try:
            raw = self.client.get(self._counts_key)
            counts = json.loads(raw) if raw is not None else None
        except (RedisError, ValueError):
            return None
        if isinstance(counts, dict) and all(
            status in CACHEABLE_STATUSES and type(count) is int and count >= 0
            for status, count in counts.items()
        ):
            return counts
        return None

    def write_counts(self, counts: dict[str, int]) -> None:
        try:
            self.client.set(self._counts_key, json.dumps(counts), ex=QUEUE_COUNTS_TTL_SECONDS)
        except RedisError:
            pass

    def invalidate_queue_counts(self) -> None:
        try:
            self.client.delete(self._counts_key)
        except RedisError:
            pass

    def available(self) -> bool:
        try:
            return bool(self.client.ping())
        except RedisError:
            return False


def redis_runtime_from_environment(database_url: URL) -> RedisRuntime | None:
    password = os.getenv("HIRE_STEWARD_REDIS_PASSWORD")
    if not password:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", password):
        raise ValueError("HIRE_STEWARD_REDIS_PASSWORD must use 32–128 base64url characters.")
    raw_port = os.getenv("HIRE_STEWARD_REDIS_PORT", "6379")
    if not raw_port.isascii() or not raw_port.isdecimal() or len(raw_port) > 5:
        raise ValueError("HIRE_STEWARD_REDIS_PORT must be a TCP port.")
    port = int(raw_port)
    if not 1 <= port <= 65535:
        raise ValueError("HIRE_STEWARD_REDIS_PORT must be a TCP port.")
    scope = database_url.set(password="").render_as_string(hide_password=True)
    namespace = f"hire-steward:{hashlib.sha256(scope.encode()).hexdigest()[:32]}"
    client = Redis(
        host="127.0.0.1",
        port=port,
        password=password,
        decode_responses=True,
        socket_connect_timeout=0.4,
        socket_timeout=0.4,
        retry=Retry(NoBackoff(), 0),
    )
    return RedisRuntime(client, namespace)
