---
title: 시스템 서비스
parent: API 레퍼런스
nav_order: 65
---

# 시스템 서비스 (System Services) API

여러 소규모 보조 서비스 라우터를 한 문서로 묶었습니다: 사용자 공지, 튜토리얼 진행 상태, 모니터링 Service Discovery(SD) 타깃, Grafana 임베드, 사이트 설정·브랜딩, 사용자 크로스-프로젝트 대시보드.

---

## 인증 헤더

대부분의 엔드포인트는 Keystone 인증을 사용합니다.

| 헤더 | 설명 |
|------|------|
| `Authorization` | `Bearer <access_token>` (로그인 응답의 access JWT) |
| `X-Project-Id` | (선택) 프로젝트 UUID — 생략 시 토큰의 프로젝트로 처리, 다른 값이면 rescope |

> 예외: **모니터링 SD 타깃**(`/api/v1/sd/...`)은 Keystone 헤더가 아니라 `Authorization: Bearer <monitoring_sd_token>`을 사용합니다. **사이트 설정 공개 엔드포인트**(`GET /api/v1/site-config`, `GET /api/v1/site-config/assets/{slot}`)는 인증이 필요 없습니다.

---

## 목차

1. [공지 (Announcements)](#1-공지-announcements)
2. [튜토리얼 (Tutorials)](#2-튜토리얼-tutorials)
3. [모니터링 SD 타깃 (Service Discovery)](#3-모니터링-sd-타깃-service-discovery)
4. [Grafana 임베드](#4-grafana-임베드)
5. [사이트 설정 / 브랜딩 (Site Config)](#5-사이트-설정--브랜딩-site-config)
6. [사용자 대시보드 (User Dashboard)](#6-사용자-대시보드-user-dashboard)

---

## 1. 공지 (Announcements)

> 태그: `announcements`
> 기본 경로: `/api/v1/announcements`

호출자에게 타겟된 공지를 수신하고 읽음 처리합니다. 타겟팅 판별은 **항상 서버가 `token_info`(user_id/project_id)로 계산**하며, 클라이언트가 타겟 파라미터를 보내지 않습니다(IDOR 방지).

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/announcements` | 본인에게 타겟된 활성 공지 목록 |
| `GET` | `/api/v1/announcements/unread-count` | 읽지 않은 공지 수 |
| `POST` | `/api/v1/announcements/{announcement_id}/read` | 공지 읽음 처리 |

### GET /api/v1/announcements

호출자에게 타겟된 활성 공지(전체 / 본인 프로젝트 / 본인 유저)만 반환합니다.

**응답 (200 OK)** — `AnnouncementUserResponse[]`

```json
[
  {
    "id": 1,
    "created_at": "2026-01-01T00:00:00Z",
    "created_by_username": "admin",
    "title": "정기 점검 안내",
    "body": "...",
    "severity": "info",
    "starts_at": null,
    "ends_at": null,
    "is_read": false
  }
]
```

### GET /api/v1/announcements/unread-count

**응답 (200 OK)**: `{ "unread_count": 3 }`

프론트엔드 shell은 로그인 직후와 project scope 변경 직후 미읽음 수를 조회하고 60초 주기 polling을 보조로 유지합니다. 미읽음 공지가 있으면 header 알림 버튼에 작은 danger 점멸 점과 count가 포함된 접근성 이름을 표시하며, reduced-motion 환경에서는 점을 정적으로 유지합니다. 알림함의 발송자 표시는 관리자 전용 생성 경계를 드러내기 위해 `created_by_username (관리자)` 형식을 사용합니다.

### POST /api/v1/announcements/{announcement_id}/read

읽음 처리 전 타겟팅을 서버에서 재검증합니다. 다른 유저/프로젝트 대상 공지는 (구분되지 않게) `404`로 응답합니다. 저장소 장애 시 `503`.

**응답**: `204 No Content`

---

## 2. 튜토리얼 (Tutorials)

> 태그: `tutorials`
> 기본 경로: `/api/v1/tutorials`

사용자별 튜토리얼(투어) 진행 이력을 관리합니다. `user_id`는 항상 서버가 `token_info`로 계산합니다(IDOR 방지). `tour_id`/`status`는 서비스 레이어에서 화이트리스트로 검증합니다.

현재 허용 ID는 `vm-create`, `volume`, `drover`, `waygate`, `images`, `admin-images`, `admin-compute`, `admin-storage`, `admin-library`, `admin-waygate`, `admin-network`, `admin-containers`, `admin-key-manager`, `admin-monitoring`, `admin-system`, `admin-identity`입니다. 새 이미지 두 투어는 사용자·관리자 목록의 최상단 업로드 옆에서 시작하는 읽기 전용 안내이며 업로드를 실행하지 않습니다. ID 추가는 기존 사용자별 upsert 테이블을 재사용하며 새 schema나 native cloud 권한을 추가하지 않습니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/tutorials/status` | 본인의 투어 진행 상태 맵 |
| `POST` | `/api/v1/tutorials/{tour_id}/status` | 특정 투어 상태 기록(upsert) |

### GET /api/v1/tutorials/status

**응답 (200 OK)**

```json
{ "statuses": { "images": "completed", "volume": "dismissed" } }
```

기록이 없는 투어는 키에 없습니다(프론트에서 강조 대상으로 판단). 값은 `completed` 또는 `dismissed`.

### POST /api/v1/tutorials/{tour_id}/status

본인의 특정 투어 상태를 기록합니다.

```json
{ "status": "completed" }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `status` | string | 예 | 허용값: `completed`, `dismissed`. 위반 시 `422` |

- 저장소 장애 시 `503`.
- 허용 목록에 없는 `tour_id`는 DB 접근 전에 `422`로 거부합니다. 조회는 기존대로 DB 미설정/장애 시 빈 상태 맵으로 반환하지만 저장 성공을 합성하지 않습니다.

**응답**: `204 No Content`

---

## 3. 모니터링 SD 타깃 (Service Discovery)

> 태그: `sd-targets`
> 기본 경로: `/api/v1/sd`

Prometheus `http_sd_config` 호환 타깃 목록을 노출합니다. Nova admin 연결로 all-tenants 조회하며, 60초 Redis 캐시로 호출 부하를 제어합니다.

> **인증:** Keystone 헤더가 아니라 `Authorization: Bearer <monitoring_sd_token>`를 사용합니다. `monitoring_sd_token`(설정값)과 `hmac.compare_digest`로 타이밍 안전 비교합니다. 미설정 시 `503`, 헤더 누락/불일치 시 `401`.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/sd/prometheus/targets` | `ACTIVE` VM의 node_exporter/dcgm_exporter 타깃 (GPU flavor 또는 자가 등록 VM) |
| `GET` | `/api/v1/sd/prometheus/libvirt-targets` | compute 노드별 libvirt_exporter 타깃 |
| `POST` | `/api/v1/sd/dcgm/register` | GPU 게스트 설치기의 dcgm_exporter 자가 등록 (인증 값 없음, 서버 검증) |

### GET /api/v1/sd/prometheus/targets

Nova 상태가 `ACTIVE`인 VM의 수집 주소(floating IP가 없는 네트워크의 사설 fixed IPv4, 없으면 floating IPv4, 없으면 fixed 주소)로 `node_exporter` 타깃을, GPU flavor VM은 추가로 `dcgm_exporter` 타깃을 노출합니다. `SHUTOFF`·`SHELVED_OFFLOADED` 등 비활성 VM은 수집해도 항상 실패하므로 내보내지 않으며, 그 VM의 설치기 등록은 Nova에 남아 있는 동안 유지되어 다시 `ACTIVE`가 되면 바로 수집됩니다.

**응답 (200 OK)** — Prometheus http_sd 타깃 그룹 배열

```json
[
  {
    "targets": ["10.0.0.5:9100"],
    "labels": {
      "instance": "vm-1",
      "project_id": "...",
      "flavor": "gpu.a100",
      "gpu_flavor": "true",
      "job": "node_exporter"
    }
  },
  {
    "targets": ["10.0.0.5:9400"],
    "labels": { "...": "...", "job": "dcgm_exporter" }
  }
]
```

### GET /api/v1/sd/prometheus/libvirt-targets

compute 노드별 `host_ip:libvirt_exporter_port`를 단일 그룹으로 노출합니다. libvirt_exporter는 hypervisor 측에서 실행되므로 게스트 OS의 node_exporter 설치 여부와 무관하게 모든 VM 메트릭을 커버합니다.

> kolla `enable_prometheus_libvirt_exporter: yes` 설정 후 reconfigure가 필요합니다.

### POST /api/v1/sd/dcgm/register

GPU 게스트 설치기(`install-gpu-monitoring.sh`; 기본값은 설치기를 제공한 Afterglow origin)가 호출합니다. 요청 본문은 `{"instance_id": "<Nova UUID>"}` 하나뿐이며 Bearer 토큰이 없습니다. 서버는 본문 값을 신뢰하지 않습니다. Nova admin 연결로 인스턴스의 상태(`ACTIVE`)와 수집 주소(floating IP가 없는 네트워크의 사설 fixed IPv4, 없으면 floating IPv4, 없으면 fixed 주소. router 뒤 tenant 네트워크는 floating IP로만 도달)를 읽고, 그 주소의 dcgm_exporter 포트(`/metrics`)에서 `DCGM_FI_DEV_GPU_UTIL` 샘플을 직접 확인한 경우에만 Redis 해시 `afterglow:sd:dcgm:registered`에 등록합니다. IP와 label은 전부 Nova 값이고 요청 값은 인스턴스 식별에만 쓰입니다. 분당 10회로 제한됩니다.

| 상태 | 의미 |
|------|------|
| `200` | `{"instance_id", "target", "registered": true}` |
| `404` | Nova에 없는 인스턴스 |
| `409` | `ACTIVE`가 아니거나 fixed IP 없음 |
| `422` | UUID 형식이 아닌 `instance_id` |
| `502` | Afterglow가 exporter 포트에서 GPU 메트릭을 확인하지 못함 (보안 그룹·exporter 상태) |
| `503` | Nova 조회 또는 등록 저장소 장애 |

등록된 인스턴스는 `GET /api/v1/sd/prometheus/targets`에 `job=dcgm_exporter`, `registered="true"` 그룹으로 즉시 추가됩니다(이미 GPU flavor로 노출된 VM은 중복하지 않음). Nova 목록에서 사라진 인스턴스의 등록은 10분 이상 지난 뒤 SD 조회 때 정리됩니다. Prometheus가 이 엔드포인트를 `http_sd_configs`로 읽을 때만 효과가 있습니다(Helm 기본). Kolla의 `openstack_sd_configs` job은 이 목록을 사용하지 않습니다.

---

## 4. Grafana 임베드

> 태그: `grafana-auth`
> 기본 경로: `/api/v1/grafana`

Grafana 대시보드 임베드를 지원합니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/grafana/dashboards` | 대시보드 UID 매핑 + 기본 URL |

### GET /api/v1/grafana/dashboards

Grafana 기본 URL과 대시보드 UID 매핑을 반환합니다. 미설정 시 `grafana_url`은 빈 문자열이며 항상 `200`을 반환합니다(프론트엔드가 `grafana_url` 유무로 빈 상태 판단).

**응답 (200 OK)**

```json
{
  "grafana_url": "https://grafana.example.com",
  "dashboards": {
    "node": "...", "node-temperatures": "kolla-node-temperatures",
    "rabbitmq": "...", "mysqld": "...", "proxysql": "afterglow-proxysql",
    "memcached": "...", "valkey": "kolla-valkey",
    "etcd": "...", "haproxy": "...", "libvirt": "...", "openstack": "...",
    "ceph": "...", "instance-cpu": "...", "instance-gpu": "..."
  }
}
```

이 조회는 fresh 시스템 관리자 인가가 필요한 관리자 전용 API입니다. 일반 사용자에게는 인프라 UID catalog를 제공하지 않습니다. Grafana 자체 인증·접근 정책은 별도로 적용됩니다.

공유 `GrafanaEmbed`는 dashboard(`/d/`)와 개별 panel(`/d-solo/`) URL에 `kiosk&hideLogo=1`을 전달한다. Grafana의 공식 kiosk 옵션으로 `Powered by Grafana` footer를 렌더링하지 않아 넓은 iframe에서 sticky footer가 스크롤 중 차트를 가리는 문제를 방지한다. iframe 높이·시간 범위·`var-*` 필터·panel ID·인증·CSP는 유지하며 cross-origin CSS 주입이나 Grafana 서버 설정 변경은 하지 않는다. 지원 값은 [upstream `shouldHideDashboardKioskFooter`](https://github.com/grafana/grafana/blob/ba8852f1f2770cfda48a93fbf7eb647e4f369f45/public/app/features/dashboard-scene/pages/utils.ts)에 따른다.

관리자 메뉴 **모니터링 → ProxySQL** (`/admin/monitoring/proxysql`)은 `proxysql` 키로 기존 **ProxySQL — MariaDB 접속 경로** 대시보드를 임베드합니다. MySQL 모니터링은 그대로 유지됩니다.

`afterglow.conf`의 `[monitoring.dashboards].proxysql_uid`로 다른 UID를 지정할 수 있습니다. 우선순위는 `GRAFANA_DASHBOARD_PROXYSQL_UID` 환경 변수 → TOML → 기본값 `afterglow-proxysql`이며, Kubernetes 설정 생성기와 Helm의 `monitoring.dashboards.proxysqlUid`도 같은 설정을 제공합니다. `[monitoring].grafana_base_url`에 지정한 Grafana에 해당 UID의 대시보드가 이미 있어야 합니다. Afterglow는 대시보드나 exporter를 새로 생성하지 않으며 기존 Grafana origin의 CSP 허용과 임베드 정책을 재사용합니다.

관리자 메뉴 **모니터링 → 서버 온도** (`/admin/monitoring/temperatures`, 노드 다음)는 `node-temperatures` 키의 **서버 온도 / CPU · 메모리 · 전체 센서** 대시보드를 같은 fill iframe으로 표시합니다. 기본 최근 6시간·브라우저 시간대·자동 새로고침이며 job/instance/chip/sensor는 전체로 시작하고 Grafana 안에서 필터를 변경할 수 있습니다. Datasource는 Grafana에 저장된 기본 선택을 사용합니다.

UID 우선순위는 `GRAFANA_DASHBOARD_NODE_TEMPERATURES_UID` → `[monitoring.dashboards].node_temperatures_uid` → `kolla-node-temperatures`입니다. Kubernetes 생성기와 Helm `monitoring.dashboards.nodeTemperaturesUid`를 동기화합니다. 기존 `[monitoring].grafana_base_url`·CSP·관리자 접근 경계·테마를 재사용하며 새 exporter나 대시보드를 생성하지 않습니다.

관리자 메뉴 **모니터링 → Valkey** (`/admin/monitoring/valkey`, Memcached 다음)는 `valkey` 키의 **Valkey / Overview · 성능 · 복제** 대시보드를 같은 fill iframe으로 표시합니다. 기본 최근 1시간·브라우저 시간대·자동 새로고침이며 서버(`hostname`)와 DB(`db`)는 전체로 시작하고 Grafana 안에서 필터를 변경할 수 있습니다. Datasource는 Grafana에 저장된 기본 선택을 사용합니다.

UID 우선순위는 `GRAFANA_DASHBOARD_VALKEY_UID` → `[monitoring.dashboards].valkey_uid` → `kolla-valkey`입니다. Kubernetes 생성기와 Helm `monitoring.dashboards.valkeyUid`를 동기화합니다. 대시보드는 `valkey-server`·`valkey-sentinel` job을 수집하는 기존 Prometheus 데이터소스에 의존하며, Afterglow는 exporter나 대시보드를 새로 생성하지 않고 기존 `[monitoring].grafana_base_url`·CSP·관리자 접근 경계·테마를 재사용합니다.

---

## 5. 사이트 설정 / 브랜딩 (Site Config)

> 태그: `site`
> 기본 경로: `/api/v1/site-config`

공개 사이트 설정과 브랜딩(로고·파비콘) 에셋을 제공합니다. 조회는 공개, 브랜딩 관리는 admin 전용입니다.

| 메서드 | 경로 | 인증 | 설명 |
|--------|------|------|------|
| `GET` | `/api/v1/site-config` | 불필요 | 공개 사이트 설정(이름·설명·로고·서비스 활성화 맵) |
| `GET` | `/api/v1/site-config/assets/{slot}` | 불필요 | 브랜딩 에셋(로고/파비콘) 바이너리 |
| `GET` | `/api/v1/site-config/admin/branding` | admin | 브랜딩 슬롯 상태 |
| `POST` | `/api/v1/site-config/admin/branding/{slot}` | admin | 브랜딩 에셋 업로드 |
| `DELETE` | `/api/v1/site-config/admin/branding/{slot}` | admin | 브랜딩 에셋 초기화 |

### GET /api/v1/site-config

인증 없이 사이트 표시 이름·설명·로고 경로 및 서비스 활성화 여부를 반환합니다.

**응답 (200 OK)** — `PublicSiteConfigResponse`

```json
{
  "site_name": "Afterglow",
  "site_description": "...",
  "logo_path": "/afterglow-logo.svg",
  "logo_dark_path": "/afterglow-logo.svg",
  "logo_light_path": "/afterglow-logo.svg",
  "favicon_path": "/favicon.svg",
  "services": {
    "magnum": false, "manila": true, "zun": false, "k3s": true,
    "trove": false, "swift": true, "barbican": true, "vpn": false, "chat": false
  }
}
```

위 경로는 bundled 기본값입니다. 설정된 커스텀 경로와 DB에 업로드된 로고의 기존 우선순위는 유지하며 초기화는 업로드만 지우고 설정값으로 되돌립니다. 로그인은 같은 SVG wordmark를 앱 테마에 맞춰 표시합니다. 기본·빈 로고를 사용하는 랜딩 header/footer와 사용자·관리자 sidebar는 `/afterglow-symbol.svg`를 사용합니다. 제거된 `/logo.png`, `/logo-white.png`, `/logo-dark.png`, `/favicon.ico`를 명시한 외부 운영 설정은 새 이미지 배포와 함께 새 경로로 이관해야 하며 legacy alias는 제공하지 않습니다.

### GET /api/v1/site-config/assets/{slot}

브랜딩 에셋 바이너리를 반환합니다. `?v=<sha 접두>`가 자산 해시와 일치하면 `Cache-Control: public, max-age=31536000, immutable`, 아니면 `max-age=60`. 응답에 `X-Content-Type-Options: nosniff`를 포함합니다. 슬롯/버전 불일치 시 `404`.

### 브랜딩 관리 (admin 전용)

- `GET /admin/branding` — 슬롯 정의, 유효(effective) 값, 업로드된 에셋 상태를 반환.
- `POST /admin/branding/{slot}` — `multipart/form-data`로 에셋 업로드(`file`). 검증 실패 시 `400`, 저장소 장애 시 `503`.
- `DELETE /admin/branding/{slot}` — 슬롯 에셋을 초기화.

모두 `require_admin` 의존성으로 보호되며 `BrandingStatusResponse`를 반환합니다.

Bundled SVG 사용과 관리자 업로드 허용 형식은 별개입니다. 관리자 업로드는 기존 1 MiB 제한과 raster magic-byte 검증을 유지하며 SVG/XML·위장 이미지는 계속 거부합니다.

---

## 6. 사용자 대시보드 (User Dashboard)

> 태그: `user-dashboard`
> 기본 경로: `/api/v1/user-dashboard`

현재 Keystone membership으로 확인한 프로젝트마다25종 사용자 inventory를 독립 조회합니다. 관리자 전체 목록이나 서비스 계정으로 권한을 확대하지 않습니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/user-dashboard/summary` | 크로스-프로젝트 리소스 요약 |

### GET /api/v1/user-dashboard/summary

사용자의 현재 membership을 조회한 뒤 프로젝트별 caller-scoped 자격과 현재 서비스 leaf 권한으로 조회합니다. Membership 거부는403, 조회 장애는503입니다. 개별 서비스의 거부·비활성·장애는 해당 category 상태로 반환하고 나머지 inventory는 계속 제공합니다. 기본 조회는 cache를 우회하며 `?cache=true`는 저장된 snapshot을 사용할 수 있고 `?refresh=true`는 새 조회 결과로 snapshot을 갱신합니다. 지원되지 않는 `no_cache`/`refresh_cache` query는 사용하지 않습니다.

**응답 (200 OK)**

| 필드 | 타입 | 설명 |
|------|------|------|
| `user_id` | string | 현재 사용자 UUID; UI snapshot 소유자 |
| `current_project_id` | string | 현재 scoped 프로젝트 UUID |
| `projects[]` | object | `project_id`, `project_name`, `resources`, `usage` |
| `projects[].resources[category]` | object | `state`, `count`, `items`, 선택적 안전한 `error` |
| `state` | enum | `ready`, `disabled`, `denied`, `failed` |
| `count` | number 또는 null | 모든 페이지를 끝까지 읽은 `ready`만 정확한 수; 나머지는null |
| `items[]` | object | `id`, `name`, `status`, `project_id`, `project_name`, `owner_scope`, `owner_id`, `href`; VM/볼륨의 선택적 안전한 사용량 메타데이터 |
| `usage` | object | `vcpus`, `ram_mb`, `storage_gb`; 증명할 수 없는 값은null |
| `totals.resources[category]` | object | `state`, `count`, `known_count`; 일부만 확인되면`partial`·null과 확인된 부분 합계 |
| `totals.usage` | object | 프로젝트별 사용량의 합계; 미확인 사용량을0으로 대체하지 않음 |

Category는 `instances`, `volumes`, `floating_ips`, `networks`, `subnets`, `routers`, `security_groups`, `load_balancers`, `images`, `keypairs`, `database_instances`, `database_backups`, `k3s_clusters`, `waygate_gateways`, `containers`, `magnum_clusters`, `shares`, `share_snapshots`, `share_networks`, `security_services`, `buckets`, `volume_snapshots`, `volume_backups`, `packages`, `secrets`입니다. 이미지·볼륨·스냅샷처럼 관계가 있는 자원을 하나의 고유 자원 총합으로 더하지 않습니다. Keypair는 사용자 범위로 합계에서 중복 제거합니다.

네이티브/SDK pagination은 끝까지 읽고 continuation 오류·순환 시 정확한 count를 주장하지 않습니다. Swift는 버킷 목록·account aggregate, Barbican은 secret metadata만 읽으며 객체 본문·secret payload·kubeconfig·키는 반환하지 않습니다. Package native context와 namespace를 cache보다 먼저 재검증하고 cache는 사용자·프로젝트·역할 fingerprint에 묶습니다. 다른 프로젝트 item의 `href`는 해당 프로젝트로 전환한 뒤 사용해야 합니다.
