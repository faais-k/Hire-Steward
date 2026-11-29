"""Redis Streams delivery for opaque, PostgreSQL-owned task references."""

from __future__ import annotations

from dataclasses import dataclass
import re

from redis import Redis
from redis.exceptions import RedisError, ResponseError


_PUBLISH = """
local existing = redis.call('HGET', KEYS[2], ARGV[1])
if existing and #redis.call('XRANGE', KEYS[1], existing, existing) > 0 then
    return existing
end
local id = redis.call('XADD', KEYS[1], '*', 'task_id', ARGV[2], 'generation', ARGV[3])
redis.call('HSET', KEYS[2], ARGV[1], id)
return id
"""

_ACKNOWLEDGE = """
redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
redis.call('XDEL', KEYS[1], ARGV[2])
if redis.call('HGET', KEYS[2], ARGV[3]) == ARGV[2] then
    redis.call('HDEL', KEYS[2], ARGV[3])
end
"""


class RedisQueueUnavailable(RuntimeError):
    """Redis cannot currently publish or confirm deliveries."""


@dataclass(frozen=True, slots=True)
class QueueDelivery:
    message_id: str
    task_id: str
    generation: str


class RedisQueue:
    """Groups deliver at least once. Only PostgreSQL can grant an execution lease."""

    _group = "workers-v1"

    def __init__(self, client: Redis, *, namespace: str, reclaim_idle_ms: int = 65_000) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9:_-]{1,128}", namespace):
            raise ValueError("Invalid Redis queue namespace")
        if reclaim_idle_ms < 0:
            raise ValueError("Invalid Redis reclaim interval")
        self._client = client
        self._stream = f"{namespace}:dispatch"
        self._index = f"{namespace}:dispatch-index"
        self._reclaim_idle_ms = reclaim_idle_ms
        self._reclaim_cursor = "0-0"
        self._group_initialized = False

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except RedisError:
            return False

    def close(self) -> None:
        self._client.close()

    def publish(self, task_id: str, generation: str) -> None:
        """Atomically publish one dispatch record per pending task generation."""
        try:
            self._client.eval(
                _PUBLISH, 2, self._stream, self._index,
                f"{task_id}|{generation}", task_id, generation,
            )
        except RedisError:
            raise RedisQueueUnavailable("Redis dispatch publication failed") from None

    def _ensure_group(self) -> None:
        if self._group_initialized:
            return
        try:
            self._client.xgroup_create(self._stream, self._group, id="0-0", mkstream=True)
        except ResponseError as exc:
            if not str(exc).startswith("BUSYGROUP"):
                raise
        self._group_initialized = True

    def _receive(self, consumer: str) -> QueueDelivery | None:
        self._ensure_group()
        cursor, reclaimed, *_ = self._client.xautoclaim(
            self._stream, self._group, consumer, self._reclaim_idle_ms,
            start_id=self._reclaim_cursor, count=1,
        )
        self._reclaim_cursor = cursor
        if reclaimed:
            message_id, fields = reclaimed[0]
        else:
            streams = self._client.xreadgroup(self._group, consumer, {self._stream: ">"}, count=1)
            if not streams:
                return None
            message_id, fields = streams[0][1][0]
        return QueueDelivery(message_id, fields.get("task_id", ""), fields.get("generation", ""))

    def receive(self, consumer: str) -> QueueDelivery | None:
        """Recover abandoned deliveries before requesting one unread record."""
        try:
            try:
                return self._receive(consumer)
            except ResponseError as exc:
                if not str(exc).startswith("NOGROUP"):
                    raise
                self._group_initialized = False
                self._reclaim_cursor = "0-0"
                return self._receive(consumer)
        except RedisError:
            raise RedisQueueUnavailable("Redis dispatch receive failed") from None

    def acknowledge(self, delivery: QueueDelivery) -> None:
        """Remove only the acknowledged record and its matching generation index."""
        try:
            self._client.eval(
                _ACKNOWLEDGE, 2, self._stream, self._index, self._group,
                delivery.message_id, f"{delivery.task_id}|{delivery.generation}",
            )
        except RedisError:
            raise RedisQueueUnavailable("Redis dispatch acknowledgement failed") from None
