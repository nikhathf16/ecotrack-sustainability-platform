import time
from collections import deque
from threading import Lock

from app.config import get_settings


_attempts: dict[str, deque[float]] = {}
_lock = Lock()
_window_seconds = 60.0
_max_keys = 10_000


def is_login_limited(client_key: str) -> bool:
    now = time.monotonic()
    with _lock:
        _purge_expired(now)
        attempts = _attempts.get(client_key, deque())
        return len(attempts) >= get_settings().rate_limit_login_per_minute


def record_login_failure(client_key: str) -> None:
    now = time.monotonic()
    with _lock:
        _purge_expired(now)
        if client_key not in _attempts and len(_attempts) >= _max_keys:
            _attempts.pop(next(iter(_attempts)))
        _attempts.setdefault(client_key, deque()).append(now)


def clear_login_failures(client_key: str) -> None:
    with _lock:
        _attempts.pop(client_key, None)


def _purge_expired(now: float) -> None:
    expired_keys = []
    for key, attempts in _attempts.items():
        while attempts and now - attempts[0] > _window_seconds:
            attempts.popleft()
        if not attempts:
            expired_keys.append(key)
    for key in expired_keys:
        _attempts.pop(key, None)
