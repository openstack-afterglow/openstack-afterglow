"""The versioned Kolla resilience snippets must keep the contracts the DMS Lab deployment relies on."""

import configparser
from pathlib import Path

import jinja2
import yaml

_SNIPPETS = Path(__file__).resolve().parents[2] / "deploy/kolla/config/snippets"
# oslo.cache default logical expiration; the general fragment must exceed this value.
_OSLO_DEFAULT_EXPIRATION_TIME = 600
# Nova's `nova.objects.ec2` cache uses `WEEK = 604800`.
_NOVA_EC2_CACHE_TTL_SECONDS = 604800


def _yaml(name: str) -> dict:
    return yaml.safe_load((_SNIPPETS / name).read_text(encoding="utf-8"))


def test_uwsgi_env_entry_renders_a_need_app_option_inside_the_uwsgi_section() -> None:
    # kolla-ansible's service-uwsgi-config/uwsgi.ini.j2 renders each entry as `env = KEY=VALUE`
    # (Ansible templates run with trim_blocks), so the newline in the value must start a new option.
    template = jinja2.Environment(keep_trailing_newline=True, trim_blocks=True).from_string(
        "[uwsgi]\nlazy-apps = true\n{% for key, value in service_uwsgi_config_env.items() %}\nenv = {{ key }}={{ value }}\n{% endfor %}"
    )
    rendered = template.render(**_yaml("globals-uwsgi-need-app.yml"))
    parser = configparser.ConfigParser(strict=False)
    parser.read_string(rendered)
    assert parser["uwsgi"]["need-app"] == "true"
    assert parser["uwsgi"]["env"] == "AFTERGLOW_UWSGI_NEED_APP=1"


def test_memcached_backend_expiration_outlives_default_logical_expiry() -> None:
    parser = configparser.ConfigParser()
    parser.read_string((_SNIPPETS / "oslo-cache-backend-expiration.conf").read_text(encoding="utf-8"))
    # oslo.cache refuses a backend_expiration_time smaller than expiration_time.
    assert int(parser["cache"]["backend_expiration_time"]) > _OSLO_DEFAULT_EXPIRATION_TIME


def test_nova_backend_expiration_covers_ec2_id_cache_lifetime() -> None:
    parser = configparser.ConfigParser()
    parser.read_string((_SNIPPETS / "nova-cache-backend-expiration.conf").read_text(encoding="utf-8"))
    # nova.objects.ec2 sets CONF.cache.expiration_time to WEEK; oslo.cache rejects less than that.
    assert int(parser["cache"]["backend_expiration_time"]) >= _NOVA_EC2_CACHE_TTL_SECONDS


def test_prometheus_retention_is_time_based_with_a_larger_size_guard() -> None:
    flags = dict(
        part.removeprefix("--").split("=", 1)
        for part in _yaml("globals-prometheus-retention.yml")["prometheus_cmdline_extras"].split()
    )
    assert flags["storage.tsdb.retention.time"] == "90d"
    # The old size-only 30GB limit deleted the whole oldest block at once.
    assert int(flags["storage.tsdb.retention.size"].removesuffix("GB")) > 30
