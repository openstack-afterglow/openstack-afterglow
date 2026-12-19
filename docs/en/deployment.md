---
title: Deployment
parent: English
lang: en
nav_order: 1
---

# Deployment Guide

**Language:** [한국어](../deployment.md) · English

Afterglow supports three deployment modes: Docker Compose (development / small scale), Kubernetes (production), and ArgoCD (GitOps).
If an image-selection readiness error appears on a remaining controller, check whether the first targeted controller failed earlier and inspect its first `fatal` in the output. Selection runs only on the first targeted controller, so this error can be secondary to the original failure.

### Automatic-backup system account activation

`[backup_system_account].enabled` defaults to `false`. This source change does not activate native account, role or quota writes in production. Cinder backup/snapshot schedulers now require the dedicated target-scoped machine identity; they never fall back to the fixed operator.

Before separate owner-approved activation, preserve and restore-test the authoritative Redis policy/journal/identity store and existing application encryption master key. Review complete native project/assignment/quota inventory and fixed-operator permissions to manage the exact reserved user and stock project `member` role. Run `cd backend && uv run python scripts/backup_system_account.py --report`; it reads Redis/native state only and lists intended writes without generating passwords or writing status. Human system administrators can also read `/api/v1/admin/backup-system-account/report` and `/api/v1/admin/backup-system-account`.

Review every project's intended quota change before enabling the same effective flag on all matching API writers through a separately approved deployment. The leader polls its lease and policy registries every 15 seconds. A full inventory sweep runs every `sweep_seconds` (default 300) when idle, capped at 60 seconds when refreshing 120-second readiness receipts. Registry membership changes, pending grace periods and unfinished work trigger a sweep on the next poll. Each sweep allows at most 20 native writes. It repairs user existence/enabled/machine options and eligible exact direct roles, verifies readback, and derives global `backup_gigabytes = 3 * gigabytes` (`-1` remains unlimited). Manual native backup-capacity edits are overwritten. Typed capacity and backup COUNT quotas remain unchanged; retention may still hit the count limit.

Paused policy records and active journals retain membership. After all needs disappear, revocation waits300 seconds and fresh complete observations. Scoped401 never resets the password; only failed unscoped proof permits a leader-only reset, at least900 seconds apart, followed by fresh proof before encrypted persistence. Native outages, unsupported authority drift and bounded backlog can delay recovery. Disabling reconciliation does not delete the account, grants, encrypted record or recovery points. Actual target-token ownership, backup completion and restore acceptance require separate live verification. See the [Korean activation procedure](../deployment.md#자동-백업-시스템-계정-활성화-계획) for prerequisites and ordered operations.


### Existing native ephemeral OIDC mappings

Keep the operator's deployed Keystone mapping and handler authoritative. An operator-owned OIDC registry entry can opt into the existing native provisioning flow with `[auth.providers.<key>.native_mapping]`: `mode="ephemeral"`, exact `mapping_id`, `sha256`, `account_domain_id`, and `personal_domain_id`. Pin the SHA-256 of the complete canonical JSON object containing `schema_version` and `rules` (sorted keys, separators `,` and `:`), not only a rules-file byte hash. The registry still pins issuer/client/IdP/protocol and ID-token transport; tenant SQL providers cannot opt in. Existing password/account-entry defaults remain unchanged for providers without this explicit trust.

This ports the deployed native adapter's identity readback, existing Personal-primary preference, sole-member mapped-project recovery and definitive-deletion receipt settlement; it does not modify the native mapping or migrate users/grants. Review/remove any version-bound operator mounts only during an explicitly approved image cutover after verifying equivalent behavior. Do not silently enable unrelated legacy Default providers. Human SSO provisioning and production rollout remain distinct from synthetic callback qualification.

Verified-email signup and operator OIDC Accounts entry are shared backend invariants, not local-only settings. First OIDC login verifies signed issuer/subject and boolean `email_verified=true`, searches Accounts only, and asks to connect the matching user or create one when absent. No local password is requested; already-linked Accounts identities log in normally. Only an enabled same-email canonical Default owner with both exact stable/native associations may transfer that login connection after explicit confirmation. Users, homes, passwords, grants and resources are not merged or moved. Other ownership conflicts remain rejected. Prepare additive migration102 `account_identity_transfers` together with existing096–101, native stable-sub user-only mapping/full tuple PATCH, matching backend/frontend images, old-writer drain and protected backups before an approved rollout. Unknown native writes require explicit operator settlement, not a retry based only on fresh OAuth. This source change does not deploy or migrate operational accounts; see the [canonical cutover requirements](../deployment.md#canonical-계정공개-가입복구-cutover).

Register email-trusted OIDC only in operator-owned `[auth.providers.<key>]`. Tenant-managed SQL providers require explicit account proof for first linking even for existing organization members; adding a SQL provider to an allowlist does not promote its email claims to global identity authority. Compose/K8s/Helm/Kolla retain the existing TOML/SQL selector and Secret paths without new auto-link or verification-bypass flags.

SQL102 is required for every provider callback, including already-bound Accounts users: missing journal schema fails closed503. Verify migration and an actual ORM SELECT before image cutover. The installed native user PATCH cannot clear its last federated association with `[]`; the source now refuses such transfers before writes and requires an independently verified operator-native unlink. Prior synthetic last-tuple success is not deployed-Keystone compatibility evidence.

---

## Prerequisites

### OpenStack Services

| Service | Required | Purpose |
|---|---|---|
| Keystone | Required | Authentication |
| Nova | Required | VM compute |
| Glance | Required | Image management |
| Cinder | Required | Block storage |
| Neutron | Required | Networking |
| Manila | Optional | Shared filesystem (OverlayFS feature) |
| Octavia | Optional | Load balancing |

---

## Docker-free OCI-root VM candidate (not deployed)

The separate `Dockerfile --target native-vm` preinstalls the Afterglow API, Notion worker, compiled SvelteKit frontend, Node 22, MariaDB/client and Redis. BuildKit/Docker runs on the **build host**, not in the guest. The non-root entrypoint starts services directly; existing Compose/Kolla and sibling-service deployments remain unchanged.

```bash
docker buildx build --platform linux/amd64 --target native-vm \
  --output type=oci,dest=afterglow-native-amd64.oci.tar .
```

Actual execution requires an authorized Linux amd64/KVM Palimpsest OCI-root host, qualified kernel/config/packer and libvirt/KVM access. This is not a conventional Lima VM running Docker Compose. Local container image smoke does not prove actual guest `/`, UID/GID fidelity or retained-root persistence. No CI VM will be provisioned without a current member-only project credential and exact resource authorization; admin credentials are not a substitute.

Persist the entire UID-1000-owned `/var/lib/afterglow`, including private credentials, configuration, SQL/Redis data and logs. Interrupted/unmarked SQL initialization is preserved and refused, never erased to force a retry. `/app/afterglow.conf` links to the private state; existing operator config/overrides are preserved. Initial managed config contains application keys only: provide actual Keystone/project and sibling settings privately, never in the image.

SQL uses a Unix socket only; password-authenticated Redis listens on loopback 6379. Publish only frontend 3080 and API 8000 through approved TLS ingress or a private tunnel. Entrypoint `--frontend-origin`/`--api-origin` values must match browser-reachable origins. Both existing HTTP liveness endpoints must be ready; this is not authenticated dashboard/OpenStack readiness. A child exit fails the supervisor; SIGTERM/SIGINT stops consumers before stores.

2026-10-02 arm64 and emulated amd64 image smoke passed as UID 1000 with all capabilities dropped and no-new-privileges: actual API/frontend HTTP 200, 37 tables, SQL/Redis and credential persistence, child failure/recovery and graceful shutdown. The amd64 OCI artifact has 22 layers. See root `ARCHITECTURE.md` for evidence and unverified native acceptance boundaries.

### Conventional direct-Nova disk (`native-cloud-vm`)

`Dockerfile --target native-cloud-vm` derives from `native-vm` and adds Debian trixie's kernel/initramfs, BIOS GRUB modules, systemd, cloud-init, sshd and `afterglow-native.service`, which runs the same supervisor as `appuser`. There is still no container engine in the guest. Build with `--platform linux/amd64 --output type=tar`, then, as root on a Linux amd64 builder, run `scripts/export_native_cloud.py --rootfs ROOTFS.tar[.gz] --output DISK.raw --size-gib 8 --source-sha256 HEX`. This writes a BIOS-bootable raw disk with `.sha256` and `.metadata.json` sidecars. Deliver the operator configuration as cloud-init `write_files` at `/etc/afterglow/afterglow.conf` (0600). The root prestart copies it once into `/var/lib/afterglow` as `appuser` and never replaces an existing config. Log in as the cloud-init `debian` user with the Nova keypair; the host keys are printed to the serial console.

2026-10-06 SYSTEM-project proof: the source was approved baseline `ff007ed` plus the native overlays (bundle `8f28a712…`). The disk (sha256 `c8c33ab1…`) booted directly on Nova (`cpu.2c_8g`, `ceph_hdd`) and ran with systemd as PID 1, the supervisor active as `appuser`, and no engine binaries. API/frontend returned HTTP 200, 37 tables existed, and SQL was socket-only while Redis listened on loopback only. MariaDB/Redis, Cinder data-volume and CephFS markers all survived a reboot. An RGW checksum round trip also passed. A member-account password login returned SYSTEM with member/reader roles and no system admin, logout succeeded, and the SYSTEM network was unchanged. All owned resources were deleted and confirmed absent. This is a conventional cloud disk derived from the OCI root plus declared bootability additions. It is not protected OCI-root stage-1, untouched OCI execution or security parity, so tasks 6/7 of the native OCI-root change remain open.

## Docker Compose Deployment

Select one standalone manifest explicitly with `-f`: `docker-compose.yml` runs only the published Afterglow frontend/backend with external dependencies; `docker-compose.dev.yml` builds the full local source stack; `docker-compose.prod.yml` pulls GHCR images and uses TLS HAProxy ingress plus Keystone catalog discovery for generic routes. Palimpsest package routes require a trusted configured URL instead. Do not merge dev and prod or reuse their data volumes across modes.

Functional tests also use the `test` profile in `docker-compose.dev.yml`; there is no separate test manifest. `npm run test:functional` starts only `mariadb`, `postgres`, and `test-redis` under the separate `afterglow-test` project on loopback 3307/5434/6380. No cloud credentials or sibling checkouts are required for test-only startup. Scoped teardown discards tmpfs test data, not development applications, named volumes or keys. Use `--no-start` to reuse externally managed services and `--keep` to leave test containers running for debugging (stopping them loses their tmpfs data).

### 1. Clone and Configure

```bash
git clone git@github.com:openstack-afterglow/openstack-afterglow.git
cd openstack-afterglow
cp afterglow.conf.example afterglow.conf
cp .env.example .env
```

Required `afterglow.conf` fields:

```toml
[openstack]
auth_url             = "https://keystone.example.com:5000/v3"
project_name         = "myproject"
project_domain_name  = "Default"
user_domain_name     = "Default"
region_name          = "RegionOne"

[app]
secret_key = "openssl-rand-hex-32-output"  # must be a random value, 32+ chars

[nova]
default_network_id = "your-network-uuid"
```

The base backend optionally reads `.env`; frontend never receives backend secrets. The dev runner creates and preserves separate random keys and a private configuration snapshot rather than relying on the sample insecure key. Production forces the insecure bypass off and requires a real secret and operator-provided TLS certificate.

### Application diagnostics (`DEFAULT.debug`)

```toml
[DEFAULT]
debug = false # use true to enable application DEBUG diagnostics

[logging]
log_level = "INFO" # root/dependency baseline, independent of debug
```

The table name `DEFAULT` and key `debug` are case-sensitive. Use only unquoted,
lowercase TOML booleans `true` / `false`. `debug = True` or `False` is invalid
TOML: loaders/generators reject it and never silently rewrite it. Older configs
without the table or key remain valid and default to `false`.

`DEBUG` in the actual backend process environment (for example `DEBUG=true` or
`DEBUG=false`) takes precedence over merged TOML; `DEBUG=false` also disables
TOML `debug = true`. A host-shell variable is not automatically a container
variable. Base/dev Compose backend reads `.env`; prod/Kolla/Kubernetes require
explicit injection into the backend environment. Manifests do not inject a
default `DEBUG=false` that would mask TOML.

Enabling debug sets only the `app` application logger namespace to DEBUG.
`[logging].log_level` (or `LOG_LEVEL`) still controls the root/dependency baseline;
protected OpenStack/HTTP/SDK/SQL and `uvicorn.access` loggers remain clamped to
WARNING. Output handlers enforce the same clamp on propagated DEBUG/INFO records,
even when a descendant explicitly sets DEBUG. Debug does not enable HTML tracebacks,
HTTP wire dumps, authentication
or authorization bypass, insecure mode, or secret output. Diagnostics use bounded
method/registered-route-template/status/duration/outcome and module/function/line
metadata, not actual path values, queries, headers, bodies or cookies. Exceptions
emit only their type and bounded frame function/line, never exception text, source
lines, locals or chained causes. Sensitive keys and recognized credential patterns
are masked in full as `***`. Secret assignments in text (including `key`, `cephx_key`,
`kube_config`, API-key/authorization variants, headers and bodies) redact the remainder
of the text: spaces, nested JSON, escaped quotes and multiline values have no trusted
boundary. Keep safe structure in bounded extra metadata, not interpolated dumps.
Callers must use static event messages and bounded, code-owned metadata. Heuristic
text masking is defense-in-depth, not a guarantee that arbitrary user text, objects
or configuration dumps are safe to log. Opaque non-string messages, dictionary/extra
keys and builtin subclasses are omitted without invoking their representation;
extras beyond the nesting limit are redacted. This never grants permission to dump
full requests or responses.

Generation and deployment paths:

- `generate_k8s.py` preserves merged `[DEFAULT].debug` in the ConfigMap's TOML,
  rendering lowercase booleans and supplying `false` when omitted.
- `config2helm.py` maps it to the top-level Helm `debug` boolean. Chart values
  default to `false`; the ConfigMap renders it back into `[DEFAULT]`. Older values
  files without this key remain compatible. Converted `logging.logLevel`,
  `logDirectory` and `maxBytes` also render into `[logging]`, preserving the root
  level, file directory and rotation size independently of debug. Omitted values use
  backend defaults (`INFO`, `logs`, 52428800). Helm upgrade/ArgoCD tooling forwards
  values and needs no separate conversion.
- `setup.py` uses the same renderer for Compose TOML and its K8s ConfigMap,
  preserving the value and providing `false` for unspecified wizard inputs.
- Kolla's base provides `debug = false`. Set `[DEFAULT]` / `debug = true` in the
  private backend operator TOML. The sanitizer preserves it; the final Kolla
  overlay does not override it. The public frontend projection omits it.
- Compose manifests and `scripts/local-services.mjs` are unchanged: they mount
  or copy TOML without reserializing it. Dev reads the root
  `afterglow.conf` directly; after editing it, run `npm run services:up` to re-deliver inputs.
  Environment profiles do not force debug.
  The static `deploy/k8s-template/configmap.yaml` also provides `false`.

Restart/recreate the consuming processes after changing settings. Environment
overrides do not repair malformed TOML. Keep private configs and logs private.

### 2. Start Services

For current-source development, provide sibling checkouts `../lumen`, `../waygate`, `../drover`, and `../palimpsest`; the first three require `docker/Dockerfile`. Palimpsest requires `docker/hub/Dockerfile`, which copies `hub/src` and the Hub package metadata, so Compose uses the `../palimpsest` repository root as its build context. Docker Compose 2.24+, Python 3.12+, and actual OpenStack credentials are required. Set the dedicated `[openstack] service_project_id` in the private config or `OS_SERVICE_PROJECT_ID` in `.env`; there is no admin-project fallback.

Backend source builds select the OpenTofu archive matching BuildKit `TARGETARCH` (`amd64` or `arm64`). Release downloads use bounded retries for transient GitHub 5xx responses and must match the SHA-256 pinned from the official release manifest. Unsupported architectures fail explicitly, and the OpenTofu download stage is isolated from the large runtime-package layer.

```bash
npm run services:up

# Check the inputs first:
npm run services:config
npm run services:up

# Compose-level control reads only .env; afterglow.conf values reach containers only via services:up:
docker compose --env-file .env -f docker-compose.dev.yml \
  up -d --no-deps --force-recreate --build backend frontend

# Development-only monitoring:
docker compose --env-file .env -f docker-compose.dev.yml --profile monitoring up -d

# Minimal baseline instead, with separately configured external DB/cache:
docker compose -f docker-compose.yml up -d
```

The remote Keystone/Nova/Neutron/etc configuration is unchanged. Select only owned-service
destinations with `SERVICE_WAYGATE_INTERNAL_URL`, `SERVICE_DROVER_INTERNAL_URL`,
`SERVICE_LUMEN_INTERNAL_URL`, `SERVICE_PALIMPSEST_INTERNAL_URL`, or `[services]`
`*_internal_url` values. Both BFF requests and Drover/Waygate SDK consumers use this choice.
The dev runner resolves shell/`.env` first (explicit empty = catalog for generic routes), then
nonempty values from the root `afterglow.conf`, then local Compose DNS. `services:up` passes
the resolved choice to Compose. Run `services:up` after changing inputs; restart
other directly launched consumers after changing their config.

For example, `SERVICE_LUMEN_INTERNAL_URL=http://lumen-api:8012` selects the local container;
`SERVICE_LUMEN_INTERNAL_URL=` selects the catalog, even when TOML specifies another URL.
Use `http://127.0.0.1:8012` only when the backend itself runs on the host. The equivalent
TOML field is `[services] lumen_internal_url`. Generic routes in base/production default
to catalog rather than dev DNS; configured production endpoints must use trusted HTTPS.
See [endpoint examples and precedence](../openstack-service-catalog.md#로컬-direct-서비스-엔드포인트-오버라이드-direct-service-endpoint-overrides).

**Palimpsest package exception:** allowlisted native package-key routes and the browser
package BFF require a trusted nonempty `SERVICE_PALIMPSEST_INTERNAL_URL` or
`[services] palimpsest_internal_url`. Environment values take precedence over TOML;
an absent/empty effective URL returns **503** for packages, with no catalog/admin
discovery or token exchange. Native keys are forwarded verbatim; browser package
requests forward the original subject's project-scoped Keystone token. Generic legacy
JWT Hub routes retain their existing catalog behavior. Production URLs must use **HTTPS**;
package redirects are forbidden, downloads stream, and responses use
`Cache-Control: private, no-store`.

Readable namespaces require a Hub operator binding in
`PALIMPSEST_HUB_PACKAGE_NAMESPACE_BINDINGS` to the exact Keystone project UUID/ID before
registration. IDs are opaque: do not normalize case/hyphens or infer them from project
display names. Copyable references use trusted `package_authority` supplied by Hub's
HTTPS `PALIMPSEST_HUB_PACKAGE_PUBLIC_ORIGIN`, not the internal service URL or browser
origin. An unset public origin yields `null` authority, not a guessed host.

The reverse Lumen → Afterglow connection uses `LUMEN_MCP_CONTROL_PLANE_URL` (dev default
`http://backend:8000`). Browser `PUBLIC_API_BASE` and the remote-VM Waygate callback are
separate. Full-stack preparation or Waygate startup requires `WAYGATE_PUBLIC_BASE_URL` to be
an HTTP(S) origin reachable from gateway VMs; `services:up` passes the validated value to
Compose, which passes it as `WAYGATE_CALLBACK_BASE_URL`. Never use
container DNS, localhost, loopback, or an Afterglow BFF path. A targeted `--no-deps`
frontend/backend recreation can parse the manifest without this value when Waygate is already
running, but starting Waygate with an empty value fails closed in its API/worker startup validation.

Development keeps the existing `afterglow-local-services` project and volume identities. Local settings come from the root `.env` (secrets) and `afterglow.conf` (non-secret); no private copy or generated key file is created. `afterglow.conf` must be readable by the non-root containers (for example 0644). None of these files may be printed or committed. Local Drover API/worker/migration explicitly disable Sentinel and clear its host list so copied production settings cannot redirect the cache. Sibling service traffic defaults to Compose DNS and accepts explicit endpoint selection. OpenStack itself remains real and external. Missing sibling source fails before startup; there is no installed-image development fallback.

**The five service database URL inputs** follow shell > selected Compose env-file
precedence. `services:config/up` selects `.env`; direct Compose uses the explicit
`--env-file` (or automatic `.env` when omitted). An explicitly empty shell value
also overrides the env-file. In dev, unset/empty resolves to these local fallbacks:

| Compose input | Dev unset/empty fallback |
|---|---|
| `AFTERGLOW_DATABASE_URL` | `mysql+aiomysql://afterglow:dev@afterglow-mariadb:3306/afterglow` |
| `WAYGATE_DATABASE_URL` | `mysql+aiomysql://waygate:dev@service-mariadb:3306/waygate` |
| `DROVER_DATABASE_URL` | `mysql+aiomysql://drover:dev@service-mariadb:3306/drover` |
| `LUMEN_DATABASE_URL` | `mysql+aiomysql://lumen:dev@service-mariadb:3306/lumen` |
| `PALIMPSEST_DATABASE_URL` | `mysql+asyncmy://palimpsest:dev@service-mariadb:3306/palimpsest` |

Minimal/prod Compose requires nonempty `AFTERGLOW_DATABASE_URL`, with no local
fallback. Supply the corresponding sibling URLs when enabling their profiles.
Each service's API, worker and migration/bootstrap use **the same service DB**:
these inputs become the container's `DATABASE_URL`. Generic `DATABASE_URL` is
not a selector for the five Compose destinations; existing Kubernetes/Kolla
runtime secret names are a separate contract.

`services:config/up` accepts external targets. Compose reads the URLs from the shell or `.env` directly;
nothing is copied to a private file, and values are never logged. Never print/commit URLs, passwords or
the full resolved config. Shell values outrank `.env`; confirm target selection through the
approved secret-management path before execution. `services:config` prepares
inputs, not schema qualification. `services:up` runs migrations/bootstrap and
real APIs/workers against the selected DB: a URL setting is not live-write approval.
Local MariaDB/PostgreSQL ports remain unpublished; Redis and the Lumen checkpointer
remain separate local targets. Cache, volume/network, mount and loopback boundaries
are checked, and implicit `docker-compose.override.yml` is not read. Health and
migration completion do not establish dashboard/OpenStack or production compatibility.

To reuse already-built images, run `npm run services:config`, then `npm run services:up`.
The root `.env` and `afterglow.conf` are re-read, and volumes and keys are preserved.
Do not fix accidentally remote
ProxySQL authentication failures by rotating production credentials or deleting local data.
A previously remote-routed Palimpsest bootstrap exiting successfully does not prove
production was unchanged: its `create_all` can create missing tables, indexes and constraints.
Its exact historical effects require a separate read-only operational review, not another bootstrap run.

#### Production-data and bidirectional compatibility evaluation

This external-target policy replaces the previous unconditional local-only policy.
Preserve architecture/release incident records as historical evidence; it does not
retroactively establish that earlier runs were safe. **Using the production URL
is direct access to the same shared database**, not synchronization, replication
or automatic copying. Prefer a restored production snapshot with approved isolation,
not development startup against the live DB. Run development qualification only on
disposable targets, without inspecting or mutating production databases; use current
production evidence supplied by operators through approved channels.

1. Compare operator-supplied current deployed source SHAs and image revisions/digests
   with the candidate. Record the target/time of schema evidence and compare manifest
   logical IDs, SQL paths and SHA-256 checksums with applied ledgers and actual schema.
   Afterglow uses `backend/migrations/manifest.txt`; Drover/Lumen/Waygate use their
   sibling `<service>/migrations/manifest.txt`. Unknown ledger entries, a newer schema
   or checksum drift are **not automatically compatible**. State missing evidence
   explicitly rather than claiming production qualification.
2. Review pending DDL, backfills, constraints, destructive changes and locks before
   approving execution. Current Compose one-offs are
   `python -m drover.scripts.migrate --apply`,
   `python -m lumen.scripts.migrate --apply`,
   `python -m waygate.scripts.migrate --apply`, and `palimpsest-hub-bootstrap`.
   The first three verify manifest checksums and `schema_migrations`, but **even
   without `--apply` they can create the ledger table**, so they are not read-only
   production inspection commands. Lumen apply also performs history backfill/checks.
   Palimpsest bootstrap uses `Base.metadata.create_all`, not an existing-table
   upgrade or a schema-compatibility decision. Exit 0 is not approval/no-change proof.
3. On restored disposable DBs, test candidate writer/old schema and old deployed
   writer/candidate schema in **both directions**: reads/writes, ciphertext decryption,
   constraints and data semantics. Record required migration/stop order on failure.
   Exercise mixed-version APIs/workers, queue payloads and concurrent writers during
   rolling upgrades. Passing tests on a new empty DB cannot replace this evidence.
4. Preserve original ciphertext keys and their identity/rotation state through an
   approved secret path. Generated dev-runner keys do not prove compatibility with
   external ciphertext. These five URLs alone do **not** import external keys, Redis,
   PostgreSQL or Palimpsest CAS/blobs. Separately assess consistent restoration and
   isolation of Lumen's durable checkpointer/required memory PostgreSQL, Redis
   queues/cache/sessions, and CAS references plus their actual blobs.
5. Compare engine/version, charset, collation and `sql_mode` with production evidence.
   Actually test backup+restore of the DB and associated keys/checkpointer/Redis/CAS.
   DDL implicit commits, backfills and deleted data may prevent an image downgrade
   from reversing schema/data changes. Specify recovery points, acceptable data loss,
   writer stop order and rollback/downgrade limits; do not promise untested recovery.
   Existing live-write/migration approvals, volume/key preservation and the bans on
   `down --volumes` and broad prune remain in force.

### 3. Verify

```bash
# Health check
curl http://localhost:8000/api/v1/health

# Browser
open http://localhost:3080
```

Container liveness is not dashboard success. Run `npm run services:smoke` with a short-lived `AFTERGLOW_SMOKE_TOKEN`, `LUMEN_SMOKE_MODEL_ID`, an owned `LUMEN_SMOKE_CONVERSATION_ID`, and optionally `AFTERGLOW_SMOKE_PROJECT_ID`. The smoke checks migrations, workers, authenticated BFFs, Lumen billing/context contracts and uncached dashboard summary/quotas/Drover stats. Drover must return `available: true`; upstream Nova 503 fails the whole smoke. No provider completion or cloud resource mutation is performed. Stop only this project with `npm run services:down`; volumes and unrelated applications remain intact.

### Service Layout

| Service | Port | Description |
|---|---|---|
| frontend | 3080 | SvelteKit web UI |
| backend | 8000 | FastAPI REST API |
| redis | 6379 | Cache / session (AOF persistence) |
| waygate-api / drover-api / lumen-api | 8010 / 8011 / 8012 | Local sibling APIs plus workers/migrations |
| palimpsest-api | 8020 | Existing local Hub API plus worker/bootstrap |
| afterglow-mariadb / service-mariadb / lumen-postgres | not published | Private local durable stores |
| opensearch | 9200 | Log search (monitoring) |
| prometheus | 9090 | Metrics collection (monitoring) |
| grafana | 3001 | Dashboards (monitoring) |

### Production images and TLS ingress

The default `afterglow-production` project runs published frontend/backend images, private persistent Redis and HAProxy 3.2. Only HAProxy publishes host ports: 80/443 plus optional sibling TLS catalog listeners 8010/8011/8012/8020. API, `/v1/`, well-known discovery and API documentation routes reach backend; other routes reach frontend. Docker DNS round-robin supports up to ten replicas per application pool; existing WebSocket and SSE connections remain on their selected backend.

Use a separate private production env file with real `SECRET_KEY`, `OS_PASSWORD`, external `AFTERGLOW_DATABASE_URL`, HTTPS `ORIGIN`, HTTPS `PUBLIC_API_BASE` and absolute `TLS_CERTS_DIR`. Prepare the remaining Keystone/domain/project settings in `afterglow.conf`. The read-only certificate directory must contain valid domain certificate-chain/private-key PEM files. Missing/invalid certificates fail startup; no self-signed certificate is generated.

```bash
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml pull
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait --scale frontend=2 --scale backend=2
```

Registry defaults to `ghcr.io/openstack-afterglow`. Pin a reviewed `IMAGE_TAG` or per-service tag; `AFTERGLOW_BACKEND_IMAGE`, `AFTERGLOW_FRONTEND_IMAGE`, `AFTERGLOW_WORKER_IMAGE` and sibling `*_API_IMAGE`/`*_WORKER_IMAGE` accept full tagged or digest-pinned references. Current Afterglow CI publishes amd64; ARM operators must check image support or explicitly use `DOCKER_DEFAULT_PLATFORM=linux/amd64` emulation. Development builds are native.

The Notion worker handles SIGTERM/SIGINT by cancelling pending synchronization and closing its scheduler and database engine. Before publishing a worker image, run its actual default `python -m app.notion_worker` command in isolation and verify that normal `docker stop` exits 0 before the timeout, both during startup delay and after a sync-check cycle. The crypto image smoke and successful Notion synchronization are separate evidence gates.

Production defaults to authenticated Keystone catalog discovery for generic routes. Unset `SERVICE_*_INTERNAL_URL` variables leave TOML/default discovery intact; explicit environment values take precedence and explicit empty selects catalog only for generic routes. Palimpsest native package-key and browser package BFF routes instead require the trusted nonempty URL described above; absent/empty returns 503 without discovery or token exchange. Configured production endpoints require trusted HTTPS; dev HTTP URLs fail validation instead of silently selecting a different service. Optional `waygate`, `drover`, `lumen`, `palimpsest` profiles install published sibling API/worker images and gate them on migration/bootstrap completion; `notion` enables the Notion worker. Provide each service's external production DB, service credentials, callback URL and encryption key. Drover additionally needs `DROVER_OS_SERVICE_PROJECT_ID`; Lumen needs `LUMEN_CHECKPOINTER_POSTGRES_URL`, `LUMEN_ENCRYPTION_KEY`, shared `LUMEN_MCP_SERVICE_TOKEN`, and `LUMEN_MCP_CONTROL_PLANE_URL` pointing to Afterglow's published catalog endpoint, never backend container DNS. Catalog URLs must use operator DNS/certificates and the relevant TLS listener, such as `https://<service-host>:8012/v1`. Compose never rewrites the cloud catalog. Disabled sibling profiles do not prevent HAProxy startup; their listeners return 503.

For TLS-terminated slash redirects, Uvicorn must trust the actual proxy peer before using `X-Forwarded-Proto`. Kolla explicitly enables proxy headers and defaults `afterglow_backend_forwarded_allow_ips` to loopback plus API addresses from the native `loadbalancer` inventory. Override only real ingress peer IPs/CIDRs for a different topology; do not use `*` on host networking. Production Compose's existing wildcard trust is limited to its private application network without published app ports.

Generated Kubernetes ConfigMaps map `[app].trusted_proxies` to backend `FORWARDED_ALLOW_IPS`; Helm uses `app.trustedProxies`. Specify the real Ingress peers, not a guessed broad pod network. Defaults remain loopback-only. When manually editing the static ConfigMap, keep its environment key and inline `trusted_proxies` aligned and roll out backend. Verify HTTPS307 Location, query/method preservation and unchanged authentication denial, separately from direct HTTP and ignored forged headers from untrusted peers. Public frontend/OAuth origins remain distinct from internal HTTP endpoints.

Operational consideration: Once Uvicorn trusts reverse-proxy peers, `X-Forwarded-For` headers are interpreted as the client IP. Sessions issued when the proxy was untrusted recorded the internal loadbalancer IP; under default `token_ip_binding_mode = "subnet"`, post-upgrade requests presenting the client's external public IP will encounter a subnet mismatch and return 401, requiring reauthentication. This is expected security binding behavior.

---

## Kubernetes Deployment

Production deployment. Kustomize-based `base` + `overlay` layout separates dev and prod environments.

### Prerequisites

| Item | Minimum version |
|---|---|
| kubectl | 1.28+ |
| k3s or Kubernetes | 1.28+ |
| (Optional) ArgoCD | 2.8+ |

### Directory Layout

```
deploy/k8s-template/
├── configmap.yaml      # afterglow.conf ConfigMap
├── secret.yaml         # afterglow-secrets example
├── ingress.yaml
├── cert-manager.yaml
├── base/              # Shared Deployment/Service resources
│   ├── namespace.yaml
│   ├── backend/
│   ├── frontend/
│   ├── redis/
│   └── worker/
└── overlays/
    ├── dev/           # Development overlay
    └── prod/          # Production overlay
```

### 1. Create Production Namespace and Secrets

The static `configmap.yaml` and `secret.yaml` include `metadata.namespace: afterglow`, so these commands are production-namespace only. `overlays/dev` sets `namespace: afterglow-dev`; applying the root ConfigMap/Secret as-is does not make `afterglow-config` or `afterglow-secrets` visible to dev pods. To use the dev overlay directly, create equivalent ConfigMap/Secret objects in `afterglow-dev` or manage them through ArgoCD/ExternalSecret.

```bash
kubectl create namespace afterglow
# If Builder SSH is unused, an empty file is enough to satisfy the required Secret key.
# Use a real private-key file when Builder SSH is enabled.
touch builder.key

kubectl create secret generic afterglow-secrets \
  --namespace=afterglow \
  --from-literal=OS_PASSWORD=<openstack-password> \
  --from-literal=SECRET_KEY=$(openssl rand -hex 32) \
  --from-literal=K3S_KUBECONFIG_ENCRYPTION_KEY=$(openssl rand -hex 32) \
  --from-literal=DATABASE_URL='mysql+asyncmy://afterglow:<db-password>@mariadb/afterglow' \
  --from-literal=PROMETHEUS_PASSWORD='' \
  --from-file=BUILDER_SSH_PRIVATE_KEY=builder.key
```

### 2. Apply Production ConfigMap and Kustomize

```bash
# The afterglow.conf ConfigMap is not part of the prod overlay; apply it first.
kubectl apply -f deploy/k8s-template/configmap.yaml

# Production
kubectl apply -k deploy/k8s-template/overlays/prod
```

### 3. Verify

```bash
kubectl get all -n afterglow
kubectl get ingress -n afterglow

# Logs
kubectl logs -f deployment/backend -n afterglow
kubectl logs -f deployment/frontend -n afterglow
```

### Key ConfigMap Settings

`deploy/k8s-template/configmap.yaml` provides the runtime `afterglow.conf` inline. When generated by `generate_k8s.py`, the ConfigMap contains browser/frontend keys `APP_REDIS_URL`, `APP_ORIGIN`, `PUBLIC_S3_BASE`, `APP_GRAFANA_BASE`, plus `afterglow.conf`.

```yaml
data:
  APP_ORIGIN: "https://afterglow.example.com"
  APP_REDIS_URL: "redis://redis:6379/0"
  PUBLIC_S3_BASE: "https://s3.example.com"
  APP_GRAFANA_BASE: "https://grafana.example.com"
  afterglow.conf: |
    [openstack]
    auth_url = "https://keystone.example.com:5000/v3"
    # password is injected from afterglow-secrets/OS_PASSWORD
```

Do not put secret values in the ConfigMap. `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL`, `PROMETHEUS_PASSWORD`, and `BUILDER_SSH_PRIVATE_KEY` come from `afterglow-secrets` as environment variables or a Secret volume. Domain login-provider client secrets are not deployment settings; domain IAM stores them encrypted in the Afterglow database.

`generate_k8s.py --config ./afterglow.conf --output-dir deploy/k8s-template` writes `configmap.yaml`, `secret.yaml`, `grafana-deployment.yaml`, and `ingress.yaml`. If `[app].secret_key` is empty, `change-me-in-production`, or shorter than 32 characters, `secret.yaml` generation fails to match the Kubernetes production guard.

For personal MCP, set `[services] mcp = true` and `[mcp] public_url = "https://cloud.dmslab.re.kr/mcp"`. Apply the generated `ingress.yaml` **last, after static base/overlays**. With MCP enabled it contains the main web/API Ingress and a separate priority1000 MCP Ingress: Exact `/mcp`, Prefix `/mcp/`, and Prefix `/.well-known/` go to the backend. `/mcpevil`, `/mcp-other`, and frontend consent retain their frontend route. An explicit root resource is permitted only on a dedicated host; a shared web/API host root fails before generation. The main Ingress owns the union of TLS hosts, including MCP. Do not commit generated Secrets or credentials. Helm's `services.mcp` and `mcp.publicUrl` use the same boundaries.

### Ingress Domain

`deploy/k8s-template/ingress.yaml`:

```yaml
spec:
  rules:
    - host: afterglow.example.com
      http:
        paths:
          - path: /api
            pathType: Prefix
            backend:
              service:
                name: backend
                port:
                  number: 8000
          - path: /
            pathType: Prefix
            backend:
              service:
                name: frontend
                port:
                  number: 3000
```

> **Note**: The frontend's `PUBLIC_API_BASE` environment variable must point at an external URL reachable from the browser. Pointing it at a cluster-internal address (`http://backend:8000`) will fail because the browser cannot resolve it.

```yaml
# frontend Deployment environment
- name: PUBLIC_API_BASE
  value: "https://afterglow.example.com"
- name: ORIGIN
  value: "https://afterglow.example.com"
```

### Monitoring Stack

```bash
# Deploy the full monitoring stack
kubectl apply -k deploy/k8s-template/monitoring/

# Port-forward for local access
kubectl port-forward svc/grafana 3001:3000 -n afterglow
kubectl port-forward svc/prometheus 9090:9090 -n afterglow
```

### Runtime Config and Secret Contract

Kubernetes Python services use the production guard, unlike Docker Compose local development.

| Deployment | Config file | Secret references |
|---|---|---|
| `backend` | `/app/afterglow.conf` | `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL`, `PROMETHEUS_PASSWORD`, `BUILDER_SSH_PRIVATE_KEY` |
| `drover` (`worker`) | `/app/afterglow.conf` | `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL` |
| `notion-worker` | `/app/afterglow.conf` | `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL` |

All three run with `AFTERGLOW_ENV=production`; do not put `AFTERGLOW_ALLOW_INSECURE=1` in Kubernetes manifests. If you generate manifests with `generate_k8s.py`, `[app].secret_key` must be set, must not be `change-me-in-production`, and must be at least 32 characters or `secret.yaml` generation fails.

### Helm Deployment

The Helm chart follows the same contract. `backend`, `drover`, and `notion-worker` mount `afterglow-config/afterglow.conf` at `/app/afterglow.conf` and read `afterglow-secrets/SECRET_KEY`.

Secret ownership has two supported modes.

1. **ExternalSecret/ArgoCD owns `afterglow-secrets`**: leave `values.yaml` `secrets.osPassword` empty. Helm will not render the Secret and Deployments will reference the existing Secret.
2. **Helm renders the Secret directly**: when `secrets.osPassword` is set, Helm creates `afterglow-secrets`; `secrets.secretKey`, `secrets.databaseUrl`, and `secrets.k3sKubeconfigEncryptionKey` are also required. Optional Prometheus/Builder/Grafana secret keys are still emitted, even when their values are empty. Missing required values fail at template time. Domain-provider secrets are encrypted IAM database values, not Helm or environment settings.

```bash
helm template afterglow helm/afterglow --namespace afterglow \
  --set secrets.osPassword='<openstack-password>' \
  --set secrets.secretKey="$(openssl rand -hex 32)" \
  --set secrets.k3sKubeconfigEncryptionKey="$(openssl rand -hex 32)" \
  --set secrets.databaseUrl='mysql+asyncmy://afterglow:<db-password>@mariadb/afterglow'
```

## kolla-ansible Deployment

For multi-controller OpenStack environments, Afterglow and its sibling services (Drover, Waygate, Lumen, Palimpsest) can be deployed using Kolla-Ansible with the provided roles and playbooks.
Keystone's unversioned default endpoint can return HTTP `300` for version discovery. The Afterglow precheck accepts that response only when it advertises a v3 version; an explicit `/v3` endpoint may return `200`. Non-Keystone 300 responses, 5xx, malformed discovery documents, TLS errors and connection failures still block reconfiguration. This supports Kolla defaults without requiring `globals.d` overrides.

### Scheduled volume backups across controllers

- Deploy the same backend implementation on every replica and use the same Redis/Valkey primary, logical database and existing `afterglow:auto_backup` namespace. Separate Redis stores on each controller do not coordinate. Retain existing Redis/Sentinel configuration; no new scheduler option, cron or worker service is needed.
- Each API process receives an automatic hostname/PID/random incarnation. One leader scans policies every15seconds. New work and departed-owner work are distributed by live processes' assignment counts; healthy pending/active ownership stays stable. A separate90-second renewable volume lease and durable slot/journal fence duplicate submissions. Different API worker counts do not imply equal physical-controller weights.
-45-second member/leader leases and10-second heartbeats use Redis server time. Scheduling is independent of SDK execution; graceful exit drains before releasing participation. Hard-crash handoff waits for membership/leader expiry, the next heartbeat/poll and any remaining90-second volume lease. It never restarts or cancels Cinder's data copy.
- Policies, slots and active journals are authoritative, not cache. Preserve Redis persistence/backups/failover data and controller clock synchronization. Do not erase keys or journals as a recovery shortcut. Coordination failure denies new local submissions; accepted or uncertain backups are observed, not resubmitted.
- Older processes in a rolling transition retain the existing volume lease but do not join the new membership/assignment protocol. All replicas must be upgraded for this division of work. This local-source change did not deploy or change production datastores, volumes or encryption keys, and does not qualify live backup storage or restores.

### Shared background processes across controllers

- Every Afterglow API and Notion worker replica must use the same Redis/Valkey primary and logical database and the same SQL database. Namespaces are `afterglow:background:api` (API maintenance roles), `afterglow:auto_backup`, `afterglow:builds`, `afterglow:notion:work`, `afterglow:db_auto_backup` and `afterglow:worker_runtime:<mode>:<hash>`. No new setting, cron or worker service is required.
- The API snapshot, block-consumer, host-health, GPU exporter security-group reattachment (`gpu-monitoring-security-groups`, when `[monitoring] auto_sg_enabled` and `scrape_cidr` are set), Swift trash, MCP and Cloud Shell cleanup loops are divided as configured roles across live API processes and rebalanced when processes join or leave. Cinder/Trove backups, Notion targets, build/import work and worker-runtime targets have every process participate while only the leader publishes the registry. Division is per process, so different worker counts per controller do not give equal physical weights.
- Graceful SIGTERM drains in-flight SDK/HTTP work before releasing leases and leaving membership. Hard-crash handoff waits for the 45-second membership expiry and the next heartbeat/scan and never bypasses a target's remaining 90-second execution lease. During a leader crash, healthy executors keep their assignments until the successor leader scans.
- Worker-runtime management coordinates per Docker Engine ID or Kubernetes `notion-worker` Deployment UID. Kubernetes still uses only the existing Deployment `get` and `deployments/scale` `patch` permissions; the scale PATCH carries UID and resourceVersion preconditions, so a recreated or concurrently modified Deployment is rejected with 409 and re-read on the next cycle.
- Accepted or uncertain CREATE requests and backups are observed, never resubmitted. This relies on shared Redis persistence and failover data retention, synchronized clocks and replacing all replicas at the same protocol version. Do not mix old processes; replace all API and worker replicas together. Drover, Lumen, Waygate and Palimpsest Hub follow their own repositories' rollout procedures (stop old SQL workers/controllers before replacement).

### Application Image Channel Resolution and Rollback

In standard Kolla environments, application images for Afterglow, Drover, Waygate, Lumen, and Palimpsest follow `*_image_tag: "latest"` (or a published `stable` alias) by default.
- Each `kolla-ansible prechecks`, `pull`, `deploy`, `reconfigure`, or `upgrade` invocation resolves moving tags to registry manifest/index sha256 digests on the first targeted controller for that service. It honors `--limit`; the next command selects fresh channel digests.
- Tagless image references are implicit `latest` and are resolved too. A registry port (`registry:5000/repository`) is not an image tag; controllers never pull the original bare reference independently.
- Targeted controllers must use the same component enable flags within one invocation. A mismatch stops before the first registry lookup or role dispatch; use `--limit` for groups with matching flags.
- A published-image consumer requires a completed selection for its own service on the first target. Readiness and references left by an earlier service cannot authorize it. A disabled/source-mode first target cannot authorize a later published-image target; split such targets with `--limit`.
- The resolved immutable digests are shared across all serial batches within that invocation, preventing controller version drift during rolling deployments.
- Selection does not pull image layers. `pull` downloads only; `deploy`, `reconfigure`, and `upgrade` replace containers. A registry error blocks rollout instead of using a stale/local fallback.
- To pin an explicit version or roll back, define immutable `*_image_ref` variables in `globals.yml` (e.g. `afterglow_backend_image_ref: "ghcr.io/openstack-afterglow/afterglow-api@sha256:<digest>"`). Pinned references bypass dynamic resolution.
- Remove mutable or bare `*_image_ref` overrides from globals/globals.d/CLI extra-vars and select channels through `*_image_tag`. Native extra-vars outrank `set_fact`; a ref overriding the resolved digest is rejected before role dispatch. Immutable overrides remain unchanged.
- Disabled components and source-build mode skip selection. Image channels do not update immutable root-role Git pins, authorize DB migrations, or guarantee future package/API/schema compatibility. For worker-only recovery, explicitly pin API/frontend to their verified current digests before an Afterglow-scoped reconfigure.
- Stock Kolla 2025.2 base services and datastore version/digest pins (MariaDB, Valkey, PostgreSQL) remain unchanged.

## Optional Global Cloud Shell Deployment

Cloud Shell never runs a user shell in the Afterglow backend. It creates a per-user × logical-project Cinder home and a per-session Zun container in one operator-created **dedicated OpenStack project**. That project must differ from both the general Afterglow service project and every user tenant.

### OpenStack prerequisites

1. Create exactly one dedicated project and pin its UUID. The Afterglow service user needs a role there that can manage Zun, Cinder, and Neutron resources; under default policies `member` suffices because session cleanup uses an owner-scoped `stop=true` delete. Kolla's Keystone setup still grants project `admin`. User tokens never manage Zun or Cinder lifecycle resources.
2. Leave `network_id` empty to use the dedicated project's database default, the existing automatic default-network policy, or the validated shared network policy when automatic provisioning is disabled. Require a subnet and an external network/router gateway; explicit overrides must belong to the dedicated project. The default security group is that project's `default`, with existing rules unchanged. Use an explicit project-owned group if egress-only isolation is required. The Kolla role does not create/delete project or networking resources; on explicit session approval the backend may prepare a routed default network through the existing policy.
3. Enable Zun, Kuryr, etcd, Docker/containerd Zun integration, Cinder-backed Zun volume mounts, and at least one `zun-compute`. The backend must reach Keystone, Cinder, Zun HTTP, and the Zun exec WebSocket endpoint. The Zun API must support container microversion 1.36, and zun-compute must be able to attach Cinder volumes and format them as ext4 on first mount.
4. Use the image owned by [openstack-afterglow/openstack-client](https://github.com/openstack-afterglow/openstack-client), combining the updated GitLab CLI runtime with Afterglow's secure bootstrap. Development defaults to `ghcr.io/openstack-afterglow/openstack-client:slim` (Debian); `:alpine` is optional. Production must pin the exact `linux/amd64` + `linux/arm64` manifest `@sha256:<digest>`. The Afterglow monorepo no longer builds a separate Cloud Shell image.
5. Apply Cinder volume/gigabyte and Zun container/CPU/RAM quotas to the dedicated project, not to user tenants. There is one concurrent session per user globally, but each user × logical project may retain one home volume.

```toml
[services]
zun = true
cloud_shell = true

[cloud_shell]
service_project_id = "<dedicated-project-uuid>"
image = "ghcr.io/openstack-afterglow/openstack-client@sha256:<64-hex-digest>"
image_pull_policy = "" # Zun default; or always / ifnotpresent / never
registry_id = "" # Private registry UUID in the dedicated Cloud Shell project
network_id = "" # dedicated project default network
security_group = "default"
auth_url = "https://keystone.example.com:5000/v3"
interface = "public"
volume_type = "ceph"
home_size_gib = 5
cpu = 1.0
memory_mib = 1024
idle_timeout_seconds = 1200
max_session_seconds = 3600
ticket_ttl_seconds = 60
reconcile_interval_seconds = 60
zun_websocket_origin = "wss://zun.example.com"
```

`auth_url` and `zun_websocket_origin` are fixed trusted HTTPS/WSS backend destinations, not browser configuration. Do not add redirect or untrusted HTTP fallback. `SECRET_KEY` signs managed volume/container metadata; rotating it while homes remain intentionally prevents automatic adoption of those old resources.

### Selecting the image source and pull policy

`image` selects any compatible full registry reference, including the original `glcr.dmslab.re.kr/system/openstack/openstack-client`. The image must include the Afterglow bootstrap helper and PTY protocol; a generic CLI image is not a fallback. An empty `image_pull_policy` omits that POST field and preserves Zun's default. `always`, `ifnotpresent`, and `never` are explicit choices; stock Zun requires admin policy permission for an explicit pull policy, so member-only service credentials should leave it empty. Policy rejection is not retried with another policy.

For private GHCR/GitLab images, register credentials with Zun in the dedicated project and set that registry's UUID as `registry_id`. Use least-privilege GHCR `read:packages` credentials. Passwords/PATs remain in Zun, not Afterglow settings or browser state. The Zun request uses `image_driver="docker"` and optional `registry=<UUID>`; `registry_id` is the response field. The host Docker credential used for Kolla manifest prechecks is separate from Zun's registry credential.

`CLOUD_SHELL_IMAGE`, `CLOUD_SHELL_IMAGE_PULL_POLICY`, and `CLOUD_SHELL_REGISTRY_ID` override TOML. Kolla uses the matching `afterglow_cloud_shell_*` variables; Helm uses `cloudShell.image`, `cloudShell.imagePullPolicy`, and `cloudShell.registryId`. The latter policy controls the Zun workload, not Kubernetes backend Pod pulls. Prepare unpublished-image settings with `cloud_shell=false`; a missing/unauthorized image remains an error, without image substitution or false readiness. Existing exact-owner container cleanup and persistent-home retention remain unchanged.


### Kolla, Kubernetes, and Helm

For Kolla, set `afterglow_service_zun_enabled`, `afterglow_service_cloud_shell_enabled`, and every required `afterglow_cloud_shell_*` value in `/etc/kolla/config/afterglow/globals.yml`. Stock Kolla must also enable `enable_zun`, `enable_kuryr`, `enable_etcd`, `docker_configure_for_zun`, `containerd_configure_for_zun`, and `zun_configure_for_cinder_ceph`.

```bash
cd /etc/kolla
kolla-ansible prechecks -i multinode --tags afterglow
kolla-ansible deploy -i multinode --tags afterglow
```

The precheck fails closed on project isolation, network/security-group ownership, any ingress rule, project-scoped Zun/Cinder access, the configured volume type, and image-manifest access from every `zun-compute`. Keystone setup resolves exactly one pre-created project and only ensures the Afterglow service user's role assignment.

`config2helm.py --config <directory>/afterglow.conf` also converts `[services].cloud_shell` and the complete `[cloud_shell]` runtime settings to Helm values. Selected image, pull policy, and registry UUID survive without manual values edits; do not include registry secrets in this conversion.

`generate_k8s.py` renders the same `[services]` and `[cloud_shell]` contract into the ConfigMap. Helm exposes matching `services.zun`, `services.cloud_shell`, and `cloudShell.*` values. Permit backend egress to Keystone/Cinder/Zun HTTP/WSS and DNS; Zun compute performs image pulls and needs registry access. Backend Pod `imagePullSecrets` do not authenticate Zun workloads. Preserve WebSocket upgrades on the existing `/api/` ingress.

### Verification and rollback

```bash
npm run test:cloud-shell
npm run test:kolla:contract
# Image build, CLI and real PTY bootstrap smoke are owned by openstack-client's Actions/README.

# Destructive live scenario: approve, CLI, close, home reuse, reset.
# The identity must exactly match the disposable [user] integration credential.
CLOUD_SHELL_LIVE_USER_IDENTITY=cloud-shell-smoke \
CLOUD_SHELL_LIVE_CONFIRM=reset-disposable-home \
npm run test:live:cloud-shell
```

The live target requires a non-production integration user, Redis, enabled Cloud Shell configuration, real Zun/Cinder/Neutron, and the published image. `CLOUD_SHELL_LIVE_USER_IDENTITY` must exactly match the selected integration username, and `CLOUD_SHELL_LIVE_CONFIRM=reset-disposable-home` must be set independently. The test fails before mutation if its initial status has an active session or any existing home, so it cannot adopt or delete an ordinary user's workspace. It resets only the home it created from an absent/inactive baseline. Check catalog/DNS and approved outbound connectivity from the shell without printing tokens. The default maximum session is one hour; validate expiry/reconciliation with contract tests or a dedicated staging deployment rather than lowering production timeouts for a smoke run.

To roll back, deploy `cloud_shell=false` first so no new ticket or WebSocket route is available. After the maximum session window and reconciler cleanup, verify that the dedicated project has no managed Zun containers. Home volumes are not deleted automatically: apply an explicit backup/retention/deletion policy to signature-matching managed volumes, then remove the service-user role and operator-owned network/project last. Never delete tenant volumes or a resource selected only by name.

---


## Domain-isolation rollout prerequisites

Verify the manifest checksums and schema for `090-domain-auth` (`domain_login_policies`, `domain_identity_providers`) and `091-domain-iam` (`domain_enrollments`) before switching API, UI, and workers together. Existing Default users, projects, and grants are not relocated or promoted. Prepare a real Keystone `system:all admin`, explicit domain manager/admin grants, native federation IdP/protocol policy, and SMTP through approved operator procedures. No project-admin compatibility or automatic promotion remains.

Global GitLab configuration/callback and old invitation APIs are removed. Configure OIDC/GitHub in domain IAM; password can be disabled only after actual native login verifies that provider's exact revision. Frontend/API must be same-site; genuinely cross-site deployments need a first-party API proxy. Preserve signing/encryption keys and require domain-less legacy sessions to log in again. Old writers do not enforce the new policies, so mixed-version safety and image-only rollback are not guaranteed. Disposable schema tests are not production qualification without the deployed revision/ledger, restored snapshot, original keys, and backup/restore evidence. See [Auth](api/auth.md) and the canonical [IAM](../api/iam.md) contract.

## ArgoCD GitOps Deployment

Automatically syncs `dev` branch changes to the cluster.

### 1. Install ArgoCD (if not present)

```bash
kubectl create namespace argocd
kubectl apply -n argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
```

### 2. Register Applications

```bash
kubectl apply -f argocd/00-namespace.yaml
kubectl apply -f argocd/01-appproject.yaml
kubectl apply -f argocd/03-ingress.yaml
kubectl apply -f argocd/04-server-config.yaml

# Generate Helm Applications. The generated files contain Secret values;
# never commit them.
backend/.venv/bin/python argocd/generate_helm_application.py dev
KUBECONFIG=/Users/pieroot/code/afterglow/deploy/k8s/kubeconfig \
  kubectl apply -f deploy/k8s/argocd-application-dev.yaml

backend/.venv/bin/python argocd/generate_helm_application.py prod
KUBECONFIG=/Users/pieroot/code/afterglow/deploy/k8s/kubeconfig \
  kubectl apply -f deploy/k8s/argocd-application-prod.yaml
```

`generate_helm_application.py` is the only supported Application generation path.
Both Applications use `helm/afterglow` as their source and include the Helm
valuesObject, `selfHeal`, Image Updater settings, and
`ignoreDifferences` for `afterglow-config`/`afterglow-secrets`.
Do not recreate or apply the removed `argocd/02-application.*.yaml`
Kustomize Applications.

### 3. Verify Sync

```bash
argocd app list
argocd app sync afterglow-dev
argocd app sync afterglow-prod
argocd app get afterglow-dev
```

### 3. Verify Sync

```bash
argocd app list
argocd app sync afterglow-dev
argocd app get afterglow-dev
```

---

## TLS / HTTPS

Use cert-manager to issue Let's Encrypt certificates automatically.

```bash
# Install cert-manager
kubectl apply -f deploy/k8s-template/cert-manager.yaml
```

Create a ClusterIssuer:

```yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-prod
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    email: admin@example.com
    privateKeySecretRef:
      name: letsencrypt-prod
    solvers:
      - http01:
          ingress:
            class: nginx
```

Add TLS to the Ingress:

```yaml
metadata:
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  tls:
    - hosts:
        - afterglow.example.com
      secretName: afterglow-tls
```

---

## Upgrading

### Docker Compose

```bash
# Development: rebuild reviewed current source.
npm run services:up

# Production: synchronize a reviewed published tag/digest, never build locally.
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml pull
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait
```

### Database Schema Migrations

`auto_create_tables` does not add columns to existing tables. Before rolling out an image that references a new ORM column, apply its SQL migration to the production database. Use the logical IDs in `backend/migrations/manifest.txt` to determine the required migrations and order; never rely on a numeric filename prefix alone.

Example for the 2026-08-02 chat message timezone migration, **only on an isolated DB
using the local `afterglow-mariadb` fallback**. If `AFTERGLOW_DATABASE_URL` selects an
external target, this command changes local MariaDB, not that selected DB; it is not
an external-target migration procedure.

```bash
docker compose --env-file .env -f docker-compose.dev.yml exec -T afterglow-mariadb sh -c \
  'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE"' \
  < backend/migrations/070_chat_message_local_timestamps.sql
```

For Kubernetes or an external MariaDB, run the same SQL file through the approved production database access path. Do not place database passwords on the command line or in Git. Confirm both columns before rolling out the backend:

```sql
SHOW COLUMNS FROM chat_messages LIKE 'created_at_local';
SHOW COLUMNS FROM chat_messages LIKE 'created_timezone';
```

### Kubernetes

```bash
# Rolling restart after image, ConfigMap, or Secret updates
kubectl rollout restart deployment/backend -n afterglow
kubectl rollout restart deployment/frontend -n afterglow
kubectl rollout restart deployment/drover -n afterglow
kubectl rollout restart deployment/notion-worker -n afterglow
kubectl rollout status deployment/backend -n afterglow
```

When using ArgoCD, pushing to the `dev` branch triggers an automatic sync.

---

## Troubleshooting

### Backend Cannot Reach OpenStack

```bash
# Check logs
docker compose --env-file .env -f docker-compose.dev.yml logs backend
kubectl logs -f deployment/backend -n afterglow

# Test Keystone connectivity
curl -s https://keystone.example.com:5000/v3 | python3 -m json.tool
```

### Redis Connection Errors

```bash
docker compose --env-file .env -f docker-compose.dev.yml exec redis redis-cli ping
# or
kubectl exec -n afterglow deployment/backend -- redis-cli -u redis://redis:6379 ping
```

### Frontend Cannot Reach the API

1. Confirm `PUBLIC_API_BASE` resolves to a browser-reachable external URL
2. Restart the frontend after changing the domain:
   ```bash
   kubectl rollout restart deployment/frontend -n afterglow
   ```

### Pods Stuck Pending

```bash
kubectl describe pod -l app=backend -n afterglow
# Check PVC binding or resource pressure
kubectl get pvc -n afterglow
kubectl describe nodes
```
