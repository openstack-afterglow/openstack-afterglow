"""Header checks for offline whole-disk images imported from physical servers.

Only the fixed-size header is parsed. Nothing is mounted, converted or fetched, so
a passing file is a plausible whole-disk image, not a guarantee that it boots.
"""

from __future__ import annotations

import struct
from typing import BinaryIO, Literal

FirmwareType = Literal["bios", "uefi"]
ImportSource = Literal["p2v"]

# Glance property that keeps the image recognisable (and unpublishable) after upload.
IMPORT_SOURCE_PROPERTY = "afterglow_import_source"
P2V_DISK_FORMATS: frozenset[str] = frozenset({"raw", "qcow2"})

_GIB = 1024**3
_HEADER_BYTES = 512
_QCOW2_MAGIC = b"QFI\xfb"
_QCOW2_EXTERNAL_DATA_FILE = 1 << 2
_MAX_VIRTUAL_BYTES = 64 * 1024 * _GIB


class P2vImageError(ValueError):
    """The uploaded file cannot be accepted as a P2V whole-disk image."""


class PrivateImportError(PermissionError):
    """A P2V image must not become visible to other projects without explicit members."""


def required_disk_gib(file: BinaryIO, disk_format: str) -> int:
    """Validate the header and return the smallest boot volume size in GiB.

    The file position is restored to the beginning for the subsequent upload.
    """
    file.seek(0, 2)
    file_bytes = file.tell()
    file.seek(0)
    header = file.read(_HEADER_BYTES)
    file.seek(0)
    if len(header) < _HEADER_BYTES:
        raise P2vImageError("디스크 이미지가 비어 있거나 너무 작습니다")

    if disk_format == "raw":
        # Both an MBR disk and the protective MBR of a GPT disk end sector 0 with 55AA.
        if header.startswith(_QCOW2_MAGIC) or header[510:512] != b"\x55\xaa":
            raise P2vImageError(
                "RAW 전체 디스크 이미지가 아닙니다. 파티션 하나가 아니라 디스크 전체를 캡처했는지, 형식이 맞는지 확인하세요"
            )
        virtual_bytes = file_bytes
    elif disk_format == "qcow2":
        if not header.startswith(_QCOW2_MAGIC):
            raise P2vImageError("qcow2 형식의 파일이 아닙니다")
        version = struct.unpack_from(">I", header, 4)[0]
        backing_offset = struct.unpack_from(">Q", header, 8)[0]
        virtual_bytes = struct.unpack_from(">Q", header, 24)[0]
        incompatible = struct.unpack_from(">Q", header, 72)[0] if version >= 3 else 0
        if backing_offset or incompatible & _QCOW2_EXTERNAL_DATA_FILE:
            raise P2vImageError("다른 파일을 참조하는 qcow2는 가져올 수 없습니다. 단일 파일로 변환하세요")
    else:
        raise P2vImageError(f"P2V 가져오기는 {sorted(P2V_DISK_FORMATS)} 형식만 지원합니다")

    if not 0 < virtual_bytes <= _MAX_VIRTUAL_BYTES:
        raise P2vImageError("디스크 이미지의 가상 크기가 올바르지 않습니다")
    return -(-virtual_bytes // _GIB)
