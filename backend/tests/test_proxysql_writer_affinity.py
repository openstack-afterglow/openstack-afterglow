"""The DMS Lab ProxySQL per-service writer-affinity override must keep its routing contract.

The override is a Python block embedded in ``proxysql_run.sh``. It runs after Kolla's
``kolla_proxysql_config_sync`` and must either apply a complete layout or leave the stock
single-writer ``/etc/proxysql.cnf`` untouched.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import jinja2
import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "deploy/kolla/config/proxysql/proxysql_run.sh"
_BEGIN = "<<'AFTERGLOW_AFFINITY'\n"
_END = "\nAFTERGLOW_AFFINITY\n"

_NODES = {"dms-controller1": "172.30.0.11", "dms-controller2": "172.30.0.12", "dms-controller3": "172.30.0.13"}

# A faithful reduction of /usr/local/bin/kolla_proxysql_config_sync: ProxySQLConfig(dir, file)
# exposes `.config`, `.conf_file` and `.write_config()`; the stock layout comes from a JSON fixture.
_FAKE_SYNC = textwrap.dedent(
    """
    import json, os
    PROXYSQL_CONFIG_DIR = os.environ["FAKE_DIR"]
    PROXYSQL_CONFIG = os.environ["FAKE_CNF"]

    class ProxySQLConfig:
        def __init__(self, conf_dir, conf_file):
            self.config = json.load(open(os.path.join(conf_dir, "stock.json")))
            self.conf_file = conf_file

        def write_config(self):
            with open(self.conf_file, "w") as f:
                for key, value in self.config.items():
                    f.write("%s =\\n%s\\n" % (key, json.dumps(value)))
    """
)


def _python_block() -> str:
    text = _SCRIPT.read_text(encoding="utf-8")
    start = text.index(_BEGIN) + len(_BEGIN)
    return text[start : text.index(_END, start)] + "\n"


def _stock(*, nodes: dict[str, str] = _NODES, extra_servers: list[dict] | None = None) -> dict:
    weights = {"dms-controller1": 10, "dms-controller2": 10, "dms-controller3": 100}
    servers = [
        {
            "address": ip,
            "port": 3306,
            "hostgroup": 0,
            "max_connections": 1024,
            "weight": weights.get(name, 10),
            "comment": f"Writer {name}",
        }
        for name, ip in nodes.items()
    ]
    servers += [
        {"address": ip, "port": 3306, "hostgroup": 90, "weight": 10, "use_ssl": 1, "comment": f"TLS {name}"}
        for name, ip in nodes.items()
    ]
    servers += extra_servers or []
    names = [
        "neutron",
        "designate",
        "octavia",
        "octavia_persistence",
        "manila",
        "cinder",
        "lumen_kolla",
        "grafana",
        "waygate_kolla",
        "drover_kolla",
        "afterglow_kolla",
        "gnocchi",
        "aodh",
        "cloudkitty",
        "keystone",
        "nova",
        "nova_api",
        "placement",
        "glance",
        "root_shard_0",
    ]
    users = [{"username": n, "default_hostgroup": 0, "active": 1} for n in names]
    users += [{"username": "palimpsest_kolla", "default_hostgroup": 90, "active": 1}]
    rules, rule_id = [], 1
    for n in names:
        if n in {"lumen_kolla", "waygate_kolla", "drover_kolla", "afterglow_kolla", "root_shard_0"}:
            continue  # these route by user default_hostgroup only, as in the real deployment
        for key in ("schemaname", "username"):
            rules.append({key: n, "destination_hostgroup": 0, "apply": 1, "active": 1, "rule_id": rule_id})
            rule_id += 1
    return {
        "datadir": "/var/lib/proxysql",
        "admin_variables": {"admin_credentials": "x:y"},
        "mysql_servers": servers,
        "mysql_galera_hostgroups": [
            {
                "writer_hostgroup": 0,
                "backup_writer_hostgroup": 1,
                "reader_hostgroup": 2,
                "offline_hostgroup": 3,
                "max_writers": 1,
                "writer_is_also_reader": 0,
                "comment": "stock",
            },
            {
                "writer_hostgroup": 90,
                "backup_writer_hostgroup": 91,
                "reader_hostgroup": 92,
                "offline_hostgroup": 93,
                "max_writers": 1,
                "writer_is_also_reader": 0,
                "comment": "tls",
            },
        ],
        "mysql_users": users,
        "mysql_query_rules": rules,
    }


def _run(tmp_path: Path, stock: dict) -> tuple[str, dict | None, str]:
    (tmp_path / "stock.json").write_text(json.dumps(stock))
    sync = tmp_path / "fake_sync"
    sync.write_text(_FAKE_SYNC)
    cnf = tmp_path / "proxysql.cnf"
    cnf.write_text("STOCK-CNF-SENTINEL\n")
    block = tmp_path / "block.py"
    block.write_text(_python_block())
    env = {
        **os.environ,
        "AFTERGLOW_PROXYSQL_CONFIG_SYNC": str(sync),
        "FAKE_DIR": str(tmp_path),
        "FAKE_CNF": str(cnf),
    }
    done = subprocess.run([sys.executable, str(block)], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr  # never abort the container start
    written = cnf.read_text()
    if written == "STOCK-CNF-SENTINEL\n":
        return written, None, done.stderr
    sections = {}
    for chunk in written.split("\n"):
        if chunk.endswith(" ="):
            key = chunk[:-2]
        elif chunk:
            sections[key] = json.loads(chunk)
    return written, sections, done.stderr


def test_the_override_is_neutral_to_kolla_template_rendering() -> None:
    # Kolla copies proxysql_run.sh through Jinja; any {{ }}, {% %} or {# #} in the Python would be rewritten.
    text = _SCRIPT.read_text(encoding="utf-8")
    environment = jinja2.Environment(keep_trailing_newline=True, undefined=jinja2.StrictUndefined)
    assert environment.from_string(text).render() == text
    assert text.rstrip().endswith("--no-version-check -f -c /etc/proxysql.cnf >> ${PROXYSQL_LOG_FILE} 2>&1")


def test_each_service_moves_with_its_users_and_schemas_and_the_rest_stays_on_the_stock_writer(tmp_path: Path) -> None:
    _, result, _ = _run(tmp_path, _stock())
    assert result is not None
    by_user = {u["username"]: u["default_hostgroup"] for u in result["mysql_users"]}
    assert {n for n, hg in by_user.items() if hg == 20} == {
        "neutron",
        "designate",
        "octavia",
        "octavia_persistence",
        "manila",
        "cinder",
    }
    assert {n for n, hg in by_user.items() if hg == 30} == {
        "lumen_kolla",
        "grafana",
        "waygate_kolla",
        "drover_kolla",
        "afterglow_kolla",
        "gnocchi",
        "aodh",
        "cloudkitty",
    }
    assert by_user["keystone"] == by_user["nova"] == by_user["nova_api"] == by_user["root_shard_0"] == 0
    assert by_user["palimpsest_kolla"] == 90
    # A service must never be split between writers: its schema rule and user rule follow its user.
    for rule in result["mysql_query_rules"]:
        name = rule.get("username") or rule["schemaname"]
        assert rule["destination_hostgroup"] == by_user[name], rule
    assert len(result["mysql_users"]) == len(_stock()["mysql_users"])
    assert len(result["mysql_query_rules"]) == len(_stock()["mysql_query_rules"])


def test_every_affinity_group_has_one_preferred_writer_and_the_others_as_ordered_fallbacks(tmp_path: Path) -> None:
    _, result, _ = _run(tmp_path, _stock())
    assert result is not None
    for group, preferred in ((20, "172.30.0.11"), (30, "172.30.0.12")):
        rows = [s for s in result["mysql_servers"] if s["hostgroup"] == group]
        assert {s["address"] for s in rows} == set(_NODES.values())
        weights = {s["address"]: s["weight"] for s in rows}
        assert max(weights, key=weights.get) == preferred
        assert (
            sorted(weights.values(), reverse=True)[0]
            > sorted(weights.values(), reverse=True)[1]
            > min(weights.values())
        )
        galera = [g for g in result["mysql_galera_hostgroups"] if g["writer_hostgroup"] == group]
        assert len(galera) == 1
        assert (
            galera[0]["backup_writer_hostgroup"],
            galera[0]["reader_hostgroup"],
            galera[0]["offline_hostgroup"],
        ) == (group + 1, group + 2, group + 3)
        assert galera[0]["max_writers"] == 1 and galera[0]["writer_is_also_reader"] == 0
        assert not any("use_ssl" in s for s in rows)  # only the Palimpsest group uses TLS
    # The stock and Palimpsest groups are untouched.
    assert [s for s in result["mysql_servers"] if s["hostgroup"] in {0, 90}] == [
        s for s in _stock()["mysql_servers"] if s["hostgroup"] in {0, 90}
    ]


@pytest.mark.parametrize(
    "stock",
    [
        # Unknown node names: cannot prove which node is which.
        _stock(nodes={"dms-controller1": "172.30.0.11", "dms-controller2": "172.30.0.12", "other": "172.30.0.99"}),
        # Another change already uses a hostgroup in the affinity range.
        _stock(extra_servers=[{"address": "172.30.0.11", "port": 3306, "hostgroup": 21, "weight": 1, "comment": "x"}]),
    ],
)
def test_an_unexpected_layout_keeps_the_stock_cnf_and_still_starts_proxysql(tmp_path: Path, stock: dict) -> None:
    written, result, stderr = _run(tmp_path, stock)
    assert written == "STOCK-CNF-SENTINEL\n" and result is None
    assert "writer affinity NOT applied, stock config kept" in stderr


def test_a_service_user_already_off_the_stock_group_is_left_alone(tmp_path: Path) -> None:
    stock = _stock()
    next(u for u in stock["mysql_users"] if u["username"] == "grafana")["default_hostgroup"] = 90
    _, result, _ = _run(tmp_path, stock)
    assert result is not None
    assert {u["username"]: u["default_hostgroup"] for u in result["mysql_users"]}["grafana"] == 90
