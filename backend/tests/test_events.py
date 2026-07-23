"""Events layer: SSE wire format, reconnect ids, stream generator, endpoint.

The stream is infinite by design, so tests drive it through plain asyncio
(where cancellation is reliable) rather than TestClient's portal, and every
async test is wrapped in a hard timeout so a regression fails instead of
hanging the suite.
"""

import asyncio
import json

from fastapi.testclient import TestClient

import app.api.events as events_api
from app.main import app
from app.services.events import STREAM_KEY, format_sse, publish_report_event, resolve_start_id


def _run(coro, timeout: float = 10.0):
    return asyncio.run(asyncio.wait_for(coro, timeout=timeout))


def test_format_sse_full_event():
    assert (
        format_sse('{"a": 1}', event="report", entry_id="123-0")
        == 'id: 123-0\nevent: report\ndata: {"a": 1}\n\n'
    )


def test_format_sse_data_only():
    assert format_sse("x") == "data: x\n\n"


def test_resolve_start_id_accepts_valid_stream_ids():
    assert resolve_start_id("1712345678901-0") == "1712345678901-0"
    assert resolve_start_id("  42-7 ") == "42-7"


def test_resolve_start_id_rejects_garbage():
    for bad in (None, "", "latest", "12-", "-3", "1;XADD evil", "12-0-0"):
        assert resolve_start_id(bad) == "$"


def test_publish_never_raises_without_redis(monkeypatch):
    import app.services.events as events_module

    monkeypatch.setattr(events_module, "_get_publisher", lambda: None)
    publish_report_event({"type": "report"})  # must be a silent no-op


class _StubRequest:
    async def is_disconnected(self) -> bool:
        return False


class _StubRedis:
    """Returns one stream batch, then blocks forever (like an idle XREAD)."""

    def __init__(self) -> None:
        self.calls = 0

    async def xread(self, streams, count, block):
        self.calls += 1
        if self.calls == 1:
            return [(STREAM_KEY, [("7-0", {"data": json.dumps({"x": 1})})])]
        await asyncio.sleep(3600)


def test_event_stream_generator_preamble_and_entry_format(monkeypatch):
    monkeypatch.setattr(events_api, "get_async_redis", lambda: _StubRedis())

    async def collect():
        gen = events_api._event_stream(_StubRequest(), "$")
        chunks = [await anext(gen) for _ in range(3)]
        await gen.aclose()
        return chunks

    retry, connected, event = _run(collect())
    assert retry == "retry: 5000\n\n"
    assert connected.startswith(":")
    assert event == 'id: 7-0\nevent: report\ndata: {"x": 1}\n\n'


def test_stream_endpoint_status_and_headers(monkeypatch):
    # The real stream never ends (and buffering test transports can't consume
    # it), so swap in a finite body — generator logic is covered above; this
    # checks route registration, status, and SSE headers.
    async def finite(request, start_id):
        yield "retry: 5000\n\n"

    monkeypatch.setattr(events_api, "_event_stream", finite)
    resp = TestClient(app).get("/events/stream")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"
    assert "retry: 5000" in resp.text
