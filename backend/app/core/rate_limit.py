"""Redis-backed login brute-force rate limiter (AGENTS.md §1 allowed Redis key)."""

from __future__ import annotations

import threading

import redis

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300

_pool_lock = threading.Lock()
_pool_url: str | None = None
_redis_pool: redis.ConnectionPool | None = None


def _build_key(ip_address: str | None, username: str) -> str:
    safe_ip = (ip_address or "unknown").strip() or "unknown"
    safe_user = username.strip().lower() or "anonymous"
    return f"login_ratelimit:{safe_ip}:{safe_user}"


def _get_redis_client() -> redis.Redis:
    global _pool_url, _redis_pool
    settings = get_settings()
    with _pool_lock:
        if _redis_pool is None or _pool_url != settings.redis_url:
            if _redis_pool is not None:
                try:
                    _redis_pool.disconnect()
                except Exception:
                    pass
            _redis_pool = redis.ConnectionPool.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                max_connections=16,
            )
            _pool_url = settings.redis_url
        pool = _redis_pool
    return redis.Redis(connection_pool=pool)


def is_login_rate_limited(ip_address: str | None, username: str) -> tuple[bool, int]:
    """Return (limited, retry_after_seconds). Fails open if Redis is unavailable."""
    key = _build_key(ip_address, username)
    client: redis.Redis | None = None
    try:
        client = _get_redis_client()
        raw_count = client.get(key)
        count = int(raw_count) if raw_count is not None else 0
        if count >= LOGIN_MAX_ATTEMPTS:
            ttl = int(client.ttl(key))
            return True, max(ttl, 1)
        return False, 0
    except Exception as exc:
        logger.warning("Login rate-limit check failed open: %s", type(exc).__name__)
        return False, 0
    finally:
        if client is not None:
            client.close()


def record_login_failure(ip_address: str | None, username: str) -> int:
    """Increment failure counter with 300 s window. Returns current count (0 on Redis error)."""
    key = _build_key(ip_address, username)
    client: redis.Redis | None = None
    try:
        client = _get_redis_client()
        count = int(client.incr(key))
        if count == 1:
            client.expire(key, LOGIN_WINDOW_SECONDS)
        return count
    except Exception as exc:
        logger.warning("Login rate-limit record failed open: %s", type(exc).__name__)
        return 0
    finally:
        if client is not None:
            client.close()


def clear_login_failures(ip_address: str | None, username: str) -> None:
    """Clear login failure counter after a successful authentication."""
    key = _build_key(ip_address, username)
    client: redis.Redis | None = None
    try:
        client = _get_redis_client()
        client.delete(key)
    except Exception as exc:
        logger.warning("Login rate-limit clear failed open: %s", type(exc).__name__)
    finally:
        if client is not None:
            client.close()
