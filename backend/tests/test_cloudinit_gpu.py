"""GPU flavor 인스턴스의 cloud-init userdata 회귀 테스트.

GPU 인스턴스는 생성 시 canonical 설치기(`backend/app/data/install-gpu-monitoring.sh`)를 공개 origin으로 렌더링해 받아
무인 모드로 실행한다. 설치기는 동작하는 NVIDIA 드라이버가 없으면 설치하고(필요 시 재부팅 후 재개),
DCGM 4 exporter를 설치한 뒤 Afterglow service discovery에 인스턴스를 보고한다.
"""

import base64
import gzip
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.services import cloudinit

_CANONICAL = Path(__file__).resolve().parents[1] / "app" / "data" / "install-gpu-monitoring.sh"


def _generate(gpu_available: bool) -> str:
    """generate_userdata 는 base64 인코딩된 결과 반환 → 디코드한 raw YAML 반환."""
    encoded = cloudinit.generate_userdata(
        libraries=[],
        strategy="prebuilt",
        file_storages=[],
        upper_device="/dev/vdb",
        ceph_monitors="",
        gpu_available=gpu_available,
    )
    return base64.b64decode(encoded).decode()


def _installer_entry(document: dict) -> dict:
    (entry,) = [item for item in document["write_files"] if item["path"] == cloudinit.GPU_INSTALLER_PATH]
    return entry


def _with_origin(monkeypatch, origin: str) -> None:
    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(frontend_base_url=origin))


def test_gpu_userdata_embeds_the_canonical_installer_with_the_public_origin(monkeypatch):
    _with_origin(monkeypatch, "https://cloud.example.com/")
    document = yaml.safe_load(_generate(gpu_available=True))
    entry = _installer_entry(document)

    assert entry["encoding"] == "gz+b64"
    assert entry["permissions"] == "0750"
    expected = _CANONICAL.read_bytes().replace(b"__AFTERGLOW_SERVED_ORIGIN__", b"https://cloud.example.com")
    assert gzip.decompress(base64.b64decode(entry["content"])) == expected


def test_gpu_userdata_runs_the_installer_unattended_with_reboot_and_registration(monkeypatch):
    _with_origin(monkeypatch, "https://cloud.example.com/")
    document = yaml.safe_load(_generate(gpu_available=True))
    command = next(item for item in document["runcmd"] if cloudinit.GPU_INSTALLER_PATH in item)

    argv = shlex.split(command)
    assert argv[:2] == ["bash", cloudinit.GPU_INSTALLER_PATH]
    assert {"--unattended", "--reboot", "--migrate-dcgm"} <= set(argv)
    assert argv[argv.index("--afterglow-url") + 1] == "https://cloud.example.com"
    assert argv[-2:] == [cloudinit.GPU_INSTALLER_LOG, "2>&1"]


@pytest.mark.parametrize("origin", ["", "not a url", "https://cloud.example.com/path", "https://x.example\n- evil"])
def test_gpu_userdata_omits_registration_without_a_plain_public_origin(monkeypatch, origin):
    _with_origin(monkeypatch, origin)
    document = yaml.safe_load(_generate(gpu_available=True))
    command = next(item for item in document["runcmd"] if cloudinit.GPU_INSTALLER_PATH in item)

    assert "--afterglow-url" not in command
    assert len(document["runcmd"]) == 2  # daemon-reload + installer; nothing injected


def test_gpu_userdata_fails_closed_when_the_installer_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr("app.services.gpu_installer.INSTALLER_SOURCE", tmp_path / "absent.sh")
    with pytest.raises(RuntimeError):
        _generate(gpu_available=True)


def test_non_gpu_userdata_omits_gpu_install():
    """gpu_available=False 시 NVIDIA / DCGM 설치 항목이 모두 부재."""
    rendered = _generate(gpu_available=False)
    assert "install-gpu-monitoring.sh" not in rendered
    assert "nvidia" not in rendered.lower()
    assert "dcgm" not in rendered.lower()


def test_gpu_only_userdata_omits_layer_environment():
    """GPU-only bootstrap must not create the retained layer environment."""
    rendered = _generate(gpu_available=True)
    assert "/etc/profile.d/union-env.sh" not in rendered
    assert "/opt/union/overlay_setup.sh" not in rendered
    assert "union-overlay.service" not in rendered


def test_gpu_only_userdata_is_structured_cloud_config():
    """The real renderer emits typed lists while retaining GPU bootstrap."""
    document = yaml.safe_load(_generate(gpu_available=True))

    assert document["packages"] == []
    assert isinstance(document["write_files"], list)
    assert isinstance(document["runcmd"], list)
    assert _installer_entry(document)
