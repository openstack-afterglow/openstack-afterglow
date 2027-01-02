from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from keystoneauth1.exceptions.catalog import EndpointNotFound
from pydantic import ValidationError
from requests.structures import CaseInsensitiveDict

from app.services.mcp_control_plane import tools_object_storage as tools
from app.services.mcp_control_plane.registry_types import ConsumerCloudContext

PROJECT = "project-a"
ETAG = "a" * 32
ENTRIES = {entry.name.removeprefix("afterglow_object_storage_"): entry for entry in tools.ENTRIES}


def args(tool, **kwargs):
    return ENTRIES[tool].arguments.model_validate(kwargs)


@dataclass
class Reply:
    status_code: int
    headers: CaseInsensitiveDict = field(default_factory=CaseInsensitiveDict)
    body: list | None = None
    chunks: tuple[bytes, ...] = ()
    closed: bool = False
    chunks_read: int = 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.closed = True

    def json(self):
        assert self.status_code == 200
        return self.body

    def iter_content(self, *, chunk_size):
        assert chunk_size == 8192
        for chunk in self.chunks:
            self.chunks_read += 1
            yield chunk


class Swift:
    def __init__(self):
        self.endpoint = f"https://swift.example/swift/v1/AUTH_{PROJECT}"
        self.replies: dict[tuple[str, str], Reply | Callable] = {}
        self.calls = []

    def get_endpoint(self):
        if isinstance(self.endpoint, Exception):
            raise self.endpoint
        return self.endpoint

    def _request(self, method, path, **kwargs):
        assert kwargs.pop("redirect") is False
        assert kwargs.pop("allow_reauth") is False
        assert kwargs.pop("raise_exc") is False
        assert kwargs.pop("connect_retries") == kwargs.pop("status_code_retries") == 0
        assert kwargs.pop("log") is False
        self.calls.append((method, path, kwargs))
        reply = self.replies[method, path]
        return reply(**kwargs) if callable(reply) else reply

    def head(self, path, **kwargs):
        return self._request("head", path, **kwargs)

    def get(self, path, **kwargs):
        return self._request("get", path, **kwargs)

    def put(self, path, **kwargs):
        return self._request("put", path, **kwargs)

    def delete(self, path, **kwargs):
        return self._request("delete", path, **kwargs)


@pytest.fixture
def cloud(monkeypatch):
    proxy = Swift()
    conn = SimpleNamespace(_afterglow_authenticated_project_id=PROJECT, object_store=proxy)
    context = ConsumerCloudContext(SimpleNamespace(project_id=PROJECT))
    monkeypatch.setattr(tools.swift, "_get_swift_endpoint", lambda _: None)

    @asynccontextmanager
    async def connection(self):
        assert self is context
        yield conn

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    return context, conn, proxy


def container_reply(*, count=0, size=0, **headers):
    return Reply(
        204,
        CaseInsensitiveDict(
            {
                "X-Container-Object-Count": str(count),
                "X-Container-Bytes-Used": str(size),
                **headers,
            }
        ),
    )


def object_reply(*, size=5, content_type="text/plain", etag=ETAG, **headers):
    return Reply(
        200,
        CaseInsensitiveDict(
            {
                "Content-Length": str(size),
                "Content-Type": content_type,
                "ETag": etag,
                **headers,
            }
        ),
    )


def object_args(tool, **kwargs):
    if tool == "object_create":
        kwargs.setdefault("content", "hello")
        kwargs.setdefault("content_type", "text/plain")
    return args(tool, container_name="bucket", object_name="folder/note", **kwargs)


def test_registry_contract():
    assert set(ENTRIES) == {
        "container_list",
        "container_get",
        "container_create",
        "container_delete",
        "object_list",
        "object_get",
        "object_create",
        "object_delete",
    }
    for name, entry in ENTRIES.items():
        suffix = name.split("_")[-1]
        write = suffix in {"create", "delete"}
        assert entry.name == f"afterglow_object_storage_{name}"
        assert entry.service_flag == "service_swift_enabled"
        assert entry.minimum_scope == ("mcp:write" if write else "mcp:read")
        assert entry.effect == ("external_mutation" if write else "read")
        assert entry.operation == {"create": "create", "delete": "update"}.get(suffix, "read")
        assert entry.destructive is (suffix == "delete")
        assert (entry.preview_builder is not None) is write
        assert entry.output.model_json_schema()["additionalProperties"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ENTRIES)
@pytest.mark.parametrize("foreign", ["credential", "catalog"])
async def test_every_tool_rejects_foreign_accounts_before_requests(cloud, tool, foreign):
    context, conn, proxy = cloud
    if foreign == "credential":
        conn._afterglow_authenticated_project_id = "foreign"
    else:
        proxy.endpoint = "https://swift.example/swift/v1/AUTH_foreign"
    values = {} if tool == "container_list" else {"container_name": "bucket"}
    if tool.startswith("object_") and tool != "object_list":
        values["object_name"] = "note"
    if tool == "object_create":
        values.update(content="hello", content_type="text/plain")
    arguments = args(tool, **values)
    entry = ENTRIES[tool]
    with pytest.raises(ValueError, match="^Swift is unavailable for this project$"):
        await entry.handler(context, arguments)
    if entry.preview_builder:
        with pytest.raises(ValueError, match="^Swift is unavailable for this project$"):
            await entry.preview_builder(context, arguments)
    assert proxy.calls == []


@pytest.mark.asyncio
async def test_missing_catalog_is_opaque(cloud):
    context, _, proxy = cloud
    proxy.endpoint = EndpointNotFound("secret provider URL")
    with pytest.raises(ValueError, match="^Swift is unavailable for this project$"):
        await ENTRIES["container_list"].handler(context, args("container_list"))


@pytest.mark.asyncio
async def test_verified_config_override_is_used_on_actual_proxy(cloud, monkeypatch):
    context, _, proxy = cloud
    proxy.endpoint = EndpointNotFound("catalog absent")
    monkeypatch.setattr(
        tools.swift, "_get_swift_endpoint", lambda _: "https://swift.example/encoded%20prefix/v1/AUTH_%(project_id)s"
    )
    proxy.replies["get", "/"] = Reply(204)
    result = await ENTRIES["container_list"].handler(context, args("container_list"))
    assert result.containers == []
    assert proxy.endpoint_override % {} == f"https://swift.example/encoded%20prefix/v1/AUTH_{PROJECT}"


@pytest.mark.asyncio
async def test_malformed_native_listing_does_not_echo_provider_fields(cloud):
    context, _, proxy = cloud
    proxy.replies["get", "/"] = Reply(200, body=[{"name": "secret/invalid", "count": 0, "bytes": 0}])
    with pytest.raises(ValueError, match="^Swift response metadata is malformed$"):
        await ENTRIES["container_list"].handler(context, args("container_list"))


@pytest.mark.asyncio
async def test_container_list_bounds_results_and_projects_only_safe_values(cloud):
    context, _, proxy = cloud
    proxy.replies["get", "/"] = Reply(
        200,
        body=[{"name": f"bucket-{i:03d}", "count": 2, "bytes": 3, "meta-temp-url-key": "secret"} for i in range(101)],
    )
    outcome = await ENTRIES["container_list"].handler(context, args("container_list", limit=100, marker="a"))
    assert len(outcome.containers) == 100
    assert outcome.containers[0].model_dump() == {"name": "bucket-000", "object_count": 2, "bytes_used": 3}
    assert outcome.next_marker == "bucket-099"
    assert proxy.calls == [("get", "/", {"params": {"format": "json", "limit": 100, "marker": "a"}})]


@pytest.mark.asyncio
async def test_container_detail_returns_public_flag_not_acl_or_keys(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply(
        count=2,
        size=24,
        **{
            "X-Container-Read": "opaque-principal, .r:*, .rlistings",
            "X-Container-Write": "opaque-principal",
            "X-Container-Meta-Temp-URL-Key": "secret",
        },
    )
    result = await ENTRIES["container_get"].handler(context, args("container_get", container_name="bucket"))
    assert result.model_dump() == {"name": "bucket", "object_count": 2, "bytes_used": 24, "is_public": True}


@pytest.mark.asyncio
async def test_container_create_is_private_and_checks_again_at_dispatch(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = Reply(404)
    proxy.replies["put", "/bucket"] = Reply(201)
    entry = ENTRIES["container_create"]
    arguments = args("container_create", container_name="bucket")
    first = await entry.preview_builder(context, arguments)
    assert first == await entry.preview_builder(context, arguments)
    assert first.resource_identity == "swift-container:bucket" and not first.destructive
    proxy.replies["head", "/bucket"] = container_reply(**{"X-Container-Read": ".r:*"})
    with pytest.raises(ValueError, match="already exists"):
        await entry.handler(context, arguments)
    assert all(method != "put" for method, *_ in proxy.calls)
    proxy.replies["head", "/bucket"] = Reply(404)
    result = await entry.handler(context, arguments)
    assert result.is_public is False
    assert proxy.calls[-1] == ("put", "/bucket", {"headers": {"Content-Length": "0"}})


@pytest.mark.asyncio
async def test_container_delete_checks_count_and_listing_again_at_dispatch(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["get", "/bucket"] = Reply(200, body=[])
    proxy.replies["delete", "/bucket"] = Reply(204)
    entry = ENTRIES["container_delete"]
    arguments = args("container_delete", container_name="bucket")
    first = await entry.preview_builder(context, arguments)
    assert first == await entry.preview_builder(context, arguments)
    assert first.destructive
    proxy.replies["head", "/bucket"] = container_reply(count=1)
    with pytest.raises(ValueError, match="not empty"):
        await entry.handler(context, arguments)
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["get", "/bucket"] = Reply(200, body=[{"name": "late"}])
    with pytest.raises(ValueError, match="not empty"):
        await entry.handler(context, arguments)
    assert all(method != "delete" for method, *_ in proxy.calls)
    proxy.replies["get", "/bucket"] = Reply(204)
    assert (await entry.handler(context, arguments)).model_dump() == {"container_name": "bucket", "deleted": True}
    assert proxy.calls[-3:] == [
        ("head", "/bucket", {}),
        ("get", "/bucket", {"params": {"format": "json", "limit": 1}}),
        ("delete", "/bucket", {}),
    ]


@pytest.mark.asyncio
async def test_object_list_uses_prefix_marker_and_bounds_results(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["get", "/bucket"] = Reply(
        200,
        body=[
            {
                "name": f"folder/{index:03d}",
                "bytes": 3,
                "content_type": "text/plain; private=secret",
                "hash": ETAG,
                "temp_url": "secret",
            }
            for index in range(101)
        ],
    )
    result = await ENTRIES["object_list"].handler(
        context, args("object_list", container_name="bucket", prefix="folder/", marker="folder/000", limit=100)
    )
    assert len(result.objects) == 100 and result.next_marker == "folder/099"
    assert result.objects[0].model_dump() == {
        "name": "folder/000",
        "bytes": 3,
        "content_type": "text/plain",
        "etag": ETAG,
    }
    assert proxy.calls == [
        ("head", "/bucket", {}),
        ("get", "/bucket", {"params": {"format": "json", "limit": 100, "prefix": "folder/", "marker": "folder/000"}}),
    ]


@pytest.mark.asyncio
async def test_object_list_respects_json_budget_and_preserves_resume_marker(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["get", "/bucket"] = Reply(
        200,
        body=[
            {"name": f"{index:03d}" + '"' * 1021, "bytes": 3, "content_type": "text/plain", "hash": ETAG}
            for index in range(100)
        ],
    )
    entry = ENTRIES["object_list"]
    result = await entry.handler(context, args("object_list", container_name="bucket", limit=100))
    assert 50 < len(result.objects) < 100
    assert result.next_marker == result.objects[-1].name
    assert len(result.model_dump_json().encode()) <= entry.result_max_bytes


@pytest.mark.asyncio
async def test_object_detail_streams_utf8_and_returns_safe_metadata(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["head", "/bucket/folder/note"] = object_reply(
        size=3,
        content_type="text/plain; charset=utf-8",
        **{
            "X-Object-Meta-Secret": "secret",
            "Content-Disposition": "secret",
        },
    )
    reply = object_reply(size=3)
    reply.chunks = (b"\xed\x95", b"\x9c")
    proxy.replies["get", "/bucket/folder/note"] = reply
    result = await ENTRIES["object_get"].handler(context, object_args("object_get"))
    assert result.model_dump() == {
        "container_name": "bucket",
        "name": "folder/note",
        "etag": ETAG,
        "bytes": 3,
        "content_type": "text/plain",
        "content": "한",
        "content_omitted_reason": None,
    }
    assert proxy.calls[-1] == (
        "get",
        "/bucket/folder/note",
        {
            "stream": True,
            "params": {"symlink": "get"},
            "headers": {"If-Match": f'"{ETAG}"', "Accept-Encoding": "identity"},
        },
    )
    assert reply.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("binary", "unsupported_content_type"),
        ("large", "too_large"),
        ("symlink", "indirect_object"),
        ("growing", "too_large"),
        ("utf8", "not_utf8"),
        ("changed", "object_changed"),
        ("encoded", "encoded_content"),
    ],
)
async def test_object_metadata_stays_available_when_content_is_omitted(cloud, case, reason):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    head = object_reply(size=1)
    body = object_reply(size=1)
    body.chunks = (b"\xff",)
    if case == "binary":
        head.headers["Content-Type"] = "application/octet-stream"
    elif case == "large":
        head.headers["Content-Length"] = str(64 * 1024 + 1)
    elif case == "symlink":
        head.headers["X-Symlink-Target"] = "another-container/other-object"
    elif case == "growing":
        body.chunks = (b"a" * 8192,) * 10
    elif case == "changed":
        body.headers["ETag"] = "b" * 32
    elif case == "encoded":
        body.headers["Content-Encoding"] = "gzip"
    proxy.replies["head", "/bucket/folder/note"] = head
    proxy.replies["get", "/bucket/folder/note"] = body
    result = await ENTRIES["object_get"].handler(context, object_args("object_get"))
    assert result.name == "folder/note" and result.content is None and result.content_omitted_reason == reason
    if case in {"binary", "large", "symlink"}:
        assert all(method != "get" for method, *_ in proxy.calls)
    elif case == "growing":
        assert body.closed and body.chunks_read == 9
    elif case in {"changed", "encoded"}:
        assert body.closed and body.chunks_read == 0


@pytest.mark.asyncio
async def test_object_get_max_escaped_json_still_fits_result_budget(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    proxy.replies["head", "/bucket/folder/note"] = object_reply(size=64 * 1024)
    body = object_reply(size=64 * 1024)
    body.chunks = (bytes(8192),) * 8
    proxy.replies["get", "/bucket/folder/note"] = body
    entry = ENTRIES["object_get"]
    result = await entry.handler(context, object_args("object_get"))
    assert result.content == "\x00" * (64 * 1024)
    assert len(json.dumps(result.model_dump(), ensure_ascii=False).encode()) <= entry.result_max_bytes


@pytest.mark.asyncio
async def test_object_create_fingerprints_payload_and_uses_conditional_put(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    path = "/bucket/folder/note"
    proxy.replies["head", path] = Reply(404)
    entry = ENTRIES["object_create"]
    arguments = object_args("object_create", content="한글 body")
    first = await entry.preview_builder(context, arguments)
    assert first == await entry.preview_builder(context, arguments)
    assert first.fingerprint != (await entry.preview_builder(context, object_args("object_create"))).fingerprint
    assert not first.destructive and "한글 body" not in first.model_dump_json()
    proxy.replies["head", path] = object_reply()
    with pytest.raises(ValueError, match="already exists"):
        await entry.handler(context, arguments)
    assert all(method != "put" for method, *_ in proxy.calls)
    proxy.replies["head", path] = Reply(404)

    def raced_put(*, data, headers):
        assert data == "한글 body".encode()
        assert headers == {"If-None-Match": "*", "Content-Type": "text/plain", "Content-Length": str(len(data))}
        return Reply(412)

    proxy.replies["put", path] = raced_put
    with pytest.raises(ValueError, match="already exists"):
        await entry.handler(context, arguments)
    proxy.replies["put", path] = Reply(201, CaseInsensitiveDict({"ETag": ETAG, "X-Object-Meta-Key": "secret"}))
    result = await entry.handler(context, arguments)
    assert result.model_dump() == {
        "container_name": "bucket",
        "name": "folder/note",
        "bytes": len("한글 body".encode()),
        "content_type": "text/plain",
        "etag": ETAG,
    }


@pytest.mark.asyncio
async def test_object_delete_pins_preview_to_state_and_does_not_delete_segments(cloud):
    context, _, proxy = cloud
    proxy.replies["head", "/bucket"] = container_reply()
    path = "/bucket/folder/note"
    proxy.replies["head", path] = object_reply(**{"X-Static-Large-Object": "true"})
    proxy.replies["delete", path] = Reply(204)
    entry = ENTRIES["object_delete"]
    arguments = object_args("object_delete")
    first = await entry.preview_builder(context, arguments)
    assert first == await entry.preview_builder(context, arguments) and first.destructive
    proxy.replies["head", path].headers["ETag"] = "b" * 32
    assert first.fingerprint != (await entry.preview_builder(context, arguments)).fingerprint
    result = await entry.handler(context, arguments)
    assert result.model_dump() == {"container_name": "bucket", "object_name": "folder/note", "deleted": True}
    assert proxy.calls[-3:] == [
        ("head", "/bucket", {}),
        ("head", path, {"params": {"symlink": "get"}}),
        ("delete", path, {}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["container_delete", "object_create", "object_delete"])
async def test_writes_fail_closed_for_shared_or_foreign_container(cloud, tool):
    context, _, proxy = cloud
    entry = ENTRIES[tool]
    arguments = args(tool, container_name="bucket") if tool == "container_delete" else object_args(tool)
    for headers, error in [
        ({"X-Container-Read": ".r:*"}, "private container"),
        ({"X-Container-Write": "another:project"}, "private container"),
        ({"X-Container-Meta-Owner-Project-Id": "foreign"}, "container is unavailable"),
    ]:
        proxy.replies["head", "/bucket"] = container_reply(**headers)
        for operation in [entry.preview_builder, entry.handler]:
            with pytest.raises(ValueError, match=error):
                await operation(context, arguments)
    assert all(method == "head" for method, *_ in proxy.calls)


@pytest.mark.parametrize("name", ["", ".", "..", "/leading", "bucket/slash", "bucket\\slash", "x\x00", "a" * 257])
def test_invalid_container_names(name):
    with pytest.raises(ValidationError):
        args("container_create", container_name=name)


@pytest.mark.parametrize("name", ["", "/leading", "one/../two", "one/./two", "foo\\bar", "x\x7f", "한" * 342])
def test_invalid_object_names(name):
    with pytest.raises(ValidationError):
        args("object_get", container_name="bucket", object_name=name)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"content": "한" * (256 * 1024 // 3 + 1)},
        {"content": "\ud800"},
        {"content_type": "application/octet-stream"},
        {"headers": {"If-None-Match": "other"}},
    ],
)
def test_object_create_rejects_oversize_non_utf8_non_text_and_raw_headers(kwargs):
    values = {"content": "", "content_type": "text/plain", **kwargs}
    with pytest.raises(ValidationError):
        object_args("object_create", **values)


@pytest.mark.parametrize("limit", [0, 101, "10", True])
def test_list_limit_is_bounded_and_strict(limit):
    with pytest.raises(ValidationError):
        args("object_list", container_name="bucket", limit=limit)


def test_create_accepts_exact_utf8_byte_limit():
    content = "é" * (256 * 1024 // 2)
    assert object_args("object_create", content=content).content == content
