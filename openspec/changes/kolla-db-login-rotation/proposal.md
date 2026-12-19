# Proposal: kolla-db-login-rotation

## Why
Rotating `afterglow_database_password` on DMS Lab (2026-12-17) could not be done through Kolla:
1. The MariaDB account task ran only in `deploy`; `reconfigure` and `upgrade` never changed the account.
2. `deploy` logged in as `database_user` through the service address (the ProxySQL VIP). ProxySQL routes only
   the accounts in `users/`, so `kolla_root` was refused and the run stopped.
3. Nothing loaded a new password into ProxySQL. `users/afterglow.yaml` is read only at ProxySQL start, and the
   role rendered it only in the HAProxy play (`--skip-tags haproxy` skips it), after the containers restarted.

## What changes
- New `tasks/db_accounts.yml`, run before bootstrap in `deploy`, `reconfigure` and `upgrade`
  (`afterglow_manage_database_accounts`, default `afterglow_run_preconditions`):
  - probe the configured service login through the service address; a working login changes nothing
    (`deploy` still re-applies the MariaDB grants);
  - otherwise require every `loadbalancer` host in the play and a ProxySQL-safe password, check the
    administrative login (`afterglow_database_admin_address`/`_port`, default the service address), apply the
    MariaDB account (`update_password: always`), render `users/<afterglow_proxysql_project>.yaml` from the new
    `afterglow_database_shard` default and load the password into every running ProxySQL without restarting it
    (existing rows keep their hostgroup), then require the login to work through the service address.
- `tasks/db_target.yml` holds the native-target resolution; `preconditions_db.yml` keeps only the MariaDB
  account state and logs in at the administrative address.

## Out of scope
- Waygate, Drover and Lumen roles have the same three defects; they live in their own repositories.
- Installing the new role package on the DMS Lab deployment host and setting
  `afterglow_database_admin_address` there.
