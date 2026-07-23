# Keep runtime annotations in API routers (no `from __future__ import
# annotations`): see app/api/reports.py for the slowapi failure mode.
import asyncio
from typing import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError

from app.core.logging import get_logger
from app.services.events import (
    STREAM_KEY,
    format_sse,
    get_async_redis,
    resolve_start_id,
)

router = APIRouter(prefix="/events", tags=["events"])
log = get_logger(__name__)

# XREAD block time doubles as the heartbeat interval: when no events arrive
# within it, a comment line keeps proxies from reaping the idle connection.
_BLOCK_MS = 20_000
_REDIS_RETRY_S = 5.0


async def _event_stream(request: Request, start_id: str) -> AsyncIterator[str]:
    # Preamble: reconnect hint for EventSource, then a comment so the client
    # sees bytes immediately.
    yield "retry: 5000\n\n"
    yield ": connected\n\n"

    last_id = start_id
    client = get_async_redis()
    while True:
        if await request.is_disconnected():
            return
        try:
            batches = await client.xread({STREAM_KEY: last_id}, count=100, block=_BLOCK_MS)
        except RedisError as exc:
            log.warning("event_stream_redis_error", error=str(exc))
            yield ": redis-unavailable\n\n"
            await asyncio.sleep(_REDIS_RETRY_S)
            continue
        if not batches:
            yield ": ping\n\n"
            continue
        for _, entries in batches:
            for entry_id, fields in entries:
                last_id = entry_id
                data = fields.get("data")
                if data:
                    yield format_sse(data, event="report", entry_id=entry_id)


@router.get("/stream")
async def stream_events(request: Request) -> StreamingResponse:
    """Server-sent events: every accepted wait report, with fresh live state.

    Reconnecting clients replay missed events automatically — the browser
    resends ``Last-Event-ID`` and we resume the stream from there.
    """

    start_id = resolve_start_id(request.headers.get("last-event-id"))
    return StreamingResponse(
        _event_stream(request, start_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # Tell nginx-style proxies not to buffer the stream.
            "X-Accel-Buffering": "no",
        },
    )
