"""Self-service P2V import: private-only upload, firmware choice and header validation."""

import struct
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import p2v_image

GIB = 1024**3


def _raw_disk() -> bytes:
    return b"\x00" * 510 + b"\x55\xaa" + b"\x00" * 512


def _qcow2(*, virtual_bytes=3 * GIB, version=3, backing=0, incompatible=0) -> bytes:
    header = bytearray(1024)
    header[:4] = b"QFI\xfb"
    struct.pack_into(">I", header, 4, version)
    struct.pack_into(">Q", header, 8, backing)
    struct.pack_into(">Q", header, 24, virtual_bytes)
    struct.pack_into(">Q", header, 72, incompatible)
    return bytes(header)


def _form(content=None, **overrides):
    fields = {
        "name": "web-server:p2v",
        "disk_format": "raw",
        "visibility": "private",
        "hw_firmware_type": "uefi",
        "import_source": "p2v",
        **overrides,
    }
    form = {key: (None, value) for key, value in fields.items() if value is not None}
    form["file"] = ("disk.raw", BytesIO(_raw_disk() if content is None else content), "application/octet-stream")
    return form


@pytest.fixture
def created(mock_conn):
    """Record what Glance would receive, including the bytes left to read."""
    calls = []

    def create_image(**kwargs):
        calls.append({**kwargs, "data": kwargs["data"].read()})
        return SimpleNamespace(
            id="img-p2v", name=kwargs["name"], status="active", disk_format=kwargs["disk_format"], properties={}
        )

    mock_conn.image.create_image = MagicMock(side_effect=create_image)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("firmware", ["bios", "uefi"])
async def test_raw_import_is_private_with_firmware_and_full_upload(client, created, firmware):
    response = await client.post("/api/v1/images", files=_form(hw_firmware_type=firmware))

    assert response.status_code == 201
    assert response.json()["id"] == "img-p2v"
    [call] = created
    assert call["visibility"] == "private"
    assert call["hw_firmware_type"] == firmware
    assert call["afterglow_import_source"] == "p2v"
    assert call["min_disk"] == 1
    # Header validation must rewind; otherwise Glance would store a truncated disk.
    assert call["data"] == _raw_disk()


@pytest.mark.asyncio
async def test_qcow2_import_uses_virtual_size_for_boot_volume(client, created):
    response = await client.post("/api/v1/images", files=_form(_qcow2(virtual_bytes=3 * GIB + 1), disk_format="qcow2"))

    assert response.status_code == 201
    assert created[0]["min_disk"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("visibility", ["public", "community", "shared"])
async def test_import_never_accepts_other_visibility_even_for_admin(admin_client, created, visibility):
    response = await admin_client.post("/api/v1/images", files=_form(visibility=visibility))

    assert response.status_code == 400
    assert "private" in response.json()["detail"]
    assert created == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({"hw_firmware_type": None}, 400),
        ({"hw_firmware_type": "coreboot"}, 422),
        ({"import_source": "url"}, 422),
        ({"disk_format": "vmdk"}, 400),
    ],
)
async def test_import_rejects_missing_or_unknown_choices(client, created, overrides, status):
    response = await client.post("/api/v1/images", files=_form(**overrides))

    assert response.status_code == status
    assert created == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "disk_format"),
    [
        (b"", "raw"),
        (b"\x00" * 1024, "raw"),
        (_qcow2(), "raw"),
        (_raw_disk(), "qcow2"),
        (_qcow2(backing=512), "qcow2"),
        (_qcow2(incompatible=4), "qcow2"),
        (_qcow2(virtual_bytes=0), "qcow2"),
        (_qcow2(virtual_bytes=2**63), "qcow2"),
    ],
    ids=["empty", "no-boot-sector", "qcow2-as-raw", "raw-as-qcow2", "backing", "external-data", "zero", "huge"],
)
async def test_import_rejects_unusable_files_before_glance(client, created, content, disk_format):
    response = await client.post("/api/v1/images", files=_form(content, disk_format=disk_format))

    assert response.status_code == 400
    assert created == []


@pytest.mark.asyncio
async def test_ordinary_upload_contract_is_unchanged(client, created):
    response = await client.post(
        "/api/v1/images", files=_form(b"data", hw_firmware_type=None, import_source=None, visibility="shared")
    )

    assert response.status_code == 201
    [call] = created
    assert call["visibility"] == "shared"
    assert not {"min_disk", "hw_firmware_type", "afterglow_import_source"} & call.keys()


def test_v2_qcow2_does_not_read_v3_feature_bits():
    assert p2v_image.required_disk_gib(BytesIO(_qcow2(version=2, incompatible=4)), "qcow2") == 3
