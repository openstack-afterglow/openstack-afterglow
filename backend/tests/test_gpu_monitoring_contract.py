"""GPU PromQL must match the bundled NVIDIA DCGM exporter counter families."""

import json
import re
from pathlib import Path

import yaml

from app.api.compute.instance_metrics import _build_expr

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GPU_DASHBOARD = _REPO_ROOT / "monitoring/grafana/provisioning/dashboards/instance-gpu.json"
_HELM_GPU_DASHBOARD = _REPO_ROOT / "helm/afterglow/files/dashboards/instance-gpu.json"
_K8S_GPU_CONFIGMAP = _REPO_ROOT / "deploy/k8s-template/monitoring/grafana/configmap-dashboards.yaml"


def test_instance_gpu_queries_support_legacy_and_current_dcgm_counters():
    utilization = _build_expr("gpu_util", "gpu-instance")
    memory = _build_expr("gpu_mem", "gpu-instance")
    temperature = _build_expr("gpu_temp", "gpu-instance")

    assert "DCGM_FI_DEV_GPU_UTIL{" in utilization
    assert "DCGM_FI_DEV_GPU_UTIL_RATIO{" in utilization
    assert 'instance_id="gpu-instance"' in utilization
    assert "DCGM_FI_DEV_FB_USED{" in memory
    assert "DCGM_FI_DEV_FB_FREE{" in memory
    assert "DCGM_FI_DEV_FB_RESERVED{" in memory
    # FB_RESERVED is optional (absent on older GPUs/exporters); a missing series must not empty the result.
    assert re.search(r"\(DCGM_FI_DEV_FB_RESERVED\{[^}]*\} or DCGM_FI_DEV_FB_USED\{[^}]*\} \* 0\)", memory)
    assert "DCGM_FI_DEV_FB_USED_BYTES{" in memory
    assert "DCGM_FI_DEV_FB_CAPACITY_BYTES{" in memory
    assert "DCGM_FI_DEV_FB_TOTAL" not in memory
    assert "DCGM_FI_DEV_GPU_TEMP" in temperature
    assert 'instance_id="gpu-instance"' in temperature


def test_gpu_dashboard_distribution_copies_match_canonical_uid_and_queries():
    canonical = json.loads(_GPU_DASHBOARD.read_text(encoding="utf-8"))
    canonical_panels = {panel["id"]: panel for panel in canonical["panels"]}
    expected_queries = {
        panel_id: panel["targets"][0]["expr"] for panel_id, panel in canonical_panels.items() if panel_id in (5, 6)
    }
    k8s_configmap = yaml.safe_load(_K8S_GPU_CONFIGMAP.read_text(encoding="utf-8"))
    k8s_dashboard = json.loads(k8s_configmap["data"]["instance-gpu.json"])

    for dashboard in (json.loads(_HELM_GPU_DASHBOARD.read_text(encoding="utf-8")), k8s_dashboard):
        panels = {panel["id"]: panel for panel in dashboard["panels"]}
        assert dashboard["uid"] == "afterglow-instance-gpu"
        assert dashboard == canonical
        assert {panel_id: panels[panel_id]["targets"][0]["expr"] for panel_id in (5, 6)} == expected_queries


def test_kubernetes_gpu_dashboard_uses_documented_directory_apply_configmap():
    monitoring_path = _REPO_ROOT / "deploy/k8s-template/monitoring/kustomization.yaml"
    monitoring = yaml.safe_load(monitoring_path.read_text())
    assert "grafana/configmap-dashboards.yaml" in monitoring["resources"]
    assert "configMapGenerator" not in monitoring

    configmap = yaml.safe_load(_K8S_GPU_CONFIGMAP.read_text(encoding="utf-8"))
    assert configmap["metadata"]["name"] == "grafana-dashboards"
    assert {"ceph.json", "instance-gpu.json"} <= set(configmap["data"])

    deployment_path = _REPO_ROOT / "deploy/k8s-template/monitoring/grafana/deployment.yaml"
    deployment = yaml.safe_load(deployment_path.read_text())
    volume = next(
        item for item in deployment["spec"]["template"]["spec"]["volumes"] if item["name"] == "grafana-dashboards"
    )
    assert volume["configMap"]["name"] == "grafana-dashboards"
    assert "projected" not in volume

    readme = (_REPO_ROOT / "deploy/k8s-template/README.md").read_text(encoding="utf-8")
    assert "kubectl apply -f deploy/k8s-template/monitoring/grafana/" in readme


def test_gpu_grafana_panels_use_matching_dcgm_counter_families():
    dashboard = json.loads(_GPU_DASHBOARD.read_text(encoding="utf-8"))
    panels = {panel["id"]: panel for panel in dashboard["panels"]}
    utilization = panels[5]["targets"][0]["expr"]
    memory = panels[6]["targets"][0]["expr"]

    assert "DCGM_FI_DEV_GPU_UTIL{" in utilization
    assert "DCGM_FI_DEV_GPU_UTIL_RATIO{" in utilization
    assert "DCGM_FI_DEV_FB_USED{" in memory
    assert "DCGM_FI_DEV_FB_FREE{" in memory
    assert "DCGM_FI_DEV_FB_RESERVED{" in memory
    # FB_RESERVED is optional (absent on older GPUs/exporters); a missing series must not empty the result.
    assert re.search(r"\(DCGM_FI_DEV_FB_RESERVED\{[^}]*\} or DCGM_FI_DEV_FB_USED\{[^}]*\} \* 0\)", memory)
    assert "DCGM_FI_DEV_FB_USED_BYTES{" in memory
    assert "DCGM_FI_DEV_FB_CAPACITY_BYTES{" in memory
    assert "DCGM_FI_DEV_FB_TOTAL" not in memory
