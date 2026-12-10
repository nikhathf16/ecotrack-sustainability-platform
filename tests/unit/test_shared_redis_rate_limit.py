import json
import os
import shutil
import ssl
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from redis import Redis
from redis.connection import SSLConnection
from redis.exceptions import (
    AuthenticationError,
    ConnectionError as RedisConnectionError,
    ResponseError,
)

from app.config import get_settings
from app.core import chat_rate_limit
from app.core.chat_rate_limit import (
    RateLimiterUnavailable,
    close_redis_client,
    consume_rate_limit,
    get_redis_client,
)


REDIS_IMAGE = "redis:7-alpine"
REDIS_OPT_IN = "ECO_TRACK_RUN_ISOLATED_REDIS_TESTS"
TEST_REDIS_URL = "rediss://unit-user:unit-secret@redis.example.test:6380/0"


def test_redis_client_uses_tls_tcp_auth_and_closes_cached_client(monkeypatch):
    from types import SimpleNamespace

    from app.core import chat_rate_limit

    created = {}

    class FakeRedis:
        def close(self):
            created["closed"] = True

    monkeypatch.setattr(
        chat_rate_limit,
        "get_settings",
        lambda: SimpleNamespace(redis_connection_url=TEST_REDIS_URL),
    )
    monkeypatch.setattr(
        chat_rate_limit.Redis,
        "from_url",
        lambda url, **kwargs: created.update(url=url, kwargs=kwargs) or FakeRedis(),
    )
    get_redis_client.cache_clear()
    try:
        client = get_redis_client()
        assert isinstance(client, FakeRedis)
        assert created["url"] == TEST_REDIS_URL
        assert created["kwargs"] == {
            "decode_responses": True,
            "socket_connect_timeout": 1,
            "socket_timeout": 1,
            "health_check_interval": 30,
            "ssl_check_hostname": True,
        }

        close_redis_client()
        assert created["closed"] is True
        assert get_redis_client.cache_info().currsize == 0
    finally:
        get_redis_client.cache_clear()


def test_local_plain_redis_url_does_not_receive_tls_options(monkeypatch):
    from types import SimpleNamespace

    created = {}

    class FakeRedis:
        def close(self):
            created["closed"] = True

    monkeypatch.setattr(
        chat_rate_limit,
        "get_settings",
        lambda: SimpleNamespace(
            redis_connection_url="redis://local-user:local-password@localhost:6379/0"
        ),
    )
    monkeypatch.setattr(
        chat_rate_limit.Redis,
        "from_url",
        lambda url, **kwargs: created.update(url=url, kwargs=kwargs) or FakeRedis(),
    )
    get_redis_client.cache_clear()
    try:
        client = get_redis_client()
        assert isinstance(client, FakeRedis)
        assert "ssl_check_hostname" not in created["kwargs"]
        assert created["kwargs"]["socket_connect_timeout"] == 1
        assert created["kwargs"]["socket_timeout"] == 1
        close_redis_client()
        assert created["closed"] is True
    finally:
        get_redis_client.cache_clear()


def test_redis_py_parses_rediss_tls_and_credentials_without_connecting():
    client = Redis.from_url(
        TEST_REDIS_URL,
        decode_responses=True,
        ssl_check_hostname=True,
    )
    connection = None
    try:
        pool = client.connection_pool
        assert pool.connection_class is SSLConnection
        assert pool.connection_kwargs["username"] == "unit-user"
        assert pool.connection_kwargs["password"] == "unit-secret"
        assert pool.connection_kwargs["host"] == "redis.example.test"
        assert pool.connection_kwargs["port"] == 6380

        connection = pool.make_connection()
        assert connection.cert_reqs == ssl.CERT_REQUIRED
        assert connection.check_hostname is True
        assert connection._sock is None
    finally:
        if connection is not None:
            connection.disconnect()
        client.close()


def test_redis_client_construction_failure_does_not_echo_url_or_secret(monkeypatch):
    from types import SimpleNamespace

    from app.core import chat_rate_limit

    secret_url = "rediss://unit-user:must-not-appear@redis.example.test:6380/0"
    monkeypatch.setattr(
        chat_rate_limit,
        "get_settings",
        lambda: SimpleNamespace(redis_connection_url=secret_url),
    )

    def reject_url(_url, **_kwargs):
        raise ValueError("provider rejected credential-bearing URL")

    monkeypatch.setattr(chat_rate_limit.Redis, "from_url", reject_url)
    get_redis_client.cache_clear()
    try:
        with pytest.raises(RateLimiterUnavailable) as error:
            get_redis_client()
        assert "must-not-appear" not in str(error.value)
        assert "redis.example.test" not in str(error.value)
    finally:
        get_redis_client.cache_clear()


def test_rate_limit_connection_failure_is_fail_closed_without_retry_or_fallback(
    monkeypatch,
):
    def unavailable():
        raise RedisConnectionError("private connection detail")

    monkeypatch.setattr(chat_rate_limit, "get_redis_client", unavailable)
    with pytest.raises(RateLimiterUnavailable) as error:
        consume_rate_limit("ecotrack:rate-limit:chat:synthetic", 10)
    assert "private connection detail" not in str(error.value)


def _docker(args, timeout=30, input_text=None, input_bytes=None):
    child_environment = os.environ.copy()
    child_environment.pop("REDIS_URL", None)
    if input_bytes is not None:
        return subprocess.run(
            ["docker", *args],
            capture_output=True,
            input=input_bytes,
            env=child_environment,
            timeout=timeout,
            check=False,
        )
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        input=input_text,
        env=child_environment,
        timeout=timeout,
        check=False,
    )


def _resp_command(*parts):
    encoded_parts = []
    for part in parts:
        value = str(part).encode("utf-8")
        encoded_parts.append(f"${len(value)}\r\n{value.decode('utf-8')}\r\n")
    return f"*{len(parts)}\r\n{''.join(encoded_parts)}"


@pytest.fixture(scope="module")
def isolated_redis():
    if os.getenv(REDIS_OPT_IN) != "1":
        pytest.skip(f"Set {REDIS_OPT_IN}=1 to run disposable Redis tests")
    if shutil.which("docker") is None:
        pytest.skip("Docker CLI unavailable; Redis integration tests were not run")
    daemon = _docker(["info", "--format", "{{.ServerVersion}}"])
    if daemon.returncode != 0:
        pytest.skip("Docker daemon unavailable; Redis integration tests were not run")
    image = _docker(["image", "inspect", REDIS_IMAGE, "--format", "{{.Id}}"])
    if image.returncode != 0:
        pytest.skip(f"{REDIS_IMAGE} is not cached; image pulling is disabled in tests")

    token = uuid.uuid4().hex
    name = f"ecotrack-redis-rate-test-{token}"
    container_id = None
    client = None
    inspection_client = None
    unauthenticated_client = None
    original_url_present = "REDIS_URL" in os.environ
    original_url = os.environ.get("REDIS_URL")

    try:
        created = _docker(
            [
                "run",
                "--detach",
                "--rm",
                "--name",
                name,
                "--label",
                "ecotrack.disposable-rate-limit-test=true",
                "--publish",
                "127.0.0.1::6379",
                "--tmpfs",
                "/data:rw,noexec,nosuid,nodev,size=67108864",
                REDIS_IMAGE,
                "redis-server",
                "--save",
                "",
                "--appendonly",
                "no",
            ],
            timeout=60,
        )
        if created.returncode != 0:
            pytest.skip(
                "Could not start disposable Redis: "
                f"{created.stderr.strip() or created.stdout.strip()}"
            )
        container_id = created.stdout.strip()

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ready = _docker(["exec", container_id, "redis-cli", "ping"])
            if ready.returncode == 0 and ready.stdout.strip() == "PONG":
                break
            time.sleep(0.25)
        else:
            pytest.skip("Disposable Redis did not become ready")

        inspected = _docker(["inspect", container_id])
        if inspected.returncode != 0:
            pytest.skip("Could not verify the disposable Redis identity")
        info = json.loads(inspected.stdout)[0]
        labels = info["Config"].get("Labels") or {}
        if (
            info["Id"] != container_id
            or info["Name"] != f"/{name}"
            or info["Config"]["Image"] != REDIS_IMAGE
            or not info["State"]["Running"]
            or info["Mounts"]
            or "/data" not in (info["HostConfig"].get("Tmpfs") or {})
            or labels.get("ecotrack.disposable-rate-limit-test") != "true"
        ):
            pytest.skip("Redis container is not demonstrably disposable")

        published = _docker(["port", container_id, "6379/tcp"])
        if published.returncode != 0 or not published.stdout.strip():
            pytest.skip("Could not verify the disposable Redis port")
        host, port = published.stdout.strip().splitlines()[0].rsplit(":", maxsplit=1)
        if host not in {"127.0.0.1", "localhost"}:
            pytest.skip("Disposable Redis is not loopback-only")

        password = uuid.uuid4().hex
        inspection_password = uuid.uuid4().hex
        acl_commands = "".join(
            (
                _resp_command(
                    "ACL",
                    "SETUSER",
                    "ecotrack_test",
                    "on",
                    f">{password}",
                    "~ecotrack:rate-limit:*",
                    "+ping",
                    "+eval",
                    "+time",
                    "+zremrangebyscore",
                    "+zcard",
                    "+zrange",
                    "+zadd",
                    "+pexpire",
                ),
                _resp_command(
                    "ACL",
                    "SETUSER",
                    "ecotrack_test_inspector",
                    "on",
                    f">{inspection_password}",
                    "~ecotrack:rate-limit:*",
                    "+ping",
                    "+pttl",
                ),
                _resp_command("ACL", "SETUSER", "default", "off"),
            )
        )
        configured = _docker(
            ["exec", "-i", container_id, "redis-cli", "--pipe"],
            input_bytes=acl_commands.encode("utf-8"),
        )
        if configured.returncode != 0:
            sanitized_error = (
                configured.stdout.decode("utf-8", errors="replace")
                + "\n"
                + configured.stderr.decode("utf-8", errors="replace")
            )
            for secret in (password, inspection_password):
                sanitized_error = sanitized_error.replace(secret, "[redacted]")
            pytest.fail(
                "Could not configure ACLs on the disposable Redis instance "
                f"(exit {configured.returncode}): {sanitized_error.strip()}"
            )

        unauthenticated_client = Redis(
            host=host,
            port=int(port),
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        with pytest.raises(AuthenticationError):
            unauthenticated_client.ping()

        os.environ["REDIS_URL"] = (
            f"redis://ecotrack_test:{password}@{host}:{int(port)}/0"
        )
        get_settings.cache_clear()
        chat_rate_limit.get_redis_client.cache_clear()
        client = chat_rate_limit.get_redis_client()
        inspection_client = Redis.from_url(
            f"redis://ecotrack_test_inspector:{inspection_password}@"
            f"{host}:{int(port)}/0",
            decode_responses=True,
        )
        if not client.ping():
            pytest.fail("Disposable Redis did not respond to PING")
        yield {
            "client": client,
            "inspection_client": inspection_client,
            "container_id": container_id,
        }
    finally:
        if client is not None:
            client.close()
        if inspection_client is not None:
            inspection_client.close()
        if unauthenticated_client is not None:
            unauthenticated_client.close()
        chat_rate_limit.get_redis_client.cache_clear()
        if original_url_present:
            os.environ["REDIS_URL"] = original_url
        else:
            os.environ.pop("REDIS_URL", None)
        get_settings.cache_clear()
        if container_id:
            existing = _docker(["inspect", container_id])
            if existing.returncode == 0:
                stopped = _docker(["stop", "--time", "5", container_id], timeout=15)
                if stopped.returncode != 0:
                    removed = _docker(["rm", "--force", container_id], timeout=15)
                    if removed.returncode != 0:
                        raise RuntimeError("Could not clean up disposable Redis container")


def test_redis_sliding_window_is_shared_atomic_and_fails_closed(isolated_redis):
    redis_client = isolated_redis["client"]
    inspection_client = isolated_redis["inspection_client"]
    key = f"ecotrack:rate-limit:household-invitations:{uuid.uuid4()}"
    for _ in range(10):
        assert consume_rate_limit(key, 10).allowed
    denied = consume_rate_limit(key, 10)
    assert not denied.allowed
    assert 1 <= denied.retry_after <= 60
    assert 0 < inspection_client.pttl(key) <= 60_000
    with pytest.raises(ResponseError):
        redis_client.set(f"outside-namespace:{uuid.uuid4()}", "forbidden")

    other_user_key = f"ecotrack:rate-limit:household-invitations:{uuid.uuid4()}"
    assert consume_rate_limit(other_user_key, 10).allowed

    expiring_key = f"ecotrack:rate-limit:chat:{uuid.uuid4()}"
    assert consume_rate_limit(expiring_key, 1, window_seconds=0.1).allowed
    assert not consume_rate_limit(expiring_key, 1, window_seconds=0.1).allowed
    time.sleep(0.15)
    assert consume_rate_limit(expiring_key, 1, window_seconds=0.1).allowed

    concurrent_key = f"ecotrack:rate-limit:chat:{uuid.uuid4()}"
    with ThreadPoolExecutor(max_workers=32) as executor:
        decisions = list(
            executor.map(
                lambda _: consume_rate_limit(concurrent_key, 10),
                range(32),
            )
        )
    assert sum(decision.allowed for decision in decisions) == 10
    assert not consume_rate_limit(concurrent_key, 10).allowed

    stopped = _docker(["stop", "--time", "5", isolated_redis["container_id"]], timeout=15)
    assert stopped.returncode == 0
    chat_rate_limit.get_redis_client.cache_clear()
    with pytest.raises(RateLimiterUnavailable):
        consume_rate_limit(f"ecotrack:rate-limit:chat:{uuid.uuid4()}", 10)
