import asyncio
import io
import json
import logging
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.observability import JsonFormatter, RequestEvents
from app.storage import StorageUnavailable


def test_request_events_redact_inputs_and_measure_failures():
    stream = io.StringIO()
    sink = logging.StreamHandler(stream)
    sink.setFormatter(JsonFormatter())
    logger = logging.getLogger("paved.request")
    store = Mock()
    store.hit.side_effect = StorageUnavailable("secret backend detail")
    with TestClient(create_app(store)) as client:
        logger.addHandler(sink)
        try:
            response = client.get(
                "/hello/private-name?token=private-token",
                headers={"Authorization": "Bearer private-secret"},
            )
            assert len(response.headers["x-request-id"]) == 32
            assert client.post("/hits").status_code == 503
            assert client.get("/private-path").status_code == 404
        finally:
            logger.removeHandler(sink)
    text = stream.getvalue()
    assert not any(
        secret in text
        for secret in [
            "private-name",
            "private-token",
            "private-secret",
            "private-path",
            "secret backend",
        ]
    )
    events = [json.loads(line) for line in text.splitlines()]
    assert [e["status_code"] for e in events] == [200, 503, 404]
    assert [e["route"] for e in events] == ["/hello/{name}", "/hits", "__unmatched__"]
    assert events[1]["level"] == "ERROR"
    assert all(e["duration_ms"] >= 0 for e in events)
    assert len({e["request_id"] for e in events}) == 3


def test_unhandled_exception_still_records_500():
    async def broken(scope, receive, send):
        raise RuntimeError("must not enter event")

    middleware = RequestEvents(broken)
    middleware.log = Mock()
    with pytest.raises(RuntimeError):
        asyncio.run(middleware({"type": "http", "method": "GET"}, None, None))
    event = middleware.log.log.call_args.kwargs["extra"]["event"]
    assert event["status_code"] == 500
    assert event["route"] == "__unmatched__"
