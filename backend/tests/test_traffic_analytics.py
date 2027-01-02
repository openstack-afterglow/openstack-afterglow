"""Traffic privacy/security and pass-through observation. No external network needed."""

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from redis.exceptions import AuthenticationError, MaxConnectionsError, OutOfMemoryError, ResponseError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.api.common import traffic_analytics as api
from app.api.deps import get_token_info, require_admin
from app.middleware import traffic_analytics as middleware
from app.models.traffic_analytics import TrafficAnalyticsSettings, TrafficEvent
from app.services import traffic_analytics as service
from app.services.traffic_geo import CountryLookup
from tests.admin_gate import synthetic_verified_admin


@pytest.fixture
def settings(monkeypatch):
    settings = SimpleNamespace(
        traffic_analytics=TrafficAnalyticsSettings(
            enabled=True,
            hmac_key="h" * 32,
            frontend_ingest_key="f" * 32,
        ),
        trusted_proxies="",
    )
    for module in (api, service, middleware):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    service._pending_drops.clear()
    service._pending_drop_reasons.clear()
    service._failure_log_at.clear()
    service._replay_queue.clear()
    service._replay_task = None
    yield settings
    service._pending_drops.clear()
    service._pending_drop_reasons.clear()
    service._failure_log_at.clear()
    service._replay_queue.clear()
    service._replay_task = None


def event(**changes):
    return TrafficEvent(id=uuid4(), at=time.time(), status=200, route="/dashboard", latency_ms=12, **changes)


def test_settings_opt_in_secrets_and_retention():
    assert TrafficAnalyticsSettings().enabled is False
    assert TrafficAnalyticsSettings().retention_days == 30
    for changes in (
        {"enabled": True},
        {"retention_days": 31},
        {"retention_days": 0},
        {"enabled": True, "hmac_key": "x" * 32, "frontend_ingest_key": "x" * 32},
    ):
        with pytest.raises(ValidationError):
            TrafficAnalyticsSettings(**changes)
    for field in ("cluster_cidrs", "backend_trusted_proxy_cidrs", "frontend_trusted_proxy_cidrs"):
        for cidrs in (["*"], ["0.0.0.0/0"], ["172.30.1.1/16"], ["::/0"], ["bad"]):
            with pytest.raises(ValidationError):
                TrafficAnalyticsSettings(**{field: cidrs})


def test_offline_mmdb_metadata_ipv6_and_unknown_reasons(tmp_path, monkeypatch):
    import sys

    path = tmp_path / "country.mmdb"
    path.write_bytes(b"synthetic unit reader seam, not a country database")
    rows = {
        "8.8.8.8": {"country": {"iso_code": "KR"}},
        "2001:4860:4860::8888": {"country": {"iso_code": "US"}},
        "1.1.1.1": {"country": {"iso_code": "ZZ"}},
    }
    reader = SimpleNamespace(
        metadata=lambda: SimpleNamespace(database_type="DBIP-Country-Lite", build_epoch=1790812800),
        get=lambda address: rows.get(address),
        close=lambda: None,
    )
    monkeypatch.setitem(
        sys.modules, "maxminddb", SimpleNamespace(MODE_MMAP=2, open_database=lambda filename, mode: reader)
    )
    geo = CountryLookup(str(path))
    assert geo.state == "offline_mmdb" and geo.provider == "DB-IP"
    assert geo.version == "2026-10-01" and "CC BY 4.0" in geo.attribution
    assert geo.lookup("8.8.8.8") == ("KR", "located")
    assert geo.lookup("2001:4860:4860::8888") == ("US", "located")
    assert geo.lookup(None) == ("XX", "address_unavailable")
    assert geo.lookup("bad") == ("XX", "invalid_address")
    assert geo.lookup("10.1.1.1") == ("XX", "non_global")
    assert geo.lookup("9.9.9.9") == ("XX", "range_missing")
    assert geo.lookup("1.1.1.1") == ("XX", "country_invalid")
    assert CountryLookup("").lookup("8.8.8.8") == ("XX", "database_unconfigured")
    assert CountryLookup(str(tmp_path / "missing.mmdb")).lookup("8.8.8.8") == ("XX", "database_unavailable")


def test_mmdb_corruption_and_wrong_provider_fail_closed(tmp_path, monkeypatch):
    import sys
    from unittest.mock import Mock

    path = tmp_path / "country.mmdb"
    path.write_bytes(b"not a database")

    def corrupt(filename, mode):
        raise ValueError("malformed metadata, never echoed")

    monkeypatch.setitem(sys.modules, "maxminddb", SimpleNamespace(MODE_MMAP=2, open_database=corrupt))
    assert CountryLookup(str(path)).state == "unavailable"
    reader = SimpleNamespace(metadata=lambda: SimpleNamespace(database_type="Other-City", build_epoch=0), close=Mock())
    monkeypatch.setitem(
        sys.modules, "maxminddb", SimpleNamespace(MODE_MMAP=2, open_database=lambda filename, mode: reader)
    )
    assert CountryLookup(str(path)).state == "unavailable"
    reader.close.assert_called_once()


def test_route_cardinality_and_hmac_privacy():
    secret = "h" * 32
    assert service.identity_digest("8.8.8.8", secret) == service.identity_digest("8.8.8.8", secret)
    assert "8.8.8.8" not in service.identity_digest("8.8.8.8", secret)
    assert service.identity_digest("bad", secret) == ""
    assert service.route_category("/dashboard/instances/private-id", "frontend") == "/dashboard"
    assert service.route_category("/api/v1/servers/{server_id}", "backend") == "/api/compute"
    for number in range(1000):
        assert service.route_category(f"/unknown/secret-{number}?token=private", "backend") == "/api/other"


async def test_redis_outage_is_unknown_and_recovered_drops(settings, monkeypatch):
    broken = AsyncMock(side_effect=ConnectionError("redis unavailable"))
    monkeypatch.setattr(service, "_get_redis", broken)
    assert await service.record_event(event(), "backend") is False
    snapshot = await service.snapshot("backend", "24h")
    assert snapshot["state"] == "unavailable"
    assert snapshot["totals"] is None
    assert snapshot["networks"] == []
    assert snapshot["coverage"]["dropped_events"] is None
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(), "backend") is True
    args = redis.eval.call_args.args
    measures = json.loads(args[args[1] + 6])
    assert measures["dropped_events"] == 1
    assert service._pending_drops["backend"] == 0


@pytest.mark.parametrize(
    "failure,reason",
    [
        (TimeoutError("NEVER-ECHO"), "timeout"),
        (RedisTimeoutError("NEVER-ECHO"), "timeout"),
        (ConnectionError("NEVER-ECHO"), "connection"),
        # Pinned redis-py 5 does not type pool exhaustion separately from I/O.
        (RedisConnectionError("Too many connections"), "connection"),
        (RedisConnectionError("No connection available."), "connection"),
        (MaxConnectionsError("NEVER-ECHO"), "capacity"),
        (OutOfMemoryError("NEVER-ECHO"), "capacity"),
        (AuthenticationError("NEVER-ECHO"), "rejected"),
        (ResponseError("NEVER-ECHO"), "rejected"),
        (ValueError("NEVER-ECHO"), "unknown"),
    ],
)
async def test_failures_have_finite_recovered_reason_counts(settings, monkeypatch, failure, reason):
    redis = SimpleNamespace(eval=AsyncMock(side_effect=failure))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert not await service.record_event(event(), "backend")
    assert redis.eval.await_count == 1  # An uncertain Lua write is never replayed.
    unavailable = await service.snapshot("backend", "24h")
    assert unavailable["state"] == "unavailable"
    assert unavailable["coverage"]["drop_reasons"] == {reason: 1}
    assert "NEVER-ECHO" not in repr(unavailable)
    redis.eval.side_effect = None
    redis.eval.return_value = 1
    assert await service.record_event(event(), "backend")
    args = redis.eval.call_args.args
    measures = json.loads(args[args[1] + 6])
    assert measures["dropped_events"] == measures["drop_reason_" + reason] == 1
    assert measures["requests"] == 1
    assert not service._pending_drop_reasons.get("backend")
    assert "NEVER-ECHO" not in repr(args)


async def test_duplicate_restores_detached_drops_until_a_new_acceptance(settings, monkeypatch):
    service._pending_drops["frontend"] = 3
    service._pending_drop_reasons["frontend"]["connection"] = 3
    redis = SimpleNamespace(eval=AsyncMock(side_effect=[0, -1, 1]))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(), "frontend")  # Exact duplicate.
    assert service._pending_drops["frontend"] == 3
    assert not await service.record_event(event(), "frontend")  # Capacity, no partial write.
    assert service._pending_drops["frontend"] == 4
    assert await service.record_event(event(), "frontend")
    args = redis.eval.call_args.args
    measures = json.loads(args[args[1] + 6])
    assert measures["requests"] == 1 and measures["dropped_events"] == 4
    assert measures["drop_reason_connection"] == 3 and measures["drop_reason_capacity"] == 1
    assert service._pending_drops["frontend"] == 0
    assert not service._pending_drop_reasons.get("frontend")


def _measures(call):
    args = call.args
    return json.loads(args[args[1] + 6])


async def test_short_outage_queues_frontend_events_and_replays_each_once(settings, monkeypatch):
    monkeypatch.setattr(service, "REPLAY_MAX_DELAY", 0.01)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(service.asyncio, "sleep", lambda delay: real_sleep(0))
    service._pending_drops["frontend"] = 2
    service._pending_drop_reasons["frontend"]["connection"] = 2
    # The first write commits but its reply is lost, so its replay is a duplicate.
    redis = SimpleNamespace(eval=AsyncMock(side_effect=[RedisTimeoutError(), ConnectionError(), 0, 1]))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    first, second = event(peer_ip="8.8.8.8", forwarded_for="9.9.9.9"), event()
    assert await service.record_event(first, "frontend")
    assert redis.eval.await_count == 1
    assert await service.record_event(second, "frontend")
    assert redis.eval.await_count == 1  # A known outage does not cost the next caller its budget.
    assert "8.8.8.8" not in repr(service._replay_queue) and "9.9.9.9" not in repr(service._replay_queue)
    await service._replay_task
    calls = redis.eval.await_args_list
    ids = [call.args[call.args[1] + 2] for call in calls]
    assert ids == [str(first.id)] * 3 + [str(second.id)]
    assert [_measures(call)["dropped_events"] for call in calls] == [2, 2, 2, 0]
    assert not service._replay_queue
    assert service._pending_drops["frontend"] == 0  # Committed with the first write, never counted again.


async def test_replay_is_bounded_in_size_and_age_and_reports_loss(settings, monkeypatch):
    monkeypatch.setattr(service, "REPLAY_LIMIT", 1)
    redis = SimpleNamespace(eval=AsyncMock(side_effect=ConnectionError()))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(), "frontend")
    assert not await service.record_event(event(), "frontend")
    assert dict(service._pending_drop_reasons["frontend"]) == {"capacity": 1}
    service._replay_queue[0].queued_at -= service.REPLAY_MAX_AGE + 1
    await service._replay_task
    assert not service._replay_queue
    assert service._pending_drops["frontend"] == 2
    # Dedupe shards outlive the oldest replay.
    assert service.REPLAY_MAX_AGE + service.REPLAY_TIMEOUT + service.REPLAY_MAX_DELAY < 300


@pytest.mark.parametrize("result,lost", [(-1, {"capacity": 1}), (ResponseError("NEVER-ECHO"), {"rejected": 1})])
async def test_replay_does_not_repeat_a_refused_write(settings, monkeypatch, result, lost):
    redis = SimpleNamespace(eval=AsyncMock(side_effect=[RedisTimeoutError(), result]))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(), "frontend")
    await service._replay_task
    assert redis.eval.await_count == 2 and not service._replay_queue
    assert dict(service._pending_drop_reasons["frontend"]) == lost


async def test_queued_duplicate_of_another_delivery_returns_its_drops(settings, monkeypatch):
    redis = SimpleNamespace(eval=AsyncMock(side_effect=[RedisTimeoutError(), 1, 0]))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    same = event()
    assert await service.record_event(same, "frontend")
    service._pending_drops["frontend"] = 3
    service._pending_drop_reasons["frontend"]["timeout"] = 3
    assert await service.record_event(same, "frontend")
    await service._replay_task
    assert service._pending_drops["frontend"] == 3
    assert service._pending_drop_reasons["frontend"]["timeout"] == 3


async def test_ingest_accepts_an_event_during_a_short_outage(settings, monkeypatch):
    app = FastAPI()
    app.include_router(api.ingest_router, prefix="/ingest")

    async def hang(*args):
        await asyncio.Event().wait()

    hanging = SimpleNamespace(eval=hang)
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=hanging))
    monkeypatch.setattr(service, "WRITE_TIMEOUT", 0.01)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/ingest/events", headers={"Authorization": "Bearer " + "f" * 32}, json=event().model_dump(mode="json")
        )
    assert response.status_code == 200 and response.json() == {"accepted": True}
    assert len(service._replay_queue) == 1
    service._replay_task.cancel()


async def test_cancelled_write_restores_coverage_and_propagates(settings, monkeypatch):
    service._pending_drops["backend"] = 2
    service._pending_drop_reasons["backend"]["timeout"] = 2
    redis = SimpleNamespace(eval=AsyncMock(side_effect=asyncio.CancelledError))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    with pytest.raises(asyncio.CancelledError):
        await service.record_event(event(), "backend")
    assert service._pending_drops["backend"] == 3
    assert dict(service._pending_drop_reasons["backend"]) == {"timeout": 2, "unknown": 1}
    assert redis.eval.await_count == 1


@pytest.mark.parametrize("reasons", [{"private-url": 1}, {"timeout": -1}, {"capacity": 1_000_001}, {"timeout": 2}])
def test_reporter_reasons_are_finite_bounded_and_cannot_exceed_loss(reasons):
    with pytest.raises(ValidationError):
        event(reporter_dropped_events=1, reporter_drop_reasons=reasons)


@pytest.mark.parametrize("stage", ["redis_acquire", "aggregate"])
async def test_failure_logs_bound_stage_reason_and_rate_without_payload(settings, monkeypatch, caplog, stage):
    from app.utils.log import SensitiveDataFilter
    from app.utils.structured_logging import JSONFormatter

    failure = RedisTimeoutError("redis://secret-user:secret-pass@private.invalid/?token=NEVER-ECHO")
    redis = SimpleNamespace(eval=AsyncMock(side_effect=failure))
    acquire = AsyncMock(side_effect=failure) if stage == "redis_acquire" else AsyncMock(return_value=redis)
    monkeypatch.setattr(service, "_get_redis", acquire)
    with caplog.at_level("WARNING", logger=service.__name__):
        for _ in range(3):
            assert not await service.record_event(event(peer_ip="8.8.8.8", peer_verified=True), "backend")
    records = [record for record in caplog.records if record.name == service.__name__]
    assert len(records) == 1
    record = records[0]
    assert SensitiveDataFilter().filter(record)
    serialized = JSONFormatter().format(record)
    payload = json.loads(serialized)
    assert payload["traffic_source"] == "backend"
    assert payload["failure_stage"] == stage and payload["failure_reason"] == "timeout"
    expected_scope = "client_initialization" if stage == "redis_acquire" else "pool_connect_command_reply"
    assert payload["stage_scope"] == expected_scope
    assert isinstance(payload["elapsed_ms"], (float, int)) and payload["elapsed_ms"] >= 0
    assert not any(value in serialized for value in ("NEVER-ECHO", "secret-pass", "private.invalid", "8.8.8.8"))
    assert service._pending_drops["backend"] == 3
    assert dict(service._pending_drop_reasons["backend"]) == {"timeout": 3}
    assert acquire.await_count == 3
    assert redis.eval.await_count == (3 if stage == "aggregate" else 0)


async def test_unknown_sizes_are_not_false_zero(settings, monkeypatch):
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    await service.record_event(event(peer_ip="8.8.8.8", peer_verified=True), "frontend")
    args = redis.eval.call_args.args
    measures = json.loads(args[args[1] + 6])
    assert measures["request_bytes_known"] == 0
    assert measures["response_bytes_known"] == 0
    assert measures["unlocated"] == 1
    assert "8.8.8.8" not in repr(args)
    assert service._metrics(measures)["request_bytes"] is None
    assert service._metrics(measures)["unique_visitors"] is None


def asgi_scope(path="/api/v1/servers/private-id", headers=None):
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"token=NEVER-RETAIN",
        "headers": headers or [],
        "client": ("8.8.8.8", 1234),
        "server": ("test", 80),
        "scheme": "http",
        "route": SimpleNamespace(path="/api/v1/servers/{server_id}"),
    }


async def test_middleware_streams_messages_unchanged_and_only_reads_on_demand(settings, monkeypatch):
    recorded = []

    async def record(value, source):
        recorded.append((value, source))
        return True

    monkeypatch.setattr(middleware, "record_event", record)
    domain_record = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_domain_request", domain_record)

    incoming = [
        {"type": "http.request", "body": b"abc", "more_body": True},
        {"type": "http.request", "body": b"defg", "more_body": False},
    ]
    receive = AsyncMock(side_effect=incoming)
    sent = []
    output = [
        {"type": "http.response.start", "status": 201, "headers": []},
        {"type": "http.response.body", "body": b"one", "more_body": True},
        {"type": "http.response.body", "body": b"two!", "more_body": False},
    ]

    async def send(message):
        sent.append(message)

    async def app(scope, receive, send):
        scope["state"] = {"token_info": {"user_id": "selected-user", "domain_id": "tenant-a"}}
        assert await receive() is incoming[0]
        assert await receive() is incoming[1]
        for message in output:
            await send(message)

    scope = asgi_scope()
    scope["extensions"] = {"afterglow.analytics.original_peer": ("8.8.8.8", 1234)}
    await middleware.TrafficAnalyticsMiddleware(app)(scope, receive, send)
    assert all(left is right for left, right in zip(sent, output))
    assert receive.await_count == 2
    observation, source = recorded[0]
    assert (source, observation.status, observation.request_bytes, observation.response_bytes) == ("backend", 201, 7, 7)
    assert observation.route == "/api/compute"
    assert "NEVER-RETAIN" not in observation.model_dump_json()
    assert "private-id" not in observation.model_dump_json()
    assert observation.peer_ip == "8.8.8.8" and observation.peer_verified
    domain_record.assert_awaited_once()
    domain_call = domain_record.call_args
    assert domain_call.args[0].state.token_info == {"user_id": "selected-user", "domain_id": "tenant-a"}
    assert domain_call.kwargs == {
        "status": 201,
        "route_template": "/api/v1/servers/{server_id}",
        "at": observation.at,
    }


async def test_middleware_does_not_consume_unread_request_and_does_not_mask_error(settings, monkeypatch):
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_event", record)

    receive = AsyncMock()

    async def broken(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"partial", "more_body": True})
        raise RuntimeError("application failure")

    with pytest.raises(RuntimeError, match="application failure"):
        await middleware.TrafficAnalyticsMiddleware(broken)(asgi_scope(), receive, AsyncMock())
    receive.assert_not_awaited()
    observation = record.call_args.args[0]
    assert observation.request_bytes is None and observation.response_bytes is None
    assert observation.status == 200  # Actual response-start, not fabricated 5xx.


async def test_middleware_metrics_failure_and_analytics_exclusion(settings, monkeypatch):
    record = AsyncMock(side_effect=ConnectionError("metrics down"))
    monkeypatch.setattr(middleware, "record_event", record)

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    await middleware.TrafficAnalyticsMiddleware(app)(asgi_scope(), AsyncMock(), AsyncMock())
    assert record.await_count == 1
    await middleware.TrafficAnalyticsMiddleware(app)(
        asgi_scope("/api/v1/monitoring/traffic/events"), AsyncMock(), AsyncMock()
    )
    assert record.await_count == 1


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("status", [200, 503])
@pytest.mark.parametrize(
    "path,excluded",
    [
        ("/api/v1/activity/experience-events", True),
        ("/api/v1/activity/experience-events/", True),
        ("/api/v1/activity/experience-contract", True),
        ("/api/v1/activity/experience-contract/", True),
        ("/api/v1/activity/experience-events-extra", False),
        ("/api/v1/activity/experience-contract/history", False),
        ("/api/v1/activity", False),
    ],
)
async def test_semantic_self_reporting_is_excluded_without_hiding_activity(
    settings, monkeypatch, status, path, excluded, complete
):
    record = AsyncMock(return_value=True)
    domain = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_event", record)
    monkeypatch.setattr(middleware, "record_domain_request", domain)
    receive = AsyncMock()
    send = AsyncMock()

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": not complete})

    await middleware.TrafficAnalyticsMiddleware(app)(asgi_scope(path), receive, send)
    assert send.await_count == 2
    assert send.call_args_list[0].args[0]["status"] == status
    receive.assert_not_awaited()
    assert record.await_count == domain.await_count == int(not (excluded and complete and 200 <= status < 300))


@pytest.mark.parametrize(
    "path,method,status,complete,raises,excluded",
    [
        ("/api/health", "GET", 200, True, False, True),
        ("/api/v1/health", "HEAD", 204, True, False, True),
        ("/api/v1/health", "GET", 503, True, False, False),
        ("/api/v1/health", "GET", 302, True, False, False),
        ("/api/v1/health", "POST", 200, True, False, False),
        ("/api/v1/health/detail", "GET", 200, True, False, False),
        ("/api/v1/instances/health", "GET", 200, True, False, False),
        ("/api/v1/health", "GET", 200, False, False, False),
        ("/api/v1/health", "GET", 200, True, True, False),
    ],
)
async def test_only_completed_successful_exact_probes_are_excluded(
    settings, monkeypatch, path, method, status, complete, raises, excluded
):
    record = AsyncMock(return_value=True)
    domain = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_event", record)
    monkeypatch.setattr(middleware, "record_domain_request", domain)
    receive = AsyncMock()
    output = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": not complete})
        if raises:
            raise RuntimeError("original application error")

    async def send(message):
        output.append(message)

    scope = asgi_scope(path)
    scope["method"] = method
    if raises:
        with pytest.raises(RuntimeError, match="original application error"):
            await middleware.TrafficAnalyticsMiddleware(app)(scope, receive, send)
    else:
        await middleware.TrafficAnalyticsMiddleware(app)(scope, receive, send)
    assert len(output) == 2 and output[0]["status"] == status
    receive.assert_not_awaited()
    assert record.await_count == domain.await_count == int(not excluded)
    if not excluded:
        assert record.call_args.args[0].response_bytes == (2 if complete else None)


async def test_ingest_writer_scope_freshness_bounds_and_no_validation_echo(settings, monkeypatch):
    app = FastAPI()
    app.include_router(api.ingest_router, prefix="/ingest")
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(api, "record_event", record)
    data = event(peer_ip="8.8.8.8", peer_verified=True).model_dump(mode="json")
    headers = {"Authorization": "Bearer " + "f" * 32}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/ingest/events", json=data)).status_code == 401
        bad = {**data, "country": "KR", "source": "backend", "secret": "NEVER-ECHO"}
        response = await client.post("/ingest/events", headers=headers, json=bad)
        assert response.status_code == 422 and "NEVER-ECHO" not in response.text
        assert (
            await client.post("/ingest/events", headers=headers, json={**data, "at": time.time() - 121})
        ).status_code == 422
        assert (await client.post("/ingest/events", headers=headers, content=b"x" * 2049)).status_code == 413
        response = await client.post("/ingest/events", headers={**headers, "CF-IPCountry": "KR"}, json=data)
        assert response.json() == {"accepted": True}
        assert record.call_args.args[1] == "frontend"
        assert record.call_args.args[0].peer_ip == "8.8.8.8"
        record.return_value = False
        response = await client.post("/ingest/events", headers=headers, json=data)
        assert response.status_code == 503
        assert response.headers["cache-control"] == "no-store"


async def test_admin_aggregate_requires_verified_system_admin(settings, monkeypatch):
    app = FastAPI()
    app.include_router(api.admin_router, prefix="/traffic")
    app.dependency_overrides[get_token_info] = lambda: {"is_system_admin": False, "roles": ["admin"]}
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    observed = AsyncMock(return_value={})
    monkeypatch.setattr(api, "snapshot", observed)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/traffic")).status_code == 403
        observed.assert_not_awaited()
        app.dependency_overrides[get_token_info] = lambda: {"is_system_admin": True}
        assert (await client.get("/traffic?range=all&source=anything")).status_code == 422
        assert (await client.get("/traffic?origin=made-up")).status_code == 422
        observed.assert_not_awaited()
        monkeypatch.setattr(service, "_get_redis", AsyncMock(side_effect=ConnectionError("unavailable")))
        observed.return_value = await service.snapshot("backend", "24h")
        response = await client.get("/traffic?range=24h&source=backend")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["state"] == "unavailable"
        assert response.json()["totals"] is None
        assert response.json()["coverage"]["last_observed_at"] is None


@pytest.mark.parametrize("country", ["", "KR"])
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("source", ["backend", "frontend"])
async def test_snapshot_http_exposes_configured_or_null_site_country(settings, monkeypatch, country, enabled, source):
    settings.traffic_analytics.site_country = country
    settings.traffic_analytics.enabled = enabled
    monkeypatch.setattr(service, "_get_redis", AsyncMock(side_effect=ConnectionError("unavailable")))
    app = FastAPI()
    app.include_router(api.admin_router, prefix="/traffic")
    app.dependency_overrides[get_token_info] = lambda: {"is_system_admin": True}
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/traffic?range=24h&source={source}")
    assert response.status_code == 200
    assert response.json()["coverage"]["site_country"] == (country or None)
    assert response.json()["networks"] == []


@pytest.mark.parametrize(
    "peer,verified,chain,expected,reason",
    [
        ("8.8.8.8", True, "172.30.0.12", "external", "classified"),
        ("172.30.0.11", True, "8.8.8.8, 172.30.0.12", "external", "classified"),
        ("172.30.0.11", True, "8.8.8.8, 192.168.8.1", "unknown", "non_global_noncluster"),
        ("172.30.0.11", True, "172.30.9.4", "internal", "classified"),
        ("172.30.0.11", True, "bad, 8.8.8.8", "unknown", "forwarded_invalid"),
        ("172.30.0.11", True, None, "unknown", "forwarded_missing"),
        ("172.30.0.11", True, "172.30.0.12", "unknown", "forwarded_all_trusted"),
        ("8.8.8.8", False, "8.8.4.4", "unknown", "peer_unverified"),
        (None, True, None, "unknown", "address_unavailable"),
        ("garbage", True, None, "unknown", "invalid_address"),
        ("2001:4860:4860::8888", True, None, "external", "classified"),
        ("fd00:1234::5", True, None, "internal", "classified"),
        ("fd00:9999::5", True, None, "unknown", "non_global_noncluster"),
        ("::ffff:172.30.5.1", True, None, "internal", "classified"),
    ],
)
def test_analytics_proxy_chain_and_origin_policy(peer, verified, chain, expected, reason):
    from app.services.traffic_address import resolve_address

    result = resolve_address(
        peer, verified, chain, ["172.30.0.11/32", "172.30.0.12/32"], ["172.30.0.0/16", "fd00:1234::/48"]
    )
    assert result.origin == expected and result.reason == reason


async def test_original_peer_capture_preserves_auth_client_and_https_and_combines_headers(settings, monkeypatch):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from app.middleware.traffic_address import OriginalPeerMiddleware

    settings.traffic_analytics.backend_trusted_proxy_cidrs = ["172.30.0.11/32", "172.30.0.12/32"]
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_event", record)
    seen = []

    async def app(scope, receive, send):
        seen.append((scope["client"], scope["scheme"]))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    scope = asgi_scope(
        headers=[
            (b"x-forwarded-for", b"8.8.8.8"),
            (b"x-forwarded-for", b"172.30.0.12"),
            (b"x-forwarded-proto", b"https"),
        ]
    )
    scope["client"] = ("172.30.0.11", 43210)
    wrapped = OriginalPeerMiddleware(
        ProxyHeadersMiddleware(middleware.TrafficAnalyticsMiddleware(app), trusted_hosts="172.30.0.11,172.30.0.12")
    )
    await wrapped(scope, AsyncMock(), AsyncMock())
    # Uvicorn sees its exact original configuration (including duplicate-header semantics).
    assert seen == [(("172.30.0.12", 0), "https")]
    observed = record.call_args.args[0]
    assert observed.peer_ip == "172.30.0.11" and observed.peer_verified
    assert observed.forwarded_for == "8.8.8.8,172.30.0.12"
    assert scope["client"] == ("172.30.0.11", 43210)  # no caller mutation


async def test_backend_without_original_peer_does_not_trust_rewritten_client(settings, monkeypatch):
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(middleware, "record_event", record)

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})

    await middleware.TrafficAnalyticsMiddleware(app)(asgi_scope(), AsyncMock(), AsyncMock())
    assert record.call_args.args[0].peer_verified is False


async def test_old_frontend_writer_is_explicit_legacy_boundary(settings, monkeypatch):
    from app.models.traffic_analytics import LegacyTrafficEvent

    app = FastAPI()
    app.include_router(api.ingest_router, prefix="/ingest")
    record = AsyncMock(return_value=True)
    monkeypatch.setattr(api, "record_event", record)
    data = event().model_dump(mode="json")
    for key in ("schema_version", "peer_ip", "peer_verified", "forwarded_for"):
        data.pop(key)
    data["client_ip"] = "8.8.8.8"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/ingest/events", headers={"Authorization": "Bearer " + "f" * 32}, json=data)
    assert response.status_code == 200
    assert isinstance(record.call_args.args[0], LegacyTrafficEvent)


@pytest.mark.parametrize(
    "chain",
    [
        "8.8.8.8:443",
        "[2001:4860::1]",
        "8.8.8.8,",
        ",8.8.8.8",
        "unknown",
        "8.8.8.8," * 16 + "8.8.8.8",
        "1" * 1025,
        "fe80::1%eth0",
    ],
)
def test_trusted_proxy_rejects_entire_malformed_or_over_limit_chain(chain):
    from app.services.traffic_address import resolve_address

    result = resolve_address("172.30.0.11", True, chain, ["172.30.0.11/32"], ["172.30.0.0/16"])
    assert result.address is None and result.origin == "unknown" and result.reason == "forwarded_invalid"


async def test_sources_use_independent_exact_proxy_policies(settings, monkeypatch):
    settings.traffic_analytics.backend_trusted_proxy_cidrs = ["172.30.0.11/32"]
    settings.traffic_analytics.cluster_cidrs = ["172.30.0.0/16"]
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    value = event(peer_ip="172.30.0.11", peer_verified=True, forwarded_for="8.8.8.8")
    assert await service.record_event(value, "backend")
    assert redis.eval.call_args.args[-2:] == ("external", "")
    assert await service.record_event(value, "frontend")
    assert redis.eval.call_args.args[-2:] == ("internal", "n:resolved_client:private:172.30.0.0/16")
    # The same UUID belongs to independent source dedupe namespaces.
    assert ":frontend:dedupe:" in repr(redis.eval.call_args.args)


async def test_backend_proxy_trust_ignores_headers_unless_peer_trusted(settings, monkeypatch):
    from starlette.requests import Request

    from app import rate_limit

    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    scope = asgi_scope(headers=[(b"x-forwarded-for", b"9.9.9.9"), (b"cf-ipcountry", b"KR")])
    assert rate_limit._get_real_ip(Request(scope)) == "8.8.8.8"
    settings.trusted_proxies = "8.8.8.0/24"
    assert rate_limit._get_real_ip(Request(scope)) == "9.9.9.9"


@pytest.mark.parametrize(
    "address,expected",
    [
        ("172.30.1.7", ("172.30.0.0/16", "private")),
        ("172.31.255.254", ("172.31.0.0/16", "private")),
        ("10.8.9.12", ("10.8.0.0/16", "private")),
        ("::ffff:10.8.9.12", ("10.8.0.0/16", "private")),
        ("192.168.12.34", ("192.168.0.0/16", "private")),
        ("100.100.12.34", ("100.64.0.0/10", "shared")),
        ("127.50.12.34", ("127.0.0.0/8", "loopback")),
        ("169.254.12.34", ("169.254.0.0/16", "link_local")),
        ("192.0.2.123", ("192.0.2.0/24", "documentation")),
        ("198.51.100.123", ("198.51.100.0/24", "documentation")),
        ("203.0.113.123", ("203.0.113.0/24", "documentation")),
        ("198.19.12.34", ("198.18.0.0/15", "benchmark")),
        ("239.12.34.56", ("224.0.0.0/4", "multicast")),
        ("250.12.34.56", ("240.0.0.0/4", "reserved")),
        ("0.12.34.56", ("0.0.0.0/8", "unspecified")),
        ("fd12:3456:789a::12", ("fc00::/7", "private")),
        ("fc98:7654:3210::34", ("fc00::/7", "private")),
        ("fe80:1234::12", ("fe80::/10", "link_local")),
        ("2001:db8:1234::12", ("2001:db8::/32", "documentation")),
        ("2001:2::1234", ("2001:2::/48", "benchmark")),
        ("ff02::1234", ("ff00::/8", "multicast")),
        ("100::1234", ("100::/64", "reserved")),
        ("::2", None),
        ("::1", ("::1/128", "loopback")),
        ("::", ("::/128", "unspecified")),
        ("8.8.8.8", None),
        ("2001:4860:4860::8888", None),
        (None, None),
        ("garbage", None),
        ("fe80::12%eth0", None),
    ],
)
def test_nonpublic_network_uses_only_fixed_standard_ranges(address, expected):
    from app.services.traffic_address import nonpublic_network

    assert nonpublic_network(address) == expected


def test_private_network_cardinality_does_not_follow_hosts_or_ipv6_site_prefixes():
    from app.services.traffic_address import nonpublic_network

    hosts = [f"10.{site}.{host}.123" for site in range(256) for host in (0, 77, 255)]
    hosts += [f"172.{site}.{host}.123" for site in range(16, 32) for host in (0, 77, 255)]
    hosts += [f"192.168.{host}.123" for host in (0, 77, 255)]
    assert len({nonpublic_network(address) for address in hosts}) == 273
    assert {nonpublic_network(f"fd12:{site:x}:abcd::1234") for site in range(1024)} == {("fc00::/7", "private")}


@pytest.mark.parametrize(
    "peer,verified,chain,expected_origin,expected_dimension,expected_reason",
    [
        ("172.30.5.7", True, None, "internal", "n:resolved_client:private:172.30.0.0/16", "non_global"),
        ("172.31.5.7", True, None, "unknown", "n:resolved_client:private:172.31.0.0/16", "non_global"),
        ("10.8.5.7", True, "172.30.8.8", "unknown", "n:resolved_client:private:10.8.0.0/16", "non_global"),
        ("8.8.8.8", True, "10.8.5.7", "external", "", "database_unconfigured"),
        ("172.30.0.11", True, "10.8.5.7", "unknown", "n:resolved_client:private:10.8.0.0/16", "non_global"),
        ("172.30.0.11", True, None, "unknown", "n:socket_peer:private:172.30.0.0/16", "forwarded_missing"),
        ("172.30.0.11", True, "10.8.5.7, bad", "unknown", "n:socket_peer:private:172.30.0.0/16", "forwarded_invalid"),
        ("172.30.0.11", True, "172.30.0.11", "unknown", "n:socket_peer:private:172.30.0.0/16", "forwarded_all_trusted"),
        ("172.30.0.11", False, "10.8.5.7", "unknown", "", "peer_unverified"),
        ("invalid", True, "10.8.5.7", "unknown", "", "invalid_address"),
        (None, True, "10.8.5.7", "unknown", "", "address_unavailable"),
        ("239.1.2.3", True, None, "unknown", "n:resolved_client:multicast:224.0.0.0/4", "non_global"),
    ],
)
async def test_network_writer_keeps_address_and_origin_authority(
    settings, monkeypatch, peer, verified, chain, expected_origin, expected_dimension, expected_reason
):
    settings.traffic_analytics.backend_trusted_proxy_cidrs = ["172.30.0.11/32"]
    settings.traffic_analytics.cluster_cidrs = ["172.30.0.0/16"]
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(peer_ip=peer, peer_verified=verified, forwarded_for=chain), "backend")
    args = redis.eval.call_args.args
    measures = json.loads(args[args[1] + 6])
    assert args[-2:] == (expected_origin, expected_dimension)
    assert args[args[1] + 4] == "XX"
    assert measures["unlocated"] == 1 and measures["geo_reason_" + expected_reason] == 1
    if peer and peer != "invalid":
        assert peer not in repr(args)
    if chain:
        assert chain not in repr(args)


async def test_global_country_lookup_miss_does_not_create_network(settings, monkeypatch):
    geo = SimpleNamespace(lookup=lambda address: ("XX", "range_missing"))
    monkeypatch.setattr(service, "country_lookup", lambda filename: geo)
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(peer_ip="8.8.8.8", peer_verified=True), "backend")
    assert redis.eval.call_args.args[-2:] == ("external", "")


async def test_snapshot_http_networks_are_full_metrics_with_independent_provenance(settings, monkeypatch):
    now = time.time()
    hour = int(now) // 3600
    monkeypatch.setattr(service.time, "time", lambda: now)
    measures = {key: 0 for key in service.COUNTERS}
    measures.update(requests=2, errors=1, success=1, status_2xx=1, status_5xx=1, unlocated=2, identity_known=1)
    dimensions = (
        "t",
        "c:XX",
        "r:/dashboard",
        "o:unknown:t",
        "o:unknown:c:XX",
        "o:unknown:r:/dashboard",
        "n:resolved_client:private:10.8.0.0/16",
        "o:unknown:n:resolved_client:private:10.8.0.0/16",
    )
    raw = {dimension + "|" + key: value for dimension in dimensions for key, value in measures.items()}
    rows = [value for _ in range(23) for value in ({}, {}, 0)]
    rows.extend(({}, raw, 1, {"first": hour * 3600, "last": now}, 1))
    pipe = SimpleNamespace(hgetall=lambda *args: None, pfcount=lambda *args: None, execute=AsyncMock(return_value=rows))
    redis = SimpleNamespace(pipeline=lambda **kwargs: pipe)
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    app = FastAPI()
    app.include_router(api.admin_router, prefix="/traffic")
    app.dependency_overrides[get_token_info] = lambda: {"is_system_admin": True}
    app.dependency_overrides[require_admin] = synthetic_verified_admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/traffic?origin=unknown&source=backend&range=24h")
    assert response.status_code == 200
    data = response.json()
    row = data["networks"][0]
    assert row["network"] == "10.8.0.0/16" and row["kind"] == "private"
    assert row["basis"] == "resolved_client"
    assert row["requests"] == 2 and row["errors"] == 1
    assert row["unlocated"] == 2 and row["unique_visitors"] is None
    assert row["request_bytes"] is None and row["response_bytes"] is None
    assert set(row) == set(data["totals"]) | {"network", "kind", "basis"}
    assert data["totals"]["requests"] == data["countries"][0]["requests"] == 2


@pytest.mark.parametrize("chain", [None, "bad, 10.8.4.5", "8.8.8.8"])
async def test_failed_global_proxy_peer_does_not_become_nonpublic_network(settings, monkeypatch, chain):
    settings.traffic_analytics.backend_trusted_proxy_cidrs = ["8.8.8.8/32"]
    redis = SimpleNamespace(eval=AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_get_redis", AsyncMock(return_value=redis))
    assert await service.record_event(event(peer_ip="8.8.8.8", peer_verified=True, forwarded_for=chain), "backend")
    assert redis.eval.call_args.args[-2:] == ("unknown", "")
