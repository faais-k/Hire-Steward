from sqlalchemy.engine import make_url

from backend.app.services.redis_runtime import RedisRuntime, redis_runtime_from_environment


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expiration = None

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, *, ex):
        self.values[key] = value
        self.expiration = ex

    def delete(self, key):
        self.values.pop(key, None)


def test_queue_counts_use_a_bounded_cache_and_can_be_invalidated():
    client = FakeRedis()
    runtime = RedisRuntime(client, "hire-steward:test")
    assert runtime.read_counts() is None

    runtime.write_counts({"PENDING": 2, "RUNNING": 1})
    assert runtime.read_counts() == {"PENDING": 2, "RUNNING": 1}
    assert client.expiration == 3

    runtime.invalidate_queue_counts()
    assert runtime.read_counts() is None


def test_invalid_cache_value_is_treated_as_a_miss():
    client = FakeRedis()
    runtime = RedisRuntime(client, "hire-steward:test")
    runtime.write_counts({"PENDING": 2})
    key = next(iter(client.values))
    for payload in ('["PENDING"]', '{"PENDING":true}', '{"PENDING":-1}', '{"SECRET":0}'):
        client.values[key] = payload
        assert runtime.read_counts() is None


def test_production_client_is_opt_in_and_namespaced_by_database(monkeypatch):
    url = make_url("postgresql+psycopg://test@127.0.0.1/jobpilot_test")
    monkeypatch.delenv("HIRE_STEWARD_REDIS_PASSWORD", raising=False)
    assert redis_runtime_from_environment(url) is None

    monkeypatch.setenv("HIRE_STEWARD_REDIS_PASSWORD", "x" * 32)
    monkeypatch.setenv("HIRE_STEWARD_REDIS_PORT", "56379")
    runtime = redis_runtime_from_environment(url)
    other = redis_runtime_from_environment(url.set(database="jobpilot_e2e"))
    assert runtime is not None and other is not None
    try:
        assert runtime.namespace != other.namespace
        assert runtime.client.connection_pool.connection_kwargs["host"] == "127.0.0.1"
        assert runtime.client.connection_pool.connection_kwargs["port"] == 56379
    finally:
        runtime.client.close()
        other.client.close()
