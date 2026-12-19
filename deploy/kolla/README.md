# Afterglow Kolla-Ansible Service Deployment Guide

This guide deploys **Afterglow**, **Drover**, **Lumen**, **Waygate**, and **Palimpsest** through
the ordinary Kolla command line from `/etc/kolla`.

After the one-time setup below, activate the Kolla environment and deploy:

```bash
source /etc/kolla/.venv/bin/activate
cd /etc/kolla
kolla-ansible deploy -i multinode
```

The command runs stock Kolla services and enabled plugin services. Afterglow's
installed `site.yml` import dispatches the package-owned Lumen role, including
DB/Keystone prerequisites, PostgreSQL, migrations, API/worker startup and HAProxy.
Custom service and HAProxy plays declare `become: true`; the deployment SSH user
must already have noninteractive sudo on the relevant hosts. No CLI `--become`,
custom playbook argument, extra-vars file or shell wrapper is needed. This does
not grant sudo or change global Ansible settings.
---

## Architecture & Integration Principles

1. **Standard Kolla Invocation**:
   - The installer appends an owned `afterglow-site.yml` import to Kolla's
     `site.yml` and an `afterglow-host-bootstrap.yml` import to `kolla-host.yml`.
     The latter lets `bootstrap-servers` run opt-in compute-host setup.
   - It links Kolla's default `all-in-one` inventory path to `/etc/kolla/multinode`
     and also links `group_vars` and `host_vars`, preserving normal Kolla
     inventory variable discovery.
   - `kolla-ansible reconfigure -i multinode --tag afterglow,lumen,drover,palimpsest,waygat` selects all five enabled services without a wrapper. `waygat` is an explicit Waygate selection tag, including its application image preparation and HAProxy tasks; `waygate` remains the canonical role/inventory name and also works as a tag.
   - A Kolla package reinstall can remove either managed import while leaving role/playbook links. Rerun installer, then inspect `site.yml` and `kolla-host.yml` before lifecycle or bootstrap commands.
2. **Plugin-owned Variables**:
   - Settings and secrets remain in `/etc/kolla/config/afterglow/globals.yml`
     (mode `0640`) and `/etc/kolla/config/afterglow/secrets.yml` (mode `0600`).
   - The installer links both files into Kolla's native `globals.d` loader;
     no `-e @...` arguments are required. It does not copy secret values.
   - Both files must be readable by the user that runs `kolla-ansible`; run
     the installer as that same deployment user.
3. **Kolla HAProxy Internal-VIP Listeners**:
   - HAProxy owns the internal-VIP frontend ports:
     - **Afterglow UI**: `3080`
     - **Afterglow API**: `8000`
     - **Waygate**: `8010`
     - **Drover**: `8011`
     - **Lumen**: `8012`
     - **Palimpsest**: `8020`
   - App containers bind the controller API addresses only, using private upstream ports `18081`, `18000`, `18010`, `18011`, `18012`, and `18020`. HAProxy balances each frontend across its matching controller group. The `afterglow-api` backend balances by `hdr(Authorization)` with consistent hashing, so one login session (bearer token) stays on one controller and its short read authentication reuse is not split across controllers; requests without the header (health checks, public routes) stay round robin, and a controller that fails its health check only moves its own sessions. A live change needs the rendered `services.d/afterglow-backend.cfg` and a graceful HAProxy reload (`docker kill --signal USR2 haproxy`), not a container restart. Hosts whose installed `afterglow-kolla` role predates this setting keep it through Kolla's per-service override `/etc/kolla/config/haproxy-config/afterglow-backend.cfg` (used before the built-in template); that file is static, so update its `server` lines when the controller set changes.
   - The backend launches `uvicorn app.middleware.traffic_address:create_app --factory --no-proxy-headers`. The outer wrapper preserves the original socket peer; only the inner `ProxyHeadersMiddleware` applies the existing `FORWARDED_ALLOW_IPS` authentication/scheme rewrite. Do not re-enable outer Uvicorn proxy headers or launch `app.main:app` directly for analytics. `afterglow_backend_forwarded_allow_ips` still defaults to loopback plus the native `loadbalancer` API addresses. Override only actual ingress peers; never use `*` with host networking. Keep the TLS edge's overwrite of client-supplied forwarding headers. Analytics CIDRs do not replace authentication trust.
   - Set `afterglow_backend_workers` in plugin globals to a positive decimal integer (default `1`) to select Uvicorn processes **per backend host**. Changes take effect only after an authorized Kolla reconfigure and restart; active streams may disconnect. Each process has its own memory, DB/Redis pools, caches and startup/background tasks. Before increasing, check DB connection capacity and distributed job coordination, then compare API and stream latency, load and recovery; a larger value is not a proven latency fix.
   - The existing `/api/v1/metrics` counters and histograms are process-local; no multiprocess collector is configured. With multiple workers, successive scrapes can reach different registries, so these metrics do not establish aggregate throughput or p95/p99. Use external load-generator or ingress request timings for worker-count comparisons, including stream first-event and completion timings.
   - A tag-selected plugin run reconciles the matching Kolla HAProxy fragments.
     Kolla recreates HAProxy only if their resulting configuration hash changes.
   - The plugin does not create external-VIP routes, DNS records, or TLS certificates. Existing Drover and Waygate public catalog URLs remain operator-owned ingress contracts.
4. **Published GHCR Images**:
   - Application images follow the existing published `ghcr.io/openstack-afterglow/*:latest` channels through `afterglow_image_tag`, `drover_image_tag`, `waygate_image_tag`, `lumen_image_tag`, and `palimpsest_image_tag`. `stable` is also supported where that channel is published; this policy does not create new channels.
   - Each invocation resolves moving tags to exact registry manifest/index digests on the first targeted controller for each service, before role prechecks. All targeted controllers share that selection, including across serial batches; the next invocation resolves afresh.
   - Component enablement may differ by controller, including three Palimpsest APIs with one worker. Selection covers only components enabled on enabled published-mode service consumers; disabled and source-mode hosts do not contribute. Each controller receives only its locally enabled components from the same frozen selection.
   - Selection readiness is bound to its service. An earlier service's references cannot authorize an unprepared later published-image target when its first target is disabled or in source mode; split these target sets with `--limit`.
   - Explicit version or `@sha256:...` component `*_image_ref` pins remain available for controlled releases and rollback and skip registry lookup. Moving channels belong in `*_image_tag`, not mutable or bare `*_image_ref` overrides.
   - Effective component image/ref and service namespace/tag inputs are collected from their published consumers, preserving a pin on a later-only worker. Contradictory effective inputs for the same component fail before registry or credential access; reconcile them or split targets with `--limit`.
   - Source-build mode remains an optional development path; it is not used for production deployment. Stock Kolla images, datastore pins, Cloud Shell's multi-architecture digest requirement, and unmanaged Lumen sandbox images are unchanged.
5. **Datastores & Credential Reuse**:
   - **MariaDB**: Creates plugin-owned `_kolla` schemas (`afterglow_kolla`, `drover_kolla`, `lumen_kolla`, `waygate_kolla`, `palimpsest_kolla`).
   - **Valkey (Redis)**: Current Kolla deploys Valkey server+Sentinel. Afterglow gives its Redis client every Kolla Sentinel address and the Kolla monitor name, so cache/session writes follow a promoted master without rewriting configuration; the generated `redis_url` still carries the existing master password and service DB index. The plugin creates no Redis container, so a full or Valkey-tagged Kolla deployment (`enable_valkey: "yes"`) must establish Valkey before plugin-only tagged operations. Other plugin services retain the connection behavior defined by their own roles. Explicit service indexes remain (5: Afterglow, 6: Waygate, 7: Drover, 8: Lumen, 9: Palimpsest).
   - **Palimpsest Hub**: Standalone layer repository service (API & worker) separate from Afterglow-owned layer build/consume APIs. Bootstrap executes `palimpsest-hub-bootstrap`; data migration (`palimpsest-hub-migrate-data`) is not run automatically and requires an empty-destination precondition.
   - **Lumen PostgreSQL**: Set `lumen_postgres_mode: bundled` to create the plugin-owned `lumen_postgres` container (`pgvector/pgvector:0.8.6-pg16@sha256:a3625087...`) on the first Lumen controller, or `external` to connect to an explicitly configured operator-managed PostgreSQL endpoint. External mode does not create a persistent PostgreSQL server container; it starts a disposable verification client container, runs an authenticated `SELECT 1`, then removes it.

---

## Installation & Symlink Creation

> **Prerequisite:** Complete [Operator Environment & Package Setup](#operator-environment--package-setup) and [Configuration Setup](#configuration-setup)
> first. `install.sh` validates both plugin variable files before changing
> Kolla's installation tree.

Run the installed integration script to add the standard-command wiring. For
the `/etc/kolla/.venv` environment used below:

```bash
AFTERGLOW_KOLLA_ROOT=/etc/kolla/.venv/share/afterglow/kolla
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash "$AFTERGLOW_KOLLA_ROOT/install.sh"
```

### Installer-managed artifacts
- Stable Afterglow role link: `$KOLLA_DIR/ansible/roles/afterglow` ->
  `<environment-prefix>/share/afterglow/kolla/ansible/roles/afterglow`.
- Verified root-package roles under `$KOLLA_DIR/ansible/roles/`: `drover`
  (via `drover==0.2.25`), `lumen` (via `lumen==0.3.1`), `waygate`
  (via `waygate==0.2.0`), and `palimpsest` (via
  `palimpsest-client==0.3.3` from PyPI). Installer validates non-symlink role paths and
  required lifecycle files, and refuses a leftover retired `palimpsest-local`
  distribution that shares the Palimpsest role files.
- Stable aggregate-playbook link: `$KOLLA_DIR/ansible/afterglow-site.yml` ->
  `<environment-prefix>/share/afterglow/kolla/site.yml`.
- Marker-delimited imports in `$KOLLA_DIR/ansible/site.yml` and
  `$KOLLA_DIR/ansible/kolla-host.yml`.
- Default inventory link:
  `/etc/kolla/ansible/inventory/all-in-one` -> `/etc/kolla/multinode`.
- Inventory-variable directory links:
  `/etc/kolla/ansible/inventory/{group_vars,host_vars}` when their
  `/etc/kolla/{group_vars,host_vars}` sources exist.
- `globals.d` links:
  `90-openstack-afterglow-globals.yml` and
  `91-openstack-afterglow-secrets.yml`.
- An exact legacy duplicate of plugin globals is removed from stock
  `globals.yml` only after a parsed-mapping equality check; the original is
  retained as `globals.yml.before-afterglow-dedup`.

*Safety Check*: If any managed target conflicts or either playbook marker is
unexpected, `install.sh` aborts rather than replacing it.

The `afterglow-kolla` root distribution owns the private asset tree, not the
stable Kolla paths. Installing or upgrading its wheel therefore does not write
through a legacy checkout symlink. The installer validates installed distribution
ownership and non-symlink private assets before registering links. It preflights
both Afterglow links before changing either; only an exact known legacy target
is eligible for migration, as described below. Unrelated links and real files or
directories are refused, not overwritten. Packaging and registration do not run
Ansible, change deployed containers, or establish production deployment.

---

## Operator Environment & Package Setup

The root **`afterglow-kolla`** distribution owns the Afterglow role, aggregate
playbook, helpers, samples and installer under
`<environment-prefix>/share/afterglow/kolla`. It is deployment tooling/data, not
the separate `afterglow-api` backend distribution, and requires Python **3.11+**.
Add a reviewed immutable Git tag that contains this package to the existing Kolla
operator project (replace `X.Y.Z` only after such a tag exists):

```bash
cd /etc/kolla
uv add --no-sync --tag X.Y.Z \
  "afterglow-kolla @ git+https://github.com/openstack-afterglow/openstack-afterglow.git"
# Review pyproject.toml and uv.lock changes before synchronizing.
UV_PROJECT_ENVIRONMENT=/etc/kolla/.venv uv sync --locked --inexact --no-install-project
```

For unreleased review, use a local source checkout or reviewed wheel instead:

```bash
uv pip install --python /etc/kolla/.venv/bin/python \
  --reinstall-package afterglow-kolla /absolute/path/to/afterglow
# Or install a wheel you have built/reviewed; X.Y.Z is its actual version.
uv pip install --python /etc/kolla/.venv/bin/python \
  --reinstall-package afterglow-kolla \
  /absolute/path/to/afterglow_kolla-X.Y.Z-py3-none-any.whl
```

Keep `--reinstall-package afterglow-kolla` when updating reviewed local
artifacts, including same-version wheels. It forces package reinstallation and
refreshes that package's cache rather than relying on an already-installed version.

**PyPI name collision:** `afterglow` is an unrelated public-index distribution.
Do not use `pip install afterglow`, `pip install -U afterglow`, or the equivalent
`uv` commands for this integration. The distribution name is
`afterglow-kolla`; its private asset directory intentionally remains
`share/afterglow/kolla`. The root package ships in immutable Afterglow release
tags; PyPI publication is not required.

`pip` can install the same explicit artifacts with the Kolla interpreter:

```bash
/etc/kolla/.venv/bin/python -m pip install --force-reinstall --no-deps \
  /absolute/path/to/afterglow_kolla-X.Y.Z-py3-none-any.whl
# A reviewed non-editable source path may replace the wheel path.
```

#### Retired distribution migration

If this environment has the earlier **`openstack-afterglow` distribution**
installed, remove it **before** installing `afterglow-kolla`:

```bash
uv pip uninstall --python /etc/kolla/.venv/bin/python openstack-afterglow
# Then install the reviewed afterglow-kolla source/wheel using the commands above.
# pip alternative: /etc/kolla/.venv/bin/python -m pip uninstall openstack-afterglow
```

Both names own the same private `share/afterglow/kolla` files. They must not
coexist: uninstalling the retired distribution after installing the new one can
delete the new assets. If both names were already installed, uninstall the old
name first, then **reinstall** `afterglow-kolla` from the reviewed artifact.
The installer refuses the retired distribution's remaining metadata. Do not
run Kolla between removal and reinstallation/registration; existing package
links can temporarily dangle. Preserve operator configuration and source
checkouts: removing package metadata/files is not permission to delete a legacy
checkout or unrelated assets. A checkout link alone does not mean that the old
distribution is installed. No production package migration is claimed here.

`deploy/kolla/operator/pyproject.toml` is a separate dependency-only `uv` manifest
for `kolla-ansible` and four sibling root service distributions:

- **`drover==0.2.25`** owns the `drover` role.
- **`lumen==0.3.1`** owns the `lumen` role.
- **`waygate==0.2.0`** owns the `waygate` role.
- **`palimpsest-client==0.3.3` from PyPI** owns the `palimpsest` role (renamed from
  `palimpsest-local` in 0.2.3; see the operator README for migration).

The operator manifest and Afterglow deployment-assets package require Python
3.11+. Sibling services use their root distributions, not separate sibling
`*-kolla` packages; `afterglow-kolla` is the Afterglow deployment-assets package.
There are no `subdirectory = "deploy/kolla"` sources, and no plugin role becomes
a Kolla default dependency merely by being installed. The operator manifest/lock
does **not** include `afterglow-kolla`; the explicit install above is required.
The existing sibling pins remain **unpromoted by this packaging change**. Do not
treat them as the latest released roles or as approval to synchronize production.

Palimpsest's exact PyPI requirement and wheel/sdist hashes are recorded in the
operator manifest/lock, without a Palimpsest Git source. The other root package
promotions remain bound to immutable `X.Y.Z` tags (historical `vX.Y.Z` is also accepted) and resolved commits.
Frozen synchronization installs that reviewed artifact set; branches, bare Git
URLs, mutable `latest` labels and tag rewrites are prohibited for Git sources.
The scheduled workflow covers only the three Git-sourced roots. Palimpsest
version/hashes and packaged role bytes require a separately reviewed PyPI update.

### 1. Legacy Symlink Migration

#### Afterglow role and aggregate playbook

After installing the root package, the installer can migrate only these exact
legacy link texts:

- `$KOLLA_DIR/ansible/roles/afterglow` ->
  `$AFTERGLOW_REPO_DIR/deploy/kolla/ansible/roles/afterglow`
- `$KOLLA_DIR/ansible/afterglow-site.yml` ->
  `$AFTERGLOW_REPO_DIR/deploy/kolla/site.yml`

When both links come from one old checkout, provide its **absolute path**:

```bash
AFTERGLOW_REPO_DIR=/absolute/path/to/the/legacy/afterglow \
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash /etc/kolla/.venv/share/afterglow/kolla/install.sh
```

`AFTERGLOW_REPO_DIR` authorizes recognition of those old links; it does not select
the assets to install. New targets always come from the installed
`afterglow-kolla` distribution. A checkout's `deploy/kolla/install.sh`
defaults this value to its own checkout; set it explicitly if the old checkout
differs. Missing or different legacy target text is not guessed or canonicalized
to authorize replacement. Existing exact package links are retained, including
on repeat runs. The old checkout's files are not modified.

If the role and aggregate playbook point to **different old checkouts**, use
their separately inspected, complete absolute `readlink` texts instead:

```bash
AFTERGLOW_LEGACY_ROLE_TARGET=/absolute/old-role-checkout/deploy/kolla/ansible/roles/afterglow \
AFTERGLOW_LEGACY_SITE_TARGET=/absolute/old-site-checkout/deploy/kolla/site.yml \
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash /etc/kolla/.venv/share/afterglow/kolla/install.sh
```

Each explicit target overrides the corresponding `AFTERGLOW_REPO_DIR` fallback.
It authorizes only an exact link-text match, not a directory search or source
selection. Inspect both live links before choosing the values; do not derive
one checkout root from the other. Both destinations are preflighted before
either is changed; real files/directories and unrelated links remain refused.

#### Retired sibling-role checkout links

If an older installation linked a sibling role to a known legacy Afterglow
checkout, remove only an **exact** match. Replace the placeholder with that
checkout's absolute path. A missing/relative checkout path is refused before the
loop; an unexpected role link is left untouched and stops further removals:

```bash
legacy_afterglow_checkout=/absolute/path/to/the/legacy/afterglow
[[ "$legacy_afterglow_checkout" = /* && -d "$legacy_afterglow_checkout/deploy/kolla" ]] || {
  echo "Set legacy_afterglow_checkout to the known absolute Afterglow checkout." >&2
  exit 1
}

for role in drover lumen waygate palimpsest; do
  role_target="/etc/kolla/.venv/share/kolla-ansible/ansible/roles/$role"
  expected_target="$legacy_afterglow_checkout/deploy/kolla/ansible/roles/$role"
  if [[ -L "$role_target" ]]; then
    actual_target=$(readlink "$role_target" || true)
    if [[ "$actual_target" != "$expected_target" ]]; then
      echo "Refusing to remove unexpected $role_target -> $actual_target" >&2
      exit 1
    fi
    rm -- "$role_target"
    echo "Removed legacy $role symlink ($actual_target)"
  fi
done
```

### 2. Promote and Sync the Operator Dependencies

Do not make a Kolla control node discover a remote "latest" release at install
time. Review and merge the exact operator manifest/lock update first. For the
three Git-sourced siblings, the scheduled `promote-kolla-role-tags` workflow
records eligible immutable tags. For Palimpsest, pin the published PyPI version
and preserve all unrelated package resolutions.

Then, from the promoted checkout:

```bash
cd deploy/kolla/operator
UV_PROJECT_ENVIRONMENT=/etc/kolla/.venv uv sync --locked --inexact --no-install-project
```

`--no-install-project` is required: the operator manifest has dependencies but
no application package. `--inexact` preserves unrelated packages in the Kolla
environment. `--locked` asserts that `pyproject.toml` matches `uv.lock` and fails
if the manifest was edited without relocking, ensuring every controller installs
the exact reviewed commits.

### 3. Installation & Registration Order

1. **Sync reviewed sibling root packages** with the explicit-environment command above.
2. **Install `afterglow-kolla` explicitly** from the reviewed source or wheel
   into the same Python 3.11+ environment.
3. **Configure operator variables** in `/etc/kolla/config/afterglow/globals.yml`
   and `secrets.yml`, preserving existing values.
4. **Run the installed integration installer** with the exact legacy
   `AFTERGLOW_REPO_DIR` only when needed.

The installer validates that `$ROLES_DIR/{drover,lumen,waygate,palimpsest}` are
package-owned directories (not symlinks), registers stable links to the private
Afterglow package assets, and appends the `afterglow-site.yml` import to stock
`site.yml`. Set `AFTERGLOW_OPERATOR_LOCK` to the exact reviewed `uv.lock` used
to sync that Kolla environment. The bundled snapshot can be older and is never
selected automatically. This does not install packages or promote pins.
No production synchronization or deployment is performed by this source change.

---

## Configuration Setup

1. **Create Plugin Configuration Root**:
   ```bash
   sudo install -d -m 0700 -o "$(id -un)" -g "$(id -gn)" \
     /etc/kolla/config/afterglow
   ```
2. **Create Globals (`/etc/kolla/config/afterglow/globals.yml`, mode `0640`)**:
   ```bash
   sudo install -m 0640 -o "$(id -un)" -g "$(id -gn)" \
     /etc/kolla/.venv/share/afterglow/kolla/globals.afterglow.sample.yml \
     /etc/kolla/config/afterglow/globals.yml
   ```
   Customize the installed file for the deployment.
3. **Create Secrets (`/etc/kolla/config/afterglow/secrets.yml`, mode `0600`)**:
   ```bash
   sudo install -m 0600 -o "$(id -un)" -g "$(id -gn)" \
     /etc/kolla/.venv/share/afterglow/kolla/passwords.afterglow.additions.yml \
     /etc/kolla/config/afterglow/secrets.yml
   ```
   Populate generated 64-hex keys and database/Keystone passwords without
   printing or committing them.

   To enable signed Afterglow ingress, run the packaged initializer as the
   deployment user against the **real** private file, not its `globals.d` link.
   This is also the update step for an existing secrets file without the key:

   ```bash
   /etc/kolla/.venv/bin/python \
     /etc/kolla/.venv/share/afterglow/kolla/operator/afterglow_kolla_operator/generate_ingress_secret.py \
     /etc/kolla/config/afterglow/secrets.yml
   ```

   The initializer appends a random 64-hex value if
   `lumen_afterglow_ingress_secret` is absent, or replaces a simple top-level
   null entry. It leaves other bytes, including comments and inline Vault
   values, untouched. If the edit cannot preserve the mapping, set the key
   manually in the protected file. The initializer refuses to write if the key
   already has a non-null value, including an explicitly empty (`""`) value.
   It never prints credentials. Do not reinstall the sample over an existing file.
   Publish this one variable from the protected plugin secrets file, not from
   inventory, stock passwords, or service-specific overrides. The Afterglow
   role writes `[services] lumen_ingress_secret` in private backend TOML; the
   compatible package-owned Lumen role sets `LUMEN_AFTERGLOW_INGRESS_SECRET`
   for its API. Verify both deployed versions support the contract before
   enabling it. Nonempty values must be at least 32 UTF-8 bytes. Leaving it
   unset or explicitly empty disables signing.

These two files are sufficient for a normal deployment. The role derives the
service topology and required runtime values from Kolla plus the plugin
globals/secrets, then generates and mounts the configuration needed by each
Afterglow process. A separate operator TOML is optional.
On the Kolla deployment host, `/etc/kolla/config/afterglow` is the single
plugin input root: `globals.yml` and `secrets.yml` sit at its top level, while
`backend/` and `frontend/` hold the optional operator TOML inputs described
below. On each Afterglow target host, the role separately renders runtime
layers under `/etc/kolla/config/afterglow/generated/`; do not copy the
deployment-host variable files to target hosts.


### Optional Detailed Afterglow Configuration

To preserve selected values across native globals/passwords regeneration, place
a sparse backend TOML at `/etc/kolla/config/afterglow/backend/afterglow.conf` on
the Kolla deployment host. Exact keys in this trusted file override generated
defaults, including OpenStack/database/cache credentials, service switches and
public URLs. Omitted keys continue to follow current native inputs. Keep it outside
the repository and Kolla globals files, mode `0600`:

```bash
# The Kolla deployment user must be able to read this 0600 source file.
sudo install -d -m 0700 -o "$(id -un)" -g "$(id -gn)" \
  /etc/kolla/config/afterglow/backend /etc/kolla/config/afterglow/frontend
sudo install -m 0600 -o "$(id -un)" -g "$(id -gn)" ./afterglow.conf \
  /etc/kolla/config/afterglow/backend/afterglow.conf
```

An optional `/etc/kolla/config/afterglow/frontend/afterglow.conf` supplies
additional browser-safe values. Both default source files are discovered by
existence; no globals override is required. Override
`afterglow_operator_config_source` or
`afterglow_operator_frontend_config_source` only when an input lives elsewhere.
Missing inputs leave the regenerated native defaults unchanged. A backend key
explicitly set to `false`, `0`, `""`, or an array replaces that generated value;
arrays are replaced, not appended. Removing a key restores the newly generated
native value on the next run.
The shared `lumen_afterglow_ingress_secret` is an exception: do not put a
different `[services].lumen_ingress_secret` in the operator TOML. The role
rejects a conflicting override before writing generated configuration.

The role parses both original TOML sources before replacing any runtime output.
It removes the obsolete `[builder].ssh_private_key` from the private merged result
without modifying the original source. It uses no secret-bearing staging files.
Domain identity-provider client secrets are not part of this TOML flow: domain
managers store them write-only and encrypted in the Afterglow database. The frontend source is
projected through the same closed browser-safe allowlist as the final frontend
configuration. Raw operator files are never mounted into containers.

Set `afterglow_ceph_monitors` in `globals.yml` from the `mon_host` value in
the deployed `/etc/kolla/config/ceph/ceph.conf`; this value is required by the
Afterglow precheck and generated native defaults unless explicitly overridden.

The role writes process-specific runtime artifacts under
`/etc/kolla/config/afterglow/generated`:

1. private `afterglow.generated.conf`: current native globals/passwords defaults
   recursively merged with the explicit backend operator TOML;
2. public `afterglow.frontend.generated.conf`: that effective backend configuration
   plus the optional frontend source, projected through the closed public allowlist.

The API, Notion worker, database bootstrap and policy-seed job mount only the
same effective private file at `/app/afterglow.conf`. Config-owned environment
variables and the former final Kolla override layer no longer undo operator keys.
Bootstrap and seed use the effective database URL. Native database provisioning
only manages a selected MySQL/MariaDB URL on the configured native endpoint;
external database URLs do not create a native schema or user.

The frontend mounts only its public projection. Its independent allowlist includes
branding, refresh interval, public API/UI origins, service flags and public
S3/Grafana/chat/MCP origins, never credentials. Frontend `ORIGIN` and
`PUBLIC_API_BASE` follow this effective public projection; the optional frontend
source can override only allowlisted keys. Server-only traffic ingestion credentials
stay in the private backend result and private frontend environment, never a public
service map or projection. All secret-bearing Ansible inputs/results use `no_log`.

The Cloud Shell defaults are `ghcr.io/openstack-afterglow/openstack-client:slim`,
empty `image_pull_policy`, and empty `registry_id`. When Cloud Shell is enabled,
the role resolves its effective selected default tag through the canonical image
resolver before immutable-digest and native Zun/security checks. Explicit image
pins remain authoritative; a different unpinned version tag does not bypass the
immutable-image requirement. Re-merging after native project/share discovery
retains the digest only for the same selected effective image input.

#### Offline country MMDB and observation settings

Provision a **complete offline DB-IP country IPv4/IPv6 MMDB** on the deployment host. The role does not download databases or perform runtime external IP lookups. Record provider release, source URL, license/attribution and SHA-256 of the **uncompressed database**, not its archive. [DB-IP Lite](https://db-ip.com/db/download/ip-to-country-lite) requires results-page attribution: `IP Geolocation by DB-IP (https://db-ip.com), CC BY 4.0`. The locally qualified October2026 database is 8,348,509bytes with SHA-256 `dbd70ccfa2a13627eaf4913d19920a1a229f1b3c5439ac01c509995b6364202a` and metadata version `2026-10-01`. This is not a deployed configuration or a pin for a later release.

| Exact current Kolla variable | Input/default and effect |
|---|---|
| `afterglow_traffic_analytics_geoip_mmdb_source` | Empty; absolute, readable, regular, nonsymlink deployment-host source |
| `afterglow_traffic_analytics_geoip_mmdb_sha256` | Empty; reviewed lowercase64hex database pin, required together with source |
| `afterglow_traffic_analytics_geoip_mmdb_runtime_path` | `{{ afterglow_runtime_config_dir }}/traffic-country.mmdb`, target-host root-owned0644 copy |
| `afterglow_traffic_analytics_geoip_mmdb_path` | `/etc/afterglow/geoip/country.mmdb`, backend read-only mount and final `[traffic_analytics].geoip_mmdb` |
| `afterglow_traffic_analytics_ingest_url` / `afterglow_traffic_analytics_ingest_key` | Generated defaults for protected `[traffic_analytics].frontend_ingest_url` / `frontend_ingest_key`; explicit operator TOML wins, including an empty URL. Match backend `frontend_ingest_key` |
| `afterglow_traffic_analytics_peer_is_socket` | Generated `peer_is_socket` default `true`; effective TOML drives frontend `TRAFFIC_ANALYTICS_PEER_IS_SOCKET`, including explicit `false`. Keep `ADDRESS_HEADER` unset |

`tasks/config.yml` requires a complete source/pin pair, absolute paths, a regular nonsymlink readable file with0<size≤64MiB and matching checksum before copying. `tasks/start.yml` independently rechecks the installed file/pin before startup; source path, reviewed pin and installed checksum participate in restart identity. Bad input must not restart serving containers into a falsely configured state. With no provisioned source the final layer omits the MMDB key, preserving a separately managed operator path; a TOML path alone does not provision a file. All replicas need the same dataset; replacement requires process rollout/restart. For Compose's `TRAFFIC_ANALYTICS_GEOIP_MMDB_FILE` mount and Helm's `trafficAnalytics.geoipExistingClaim` + `geoipMmdb=/etc/afterglow/geoip/country.mmdb` existing-PVC contract, see [the deployment guide](../../docs/deployment.md#트래픽-분석-설정).

Use protected backend operator TOML for `enabled`, `retention_days`, `site_country`, `cluster_cidrs`, `backend_trusted_proxy_cidrs`, and `frontend_trusted_proxy_cidrs` in `[traffic_analytics]`. The three canonical CIDR arrays are independent analytics scopes (128 each, no `/0`). Only verified cluster addresses are internal; global noncluster addresses may be external; others remain unknown. Do not infer origin from route, UA, private-address status or ingress path. Preserve `afterglow_backend_forwarded_allow_ips`/`FORWARDED_ALLOW_IPS` and existing session/rate-limit semantics. The frontend sends bounded schema-v2 socket-peer evidence, not a trusted client-IP alias; `ADDRESS_HEADER`/`XFF_DEPTH` must not replace this provenance.

The backend loader excludes only `frontend_ingest_url` and `peer_is_socket` from its strict analytics model; they configure the frontend process, not backend address authority. Other unknown or obsolete analytics keys still fail validation. This protected-TOML handoff does not replace launcher-owned `FORWARDED_ALLOW_IPS` or alter its unset default.

Keep existing HMAC/writer keys in backend-only protected TOML/Secret (`TRAFFIC_ANALYTICS__HMAC_KEY`, `TRAFFIC_ANALYTICS__FRONTEND_INGEST_KEY`); only the writer is shared with the frontend server. Observer identities may include canonical `addresses` (32 per host, unique owner) in `MONITORING_INFRASTRUCTURE_TOPOLOGY_OBSERVERS`. Tokens/fabric credentials never belong in frontend projection, public ConfigMaps, argv or logs.

Switch collection uses typed `[monitoring.infrastructure_fabric]`, not a new freshness key on `[monitoring]`. Set positive monotonic `revision` for configured targets and increment it for every source/config/credential change, including disable. Defaults: `poll_interval_seconds=10`, `freshness_seconds=30`, `timeout_seconds=2`, `retries=1`, `concurrency=4`, `poll_budget_seconds=30`, `max_ports=256`, `max_neighbors=256`, `max_varbinds=16384`, `retention_seconds=3600`. Backend-only `MONITORING_INFRASTRUCTURE_FABRIC__TARGETS` is a JSON array, or use0600 operator TOML: each target needs `id`, `name`, expected `chassis_id`, literal `management_ip`, `username`, protected `auth_key`/`priv_key`; optional `port=161`, `auth_protocol=sha256`, `priv_protocol=aes128`, `context_name=""`. It makes read-only SNMPv3 authPriv GET/GETBULK requests to exact endpoints; LLDP advertisements grant no polling authority. Restoring old settings on the new binary requires a **higher**, not older, revision.

Kolla does not install/start node collectors, receive-only LLDP tooling or observer drop-ins. Approved installation, protected root-owned source/config ancestry, distro BCC/matching headers (`BCC_KERNEL_SOURCE=/usr/src/linux-headers-%v`), CAP_BPF+CAP_NET_RAW-only loader, exact0640 read-only handoff and zero-capability observer are specified in [the runbook](../../docs/deployment.md#별도-승인된-passive-flow-collector-설치). No NIC/TC/XDP/qdisc/route/firewall/offload edits are authorized. Linux skb counts, physical switch-port counters, NIC totals, TCP and LLDP are separate evidence; first/reset/stale/error/overflow is not0.

**Migration/rolling order:** protect private inputs/generated layers, image digests, dataset/pin, units/config and existing Redis/key state. Remove obsolete `geoip_csv`/`trust_frontend_client_address` from **every active base/override** and retire `afterglow_traffic_analytics_trust_client_address`/`TRAFFIC_ANALYTICS_TRUST_CLIENT_ADDRESS`; `extra="forbid"` rejects old keys, and later overlays cannot delete them. Run approved Afterglow-only genconfig→pull→prechecks, then controller-by-controller reconfigure with new factory/config. Update backend readers/writers before frontend schema-v2 reporting, then observer/collector input after fresh protected handoff. Do not claim complete origin coverage during mixed backend versions. This feature adds **no SQL migration** and does not change historical1.30.x SQL prerequisites. Preserve Redis DB/namespace, hourly/HLL/dedupe history and existing keys; old buckets remain `legacy_unclassified`.

**Rollback:** stop/disable new collectors first; restore observer options/drop-ins and compatible frontend reporter (or stop reporting), then restore exact old backend image **with old TOML/env/launcher and MMDB bytes/pin**. Image-only downgrade with new-only keys is unsafe. Do not flush Redis, rotate keys, delete volumes or change system Python/networking. Production mixed-version/restore acceptance remains unqualified. Authorized management reachability/jump path, read-only SNMPv3 view and actual operator0600 credential-file location are still missing; physical-switch counters/port mapping and current-feature production acceptance depend on those inputs. Preserve deployed1.30.x receipts as historical evidence.


#### Application-only debug diagnostics

The generated base provides `[DEFAULT]` / `debug = false`. To enable diagnostics,
add this partial TOML to the private backend operator source described above:

```toml
[DEFAULT]
debug = true

[logging]
log_level = "INFO"
```

Use exact, unquoted lowercase TOML `true` / `false`; `True` / `False` is invalid.
The sanitizer validates before copying and never silently rewrites invalid
booleans. Missing `[DEFAULT]` or `debug` remains compatible with default `false`.
The sanitized backend operator layer preserves the value, and the final Kolla
overlay intentionally does not reassert it. The frontend public allowlist omits
`DEFAULT` and logging settings; no browser debug toggle is added. No new Kolla
globals variable or container `DEBUG` default is needed.

An explicitly injected backend process `DEBUG=true` / `DEBUG=false` takes
precedence over TOML, including disabling a TOML `true`. A deployment-host shell
variable alone is not container injection. Debug enables only the `app` logger
namespace; `[logging].log_level` / `LOG_LEVEL` retains root/dependency control,
and protected HTTP/SDK/SQL/access loggers remain WARNING-clamped. Both output
handlers also reject propagated DEBUG/INFO records from these namespaces even
when a descendant explicitly enables DEBUG. Debug does not enable HTML tracebacks,
HTTP wire logging, authentication/authorization bypass,
insecure mode or secret output. Diagnostics are bounded route/outcome/source
metadata; request path values, queries, headers, bodies, cookies, exception text,
source lines, locals and chained causes are excluded. Sensitive keys and recognized
credential patterns are masked in full. Text secret assignments (including `key`,
`cephx_key`, `kube_config`, API-key/authorization variants, headers and bodies) redact
the remainder: spaces, nested JSON, escaped quotes and multiline values provide no
trusted boundary. Keep safe structure in bounded extra metadata, not string dumps.
Callers must log static events and bounded, code-owned metadata: heuristic text
masking is defense-in-depth, not permission to log arbitrary user text or full
request/response/configuration dumps. Opaque non-string messages, dictionary/extra
keys and builtin subclasses are omitted without invoking their representation;
extras exceeding the nesting limit are redacted. Reconfigure/restart the affected
consumers to apply the change.
See [the deployment guide](../../docs/en/deployment.md#application-diagnostics-defaultdebug)
for the other generation paths and precedence details.
### Palimpsest Hub endpoint and HAProxy routing

Use one trusted HTTPS origin for the Hub catalog endpoint, HAProxy hostname and
Afterglow package transport in `/etc/kolla/config/afterglow/globals.yml`:

Configure the BFF integration below. For public routing, copy the complete
guarded Palimpsest block from `globals.afterglow.sample.yml`.
`afterglow_service_palimpsest_enabled` defaults to `enable_palimpsest`, so a
Kolla deployment that runs Palimpsest also turns on the dashboard integration;
set it to `false` explicitly to keep the integration hidden.

```yaml
palimpsest_public_endpoint_url: "https://palimpsest.dmslab.re.kr"
```

The sample derives `palimpsest_public_haproxy_fqdn` only from a valid HTTPS
origin, and its explicit exposure setting enables routing only when the URL
exactly matches that hostname (with an optional trailing slash). Invalid
origins and mismatched overrides therefore disable the sample's public map
even with the pinned 0.2.3 role. That older role does not provide the newer
HAProxy-only origin assertion; do not replace the sample predicate with an
unconditional `true` and assume that assertion exists.
The exposure toggle remains opt-in. Existing DNS, external HAProxy TLS and a
certificate covering the hostname are operator prerequisites, not created here.

Afterglow's `afterglow_service_palimpsest_internal_url` defaults to an explicitly
configured `palimpsest_public_endpoint_url`. When the integration is enabled and
this value is nonempty, both generated `[services]` layers emit
`palimpsest_internal_url`. A separate trusted HTTPS BFF endpoint can override
`afterglow_service_palimpsest_internal_url`. When it is empty or no Hub URL is
supplied, the role omits this key and preserves the detailed backend operator
TOML; it never invents an HTTP VIP or catalog fallback. A selected nonempty
Kolla URL wins over detailed TOML. An explicit `SERVICE_PALIMPSEST_INTERNAL_URL`
environment variable still wins at application load time.

Install the reviewed Afterglow role and, for hostname derivation without the
sample expression, the updated independently packaged Palimpsest role. Then
apply through the normal scoped command:

```bash
kolla-ansible reconfigure -i multinode --tags palimpsest,afterglow
```

Keep published API/worker image pins and the Hub volume intact. Routing does not
upgrade Hub APIs: native project packages require a compatible Hub serving
`/v1/projects/current`; legacy Hub 0.2.1 returns 404 even with working HAProxy.
Package public authority (`palimpsest_package_public_origin`, often the Afterglow
key-gateway origin), reader identity and protected IDs remain separate Hub inputs.
Verify the generated backend URL, TLS from each backend host, and authenticated
package context. `/v1/health` alone is not package acceptance.


### Kolla Shared Connection Inputs

Do not duplicate Kolla control-plane topology or administrative credentials in
the plugin files. Each service derives its MariaDB host, port, administrative
user, and administrative password from Kolla's `database_address`,
`database_port`, `database_user`, and `database_password`. The plugin secrets
file contains only each service's own schema-user password.

**Afterglow database login and password rotation.** `deploy`, `reconfigure` and
`upgrade` first try the configured Afterglow service
login through the service address (`afterglow_database_address`, normally the
ProxySQL VIP). If it works, nothing changes; `deploy` still re-applies the
MariaDB grants. If it does not work (first install, or a new
`afterglow_database_password` in `passwords.yml` and
`/etc/kolla/config/afterglow/secrets.yml`), the role, before bootstrap and the
container restart:

1. refuses unless every `loadbalancer` host is in the play and the password
   matches `^[A-Za-z0-9._~+=-]+$`;
2. checks the administrative login at `afterglow_database_admin_address`
   (default: the service address) and refuses with a clear message when it
   cannot connect;
3. sets the MariaDB account (`update_password: always`);
4. renders `/etc/kolla/proxysql/users/afterglow.yaml` from
   `afterglow_database_shard` and loads the password into every running
   ProxySQL (`LOAD MYSQL USERS TO RUNTIME`, `SAVE MYSQL USERS TO DISK`) without
   restarting it; an existing row keeps its hostgroup;
5. requires the new login to work through the service address.

ProxySQL routes only the accounts in `users/`. When the VIP does not route the
administrative account (`database_user`), set `afterglow_database_admin_address`
to a MariaDB node. Rotate with one run over the whole Afterglow group, for example
`kolla-ansible reconfigure -i multinode --limit control --tags afterglow`.
Containers that still hold the previous password fail new connections until
that run restarts them. A single-controller `--limit` run with a changed password
stops before any change.

Afterglow derives its Valkey credentials and DB index from
`valkey_master_password` and `afterglow_redis_db_index`, then derives the
Sentinel monitor name, port, and complete host list from
`valkey_sentinel_monitor_name`, `valkey_sentinel_port`, and every member of
Kolla's `valkey` group. The generated `redis_url` remains the source of
username, password, and DB selection; its first-controller hostname is only a
seed value when Sentinel mode is enabled. Runtime reads and writes resolve the
current master through Sentinel, so a Kolla promotion does not require an
Afterglow reconfigure.

Other plugin services keep the Valkey connection behavior implemented by their
own roles. All plugin paths reuse Kolla's password file and create no separate
Redis container. A full or Valkey-tagged Kolla deployment
(`enable_valkey: "yes"`) must establish server and Sentinel state before
plugin-only tagged operations.

Runtime OpenStack settings use Kolla's `keystone_internal_url`, project/user
domain, region, and internal interface variables. Kolla's `openstack_auth`
provisions service projects/users; the matching runtime service-user passwords
remain in `/etc/kolla/config/afterglow/secrets.yml`. This follows the internal
Keystone configuration pattern used by Nova and Glance.
Secrets remain in `/etc/kolla/config/afterglow/secrets.yml`; do not put them in
`globals.yml` or commit the operator file.

`[builder].ssh_private_key` in legacy configuration files is not a supported
runtime setting and is deliberately not transferred. Provision a builder key
only through a future declared secret mount that is consumed by the runtime.
`config.gpu.toml` is also not copied independently; place its supported
settings in the operator TOML file until that file has an explicit handoff.

Re-run Afterglow with the standard Kolla command after changing globals,
secrets, or the optional operator file. All generated and imported
configuration artifacts participate in the container configuration hash, so
the affected processes are recreated with the updated settings:

```bash
cd /etc/kolla
kolla-ansible reconfigure --tags afterglow
```

### Afterglow Public Frontend Endpoint

Set `afterglow_public_endpoint_url` to the browser-facing HTTP(S) origin without a path. The role renders it into the frontend `ORIGIN`, backend CORS origin, frontend base URL, OAuth callback, and instance-health callback base. The DMSLab configuration uses `https://cloud.dmslab.re.kr`.

`afterglow_public_api_base` is the browser API origin. DMSLab's ingress routes `https://cloud.dmslab.re.kr/api/v1` to the backend, so it uses the same HTTPS origin and avoids mixed-content requests.

### Global Cloud Shell

Cloud Shell is a Zun workload in an operator-owned dedicated project, not a long-running Kolla container. Prepare one exact project. Empty `afterglow_cloud_shell_network_id` reuses the dedicated project's existing default-network policy; explicit IDs must be owned and the selected network needs subnet/external connectivity. Resolve one exact project-owned security group whose **observed rules are egress-only, without remote-group/address-group grants**. A self-ingress `default` group is rejected; the role does not rewrite its rules. The backend performs this rule admission before home creation.

Required plugin globals:

```yaml
afterglow_service_zun_enabled: true
afterglow_service_cloud_shell_enabled: true
afterglow_cloud_shell_project_name: "afterglow-cloud-shell"
afterglow_cloud_shell_project_id: "<dedicated-project-uuid>"
afterglow_cloud_shell_image: "ghcr.io/openstack-afterglow/openstack-client@sha256:<64-hex-digest>"
afterglow_cloud_shell_image_pull_policy: "" # Zun default, or admin-only always/ifnotpresent/never
afterglow_cloud_shell_registry_id: "" # Private registry UUID in the dedicated project
afterglow_cloud_shell_network_id: ""  # optional: empty uses the dedicated project's default network
afterglow_cloud_shell_security_group: "cloud-shell-egress-only"
afterglow_cloud_shell_auth_url: "https://keystone.example.com:5000/v3"
afterglow_cloud_shell_zun_websocket_origin: "wss://zun.example.com"
afterglow_cloud_shell_volume_type: "ceph"
afterglow_cloud_shell_blocked_cidrs: ["169.254.169.254/32", "fd00:ec2::254/128", "fe80::a9fe:a9fe/128"] # add actual management networks; match every native compute
```

Stock Kolla must also enable `enable_zun`, `enable_kuryr`, `enable_etcd`, `docker_configure_for_zun`, `containerd_configure_for_zun`, and `zun_configure_for_cinder_ceph`, with at least one host in `zun-compute`. The Cloud Shell image must be an immutable multi-architecture manifest digest accessible from every Zun compute host. The Zun API must support container microversion 1.36, and zun-compute must be able to attach Cinder (Ceph RBD) volumes and format them as ext4 on first mount.

The source image and its CLI/bootstrap validation are owned by [openstack-client](https://github.com/openstack-afterglow/openstack-client), not Afterglow's image matrix. `slim`/`latest` select Debian and `alpine` selects Alpine in development; production still requires a published manifest digest. Private GHCR pulls require a Zun registry credential with `read:packages` and its UUID above. The per-compute Docker login used for manifest prechecks is separate. Registry passwords/PATs do not belong in Afterglow globals or browser state. Keep the service disabled while an image or pull credential is unavailable; there is no fallback image.


`kolla-ansible prechecks -i multinode --tags afterglow` verifies that the dedicated project differs from the general Afterglow service project, that an explicit network belongs to it, that the security group resolves uniquely inside it by ID then name and belongs to it, that scoped Zun/Cinder calls succeed, and that every Zun compute can inspect the image. Keystone setup grants the existing Afterglow service user `admin` in the pre-created project; it does not provision the project or networking.

Static prechecks do not prove SG rules, Docker enforcement or fleet namespace isolation. Before enabling the stricter backend, qualify the pinned `services/zun-cloud-shell` build on **every eligible Zun compute** with the exact dedicated service project/user, digest-pinned static holder, host-shared lock path, effective root-owned privsep/rootwrap registration, and real Docker PID/sandbox visibility. The native driver owns pre-user CFS/memory/swap/PID/rootfs/tmpfs/log enforcement and metadata/operator-CIDR denial; the backend requires its exact runtime readback. An unpatched/unknown runtime cannot authorize a terminal. The monorepo verification Dockerfile is not a production Kolla Zun image, and this role does not install the native hook automatically. See the [native build and qualification contract](../../docs/deployment.md#native-buildhost-qualification).

Plan a coordinated cutover with new approvals disabled and existing sessions drained, then native compute qualification before backend/frontend admission. Preserve home volumes. The user runtime must retain the initial setuid bootstrap; do not apply holder-style cap-drop-ALL/no-new-privileges/nosuid container-wide to it. Storage I/O QoS, user namespace remapping, externally issued credentials and external ingress/WAF ticket logs remain separate operational boundaries.

Disable `afterglow_service_cloud_shell_enabled` before rollback. Wait through the maximum session/reconciliation window and verify no managed Zun containers remain. Persistent home volumes are deliberately retained until the operator applies an explicit backup/deletion policy; remove the role assignment and dedicated project only after that decision. See [`docs/deployment.md`](../../docs/deployment.md#전역-cloud-shell-선택-배포) for runtime settings, verification, and rollback order.

### Kolla External HAProxy Route

Set `afterglow_public_haproxy_enabled: true` and
`afterglow_public_haproxy_fqdn` to publish the configured hostname through
Kolla's existing external VIP/TLS frontend. The plugin owns the added HAProxy
fragment and map entry: `/api/`, exact `/mcp`, `/mcp/` descendants, and
`/.well-known/` discovery go to the API; every other path goes to the frontend.
`/mcpevil`, `/mcp-other`, and `/oauth/mcp/authorize` stay on the frontend.
It neither patches stock Kolla
templates nor changes Kolla's certificate, DNS, external VIP, or global config.

The Kolla external TLS certificate must cover the configured hostname.

For DMSLab personal/OAuth MCP, configure:

```yaml
afterglow_service_mcp_enabled: true
afterglow_mcp_public_url: "https://cloud.dmslab.re.kr/mcp"
```

The empty role default does not overwrite operator `[mcp].public_url`; a
nonempty override is projected into both backend and the public frontend
configuration. Explicit resource paths, including a dedicated-host root, are
preserved rather than receiving an extra `/api/v1/mcp`. The built-in HAProxy
fragment supports the canonical shared-host `/mcp`; an operator choosing an
arbitrary different resource path must supply matching ingress routing.
Deploy the matching role/config/router as well as the images. Verify public
protected-resource and authorization-server metadata, initialize and every
tools/list page without redirects, then issue one owned key and revoke it.
This is connectivity/visible-tool proof, not tools/call or provider proof.

### Drover, Waygate, and Lumen Public HAProxy Routes

Each service's `<service>-api` HAProxy entry stays internal (bound to the
internal VIP), so `<service>_internal_endpoint_url`/`<service>_admin_endpoint_url`
keep working unchanged. Set `drover_public_haproxy_enabled: true` /
`waygate_public_haproxy_enabled: true` / `lumen_public_haproxy_enabled: true`
with the matching `*_public_haproxy_fqdn` to add a second `<service>-public`
HAProxy entry that publishes the API directly on Kolla's external VIP/TLS
frontend (no loopback router is needed since each service exposes a single
API path). Disabling the toggle removes the plugin-owned `.cfg` fragment and
external-frontend-map entry on the next `reconfigure`. The Kolla external TLS
certificate must cover each enabled hostname.

Afterglow uses the existing `lumen_external_url` in Kolla globals to render the
dashboard CLI installers at backend startup. Set it to the public HTTPS Lumen
base without `/v1`, for example `https://lumen.dmslab.re.kr`. Operator TOML
`[services] lumen_external_url` can override the Kolla default. An empty value
disables automatic setup; the internal and Keystone endpoints are not fallbacks.

The public `/install/lumen.sh` and `/install/lumen.ps1` downloads reach the
frontend through Kolla's default router branch. That route forwards only to the
backend's `/api/v1/install/*` endpoints through `BACKEND_INTERNAL_ORIGIN`, so no
HAProxy rule is needed.

### Exact-Host External Frontend Override

Kolla's stock single external frontend (`haproxy_external_frontend.cfg.j2`) picks the
backend with `map_dom`, which matches by domain suffix. An apex entry such as the
Alertmanager hostname `dmslab.re.kr` then captures every public subdomain whose map
entry sits after it (the 2026-11-20 ingress incident). The stock template cannot be
configured to avoid this, so DMS Lab uses
[`config/haproxy/services.d/external-frontend.cfg`](config/haproxy/services.d/external-frontend.cfg),
a Jinja override that matches the complete hostname (`field(1,:)` plus `map_str`) and
falls back to `afterglow-public_back` when the Afterglow public route and frontend
are enabled.

Install it on the deployment host as
`/etc/kolla/config/haproxy/services.d/external-frontend.cfg`. Kolla's `loadbalancer`
config first renders the stock file and then copies every
`config/haproxy/services.d/*.cfg` over it under the same name, so the override wins
on every run. A check-mode (`-C -D`) run therefore reports the stock task as
`changed` while the override task is `ok`; that is an artifact of check mode, not a
pending change. The final file must be identical to the deployed one. Kolla restarts
HAProxy only when its compared configuration changes, which happens once after the
override or another `services.d` file really changes.

After editing the override, confirm on a controller that
`docker exec haproxy grep map_str /etc/haproxy/services.d/external-frontend.cfg`
matches and that every enabled public hostname still reaches its own backend.

### External TLS Certificate Renewal (graceful HAProxy reload)

The external certificate (`*.dmslab.re.kr`) is a Let's Encrypt lineage that
`certbot.timer` renews on the deployment host (DNS-01, 30 days before expiry, a new
key on every renewal because `reuse_key` is not set). Kolla copies
`/etc/kolla/certificates/haproxy.pem` into HAProxy only during a `loadbalancer`
reconfigure, which restarts HAProxy and Keepalived, so a renewal alone never reaches
the controllers.

[`operator/afterglow_kolla_operator/haproxy_cert_sync.py`](operator/afterglow_kolla_operator/haproxy_cert_sync.py)
closes the gap. It validates the lineage (key matches the leaf, ordered chain,
`dmslab.re.kr`, `cloud.dmslab.re.kr` and `palimpsest.dmslab.re.kr` covered, at least
14 days left) and writes `fullchain.pem` + `privkey.pem` to the operator copy. On every
`loadbalancer` host, the external VIP holder last, it replaces Kolla's source file
`/etc/kolla/haproxy/haproxy.pem` and the live file in the container, runs `haproxy -c`,
and sends `SIGUSR2` to the container (dumb-init forwards it to the HAProxy master), a
graceful master-worker reload. Kolla's stats socket is not admin level, so the runtime
API refuses `set ssl cert`. The master keeps the listening sockets, new connections go
to the new worker, and the old worker finishes established ones; the container is not
restarted and Keepalived is not touched. Stats counters restart with the new worker. A
failed configuration check stops before the signal, and a failed host stops the run
before the next host. It then checks for a new worker PID and the serial on each host
and through the VIP for `cloud.dmslab.re.kr` and `palimpsest.dmslab.re.kr`. Hosts already
serving the lineage are skipped. A lineage
inside the 14-day minimum fails the run, so a broken renewal shows up as a failed unit
about two weeks before expiry. The last result is in
`/var/lib/afterglow-haproxy-cert-sync/status.json`; replaced files are kept under
`backups/` there and as `/etc/kolla/haproxy/.haproxy.pem.prev` on each controller.

Install on the deployment host from the reviewed release share directory
(`S=/etc/kolla/.venv/share/afterglow/kolla/operator/afterglow_kolla_operator`, or the
same path in a checkout):

```bash
sudo install -D -m 0755 "$S/haproxy_cert_sync.py" /usr/local/libexec/afterglow/haproxy_cert_sync.py
sudo install -m 0644 "$S/systemd/afterglow-haproxy-cert-sync.service" "$S/systemd/afterglow-haproxy-cert-sync.timer" /etc/systemd/system/
sudo install -m 0755 "$S/systemd/certbot-deploy-hook.sh" /etc/letsencrypt/renewal-hooks/deploy/afterglow-haproxy-cert-sync
sudo systemctl daemon-reload && sudo systemctl enable --now afterglow-haproxy-cert-sync.timer
sudo /etc/kolla/.venv/bin/python /usr/local/libexec/afterglow/haproxy_cert_sync.py --dry-run
```

The certbot deploy hook starts the unit right after a renewal; the daily timer
(03:15 UTC) retries failures and catches drift. Run as root it reaches the controllers
over SSH as `pieroot` (`--ssh-user`), which needs passwordless `sudo` there. Check a
run with `systemctl status afterglow-haproxy-cert-sync.service` and
`journalctl -u afterglow-haproxy-cert-sync.service`. `--force` installs and reloads
even when a host is current. On 2026-12-14 a forced run reloaded all three controllers
with the current certificate while 740 HTTPS probes through the VIP all returned 200.

### ProxySQL Per-Service Writer Affinity

Kolla's ProxySQL role routes every OpenStack service to one Galera writer hostgroup
(`0`, preferred node `dms-controller3`). Because MariaDB `mariadb_shard_id` is per
host and `kolla_proxysql_config_sync` rebuilds `mysql_users`/`mysql_query_rules` from
the per-service fragments, a second writer cannot be declared through Kolla
variables. DMS Lab therefore overrides the start script,
[`config/proxysql/proxysql_run.sh`](config/proxysql/proxysql_run.sh), which runs a
fail-safe Python post-processor on the already merged `/etc/proxysql.cnf`:

| Hostgroup | Writer (weight 100) | Fallbacks | Services |
| --- | --- | --- | --- |
| `0` (stock) | `dms-controller3` | c1, c2 (10) | keystone, nova, nova_api, placement, glance, barbican, heat, trove, horizon, masakari, `root_shard_0` |
| `20` | `dms-controller1` | c2 (30), c3 (10) | neutron, designate, octavia, octavia_persistence, manila, cinder |
| `30` | `dms-controller2` | c1 (30), c3 (10) | lumen_kolla, waygate_kolla, drover_kolla, afterglow_kolla, grafana, gnocchi, aodh, cloudkitty |
| `90` | `dms-controller3` | TLS group, unchanged | `palimpsest_*` |

Each service still has exactly one writer (`max_writers 1`), so Galera certification
conflicts do not increase, and every group fails over to the next-highest weight. A
service's users and schema rules always move together. If the stock layout is not
exactly the expected three nodes, a hostgroup in `20-33` is already used, or anything
else raises, the script logs `writer affinity NOT applied, stock config kept` to
`/var/log/kolla/proxysql/proxysql.log` and ProxySQL starts with the stock single-writer
layout.

Install it on the deployment host as `/etc/kolla/config/proxysql/proxysql_run.sh`
(Kolla copies it over the stock script on the next `reconfigure`; the file has no Jinja
sequences, which `backend/tests/test_proxysql_writer_affinity.py` verifies). ProxySQL
runs with `--initial`, so every start rebuilds from files and runtime-only admin edits
are lost. Changing a running instance without a restart is therefore a separate,
additive admin-port change (`INSERT` hostgroups 20/30 and the two galera groups, then
per service `UPDATE mysql_users/mysql_query_rules` and `LOAD ... TO RUNTIME`);
rollback is setting `default_hostgroup`/`destination_hostgroup` back to `0` for the
rows pointing at 20 or 30. Existing client connections keep their hostgroup until the
service's pool recycles them.

Verify with `stats_mysql_connection_pool` (hostgroups 0, 20 and 30 each show one
`ONLINE` writer with queries and `ConnERR` 0), per-node MariaDB
`Threads_connected`, and `grep afterglow_affinity /var/log/kolla/proxysql/proxysql.log`
after a restart.

The persisted override was verified on 2026-12-10 by restarting the standby ProxySQL
instances (`systemctl restart kolla-proxysql-container.service` on dms-controller1 and
dms-controller3): the log showed `afterglow_affinity ... applied: groups [20, 30], users
moved 14, rules moved 20`, and the restarted runtime (users, query rules, Galera groups)
was identical to the live runtime of the VIP holder.

Restarting the VIP holder's ProxySQL is not a free operation. On 2026-12-12 03:00 KST
dms-controller2 was restarted: the log again showed `applied`, and an external probe
every 0.5 seconds saw no failed request on the internal (`.253`) or external (`.254`)
VIP, because keepalived's `check_alive_proxysql` (`interval 2`, `fall 2`, `rise 10`)
moved both VIPs to dms-controller3 within about a second and back after about 22
seconds. But every container on dms-controller3 that connected to the database during
those seconds opened its socket with the VIP itself as source address
(`172.30.0.253:<port> -> 172.30.0.253:3306`, which is how Linux addresses a connection
to a local address). When the VIP left, those sockets lost their source address and
stayed `ESTAB` forever with a `persist` timer, so the workers blocked on them: six API
containers (nova_api, cinder_api, placement_api, neutron_server, keystone,
keystone_httpd) became `unhealthy` and 10 HAProxy backends went DOWN, and 26
containers on that node owned such sockets (nova_conductor, nova_scheduler,
neutron_rpc_server, octavia_health_manager and others have no healthcheck at all).
Each VIP bounce repeats this on the node that receives the VIP, and a repeated restart
of the same ProxySQL makes it worse.

Instead of restarting the holder to check the persisted override, simulate its start by
running `kolla_proxysql_config_sync` and `proxysql_run.sh` in a throwaway container
from the ProxySQL image against a copy of `/etc/kolla/proxysql`, with the listeners
moved to loopback ports, and compare `runtime_mysql_users`, `runtime_mysql_query_rules`
and `runtime_mysql_galera_hostgroups` with the live node. If the holder must be
restarted anyway (the proxysql image or its config changes), do it deliberately in a
window, then on every node that does not hold the VIP list the orphaned sockets and
restart their owners one at a time:

```bash
ss -tnpoH src 172.30.0.253 dst 172.30.0.253:3306   # must be empty on a non-holder
ss -tnoH dst 172.30.0.253:3306 | grep -c persist    # must be 0 everywhere
```

Containers without a `kolla-<name>-container.service` unit (Afterglow, Lumen, Drover,
Waygate) need `docker restart <name>`.

Do not stage a helper script on the nodes hours before a scheduled run: the
2026-12-12 run found `/tmp/pxv.sh` gone, treated every readiness check as failed, and
rolled the healthy dms-controller2 back to the stock start script. Upload it right
before use, and never let a failed helper trigger a rollback; rolled back, dms-controller2
ran the single-writer layout until the affinity groups were re-applied at runtime and
the persisted script was restored.

Keep every file in `/etc/kolla/proxysql/users/` and `rules/` a live fragment, including
hidden ones. `kolla_proxysql_config_sync` reads the whole directory with `os.listdir`,
and when two fragments define the same user the first one read wins, in an order that
differs per node. A stale `.palimpsest.before-035` backup defined `palimpsest_kolla`
with `default_hostgroup: 0` next to the live `palimpsest.yaml` (`90`), so the
restarted dms-controller1 routed that user to the plaintext group while the other two
nodes used the TLS group. The backup now lives in `/var/backups/proxysql-users/` on
all three controllers; keep such backups outside the fragment directories. A restart
logs `User <name> already exist, ignoring.` for every such duplicate, so any new
warning of that kind (other than the known `Duplicate rule for user:nova`) means two
fragments disagree.

### uWSGI Start-Failure Recovery (`need-app`)

Kolla's `service-uwsgi-config` template runs every API container with `lazy-apps = true`
and `master = true` but no `need-app`. When the WSGI app cannot be loaded at container
start (for example MariaDB or ProxySQL is unreachable), uWSGI logs
`no app loaded. going in full dynamic mode`, the workers answer HTTP 500 forever, the
master never exits, and neither systemd (`Restart=always` reacts to process exit only)
nor Docker restarts the container, even after the database is back. This caused the
2026-12-10 incident, where nova_api, neutron_server, cinder_api, placement_api and
others had to be restarted by hand.

The template has no operator hook, but it renders `service_uwsgi_config_env` as one
`env = KEY=VALUE` line per entry and the role default is `{}`. DMS Lab sets it in
`/etc/kolla/globals.yml` so the embedded newline adds the option to `[uwsgi]`. The
versioned copy is
[`config/snippets/globals-uwsgi-need-app.yml`](config/snippets/globals-uwsgi-need-app.yml):

```yaml
service_uwsgi_config_env:
  AFTERGLOW_UWSGI_NEED_APP: "1\nneed-app = true"
```

With `need-app`, uWSGI exits (`*** no app loaded. GAME OVER ***`), the container stops,
and `kolla-<container>-container.service` restarts it every `RestartSec` (11s) until the
app loads. The unit's `StartLimitBurst=10` per 2 minutes would stop that loop for
quickly failing services, so install
[`config/systemd/10-afterglow-need-app-retry.conf`](config/systemd/10-afterglow-need-app-retry.conf)
as `/etc/systemd/system/kolla-<container>-container.service.d/10-afterglow-need-app-retry.conf`
on every controller for each uWSGI API container, then `systemctl daemon-reload`
(containers: aodh_api, barbican_api, cinder_api, cloudkitty_api, designate_api,
gnocchi_api, heat_api, heat_api_cfn, horizon, keystone, manila_api, masakari_api,
neutron_server, nova_api, nova_metadata, octavia_api, placement_api, trove_api).

Glance sets `service_uwsgi_config_env` itself (internal-TLS CA bundle), so it is not
covered. A permanent code or config error now shows as a restart loop instead of a
healthy-looking container that returns 500, which is the intended trade-off.

Roll it out with `kolla-ansible reconfigure -i multinode --limit <controller> --tags
<services>` one controller at a time, waiting for container health and HAProxy `UP`
between controllers. Do not preview the Keystone role with `--limit` plus `-C`: its
Fernet guard cannot see the running `keystone_fernet` container in check mode and
fails; the real run passes. Verify with `grep need-app /etc/kolla/<svc>/<svc>-uwsgi.ini`.
To roll back, remove the variable from `globals.yml`, delete the drop-ins, run
`systemctl daemon-reload`, and reconfigure the same tags.

### Memcached Entry TTL (`backend_expiration_time`)

`oslo_cache.memcache_pool` writes with memcached TTL 0 unless
`[cache] backend_expiration_time` is set. dogpile only expires entries logically after
`[cache] expiration_time` (600s), so Keystone token models (~2.3 KB) and Nova cache
values stayed in memcached until LRU eviction: after 17 days one node held 735K items
(92% of 1 GiB), 80% of them older than three days, while nodes restarted a day earlier
were nearly empty. DMS Lab uses `backend_expiration_time = 86400` for Keystone and
Placement, whose logical cache expirations remain below one day. These overrides live
in Kolla per-component files:

- `/etc/kolla/config/keystone/keystone.conf`
- `/etc/kolla/config/placement/placement-api.conf`

The versioned fragment is
[`config/snippets/oslo-cache-backend-expiration.conf`](config/snippets/oslo-cache-backend-expiration.conf).
Those files also hold other site settings, so append the fragment instead of replacing
them:

```ini
[cache]
backend_expiration_time = 86400
```

The value must exceed `[cache] expiration_time` and every `*cache_time` option
(oslo.cache rejects a smaller value). Do not put it in `global.conf`: services whose
cache backend is not a memcached driver raise `ConfigurationError` when it is set.
Entries written before the change keep TTL 0 until evicted or until memcached is
restarted; verify new writes with `lru_crawler metadump all` (`exp=` is no longer `-1`).

Nova needs a separate one-week (`WEEK = 604800`) backend TTL. Nova's EC2-ID cache sets
`CONF.cache.expiration_time` to 604800; a lower `backend_expiration_time` makes every
Nova metadata request fail with `ConfigurationError: backend_expiration_time should not
be smaller than expiration_time`. DMS Lab applies
[`config/snippets/nova-cache-backend-expiration.conf`](config/snippets/nova-cache-backend-expiration.conf)
to `/etc/kolla/config/nova/nova-api.conf` and
`/etc/kolla/config/nova/nova-metadata.conf`. Without the Nova-specific override, new
guests fall back to cloud-init `DataSourceNone` and miss Nova-injected SSH keys and hostname.
Reconfigure the full controller group with the Nova API deploy tag and one Ansible fork
(`ANSIBLE_FORKS=1 kolla-ansible reconfigure -i multinode --limit control --tags nova-api-deploy`).
Avoid the broader `nova` tag, which also selects database-bootstrap and cell tasks. Confirm
each `nova_api` and `nova_metadata` container is healthy and all Nova HAProxy backends are `UP`.

### Prometheus Retention

`prometheus_cmdline_extras` in `globals.yml` (versioned copy:
[`config/snippets/globals-prometheus-retention.yml`](config/snippets/globals-prometheus-retention.yml)) is
`--query.timeout=1m --storage.tsdb.retention.time=90d --storage.tsdb.retention.size=150GB`.
Retention used to be size-only (30GB), so Prometheus would delete the whole oldest block
at once when the TSDB passed 30GB (about 10 days at ~1 GB/day). The size limit is now a
guard above the 90-day window. Each controller runs its own independent TSDB; apply with
`kolla-ansible reconfigure -i multinode --limit <controller> --tags prometheus` one
controller at a time and wait for `Server is ready to receive web requests` (WAL replay
took 2-4 minutes per node).

### Lumen PostgreSQL Mode

`lumen_postgres_mode` is an explicit mutually exclusive choice for Lumen's LangGraph checkpointer:

- `bundled`: this Kolla plugin role runs its isolated `lumen_postgres`
  container on the first Lumen controller and verifies an authenticated
  `SELECT 1`. Kolla 2025.2 has no stock PostgreSQL role.
- `external`: set `lumen_external_postgres_url` in
  `/etc/kolla/config/afterglow/secrets.yml` to one `postgresql://` (or `postgres://`)
  URL. The role creates no PostgreSQL resource, validates the URL, writes a
  temporary mode-0600 libpq service file, runs an authenticated `SELECT 1`,
  then deletes that file. The URL never appears in the `psql` command line.

`lumen_memory_pgvector_url` is a separate optional PostgreSQL URL for semantic
memory. It is required only when `lumen_enable_pgvector: true`; provide it in
the same secret file rather than splitting it into host, port, and password
variables.

Never point `lumen_external_postgres_url` or `lumen_memory_pgvector_url` at
Kolla MariaDB. PostgreSQL is required for these Lumen contracts.

## Standard Inventory and Commands

Add all five plugin groups (`afterglow`, `waygate`, `drover`, `lumen`, `palimpsest`) directly to `/etc/kolla/multinode`. Register the installed package with the actual synchronized operator lock:

```bash
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash /etc/kolla/.venv/share/afterglow/kolla/install.sh
```

The installer fails rather than replacing conflicting links or unexpected marker content in stock `site.yml` or `kolla-host.yml`. It also installs an opt-in compute-host IOMMU import for `bootstrap-servers`. If it finds a legacy second YAML document in `/etc/kolla/globals.yml`, it removes it only when its parsed mapping exactly matches `/etc/kolla/config/afterglow/globals.yml`, preserving a backup beside the stock file.

> **Review `config/afterglow/globals.yml` before the first install of this version.** The installer links it as `/etc/kolla/globals.d/90-openstack-afterglow-globals.yml` when the link is absent, which makes every variable in that file effective for all later Kolla runs. A file kept from an older install can carry stale values (for example old `*_image_tag` values; later `zz*` pins still win) and variables that were previously only role defaults, such as Drover or Waygate feature flags. Before running `install.sh` on a host that has no such link, compare the file with the effective globals. If it is stale, remove the new link after the installer finishes and before any `reconfigure`; the installer does not need the link to register the `site.yml` and `kolla-host.yml` imports. Re-running the installer recreates the link.

> **Note on Kolla Integration:** Stock Kolla-Ansible playbooks do not auto-discover custom roles. The installer adds a marker-delimited `afterglow-site.yml` import to `site.yml` for service lifecycle commands and an `afterglow-host-bootstrap.yml` import to `kolla-host.yml` for `bootstrap-servers`. Uninstalled environments do not run these custom tasks.

### Opt-in compute-host IOMMU bootstrap

The installer also adds an owned import to Kolla's stock `kolla-host.yml`, which is the playbook used by `kolla-ansible bootstrap-servers`. The imported play targets only inventory group `compute`; IOMMU configuration is disabled unless explicitly enabled for the target host/group.

Set `afterglow_iommu_enabled: true` in host_vars or group_vars for GPU compute hosts. Bootstrap identifies `GenuineIntel` or `AuthenticAMD` from `lscpu` and selects matching IOMMU kernel parameters automatically.

GPU selection comes from Kolla's `nova_pci_passthrough_whitelist` global or Nova PCI override files under `node_custom_config`, following Kolla merge order. The supported files are `global.conf`, `nova.conf`, `nova/nova-compute.conf`, `nova/<host>/nova.conf`, and `nova/<host>/nova-compute.conf`. The bootstrap filters Nova specs to PCI Display Controller (`0x03`) and Processing Accelerator (`0x12`) devices; a `pci.alias` alone is not a host allow-list.

For each Nova-selected GPU, bootstrap finds all PCI functions sharing its `domain:bus:slot` and writes `vfio-pci.ids` to GRUB and `/etc/modprobe.d/afterglow-vfio.conf`. Each entry is `vendor:device:subvendor:subdevice` (for example `10de:2504:7377:2000`), so two cards with the same vendor/device ID but different subsystem IDs are told apart: only the approved card is bound. If a function outside the selected slots still matches an entry (same subsystem too, or an unreadable subsystem), it fails before host changes rather than binding an unapproved device.

Kernel arguments are edited by `files/update_grub_cmdline.py`. On Debian-family hosts every existing `vfio-pci.ids=` token in `GRUB_CMDLINE_LINUX` **and** `GRUB_CMDLINE_LINUX_DEFAULT` is removed and one current token is written to `GRUB_CMDLINE_LINUX`; other arguments (`quiet`, `modprobe.blacklist=...`, an existing `intel_iommu=` or `iommu=` value) stay untouched. An existing `...=off` IOMMU argument is refused, and an unsupported or ambiguous GRUB file (single-quoted, assigned twice) fails closed. Other `/etc/modprobe.d/*.conf` files that set `options vfio-pci ids=` are neutralized (the line is commented, or only the `ids=` option is removed) with a backup beside each file, because modprobe merges them with the kernel command line. RedHat-family hosts remove superseded `vfio-pci.ids` arguments with `grubby --remove-args` before adding the current one (not exercised against a RedHat host).

Preview before enabling: the read-only probes run under `--check`, so this shows every GRUB, modprobe and initramfs edit for one host without changing it (it only creates and removes two temporary files under `/run`):

```bash
kolla-ansible bootstrap-servers -i multinode --limit dms-compute3 --skip-tags baremetal --check --diff -e afterglow_iommu_enabled=true
```

Debian-family hosts update GRUB and initramfs with `update-grub` and `update-initramfs`. RedHat-family hosts use `grubby` and `dracut`. Bootstrap also configures `modules-load.d` and includes VFIO modules in initramfs. It does **not** reboot; all binding and IOMMU changes take effect on the next planned reboot.

This binds same-slot functions only. It does not automatically bind unrelated devices that share the GPU's IOMMU group. Check group membership after reboot; a native-driver device elsewhere in the group can still prevent VFIO assignment. A host with two identical cards (same IDs **and** subsystem IDs) of which only one is approved cannot be expressed with `vfio-pci.ids`; approve both cards in Nova or bind the second one by hand. PCI override entries must be static JSON; unresolved Jinja selectors fail closed.

Run the standard host bootstrap from `/etc/kolla`:

```bash
kolla-ansible bootstrap-servers -i multinode
```

Bootstrap fails closed if no GPU PCI device spec is available or selectors match no GPU. PCI JSON in Nova override files must be static JSON; unresolved Jinja expressions are rejected.

### Removing audio PCI aliases from GPU flavors (ordering gate)

A flavor that requests both a GPU alias and its HDMI-audio alias (for example `GTX-1080ti:1,GP102-audio:1`) lets Nova claim the audio function from a **different card** than the GPU. One VM then holds both IOMMU groups and the next single-GPU VM on that host fails with `PCI device ... is in use by driver QEMU`. Requesting only the GPU alias avoids this, but only where VFIO can still open the GPU's IOMMU group without the audio function being passed through: every endpoint in the group must be bound to `vfio-pci` (or unbound) **and stay that way after a reboot**. On a host that is not ready (a runtime `driver_override` only, or the audio function still on `snd_hda_intel`) a GPU-only VM fails with `group is not viable`. Remove the audio alias only after every host that carries the GPU model passes the preflight below.

1. Roll the IOMMU play out (previous section) and reboot each GPU host that is not ready.
2. Before editing a flavor, create real GPU VMs from a temporary private flavor that requests only the GPU alias on every host that carries the model (guest sees one GPU and no audio function, `nvidia-smi` works). Wait at least two minutes after deleting VMs before the next batch on the same host: Nova can keep a deleted VM's GPU allocated in the compute node's PCI pool for up to about two minutes when the deletion finishes during a periodic resource audit, and a new request in that window fails with `Claim pci failed`. Then collect read-only verdicts from **all** compute hosts. `-e afterglow_iommu_enabled=false` keeps the IOMMU play from running while the preflight runs:

   ```bash
   kolla-ansible bootstrap-servers -i multinode --skip-tags baremetal \
     -e afterglow_iommu_enabled=false -e afterglow_gpu_group_preflight=true \
     -e afterglow_gpu_group_preflight_report_dir=/tmp/gpu-preflight
   ```

   A GPU is ready only when every endpoint that shares its IOMMU group (PCI bridges are ignored) is on `vfio-pci` or unbound **and** its `vendor:device:subvendor:subdevice` is covered by the `vfio-pci.ids` of the running kernel command line. A binding made at runtime (`driver_override`) is reported as not ready because a reboot removes it. Add `-e afterglow_gpu_group_preflight_require_ready=true` to make a not-ready host fail the play. A model is ready only when every host that carries it is ready.
3. Plan the change. The tool refuses to run unless a report younger than six hours exists for every host listed in the hosts file (one compute host per line, GPU-less hosts included):

   ```bash
   python3 <role>/files/gpu_flavor_audio_alias.py plan --reports /tmp/gpu-preflight \
     --hosts compute-hosts.txt --aliases /etc/kolla/config/nova/nova-api.conf
   ```

   Each flavor with an audio alias is reported as `would_update` (manual flavor of a ready model), `admin_profile_save_required` (Afterglow-managed flavor of a ready model), `blocked` (with the hosts that are not ready), `not_selected` (ready, but outside `--models`) or `only_audio_alias`. Pass `--models 10de:1b06 10de:2487` to limit `plan` and `apply` to models whose guest creation you have verified; every model must appear in a host report, and a model that is not ready stays blocked even when listed.
4. Apply to the manual flavors of ready models. The backup is written before the first edit, each edit is read back, and the tool aborts if a flavor changed since the plan:

   ```bash
   python3 <role>/files/gpu_flavor_audio_alias.py apply --reports /tmp/gpu-preflight \
     --hosts compute-hosts.txt --aliases /etc/kolla/config/nova/nova-api.conf \
     --models 10de:1b06 10de:2487 \
     --backup ~/gpu-alias-$(date +%Y%m%d).json
   ```

   Afterglow-managed flavors are never edited in Nova. Open Admin > Flavor automation, save the profile without the audio entry (the panel removes it from legacy profiles) and let reconciliation publish the GPU-only flavor. When the old flavor name is taken, the new flavor gets a short suffix, and the old flavor is retired (unpublished, never deleted).
5. Rollback for manual flavors: `python3 <role>/files/gpu_flavor_audio_alias.py restore --backup <file>`. Existing VMs keep the flavor copy they were created with; only new launches use the edited flavor. A managed profile cannot go back to an audio alias because the policy rejects audio companions.

### Post-Installer Standard Kolla Commands

From `/etc/kolla`, once `install.sh` has integrated the plugin import into `site.yml`, standard bare `kolla-ansible` lifecycle commands run custom service operations against `/etc/kolla/multinode`:

```bash
# Download plugin and stock service images without replacing running containers
kolla-ansible pull -i multinode

# Deployment of enabled stock and plugin services, including stock Valkey
kolla-ansible deploy -i multinode

# Reconfigure running services and apply this invocation's selected images
kolla-ansible reconfigure -i multinode

# Upgrade services to this invocation's selected images and run policy seeding
kolla-ansible upgrade -i multinode
```

For enabled, published-image plugin services, `prechecks`, `pull`, `deploy`,
`reconfigure`, and `upgrade` prepare exact image references before the
service-owned immutable-reference validators run. Registry selection reads
manifest metadata without downloading layers and fails closed on lookup errors;
it does not reuse a stale or locally cached channel selection. `pull` downloads
the selected images only. `deploy`, `reconfigure`, and `upgrade` replace running
containers when the selected image changes. A later command resolves channels
again, so a preceding `pull` does not pin its selection for a later deployment.

An explicit component `*_image_ref` version tag or digest is retained verbatim
and skips channel lookup for that component. Pin every enabled component when
an entire service must remain on a reviewed release or rollback. Disabled
services/components and source-build services do not perform channel lookup.

Tag-filtered operations also remain supported:

```bash
# Reconfigure only Afterglow
kolla-ansible reconfigure -i multinode --tags afterglow

# Reconfigure all five plugin services
kolla-ansible reconfigure -i multinode --tags afterglow,waygate,drover,lumen,palimpsest
```

Service tags select the corresponding image preparation and lifecycle tasks;
unselected services do not perform channel lookup. With `--limit`, selection
runs on the first controller actually targeted for that service, not an
excluded inventory controller. That selection is shared by every targeted
serial batch, even with `kolla_serial=1`.

Kolla's native globals loader and `-e` extra-vars outrank `set_fact`. The
integration refuses to dispatch when an effective `*_image_ref` overrides its
selected digest. Before migrating an existing installation, remove old mutable
(`:latest`/`:stable`) or bare `*_image_ref` entries from globals and extra-vars
files/arguments, and use the matching service `*_image_tag` instead. For example,
use `-e afterglow_image_tag=latest`, not
`-e afterglow_backend_image_ref=ghcr.io/openstack-afterglow/afterglow-api:latest`.
Keep `*_image_ref` overrides only for explicit immutable version or digest pins;
those continue to work through native `-e`.

Afterglow `deploy` and `reconfigure` run the one-shot schema bootstrap after
rendering configuration, before policy seeding and backend start. `upgrade`
bootstraps the pulled image against the existing generated configuration before
seeding or restarting. This creates missing ORM tables even when the running
backend sets `auto_create_tables=false`; a bootstrap failure stops the lifecycle
before an incompatible backend can start. `create_all` cannot add columns to
existing tables. Apply reviewed SQL migrations from `backend/migrations/manifest.txt`
before rollout whenever an existing table changes, and verify the authenticated
application path rather than treating `/health` as database readiness.

`-i multinode` explicitly selects `/etc/kolla/multinode` when run from
`/etc/kolla`. Omitting `-i` uses the installer's link to that same inventory.
Custom `-p` and `-e @...` arguments are diagnostic overrides, not normal setup.
With `--limit`, bootstrap and bundled PostgreSQL tasks can still delegate to the
first service controller. Its existing configuration and shared datastores must
be available; a limit does not isolate those dependencies.

### Verification and existing installations

```bash
kolla-ansible prechecks -i multinode --tags afterglow,lumen
kolla-ansible deploy -i multinode --tags afterglow,lumen
```

Check API/worker state on the selected controllers and test public HTTP routes.
An API liveness response does not prove DB, Redis, PostgreSQL or authenticated
application operations. Verify those dependencies as well. The installer requires
the matching root distribution versions listed in [Operator Environment & Package
Setup](#operator-environment--package-setup) and refuses a mismatch rather than
silently downgrading an existing deployment.

The canonical operator files are `config/afterglow/globals.yml` and
`config/afterglow/secrets.yml`. Before rerunning the installer on a legacy setup,
compare any regular files in `globals.d/90-*` or `globals.d/91-*` with those
canonical files. Preserve the active values and backups before reconciling
them; the installer intentionally refuses conflicting files and never merges
secrets implicitly. Do not replace live credentials with sample files.

For repository verification, `npm run test:kolla:contract` runs the offline
structure/installer contracts. After installing the operator environment,
`npm run test:kolla:runtime` exercises the native CLI and real Ansible with
isolated role fixtures, including privilege inheritance, negative controls and
published-consumer cases loading the actual `roles/afterglow/defaults/main.yml`.
It does not contact or mutate a cloud.

`node scripts/kolla-contract.test.js` checks the in-tree Afterglow role,
aggregate dispatch, and installer ownership boundary without sibling checkouts.
Its disposable installed-role fixtures use root-distribution metadata read by
the real Python `importlib.metadata`; install/reinstall/uninstall must preserve
all sibling role bytes and operator files. These fixtures do not prove wheel
installation or execute sibling Ansible tasks. Each sibling repository owns
its role-asset tests; real package installation remains a separate release gate.

---

## Uninstallation & Role Ownership

```bash
bash /etc/kolla/.venv/share/afterglow/kolla/uninstall.sh
```

### Uninstaller Ownership Rules

- **Stable Afterglow Links**: Removes only recognized installer-managed Afterglow role and aggregate-playbook symlinks; it does not delete private package assets or legacy checkout files.
- **Stock Playbook**: Removes the `afterglow-site.yml` import block from `site.yml`.
- **Aggregate Playbook & Globals.d**: Removes aggregate playbook link and `globals.d` links.
- **Package-owned Roles**: `uninstall.sh` **never** deletes package-installed `drover`, `lumen`, `waygate`, or `palimpsest` role files under `$ROLES_DIR`. Package role lifecycle is managed via `uv` / package tooling.
- **Operator State**: Leaves `/etc/kolla/multinode`, plugin configuration, databases, containers, images, and source checkouts untouched.
