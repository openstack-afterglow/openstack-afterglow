"""The DMS Lab exact-host external HAProxy frontend override must keep its routing contract."""

from pathlib import Path

import jinja2
import pytest

_OVERRIDE = Path(__file__).resolve().parents[2] / "deploy/kolla/config/haproxy/services.d/external-frontend.cfg"
_MAP = "/etc/haproxy/external-frontend-map"


def _render(**variables: object) -> str:
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True, trim_blocks=True)
    # Ansible's `bool` filter, which Kolla templates rely on.
    environment.filters["bool"] = lambda value: str(value).strip().lower() in {"1", "true", "yes", "on"}
    base = {
        "kolla_enable_tls_external": True,
        "kolla_external_vip_address": "172.30.0.254",
        "haproxy_single_external_frontend_public_port": 443,
        "haproxy_external_single_frontend_options": ["option httplog", "timeout client 6h"],
        "haproxy_external_single_frontend_default_backend": "horizon_external_back",
        "afterglow_public_haproxy_enabled": True,
        "enable_afterglow_frontend": True,
    }
    return environment.from_string(_OVERRIDE.read_text(encoding="utf-8")).render(**{**base, **variables})


def _use_backend(rendered: str) -> str:
    lines = [line.strip() for line in rendered.splitlines() if line.strip().startswith("use_backend ")]
    assert len(lines) == 1, lines
    return lines[0]


def test_backend_is_selected_by_the_complete_hostname_never_by_suffix() -> None:
    rendered = _render()
    # The stock template's suffix match let an apex map entry capture every subdomain.
    assert "map_dom" not in rendered
    assert _use_backend(rendered) == (
        f"use_backend %[req.hdr(host),lower,field(1,:),map_str({_MAP},afterglow-public_back)]"
    )


@pytest.mark.parametrize(
    "variables",
    [
        {"afterglow_public_haproxy_enabled": False},
        {"enable_afterglow_frontend": False},
        {"enable_afterglow_frontend": False, "afterglow_public_haproxy_enabled": False},
    ],
)
def test_afterglow_is_the_fallback_only_when_its_public_route_and_frontend_are_enabled(
    variables: dict[str, object],
) -> None:
    assert _use_backend(_render(**variables)).endswith(f"map_str({_MAP},horizon_external_back)]")


def test_the_stock_frontend_contract_is_preserved() -> None:
    rendered = _render()
    assert "frontend external_frontend\n    mode http" in rendered
    assert "    http-request del-header X-Forwarded-Proto\n" in rendered
    assert "    option httplog\n    timeout client 6h\n" in rendered
    assert "    http-request set-header X-Forwarded-Proto https if { ssl_fc }\n" in rendered
    assert "    bind 172.30.0.254:443 ssl crt /etc/haproxy/certificates/haproxy.pem\n" in rendered
    assert "    http-request deny if { path -i -m beg /server-status }\n" in rendered
    # The forwarded-proto header is reset before it is trusted again.
    assert rendered.index("del-header X-Forwarded-Proto") < rendered.index("set-header X-Forwarded-Proto https")


def test_plain_http_external_frontend_has_no_tls_bind_options() -> None:
    rendered = _render(kolla_enable_tls_external=False)
    assert "    bind 172.30.0.254:443 \n" in rendered
    assert "ssl crt" not in rendered
