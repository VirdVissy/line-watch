"""Thin Redis cache wrapper with JSON encoding and graceful degradation."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

import redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

# How long to wait after a failed connection before trying Redis again.
# Keeps a dead Redis from adding connect latency to every request while still
# letting the app self-heal once it comes back.
_RECONNECT_BACKOFF_S = 30.0


class CacheClient:
    def __init__(self, url: str) -> None:
        self._url = url
        self._client: Optional[redis.Redis] = None
        self._last_attempt = 0.0
        self._connect()

    def _connect(self) -> None:
        self._last_attempt = time.monotonic()
        try:
            client = redis.from_url(
                self._url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
            )
            client.ping()
            self._client = client
        except RedisError as exc:  # pragma: no cover - depends on env
            log.warning("redis_unavailable", error=str(exc))
            self._client = None

    def _get_client(self) -> Optional[redis.Redis]:
        if self._client is None and (
            time.monotonic() - self._last_attempt > _RECONNECT_BACKOFF_S
        ):
            self._connect()
        return self._client

    @property
    def available(self) -> bool:
        return self._client is not None

    def ping(self) -> bool:
        """Live connectivity check (used by /health), with reconnect."""

        client = self._get_client()
        if client is None:
            return False
        try:
            return bool(client.ping())
        except RedisError as exc:
            log.warning("redis_ping_failed", error=str(exc))
            self._client = None
            return False

    def get(self, key: str) -> Any:
        client = self._get_client()
        if client is None:
            return None
        try:
            raw = client.get(key)
        except RedisError as exc:
            log.warning("cache_get_failed", key=key, error=str(exc))
            return None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            log.warning("cache_decode_failed", key=key, error=str(exc))
            return None

    def set(self, key: str, value: Any, ttl: int) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            payload = json.dumps(value, default=str)
        except (TypeError, ValueError) as exc:
            log.warning("cache_encode_failed", key=key, error=str(exc))
            return
        try:
            client.setex(key, ttl, payload)
        except RedisError as exc:
            log.warning("cache_set_failed", key=key, error=str(exc))

    def delete_pattern(self, pattern: str) -> int:
        client = self._get_client()
        if client is None:
            return 0
        try:
            keys = list(client.scan_iter(match=pattern, count=200))
            if keys:
                return client.delete(*keys)
        except RedisError as exc:
            log.warning("cache_delete_failed", pattern=pattern, error=str(exc))
        return 0


_cache: CacheClient | None = None


def get_cache() -> CacheClient:
    global _cache
    if _cache is None:
        _cache = CacheClient(get_settings().redis_url)
    return _cache
