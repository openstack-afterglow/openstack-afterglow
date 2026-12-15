from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID

import pytest
from keystoneauth1 import exceptions as keystone_errors
from openstack import exceptions as sdk_errors
from pydantic import ValidationError

from app.services.mcp_control_plane.registry_types import ConsumerCloudContext
from app.services.mcp_control_plane.tools_dns import ENTRIES

_PROJECT = "project-owner"
_ZONE_ID = "c171e8a5-37e4-443e-9cf0-754506f61600"
_RECORD_ID = "d5e9534c-7ec2-4b2f-9fc5-d79dceab7d57"
_ZONE_PATH = f"/zones/{_ZONE_ID}"
_RECORDSETS_PATH = f"{_ZONE_PATH}/recordsets"
_RECORD_PATH = f"{_RECORDSETS_PATH}/{_RECORD_ID}"
_ZONE_ARGS = {"zone_id": _ZONE_ID}
_RECORD_ARGS = {**_ZONE_ARGS, "recordset_id": _RECORD_ID}
_NEW_ZONE = {"name": "example.test.", "email": "dns@example.test", "ttl": 300}
_NEW_RECORD = {**_ZONE_ARGS, "name": "www.example.test.", "type": "A", "records": ["192.0.2.1"]}
_PATCH = {**_RECORD_ARGS, "ttl": 400}
_TOOLS = {entry.name.removeprefix("afterglow_dns_"): entry for entry in ENTRIES}


class FakeDns:
    def __init__(self):
        self.zone = {
            "id": _ZONE_ID,
            "name": "example.test.",
            "project_id": _PROJECT,
            "shared": False,
            "status": "ACTIVE",
            "ttl": 300,
            "type": "PRIMARY",
            "version": 1,
            "email": "do-not-copy@example.test",
            "attributes": {"secret": "do-not-copy"},
            "links": {"self": "https://do-not-copy.example.test"},
        }
        self.record = {
            "id": _RECORD_ID,
            "zone_id": _ZONE_ID,
            "project_id": _PROJECT,
            "name": "www.example.test.",
            "type": "A",
            "status": "ACTIVE",
            "ttl": 300,
            "records": ["192.0.2.1"],
            "version": 1,
            "description": "Customer DNS recordset",
            "links": {"self": "https://do-not-copy.example.test"},
            "private_key": "do-not-copy",
        }
        self.zones = [self.zone]
        self.records = [self.record]
        self.calls = []
        self.error = None
        self.create_owner = _PROJECT

    def get_endpoint(self):
        if self.error:
            raise self.error
        return "https://designate.example.test/v2"

    def request(self, path, method, **options):
        if self.error:
            raise self.error
        self.calls.append((method, path, options))
        assert options["connect_retries"] == options["status_code_retries"] == 0
        assert options["skip_cache"] is True
        assert options["allow_reauth"] is options["redirect"] is options["raise_exc"] is False
        match method, path:
            case "GET", "/zones":
                status, result = 200, {"zones": self.zones, "links": {"next": "https://ignored.example.test"}}
            case "GET", p if p == _ZONE_PATH:
                status, result = 200, self.zone
            case "POST", "/zones":
                status, result = (
                    202,
                    {**self.zone, **options["json"], "status": "PENDING", "project_id": self.create_owner},
                )
            case "DELETE", p if p in {_ZONE_PATH, _RECORD_PATH}:
                status, result = 202, {"token": "do-not-copy"}
            case "GET", p if p == _RECORDSETS_PATH:
                status, result = 200, {"recordsets": self.records, "links": {"next": "https://ignored.example.test"}}
            case "GET", p if p == _RECORD_PATH:
                status, result = 200, self.record
            case "POST", p if p == _RECORDSETS_PATH:
                status, result = 201, {**self.record, **options["json"], "project_id": self.create_owner}
            case "PUT", p if p == _RECORD_PATH:
                status, result = 200, {**self.record, **options["json"]}
            case _:
                pytest.fail(f"Unexpected DNS request: {method} {path}")
        return SimpleNamespace(status_code=status, json=lambda: result)


@pytest.fixture
def cloud(monkeypatch):
    dns = FakeDns()

    @asynccontextmanager
    async def connection(self):
        assert self.project_id == _PROJECT
        yield SimpleNamespace(dns=dns)

    monkeypatch.setattr(ConsumerCloudContext, "openstack_connection", connection)
    return dns, ConsumerCloudContext(SimpleNamespace(project_id=_PROJECT))


def _args(tool, values):
    return _TOOLS[tool].arguments.model_validate(values)


async def _call(cloud, tool, values, *, preview=False):
    _, context = cloud
    entry = _TOOLS[tool]
    method = entry.preview_builder if preview else entry.handler
    assert method is not None
    return await method(context, _args(tool, values))


def _assert_no_write(dns):
    assert all(method == "GET" for method, _, _ in dns.calls)


def test_entry_contract():
    operations = {
        "zone_list": "read",
        "zone_get": "read",
        "zone_create": "create",
        "zone_delete": "update",
        "recordset_list": "read",
        "recordset_get": "read",
        "recordset_create": "create",
        "recordset_update": "update",
        "recordset_delete": "update",
    }
    assert len(ENTRIES) == len(operations)
    assert set(_TOOLS) == set(operations)
    for name, operation in operations.items():
        entry = _TOOLS[name]
        assert entry.name == f"afterglow_dns_{name}"
        assert "Designate" in entry.description
        assert entry.service_flag is None
        assert entry.operation == operation
        assert entry.minimum_scope == ("mcp:read" if operation == "read" else "mcp:write")
        assert entry.effect == ("read" if operation == "read" else "external_mutation")
        assert entry.destructive == name.endswith("_delete")
        assert (entry.preview_builder is None) == (operation == "read")
        assert entry.result_max_bytes == (128 if name.endswith("_list") else 16 if operation == "read" else 64) * 1024
        assert entry.timeout_seconds == (15 if operation == "read" else 30)


@pytest.mark.parametrize(
    ("tool", "values", "calls", "result_key", "resource_id"),
    [
        ("zone_list", {}, [("GET", "/zones")], "zones", _ZONE_ID),
        ("zone_get", _ZONE_ARGS, [("GET", _ZONE_PATH)], None, _ZONE_ID),
        ("zone_create", _NEW_ZONE, [("POST", "/zones")], None, _ZONE_ID),
        ("zone_delete", _ZONE_ARGS, [("GET", _ZONE_PATH), ("DELETE", _ZONE_PATH)], None, _ZONE_ID),
        ("recordset_list", _ZONE_ARGS, [("GET", _ZONE_PATH), ("GET", _RECORDSETS_PATH)], "recordsets", _RECORD_ID),
        ("recordset_get", _RECORD_ARGS, [("GET", _ZONE_PATH), ("GET", _RECORD_PATH)], None, _RECORD_ID),
        ("recordset_create", _NEW_RECORD, [("GET", _ZONE_PATH), ("POST", _RECORDSETS_PATH)], None, _RECORD_ID),
        (
            "recordset_update",
            _PATCH,
            [("GET", _ZONE_PATH), ("GET", _RECORD_PATH), ("PUT", _RECORD_PATH)],
            None,
            _RECORD_ID,
        ),
        (
            "recordset_delete",
            _RECORD_ARGS,
            [("GET", _ZONE_PATH), ("GET", _RECORD_PATH), ("DELETE", _RECORD_PATH)],
            None,
            _RECORD_ID,
        ),
    ],
)
async def test_success_returns_closed_metadata(cloud, tool, values, calls, result_key, resource_id):
    dns, _ = cloud
    output = await _call(cloud, tool, values)
    assert isinstance(output, _TOOLS[tool].output)
    assert "do-not-copy" not in output.model_dump_json()
    summary = getattr(output, result_key)[0] if result_key else output
    assert summary.id == UUID(resource_id)
    if tool.startswith("recordset_"):
        assert summary.zone_id == UUID(_ZONE_ID)
        assert summary.record_count == 1
        assert summary.records == ["192.0.2.1"]
        assert summary.description == "Customer DNS recordset"
    if tool.endswith("_delete"):
        assert summary.requested_action == "delete"
    if tool == "recordset_update":
        assert summary.ttl == 400
        assert dns.calls[-1][2]["json"] == {"ttl": 400}
    if tool == "zone_create":
        assert dns.calls[-1][2]["json"] == {**_NEW_ZONE, "type": "PRIMARY"}
    if tool == "recordset_create":
        assert dns.calls[-1][2]["json"] == {key: value for key, value in _NEW_RECORD.items() if key != "zone_id"}
    assert [(method, path) for method, path, _ in dns.calls] == calls


@pytest.mark.parametrize("zone_fields", [{"project_id": "foreign"}, {"shared": True}, {"shared": None}])
async def test_zone_list_skips_foreign_and_shared_resources(cloud, zone_fields):
    dns, _ = cloud
    dns.zones.insert(0, {**dns.zone, **zone_fields, "name": "not-visible.example.test."})
    output = await _call(cloud, "zone_list", {})
    assert [zone.name for zone in output.zones] == ["example.test."]


@pytest.mark.parametrize(
    ("tool", "values"),
    [
        ("zone_get", _ZONE_ARGS),
        ("zone_delete", _ZONE_ARGS),
        ("recordset_list", _ZONE_ARGS),
        ("recordset_get", _RECORD_ARGS),
        ("recordset_create", _NEW_RECORD),
        ("recordset_update", _PATCH),
        ("recordset_delete", _RECORD_ARGS),
    ],
)
@pytest.mark.parametrize(
    "zone_fields", [{"project_id": "foreign"}, {"shared": True}, {"shared": None}, {"id": _RECORD_ID}]
)
async def test_zone_scope_checked_before_accessing_records_or_writing(cloud, tool, values, zone_fields):
    dns, _ = cloud
    dns.zone.update(zone_fields)
    with pytest.raises(ValueError, match="zone ownership cannot be proven"):
        await _call(cloud, tool, values)
    if _TOOLS[tool].preview_builder:
        with pytest.raises(ValueError, match="zone ownership cannot be proven"):
            await _call(cloud, tool, values, preview=True)
    assert all((method, path) == ("GET", _ZONE_PATH) for method, path, _ in dns.calls)


@pytest.mark.parametrize(
    ("tool", "values"),
    [
        ("recordset_list", _ZONE_ARGS),
        ("recordset_get", _RECORD_ARGS),
        ("recordset_update", _PATCH),
        ("recordset_delete", _RECORD_ARGS),
    ],
)
@pytest.mark.parametrize(
    "record_fields", [{"project_id": "foreign"}, {"zone_id": _RECORD_ID}, {"name": "notexample.test."}]
)
async def test_recordset_binding_checks_provider_response(cloud, tool, values, record_fields):
    dns, _ = cloud
    dns.record.update(record_fields)
    with pytest.raises(ValueError, match="Designate recordset"):
        await _call(cloud, tool, values)
    if _TOOLS[tool].preview_builder:
        with pytest.raises(ValueError, match="Designate recordset"):
            await _call(cloud, tool, values, preview=True)
    _assert_no_write(dns)


@pytest.mark.parametrize(("tool", "values"), [("zone_create", _NEW_ZONE), ("recordset_create", _NEW_RECORD)])
async def test_create_does_not_return_foreign_response(cloud, tool, values):
    dns, _ = cloud
    dns.create_owner = "foreign"
    with pytest.raises(ValueError, match="ownership cannot be proven|ownership or identity cannot be proven"):
        await _call(cloud, tool, values)


@pytest.mark.parametrize(
    ("tool", "key", "values"), [("zone_list", "zones", {}), ("recordset_list", "recordsets", _ZONE_ARGS)]
)
@pytest.mark.parametrize("limit", [None, 1, 100])
async def test_provider_and_output_page_caps(cloud, tool, key, values, limit):
    dns, _ = cloud
    dns.zones *= 101
    dns.records *= 101
    output = await _call(cloud, tool, values if limit is None else {**values, "limit": limit})
    bound = 50 if limit is None else limit
    assert len(getattr(output, key)) == bound
    assert dns.calls[-1][2]["params"] == {"limit": bound}
    assert len(dns.calls) == (1 if key == "zones" else 2)


@pytest.mark.parametrize("text", ["x", "\U0001f642", "\x01"])
async def test_recordset_results_fit_registry_byte_caps(cloud, text):
    dns, _ = cloud
    dns.record.update(type="TXT", records=[text * 512] * 21, description="d" * 300)
    dns.records *= 100
    single = await _call(cloud, "recordset_get", _RECORD_ARGS)
    first_page = await _call(cloud, "recordset_list", {**_ZONE_ARGS, "limit": 100})
    assert single.record_count == 21
    assert len(single.records) == 20
    assert len(single.description) == 255
    assert 0 < len(single.records[0]) <= 255
    assert single.records[0] == text * len(single.records[0])
    assert 0 < len(first_page.recordsets) < 100
    assert first_page.recordsets[0] == single
    for tool, result in (("recordset_get", single), ("recordset_list", first_page)):
        encoded = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")).encode()
        assert len(encoded) <= _TOOLS[tool].result_max_bytes


@pytest.mark.parametrize(
    ("tool", "values", "change", "destructive"),
    [
        ("zone_create", _NEW_ZONE, {"ttl": 301}, False),
        ("zone_delete", _ZONE_ARGS, {}, True),
        ("recordset_create", _NEW_RECORD, {"records": ["192.0.2.2"]}, False),
        ("recordset_update", _PATCH, {"description": None}, False),
        ("recordset_delete", _RECORD_ARGS, {}, True),
    ],
)
async def test_mutation_preview_binds_change_and_revalidates_before_dispatch(cloud, tool, values, change, destructive):
    dns, _ = cloud
    preview = await _call(cloud, tool, values, preview=True)
    assert preview.fingerprint == (await _call(cloud, tool, values, preview=True)).fingerprint
    assert len(preview.fingerprint) == 64
    assert preview.destructive is destructive
    assert not any(value in preview.model_dump_json() for value in ("dns@example.test", "192.0.2.1", "do-not-copy"))
    if destructive:
        resource = dns.zone if tool == "zone_delete" else dns.record
        resource["version"] += 1
    assert preview.fingerprint != (await _call(cloud, tool, {**values, **change}, preview=True)).fingerprint
    _assert_no_write(dns)
    if tool != "zone_create":
        dns.zone["shared"] = True
        with pytest.raises(ValueError, match="zone ownership"):
            await _call(cloud, tool, values)
        _assert_no_write(dns)


@pytest.mark.parametrize("kind", ["NS", "SOA"])
@pytest.mark.parametrize(("tool", "values"), [("recordset_update", _PATCH), ("recordset_delete", _RECORD_ARGS)])
async def test_managed_types_cannot_be_mutated(cloud, kind, tool, values):
    dns, _ = cloud
    dns.record["type"] = kind
    visible = await _call(cloud, "recordset_get", _RECORD_ARGS)
    assert visible.type == kind
    for preview in (False, True):
        with pytest.raises(ValueError, match="SOA and NS recordsets cannot be modified"):
            await _call(cloud, tool, values, preview=preview)
    _assert_no_write(dns)


@pytest.mark.parametrize("name", ["other.test.", "notexample.test.", "example.test.other."])
async def test_create_checks_label_boundary(cloud, name):
    for preview in (False, True):
        with pytest.raises(ValueError, match="within the Designate zone"):
            await _call(cloud, "recordset_create", {**_NEW_RECORD, "name": name}, preview=preview)
    _assert_no_write(cloud[0])


async def test_update_revalidates_record_data_using_observed_type(cloud):
    dns, _ = cloud
    dns.record["type"] = "AAAA"
    for preview in (False, True):
        with pytest.raises(ValueError, match="Invalid AAAA record data"):
            await _call(cloud, "recordset_update", {**_RECORD_ARGS, "records": ["192.0.2.1"]}, preview=preview)
    _assert_no_write(dns)
    output = await _call(cloud, "recordset_update", {**_RECORD_ARGS, "records": ["2001:db8::abcd"]})
    assert output.type == "AAAA"
    assert dns.calls[-1][2]["json"] == {"records": ["2001:db8::abcd"]}


async def test_update_preserves_explicit_clear_and_omitted_records_across_registry_roundtrip(cloud):
    dns, _ = cloud
    arguments = _args("recordset_update", {**_RECORD_ARGS, "ttl": None, "description": None})
    result = await _call(cloud, "recordset_update", arguments.model_dump(mode="json"))
    assert result.ttl is None
    assert result.record_count == 1
    assert dns.calls[-1][2]["json"] == {"ttl": None, "description": None}


@pytest.mark.parametrize(
    "error", [sdk_errors.EndpointNotFound, keystone_errors.EndpointNotFound, keystone_errors.EmptyCatalog]
)
async def test_missing_catalog_is_sanitized(cloud, error):
    cloud[0].error = error("https://do-not-copy.example.test/secret")
    with pytest.raises(ValueError, match="^Designate is unavailable for this project$"):
        await _call(cloud, "zone_list", {})
    with pytest.raises(ValueError, match="^Designate is unavailable for this project$"):
        await _call(cloud, "zone_create", _NEW_ZONE, preview=True)


@pytest.mark.parametrize(
    ("kind", "name", "value"),
    [
        ("A", "example.test.", "192.0.2.1"),
        ("AAAA", "WWW.example.test.", "2001:db8::1"),
        ("CNAME", "*.example.test.", "target.example.test."),
        ("MX", "example.test.", "10 mail.example.test."),
        ("TXT", "_verify.example.test.", '"with spaces"'),
        ("TXT", "example.test.", "x" * 255),
        ("SRV", "_sip._tcp.example.test.", "10 20 5060 sip.example.test."),
        ("CAA", "example.test.", '0 issue "example.test"'),
    ],
)
async def test_supported_record_types_and_owner_labels(cloud, kind, name, value):
    output = await _call(cloud, "recordset_create", {**_NEW_RECORD, "type": kind, "name": name, "records": [value]})
    assert output.type == kind
    assert output.name == name.lower()
    assert cloud[0].calls[-1][2]["json"]["records"] == [value]


@pytest.mark.parametrize(
    ("tool", "values", "fields"),
    [
        ("zone_list", {}, {"limit": 101}),
        ("recordset_list", _ZONE_ARGS, {"limit": 0}),
        ("zone_get", _ZONE_ARGS, {"zone_id": "example.test."}),
        ("zone_create", _NEW_ZONE, {"name": "example.test"}),
        ("zone_create", _NEW_ZONE, {"name": "-bad.example.test."}),
        ("zone_create", _NEW_ZONE, {"name": f"{'a' * 64}.example.test."}),
        ("zone_create", _NEW_ZONE, {"email": "bad..address@example.test"}),
        ("zone_create", _NEW_ZONE, {"email": "x@example.test\r\n"}),
        ("zone_create", _NEW_ZONE, {"type": "SECONDARY"}),
        ("zone_create", _NEW_ZONE, {"ttl": 59}),
        ("zone_create", _NEW_ZONE, {"ttl": 86401}),
        ("zone_create", _NEW_ZONE, {"ttl": "300"}),
        ("zone_create", _NEW_ZONE, {"masters": []}),
        ("recordset_create", _NEW_RECORD, {"name": "middle.*.example.test."}),
        ("recordset_create", _NEW_RECORD, {"type": "SOA"}),
        ("recordset_create", _NEW_RECORD, {"type": "NS"}),
        ("recordset_create", _NEW_RECORD, {"records": []}),
        ("recordset_create", _NEW_RECORD, {"records": ["192.0.2.1"] * 21}),
        ("recordset_create", _NEW_RECORD, {"records": ["2001:db8::1"]}),
        ("recordset_create", _NEW_RECORD, {"type": "AAAA", "records": ["192.0.2.1"]}),
        ("recordset_create", _NEW_RECORD, {"type": "AAAA", "records": ["fe80::1%eth0"]}),
        ("recordset_create", _NEW_RECORD, {"type": "CNAME", "records": ["alias"]}),
        ("recordset_create", _NEW_RECORD, {"type": "CNAME", "records": ["a.example.test.", "b.example.test."]}),
        ("recordset_create", _NEW_RECORD, {"type": "MX", "records": ["65536 example.test."]}),
        ("recordset_create", _NEW_RECORD, {"type": "TXT", "records": ["x" * 256]}),
        ("recordset_create", _NEW_RECORD, {"type": "TXT", "records": ["é" * 128]}),
        ("recordset_create", _NEW_RECORD, {"type": "TXT", "records": ["literal\nnewline"]}),
        ("recordset_create", _NEW_RECORD, {"type": "SRV", "records": ["1 2 example.test."]}),
        ("recordset_create", _NEW_RECORD, {"type": "SRV", "records": ["0 0 65536 example.test."]}),
        ("recordset_create", _NEW_RECORD, {"type": "CAA", "records": ["256 issue example.test"]}),
        ("recordset_create", _NEW_RECORD, {"type": "CAA", "records": ['0 issue "unterminated']}),
        ("recordset_update", _RECORD_ARGS, {}),
        ("recordset_update", _RECORD_ARGS, {"records": None}),
        ("recordset_update", _RECORD_ARGS, {"records": []}),
        ("recordset_update", _RECORD_ARGS, {"description": "bad\ttext"}),
        ("recordset_update", _RECORD_ARGS, {"name": "immutable.example.test."}),
        ("recordset_delete", _RECORD_ARGS, {"force": True}),
    ],
)
def test_arguments_reject_invalid_or_unsafe_input(tool, values, fields):
    with pytest.raises(ValidationError):
        _args(tool, {**values, **fields})
