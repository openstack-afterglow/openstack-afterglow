"""The Kolla Prometheus override that scrapes DCGM exporters through Afterglow service discovery."""

from pathlib import Path

import jinja2
import pytest
import yaml

_OVERRIDE = (
    Path(__file__).resolve().parents[2] / "deploy/kolla/config/prometheus/prometheus.yml.d/dcgm-afterglow-sd.yml"
)
_VARIABLES = {
    "kolla_internal_vip_address": "172.30.0.253",
    "afterglow_backend_port": 8020,
    "afterglow_monitoring_sd_token": "t" * 64,
}


def _render(**variables: object) -> str:
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    return environment.from_string(_OVERRIDE.read_text(encoding="utf-8")).render(**{**_VARIABLES, **variables})


def _job() -> dict:
    jobs = yaml.safe_load(_render())["scrape_configs"]
    assert [job["job_name"] for job in jobs] == ["dcgm-exporter-afterglow-sd"]
    return jobs[0]


def test_the_job_reads_the_afterglow_endpoint_on_the_internal_vip_with_a_bearer_token() -> None:
    (sd,) = _job()["http_sd_configs"]
    assert sd["url"] == "http://172.30.0.253:8020/api/v1/sd/prometheus/targets"
    assert sd["authorization"] == {"type": "Bearer", "credentials": "t" * 64}


def test_only_dcgm_groups_are_scraped_and_the_metrics_endpoint_is_plain_http() -> None:
    job = _job()
    keep = job["relabel_configs"][0]
    assert (keep["action"], keep["source_labels"], keep["regex"]) == ("keep", ["job"], "dcgm_exporter")
    assert (job["scheme"], job["metrics_path"]) == ("http", "/metrics")


def test_rendering_without_the_token_fails_instead_of_scraping_unauthenticated() -> None:
    variables = {k: v for k, v in _VARIABLES.items() if k != "afterglow_monitoring_sd_token"}
    environment = jinja2.Environment(undefined=jinja2.StrictUndefined)
    with pytest.raises(jinja2.UndefinedError):
        environment.from_string(_OVERRIDE.read_text(encoding="utf-8")).render(**variables)


def test_the_committed_file_carries_no_literal_token() -> None:
    text = _OVERRIDE.read_text(encoding="utf-8")
    assert "{{ afterglow_monitoring_sd_token }}" in text
    assert "credentials_file" not in text
