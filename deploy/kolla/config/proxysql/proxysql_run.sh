#!/bin/bash

# Afterglow operator override of Kolla's proxysql_run.sh (stock: just starts ProxySQL).
#
# kolla_extend_start has already merged proxysql.yaml + users/ + rules/ into
# /etc/proxysql.cnf. The stock result routes every service to hostgroup 0, i.e.
# one Galera writer (dms-controller3). The block below re-reads that merge and
# adds per-service writer affinity (hostgroups 20 -> dms-controller1, 30 ->
# dms-controller2). It is fail-safe: on any error the stock cnf is kept and a
# line is written to the ProxySQL log. See deploy/kolla/README.md.

PROXYSQL_LOG_FILE="/var/log/kolla/proxysql/proxysql.log"

python3 - >> ${PROXYSQL_LOG_FILE} 2>&1 <<'AFTERGLOW_AFFINITY'
"""Afterglow ProxySQL per-service writer affinity (fail-safe post-processor).

Runs after kolla_proxysql_config_sync. The stock config routes every service to
hostgroup 0 (one Galera writer, dms-controller3). This adds two more Galera
writer groups over the SAME three MariaDB nodes, each preferring another node,
and moves selected services' users/schemas onto them. Each service still has
exactly one writer (max_writers=1), so Galera certification conflicts do not
increase, and each group fails over to the next-highest-weight node.

Fail-safe: on any problem the stock /etc/proxysql.cnf is left untouched.
"""
import importlib.machinery
import importlib.util
import logging
import os
import sys
import tempfile

logging.basicConfig(format="%(asctime)s afterglow_affinity %(levelname)s %(message)s", level=logging.INFO)
LOG = logging.getLogger("afterglow_affinity")

SYNC = os.environ.get("AFTERGLOW_PROXYSQL_CONFIG_SYNC", "/usr/local/bin/kolla_proxysql_config_sync")
BASE_HG = 0  # stock writer hostgroup (preferred node: dms-controller3)

# hostgroup -> {node comment name: weight}; highest weight is the writer.
AFFINITY = {
    20: {"dms-controller1": 100, "dms-controller2": 30, "dms-controller3": 10},
    30: {"dms-controller2": 100, "dms-controller1": 30, "dms-controller3": 10},
}

# hostgroup -> services moved off the stock group. Users AND schemas of a
# service must move together. Anything not listed (keystone, nova*, placement,
# glance, barbican, heat, trove, horizon, masakari, root_shard_0, palimpsest
# on 90) keeps the stock group.
SERVICES = {
    20: ["neutron", "designate", "octavia", "octavia_persistence", "manila", "cinder"],
    30: ["lumen_kolla", "grafana", "waygate_kolla", "drover_kolla", "afterglow_kolla",
         "gnocchi", "aodh", "cloudkitty"],
}
# schema names that differ from the user name
EXTRA_SCHEMAS = {20: [], 30: []}


def load_module():
    loader = importlib.machinery.SourceFileLoader("kolla_proxysql_config_sync", SYNC)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def main():
    module = load_module()
    cfg = module.ProxySQLConfig(module.PROXYSQL_CONFIG_DIR, module.PROXYSQL_CONFIG)
    config = cfg.config

    servers = config.get("mysql_servers") or []
    galera = config.get("mysql_galera_hostgroups") or []
    base = [s for s in servers if s.get("hostgroup") == BASE_HG]
    base_galera = [g for g in galera if g.get("writer_hostgroup") == BASE_HG]
    if len(base) != 3 or len(base_galera) != 1:
        raise RuntimeError("unexpected stock layout: %d base servers, %d base galera groups" % (len(base), len(base_galera)))
    node_of = {}
    for s in base:
        name = str(s.get("comment", "")).replace("Writer", "").strip()
        node_of[name] = s
    for hg, weights in AFFINITY.items():
        if set(weights) != set(node_of):
            raise RuntimeError("affinity nodes %s do not match stock nodes %s" % (sorted(weights), sorted(node_of)))
    used = {s.get("hostgroup") for s in servers} | {g.get(k) for g in galera for k in (
        "writer_hostgroup", "backup_writer_hostgroup", "reader_hostgroup", "offline_hostgroup")}
    for hg in AFFINITY:
        if any(h in used for h in (hg, hg + 1, hg + 2, hg + 3)):
            raise RuntimeError("hostgroup range %d-%d already in use" % (hg, hg + 3))

    before_users = len(config["mysql_users"])
    before_rules = len(config["mysql_query_rules"])

    for hg, weights in AFFINITY.items():
        for name, weight in weights.items():
            row = dict(node_of[name])
            row["hostgroup"] = hg
            row["weight"] = weight
            row["comment"] = "Writer-affinity hg%d %s" % (hg, name)
            servers.append(row)
        g = dict(base_galera[0])
        g.update(writer_hostgroup=hg, backup_writer_hostgroup=hg + 1, reader_hostgroup=hg + 2,
                 offline_hostgroup=hg + 3, comment="Writer-affinity galera group %d" % hg)
        galera.append(g)
    config["mysql_servers"] = servers
    config["mysql_galera_hostgroups"] = galera

    moved_users, moved_rules = [], []
    for hg, names in SERVICES.items():
        schemas = set(names) | set(EXTRA_SCHEMAS.get(hg, []))
        for user in config["mysql_users"]:
            if user.get("username") in names and user.get("default_hostgroup") == BASE_HG:
                user["default_hostgroup"] = hg
                moved_users.append(user["username"])
        for rule in config["mysql_query_rules"]:
            key = rule.get("username") if "username" in rule else rule.get("schemaname")
            if key in schemas and rule.get("destination_hostgroup") == BASE_HG:
                rule["destination_hostgroup"] = hg
                moved_rules.append(key)
    missing = sorted({n for names in SERVICES.values() for n in names} - set(moved_users))
    if missing:
        LOG.warning("service users not found / not on stock group (left unchanged): %s", missing)
    if len(config["mysql_users"]) != before_users or len(config["mysql_query_rules"]) != before_rules:
        raise RuntimeError("user/rule count changed unexpectedly")

    declared = {s["hostgroup"] for s in config["mysql_servers"]}
    for user in config["mysql_users"]:
        if user["default_hostgroup"] not in declared:
            raise RuntimeError("user %s targets undeclared hostgroup %s" % (user["username"], user["default_hostgroup"]))
    for rule in config["mysql_query_rules"]:
        if rule["destination_hostgroup"] not in declared:
            raise RuntimeError("rule %s targets undeclared hostgroup" % rule.get("rule_id"))

    fd, tmp = tempfile.mkstemp(prefix="proxysql-affinity-", suffix=".cnf")
    os.close(fd)
    try:
        cfg.conf_file = tmp
        cfg.write_config()
        with open(tmp) as f:
            text = f.read()
        for token in ("mysql_servers =", "mysql_galera_hostgroups =", "mysql_users =", "mysql_query_rules =", "admin_variables ="):
            if token not in text:
                raise RuntimeError("generated config misses %s" % token)
        with open(module.PROXYSQL_CONFIG, "w") as f:
            f.write(text)
    finally:
        os.unlink(tmp)
    LOG.info("applied: groups %s, users moved %d, rules moved %d", sorted(AFFINITY), len(moved_users), len(moved_rules))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # fail-safe: keep the stock single-writer config
        LOG.error("writer affinity NOT applied, stock config kept: %s", exc)
        sys.exit(0)
AFTERGLOW_AFFINITY

proxysql \
    --idle-threads \
    --initial \
    --no-version-check -f -c /etc/proxysql.cnf >> ${PROXYSQL_LOG_FILE} 2>&1
