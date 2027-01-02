---
title: 유니온 레이어 (Union)
parent: API 레퍼런스
nav_order: 30
---

# 유니온 레이어 (Union) API

> ⚠️ **`/api/v1/union` 표면은 제거되었다 (2026-07-27, Palimpsest 통합).**
> 인프라(중앙 Manila share, CephX keyring, Builder VM)가 배포된 적이 없는 2세대 설계였다.
> 이 문서에서 `/api/v1/union/...` 로 시작하는 절은 **더 이상 존재하지 않는 엔드포인트**다.
>
> - 레이어 정체성·검색·부모 체인 → **`/api/v1/palimpsest/layers`**, `/layers/{id}/ancestors`
> - 관리자 백필·전체 조회 → **`/api/v1/admin/palimpsest/...`**
> - 도메인 정의와 digest 규칙 → **[`docs/palimpsest.md`](../palimpsest.md)**
>
> `/api/v1/admin/libraries`의 관리자 build/import/consume 경로는 유지합니다. 지원하지 않던 일반 사용자 `/api/v1/libraries/squashfs` 조회·consume 경로와 VM wizard 옵션은 제거했습니다. 파일 스토리지 관리에 쓰이는 별도 `/api/v1/libraries` 카탈로그는 유지합니다.

> 태그: `admin-libraries`
> 기본 경로: `/api/v1/admin/libraries`
> 인증: `Authorization: Bearer <access_token>` · `X-Project-Id`(선택, rescope용)

관리자 레이어 API는 봉인된 SquashFS를 VM의 OverlayFS lower로 소비한다. 빌드/봉인은 Manila NFS share를 유지하며 소비는 기본 NFS 또는 명시적인 protected Glance RBD source와 VM별 readonly Cinder volume을 사용한다. 실제 provider·membership·quota·RO 준비 조건을 통과하지 못한 block 요청을 NFS로 대체하지 않는다.

### 현재 catalog·사용자 환경 경로 (2026-10-25 source)

새 `/api/v1/admin/palimpsest/catalog` 목록·상세는 managed SQL와 native Hub를 명시적으로 분리하고 기록된 생성 출처·부모/자식·묶음 참조를 side-effect-free로 반환한다. `/api/v1/palimpsest/catalog/assets`는 native visible bundle, `/environments`는 공개·봉인된 관리형 환경, `/api/v1/palimpsest/packages?q=`는 현재 프로젝트의 이름·태그 서버 검색이다. 사용자 생성은 새 `/catalog/environments/{id}/consume`의 revision-bound caller-project 경로이며 위의 관리자-only `/admin/libraries/consume`를 재사용해 권한을 확장하지 않는다. 작업 추적/명시적 자원 정리는 `GET/DELETE /catalog/environments/consumes/{id}`다. 요청·응답·권한·paging·local CLI 선행 조건은 [현재 계약](../palimpsest.md#46a-이름-기반-에셋-탐색과-관리자-계보-2026-10-25-source)을 따른다. 기존 일반 wizard squashfs 경로는 계속 제거 상태다.

이 API는 **경로 접두사가 다른 두 서브시스템**으로 구성됩니다. 두 시스템은 데이터 모델이 다르므로 혼동하지 않도록 주의합니다.

| 서브시스템 | 접두사 | 소스 | 레이어 식별자 | 저장소 | 설명 |
|------------|--------|------|----------------|--------|------|
| **Union 레이어** | `/api/v1/union` | `union/layers.py` | `sha256:<64hex>` (content-addressable) | CephFS + OverlayFS | `union.md` 설계 문서 구현. seal/fork/snapshot, single-parent 상속, 템플릿. |
| **squashfs 라이브러리 (관리자)** | `/api/v1/admin/libraries` | `union/layer_ops.py`, `union/layer_block_sources.py` | 정수 artifact ID | Manila NFS 및 선택적 RBD Glance/Cinder | 봉인·정확한 import 계보·명시적 transport와 내구성 소비/회수. **전 엔드포인트 관리자 전용.** |

> **주의:** `sha256` content-addressable 모델(Union 레이어)과 정수 artifact 모델(squashfs 라이브러리)은 별개입니다. `POST /api/v1/admin/libraries/build`가 만드는 artifact는 sha256 content-addressable 레이어가 아닙니다.

---

## 목차

1. [핵심 개념](#핵심-개념)
2. [엔드포인트 목록](#엔드포인트-목록)
3. [상세 — Union 레이어 (`/api/v1/union`)](#상세--union-레이어-apiv1union)
4. [상세 — squashfs 라이브러리 (`/api/v1/admin/libraries`)](#상세--squashfs-라이브러리-apiv1adminlibraries)

---

## 핵심 개념

> 이 절은 **Union 레이어(`/api/v1/union`)** 서브시스템에 한정된 개념입니다. squashfs 라이브러리는 정수 artifact ID와 `kind` 계약을 사용하며, 아래의 content-addressable/seal/fork 모델을 따르지 않습니다.

- **Content-addressable & immutable.** 레이어 ID는 diff 트리의 sha256 해시(`sha256:<64hex>`)입니다. 같은 내용은 항상 같은 ID를 가지며, 한 번 봉인(seal)되면 영원히 불변입니다.
- **Single-parent 상속.** 각 레이어는 부모를 0개(최상위) 또는 1개(`parent_id`) 가지는 linked list 구조입니다. leaf 레이어를 지정하면 조상 체인이 자동 확정됩니다. (다중 부모 `parent_ids`는 실험적 opt-in.)
- **3중 잠금(3-lock) 불변성.** 봉인 시 (1) 파일 권한(`chmod a-w`), (2) immutable 비트(`chattr +i`), (3) DB `sealed=true`로 쓰기를 애플리케이션 레벨에서 거부합니다.
- **삭제 제약(GC).** 자식 레이어가 있거나, 템플릿이 참조하거나, 활성 마운트가 있으면 삭제할 수 없습니다(leaf에서만 GC 허용).
- **RW → sealed → fork 라이프사이클.** 새 레이어는 RW 상태로 등록되고, 봉인되면 불변이 됩니다. 봉인된 레이어를 기반으로 새 작업을 하려면 fork로 새 RW 레이어를 파생합니다(재빌드는 덮어쓰기가 아니라 새 해시 추가).

```mermaid
stateDiagram-v2
    [*] --> RW: POST /layers (관리자)
    RW --> Sealed: POST /layers/{id}/seal (관리자)
    Sealed --> RW_child: POST /layers/{id}/fork (관리자)
    RW_child --> Sealed_child: seal
    Sealed --> Snapshot: POST /layers/{id}/snapshot
    Snapshot --> Sealed: POST /layers/{id}/restore
    Sealed --> [*]: DELETE /layers/{id} (자식·템플릿·마운트 없을 때만)
    note right of Sealed
        불변(3-lock).
        재빌드는 fork로 새 해시 파생.
    end note
```

### 인가 모델 (Union 레이어)

- **인증:** 대부분의 엔드포인트는 `Authorization: Bearer <access_token>`(+ 선택적 `X-Project-Id`, `get_token_info`)를 요구합니다.
  - **예외:** `POST /mounts`와 `POST /mounts/{id}/unmount`는 사용자 토큰이 아니라 **VM Bearer 토큰**(`Authorization: Bearer <token>`)을 요구합니다. VM health 토큰만 허용하며, 없거나 유효하지 않으면 401입니다.
- **관리자 판별:** 쓰기·파괴적 작업은 핸들러 내부 `_require_admin`(토큰의 `is_system_admin`)으로 검사하며, 관리자가 아니면 403입니다.
- **프로젝트 격리(`_can_access_layer`):**
  - 관리자는 모든 레이어에 접근.
  - `project_id`가 `null`인 **공유 레이어**는 누구나 접근.
  - 그 외에는 토큰의 `project_id`와 일치할 때만 접근하며, 불일치 시 **404**(존재 은닉)를 반환합니다.

---

## 엔드포인트 목록

### Union 레이어 — 사용자 호출 가능 (`/api/v1/union`)

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/union/layers` | 레이어 목록 (이름 필터, 페이지네이션, 프로젝트 격리) |
| `GET` | `/api/v1/union/layers/{layer_id}` | 레이어 상세 |
| `GET` | `/api/v1/union/layers/{layer_id}/ancestors` | 조상 체인 (base-first, lowerdir 조립용) |
| `GET` | `/api/v1/union/layers/{layer_id}/dependents` | 직접 자식 레이어 목록 |
| `GET` | `/api/v1/union/templates` | 템플릿 목록 |
| `GET` | `/api/v1/union/templates/{name}/{version}` | 템플릿 상세 (resolved_stack 포함) |
| `GET` | `/api/v1/union/stats/storage` | 스토리지 사용량 통계 |

### Union 레이어 — 관리자 전용 (`/api/v1/union`)

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/union/layers` | 새 레이어 등록 |
| `DELETE` | `/api/v1/union/layers/{layer_id}` | 레이어 삭제 (자식/템플릿/마운트 있으면 409) |
| `POST` | `/api/v1/union/layers/{layer_id}/seal` | 레이어 봉인 (불변화) |
| `POST` | `/api/v1/union/layers/{layer_id}/fork` | 봉인 레이어에서 RW 레이어 파생 |
| `POST` | `/api/v1/union/layers/{layer_id}/snapshot` | Manila share 스냅샷 생성 |
| `POST` | `/api/v1/union/layers/{layer_id}/restore` | Manila share 스냅샷 복원 |
| `POST` | `/api/v1/union/templates` | 새 템플릿 생성 |
| `DELETE` | `/api/v1/union/templates/{name}/{version}` | 템플릿 삭제 |
| `POST` | `/api/v1/union/builder/access` | 빌더 VM에 `layer-store-rw` CephX 접근 부여 |
| `DELETE` | `/api/v1/union/builder/access/{access_id}` | 빌더 CephX 접근 회수 |
| `POST` | `/api/v1/union/user/access` | 사용자 VM에 `layer-store-ro` CephX 접근 부여 |
| `DELETE` | `/api/v1/union/user/access/{access_id}` | 사용자 CephX 접근 회수 |

### Union 레이어 — VM Bearer 토큰 전용 (`/api/v1/union`)

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/union/mounts` | 마운트 기록 추가 (VM Bearer) |
| `POST` | `/api/v1/union/mounts/{mount_id}/unmount` | 마운트 해제 기록 (본인 마운트만) |

### squashfs 라이브러리 — 관리자 전용 (`/api/v1/admin/libraries`)

> 이 그룹의 **모든** 엔드포인트는 `Depends(require_admin)` — 관리자 전용입니다.

관리자 UI(`/admin/libraries`)의 **새 빌드/VM 생성은 Dockerfile 작업** 한곳에서 시작한다. URL·파일·직접 작성은 inline 경로를, 커밋 SHA로 고정한 GitHub context는 `/imports/dockerfile`을 사용한다. 기존 `/build`, `/consume`, `/profiles` API는 이미 만들어진 artifact/공개 프로필과 외부 호출자를 위해 남아 있지만 별도 관리자 생성 폼은 없다. 과거 build/artifact/profile/consume 기록은 계속 조회·공개 설정·삭제할 수 있다.

화면은 기본 레이어 탐색과 `catalog/studio/profiles/artifacts/builds/instances` URL 탭으로 분리한다. Studio는 실제 active Glance UUID 또는 검증된 봉인 profile leaf/digest를 기존 FROM/lint 계약으로 확정하거나 사용자가 기존 Dockerfile을 명시적으로 입력한 뒤 열린다. 새로운 backend 입력 필드·fallback base·권한 우회는 없다. 기반을 바꿀 때 기존 Dockerfile 본문을 보존하며 실제 잘못된 FROM은 계속 lint 오류다. 새 탭 구조는 위 API의 불변 artifact/import 계보와 정리 정책을 변경하지 않는다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/admin/libraries/base-images` | 빌더/소비 VM 부팅용 Ubuntu Glance 이미지 목록 |
| `POST` | `/api/v1/admin/libraries/imports/dockerfile` | Dockerfile로부터 레이어 임포트 작업 생성 |
| `GET` | `/api/v1/admin/libraries/imports` | 임포트 작업 목록 |
| `GET` | `/api/v1/admin/libraries/imports/{import_id}` | 임포트 작업 상세 |
| `POST` | `/api/v1/admin/libraries/build` | squashfs 레이어 빌드 시작 (백그라운드) |
| `GET` | `/api/v1/admin/libraries/builds` | 빌드 목록 (최대 50) |
| `GET` | `/api/v1/admin/libraries/builds/{build_id}` | 빌드 상세 + 라이브 VM 상태·콘솔 |
| `POST` | `/api/v1/admin/libraries/builds/{build_id}/cancel` | 진행 중 빌드 취소 |
| `POST` | `/api/v1/admin/libraries/consume` | NFS 기본 또는 명시적 block; completed import의 정확한 IDs로 소비 |
| `GET` | `/api/v1/admin/libraries/consumes` | 소비 인스턴스 목록 |
| `GET` | `/api/v1/admin/libraries/consumes/{consume_id}` | 소비 인스턴스 상세 + 라이브 Nova 상태 |
| `DELETE` | `/api/v1/admin/libraries/consumes/{consume_id}` | block 전용 durable cleanup, managed Manila/FIP 선행 회수 |
| `PUT`, `GET` | `/api/v1/admin/libraries/artifacts/{artifact_id}/block-source` | exact sealed-byte RBD source 게시/내구성 상태 |
| `GET` | `/api/v1/admin/libraries/artifacts` | 빌드된 artifact 목록 (lineage/삭제 메타 포함) |
| `GET` | `/api/v1/admin/libraries/artifacts/{artifact_id}/delete-preview` | artifact 삭제 가능 여부/차단 사유 |
| `PATCH` | `/api/v1/admin/libraries/artifacts/{artifact_id}/publication` | artifact 공개/비공개 설정 |
| `DELETE` | `/api/v1/admin/libraries/artifacts/{artifact_id}` | artifact 삭제 (차단 사유 없는 leaf만) |
| `POST` | `/api/v1/admin/libraries/profiles` | 프로필 생성/갱신 (upsert) |
| `GET` | `/api/v1/admin/libraries/profiles` | 프로필 목록 |
| `GET` | `/api/v1/admin/libraries/profiles/{profile_name}` | 프로필 상세 |
| `PATCH` | `/api/v1/admin/libraries/profiles/{profile_name}/publication` | 프로필 공개/비공개 설정 |
| `DELETE` | `/api/v1/admin/libraries/profiles/{profile_name}` | 프로필 삭제 (활성 소비 없을 때만) |

별도 Palimpsest 관리자 route(`POST /api/v1/palimpsest/builds/dockerfile`, `/lint`, `/plan`, `/fetch-url`)도 `require_admin`이며, inline Dockerfile은 빌드 컨텍스트가 없어 `COPY`/`ADD`를 거부한다. `FROM`만 있어도 전체 Glance root artifact를 빌드한다. `/fetch-url`은 1 MiB로 응답 크기를 제한하고 모든 DNS 응답이 공인 주소인지 확인한 뒤 검증한 IP에 연결을 고정한다. 자동 리다이렉트를 따르지 않고 각 Location을 다시 검사한다. UI는 가져온 결과를 편집기에 채울 뿐 빌드를 자동 시작하지 않는다.

Dockerfile import 응답·상세의 `artifact_ids`는 `dockerfile-root`에서 마지막 delta까지 root→child 순서다. 선택적 `consumer`로 생성된 consume 레코드도 같은 순서를 유지해 부모 링크·봉인을 검사한다. 소비 VM의 NFS manifest에 기록할 때만 child→root OverlayFS 순서로 뒤집는다.
작업 응답의 `dockerfile_digest`는 생성 당시 Dockerfile의 SHA-256이며, 이전 임포트 기록에는 `null`이다. 관리자 작업 상세는 digest가 있는 완료 작업에만 artifact 소비 버튼을 제공하고, 이전 기록은 읽기 전용으로 남긴다. 서버는 버튼의 표시 여부에 의존하지 않고 요청 시 실제 첫 artifact의 `dockerfile-root` 종류와 전체 봉인된 계보를 다시 확인한다.

---

## Hub 아티팩트 조회 BFF (현행)

`/palimpsest/packages`의 Hub 탭은 아래 `/api/v1/palimpsest/hub` 경로를 사용한다. Browser `Authorization: Bearer <access JWT>`와 선택 `X-Project-Id`는 서버의 현재 membership/service 권한을 통과해야 한다. Native package key·Keystone token을 browser 자격 대신 넣지 않는다.

| 메서드·suffix | 계약 |
|---|---|
| `GET /me` | 현재 user/project·roles·verified system-admin flag와 inventory/download/upload/delete/build capability. 현재 service/system 권한 필요, `private, no-store` |
| `GET /layers` | exact name·digest prefix·kind·arch·disk format 및 offset/limit 검색. 현재 UI는50+1 lookahead이고 전체 count가 아님 |
| `GET /layers/{sha256:digest}` | 정확한 artifact metadata·JSON·ancestor summary·chain_complete |
| `GET /layers/{sha256:digest}/ancestors` | Hub가 제공한 ancestor chain |
| `GET /layers/{sha256:digest}/blob` | 인증된 blob stream. UI는64MiB·metadata/길이/SHA-256 검증 뒤 저장 |
| `GET /builds` | 현재 호출자의 최근 build 관측, UI 최대20개. Build capability 별도 필요 |
| `GET /image-exports` | 최근 export 상태·제공된 progress/error/timestamp, UI 최대20개 |

게시 이미지 정리에는 `GET /published-images?limit=&offset=`과 `DELETE /published-images/{id}`를 사용한다. `DELETE /image-jobs/{id}`는 종료된 빌드 작업을 정리한다. 호출자의 프로젝트와 연결 프로젝트가 다르면 전달하지 않으며, Hub는 동일 프로젝트의 생성자와 쓰기 권한, 사용 중 여부를 다시 검증한다. 이미지가 작업에 속하거나 사용 중인 경우 409의 허용된 사유를 표시하고, 404는 부재와 소유권 거부를 구분하지 않는다. 응답 유실은 성공이 아닌 미확정 상태다. 이미지나 작업을 삭제해도 레이어 파일과 저장 바이트는 남는다.

성공 빈 목록은 건강 상태가 아니며403·dependency 장애·미측정 값을0으로 치환하지 않는다. Shared/public artifact는 다른 project 소유라는 이유로 숨기지 않는다. `/me` 추가는 native `/projects/*`, `/auth/me`, key/cache control을 browser catch-all에 개방하지 않는다. 네이티브 패키지의 원본 subject·namespace·owner 검사와 별도 `/api/v1/palimpsest/packages`, `/api/v1/palimpsest/package-keys` 계약은 [도메인 문서](../palimpsest.md#46-프로젝트-패키지와-내-접근-키-palimpsestpackages)를 따른다.

## 상세 — Union 레이어 (`/api/v1/union`)

### GET /api/v1/union/layers

레이어 목록을 반환합니다. 프로젝트 격리가 적용되어, 비관리자는 자신의 프로젝트 레이어와 공유 레이어(`project_id=null`)만 조회합니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `name` | query | string | 아니오 | `null` | 이름 필터 |
| `limit` | query | integer | 아니오 | `50` | 페이지 크기 (`1`~`200`) |
| `offset` | query | integer | 아니오 | `0` | 오프셋 (`≥0`) |

**응답 (200 OK)** — `LayerInfo` 배열

```json
[
  {
    "id": "sha256:abc0123...(64hex)",
    "name": "pytorch",
    "version": "2.4.1",
    "created_at": "2026-04-24T09:00:00Z",
    "created_by": "jung-geun",
    "sealed": true,
    "sealed_at": "2026-04-24T09:05:00Z",
    "parent_id": "sha256:cuda...(64hex)",
    "parent_ids": null,
    "project_id": null,
    "ubuntu_base": "ubuntu-24.04-server-20260401.qcow2",
    "build_recipe": {},
    "installed_packages": {},
    "content_hash": "sha256:abc0123...(64hex)",
    "size_bytes": 2847392000,
    "file_count": 18234,
    "license_type": null,
    "max_concurrent_mounts": null
  }
]
```

### GET /api/v1/union/layers/{layer_id}

레이어 상세를 반환합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | 레이어 ID (`sha256:<64hex>`) |

**제한 사항**
- 프로젝트 격리 적용. 접근 불가·미존재 레이어는 모두 **404**로 응답합니다.

**응답 (200 OK)**: `LayerInfo`

### POST /api/v1/union/layers

새 레이어를 등록합니다. **관리자 전용(require_admin).** `created_by`는 토큰의 사용자명에서, `project_id`는 미지정 시 토큰에서 자동 추출됩니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `name` | body | string | 예 | — | 레이어 이름 (1~128자) |
| `version` | body | string | 예 | — | 버전 (1~64자) |
| `content_hash` | body | string | 예 | — | 레이어 고유 해시. `sha256:<64hex>` 형식 검증 |
| `parent_id` | body | string \| null | 아니오 | `null` | 부모 레이어 ID(`sha256:<64hex>`). `null`이면 최상위 레이어 |
| `parent_ids` | body | array[string] \| null | 아니오 | `null` | 다중 상속(실험). **2개 이상**, 중복 불가 |
| `ubuntu_base` | body | string \| null | 아니오 | `null` | 최상위 레이어의 Ubuntu base 이미지명 (≤255자) |
| `build_recipe` | body | object | 아니오 | `{}` | 재현/재빌드용 레시피 |
| `installed_packages` | body | object | 아니오 | `{}` | 설치 패키지 목록 |
| `size_bytes` | body | integer \| null | 아니오 | `null` | 레이어 크기 |
| `file_count` | body | integer \| null | 아니오 | `null` | 파일 수 |
| `project_id` | body | string \| null | 아니오 | `null` | 명시 지정 시 사용, 미지정 시 토큰에서 추출 |
| `license_type` | body | string \| null | 아니오 | `null` | 라이선스 유형 |
| `max_concurrent_mounts` | body | integer \| null | 아니오 | `null` | 동시 마운트 제한 |

**파라미터 의존성**
- `parent_id`와 `parent_ids`는 **상호 배타적**입니다(동시 지정 시 검증 오류).
- `parent_ids`는 단일 부모에 사용할 수 없습니다(단일 부모는 `parent_id`).

**응답 (201 Created)**: `LayerInfo`

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `422 Unprocessable Entity` — 검증 실패(해시 형식, parent 배타성 위반 등)

### DELETE /api/v1/union/layers/{layer_id}

레이어를 삭제합니다. **관리자 전용(require_admin).**

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | 레이어 ID |

**제한 사항 (GC 불변성)**
- 자식 레이어가 있거나, 템플릿이 참조하거나, 활성 마운트가 있으면 삭제할 수 없습니다.

**응답**: `204 No Content`

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `404 Not Found` — 레이어 없음
- `409 Conflict` — 자식/템플릿 참조/활성 마운트 존재

### POST /api/v1/union/layers/{layer_id}/seal

레이어를 봉인합니다. **관리자 전용(require_admin).** 봉인 후 수정 불가하며, 이미 봉인된 레이어를 다시 봉인하면 409입니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | 레이어 ID |

**응답 (200 OK)**: `SealLayerResponse`

```json
{ "id": "sha256:abc...(64hex)", "sealed": true, "sealed_at": "2026-04-24T09:05:00Z" }
```

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `404 Not Found` — 레이어 없음
- `409 Conflict` — 이미 봉인됨 등 상태 위반

### POST /api/v1/union/layers/{layer_id}/fork

봉인된 레이어에서 새 RW 레이어를 파생합니다. **관리자 전용(require_admin).**

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `layer_id` | path | string | 예 | — | fork 대상(봉인된) 레이어 ID |
| `content_hash` | body | string | 예 | — | 새 레이어 고유 식별자 (`sha256:<64hex>`) |
| `version` | body | string | 예 | — | 새 레이어 버전 (1~64자) |
| `name` | body | string \| null | 아니오 | `null` | 미지정 시 원본 `name` 상속 (≤128자) |

**제한 사항**
- fork 원본은 **봉인된 레이어**여야 합니다. 상태 전제조건 위반 시 409.

**응답 (201 Created)**: `LayerInfo` (새 RW 레이어)

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `404 Not Found` — 원본 레이어 없음
- `409 Conflict` — 원본이 미봉인 등 상태 위반

### POST /api/v1/union/layers/{layer_id}/snapshot

레이어의 Manila share 스냅샷을 생성합니다. **관리자 전용(require_admin).** OpenStack 연결(`get_os_conn`)을 사용합니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `layer_id` | path | string | 예 | — | 레이어 ID |
| `share_id` | body | string | 예 | — | 백업할 Manila share ID (min 1) |
| `name` | body | string \| null | 아니오 | `null` | 스냅샷 이름 (≤255자) |
| `description` | body | string \| null | 아니오 | `null` | 스냅샷 설명 (≤255자) |

**응답 (201 Created)**: 스냅샷 생성 결과

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `404 Not Found` — 레이어 없음
- `500 Internal Server Error` — 스냅샷 생성 실패

### POST /api/v1/union/layers/{layer_id}/restore

레이어의 Manila share를 스냅샷 시점으로 복원합니다. **관리자 전용(require_admin).**

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | 레이어 ID |
| `share_id` | body | string | 예 | 복원 대상 Manila share ID |
| `snapshot_id` | body | string | 예 | 복원에 사용할 스냅샷 ID |

**응답**: `204 No Content`

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `404 Not Found` — 레이어 없음
- `500 Internal Server Error` — 복원 실패

### GET /api/v1/union/layers/{layer_id}/ancestors

조상 체인을 **base-first 순서**로 반환합니다. 사용자 VM에서 overlayfs `lowerdir` 조립에 사용합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | leaf 레이어 ID |

**제한 사항**: 요청 레이어 소유권 검증. 접근 불가·미존재 시 404.

**응답 (200 OK)**: `AncestorChain`

```json
{
  "layers": [
    { "id": "sha256:base...(64hex)", "name": "base-noble", "...": "..." },
    { "id": "sha256:python...(64hex)", "name": "python", "...": "..." },
    { "id": "sha256:cuda...(64hex)", "name": "cuda", "...": "..." },
    { "id": "sha256:pytorch...(64hex)", "name": "pytorch", "...": "..." }
  ]
}
```

### GET /api/v1/union/layers/{layer_id}/dependents

직접 자식 레이어 목록을 반환합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `layer_id` | path | string | 예 | 부모 레이어 ID |

**제한 사항**: 부모 레이어 소유권을 먼저 검증(불가 시 404). 공유 부모(`project_id=null`)의 자식이 타 프로젝트 소유일 수 있으므로, 접근 가능한 자식만 반환합니다.

**응답 (200 OK)**: `LayerInfo` 배열

### GET /api/v1/union/templates · GET /api/v1/union/templates/{name}/{version}

템플릿 목록/상세를 조회합니다(인증 필요, 비관리자 조회 가능). 상세에는 조상 체인(`resolved_stack`)이 포함됩니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `name` | path | string | 예 | 템플릿 이름 |
| `version` | path | integer | 예 | 템플릿 버전 |

**응답 (200 OK)**: `TemplateInfo` (목록은 배열)

```json
{
  "name": "ml-pytorch",
  "version": 3,
  "created_at": "2026-04-24T09:00:00Z",
  "created_by": "jung-geun",
  "parent_version": 1,
  "ubuntu_base": "ubuntu-24.04-server-20260420.qcow2",
  "leaf_layer_id": "sha256:pytorch...(64hex)",
  "note": "v1 레시피로 최신 apt snapshot 기반 재빌드",
  "resolved_stack": [ { "id": "sha256:base...", "...": "..." } ]
}
```

**오류 응답 (상세)**: `404 Not Found` — 템플릿 없음

### POST /api/v1/union/templates

새 템플릿을 생성합니다. **관리자 전용(require_admin).**

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `name` | body | string | 예 | — | 템플릿 이름 (1~128자) |
| `version` | body | integer | 예 | — | 버전 (`≥1`) |
| `ubuntu_base` | body | string | 예 | — | Ubuntu base 이미지명 (1~255자) |
| `leaf_layer_id` | body | string | 예 | — | leaf 레이어 ID (`sha256:<64hex>`) |
| `parent_version` | body | integer \| null | 아니오 | `null` | 이전 템플릿 버전 (이력) |
| `note` | body | string \| null | 아니오 | `null` | 비고 |

**응답 (201 Created)**: `TemplateInfo`

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `422 Unprocessable Entity` — 검증 실패

### DELETE /api/v1/union/templates/{name}/{version}

템플릿을 삭제합니다. **관리자 전용(require_admin).**

**응답**: `204 No Content` · **오류**: `403`(관리자 아님), `404`(템플릿 없음)

### POST /api/v1/union/mounts

마운트 기록을 추가합니다. **VM Bearer 토큰 전용.** `Authorization: Bearer <token>` 헤더의 VM health 토큰만 허용하며, `user_id`는 `vm:<instance_id>` 형식으로 서버가 결정합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `Authorization` | header | string | 예 | `Bearer <VM health token>` |
| `vm_hostname` | body | string | 예 | VM 호스트명 (1~255자) |
| `leaf_layer_id` | body | string | 예 | leaf 레이어 ID (`sha256:<64hex>`) |

**응답 (201 Created)**: `MountInfo`

```json
{
  "id": 1,
  "user_id": "vm:6f1c...",
  "vm_hostname": "ml-node-01",
  "leaf_layer_id": "sha256:pytorch...(64hex)",
  "mounted_at": "2026-04-24T09:10:00Z",
  "unmounted_at": null
}
```

**오류 응답**
- `401 Unauthorized` — Bearer 토큰 없음/무효
- `422 Unprocessable Entity` — 검증 실패

### POST /api/v1/union/mounts/{mount_id}/unmount

마운트 해제를 기록합니다. **VM Bearer 토큰 전용.** 본인(같은 `user_id`) 마운트만 해제할 수 있습니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `Authorization` | header | string | 예 | `Bearer <VM health token>` |
| `mount_id` | path | integer | 예 | 마운트 기록 ID |

**응답 (200 OK)**: `MountInfo`

**오류 응답**
- `401 Unauthorized` — Bearer 토큰 없음/무효
- `403 Forbidden` — 타인 마운트 해제 시도
- `404 Not Found` — 마운트 기록 없음
- `409 Conflict` — 이미 해제됨 등 상태 위반

### GET /api/v1/union/stats/storage

레이어 스토리지 사용량을 반환합니다(인증 필요).

**응답 (200 OK)**: `StorageStats`

```json
{ "total_layers": 12, "sealed_layers": 10, "total_size_bytes": 34012938240, "total_file_count": 219840 }
```

### POST /api/v1/union/builder/access · POST /api/v1/union/user/access

빌더 VM(`layer-store-rw`) 또는 사용자 VM(`layer-store-ro`)에 CephX 접근 권한을 부여합니다. **관리자 전용(require_admin).** 대상 share ID(`union_layer_store_rw_share_id` / `union_layer_store_ro_share_id`)가 설정되지 않았으면 503입니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `cephx_user` | body | string | 예 | — | CephX 사용자명 (1~128자, 공백만은 불가) |
| `access_level` | body | string | 아니오 | `rw` | `rw` 또는 `ro` (`^(rw\|ro)$`) |

**파라미터 의존성**: `/user/access`는 요청 값과 무관하게 항상 `ro`로 강제됩니다.

**응답 (201 Created)**: `BuilderAccessInfo`

```json
{ "access_id": "3f2c...", "cephx_user": "builder-vm-rw", "access_level": "rw", "share_id": "share-uuid" }
```

**오류 응답**
- `403 Forbidden` — 관리자 아님
- `503 Service Unavailable` — share ID 미설정
- `502 Bad Gateway` — Manila access rule 생성 실패

### DELETE /api/v1/union/builder/access/{access_id} · DELETE /api/v1/union/user/access/{access_id}

CephX 접근 권한을 회수합니다. **관리자 전용(require_admin).**

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `access_id` | path | string | 예 | Manila access rule ID |

**응답**: `204 No Content` · **오류**: `403`(관리자 아님), `503`(share ID 미설정), `502`(회수 실패)

---

## 상세 — squashfs 라이브러리 (`/api/v1/admin/libraries`)

> **이 그룹의 모든 엔드포인트는 관리자 전용(`Depends(require_admin)`)입니다.** artifact는 정수 ID를 가지며, Union 레이어의 sha256 모델과 다릅니다.

### POST /api/v1/admin/libraries/build

squashfs 레이어 빌드를 시작합니다(백그라운드 태스크). 레이어는 `uv → python → pip` 순서의 계약을 따릅니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `layer_name` | body | string | 예 | — | 레이어 이름. `^[a-z0-9][a-z0-9.+\-]*$` |
| `kind` | body | string | 아니오 | `python` | `uv`·`system`·`nvidia`·`python`·`pip` 중 하나 |
| `python_version` | body | string \| null | 조건부 | `null` | `^\d+\.\d+$` (예: `3.11`) |
| `pip_packages` | body | array[string] | 조건부 | `[]` | pip 스펙 화이트리스트 검증 |
| `apt_packages` | body | array[string] | 조건부 | `[]` | apt 패키지명 화이트리스트 검증 |
| `pip_index_url` | body | string \| null | 아니오 | `null` | http(s) URL, 자격증명·query·fragment 불가 |
| `pip_extra_index_urls` | body | array[string] | 아니오 | `[]` | 위와 동일 검증 |
| `pip_find_links` | body | array[string] | 아니오 | `[]` | 위와 동일 검증 |
| `ubuntu_base` | body | string \| null | 조건부 | `null` | root 빌드에서 정규화됨 |
| `base_image_id` | body | string \| null | 조건부 | `null` | root(`uv`/`system`/`nvidia`) 빌드에 필수 |
| `parent` | body | string \| null | 조건부 | `null` | 부모 레이어 이름(legacy selector) |
| `parent_artifact_id` | body | integer \| null | 조건부 | `null` | 부모 artifact ID (양의 정수) |
| `nvidia_driver_branch` | body | string \| null | 조건부 | `null` | `550`·`570`·`575`·`580` 중 하나 |

**파라미터 의존성 (`kind`별 계약)**

| kind | 필수 | 금지 | 부모 |
|------|------|------|------|
| `uv` | `base_image_id` | parent, python_version, pip_packages, apt_packages, pip 소스, nvidia_driver_branch | 없음(root) |
| `system` | `base_image_id`, `apt_packages`(≥1) | parent, python_version, pip_packages, pip 소스, nvidia_driver_branch | 없음(root) |
| `nvidia` | `base_image_id` | parent, python_version, pip_packages, apt_packages(서버 템플릿 생성), pip 소스 | 없음(root). `nvidia_driver_branch` 기본 `580` |
| `python` | parent(또는 `parent_artifact_id`), `python_version` | `base_image_id`, pip_packages, apt_packages, pip 소스 | 직계 부모 kind는 `uv` |
| `pip` | parent(또는 `parent_artifact_id`), `pip_packages`(≥1) | `base_image_id`, python_version, apt_packages | 부모 lineage에 `python` 포함 필요 |

- `parent`와 `parent_artifact_id`는 동시 사용 불가.
- 자식 빌드는 부모 artifact가 **봉인(sealed)** 상태여야 하며, lineage의 base image가 단일해야 합니다.

**응답 (200 OK)**: `{ "build_id": <int>, ... }`

**오류 응답**
- `400 Bad Request` — kind 계약 위반, base image 불일치, 부모 미봉인 등
- `404 Not Found` — 부모 artifact/레이어 없음

### GET /api/v1/admin/libraries/builds · GET /api/v1/admin/libraries/builds/{build_id}

빌드 목록(최대 50)/상세를 조회합니다. 상세는 진행 중 빌드의 라이브 VM 상태·콘솔 로그를 포함합니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `limit` | query | integer | 아니오 | `50` | 목록 크기 (내부 최대 100) |
| `build_id` | path | integer | 예(상세) | — | 빌드 ID |

**오류 응답 (상세)**: `404 Not Found` — 빌드 없음

### POST /api/v1/admin/libraries/builds/{build_id}/cancel

진행 중인 빌드를 취소합니다. SQL 상태는 즉시 `cancelled`가 되어 실행 owner의 다음 mutation을 막지만 `completed_at`은 비어 있습니다. 배정된 build worker가 journal된 정확한 transient 리소스(늦게 접수된 CREATE 포함)를 정리하고 새 CREATE 없이 `completed_at`을 기록합니다. 따라서 `200`은 정리 완료를 뜻하지 않습니다.

**응답 (200 OK)**: 취소 결과 · **오류**: `404`(빌드 없음), `409`(터미널 상태 등 취소 불가)

### POST /api/v1/admin/libraries/consume

`profile_name` 또는 completed `import_id`의 봉인된 계보를 소비한다. NFS가 기본이며 `transport="block"`이면 미리 게시된 RBD raw/bare 원본을 검증하고 VM별 kernel-readonly lower와 별도 writable upper를 사용한다. 파일 staging/loop/NFS fallback은 없다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `profile_name` | body | string | `import_id`와 택일 | `null` | 현재 프로필 이름 (레이어 이름 규칙) |
| `import_id` | body | positive integer | `profile_name`과 택일 | `null` | 완료된 Dockerfile 작업의 고정 artifact ID 계보 |
| `flavor_id` | body | string | 예 | — | Nova 플레이버 (`^[a-zA-Z0-9\-_.]+$`) |
| `server_name` | body | string \| null | 아니오 | `null` | 정규화된 인스턴스 이름 |
| `image_id` | body | string \| null | 아니오 | `null` | base 이미지 UUID |
| `network_id` | body | string \| null | 아니오 | `null` | 네트워크 UUID |
| `key_name` | body | string \| null | 아니오 | `null` | 키페어 이름 (≤255자, 개행·탭 불가) |
| `ssh_public_key` | body | string \| null | 아니오 | `null` | SSH 공개키 (형식 검증) |
| `ssh_username` | body | string \| null | 아니오 | `null` | SSH 사용자명. `root` 금지 |
| `transport` | body | `"nfs"` \| `"block"` | 아니오 | `"nfs"` | 명시적 null/다른 값 거부; block source 사전 게시 필요 |
| `expected_project_id` | body | string \| null | 아니오 | `null` | 실제 SDK·snapshot 자원 owner assertion; 다른 scope로 대체하지 않음 |

**파라미터 의존성**: `profile_name`과 `import_id` 중 정확히 하나를 지정합니다. `import_id`는 완료된 작업의 봉인된 root→delta artifact IDs를 그대로 사용하며 이름이 같은 프로필의 최신 artifact를 재조회하지 않습니다. `ssh_username`은 `key_name` 또는 `ssh_public_key`와 함께 지정해야 합니다.

**응답 (200 OK)**: `{ "consume_id": <int>, "server_id": "<uuid>", "status": "active", "ready": true }` (guest root와 SSH 준비 확인 후)

**오류 응답**: `422` — 선택자 형식/조합 오류. `400` — 작업 미완료·봉인/계보 불일치 또는 키페어 공개키 조회 실패 등.

Block의 provider/create 실패는502 응답에 내구성 `consume_id`와 cleanup 상태를 남길 수 있다. 응답 유실을 새 CREATE로 자동 재시도하지 말고 기존 상세/DELETE로 발견·회수 상태를 확인한다. 즉시 Dockerfile import의 `consumer.transport="block"`은 관리자 인가 뒤 planner 전에422, 일반 사용자는403이며 봉인 후 exact `import_id`를 사용한다.

### PUT/GET artifact block-source · DELETE block consume

`PUT /api/v1/admin/libraries/artifacts/{artifact_id}/block-source`는 `store_id` query(실제 RBD store) 및 반복 `member_project_id` query와 raw `.sqsh` body를 받는다. Sealed 길이·SHA256·magic이 provider/DB 변경보다 먼저 일치해야 한다. Owner/store/member/blob/chain/size와 durable Glance/upload UUID를 유지해 `pending → ready`로 회수하며 Glance member의 실제 acceptance는 본인이 수행한다. GET은 `{ "block_source": <source 또는 null> }`이다. 기존 source reservation이 있으면 일반 artifact DELETE는409이고 공유 원본은 consumer cleanup으로 지우지 않는다.

`DELETE /api/v1/admin/libraries/consumes/{consume_id}`는 block ledger의 실제 project/run/resource identity를 fence한다. 정확한 managed Manila grant denial과 bound owned FIP 삭제/404 확인을 먼저 완료하며 pending/error이면 VM·tracking을 유지한다. Nova→volume→port 회수의 unknown outcome은 내구성 pending이다. 인증 callback 없는 자동 cleanup은 tracked grants를 버리지 않는다. 상세의 `transport`, `run_id`, `resources`, `cleanup_state`는 진단/회수 상태이지 자격 부여가 아니다. [상세 계약](../palimpsest.md#cinderrbd-block-소비)과 [증거 한계](../testing.md)를 따른다.


### GET /api/v1/admin/libraries/consumes · GET /api/v1/admin/libraries/consumes/{consume_id}

소비 인스턴스 목록/상세를 조회합니다. 상세는 라이브 Nova 상태(`vm_status`, `vm_ip`)를 포함합니다.

| 파라미터 | 위치 | 타입 | 필수 | 기본값 | 설명 |
|----------|------|------|------|--------|------|
| `limit` | query | integer | 아니오 | `50` | 목록 크기 (내부 최대 100) |
| `consume_id` | path | integer | 예(상세) | — | 소비 인스턴스 ID |

**오류 응답 (상세)**: `404 Not Found` — 소비 인스턴스 없음

### 아티팩트 엔드포인트

| 메서드·경로 | 설명 | 주요 오류 |
|-------------|------|-----------|
| `GET /artifacts?limit=` | artifact 목록. lineage/삭제 미리보기 포함 (내부 최대 200) | — |
| `GET /artifacts/{id}/delete-preview` | 삭제 가능 여부·차단 사유(`can_delete`, `delete_blockers`) | `404` |
| `PATCH /artifacts/{id}/publication` | `{ "is_published": bool }`로 공개/비공개 | `400`(미봉인 공개 시도), `404` |
| `DELETE /artifacts/{id}` | 차단 사유 없는 leaf만 Manila share 삭제 후 DB 제거 | `404`, `409`(차단), `502`(share 삭제 실패) |

**삭제 차단 사유(`delete_blockers`)**: 직접 자식 artifact, 이름 기반 프로필 참조, 활성 consume 참조, 진행 중 빌드 참조.

### 프로필 엔드포인트

| 메서드·경로 | 설명 | 주요 오류 |
|-------------|------|-----------|
| `POST /profiles` | 프로필 upsert. `{ "name", "layers": [..] }`, layers는 ≥1 & 각 레이어가 존재해야 함 | `400`(존재하지 않는 레이어) |
| `GET /profiles` | 프로필 목록 | — |
| `GET /profiles/{profile_name}` | 프로필 상세 | `404` |
| `PATCH /profiles/{profile_name}/publication` | `{ "is_published": bool }`. 공개 시 레이어가 모두 공개·봉인·단일 base여야 함 | `400`, `404`, `409`, `422`(이름 형식) |
| `DELETE /profiles/{profile_name}` | 활성 consume이 없을 때만 삭제 | `404`, `409`(사용 중), `422`(이름 형식) |

**`POST /profiles` 파라미터**

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `name` | body | string | 예 | 프로필 이름 (레이어 이름 규칙) |
| `layers` | body | array[string] | 예 | 순서 있는 레이어 이름 목록(OverlayFS lowerdir 위→아래), ≥1 |

### 기타 (관리자)

| 메서드·경로 | 설명 |
|-------------|------|
| `GET /base-images` | active Ubuntu Glance 이미지 목록 |
| `POST /imports/dockerfile` | `{ github_url, ref?, dockerfile_path, layer_prefix, profile_name?, consumer? }`로 FROM에 맞는 full-root·delta 계보 빌드 및 선택적 SSH VM 생성. `base_image_id`는 받지 않음 |
| `GET /imports` · `GET /imports/{id}` | 임포트 작업 목록/상세 |

---
