"""Live report events over Redis Streams, delivered to clients as SSE.

Why a Stream instead of pub/sub: ``XREAD`` from an entry id gives a
reconnecting client replay of everything it missed — the browser's
EventSource resends ``Last-Event-ID`` automatically — and each SSE
connection can run its own blocking read, so there is no in-process fan-out
machinery to get wrong. The tradeoff is one Redis connection per subscriber,
which is fine at this scale; swap to pub/sub + a shared fan-out task if
subscriber counts ever matter.

The stream is capped (``XADD MAXLEN ~ 1024``) and Redis runs without
persistence here, so events are ephemeral by design — the SSE layer is an
accelerant for the UI; polling remains the source of truth.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

import redis
import redis.asyncio as aioredis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

STREAM_KEY = "events:reports"
STREAM_MAXLEN = 1024

# Redis stream entry ids look like "1712345678901-0".
_ENTRY_ID_RE = re.compile(r"^\d+-\d+$")

_publisher: Optional[redis.Redis] = None
_async_client: Optional[aioredis.Redis] = None


def _get_publisher() -> Optional[redis.Redis]:
    global _publisher
    if _publisher is None:
        try:
            client = redis.from_url(
                get_settings().redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            client.ping()
            _publisher = client
        except RedisError as exc:  # pragma: no cover - depends on env
            log.warning("events_publisher_unavailable", error=str(exc))
            return None
    return _publisher


def get_async_redis() -> aioredis.Redis:
    """Shared async client for SSE readers (connects lazily per command)."""

    global _async_client
    if _async_client is None:
        _async_client = aioredis.from_url(
            get_settings().redis_url, decode_responses=True
        )
    return _async_client


def publish_report_event(payload: dict[str, Any]) -> None:
    """Append a report event to the stream; never raises (UI accelerant only)."""

    client = _get_publisher()
    if client is None:
        return
    try:
        client.xadd(
            STREAM_KEY,
            {"data": json.dumps(payload, default=str)},
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
    except RedisError as exc:
        global _publisher
        _publisher = None  # reconnect on next publish
        log.warning("event_publish_failed", error=str(exc))


def resolve_start_id(last_event_id: Optional[str]) -> str:
    """Where a (re)connecting client should read from.

    A valid ``Last-Event-ID`` means "replay everything after this"; anything
    else means "new events only" (``$``).
    """

    if last_event_id and _ENTRY_ID_RE.match(last_event_id.strip()):
        return last_event_id.strip()
    return "$"


def format_sse(data: str, *, event: Optional[str] = None, entry_id: Optional[str] = None) -> str:
    """One server-sent event in wire format."""

    lines = []
    if entry_id:
        lines.append(f"id: {entry_id}")
    if event:
        lines.append(f"event: {event}")
    lines.append(f"data: {data}")
    return "\n".join(lines) + "\n\n"
