# Tasks: kolla-db-login-rotation

- [x] `db_accounts.yml`, `db_target.yml`, `preconditions_db.yml` admin address and `update_password: always`.
- [x] Include `db_accounts.yml` before bootstrap in `deploy.yml`, `reconfigure.yml`, `upgrade.yml`; drop the DB import from `preconditions.yml`.
- [x] Defaults: `afterglow_database_admin_address`, `afterglow_database_admin_port`, `afterglow_manage_database_accounts`, `afterglow_database_shard_id`, `afterglow_proxysql_project`, `afterglow_database_shard`.
- [x] Contract test, `deploy/kolla/README.md`, `ARCHITECTURE.md`, `CHANGELOG.md`.
- [x] Production QA with a throwaway identity (`afterglow_rotqa`, project file `afterglow-rotqa`) through the deployment host's Kolla Ansible, then removed: create (missing login), no-op (working login, 0 changes), rotate (old password rejected through VIP and node, new accepted on VIP and all three nodes, all three ProxySQL runtime rows and files updated, production `afterglow_kolla` hostgroup 30 unchanged), single-controller `--limit` rotation refused before any change, unusable admin address refused before any change. Logs: `/etc/kolla/afterglow-release-backups/dbpw-rotate-20261217T020049Z/role-qa/`.
- [ ] Release the role and install it on the DMS Lab deployment host; set `afterglow_database_admin_address` to a MariaDB node there.
