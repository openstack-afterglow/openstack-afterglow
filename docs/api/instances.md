---
title: 인스턴스 (Instances)
parent: API 레퍼런스
nav_order: 31
---

# 인스턴스 (Instances) API

> 태그: `instances`, `instance-metrics`
> 기본 경로: `/api/v1/instances`

Nova 인스턴스(가상 머신)의 생성, 조회, 제어, 삭제와 볼륨·네트워크·보안 그룹·Floating IP·데이터 스토리지 연결 및 리소스 메트릭 조회를 관리합니다. Afterglow의 핵심 기능인 OverlayFS/Manila 기반 Union Mount VM 생성을 지원합니다.

---

## 인증 헤더

| 헤더 | 설명 |
|------|------|
| `Authorization` | `Bearer <access_token>` (로그인 응답의 access JWT) |
| `X-Project-Id` | (선택) 프로젝트 UUID — 생략 시 토큰의 프로젝트로 처리, 다른 값이면 rescope |

> 소유권 검증: 관리자가 아닌 사용자는 자신의 프로젝트가 소유한 인스턴스만 조회·제어할 수 있습니다. 타 프로젝트 인스턴스 접근 시 404/403으로 응답합니다(IDOR oracle 방지를 위해 일부 경로는 generic error로 통일).

---

## 목차

1. [기본 CRUD](#1-기본-crud)
2. [인스턴스 제어](#2-인스턴스-제어)
3. [볼륨 관리](#3-볼륨-관리)
4. [네트워크 인터페이스](#4-네트워크-인터페이스)
5. [보안 그룹](#5-보안-그룹)
6. [소유자 정보](#6-소유자-정보)
7. [Floating IP 관리](#7-floating-ip-관리)
8. [관리자 패스워드 재설정](#8-관리자-패스워드-재설정)
9. [파일 스토리지 접근 권한](#9-파일-스토리지-접근-권한-storage-attachments)
10. [리소스 메트릭](#10-리소스-메트릭)
11. [GitHub SSH 사용자 확인](#11-github-ssh-사용자-확인)
12. [cloud-init 스니펫 라이브러리](#12-cloud-init-스니펫-라이브러리)
13. [사용 일정](#13-사용-일정-usage-schedule)
14. [Waygate 게이트웨이 VM 잠금](#14-waygate-게이트웨이-vm-잠금)

---

## 1. 기본 CRUD

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances` | 인스턴스 목록 (단기 캐시) |
| `GET` | `/api/v1/instances/availability-zones` | 가용 영역 목록 |
| `GET` | `/api/v1/instances/{instance_id}` | 특정 인스턴스 상세 정보 |
| `GET` | `/api/v1/instances/{instance_id}/status` | 해당 인스턴스의 현재 Nova 상태와 작업 상태만 조회 |
| `PUT` | `/api/v1/instances/{instance_id}/name` | 소유 프로젝트 인스턴스의 표시 이름 변경 |
| `POST` | `/api/v1/instances` | 인스턴스 동기 생성 (5/분) |
| `POST` | `/api/v1/instances/async` | 인스턴스 SSE 비동기 생성 |
| `POST` | `/api/v1/instances/bulk-action` | 인스턴스 일괄 액션 (10/분) |
| `DELETE` | `/api/v1/instances/{instance_id}` | 인스턴스 삭제 (연관 리소스 포함, 5/분) |

### GET /api/v1/instances

![인스턴스 목록](../../assets/instance-list.png)
*프로젝트 전체 VM 인스턴스 목록 — 상태·플레이버·IP·생성일시 표시, 자동 갱신*

프로젝트의 인스턴스 목록을 반환합니다. 각 항목의 `flavor_name`/`image_name`은 서버 측에서 resolve되며, 볼륨 부팅 인스턴스는 `image_name`이 `"볼륨에서 부팅"`으로 표시됩니다. 응답은 단기간 캐시됩니다(`?refresh=true`로 강제 갱신 가능).

**응답 (200 OK)** — `InstanceInfo` 배열

| 필드 | 타입 | 설명 |
|------|------|------|
| `id` | string | 인스턴스 UUID |
| `name` | string | 인스턴스 이름 |
| `status` | string | Nova 상태 (`ACTIVE`, `SHUTOFF`, `BUILD`, `ERROR` 등) |
| `os_type` | string \| null | 상세 조회에서 실제 Glance 이미지 또는 부팅 Cinder 볼륨 metadata의 OS를 정규화. 조회 불가·모호한 부팅 볼륨은 null이며 이름으로 추정하지 않음 |
| `image_id` / `image_name` | string \| null | 부팅 이미지 |
| `flavor_id` / `flavor_name` | string \| null | 플레이버 |
| `ip_addresses` | array | `{addr, type("fixed"\|"floating"), network_name}` |
| `created_at` | string \| null | 생성 일시 (ISO 8601) |
| `usage_expires_at` | string \| null | 적용 중인 유효한 사용 일정의 만료 시각(UTC ISO 8601). 미등록·비활성·검증 실패는 null이며 승인 대기 요청의 날짜는 포함하지 않음 |
| `usage_never_expires` | boolean | 만료되지 않는 상주 인스턴스이면 `true`. 이때 `usage_expires_at`은 null |
| `last_boot_at` | string \| null | 상세 조회에서만 관측하는 게스트의 마지막 부팅 시각(UTC ISO 8601). 수집 불가 시 null |
| `metadata` | object | Nova 서버 메타데이터 |
| `union_libraries` | array[string] | Union Mount 라이브러리 목록 |
| `union_strategy` | string \| null | `prebuilt` \| `dynamic` |
| `union_share_ids` | array[string] | 연결된 Manila share ID |
| `union_upper_volume_id` | string \| null | OverlayFS upper 볼륨 ID |
| `key_name` | string \| null | SSH 키페어 이름 |
| `ssh_access_mode` | `"github"` \| null | 명시적으로 기록된 GitHub SSH 접근 모드. 기존/키페어 VM은 null |
| `github_login` | string \| null | 생성 전 검증한 canonical GitHub login (대소문자 보존) |
| `user_id` / `project_id` | string \| null | 소유 사용자/프로젝트 |
| `fault` | object \| null | ERROR 상태의 fault 정보 `{message, code, created}` |
| `host` | string \| null | 하이퍼바이저 호스트 (관리자 스코프에서만 채워짐) |
| `waygate_managed` | boolean | Waygate가 관리하는 VPN 게이트웨이 VM이면 true. 서버가 metadata marker로 계산하며 클라이언트가 marker key를 해석할 필요가 없음([14. Waygate 게이트웨이 VM 잠금](#14-waygate-게이트웨이-vm-잠금)) |

`union_*` 응답 필드는 기존 VM의 historical metadata를 읽기 위해 유지합니다. 일반 VM 생성은 라이브러리·SquashFS 소비와 HA 배포 옵션을 제공하지 않으며, 새 plain/GPU/data-mount VM은 `union_*` metadata를 생성하지 않습니다.

### GET /api/v1/instances/availability-zones

사용 가능한 가용 영역(AZ) 목록을 반환합니다. 인스턴스 생성 시 `availability_zone` 선택에 사용합니다.

**응답 (200 OK)** — 가용 영역 배열

### GET /api/v1/instances/{instance_id}

![VM 인스턴스 상세](../../assets/admin-instance.png)
*인스턴스 기본 정보(ID·이미지·플레이버·키페어·IP 목록)와 구간별 CPU·메모리·네트워크·디스크 I/O 그래프를 패널에서 바로 확인*

특정 인스턴스의 상세 정보를 반환합니다.

`last_boot_at`은 소유권 확인 후 해당 인스턴스 UUID와 프로젝트에 일치하는 Prometheus `node_boot_time_seconds`의 최근 표본에서 읽습니다. 수집되지 않았거나 표본이 오래됐거나 서로 일치하지 않으면 `null`입니다. Nova 생성 시각, 재부팅 요청 시각, 하이퍼바이저 부팅 시각은 대신 쓰지 않습니다. 관리자 상세에도 같은 계약을 적용합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `instance_id` | path | string | 예 | 인스턴스 UUID |

**응답 (200 OK)** — `InstanceInfo` (위 표 참조)

**오류**: `404 Not Found` — 인스턴스가 없거나 타 프로젝트 소유

### GET /api/v1/instances/{instance_id}/status

전환 중인 인스턴스 한 개를 빠르게 새로고침하기 위한 읽기입니다. `id`, `project_id`, `status`, `task_state`(작업이 없으면 `null`)를 반환합니다. 기본 상태가 `ACTIVE`인 동안에도 Nova가 `task_state`로 재부팅·이전 등의 작업을 보고할 수 있습니다. 게스트 메트릭이나 연결 리소스는 조회하지 않습니다. 응답은 캐시하지 않으며 관리자 경로는 `/api/v1/admin/instances/{instance_id}/status`입니다.

### PUT /api/v1/instances/{instance_id}/name

관리자·사용자 공용 상세 화면의 **이름 변경**은 Nova 표시 이름만 바꿉니다. 게스트 hostname·OS 설정·전원 상태는 변경하지 않으며 실행 중인 인스턴스에도 사용할 수 있습니다. 기존 크기 변경 UI는 그대로 `SHUTOFF` 상태에서만 표시합니다.

요청은 `{ "name": "worker-new" }`입니다. 앞뒤 공백을 제거하고 내부 개행 아닌 공백을 하이픈으로 바꾼 뒤, 영문자/숫자로 시작하는 영문자·숫자·하이픈·언더스코어 1–63자를 허용합니다. 빈 이름·개행·그 밖의 문자는 `422`입니다. 생성과 달리 빈 이름을 자동 생성하지 않습니다.

사용자 경로는 프로젝트 쓰기 권한과 실제 Nova 서버의 effective-project 소유권을 모두 검사합니다. 시스템 관리자도 이 경로로 다른 프로젝트를 수정할 수 없으며, 해당 작업은 fresh `require_admin`이 적용된 `PUT /api/v1/admin/instances/{instance_id}/name`을 사용합니다. 관리자 경로도 요청자의 기존 SDK 연결을 사용하고 대상 소유 프로젝트를 확인합니다.

성공 `200`은 `{ "id": "...", "name": "worker-new", "project_id": "..." }`입니다. 같은 이름은 인가 후 native 쓰기 없는 성공입니다. 변경은 SDK `update_server(name=...)` 뒤 fresh detail의 ID·이름·소유 프로젝트 일치를 확인하며, 오류/불일치 `400`을 성공으로 표시하지 않습니다. 쓰기 결과가 불확실해도 기존 상세·목록·관리자 topology cache를 무효화합니다. 실제 소유 프로젝트 불일치는 사용자 경로에서 `404`, 관리자 권한 부족은 `403`, 대상 소유 metadata 부재는 `409`입니다.

브라우저는 이름 초안을 일반 polling 동안 유지하고 제출을 자동 재전송하지 않습니다. 닫기·다른 대상/모드·actor/session/project/권한 변경과 same-tick ABA는 이전 응답 공개를 차단하며, 현재 문맥에서 확인된 성공만 상세와 열린 목록을 갱신합니다.

### POST /api/v1/instances

인스턴스를 동기적으로 생성합니다. 부팅 소스·선택적 데이터 마운트·cloud-init → Nova 서버 → Floating IP 준비가 완료될 때까지 응답을 기다립니다. **속도 제한: 5회/분.**

**요청 본문** (`CreateInstanceRequest`)

```json
{
  "name": "my-vm",
  "image_id": "uuid-string",
  "flavor_id": "uuid-string",
  "network_id": "uuid-string",
  "key_name": "my-key",
  "admin_pass": "string(8-128)",
  "availability_zone": "nova",
  "security_groups": ["default"],
  "boot_volume_size_gb": 20,
  "delete_boot_volume_on_termination": false,
  "data_mounts": [{ "file_storage_id": "uuid", "mount_point": "/mnt/data", "read_only": false }]
}
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `name` | string | 아니오 | 인스턴스 이름. 생략/중복 시 서버가 유일 이름으로 정규화·부여 |
| `image_id` | string | 조건부 | Glance 이미지 UUID. `boot_volume_id`와 **상호 배타**이며 둘 중 하나는 필수 |
| `boot_volume_id` | string | 조건부 | 기존 부팅 볼륨 재사용. `image_id`와 상호 배타. `available` + `bootable` 볼륨만 허용 |
| `flavor_id` | string | 예 | Nova 플레이버 UUID |
| `network_id` | string | 아니오 | 연결할 네트워크 UUID. 생략 시 기본 네트워크 자동 결정 |
| `key_name` | string | 아니오 | SSH 키페어 이름 |
| `admin_pass` | string | 아니오 | 초기 비밀번호(8–128자, 앞뒤 공백 보존, C0/DEL/C1 제어 문자 금지). 지원 Windows는 Nova `adminPass`와 ConfigDrive로 전달하며 명시적 비-Windows OS의 기존 Nova `adminPass`도 유지 |
| `availability_zone` | string | 아니오 | 가용 영역. 생략 시 서버 기본 AZ |
| `security_groups` | array[string] | 아니오 | 보안 그룹 이름 목록. GPU 모니터링에 필요한 SG는 서버가 추가 |
| `boot_volume_size_gb` | integer | 아니오 | 부트 볼륨 크기(GB, 1–16384). 생략 시 서버 설정 기본값 |
| `delete_boot_volume_on_termination` | boolean | 아니오 | 인스턴스 삭제 시 부트 볼륨 동반 삭제 (기존 볼륨 재사용 시 강제 false) |
| `auto_snapshot` | boolean | 아니오 | 새 부팅 볼륨의 자동 스냅샷 정책 활성화(기본 false). 기존 `boot_volume_id`와 함께 true 불가 |
| `auto_backup` | boolean | 아니오 | 새 부팅 볼륨의 자동 백업 정책 활성화(기본 false). 기존 `boot_volume_id`와 함께 true 불가 |
| `volume_protection_force` | boolean | 조건부 | 어느 자동 보호 정책이라도 켤 때 필수 true. 실행 중 볼륨의 반복 강제 사본 허용 동의이며 게스트/앱 일관성 보장이 아님 |
| `additional_volume_ids` | array[string] | 아니오 | 생성 직후 연결할 기존 볼륨 UUID 목록 |
| `new_volumes` | array | 아니오 | 신규 생성·연결할 볼륨 `{name, size_gb}` 목록 |
| `data_mounts` | array | 아니오 | 기존 Manila share 직접 마운트 `{file_storage_id, mount_point, read_only}` |
| `userdata` | string | 아니오 | 사용자 cloud-init. 관리형 cloud-config 뒤에 병합 (최대 64 KiB). Windows 초기 비밀번호와 함께 지정할 수 없음 |
| `github_username` | string | 아니오 | GitHub 공개키 SSH 접근. Ubuntu 이미지 직접 부팅에서만 사용하며 생성 전에 서버가 GitHub 프로필·공개키를 재검증 |
| `usage_schedule` | object | 조건부 | 필수 대상 플레이버는 `{}`라도 명시. 기본 한 달·shelve·디스크 보존. 상세는 [사용 일정](#13-사용-일정-usage-schedule) 참조 |

> `data_mounts[].mount_point`는 `/mnt`, `/data`, `/srv`, `/home` 하위 절대 경로만 허용되며 `..`/`.` 세그먼트 및 `/opt`·`/etc`·`/usr`·`/var` 등 시스템 경로는 거부됩니다. NFS share 마운트에는 `network_id`(subnet CIDR 해석용)가 필요합니다.

**Flavor 우선 생성과 볼륨 자동 보호**

사용자·관리자 wizard는 Flavor → 이미지/기존 볼륨 → 설정 → 검토 순서다. 이미지 단계는 선택 Flavor에 따라 GPU 드라이버 이미지 추천 또는 CPU 일반 이미지 우선을 안내하지만 최종 UUID는 사용자가 직접 선택한다. 추천은 용량 admission·게스트 드라이버 호환성 보장이 아니다.

새 이미지 부팅의 볼륨 용량 옆에서 스냅샷·백업을 독립적으로 선택한다. 기본은 둘 다 false이며 기존 부팅 볼륨 재사용은 기존 정책을 변경하지 않는다. 활성화와 강제 사본 동의 조합은 자원 생성 전에 요청 모델에서 검사한다. 정책마다03:00 UTC, 일별2·주별2(월요일)·월별1(매월1일), 동시 시각 monthly>weekly>daily의 한 사본을 사용한다. 저장 즉시 백업/스냅샷을 만들지는 않으며 다음 미래 예약부터 실행한다. 추가 storage/쿼터를 사용하고, 스냅샷은 원본 스토리지 장애에 독립적인 백업을 대체하지 않는다.

선택 정책은 실제 생성된 부팅 볼륨 UUID·대상 프로젝트로 등록된 뒤에만201/SSE `completed`를 보낸다. 등록 실패는 성공이 아니며 관측 가능한 실패에서는 해당 생성의 정책만 보상 정리하고 기존 신규 자원 rollback 경로를 따른다. Redis·Cinder/Nova와 요청의 다중 시스템 원자성은 제공하지 않는다. 등록 ACK 유실과 Redis 정리 불가 또는 process crash가 겹치면 durable deferred cleanup을 보장하지 않는다. 운영 Redis 내구성·native Cinder 권한·백업 저장소와 게스트/애플리케이션 복구 검증은 별도 전제다.

**Windows 초기 비밀번호**

사용자 동기/SSE 및 관리자 SSE 생성은 `admin_pass`가 있을 때 요청 프로젝트의 Glance 이미지 또는 선택한 Cinder 부팅 볼륨의 `volume_image_metadata`를 다시 조회합니다. Windows 지원 조건은 `os_type=windows`(앞뒤 공백 제거·대소문자 무시), 정확한 `windows_initial_password_method=nova-adminpass-configdrive`, 비어 있지 않고 제어 문자가 없는 `os_admin_user`입니다. 이전 `cloudbase-user-data`와 미확인 방식은 지원하지 않습니다. 계정·이미지 UUID·compute host를 하드코딩하지 않습니다. 기존 볼륨은 공급자가 반환한 소유 프로젝트가 대상 프로젝트와 정확히 일치해야 하며 관리자도 우회하지 않습니다. OS/metadata가 미확인인 비밀번호 요청과 지원하지 않는 Windows 방식은 자원 생성 전에 거부됩니다. 공용 wizard도 미지원 Windows를 SSH/keypair 경로로 보내지 않고 명시적으로 차단합니다.

지원 Windows 요청은 입력값을 그대로 Nova `adminPass`에 넣고 `config_drive=true`를 강제합니다. 비밀번호용 PowerShell·user-data와 SSH 키, 생성 후 암호 초기화는 필요하지 않습니다. 이미지 내부 Cloudbase-Init에 `inject_user_password=true`, ConfigDrive 우선 provider와 암호 플러그인이 실제 설정되어 있어야 합니다. Glance marker만 추가해 게스트 설정을 대신할 수 없으며, 이미 초기화된 Windows 부팅 볼륨의 재사용에서 암호를 다시 바꾸는 기능도 아닙니다. `userdata`, `github_username`, `data_mounts` 조합은 부트 볼륨·서버 생성 및 쿼터 예약 전에 거부합니다. GPU flavor는 선택할 수 있으며 기존 GPU quota·capacity admission은 유지하지만 Linux GPU 초기화 스크립트는 생성·병합하지 않습니다. Windows GPU 드라이버 설치와 게스트의 GPU 사용은 별도 확인 사항입니다. 비밀번호가 없으면 추가 password metadata 조회 없이 기존 생성 경로를 유지합니다. [Cloudbase-Init 암호 플러그인](https://cloudbase-init.readthedocs.io/en/1.1.6/plugins.html#setting-password-main)과 [Nova ConfigDrive](https://docs.openstack.org/nova/2025.2/admin/config-drive.html)를 참고하세요.

비밀번호는 요청 내부에서 secret으로 취급하고 응답·검증 오류·진행 메시지·실패/rollback 로그·활동 및 cloud-init 이력·Nova 사용자 metadata에 저장하지 않습니다. 다만 **Nova의 게스트 metadata와 config drive에는 암호화되지 않은 비밀번호가 있습니다**. 해당 자료의 접근을 비밀처럼 보호해야 합니다. API/SSE 완료나 Nova `ACTIVE`는 Windows 최초 초기화·비밀번호 적용·RDP 로그인 성공 증거가 아닙니다. 최초 초기화는 약20–30분이 걸릴 수 있고 첫 RDP 프로필 준비에도 시간이 필요합니다. RDP `TCP/3389` 보안 그룹은 운영 정책에 맞는 접속 원본으로 별도 설정하며 자동으로 개방하지 않습니다.


**플레이버 쿼터·호스트 용량 사전 검증**

사용자 sync/SSE와 관리자 `POST /api/v1/admin/instances/async`는 resolved compute AZ와 대상 프로젝트로 단일 VM 생성용 flavor eligibility를 목록 snapshot과 무관하게 새로 평가합니다. 프로젝트 instances/vCPU/RAM/GPU 쿼터가 남아도 요청한 CPU·RAM·GPU가 하나의 eligible compute 호스트에 함께 들어가지 않으면 생성하지 않습니다. VM 하나는 호스트의 Placement `max_unit`을 넘을 수 없습니다. 고정 flavor 규격은 변경하지 않으며 VCPU/PCPU, reserved, allocation ratio를 Placement로 검사합니다.

검사는 GPU 단기 예약·Cinder/Nova mutation 전에 수행됩니다. 확인된 부족은 flavor 종류와 무관하게 409입니다. 운영자 권한·조회·시간 초과·매핑·경계를 정할 수 없는 flavor 제약 또는 기본 compute AZ 정책 때문에 용량을 확인할 수 없으면 flavor 종류와 무관하게 503입니다. 확인되지 않은 용량으로 Nova에 생성을 요청하지 않으므로 이런 장애 동안 Afterglow 생성 경로는 모두 거부됩니다. 단일 NUMA 셀 요청은 호스트 합계로 평가합니다. 합계 부족은 409이고, 합계가 충분하면 `numa_unverified`로 허용해 Nova NUMA filter가 셀과 GPU NUMA 근접성을 최종 판단합니다. 자세한 snapshot 필드는 [플레이버 API](flavors.md#eligibilitycapacity)를 참조하세요.

목록의 `available`은 예약이나 생성 보장이 아닙니다. 목록 이후 다른 VM이 용량을 사용하면 제출 시 결과가 달라지며 최종 allocation은 Nova scheduler가 결정합니다. VM wizard도 제출 직전에 목록을 다시 읽고 부족/미확인으로 막히면 기존 선택을 보존한 채 플레이버 단계로 돌아갑니다. resize 증분 쿼터와 독립 관리자 Palimpsest build/import/runtime 배포 경로는 별도 계약입니다. 지원하지 않던 공개 SquashFS 소비 API는 제거했습니다.

**cloud-init 및 metadata 경계**

- plain VM은 typed empty `packages`/`write_files`/`runcmd` cloud-config를 사용합니다. GPU-only와 `data_mounts`-only VM은 각 bootstrap만 유지하고 layer artifact 또는 `union_*` placeholder를 만들지 않습니다.
- direct data mount lifecycle은 새 `afterglow_data_share_ids` metadata를 사용합니다. 기존 VM 정리를 위해 읽기 경로에서만 과거 `union_data_share_ids`를 fallback으로 허용합니다.
- GPU VM은 생성 시 canonical 설치기(`backend/app/data/install-gpu-monitoring.sh`)를 공개 origin(`app.frontend_base_url`)으로 렌더링해 `/opt/afterglow/install-gpu-monitoring.sh`로 받아 `--unattended --reboot --migrate-dcgm`(공개 origin이 설정되어 있으면 `--afterglow-url` 포함)으로 실행합니다. 동작하는 NVIDIA 드라이버가 없으면 Ubuntu 권장 드라이버를 설치하고 필요하면 재부팅 후 이어서 진행하며, DCGM 4 exporter를 설치하고 service discovery에 인스턴스를 보고합니다. 로그는 `/var/log/afterglow-gpu-install.log`입니다. Prometheus가 exporter(9400)를 수집하려면 `[monitoring] scrape_cidr`가 설정되어 `dcgm_exporter` 보안 그룹이 붙어야 합니다.
- **모든 GPU 생성 경로**: 일반 생성(sync·SSE), 고성능 컴퓨팅 예약·상주 인스턴스(`create_instance_for_gpu_reservation`), 관리자 cross-project 생성, MCP `request_project_server_create` 모두 Linux 이미지면 같은 설치기 cloud-init을 넣고 `node_exporter`·`dcgm_exporter` 보안 그룹을 붙입니다. Windows 이미지는 Linux cloud-init을 받지 않습니다. 사용자·예약 계정 cloud-config(`userdata`)와 합칠 때는 사용자 part를 먼저, 관리 part를 마지막에 두고 `Merge-Type: list(append)+dict(no_replace,recurse_list)+str()`을 붙입니다. 사용자 `runcmd`/`write_files`가 설치기를 덮어쓰지 않고 뒤에 이어 붙으며, 사용자 스칼라 설정(예: `package_update`)이 유지됩니다.
- **보안 그룹 재부착**: `[monitoring] auto_sg_enabled`와 `scrape_cidr`가 설정되면 API background 역할 `gpu-monitoring-security-groups`가 10분마다 모든 프로젝트의 GPU 서버(flavor extra_specs 또는 `gpu_flavor_prefix`로 판정, BUILD·ERROR 제외)를 확인하고 빠진 exporter 보안 그룹을 프로젝트에 만들어 ID로 붙입니다. 생성 중 SG 부착 실패, GPU flavor로 리사이즈, 다른 클라이언트로 만든 VM, 이전부터 있던 VM이 대상입니다. 게스트 안의 설치는 바꾸지 않습니다.
- **게스트 명령 `afterglow-gpu`**: root로 한 번 실행한 설치기는 자신을 `/opt/afterglow/install-gpu-monitoring.sh`에 보관하고 `/usr/local/bin/afterglow-gpu`로 연결하며 Afterglow URL을 `/opt/afterglow/gpu-monitoring.conf`에 기록합니다(설정 파일은 `AFTERGLOW_URL=` 한 줄만 형식 검사해 읽고 source하지 않습니다). 명령: `status`(=`--check`, root 불필요), `update`(Afterglow에서 최신 설치기를 받아 교체한 뒤 `--update`: 더 새로운 Ubuntu 권장 드라이버만 설치하고 낮추지 않음, DCGM 패키지를 최신으로 올려 재시작, 재등록), `reinstall`(드라이버·DCGM 패키지 재설치), `reinstall-monitoring`(DCGM만 재설치), `register`(재등록, 실패 시 종료 코드 1), `self-update`(설치기 교체만), `help`. 다운로드한 설치기는 Bash shebang·명령 세트 표식·`bash -n` 검사를 통과할 때만 교체합니다. 명령 뒤 옵션(`--yes`, `--reboot`, `--driver-version`)은 그대로 적용됩니다.
- Ubuntu 22.04/24.04 GPU 게스트는 Afterglow와 같은 origin의 `https://cloud.dmslab.re.kr/install-gpu-monitoring.sh`에서 설치기를 받을 수 있습니다. 원본은 `backend/app/data/install-gpu-monitoring.sh`입니다. backend가 `GET /api/v1/install/install-gpu-monitoring.sh`에서 설정된 공개 origin(`app.frontend_base_url`)을 기본 Afterglow URL로 넣어 렌더링하고, frontend가 `/install-gpu-monitoring.sh`에서 로그인 없이 그대로 전달합니다. 새 GPU VM의 cloud-init도 같은 렌더링 결과를 사용합니다. 따라서 받아 온 서버에 `--afterglow-url` 없이 등록됩니다. 스크립트는 GPU 모델, OS release, architecture, NVIDIA 드라이버 상태를 표시합니다. 동작 중인 드라이버는 기본 유지하며, `--upgrade`는 Ubuntu 권장 드라이버를 선택하고 `--driver-version <branch>`는 지정한 branch를 요청합니다. 드라이버가 정상 동작한 뒤에만 DCGM을 설정하며, 변경 후 재부팅이 필요할 수 있습니다. 방화벽은 변경하지 않으며 TCP/9400은 기존 Prometheus scrape CIDR로 제한해야 합니다.
- 기존 cloud-init의 DCGM 3 package와 새 DCGM 4 core가 충돌하면 스크립트는 기존 package를 자동 제거하지 않습니다. 상태를 확인하고 `--migrate-dcgm`을 명시해 재실행하면 NVIDIA 드라이버는 보존하면서 legacy DCGM package 교체를 승인합니다.
- 한 줄 실행(k3s 방식): `curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | sudo sh -s - install`. `sh -s -` 뒤에는 명령(`install`=`--unattended --reboot --migrate-dcgm`, `update`, `reinstall`, `reinstall-monitoring`, `register`, `status`, `self-update`)과 옵션을 그대로 넘깁니다. 스크립트 첫 부분은 POSIX `sh`로만 쓰여 있어, `sh`나 `bash -s`로 파이프 실행되면 자신을 제공한 Afterglow origin(렌더링된 기본값 또는 `AFTERGLOW_URL`)에서 `install-gpu-monitoring.sh`를 HTTPS로 임시 파일에 받아 같은 인자로 `bash`에 넘기고, 끝나면 임시 파일을 지웁니다. 그래서 파이프 실행에서도 `--reboot` 재부팅 재개와 `afterglow-gpu` 보관이 됩니다. origin을 모르는 원본 소스를 `sh`로 파이프하면 실패하고, `bash -s`면 기존처럼 그 자리에서 실행합니다. 스크립트는 로그인 없이 제공됩니다. backend가 응답하지 않거나 스크립트가 아닌 응답을 주면 frontend는 502를 반환합니다.
- 등록 대상 Afterglow URL은 `--afterglow-url`, `AFTERGLOW_URL`, 이전 실행이 기억한 URL, 설치기를 제공한 Afterglow origin 순으로 정해집니다. URL이 있으면 exporter가 준비된 뒤 설치기가 인스턴스 ID(OpenStack 메타데이터 서비스)를 `POST /api/v1/sd/dcgm/register`로 보고합니다. 서버가 Nova에서 수집 주소(floating IP가 없는 네트워크의 사설 fixed IPv4, 없으면 floating IPv4, 없으면 fixed 주소)를 읽어 9400 포트의 GPU 샘플을 직접 확인한 경우에만 등록하며, 실패하거나 URL이 없어도 설치는 실패하지 않고 경고만 출력합니다. 이미 정상 동작 중인 게스트에 재실행하면 설치 없이 재등록합니다.
- **최신 드라이버 확인**: `bash install-gpu-monitoring.sh --check`는 root 없이도 실행되며 아무것도 변경하지 않습니다. 로드된 드라이버, 설치된 패키지, Ubuntu 권장 패키지·버전, 설치 가능한 가장 높은 브랜치를 출력합니다. 종료 코드는 0(최신), 10(업데이트 가능), 11(동작하는 드라이버 없음)입니다. 드라이버 패키지는 브랜치 번호 내림차순으로, 같은 브랜치에서는 `-open` → `-server-open` → plain → `-server` 순으로 표시하고 같은 순서로 최신 패키지를 고릅니다(`--tui`의 브랜치 선택 목록도 동일).
- **업데이트/재설치**: `--upgrade`는 Ubuntu 권장 드라이버로 올리고, `--driver-version <branch>`는 특정 브랜치를 고정합니다. `--reinstall-driver`는 설치된 드라이버 패키지(및 대응하는 `nvidia-dkms-*`)를 `apt-get install --reinstall`로 다시 설치합니다(purge하지 않으므로 container toolkit 등 다른 NVIDIA 패키지는 유지). 사용자 확인이 필요하므로 `--yes`를 주거나 터미널에서 실행해야 합니다. 드라이버가 바뀌면 실행 중인 DCGM 서비스를 재시작합니다. `--skip-monitoring`은 드라이버 단계만 수행합니다.
- **TUI**: 저장한 파일로 `sudo bash install-gpu-monitoring.sh --tui`를 실행하면 whiptail/dialog(없으면 번호 입력)로 현재 상태를 보여 주고, 드라이버 유지/권장 버전 업데이트/브랜치 선택/재설치, DCGM 설치 여부, Afterglow URL을 차례로 묻고 요약을 확인한 뒤 적용합니다. 취소하면 아무것도 바꾸지 않습니다. 입력은 `/dev/tty`에서 읽으며 `curl | bash -s` 스트리밍 실행에서의 TUI 동작은 검증하지 않았으므로 파일로 내려받아 실행하세요.
- **cloud-init 무인 설치**: `--unattended`는 `--yes`를 포함하고 needrestart·apt 대화상자를 끄며 dpkg 잠금을 최대 600초 기다립니다. `--reboot`를 더하면 드라이버 적용에 재부팅이 필요할 때 스크립트를 `/var/lib/afterglow-gpu`에 저장하고 일회성 systemd 유닛을 등록한 뒤 재부팅하며, 부팅 후 자동으로 이어서 완료하고 유닛과 상태를 지웁니다(재개 실행에서는 `--reboot`/`--reinstall-driver`를 제거해 반복을 막습니다). Afterglow가 만드는 GPU VM은 이 과정을 자동으로 넣으므로, 직접 만든 VM에만 아래처럼 한 줄 설치(`install` = `--unattended --reboot --migrate-dcgm`)를 넣습니다. 파이프 실행이 설치기를 임시 파일로 받아 실행하므로 재부팅 후 재개와 `afterglow-gpu` 보관이 그대로 동작합니다. 예:
  ```yaml
  #cloud-config
  runcmd:
    - curl -sfL https://cloud.dmslab.re.kr/install-gpu-monitoring.sh | sh -s - install > /var/log/afterglow-gpu-install.log 2>&1
  ```
- Prometheus service discovery는 Nova UUID를 `instance_id` label로 전달합니다. instance metrics API와 GPU Grafana 패널은 이 label로 DCGM series를 선택합니다. Helm은 mount된 `/api/v1/sd/prometheus/targets` 경로를 사용합니다.
- GPU Grafana 대시보드는 canonical `monitoring/grafana/provisioning/dashboards/instance-gpu.json`의 검증된 복사본을 Helm dashboard bundle과 기존 Kubernetes `grafana-dashboards` ConfigMap에 포함합니다. 따라서 문서화된 `kubectl apply -f deploy/k8s-template/monitoring/grafana/` 경로에서도 별도 부모 Kustomize generator 없이 함께 적용됩니다.

이 계약은 새로 생성되는 일반 VM의 rendered user-data에 적용되며 기존 guest를 자동 변경하지 않습니다. 관리자 Palimpsest artifact·Dockerfile build/import·full-root runtime 배포와 `/api/v1/libraries`의 파일 스토리지 관리용 카탈로그는 별도로 유지합니다. 일반 VM 요청에서 `libraries`, `strategy`, `scheduling`, `existing_upper_volume_id`를 보내지 마세요.


**응답 (201 Created)** — 생성된 Nova 서버 객체

**오류**
- `400 Bad Request` — boot source 검증 실패(`image_id`/`boot_volume_id` 동시 지정 또는 둘 다 누락), 볼륨 상태 불량, 이름 정규화 실패
- `409 Conflict` — 프로젝트 인스턴스/vCPU/RAM/GPU 쿼터 초과 또는 확인된 같은 호스트 CPU·RAM·GPU 용량 부족
- `422 Unprocessable Entity` — `admin_pass` 길이/제어 문자 또는 요청 모델 오류, `github_username` 형식 오류, GitHub 사용자/조직 부적합, 공개 SSH 키 없음
- `429 Too Many Requests` — GitHub API 요청 한도 도달(`Retry-After` 헤더 포함)
- `503 Service Unavailable` — GPU flavor의 호스트 capacity·쿼터·AZ 정책 또는 GitHub 정보를 검증할 수 없어 생성 전에 차단
- `500 Internal Server Error` — 생성 실패(리소스는 역순 롤백됨). 비관리자에게는 상세 원인이 숨겨집니다. 시스템 관리자에게는 Nova `fault` 메시지가 HTML 없는 한 줄(300자 이내)로 표시되며, ERROR 직후에는 fault가 아직 기록되지 않았을 수 있어 최대 3회 다시 읽습니다. Nova가 fault를 남기지 않았으면 그 사실과 서버 ID가 표시됩니다

### POST /api/v1/instances/async

인스턴스를 비동기적으로 생성하며 SSE(Server-Sent Events) 스트림으로 실시간 진행률을 전달합니다. 쿼터·호스트 capacity 검증은 SSE 응답을 열기 전에 끝나며 부족은 409, 미확인은 flavor 종류와 무관하게 503 응답입니다. 관리자 SSE도 동일하게 대상 프로젝트를 재검증합니다.

**요청 본문**: `POST /api/v1/instances`와 동일

**응답**: `text/event-stream`. 각 이벤트는 `ProgressMessage` JSON.

```json
{
  "step": "MANILA_PREPARING",
  "progress": 20,
  "message": "파일 스토리지 준비 완료",
  "elapsed_seconds": 3.2,
  "instance_id": null,
  "error": null
}
```

**step 값 목록** (실제 진행률 구간)

| step | 진행률 | 설명 |
|------|--------|------|
| `MANILA_PREPARING` | 0 → 20% | 파일 스토리지(라이브러리 share / data_mounts) 접근 규칙 준비 |
| `BOOT_VOLUME_CREATING` | 20 → 45% | 부트 볼륨 생성(이미지 기반) 또는 기존 볼륨 검증 |
| `UPPER_VOLUME_CREATING` | 45 → 60% | OverlayFS upper 볼륨 생성 또는 기존 볼륨 재사용 (libraries 있을 때만) |
| `USERDATA_GENERATING` | 60 → 65% | cloud-init user-data 생성 (libraries/GPU/data_mounts 중 하나라도 있을 때) |
| `SERVER_CREATING` | 65 → 95% | Nova 서버 생성 |
| `ATTACHING_VOLUME` | 95 → 100% | upper·추가·신규 볼륨 연결 |
| `FLOATING_IP_CREATING` | 100% | Floating IP 생성·연결 (tenant 네트워크 선택 시) |
| `COMPLETED` | 100% | 완료. `instance_id` 포함 |
| `FAILED` | — | 실패. `error` 포함(비관리자에게는 generic 메시지, 시스템 관리자에게는 위 500 항목과 같은 Nova fault 한 줄 또는 "fault를 기록하지 않았습니다" 안내) |

**실패 시 롤백**

생성 도중 오류가 발생하면 이미 생성된 리소스를 역순으로 정리합니다.

| 순서 | 롤백 대상 |
|------|-----------|
| 1 | Floating IP 삭제 |
| 2 | Nova 서버 삭제 |
| 3 | 부트 볼륨(신규 생성분) / upper 볼륨(신규 생성분) 삭제 |
| 4 | Manila access rule 취소 |
| 5 | 동적(dynamic) 파일 스토리지 삭제 |

> 기존 볼륨을 재사용(`boot_volume_id`/`existing_upper_volume_id`)한 경우 롤백에서 삭제하지 않습니다.

### POST /api/v1/instances/bulk-action

여러 인스턴스에 대해 동일 액션을 일괄 수행합니다. 각 인스턴스마다 소유권을 검증하며 **부분 성공을 허용**합니다. **속도 제한: 10회/분.**

**요청 본문**

```json
{ "action": "stop", "instance_ids": ["uuid-1", "uuid-2"] }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `action` | string | 예 | `start` \| `stop` \| `delete` \| `reboot` |
| `instance_ids` | array[string] | 예 | 대상 UUID 목록 (1–50개) |

**응답 (200 OK)** — per-id 결과 배열. 오류는 소유권/존재 여부를 노출하지 않도록 generic 메시지로 통일합니다.

```json
{ "results": [ { "id": "uuid-1", "ok": true }, { "id": "uuid-2", "ok": false, "error": "처리 실패" } ] }
```

`delete` 대상이 Waygate 게이트웨이 VM이면 그 항목만 `{ "id": "gw-1", "ok": false, "error": "This resource is managed by Waygate; change it through Waygate", "code": "waygate_managed_resource" }`로 거부하고 나머지 대상은 계속 처리합니다. `start`/`stop`/`reboot` 일괄 액션은 게이트웨이에도 그대로 적용됩니다.

### DELETE /api/v1/instances/{instance_id}

인스턴스와 연관 리소스(헬스 토큰, dynamic share, upper 볼륨, CephX/NFS access rule, Floating IP)를 함께 정리합니다. 연관 리소스 정리는 best-effort입니다. **속도 제한: 5회/분.**

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `instance_id` | path | string | 예 | 인스턴스 UUID |

**응답**: `204 No Content`

---

## 2. 인스턴스 제어

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/instances/{instance_id}/start` | 인스턴스 시작 (30/분) |
| `POST` | `/api/v1/instances/{instance_id}/stop` | 인스턴스 중지 (30/분) |
| `POST` | `/api/v1/instances/{instance_id}/reboot` | 인스턴스 재시작 (30/분) |
| `POST` | `/api/v1/instances/{instance_id}/shelve` | 인스턴스 쉘브 (리소스 해제, 디스크 유지, 30/분) |
| `POST` | `/api/v1/instances/{instance_id}/unshelve` | 쉘브된 인스턴스 복원 (30/분) |
| `GET` | `/api/v1/instances/{instance_id}/console` | VNC 콘솔 URL 반환 |
| `GET` | `/api/v1/instances/{instance_id}/resize-flavors` | 현재 VM 기준 변경 가능한 플레이버와 증분 쿼터 적격성 |
| `POST` | `/api/v1/instances/{instance_id}/resize` | 소유 VM의 cold resize 요청 |
| `POST` | `/api/v1/instances/{instance_id}/confirm-resize` | `VERIFY_RESIZE` 결과 확정 |
| `POST` | `/api/v1/instances/{instance_id}/revert-resize` | `VERIFY_RESIZE` 결과 되돌리기 |
| `GET` | `/api/v1/instances/{instance_id}/log` | 콘솔 로그 반환 |

기존 start/stop/reboot/shelve/unshelve 제어 액션은 소유권 검증 후 **`204 No Content`** 를 반환합니다. `start`는 정지(`SHUTOFF`) 상태, `stop`은 실행 상태를 전제로 하며, 상태가 맞지 않으면 하위 Nova 오류가 `500`으로 전달됩니다.

공용 사용자·관리자 UI의 보관·삭제·리사이즈 진입점은 정확한 `SHUTOFF` 상태와 쓰기 권한을 요구합니다. 확인창 뒤에도 최초 대상·상태·토큰·프로젝트·권한을 재검사합니다. 기존 Nova API와 관리자 복구·마이그레이션 계약 자체를 좁히지는 않습니다. 정지는 컴퓨트 할당·쿼터를 유지합니다. `SHELVED`만으로 자원 반환을 판단하지 않고 `SHELVED_OFFLOADED` 완료 또는 삭제 뒤 호스트 컴퓨트 반환을 확인합니다. 보관 후 인스턴스·보존 볼륨 사용량은 남고 CPU/RAM 쿼터 반환은 Placement 기반/기존 집계 방식에 따라 다릅니다.

### 소유 인스턴스 리사이즈

프로젝트의 쓰기 권한을 가진 사용자는 자신이 소유한 VM의 플레이버를 변경할 수 있습니다. `GET /api/v1/instances/{instance_id}/resize-flavors`는 현재 플레이버를 기준으로 보이는 플레이버의 `FlavorInfo` 목록과 `eligibility`(선택 가능 여부와 quota blocker)를 반환합니다. 코어·RAM·GPU 쿼터는 생성 총량이 아닌 **현재 플레이버 대비 증가분**으로 평가합니다. 현재와 동일한 플레이버는 선택할 수 없으며, 이미지 기반 VM은 플레이버 디스크 축소도 선택할 수 없습니다. 볼륨 기반 VM은 플레이버 디스크 축소 제약에서 제외됩니다.

Nova2.47+는 현재 플레이버를 ID 없이 `original_name`·vCPU·RAM·disk·extra_specs의 인스턴스 내장 snapshot으로 반환할 수 있습니다. SDK가 이름을 `id`처럼 노출해도 native ID로 취급하지 않습니다. 이 경우 실제 할당 snapshot으로 증분·디스크 제약을 계산하므로 기존 catalog 플레이버의 삭제·비공개·이름 변경·동명 사양 변경에도 목록을 읽을 수 있습니다. Snapshot은 내부 admission 전용이고 API·직렬화 cache에는 포함하지 않습니다. ID가 없을 때 같은 이름은 보수적으로 동일 플레이버로 차단하며, rename 뒤 숨은 native ID를 추정하지 않습니다(Nova가 최종 거부). Legacy 응답은 기존 exact-ID/유일 이름 조회를 유지하며 필수 자원값이 없거나 잘못되면409로 거부합니다.

`POST /api/v1/instances/{instance_id}/resize` 요청 본문은 `{ "flavor_id": "target-flavor-id" }`입니다. 서버는 요청 시 인스턴스 소유권, 쓰기 권한, 대상 플레이버, 디스크 제약 및 최신 쿼터를 다시 검증하므로 조회 결과를 클라이언트에서 변경해도 우회할 수 없습니다. Nova cold resize는 VM 재시작을 수반합니다. 응답의 `status`는 `resizing`이며 VM이 `VERIFY_RESIZE`가 된 뒤 `POST .../confirm-resize`(`status: confirmed`) 또는 `POST .../revert-resize`(`status: reverting`) 중 하나를 선택해야 합니다. 일반 사용자 경로와 별도로 관리자 전용 `/api/v1/admin/instances/{id}/resize`, `/confirm-resize`, `/revert-resize`는 계속 유지됩니다.

타 프로젝트 소유 또는 없는 인스턴스는 404, 읽기 전용 사용자 mutation은 403입니다. 유효하지 않은 상태·대상·quota는 요청을 거부하며 Nova 실행 실패는 성공 응답으로 바꾸지 않습니다.

### GET /api/v1/instances/{instance_id}/console

인스턴스의 VNC 콘솔 접속 URL을 반환합니다.

**응답 (200 OK)**

```json
{ "url": "https://.../vnc_auto.html?token=..." }
```

### GET /api/v1/instances/{instance_id}/log

인스턴스의 콘솔 로그를 반환합니다.

| 파라미터 | 위치 | 타입 | 기본값 | 설명 |
|----------|------|------|--------|------|
| `length` | query | integer | 100 | 반환할 로그 라인 수 (`0`–`100000`, `0`이면 전체 로그) |

**응답 (200 OK)**

```json
{ "output": "콘솔 로그 텍스트..." }
```

---

## 3. 볼륨 관리

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/{instance_id}/volumes` | 연결된 볼륨 목록 |
| `POST` | `/api/v1/instances/{instance_id}/volumes` | 볼륨 연결 |
| `DELETE` | `/api/v1/instances/{instance_id}/volumes/{volume_id}` | 볼륨 해제 |
| `PATCH` | `/api/v1/instances/{instance_id}/volumes/{volume_id}` | 볼륨 연결 옵션 수정 |

볼륨 연결·해제·`delete_on_termination` 변경은 사용 일정 등록 여부와 무관하게 실제 native owner의 같은 ephemeral usage lease를 사용하여 만료 작업과 조정합니다. Redis coordination 불가·lease 상실·만료 작업과의 충돌은409이며, native 상태와 일정을 새로 확인한 뒤 판단합니다.

### GET /api/v1/instances/{instance_id}/volumes

연결된 볼륨 목록을 반환합니다. 각 항목에 `name`/`size`/`status`가 함께 resolve됩니다.

### POST /api/v1/instances/{instance_id}/volumes

인스턴스에 기존 볼륨을 연결합니다.

**요청 본문**

```json
{ "volume_id": "uuid-string" }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `volume_id` | string | 예 | 연결할 볼륨 UUID |

**응답**: `201 Created`

### DELETE /api/v1/instances/{instance_id}/volumes/{volume_id}

인스턴스에서 볼륨 연결을 해제합니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `instance_id` | path | string | 예 | 인스턴스 UUID |
| `volume_id` | path | string | 예 | 볼륨 UUID |

**응답**: `204 No Content`

### PATCH /api/v1/instances/{instance_id}/volumes/{volume_id}

볼륨 연결의 `delete_on_termination` 플래그를 변경합니다(인스턴스 삭제 시 볼륨 동반 삭제 여부).

**요청 본문**

```json
{ "delete_on_termination": true }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `delete_on_termination` | boolean | 예 | 인스턴스 종료 시 볼륨 동반 삭제 여부 |

**응답**: `204 No Content`

---

## 4. 네트워크 인터페이스

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/{instance_id}/interfaces` | 네트워크 인터페이스 목록 |
| `POST` | `/api/v1/instances/{instance_id}/interfaces` | 인터페이스 추가 |
| `DELETE` | `/api/v1/instances/{instance_id}/interfaces/{port_id}` | 인터페이스 제거 |

### POST /api/v1/instances/{instance_id}/interfaces

인스턴스에 새 네트워크 인터페이스를 추가합니다.

**요청 본문**

```json
{ "net_id": "uuid-string" }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `net_id` | string | 예 | 연결할 네트워크 UUID |

**응답**: `201 Created`

### DELETE /api/v1/instances/{instance_id}/interfaces/{port_id}

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `instance_id` | path | string | 예 | 인스턴스 UUID |
| `port_id` | path | string | 예 | 포트 UUID |

**응답**: `204 No Content`

---

## 5. 보안 그룹

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/{instance_id}/security-groups` | 인스턴스의 포트 및 보안 그룹 목록 |
| `POST` | `/api/v1/instances/{instance_id}/ports/{port_id}/security-groups` | 포트 보안 그룹 교체 |

### GET /api/v1/instances/{instance_id}/security-groups

인스턴스의 포트 목록과 프로젝트 전체 보안 그룹 및 각 그룹의 `rules`를 함께 반환합니다. 각 포트의 `security_group_ids`가 해당 인터페이스에 적용된 그룹 ID입니다.

**응답 (200 OK)**

```json
{
  "ports": [{
    "id": "ee674058-6b65-4d08-bb80-ed082bb4d2d7",
    "network_id": "32c1bcea-f823-4577-88c1-603c76443a34",
    "mac_address": "fa:16:3e:06:b2:7a",
    "fixed_ips": [{"ip_address": "192.168.0.68"}],
    "security_group_ids": ["abc422ef-a804-4eb5-9908-95b5fd65be72"],
    "status": "ACTIVE"
  }],
  "security_groups": [{
    "id": "abc422ef-a804-4eb5-9908-95b5fd65be72",
    "name": "default",
    "description": "SSH access",
    "rules": [{
      "id": "ae033408-5d69-414c-b546-1c7d7f0c7a78",
      "direction": "ingress",
      "protocol": "tcp",
      "port_range_min": 22,
      "port_range_max": 22,
      "remote_ip_prefix": "203.0.113.0/24",
      "ethertype": "IPv4",
      "remote_group_id": null
    }]
  }]
}
```

상세 화면은 각 인터페이스의 보안 그룹 아래에 **적용된 허용 규칙**을 표시합니다. 목록 상세 패널과 직접 상세는 같은 컴포넌트를 사용합니다.

- 해당 포트에 적용된 그룹만 합칩니다. 프로젝트의 다른 그룹은 원격 그룹 이름 조회에만 사용하며 그 규칙을 추가하지 않습니다.
- 인바운드/아웃바운드를 나눠 IP 버전, 프로토콜, 포트 또는 ICMP 유형·코드와 출발지/대상을 표시합니다. 전체 프로토콜·전체 포트·IPv4/IPv6 전체 대역과 원격 그룹의 이름/전체 ID를 구분합니다.
- 인바운드와 아웃바운드 표는 기본적으로 접혀 있습니다. 각 방향의 펼치기/접기는 인터페이스별로 독립적이며, 인터페이스 순서가 바뀌어도 해당 포트의 펼침 상태를 유지합니다. 버튼은 확장 상태를 알리고 마우스와 Enter/Space 키로 조작할 수 있습니다.
- 방향·IP 버전·프로토콜·원격 대상이 같은 중복을 제거하고 TCP/UDP/SCTP의 겹치거나 연속된 포트 범위를 합칩니다. 서로 다른 CIDR은 포함 관계라도 별도로 보존하며 ICMP 유형·코드는 포트 범위로 합치지 않습니다.
- 별도 인터페이스 목록 cache보다 이 응답의 포트별 적용 ID를 우선합니다. 편집 중 미저장 선택은 표시를 바꾸지 않습니다. 저장 후 기존 refresh dispatch로 보안 그룹을 독립 조회하여 브라우저의 저장 전 ordinary GET에 합류하지 않게 합니다.
- 최초 조회·상세 전환·저장 후 재조회 중에는 정책을 로딩 상태로 두고, 일반 silent polling은 직전 정책을 유지합니다. 조회 실패·적용 그룹 누락·그룹 미적용·허용 규칙 없음은 서로 다른 상태입니다. 실패하거나 그룹이 누락되면 이전/부분 규칙을 완전한 합집합으로 표시하지 않으며, silent 재시도 중 오류는 성공한 응답이 올 때까지 유지합니다.
- 조회 중·실패·그룹 누락·미적용 안내는 접기/펼치기와 관계없이 표시합니다. 조회 결과의 갱신은 방향별 펼침 상태를 초기화하지 않습니다.
- 작은 화면에서는 표 안에서만 가로 스크롤합니다. 이 결과는 보안 그룹의 허용 정책이며 게스트 서비스 실행, OS 방화벽과 라우팅을 포함한 실제 연결 가능성은 별도 확인해야 합니다.

현재 서버 GET은 `refresh=true`를 읽지 않고 기존 SG cache를 사용합니다. 공통 cache 무효화는 같은 프로세스·event loop의 저장 전 flight를 분리하고 늦은 재저장을 막지만 이미 시작한 호출자에게는 이전 snapshot이 반환될 수 있으며 다른 worker의 flight는 차단하지 않습니다. 별도 규칙 CRUD도 이 인스턴스별 cache를 무효화하지 않습니다. 따라서 브라우저의 독립 요청만으로 실제 Neutron의 즉시 최신성을 보장하지 않으며, 실제 Neutron 저장·조회 경로는 별도 검증해야 합니다.

### POST /api/v1/instances/{instance_id}/ports/{port_id}/security-groups

지정된 포트의 보안 그룹을 교체합니다(기존 목록 대체).

**요청 본문**

```json
{ "security_group_ids": ["uuid-1", "uuid-2"] }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `security_group_ids` | array[string] | 예 | 설정할 보안 그룹 UUID 목록 (기존 목록 교체) |

---

## 6. 소유자 정보

### GET /api/v1/instances/{instance_id}/owner

인스턴스 소유 사용자의 표시 정보를 반환합니다.

**응답 (200 OK)**

```json
{ "display": "alice(alice@example.com)", "name": "alice", "email": "alice@example.com" }
```

> 사용자 조회에 실패하면 `{"display": "<user_id>"}`, `user_id`가 없으면 `{"display": "-"}`를 반환합니다.

---

## 7. Floating IP 관리

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/instances/{instance_id}/floating-ip` | Floating IP 자동 생성 + 인스턴스 연결 |
| `DELETE` | `/api/v1/instances/{instance_id}/floating-ip` | 인스턴스 Floating IP 해제 + 삭제 |

### POST /api/v1/instances/{instance_id}/floating-ip

인스턴스 포트의 서브넷 → 라우터 → 연결된 외부 네트워크를 자동 판별하여 Floating IP를 생성·연결합니다. 연결 실패 시 생성된 Floating IP는 자동 정리됩니다.

| 파라미터 | 위치 | 타입 | 필수 | 설명 |
|----------|------|------|------|------|
| `instance_id` | path | string | 예 | 인스턴스 UUID |
| `port_id` | query | string | 아니오 | 연결할 포트 ID (미지정 시 미점유 첫 포트 자동 선택) |

**응답 (200 OK)**

```json
{ "id": "uuid-string", "floating_ip_address": "203.0.113.10" }
```

**오류**
- `400 Bad Request` — 인스턴스에 포트가 없음 / 모든 인터페이스에 이미 FIP 할당됨
- `404 Not Found` — 지정한 인터페이스 없음
- `409 Conflict` — 해당 인터페이스에 이미 Floating IP 할당됨
- `422 Unprocessable Entity` — 서브넷이 외부 네트워크와 라우터로 연결되어 있지 않음/도달 불가
- `500 Internal Server Error` — 할당 실패

### DELETE /api/v1/instances/{instance_id}/floating-ip

인스턴스에 연결된 모든 Floating IP를 해제·삭제합니다(best-effort).

**응답**: `204 No Content`

---

## 8. 관리자 패스워드 재설정

QEMU Guest Agent(QGA)를 통해 게스트 OS 계정의 비밀번호를 변경합니다. 두 엔드포인트는 **프로젝트 쓰기 권한**에 더해 **검증된 시스템 관리자** 또는 **현재 프로젝트의 Nova `user_id`가 본인인 생성자**만 허용합니다. 같은 프로젝트의 다른 사용자나 프로젝트 `admin` 역할만 가진 사용자는 타인 생성 인스턴스의 비밀번호를 변경할 수 없습니다. 수정 가능한 인스턴스 metadata는 생성자 증거로 사용하지 않습니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/{server_id}/admin-password/precheck` | 재설정 가능 여부 사전 점검 |
| `POST` | `/api/v1/instances/{server_id}/admin-password` | 패스워드 재설정 |

### GET /api/v1/instances/{server_id}/admin-password/precheck

**응답 (200 OK)** — `AdminPasswordPrecheck`

| 필드 | 타입 | 설명 |
|------|------|------|
| `supported` | boolean | 재설정 가능 여부 |
| `reason` | string \| null | 불가 사유 |
| `os_admin_user` | string \| null | 게스트 관리자 계정명 (이미지 메타데이터 기준) |
| `server_status` | string | 현재 Nova 상태 |

> `supported=true`는 `ACTIVE` 상태와 이미지 메타데이터의 `hw_qemu_guest_agent=yes/true/1`을 확인한 결과입니다. 게스트에서 QGA가 실행 중인지 또는 실제 비밀번호 변경이 적용되는지는 이 조회로 증명하지 않습니다. 이미지 부팅은 Glance, 볼륨 부팅은 Nova의 루트 장치에 연결된 Cinder 볼륨을 확인합니다. 루트 장치가 숨겨진 일반 사용자 응답은 유일한 bootable 볼륨만 사용하고 모호한 다중 부팅 볼륨은 미지원으로 처리합니다. `/dev/vda`를 루트로 추측하지 않습니다.

### POST /api/v1/instances/{server_id}/admin-password

**요청 본문**

```json
{ "new_password": "string(8-128)" }
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `new_password` | string | 예 | 새 관리자 비밀번호 (8–128자) |

**응답**: `204 No Content` — Nova `changePassword` 요청이 수락되었습니다. 게스트 적용 완료나 로그인 성공을 의미하지 않습니다.

**오류**
- `403 Forbidden` — 생성자/시스템 관리자 또는 프로젝트 쓰기 권한이 없음, Nova 정책 거부
- `404 Not Found` — 인스턴스 없음 또는 비관리자의 타 프로젝트 인스턴스
- `409 Conflict` — `ACTIVE` 상태가 아님 / QGA 메타데이터 미활성 / Nova 충돌
- `422 Unprocessable Entity` — 비밀번호 길이 등 요청 검증 실패
- `400/401/501/503` — Nova가 해당 요청을 거부하거나 지원하지 않음
- `502 Bad Gateway` — Nova 조회·변경 요청의 예상치 못한 실패

비밀번호는 `SecretStr`로 처리하고 응답·오류·감사 기록에 저장하지 않습니다. 감사 로그에는 요청의 성공/실패만 기록합니다. 게스트 계정은 `os_admin_user` 이미지 속성 또는 Nova 드라이버의 OS별 기본값으로 결정하며 임의 계정 선택은 제공하지 않습니다. Windows는 콘솔·RDP, Linux는 콘솔·SSH로 적용을 확인해야 하고 Linux의 SSH 비밀번호 로그인 정책은 별도입니다.

관리자 인스턴스 상세는 검증된 시스템 관리자에게 버튼을 표시하고, 일반 사용자 상세는 생성자 본인에게만 표시합니다. 미지원 사전점검(`supported=false`)이면 버튼을 비활성화하고 일반 사용자 상세의 안내·툴팁·열린 비밀번호 창에는 “지원되지 않는 인스턴스입니다.”를 표시합니다. 관리자 상세에는 QGA 메타데이터·ACTIVE 상태 등 API가 반환한 정확한 사유를 유지합니다. 표시 기준은 상세 화면의 관리자 모드이므로 시스템 관리자가 일반 사용자 상세를 보더라도 일반 안내를 사용합니다. 사전점검 중·조회 오류는 미지원과 구분하고 API 응답과 권한·지원 판정은 바꾸지 않습니다. 새 비밀번호·확인 입력은 창 종료 시 지웁니다.

---

## 9. 파일 스토리지 접근 권한 (storage-attachments)

이 API는 Manila 접근 규칙을 인스턴스와 연결합니다. 게스트 mount/unmount·SSH·agent 실행은 하지 않습니다. NFS는 현재 인스턴스의 정확한 fixed IP, CephFS는 이름 변경에 영향받지 않는 `afterglow-<instance UUID.hex>` CephX identity를 사용합니다. 인스턴스·share 관리 권한이 필요하며 public share 조회 가능 여부는 관리 권한을 부여하지 않습니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/instances/{instance_id}/storage-attachments` | 정확한 접근 규칙 부여·연결 정보 반환 |
| `GET` | `/api/v1/instances/{instance_id}/storage-attachments` | 비밀 없는 연결·실제 규칙 상태 목록 |
| `POST` | `/api/v1/instances/{instance_id}/storage-attachments/{file_storage_id}/connection-info` | 관리되는 active CephFS 규칙의 명시적 연결 정보·키 조회 |
| `DELETE` | `/api/v1/instances/{instance_id}/storage-attachments/{file_storage_id}` | 정확히 추적하는 관리 규칙만 회수 |

### 접근 규칙 요청

`StorageAttachRequest`는 `{ "file_storage_id": "share-uuid", "read_only": false, "fixed_ip": "10.0.0.5" }`를 받습니다. NFS의 `fixed_ip` 생략은 유일한 fixed IP일 때만 허용합니다. 다중 fixed IP는 선택이 필요하고 floating IP·CIDR·다른 IP·미지원 프로토콜은 변경 전에 거부합니다. CephFS에는 IP를 지정하지 않습니다. `read_only`는 접근 규칙의 `ro/rw`이지 mount 옵션이 아닙니다. 이전 `mount_point` 등 추가 필드는 `422`입니다. VM 생성의 별도 `data_mounts`/`DataMountSpec` 계약은 유지됩니다.

### 응답과 비밀 경계

POST는 `200`, GET는 같은 비밀 없는 객체의 배열을 반환합니다. 필드는 `file_storage_id`, `name`, `share_proto`, `status`, `access_id`, `access_type`, `access_to`, `access_level`, 실제 `state`, `association_state`, `managed`, `exports`, `share_network_id`, `share_network`입니다. `association_state`는 `tracked/mismatch/untracked/unknown`이며 `active` 규칙도 실제 게스트 연결을 증명하지 않습니다. `new/applying/denying/error` 등을 성공한 mount로 표시하지 않습니다.

GET에는 키·keyring·mount 명령이 없습니다. 새 active CephFS grant 또는 권한 있는 명시적 connection-info POST만 필요할 때 `secret: {type:"cephx_key", value:"..."}`를 포함하며 `Cache-Control: no-store`를 사용합니다. UI는 이를 현재 패널 메모리에만 표시하고 닫기·대상/프로젝트/토큰/권한 전환에서 지웁니다. 화면에서 지워도 제공자의 CephX credential은 회수되지 않습니다. guest OS에 맞는 클라이언트·export/network 도달성·안전한 키 전달은 사용자가 준비합니다.

### 회수와 인스턴스 삭제

Nova metadata에는 share ID, 정확한 rule ID/type/target/level, managed 여부만 compact하게 기록합니다. 기존 외부 규칙은 `managed=false`이고 이 경로로 회수할 수 없습니다. 다른 VM·이름 prefix·광역 IP 규칙을 추정하여 삭제하지 않습니다. 잘못된 metadata와 provider mismatch는 fail closed합니다.

회수는 Manila 2.65의 정확한 `GET share-access-rules/{rule_id}`로 identity를 검증하고 deny 이후 다시 확인합니다. **정확한 HTTP 404만 부재**이며 빈/불완전 목록은 부재 증거가 아닙니다. pending은 `409`, 제공자 조회/처리 불확실성은 `502`로 남기고 tracking을 유지합니다. terminal absence 확인 후에만 metadata를 지우고 `204`를 반환합니다. 단건·bulk VM 삭제도 관리 grant 회수를 native 서버 삭제 전에 수행하여 미완료 시 VM과 tracking을 보존합니다. 기존 Union/prebuilt 정리는 별도 계약으로 유지됩니다.

이미 삭제된 파일 스토리지의 잔여 연결도 정확한 rule 조회의 HTTP404가 확인되면 정리할 수 있습니다. Rule이 남아 있으면 현재 파일 스토리지 관리 권한과 규칙 소유권·대상을 검증한 뒤에만 회수합니다. 부모 share 조회 실패나 rule403/503을 부재로 취급하지 않습니다.

---

## 10. 리소스 메트릭

현재 caller의 Keystone catalog `metric` endpoint에서 Gnocchi를 자동 발견하여 Ceilometer 수집값을 우선 읽습니다. 현대 Ceilometer의 제거된 REST API는 호출하지 않습니다. Native 서비스 부재·권한 거절·미수집·실패 시 CPU/guest RAM·네트워크·disk I/O는 기존 Prometheus(node_exporter → libvirt-exporter, GPU는 DCGM) 경로를 지표별로 사용합니다. Native 일부 지표가 실패해도 다른 지표는 유지됩니다.

사용자 **VM 메트릭**(`/dashboard/observability`)은 현재 프로젝트의 실제 Nova 인스턴스를 검색·선택하고 아래 UUID-specific API를 호출한다. Compute-node `node_exporter`의 host dashboard를 VM 데이터로 사용하지 않는다. 기존 fallback에서 node exporter를 사용하는 경우에도 Nova UUID로 식별되는 guest 수집 대상이며 임의 host 합계가 아니다. Backend Nova 소유권과 Gnocchi resource/project를 검증하고, 미수집/실패는 host 지표나0으로 대체하지 않는다. 사용자 모드에서는 관리자 identity도 Grafana iframe을 열지 않는다.

Infrastructure Grafana catalog `GET /api/v1/grafana/dashboards`는 fresh system-admin 확인을 요구한다. 관리자 instance monitoring은 기존 admin metrics endpoint와 명시적 admin mode를 사용한다. Grafana URL의 project 변수나 UID 비공개는 외부 Grafana의 tenant 인가가 아니며 direct-origin ACL은 별도 운영 설정·검증 대상이다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/{instance_id}/metrics` | 단일 메트릭 시계열 |
| `GET` | `/api/v1/instances/{instance_id}/metrics-batch` | 다중 메트릭 시계열 일괄 조회 |
| `GET` | `/api/v1/instances/metrics-summary-batch` | 프로젝트 전체 7일 CPU/메모리 요약 + 저사용 판단 |
| `GET` | `/api/v1/instances/{instance_id}/metrics-summary` | 인스턴스 min/avg/max 요약 + 리사이즈 권장 |

**공통 파라미터**

| 파라미터 | 값 | 설명 |
|----------|-----|------|
| `metric` | `cpu`, `memory`, `network_rx`, `network_tx`, `disk_read`, `disk_write`, `gpu_util`, `gpu_mem`, `disk_read_iops`, `disk_write_iops`, `network_rx_packets`, `network_tx_packets`, `memory_resident`, `disk_allocation`, `memory_swap_in`, `memory_swap_out` | 조회할 메트릭 키 |
| `metrics` | 위 키를 쉼표로 구분 | batch 전용. 예: `cpu,memory,disk_read` |
| `range` | `15m`, `1h`, `6h`, `24h`, `7d` | 조회 구간 (단일/batch 기본 `1h`, summary 기본 `7d`) |

> GPU 메트릭(`gpu_util`/`gpu_mem`, DCGM 기반)은 GPU 인스턴스(플레이버명이 `gpu.`로 시작)에서만 유효합니다. 단일 엔드포인트는 비GPU 인스턴스에서 `400`, batch 엔드포인트는 GPU 메트릭을 조용히 제외합니다.

### GET /api/v1/instances/{instance_id}/metrics-batch

**응답 (200 OK)**

```json
{
  "instance_id": "uuid-string",
  "range": "1h",
  "metrics": {
    "cpu": { "series": [{ "ts": 1710000000, "value": 12.3 }], "source": "gnocchi", "unit": "%", "status": "available", "native_status": "available", "error": null },
    "memory": { "series": [], "source": "gnocchi", "unit": "%", "status": "not_collected", "native_status": "not_collected", "error": null }
  }
}
```

**오류**: `422` — `metrics` 비어 있음/알 수 없는 키. 지표별 `status`는 `available`, `partial`, `not_collected`, `not_configured`, `forbidden`, `unavailable`입니다. `source`는 `gnocchi`, `prometheus`, null이며 `native_status`는 fallback 뒤에도 native 판정을 보존합니다. `error`는 안전한 코드뿐이며 upstream 본문을 반환하지 않습니다. 빈 표본은 실측 0이 아닙니다. 정상·오류 응답 모두 `Cache-Control: no-store`입니다.

Native CPU는 ns counter의 인접 차이를 경과 시간과 같은 시점의 vCPU로 정규화합니다. Guest RAM은 `memory.usage / memory`, 상주 메모리는 별도 `MiB`이며 게스트 실사용으로 간주하지 않습니다. Disk/NIC byte·request·packet와 swap counter는 reset/gap을 건너뛴 rate(`B/s`, `request/s`, `packet/s`, `MiB/s`)입니다. `disk_allocation`은 현재 `instance_disk`의 `disk.device.allocation` 합계(`B`)이며 filesystem 사용률과 다릅니다. Archive mean에서 계산한 rate는 추정값입니다. 긴 구간은 광고된 archive tier의 provider-side mean resampling을 사용하고, 부족한 fine tier 대신 최대 세 tier 중 한 tier의 최선 coverage를 보존합니다. 서로 다른 tier를 혼합하지 않습니다.

인스턴스 상세의 성능 모니터링은 디스크 할당량을 선택 구간 내 최신 유효한 관측값 한 개로 표시합니다. 화면에서 B/KiB/MiB/GiB/TiB/PiB로 자동 변환하며 API의 단위와 이력은 그대로 유지합니다.

Resampling이 counter reset/gap이나 vCPU resize를 평균으로 숨기지 않도록 native granularity의 bounded window를 추가 검증하고 영향받은 coarse bucket을 제외합니다. 이 검증이 거절되거나 제한에 걸리면 연속 rate를 만들어내지 않습니다. 알려진 불연속은 다른 malformed/archive 진단과 독립적으로 archive 재시도를 중단하므로 더 거친 tier로 reset을 덮지 않습니다. 정지된 resource의 오래된 기록은 wall-clock 나이만으로 거부하지 않으며, 요청보다 retention이 짧아도 실제 남은 표본은 partial로 보존합니다.

### GET /api/v1/instances/metrics-summary-batch

프로젝트 내 모든 인스턴스의 7일 평균 CPU/메모리와 저사용(underutilized) 여부를 반환합니다. 목록 화면의 배지용입니다.

**응답 (200 OK)**

```json
{
  "range": "7d",
  "monitoring_available": true,
  "instances": { "uuid-string": { "cpu_avg": 8.1, "mem_avg": 15.0, "underutilized": true, "source": "gnocchi", "native_status": "available", "stats": { "cpu": { "min": 1.0, "avg": 8.1, "max": 20.0, "source": "gnocchi", "unit": "%", "status": "available", "native_status": "available", "error": null } } } }
}
```

### GET /api/v1/instances/{instance_id}/metrics-summary

인스턴스의 CPU·메모리·디스크 I/O 통계(min/avg/max)와 저사용 시 리사이즈 권장 플레이버를 반환합니다. 권장은 GPU 인스턴스에서는 산출하지 않으며, Nova resize 제약(디스크 축소 불가)을 반영합니다.

**응답 (200 OK)**

```json
{
  "instance_id": "uuid-string",
  "range": "7d",
  "monitoring_available": true,
  "stats": { "cpu": { "min": 1.0, "avg": 8.1, "max": 20.0 }, "memory": { ... }, "disk_read": { ... }, "disk_write": { ... } },
  "recommendation": {
    "underutilized": true,
    "reason": "cpu_avg<10,mem_avg<20",
    "current_flavor": { "id": "...", "name": "m1.large", "vcpus": 4, "ram": 8192, "disk": 40 },
    "suggested_flavor": { "id": "...", "name": "m1.small", "vcpus": 2, "ram": 2048, "disk": 40 }
  }
}
```

> `monitoring_available`은 읽을 수 있는 모니터링 provider가 있다는 뜻이며 표본 존재를 보장하지 않습니다. 양쪽 provider가 없으면 false이고 미측정 통계는 null입니다. CPU와 guest RAM의 선택된 상태가 모두 `available`이며 평균이 실제로 존재할 때만 저사용 배지·축소 권장을 계산합니다. Partial 통계는 표시하되 축소 근거로 쓰지 않습니다. Native project batch는 실제 연결의 인증 프로젝트와 선택 프로젝트가 같아야 하며 Nova 소유 inventory와 교차합니다. 시스템 계정으로 외국 프로젝트 native 정책을 우회하지 않습니다.


---

## 11. GitHub SSH 사용자 확인

GitHub 공개키 SSH 접근을 선택한 VM 생성 전에 GitHub 사용자 존재와 공개 SSH 키 등록 여부를 확인하고, 사용자별 최근 확인 이력을 유지합니다. 조회는 `https://api.github.com`으로 고정되며 리디렉션을 따르지 않고 10분 캐시를 사용합니다. 키 본문·이름·이메일 등 GitHub 콘텐츠는 저장하지 않고 `github_user_id`/`login`/`verified_at`만 사용자 범위로 보관합니다(최근 20건).

검증된 `github_username`으로 생성한 VM은 동기·SSE·관리자·squashfs consumer 경로 모두 Nova metadata에 `afterglow_ssh_access_mode="github"`, `afterglow_github_login=<canonical login>`을 기록합니다. 키페어·소유자·health·라이브러리 metadata는 기존대로 유지하며 SSH 키 본문이나 개인키는 기록하지 않습니다. `InstanceInfo`를 사용하는 목록·상세·생성 응답은 이를 `ssh_access_mode`와 `github_login`으로 제공합니다(기존 `metadata` 응답도 변경하지 않음). 공통 기본 정보는 두 필드가 모두 있을 때 **GitHub SSH / @login**을 표시하고, 그렇지 않으면 기존 키페어 이름/`-` 표시를 유지합니다. 이전 VM의 누락 metadata를 login으로 추론하지 않으며 cloud-init/user-data를 파싱하지 않습니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/v1/instances/github-users/lookup` | GitHub 사용자 검증 후 이력 기록 (10/분) |
| `GET` | `/api/v1/instances/github-users/history` | 최근 검증된 GitHub 사용자 목록 (최대 20건) |

### POST /api/v1/instances/github-users/lookup

**요청 본문**

```json
{ "username": "octocat" }
```

**응답 (200 OK)**

```json
{
  "id": 583231,
  "login": "octocat",
  "name": "The Octocat",
  "public_email": null,
  "html_url": "https://github.com/octocat",
  "has_public_keys": true,
  "verified_at": "2026-09-20T02:11:04.512334+00:00"
}
```

**오류**
- `404 Not Found` — GitHub 사용자 없음
- `422 Unprocessable Entity` — 사용자 ID 형식 오류, 개인 사용자 아님, 공개 SSH 키 없음
- `429 Too Many Requests` — GitHub API rate limit (`Retry-After`)
- `503 Service Unavailable` — GitHub 조회 실패 또는 이력 저장 실패

### GET /api/v1/instances/github-users/history

**응답 (200 OK)** — `[{ "id": 583231, "login": "octocat", "verified_at": "2026-09-20T02:11:04.512334+00:00" }]`

---

## 12. cloud-init 스니펫 라이브러리

사용자별 cloud-init 실행 이력(최근 20건 자동 기록)과 명명된 재사용 프리셋을 관리합니다. 내용은 애플리케이션 DB에 암호화 저장되며 프로젝트가 아닌 사용자 범위입니다.

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/api/v1/instances/cloud-init/library` | 실행 이력 + 저장된 프리셋 조회 |
| `POST` | `/api/v1/instances/cloud-init/presets` | 프리셋 저장 (같은 이름은 덮어쓰기) |
| `DELETE` | `/api/v1/instances/cloud-init/library/{snippet_id}` | 이력/프리셋 항목 삭제 |

**GET 응답 (200 OK)**

```json
{
  "history": [{ "id": 12, "kind": "history", "name": null, "content": "#cloud-config\n", "created_at": "2026-09-20T02:00:00+00:00" }],
  "presets": [{ "id": 3, "kind": "preset", "name": "bootstrap", "content": "#cloud-config\n", "created_at": "2026-09-19T08:00:00+00:00" }]
}
```

**POST 요청 본문**: `{ "name": "bootstrap", "content": "#cloud-config\npackages: [git]" }` (`name` 1–100자, `content` 1–65536자) → `201 Created`

**오류**
- `404 Not Found` — 삭제 대상 스니펫 없음(다른 사용자 소유 포함)
- `503 Service Unavailable` — DB 미초기화

---

## 13. 사용 일정 (Usage schedule)

일정의 유일한 정본은 **Nova server metadata**입니다. 모든 GPU 플레이버, `vcpus >= 12` **또는** `ram >= 65536` MiB인 플레이버, 관리자가 추가 지정한 플레이버(`afterglow:usage_schedule_required=true`)에 적용됩니다. 추가 지정의 해제/false는 GPU·CPU·RAM 기본 조건을 해제하지 않습니다. 대상 기존 VM은 생성 시각이 아니라 **첫 성공적인 metadata 등록부터 한 calendar month**의 유예를 받습니다. 일부/손상된 일정 metadata는 새 일정으로 덮어쓰지 않습니다.

분류에는 실제 native extra-specs object 또는 `GET flavors/{id}/os-extra_specs`의 명시적 `extra_specs` string-map을 요구합니다. 정상 빈 `{}`는 허용하지만 envelope 누락·null·잘못된 map·redirect는503으로 중단하며, 읽을 수 없는 GPU/관리자 추가 지정을 CPU 비대상으로 낮추지 않습니다.

### 생성 입력과 날짜

일반 동기/SSE 생성과 관리자 SSE 생성의 `usage_schedule: {}`는 `expires_at: null`, `expiry_action: "shelve"`, `delete_volumes: false`, `reason: ""`의 기본값을 뜻합니다. 필수 대상에서 object 자체를 생략하면422입니다. 비대상도 명시적으로 일정을 설정할 수 있습니다. 검증한 일정은 첫 Nova CREATE에 포함됩니다. MCP VM 생성은 승인 내용의 만료 시각이 바뀌지 않도록 **timezone을 포함한 명시적 `expires_at`**가 필요하며 `{}`/null 기본 날짜를 허용하지 않습니다.

독립 관리형 consumer 생성도 같은 필수 조건을 적용합니다. `POST /api/v1/palimpsest/catalog/environments/{profile_id}/consume`과 `POST /api/v1/admin/libraries/consume`는 직접 `usage_schedule` object를, `POST /api/v1/admin/libraries/imports/dockerfile`의 JSON 입력은 기존 nested `consumer.usage_schedule` object를 사용합니다(별도 outer `consume_usage_schedule` 필드가 아님). 필수 대상에서 `{}`를 명시하면 기본 한 calendar month·shelve·디스크 보존이며, import job enqueue 시점이 아니라 실제 consumer allocation/첫 Nova CREATE 준비 시 기본 날짜를 계산하고 명시 날짜도 다시 검증합니다. 대기 중 job의 기존 immutable CREATE request payload에 요청을 보존하는 것은 live schedule SQL 저장이 아니며, 검증한 일정은 첫 Nova CREATE metadata에 포함되고 생성 후 일정 권위는 계속 Nova metadata뿐입니다.

- 날짜는 timezone이 있는 ISO8601(`Z` 또는 offset)이며 UTC로 저장·반환하고 소수 초는 제거합니다. UI는 사용자의 local timezone으로 편집합니다.
- 기본 한 달은30일이 아니라 UTC calendar month이며 해당 일이 없으면 월말로 clamp합니다(예:1월31일 →2월28일/29일). 생성일 기본 날짜는 실제 생성 준비 시 계산되므로 화면의 예상 날짜와 다를 수 있습니다.
- 초기 날짜는 미래여야 하며 기본 한 달보다 늦으면 사유가 필수입니다. 사유는 앞뒤 공백을 제거한 한 줄, 최대255 **UTF-8 bytes**이며 제어 문자를 허용하지 않습니다.
- `expiry_action`은 `shelve` 또는 `delete`입니다. `delete_volumes`는 strict boolean이며 `true`는 `delete`와 함께만 유효합니다.

### 조회·수정·연장

아래 경로는 모두 `Cache-Control: no-store`입니다. GET은 현재 프로젝트 reader가 사용할 수 있고 PUT/POST는 프로젝트 writer 권한과 정확한 native 소유 범위를 다시 확인합니다. 관리자 변형은 [관리자 API](admin.md#인스턴스-사용-일정)에 따릅니다.

| 메서드 | 경로 | 입력·응답 |
|---|---|---|
| `GET` | `/api/v1/instances/usage-schedules` | `{schedules: [...], errors: [...]}`. 현재 프로젝트 목록; schedule에는 선택적 `instance_name`, 오류에는 `instance_id`, `instance_name`, `message` |
| `GET` | `/api/v1/instances/{instance_id}/usage-schedule` | 일정 object 또는 등록된 prefix key가 전혀 없을 때만 `null` |
| `PUT` | `/api/v1/instances/{instance_id}/usage-schedule` | `revision` 필수, 선택적 `expires_at`, `expiry_action`, `delete_volumes`, `reason`; 즉시 적용이면 일정, 승인 필요 시 HTTP 202와 pending 요청 및 변경 전 일정 반환 |
| `POST` | `/api/v1/instances/{instance_id}/usage-schedule/extend` | `expires_at`, 비어 있지 않은 `reason`, `revision`; 즉시 적용이면 일정, 승인 필요 시 HTTP 202와 pending 요청 및 변경 전 일정 반환 |

일정 응답은 `instance_id`, `starts_at`, `expires_at`, `expiry_action`, `delete_volumes`, `reason`, `revision`, `state`, `source`(`created`/`adopted`), 선택적 `last_error`, `extended_at`, `extended_by`를 포함합니다. Revision은32자리 lowercase hex이며 최신 GET 값을 보내야 합니다. PUT의 생략/null 날짜와 생략한 action/디스크 동의는 기존 값을 보존합니다. 활성 일정은 등록 시각 이후의 미래 날짜로 앞당길 수 있습니다. 연장은 기존 종료일로부터 최대 한 UTC calendar month이며 사유가 필수입니다. 사유는 관리자가 확인하며 타당하지 않으면 별도로 확인할 수 있습니다. 기본은 자동 승인이고 도메인 관리자가 수동 검토를 켤 수 있습니다. 승인 대기는 실제 종료일을 바꾸거나 만료 실행을 중단하지 않습니다. `blocked`/`complete`는 미래로 연장해야 다시 `active`가 되며 연장 자체는 start/unshelve를 수행하지 않습니다. 진행 중/`unknown` 일정은 수정할 수 없습니다.

`409`는 stale revision·진행 중/불명 상태·coordination 불가·손상 metadata, `422`는 입력/날짜/사유 위반입니다. Native 조회 실패는 빈 목록이나 `null`로 바꾸지 않으며, 목록의 `errors`도 확인해야 합니다. `502` 쓰기 결과는 적용 여부가 불명일 수 있어 새 조회와 필요 시 운영자 조정 없이 자동 재전송하지 않습니다.

도메인 정책은 `GET`/`PUT /api/v1/instances/usage-extension-policy`, 요청 목록은 `GET /api/v1/instances/usage-extension-requests`, 결정은 `POST /api/v1/instances/usage-extension-requests/{id}/review`입니다. 정책 변경은 해당 도메인의 현재 manager, 검토는 해당 도메인 manager 또는 해당 프로젝트의 현재 admin/owner 권한을 검증합니다. 목록은 `limit`/`cursor`와 `next_cursor`를 사용합니다. 정책·요청 revision과 현재 native 일정을 다시 확인하며, `applying`/`uncertain` 결과는 성공으로 간주하거나 자동 재전송하지 않습니다. SQL 정책·요청 저장소 장애는 자동 승인으로 대체하지 않습니다. 승인 시 대상 인스턴스가 이미 삭제되었으면(Nova 404) 요청을 종료 상태 `instance_deleted`로 닫고 `410`을 반환합니다(거절은 그대로 가능). Afterglow에서 인스턴스를 삭제하면 해당 인스턴스의 `pending`/`deferred` 요청도 `instance_deleted`로 닫힙니다. `503`은 실제 SQL 저장소 장애에만 쓰입니다.

### 만료되지 않는 상주 인스턴스

Afterglow가 만든 상주 인스턴스의 일정은 `expires_at: null`, `expiry_action: "warn"`, `source: "gpu-reservation"`입니다. 만료 처리, 경고, 메일의 대상이 아닙니다. 연장 요청은 `409`이며, 만료일을 함께 정하지 않고 `expiry_action`만 바꾸면 `422`입니다. 관리자는 `PUT /api/v1/admin/instances/{instance_id}/usage-schedule`에 `expires_at`을 보내 만료일을 정할 수 있고, Afterglow는 이 날짜를 바꾸지 않습니다.

1.58.10까지 자동으로 들어간 한 달 만료일은 상주 등록 정보와 서버 ID·프로젝트가 모두 일치하는 인스턴스에서 한 번만 제거합니다. 연결한 기존 인스턴스는 사용자의 인스턴스이므로 일반 규칙을 따릅니다.

### 만료 동작과 데이터 경계

Scheduler는 운영자가 명시적으로 활성화한 환경에서 약60초 간격으로 native census를 수행하며 재시작 후에도 metadata에서 연체 일정을 발견합니다. 기본은 비활성이고 metadata API/UI 자체는 사용할 수 있습니다. 정각 실행 SLA는 아니며 서비스·coordination·native 장애가 있으면 늦어질 수 있습니다. 기본 만료 동작은 shelve 후 `SHELVED`를 확인하고 offload하여 `SHELVED_OFFLOADED`를 확인하는 순서입니다. 단순 shelve/stop만으로 compute 자원이 반환되었다고 간주하지 않습니다. 선택한 삭제는 실행 중이면 먼저 stop하고 정지 상태·소유권·attachment를 확인한 뒤 일반 Nova DELETE를 한 번 제출합니다. Force 삭제나 불명 요청의 자동 replay는 하지 않습니다.

Nova가 사용 기간 메타데이터 POST를 VM 상태 충돌(`409 vm_state`)로 명시적으로 거부하면 스케줄러는 이를 결과 불명인 502와 구분한다. Redis의 cloud/project/server·관측 상태·revision별 24시간 backoff는 재시도와 로그만 제한한다. 상태·revision 변경 시 다시 평가하며 scoped 404 처리가 우선한다. `SHELVED_OFFLOADED`는 보관 완료의 증거지만 삭제 완료의 증거는 아니다. 삭제에 필요한 marker를 기록할 수 없으면 경고와 함께 보류한다. 이를 위해 VM을 복원하거나 기존 볼륨 보호 확인·재전송 방지 marker를 우회하지 않는다.

예약 삭제의 기본은 **root와 모든 data Cinder 볼륨 보존**입니다. 기존 attachment가 `delete_on_termination=true`여도 Nova microversion2.85로 `false` 변경과 readback을 확인한 뒤 삭제합니다. 별도 `delete_volumes=true` 동의는 검증한 현재 연결 볼륨에만 적용하며 multiattach·타 프로젝트·알 수 없는 attachment는 안전하게 차단합니다. 이 동의는 백업·스냅샷·Manila share·공개 원본 이미지/스냅샷·보호된 source/clone artifact를 지우는 권한이 아닙니다. 단, **소비자 소유로 따로 복제한 단독 연결 lower clone 볼륨은 연결 디스크 삭제 동의의 대상**이 될 수 있으며 clone이라는 이유만으로 보존되지는 않습니다. Detached managed disk는 임의 정리하지 않습니다. VM 삭제 시 local ephemeral disk는 보존되지 않습니다.

관리형 Palimpsest/Union 자원의 정확한 소유권 receipt를 사용해 health credential·전용 접근 규칙·port/Floating IP를 정리하고, 보존 디스크는 기존 resource ledger에 retained tombstone으로 남겨 다른 reclaimer의 삭제를 막습니다. 보존 lower/upper disk가 남으면 immutable source artifact 참조도 유지하고, kept managed disk가 모두 native 부재로 확인되기 전에는 VM 삭제만으로 source 참조를 해제하지 않습니다. 이것은 SQL 일정이나 새 schedule schema가 아닙니다. Legacy name-only CephX receipt·정확한 server binding 없는 health alias 등은 이름으로 추정하지 않고 stop 전 실제 오류로 차단합니다. Metadata-only 전용 grant/health는 quiescent `delete_requested` 확인 후 DELETE 전에 회수하고, 기존 ledger의 grant/port/Floating IP 정리는 native server404 뒤에 조정합니다. Native403/409·응답 유실·`*_requested`/`unknown`은 성공도 안전한 재시도 허가도 아니므로 native 상태와 resource receipt를 운영자가 대조해야 합니다.

Native metadata key는 prefix `afterglow_usage_` 아래 `version`(`1`), `starts_at`, `expires_at`, `action`, `delete_volumes`(`true`/`false`), `reason`, `revision`, `state`, `source` 및 선택적 `last_error`, `extended_at`, `extended_by`입니다. State는 `active`, `blocked`, `shelve_requested`, `offload_requested`, `stop_requested`, `volume_flags_requested`, `volumes_ready`, `delete_requested`, `complete`, `unknown`입니다. 다른 metadata는 보존합니다. Native metadata를 직접 수정할 권한이 있는 사용자의 CLI 우회까지 막는 Nova 정책은 아니며, 운영상 coordination 제약은 [배포 가이드](../deployment.md#인스턴스-사용-일정-운영-source-only)를 참조하세요.

---

## 14. Waygate 게이트웨이 VM 잠금

Waygate는 요청 프로젝트 안에 VPN 게이트웨이 VM을 만들고 자체 trust token으로 제어합니다. Afterglow 프로젝트 API에서 이 VM을 삭제·재구성·분리하면 VPN이 조용히 끊기므로 다음 metadata marker를 **모두** 가진 서버는 Waygate 관리 게이트웨이로 판정하고 변경을 거부합니다.

- `waygate_type`이 `gateway`
- `waygate_server_id`가 비어 있지 않은 문자열
- `afterglow_managed`가 true(boolean `true` 또는 대소문자 무시 문자열 `true`/`1`/`yes`)

`afterglow_managed`만 있는 VM(예: builder)은 잠그지 않습니다. `InstanceInfo` 응답(목록·상세)은 같은 판정을 계산 필드 `waygate_managed`로 제공합니다. 거부 응답은 다음과 같습니다.

```json
{"detail":{"code":"waygate_managed_resource","message":"This resource is managed by Waygate; change it through Waygate"}}
```

| 메서드 | 게이트웨이 VM에서 `409`로 거부하는 경로 |
|---|---|
| `DELETE` | `/api/v1/instances/{instance_id}` |
| `PUT` | `/api/v1/instances/{instance_id}/name` |
| `POST` | `/api/v1/instances/{instance_id}/resize`, `/shelve` |
| `POST`·`DELETE` | `/api/v1/instances/{instance_id}/interfaces`, `/interfaces/{port_id}` |
| `POST` | `/api/v1/instances/{instance_id}/ports/{port_id}/security-groups` |
| `POST`·`DELETE` | `/api/v1/instances/{instance_id}/floating-ip` |
| `POST`·`DELETE`·`PATCH` | `/api/v1/instances/{instance_id}/volumes`, `/volumes/{volume_id}` |
| `POST`·`DELETE` | `/api/v1/instances/{instance_id}/storage-attachments`, `/storage-attachments/{file_storage_id}` |
| `PUT` | `/api/v1/instances/{instance_id}/usage-schedule`(일정은 만료 시 VM을 stop/삭제할 수 있음) |

포트 보안그룹 교체는 다른 인스턴스 경로로 게이트웨이에 바인딩된 포트를 지정하거나, Waygate 보안그룹(`afterglow-waygate-*`)이 붙은 unbound 포트에서 그 그룹을 제거하는 요청도 거부합니다. 일괄 `delete`는 위 [bulk-action](#post-apiv1instancesbulk-action)처럼 항목별 `code`로 보고합니다. Floating IP의 연결·해제·삭제는 [네트워크 API](networks.md#4-floating-ip), Waygate 보안그룹은 [보안 그룹 API](security-groups.md#waygate-보안그룹-잠금)의 같은 409를 사용합니다.

게이트웨이에서도 start/stop/reboot/unshelve, `confirm-resize`/`revert-resize`, console·log, `admin-password`(precheck 포함), `usage-schedule/extend`와 모든 조회는 허용합니다. 인터페이스·포트 보안그룹·Floating IP 경로는 변경 전에 서버·포트를 다시 읽으며, 판정에 필요한 조회가 부재면404, 확인할 수 없으면503으로 거부하고 native 변경을 보내지 않습니다.

잠금은 프로젝트 REST·MCP 표면에만 적용합니다. 시스템 관리자 `/api/v1/admin/*` 경로는 운영 복구를 위해 잠그지 않습니다. 단, 관리자 사용 일정 수정 `PUT /api/v1/admin/instances/{instance_id}/usage-schedule`은 같은 변경 경로를 공유하므로 게이트웨이에서 409이며 관리자 연장은 허용됩니다. Afterglow 밖에서 native OpenStack API를 직접 호출하는 변경은 이 잠금의 범위가 아닙니다. MCP 도구의 거부는 [인증 API의 MCP 관리 도구](auth.md#mcp-네트워크인터페이스데이터-볼륨-관리)를 참조하세요.

## 고성능 컴퓨팅은 예약으로 생성

GPU가 없는 고성능 크기([판정 필드](flavors.md#고성능-컴퓨팅-판정-필드))로 일반 생성(sync·SSE), 크기 조정, 관리자 생성·크기 조정, 레이어 소비 VM 생성을 요청하면 생성 전에 `409`를 반환합니다. `detail`은 `{code: "high_performance_reservation_required", message, high_performance: {min_vcpus, over_ram_gib, enforced, max_hours}}`입니다. MCP의 서버 생성·크기 조정·Heat 스택 도구도 거부하며, 서버 크기를 읽을 수 없는 Heat 템플릿도 거부합니다. 예약·상주 인스턴스와 서비스가 스스로 만드는 서버(k3s, 데이터베이스, 빌드)는 대상이 아닙니다.

요청 필드 `high_performance_reason`(5–500자)은 시스템 관리자만 보낼 수 있습니다(그 밖에는 `403 high_performance_exception_admin_only`). 활동 기록(`instance.high_performance_exception`)에 저장한 뒤에 진행하며, 저장할 수 없으면 `high_performance_exception_not_recorded`로 거부합니다. MCP에는 이 예외가 없습니다.

`GET /api/v1/gpu-reservations/high-performance?vcpus=&ram_mb=`는 `{min_vcpus, over_ram_gib, enforced, max_hours, mode, can_manage}`를 반환하고, 크기를 함께 주면 `qualifies`를 더합니다.

예약 API 경로는 이름이 바뀐 뒤에도 `/api/v1/gpu-reservations` 그대로입니다. GPU가 없는 예약은 `gpu_count`가 0이고 `compute: {vcpus, ram_mb}`에 크기가 있습니다. GPU도 고성능 기준도 아닌 플레이버는 `422 gpu_reservation_requires_one_approved_gpu_profile`, 남은 용량보다 큰 크기는 `409 gpu_reservation_capacity_exceeded`, 시간대가 찬 경우는 `409 gpu_reservation_domain_window_full` 또는 `gpu_reservation_project_window_full`입니다.

## 15. 고성능 컴퓨팅 예약 접속 정보

#### 내 예약 알림

`GET /api/v1/gpu-reservations/mine`은 로그인한 호출자 본인의 예약만 반환합니다. 현재 선택한 프로젝트·도메인 밖의 본인 예약도 포함하며, 사용자 ID나 기간을 지정하는 요청 매개변수는 없습니다. 응답은 `Cache-Control: no-store`입니다.

서버 시각 기준으로 `starts_at <= 현재 + 1시간` 및 `ends_at > 현재`이고 예약이 유지되는 항목만 조회합니다. 종료 중·완료·실패·취소는 반환하지 않습니다. `items`는 시작 시각과 예약 ID 오름차순으로 최대 16건입니다. 빈 목록은 `{"items": []}`입니다.

| 필드 | 의미 |
| --- | --- |
| `reservation_id` | 예약 ID |
| `starts_at`, `ends_at` | UTC ISO 8601 시작·종료 시각 |
| `gpu_profile`, `gpu_count` | 예약 GPU 프로필 및 개수(비GPU는 0) |
| `compute` | 기록된 `{vcpus, ram_mb}` 또는 `null` |
| `ssh_command` | 시작된 활성 예약에 접속 계정과 주소가 모두 있으면 SSH 명령, 그 밖에는 `null` |
| `vpn_required` | 접속에 예약 VPN이 필요한지 여부 |

SSH 키나 인스턴스 요청 원문은 반환하지 않습니다. 기존 도메인 일정과 프로젝트 범위 단건 상세 API의 동작은 바뀌지 않습니다.

`GET /api/v1/gpu-reservations`의 각 예약에서 `access`는 접속 주소가 있는 예약의 요청자 본인에게만 제공됩니다. 취소되거나 실패한 예약, 다른 사용자의 예약, 접속 주소가 아직 없는 예약은 `access: null`을 반환합니다. 상주 예약은 접속이 열리기 전까지 주소만 주고 `user`와 `command`는 `null`입니다. 서버에 같은 이름의 다른 계정이 있으면 접속을 열 때 [접미사 이름](../external-servers.md#예약-계정-이름)으로 바뀔 수 있기 때문입니다. 같은 이유로 `booked_by`와 관리 화면의 예약 목록은 접속이 열린 뒤 바뀔 수 있습니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `user` | string \| null | SSH 로그인 계정. 로그인 이름과 다를 수 있습니다. 상주 예약은 접속이 열리기 전까지 `null` |
| `host` | string | SSH 접속 대상: floating IP 또는 외부 네트워크에서 직접 연결 가능한 고정 IP |
| `internal_ip` | string \| null | 인스턴스 NIC의 고정 IPv4. 조회할 수 없거나 아직 기록되지 않은 경우 `null` |
| `command` | string \| null | `host`로 접속하는 SSH 명령. `internal_ip`는 이 명령에 사용하지 않습니다. |

### 상주 예약의 SSH 키와 GitHub 계정

`POST /api/v1/gpu-reservations/resident`와 `PUT /api/v1/gpu-reservations/resident/{reservation_id}`는 다음 중 정확히 하나를 받습니다.

| 필드 | 설명 |
|---|---|
| `key_id` | **내 SSH 키**에 등록한 공개 키 |
| `key_name` | OpenStack 키페어 이름 |
| `ssh_public_key` | 공개 키 한 줄 |
| `github_username` | GitHub 개인 계정. 지원되는 공개 키가 모두 접속할 수 있습니다. |

GitHub 계정의 키는 예약을 저장할 때 확인하고, 접속이 시작될 때 한 번 더 읽습니다. 그 뒤에 GitHub에서 바꾼 키는 진행 중인 예약에 반영되지 않습니다. 더 이상 쓰면 안 되는 키가 있으면 예약을 끝내세요. 같은 계정으로 예약을 수정할 때 GitHub에 연결할 수 없으면 이미 확인한 키를 유지합니다.

상주 예약 응답의 `ssh_access`는 예약한 본인에게만 제공되며 다른 사용자에게는 `null`입니다. 키 본문은 포함하지 않습니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `method` | string | `key` 또는 `github` |
| `keys` | array | `{key_type, fingerprint}` 목록 |
| `github_login` | string | GitHub 계정 이름 (`github`만) |
| `skipped` | array | 지원하지 않아 제외한 키 형식 (`github`만) |
| `source` | string | `booking`(예약할 때 확인), `start`(시작할 때 확인), `fallback`(시작할 때 GitHub에 연결할 수 없어 예약할 때의 키 사용) (`github`만) |

확인한 GitHub 계정은 VM 생성 화면과 같은 목록(사용자별 최근 20개)에 저장됩니다.

| 메서드 | 경로 | 입력·응답 |
|---|---|---|
| `GET` | `/api/v1/gpu-reservations/github-accounts` | `{accounts: [{id, login, verified_at}]}` |
| `POST` | `/api/v1/gpu-reservations/github-accounts` | `{username}` → `{id, login, keys: [{key_type, fingerprint, comment}], skipped, saved}`. 분당 10회. `saved=false`이면 키는 확인했지만 목록에 저장하지 못했습니다. |
| `DELETE` | `/api/v1/gpu-reservations/github-accounts/{id}` | `204`. 이미 만든 예약에는 영향이 없습니다. |

| 코드 (`gpu_ssh_key_github_` 접두사) | 상태 | 의미 |
|---|---|---|
| `rate_limited` | 429 | GitHub 요청 한도. 가능하면 `Retry-After`를 함께 보냅니다. |
| `unavailable` | 503 | GitHub에 연결할 수 없거나 응답이 올바르지 않음 |
| `not_found` | 422 | 이 이름의 개인 계정이 없거나 이름이 바뀜 |
| `no_keys` | 422 | 공개 SSH 키가 없음 |
| `unsupported` | 422 | 지원하는 형식의 키가 없음 |
| `too_many` | 422 | 공개 키가 30개를 넘음 |
| `account_changed` | 예약 상태 | 같은 이름이 예약할 때와 다른 계정의 것이 됨 |

시작할 때 계정이나 키를 확인할 수 없으면 접속을 열지 않습니다. 예약의 `last_error_code`에 위 코드가 표시되고 5분마다 다시 확인합니다. 단, `rate_limited`와 `unavailable`이면 예약할 때 확인한 키로 접속을 엽니다.

### 사용 중인 예약 연장

`GET /api/v1/gpu-reservations/{reservation_id}/extension`은 연장할 수 있는 범위를, 같은 경로의 `POST`는 연장을 처리합니다. 상주 예약과 필요할 때 만드는 예약 모두에 쓰며, 프로젝트 쓰기 권한이 있는 **예약한 본인**만 사용할 수 있습니다. 다른 사람의 예약은 매니저에게도 `404 gpu_reservation_not_found`입니다. 시작 전 예약은 `PUT`으로 수정하세요.

| 필드(GET) | 의미 |
|---|---|
| `starts_at`, `ends_at` | 현재 예약 시간 |
| `latest_ends_at` | 연장할 수 있는 가장 늦은 종료 시각 |
| `limit` | 그 시각을 정하는 조건: `max_length`, `next_booking`, `own_booking`, `domain_capacity`, `project_capacity`. 다음 예약자의 정보는 포함하지 않습니다. |
| `max_hours` | 예약 하나의 최대 길이(시간) |
| `extendable`, `blocked_code` | 지금 연장할 수 있는지와 불가능한 이유 |
| `extension` | 아래의 적용 상태. 연장한 적이 없으면 `null` |

`POST` 본문은 `{"ends_at": "2026-01-01T18:00:00Z"}`입니다. 늘릴 시간이 아니라 새 종료 시각을 보내므로, 응답을 받지 못해 같은 요청을 다시 보내도 한 번만 연장됩니다. 응답은 예약 객체이며 `extension`이 함께 옵니다.

| `extension` 필드 | 의미 |
|---|---|
| `state` | `pending`: 새 종료 시각은 저장되었고 예약은 이전 시각에 끝나지 않지만, 아직 인스턴스에 적용되지 않았습니다. `applied`: 모두 적용되었습니다. |
| `access_until` | 새로 로그인할 수 있다고 확인된 시각. 상주 예약에서 `pending`이면 이 시각 뒤의 새 로그인은 적용될 때까지 실패합니다. 이미 열린 세션과 프로그램은 계속됩니다. 필요할 때 만드는 예약의 키에는 만료가 없으므로, 이 값은 인스턴스 사용 일정에 적힌 시각입니다. |
| `error_code` | 마지막 적용 시도가 실패한 이유. 워커가 5~15초 간격으로 계속 다시 시도합니다. |

| 거부 | 이유 |
|---|---|
| `409 gpu_resident_window_taken` | 추가할 시간에 같은 GPU를 쓰는 다른 예약이 있음 |
| `409 gpu_resident_user_window_taken` | 같은 인스턴스에 본인의 다른 예약이 있음 |
| `409 gpu_reservation_domain_window_full`, `409 gpu_reservation_project_window_full` | 추가할 시간에 도메인 또는 프로젝트의 GPU 한도가 참 |
| `422 gpu_reservation_extension_too_long` | 처음 시작 시각부터 48시간을 넘음 |
| `409 gpu_reservation_extension_not_later` | 현재 종료 시각보다 이름 |
| `409 gpu_reservation_extension_ended` | 이미 끝남. 이전 종료 시각의 약 3초 전부터 거부합니다. |
| `409 gpu_reservation_not_active` | 아직 사용 중이 아님 |
| `409 gpu_resident_resize_in_progress`, `409 gpu_reservation_pool_inactive` | 인스턴스 크기 변경 중이거나 관리자가 예약을 중지함 |

### 상주 인스턴스의 GPU 선택과 타임라인

`POST /api/v1/gpu-reservations/resident`와 `PUT /api/v1/gpu-reservations/resident/{reservation_id}`는 선택적으로 `gpu_indices`(예: `[0, 2]`)를 받습니다. 인덱스는 `0`부터 `gpu_count - 1`까지의 정수이며, 비어 있거나 범위를 벗어나면 `422 gpu_resident_gpu_indices_invalid`입니다. 서버는 중복을 제거하고 정렬합니다. 선택을 생략하거나 `null`을 보내면 모든 GPU를 예약합니다. SQL 124의 nullable JSON 열은 기존 예약을 바꾸지 않으며 `NULL`은 전체 GPU를 뜻합니다. 예약 응답과 목록에 `gpu_indices`가 추가되고 `gpu_count`는 인스턴스의 총 장수로 유지됩니다.

예약 시간은 `[시작, 종료)`입니다. 같은 VM에서 시간이 겹쳐도 서로 다른 사용자의 GPU 집합이 겹치지 않으면 예약할 수 있습니다. GPU가 겹치면 `409 gpu_resident_window_taken`, 같은 사용자나 같은 게스트 계정의 예약이 겹치면 `409 gpu_resident_user_window_taken`입니다. 같은 시간에 GPU 여러 장이 필요하면 한 예약에 선택하세요. 같은 예약 ID의 재시도는 GPU 집합까지 같아야 멱등입니다.

`GET /api/v1/gpu-reservations/resident-metrics`의 `lanes[].metrics`에는 기존 CPU·RAM과 GPU 사용률·VRAM 집계가 유지됩니다. 다중 GPU 인스턴스의 `lanes[].gpu_metrics`는 DCGM `gpu` 라벨(문자열 인덱스)을 키로 하며 각 값에 `gpu_util`, `gpu_mem`이 있습니다. 두 항목 모두 `series: [{ts, value}]`, `unit: "%"`, `status` 형식입니다. 수집되지 않은 장치/항목은 `status: "unavailable"`, `series: []`이며 0으로 채우지 않습니다. 단일 GPU의 `gpu_metrics`는 빈 객체입니다.

GPU 일부만 예약하면 예약 계정에만 적용되는 root 소유 OpenSSH `Match User`/`SetEnv` 조각으로 `CUDA_VISIBLE_DEVICES`, `NVIDIA_VISIBLE_DEVICES`, `CUDA_DEVICE_ORDER=PCI_BUS_ID`를 설정합니다. 두 `VISIBLE_DEVICES` 값은 서버의 GPU 번호가 아니라 **GPU UUID**(`GPU-…`)입니다. 게스트에서 root가 `nvidia-smi --query-gpu=index,uuid,mig.mode.current`를 읽어 예약한 번호를 UUID로 바꿉니다. 장치 제한이 켜지면 보이는 GPU에 CUDA가 0부터 번호를 다시 매기므로, 번호를 넣으면 다른 GPU를 고르거나 하나도 찾지 못합니다(예: 3·4번을 예약했는데 `CUDA_VISIBLE_DEVICES=3,4`이면 `torch.cuda.is_available()`이 `False`). UUID는 제한 여부와 관계없이 같은 GPU를 가리킵니다. 대화형 SSH와 명령 실행 SSH 모두 새 세션에서 적용되며, 예약자는 아무것도 직접 설정할 필요가 없습니다. 게스트의 요구 사항과 예약이 끝날 때의 동작은 [예약 계정의 접속과 종료](#예약-계정의-접속과-종료)를 참조하세요. **이 환경변수 자체는 권고용이며 장치 접근을 막지 않습니다.** `NVIDIA_VISIBLE_DEVICES`를 무시하는 도구도 있습니다.

- **기존 예약:** 이전 릴리스가 번호로 적은 설정은 다음 인스턴스 점검에서 낡은 것으로 판정해 자동으로 다시 부여합니다. 실행 중인 세션과 프로그램은 끊지 않습니다.
- **이미 열린 세션:** 환경변수는 세션이 시작될 때 정해집니다. 변경 전에 연 SSH 세션, `tmux`/`screen` 서버, IDE 원격 서버(VS Code, JetBrains 등)와 그 안에서 시작한 프로그램·커널은 이전 값을 유지하므로 종료한 뒤 다시 접속해 시작해야 합니다. `tmux`는 서버를 끝내야(`tmux kill-server`) 하며 창을 새로 여는 것만으로는 바뀌지 않습니다.
- **Blackwell GPU**(RTX 50 시리즈, RTX PRO Blackwell, B200 등): PyTorch는 **CUDA 12.8 이상으로 빌드한 배포판**(2.7부터 `cu128` 제공)이 필요합니다. `cu126` 이하 빌드는 GPU 선택이 올바라도 이 GPU에서 연산하지 못합니다([PyTorch 2.7 릴리스](https://pytorch.org/blog/pytorch-2-7/)).
- **UUID를 정할 수 없을 때:** 번호를 대신 쓰지 않고 그 예약만 실패로 둡니다. 새 예약은 `waiting_capacity`에 머물며 접속을 열지 않고, 진행 중인 예약은 `active`와 기존 접속을 유지합니다. `last_error_code`는 `gpu_resident_gpu_uuid_unavailable`(`nvidia-smi` 실패 또는 예약한 GPU의 값이 없거나 형식이 다름) 또는 `gpu_resident_gpu_mig_unsupported`(예약한 GPU가 MIG 모드)입니다. 다른 예약과 인스턴스 상태에는 영향이 없고, 원인이 해결되면 다음 점검에서 자동으로 적용·해제합니다. 진행 중인 예약에 남은 이전 설정(번호)은 장치 제한과 함께면 동작하지 않을 수 있습니다. 모든 GPU를 예약하면 환경변수를 쓰지 않으므로 이 조건과 무관합니다.

예약 번호(`gpu_indices`)는 DCGM exporter의 물리 GPU 번호와 게스트 `nvidia-smi` 번호(PCI 버스 순서)가 같다는 가정에 의존합니다. MIG·장치 필터링·하드웨어 변경 등으로 달라질 수 있으므로, 공유 등록 전에 관리자 계정에서 `nvidia-smi --query-gpu=index,pci.bus_id,uuid --format=csv`로 번호와 PCI 순서를 확인하고 DCGM의 `gpu`→GPU UUID와 비교하세요. 일치하지 않는 VM에는 이 매핑을 신뢰하지 마세요.

### 상주 인스턴스의 예약 GPU 장치 제한

`PUT /api/v1/gpu-reservations/resident-instances/{resident_id}/gpu-device-limit`는 같은 도메인의 매니저만 호출할 수 있습니다. 기존·신규 인스턴스 모두 기본값은 `false`이며, 저장된 값이 없거나 JSON 불리언 `true`가 아니면 꺼짐으로 처리합니다.

| 동작 | 요청 JSON |
| --- | --- |
| 활성 예약이 없을 때 켜기 | `{"enabled": true}` |
| 활성 예약이 있거나 SSH 접근을 부여 중인 예약이 있을 때 켜기 | `{"enabled": true, "confirm_active_bookings": true}` |
| 끄기 | `{"enabled": false}` |

`enabled`와 `confirm_active_bookings`는 JSON 불리언만 받습니다(다른 타입은 `422`). 확인이 필요한 OFF→ON 요청에서 확인이 생략되거나 `false`이면 `409` (`gpu_resident_gpu_limit_confirmation_required`)를 반환하고 설정은 유지됩니다. 이미 켜진 인스턴스에 같은 값을 다시 보내거나 설정을 끌 때는 확인이 필요 없습니다. 성공 응답과 예약 설정의 인스턴스 항목에는 `gpu_device_limit_enabled`가 포함됩니다. 이 값은 원하는 설정을 나타내며 실제 적용은 워커 점검에서 확인합니다.

제한을 적용한 적 없는 인스턴스의 활성 예약에는 업그레이드만으로 장치 정책을 쓰거나 실행 중인 프로그램, crontab, at 작업, linger를 건드리지 않습니다. 적용 후 끄면 다음 점검에서 실행 중인 프로그램을 종료하지 않고 장치 정책과 작업 등록 차단을 해제합니다. 앞서 삭제된 작업은 복원되지 않습니다.

`PUT /api/v1/gpu-reservations/resident-instances/{resident_id}/resource-limits`는 예약별 CPU·메모리·프로세스 상한을 정합니다. 도메인 매니저만 호출할 수 있고 기본값은 꺼짐입니다. 요청은 `{"enabled": true, "cpu_percent": 100, "memory_percent": 90, "tasks_per_gpu": 8192}`이며, 비율은 `0`(제한 없음) 또는 10~100, `tasks_per_gpu`는 `0` 또는 512~99999입니다. 활성 예약이 있을 때 켜거나 값을 바꾸려면 `confirm_active_bookings: true`가 필요합니다(없으면 `409` `gpu_resident_resource_limit_confirmation_required`). 활성 예약의 소유자에게는 `resource_limit`(`state`, `reason`, `ways`, `cpu_percent`(100이 CPU 1개), `memory_mib`, `tasks`, `observed_at`)이 반환됩니다. 서버 설정 응답에는 `resource_limits`와 `resource_limit_status`가 있습니다. [동작과 한계](../resident-resource-limits.md)

활성 예약의 소유자에게는 `gpu_device_limit`이 반환됩니다. `state`는 `enforced`, `not_enforced`, `unknown`이며, `reason`은 안정적인 원인 코드 또는 `null`, `ways`는 탐지된 우회 경로 코드 배열(`sudo`, `docker` 등), `observed_at`은 UTC 시각 또는 `null`입니다. 5분이 지난 관측이나 설정 변경 전의 관측은 `unknown`입니다. 환경변수는 장치 제한을 적용할 수 없는 게스트나 매니저가 끈 인스턴스에서도 유지됩니다.

게스트가 systemd·cgroup v2·물리 NVIDIA 장치 매핑을 지원하는 경우 예약 계정의 `user-UID.slice`만 제한합니다. GPU minor는 `/proc/driver/nvidia/gpus`에서 찾으며 DRM·modeset·nvidia-caps는 허용하지 않습니다. 사용자 cron·at을 차단하며 계정 밖에서 실행을 위임할 수 있는 시스템 서비스나 특권 계정은 신뢰 경계 밖입니다. cgroup 필터는 장치를 여는 동작을 막지만, 다른 프로세스가 이미 연 장치 파일 디스크립터를 전달하는 경우나 GPU 대리 서비스까지 격리하는 것은 아닙니다. 기존의 열린 장치 파일을 회수하기 위해, 최초 적용과 장치 재매핑에서 제한이 적용·검증된 뒤에만 해당 예약 계정의 작업을 종료합니다(crontab·at·linger 삭제 포함, 켤 때 활성 상태인 예약도 포함). 적용에 실패하면 아무것도 종료하지 않습니다.

### 예약 계정의 접속과 종료

상주 인스턴스의 예약 계정에는 예약에 지정한 키만 작동합니다. 키는 root만 바꿀 수 있는 `/etc/ssh/afterglow-resident-keys/<계정>`에 만료 시각과 함께 기록되고, `/etc/ssh/sshd_config.d/00-afterglow-resident-<계정>.conf`가 이 파일만 읽게 합니다. 사용자가 홈에 추가한 `authorized_keys`·`authorized_keys2`와 비밀번호, keyboard-interactive, 호스트 기반, GSSAPI, 인증서 로그인은 이 계정에서 작동하지 않습니다. 관리 계정, `ubuntu`, `root`와 매니저가 직접 만든 계정의 설정은 바꾸지 않습니다.

예약이 끝나면 워커가 다음 순서로 처리하며, 중간에 실패하거나 재시작되면 처음부터 다시 시도합니다.

1. 계정을 만료시키고 키 파일을 지워 새 로그인을 막습니다.
2. 그 계정의 UID로 실행 중인 프로세스에 `SIGTERM`을 보내고 최대 5초 뒤 `SIGKILL`로 끝냅니다. SSH 세션·포트 전달, 백그라운드 프로세스, 사용자 systemd 유닛, 사용자 네임스페이스의 하위 UID 프로세스가 포함됩니다. linger 설정과 cron·at 작업은 삭제합니다.
3. 예약을 회수 완료로 기록합니다. 홈과 볼륨의 파일은 유지합니다.

빌린 볼륨은 이 회수가 끝난 뒤 마운트를 해제합니다. 회수가 끝나지 않으면 예약 종료 2분 뒤부터 해제를 시도합니다. 어느 경우에도 강제로 해제하지 않으며, 다른 사용자가 쓰고 있으면 마운트를 유지한 채 다시 시도합니다. 본인의 데이터 볼륨은 예약이 끝나도 마운트된 채로 남습니다.

연결형 VM의 게스트에는 systemd와 OpenSSH가 필요하며(Ubuntu 22.04의 8.9와 24.04의 9.6에서 확인), `/etc/ssh/sshd_config`가 `Match` 블록보다 먼저 `/etc/ssh/sshd_config.d/*.conf`를 `Include`해야 합니다. `00-afterglow-resident-`보다 이름이 앞서는 조각에 `Match`나 `Include`가 있어도 안 됩니다. Ubuntu 22.04와 24.04의 기본 설정은 이 조건을 만족합니다. 설정은 `sshd -t`와 `sshd -T`로 확인한 뒤 적용하고, 실패하면 이전 파일로 되돌립니다.

| 코드 | 의미 |
|---|---|
| `gpu_resident_ssh_config_unsupported` | sshd 설정 구조가 위 조건을 만족하지 않아 새 예약의 접속을 열지 않습니다. 인스턴스는 `starting`으로 표시됩니다. |
| `gpu_resident_ssh_config_invalid` | sshd 설정이 잘못되었거나 적용을 확인하지 못해 이전 설정을 유지했습니다. 끝난 예약의 계정은 이 경우에도 만료되고 프로세스가 종료됩니다. |
| `gpu_resident_processes_remain` | 계정은 닫혔지만 끝나지 않는 프로세스가 있어 다시 시도합니다. 인스턴스 상태는 바꾸지 않습니다. |
| `gpu_resident_gpu_uuid_unavailable` | 예약한 GPU의 UUID를 읽지 못해 GPU 선택을 적용하지 않았습니다. 그 예약에만 해당합니다. |
| `gpu_resident_gpu_mig_unsupported` | 예약한 GPU가 MIG 모드라서 GPU 선택을 적용하지 않았습니다. 그 예약에만 해당합니다. |

이전 릴리스에서 만든 계정은 상주 인스턴스 점검에서 자동으로 바뀝니다. 진행 중인 예약은 세션과 프로세스를 끊지 않고 새 키 파일로 옮기며, 예약이 없는 계정은 접속을 막고 남은 프로세스를 끝냅니다.

**상주 예약 종료 보고서.** `GET /api/v1/gpu-reservations?resident_id=<UUID>`에서 예약자는 자신의 `session_end_status`(`checking`, `ended`, 또는 `null`)를 받습니다. 같은 도메인의 매니저가 `include_session_end_reports=true`를 요청하면 `session_end_report`도 받습니다. 인스턴스의 미해결 종료는 조회 기간 밖이라도 포함됩니다. 보고서에는 관측 시각, PID와 프로세스 이름, 정리 후 사라진 항목, 남은 항목 수와 고정 사유 코드만 포함됩니다. 목록별 샘플 상한은 64개이고 인자·환경은 읽거나 저장하지 않습니다. SQL 148과 게스트의 `/var/lib/afterglow-resident-access/<예약 UUID>.end.json`(root 전용)에 최신 보고서를 보관합니다. 겹치는 GPU 배정은 정리가 확인될 때까지 보류합니다.

컨테이너는 예약 계정에 sudo 권한이나 Docker/Podman 소켓 쓰기 권한이 있을 때만 확인합니다. 권한이 없는 계정은 다른 사용자의 컨테이너가 실행 중이어도 차단되지 않습니다. 예약 GPU 장치를 연 프로세스는 로그인 계정(UID 1000 이상)의 것이거나 NVIDIA 드라이버가 그 장치의 연산 프로세스로 보고한 것일 때 `booked_gpu_busy`로 셉니다. `nvidia-persistenced`, DCGM처럼 장치를 늘 열어 두는 시스템 데몬은 세지 않습니다. GPU 점유 확인은 NVIDIA 장치만 지원합니다. `/dev/nvidia<번호>` 노드가 하나도 없으면 점유 확인을 건너뛰므로, 다른 제조사 GPU를 다른 계정이 잡고 있는 것은 감지하지 않습니다. 종료는 Afterglow가 생성 후 기록한 UID와 일치하고 그 UID를 다른 계정이 공유하지 않는 예약 계정에만 수행합니다. UID 기록 전에 생성이 중단된 계정은 자동으로 인수하지 않습니다. 게스트 관리자는 관리 기록이 남아 있는 계정의 이름과 UID를 함께 재사용하지 않아야 합니다. 감사는 UID 외에도 세션 cgroup(`user-<uid>.slice`), 로그인 출처(`loginuid`), user namespace 소유자로 예약자의 `sudo` 프로세스와 rootless 컨테이너를 식별하되, 감사에서 찾은 PID에는 신호를 보내지 않습니다. 예약자 slice 안의 root 프로세스는 slice와 함께 종료되지만, slice를 벗어나고 로그인 출처만 남은 root 프로세스는 `booking_uid_active`로 보고할 뿐 종료하지 않습니다. `sudo systemd-run`이나 `systemctl`로 시작한 root 서비스는 PID 1이 시작하므로 예약자 slice 밖에서는 귀속할 수 없습니다. 예약 계정을 `User=`로 지정한 시스템 서비스도 프로세스만 끝내고 unit은 중지하지 않으며, 다시 시작하면 `system_unit_active`로 남으므로 관리자가 unit을 중지해야 합니다.

**막을 수 없는 것.** 예약 중 사용자가 다른 사용자의 계정이나 root 권한을 얻는 데 악용한 취약점, 예약 중 인스턴스 밖으로 복사한 데이터, 예약 중 다른 사용자가 실행하도록 `/tmp`나 공유 디렉터리에 남긴 파일은 이 절차로 되돌릴 수 없습니다. 예약 계정에 sudo 또는 Docker/Podman 소켓 권한을 주면 rootful 컨테이너 이름·라벨·UID로 생성자를 입증할 수 없습니다. 소유권을 입증할 수 없는 실행 중인 로컬 컨테이너는 정지하지 않고 차단 상태를 보고하며 관리자 확인이 필요합니다. 임의 root 권한으로 다른 계정의 작업을 생성하거나 게스트의 신뢰 경계 자체를 바꾼 경우 완전한 격리를 보장하지 않습니다. 커널에서 멈춘(`D` 상태) 프로세스는 신호로 끝낼 수 없어 `gpu_resident_processes_remain`으로 남습니다.

### 상주 인스턴스 데이터 볼륨

기본 경로: `/api/v1/gpu-reservations/resident-instances/{resident_id}/volumes`.

| 메서드 | 상대 경로 | 요청 본문 및 권한 |
|---|---|---|
| GET | 기본 경로 | 본인 볼륨만 반환. 도메인 매니저는 이 VM의 모든 볼륨을 조회할 수 있습니다. |
| POST | 기본 경로 | `{"name":"data","size_gb":100}`. 본인의 활성 예약과 프로젝트 쓰기 권한이 필요합니다. |
| POST | `/{volume}/extend` | `{"size_gb":200,"revision":7}`. 본인의 활성 예약과 프로젝트 쓰기 권한이 필요하며 용량은 현재보다 커야 합니다. |
| DELETE | `/{volume}` | `{"confirmation":"data"}`. 이름을 정확히 입력해야 하며 본인 또는 도메인 매니저만 삭제할 수 있습니다. 활성 예약은 필요하지 않습니다. |
| POST | `/{volume}/retry` | 본인 또는 해당 삭제 작업을 담당할 수 있는 도메인 매니저. 기존 작업의 체크포인트를 재개합니다. |

`{volume}`은 Cinder ID가 아닌 목록의 `id`입니다. GET은 `{volumes, can_write}`를 반환합니다. 쓰기는 볼륨 행(`id`, `name`, `size_gb`, `target_size_gb`, `access_user`, `is_owner`, `mount_path`, `operation`, `step`, `status`, `revision`, `last_error_code`)과 `202`를 반환합니다. 실제 처리는 워커가 하므로 `working`이면 GET으로 진행을 확인하세요. 성공적으로 삭제된 행은 목록에서 사라집니다. `mount_path`는 `ready` 상태에서 사용할 수 있습니다. `size_gb` 단위는 GiB입니다. 이름은 영문 소문자·숫자로 시작하며 소문자·숫자·`-`·`_`를 최대 48자까지 사용할 수 있습니다.

`gpu_resident_volume_` 접두사의 주요 오류는 `active_booking_required`, `resident_unavailable`, `not_found`, `confirmation_required`, `name_taken`, `in_progress`, `revision_conflict`, `size_not_larger`, `limit`, `count_limit`, `quota`, `quota_unavailable`입니다. 워커의 `busy`는 볼륨이 마운트된 상태로 남았다는 뜻입니다. `create_unconfirmed`의 재시도는 Cinder에서 기존 볼륨만 찾으며 새로 생성하지 않습니다. `identity_unverified`는 소유·연결을 증명할 수 없음을, `restore_failed`는 Cinder 상태로 인해 이전 구성을 자동으로 복구하지 못했음을 뜻합니다. 상주 VM 제거는 관리 중인 볼륨이 있으면 `409 gpu_resident_has_volumes`를 반환합니다.

#### 다른 프로젝트 볼륨 대여

| 메서드 | 상대 경로 | 요청 본문 및 권한 |
|---|---|---|
| GET | `/loans` | `{loans, can_borrow, same_project, shared_writes}`. `shared_writes`는 멀티어태치 볼륨을 맡을 클러스터 파일 시스템이 등록되었는지를 뜻합니다. 각 행의 `home_path`는 `~/data` 링크(없으면 `null`), `direct`는 같은 프로젝트의 볼륨을 옮기지 않고 연결했는지를 뜻합니다. 본인의 대여만 반환하며, 도메인 매니저는 이 VM의 모든 대여를 조회할 수 있습니다. |
| POST | `/loans` | `{"volume_id":"<Cinder UUID>","accept_transfer":true}`. `accept_transfer`(기본 `false`)는 돌려받을 때까지 소유 프로젝트가 바뀌는 데 대한 동의이며, 옮겨야 하는데 없으면 `409 transfer_consent`입니다. 원래 프로젝트는 본문이 아니라 인증된 `X-Project-Id` 범위로 정합니다. 그 프로젝트의 쓰기 권한과 이 VM의 활성 예약이 필요합니다. 인스턴스와 같은 프로젝트면 바로 연결하고, 다른 프로젝트면 대여합니다. |
| POST | `/loans/new` | `{"name":"results","size_gb":20,"multiattach":false,"accept_transfer":true}`. 요청자의 토큰으로 `X-Project-Id` 프로젝트에 빈 볼륨을 만들고 대여를 `new` 단계로 기록합니다. 게스트가 빈 디스크임을 확인한 뒤 ext4로 한 번만 포맷합니다. `multiattach:true`는 클러스터 파일 시스템이 등록된 경우에만 받습니다. |
| POST | `/loans/{loan}/release` | 본인 또는 도메인 매니저. 반환을 요청하며, 반복하면 지연된 반환을 바로 다시 시도합니다. 활성 예약은 필요하지 않습니다. |

쓰기는 `202`와 대여 행(`id`, `volume_id`, `name`, `size_gb`, `source_project_id`, `mount_path`, `step`, `release_requested`, `last_error_code`, `is_owner`)을 반환합니다. `step`은 `out_*` → `attach` → `mount` → `mounted` → `unmount` → `detach` → `back_*` → `returned` 순서이며, 빌리지 못하면 `refused`로 끝납니다. `mount_path`는 `mounted`이고 반환 요청이 없을 때만 있습니다.

`initialize`는 새로 만들어 아직 포맷하지 않은 볼륨이라는 뜻입니다. `/loans/new`의 거부 코드는 `transfer_consent`, `project_quota`(원래 프로젝트의 할당량), `create_refused`, `create_unconfirmed`(`503`, 볼륨이 만들어졌을 수 있으니 목록을 먼저 확인), `created_not_attached`(빈 볼륨은 만들었지만 예약에 연결하지 못함), `cluster_filesystem_required`, `multiattach_type`이고, 접수 뒤에는 `create_failed`나 `not_new`로 `refused`가 될 수 있습니다. 이때 볼륨은 원래 프로젝트에 남습니다. 자세한 흐름은 [예약 볼륨](../reservation-volumes.md)을 보세요.

`gpu_volume_loan_` 접두사의 거부 코드는 `permission`, `not_found`, `attached`, `unavailable`, `bootable`, `multiattach`, `encrypted`, `snapshots`, `pending_transfer`, `managed`, `already_borrowed`, `count_limit`, `source_unavailable`, `return_unavailable`, `source_quota`입니다. `return_unavailable`(`503`)은 볼륨을 원래 프로젝트로 돌려보낼 경로를 확인하지 못했다는 뜻이고, `source_quota`는 원래 프로젝트가 이미 할당량을 넘어 볼륨을 다시 받을 수 없다는 뜻입니다. 두 경우 모두 볼륨은 이동하지 않으며, 요청 뒤 이동 직전에 발견되면 대여가 `refused`로 끝나고 `last_error_code`에 표시됩니다. 준비 중에는 `transfer_wait`, `transfer_refused`, `attach_failed`, `mount_failed`, `filesystem`, 반환 중에는 `busy`, `return_quota`, `return_blocked`, `unmount_blocked`, `volume_missing`이 표시될 수 있습니다. 반환 오류는 볼륨을 보존한 채 최대 30분 간격으로 계속 다시 시도합니다. 할당량과 예약 오류는 위의 `gpu_resident_volume_` 코드를 사용합니다.

반환이 끝나지 않은 볼륨을 일반 볼륨·인스턴스 API로 삭제·확장·연결·분리·이전하면 `409`를 반환합니다. 볼륨을 빌려준 프로젝트의 삭제와 상주 VM 제거도 거부됩니다.

대여를 요청하면 요청자가 원래 프로젝트의 `member` 역할(없으면 `admin`)을 Keystone trust로 Afterglow 서비스 계정에 위임합니다. trust는 볼륨이 돌아온 뒤 삭제합니다. 요청자가 역할이나 계정을 잃어 trust를 쓸 수 없으면, 서비스 계정에 원래 프로젝트의 `member` 역할을 작업 한 단계 동안만 부여하고 바로 회수해 볼륨을 돌려보냅니다. 이때 서비스 계정이 프로젝트 구성원 목록에 잠시 보일 수 있습니다.

### 상주 인스턴스 연결 해제와 삭제

기본 경로: `/api/v1/gpu-reservations/resident-instances/{resident_id}`. 모든 요청에는 도메인 매니저 권한이 필요합니다.

| 메서드 | 상대 경로 | 동작 |
|---|---|---|
| GET | `/disconnect` | 읽기 전용 미리 보기: 서버 접속 여부, 예약·볼륨·작업 등 장애물, 보존/정리 대상, 수동 정리 명령. |
| POST | `/disconnect` | `{"confirmation":"이름","delete_homes":false}`. `ssh_public_key`를 선택적으로 제공할 수 있습니다. `202`는 접수만 뜻하며 서버를 삭제하거나 재부팅하지 않습니다. |
| GET | `/disconnect/status` | 진행 단계와 확인된 결과(`Cache-Control: no-store`). `guest_cleanup_unverified`는 관리 SSH 접근 회수 뒤 마지막 게스트 정리까지는 확인할 수 없었음을 나타냅니다. |
| POST | `/disconnect/abandon` | `{"confirmation":"이름","booking_ids":["…"]}`. 접근이나 게스트 정리가 남을 수 있음을 확인한 뒤 등록을 해제합니다. |
| POST | `/delete` | 프로젝트 쓰기 권한과 정확한 `confirmation`이 필요합니다. Afterglow가 직접 생성한 내부 인스턴스만 삭제합니다. 선택한 경우에만 `delete_boot_disk`, `boot_volume_id`, `snapshot_ids`로 부팅 디스크를 삭제합니다. 기본값은 보존입니다. 연결한 기존 인스턴스와 외부 서버는 거부합니다. |

예약 홈은 기본값으로 보존합니다. 연결 해제는 소유권을 증명할 수 있는 게스트 관리 자산만 정리하며 재부팅하지 않습니다. 이전 클라이언트의 `DELETE` 호환 계약은 아래와 같습니다.

### 상주 인스턴스 제거와 부팅 디스크

모든 요청에 도메인 매니저 권한이 필요합니다. 경로는 `/api/v1/gpu-reservations/resident-instances/{resident_id}`를 기준으로 합니다.

| 메서드 | 상대 경로 | 요청 본문 및 응답 |
|---|---|---|
| GET | `/removal` | 변경 없이 `{project_id, confirmation_name, can_delete_disk, kept_name, boot_volume, snapshots, backups}`를 반환합니다. 부팅 디스크를 증명하지 못했거나 연결한 인스턴스이면 `can_delete_disk=false`입니다. |
| DELETE | 기본 경로 | 본문이 없거나 `{"delete_boot_disk":false}`이면 디스크를 남깁니다. 이전 클라이언트도 디스크를 남깁니다. |
| DELETE | 기본 경로 | `{"delete_boot_disk":true,"confirmation":"인스턴스 이름","boot_volume_id":"…","snapshot_ids":["…"]}`. 디스크와 스냅샷 목록은 미리 보기와 정확히 같아야 합니다. 다르면 `409 gpu_resident_removal_changed`입니다. |

응답은 상주 인스턴스이며 매니저에게는 `removal: {delete_boot_disk, boot_volume_id, requested_at}`가 포함됩니다. 응답은 접수를 뜻합니다. `status=removing`인 행이 목록에서 사라져야 서버와 삭제하기로 한 디스크가 모두 없어진 것입니다.

워커는 자동 정책을 끄고, 살아 있는 서버의 Nova 연결과 Cinder 볼륨에서 부팅 디스크 하나를 증명해 ID를 저장한 뒤, 모든 디스크의 `delete_on_termination`을 `false`로 만들고 서버를 삭제합니다. 증명은 프로젝트, 서버, 루트 장치, `bootable`, 단독 연결, 이미지 출처를 확인하며 데이터 볼륨과 빌린 볼륨은 항상 제외합니다. 남기는 디스크는 `<이름>-boot-removed-<YYYYMMDD>-<볼륨 ID 앞 8자>`로 바꾸고 볼륨 메타데이터에 `afterglow_former_instance`, `afterglow_former_instance_id`, `afterglow_former_resident_id`, `afterglow_removed_at`을 기록합니다. 삭제를 선택했으면 확인한 스냅샷과 이 볼륨의 자동 스냅샷만 지운 뒤 디스크를 삭제합니다. 백업은 지우지 않습니다.

진행 상태는 `last_error_code`에 나타납니다. `gpu_resident_removal_retrying`(서버 제거 재시도), `gpu_resident_disk_busy`(스냅샷·백업이 끝나기를 기다림), `gpu_resident_disk_delete_pending`, `gpu_resident_disk_delete_failed`는 20초부터 최대 30분 간격으로 자동 재시도합니다. `gpu_resident_disk_unproven`, `gpu_resident_disk_snapshots_changed`, `gpu_resident_disk_not_protected`, `gpu_resident_instance_identity_unverified`는 `status=error`로 멈추므로 다시 제거를 요청해 선택해야 합니다. Cinder에 디스크 삭제를 보내기 전에는 다시 DELETE를 보내 남기기로 바꿀 수 있고, 보낸 뒤에는 되돌릴 수 없습니다.

### 상주 인스턴스 부팅 디스크 자동 스냅샷·백업

기본 경로는 `/api/v1/gpu-reservations`이며 도메인 매니저 권한이 필요합니다. 정책은 기존 `auto_snapshot`·`auto_backup` 정책으로 저장되고 같은 스케줄러가 실행합니다. [볼륨 API](volumes.md)의 자동 정책 화면에서도 보입니다.

| 메서드 | 상대 경로 | 요청 본문 및 응답 |
|---|---|---|
| GET | `/resident-protection` | `{defaults, window, residents}`. 모든 상주 인스턴스의 상태, 보관 개수, 다음 실행과 마지막 결과입니다. |
| POST | `/resident-protection/plan` | `{"snapshot_daily":3,"backup_weekly":2,"resident_ids":["…"]}` 또는 새 인스턴스용 `new_disk_gb`. 변경 없이 프로젝트별 `rows[{resource, limit, used, other_policies, needed, spare, fits}]`를 계산합니다. |
| PUT | `/resident-protection` | `{"resident_ids":["…"],"snapshot_daily":3,"backup_weekly":2,"force":true,"enabled":true}`. 1~64개에 같은 정책을 켜거나 바꿉니다. `enabled=false`는 일시 중지입니다. 인스턴스별 `results[{resident_id, name, error_code}]`를 반환합니다. |
| GET | `/resident-instances/{resident_id}/protection` | 정책 상태와 Cinder에서 읽은 `boot_volume`, `snapshots`, `backups`. Cinder를 읽지 못하면 `points_available=false`입니다. |
| DELETE | `/resident-instances/{resident_id}/protection` | 정책만 제거하며 복구 지점은 남깁니다. |

`force=true`는 사용 중인 디스크를 복사하는 데 동의한다는 뜻이며 빠지거나 `false`이면 `422`입니다. 생성 요청 `POST /resident-instances`는 선택적으로 `protection: {snapshot_daily, backup_weekly, force}`를 받습니다. 생략하면 아무것도 예약하지 않습니다. 값이 있으면 생성 전에 할당량을 확인하고, 인스턴스가 준비되어 부팅 디스크가 증명된 뒤 정책을 등록합니다.

하나라도 디스크를 증명하지 못하거나 할당량이 부족하면 아무것도 저장하지 않습니다(`409 gpu_resident_protection_disk_unproven`, `409 gpu_resident_protection_quota`). 할당량을 읽지 못하면 `503 gpu_resident_protection_quota_unavailable`이며 무제한으로 간주하지 않습니다. 자동 실행에는 [자동 백업 시스템 계정](../deployment.md#자동-백업-시스템-계정-활성화-계획)이 필요하며, `[backup_system_account].enabled=false`이면 `503 gpu_resident_protection_account`로 켜기를 거부합니다. 계산은 이 정책이 채울 개수, 같은 프로젝트의 다른 정책이 아직 채우지 않은 개수, 교체용 여유 1개를 더합니다. 이전 복구 지점은 새 복구 지점이 완료된 뒤 삭제하기 때문입니다.

시작 시각은 다른 모든 정책에서 가장 먼 시각으로 자동 배정합니다. 실행은 설정한 시간대 안에서만 시작하고, 백업은 시간대가 끝나기 4시간 전까지만 시작합니다. 이미 시작한 복사는 시간대가 끝나도 중단하지 않습니다. 상주 인스턴스 백업은 전체에서 한 번에 하나, 스냅샷도 한 번에 하나만 실행합니다. 매주 백업은 항상 전체 백업으로 요청합니다. 증분 백업은 매일 백업 정책에서만 사용하며 이 정책에는 없습니다.

마지막 실행의 `last_error_code`는 `quota`, `rejected`, `source`(복사할 수 없는 상태), `instance_changing`(CPU·메모리 변경 중), `account`(시스템 계정이 꺼져 있거나 프로젝트 권한이 없음), `failed`입니다. CPU·메모리 변경은 스냅샷이 있어도 가능합니다. 디스크를 복사하는 중이면 `backup_running`으로 거부하며, 변경 중에 돌아온 실행은 건너뜁니다.

기본값과 시간대는 `afterglow.conf`의 `[gpu]`에서 바꿉니다: `resident_protection_snapshot_daily`(3), `resident_protection_backup_weekly`(2), `resident_protection_window_start`(`07:00`), `resident_protection_window_end`(`23:00`), `resident_protection_timezone`(`Asia/Seoul`). 시간대는 6시간보다 길어야 합니다.

복원은 [백업 복원 API](volumes.md#post-apiv1volumesbackupsbackup_idrestore)로 새 볼륨을 만듭니다. 스냅샷에서 볼륨을 만드는 Afterglow API는 없으며 `openstack volume create --snapshot <스냅샷 ID> <이름>`을 사용합니다. 인스턴스의 디스크를 제자리에서 되돌리는 기능은 없습니다.

### 외부 서버

기본 경로: `/api/v1/gpu-reservations/external-servers`. OpenStack이 모르는 서버를 상주 인스턴스로 관리합니다. 모든 요청에 도메인 매니저 권한이 필요하고 자기 도메인의 서버만 다룹니다. `[gpu] resident_external_networks`가 비어 있으면(기본값) `409 gpu_external_disabled`입니다. 설정과 정책은 [외부 서버](../external-servers.md)를 참고하세요.

| 메서드 | 상대 경로 | 요청 본문과 동작 |
|---|---|---|
| POST | `/host-key` | `{"address":"10.20.0.5","ssh_port":22}`. 로그인하지 않고 호스트 키를 읽어 `{address, ssh_port, key_type, fingerprint}`를 반환합니다. |
| POST | `/check` | 위 값과 `ssh_user`(생략하면 도메인 관리 계정), 매니저가 확인한 `host_key_fingerprint`. 로그인해 `{os, gpus, gpu_count, gpu_source, packages, problems, warnings}`와 아래 하드웨어 필드를 반환하며 아무것도 저장하지 않습니다. |
| POST | 기본 경로 | `/check`의 값과 `name`, `accept_root: true`, 선택 `resident_id`(재시도용 UUID), 선택 `reboot_allowed`(기본 `false`). `true`이면 `reboot_confirmation`이 `name`과 같아야 하며 다르면 `422`입니다. 모든 조건을 다시 확인한 뒤 `201`로 추가합니다. |
| POST | `/{resident_id}/check` | 등록한 서버를 고정된 호스트 키로 다시 점검하고, 문제가 없으면 멈춘 관리를 이어 갑니다. |
| PUT | `/{resident_id}/reboot-setting` | `{"allowed":true,"confirmation":"서버 이름"}` 또는 `{"allowed":false}`. Afterglow가 이 서버를 다시 시작해도 되는지 정합니다. 허용할 때만 이름이 필요합니다. 서버에 접속하지 않으며 상주 인스턴스를 반환합니다. |
| GET | `/{resident_id}/removal` | 지금 접속해 `{reachable, error_code, management_account, cleanup_command, accounts, bookings}`를 반환합니다. |
| POST | `/{resident_id}/abandon` | `{"confirmation":"서버 이름","booking_ids":["…"]}`. 접속할 수 없는 서버만 제거합니다. 예약 목록은 미리 보기와 같아야 합니다. |

외부 서버 점검, 등록된 외부 상주 인스턴스와 기존 타임라인 응답에 `architecture` (`arm64` 또는 `amd64`), `cpu_model`, `memory_kind` (`unified` 또는 `dedicated`), `system_memory_bytes`, `dedicated_vram_bytes`가 추가됩니다. 관측하지 못한 필드는 `null`이며, 이전 등록 행은 다시 점검해야 채워집니다. 전용 VRAM은 전체 GPU에서 유효한 전용 용량이 확인될 때만 합산합니다. GB10의 `system_memory_bytes`는 CPU/GPU가 공유하는 Linux `MemTotal`이고 `dedicated_vram_bytes`는 `null`입니다. 통합 메모리를 `gpu_mem*` 시계열로 복제하지 않으며 다른 미수집 센서도 0으로 채우지 않습니다.

새 클라이언트는 상주 인스턴스 경로의 `/disconnect`를 사용합니다. 이 표의 `/removal`과 `/abandon`은 이전 클라이언트와의 호환용입니다.

#### 준비 명령

기본 경로: `/api/v1/gpu-reservations/server-setups`. 도메인 매니저만 사용하며 자기 도메인의 명령만 볼 수 있습니다. [동작과 보안](../external-servers.md#한-줄-명령으로-추가)

| 메서드 | 상대 경로 | 요청 본문과 동작 |
|---|---|---|
| POST | 기본 경로 | 외부 서버: `{"kind":"external","name":"gpu-01","address":"10.20.0.5","ssh_port":22,"accept_root":true}`와 선택 `ssh_user`, `reboot_allowed`, `reboot_confirmation`, `resident_id`. 기존 인스턴스: `{"kind":"linked","instance_id":"…"}`와 선택 `ssh_user`. `201`로 아래 상태와 `command`, `download_command`를 반환합니다. 명령은 이 응답에서만 볼 수 있습니다. |
| GET | `/{id}` | `{id, kind, state, expires_at, account, fetched, stages, error_code, ports, host_keys, host_key_fingerprint, facts, packages, resident_id}`. `state`는 `waiting`, `checking`, `failed`, `done`, `cancelled`, `expired`입니다. `stages`는 `{name, status, error_code}`의 목록이며 `name`은 `setup`, `host_key`, `check`, `register`, `packages`(기존 인스턴스는 `setup`만), `status`는 `pending`, `running`, `done`, `failed`, `skipped`입니다. `expires_at`은 Unix 초입니다. |
| DELETE | `/{id}` | 명령을 취소합니다. 등록을 시작했으면 `409 gpu_external_setup_busy`입니다. |

`failed`이면 만료 전까지 같은 명령을 다시 실행할 수 있습니다. 기존 인스턴스의 `done`은 스크립트가 끝났다는 뜻이며, 접속은 연결한 뒤에 확인합니다.

아래 경로는 로그인 없이 코드로만 접근합니다. 응답은 모두 `text/plain`이며 `Cache-Control: no-store`와 `X-Content-Type-Options: nosniff`가 붙습니다.

| 메서드 | 경로 | 동작 |
|---|---|---|
| GET | `/api/v1/setup/{code}` | 준비 스크립트 |
| POST | `/api/v1/setup/{code}/report` | 스크립트가 `port <번호>`와 `key <종류> <base64>` 줄로 알립니다. 최대 8 KiB. `202`, 형식이 틀리면 `400` |
| GET | `/api/v1/setup/{code}/status` | 스크립트가 출력할 단계 |

없는 코드, 만료·취소된 코드, 사용이 끝난 코드는 모두 같은 `404`입니다. 요청이 너무 많으면 `429`, 저장소를 쓸 수 없으면 `503`입니다. `/status`와 `202` 응답 외의 본문은 셸에서 실행해도 안내만 출력하고 1로 끝나는 스크립트입니다.

| 코드 | 의미 |
|---|---|
| `gpu_external_setup_no_address` (`409`) | 공개 HTTPS 주소가 설정되어 있지 않습니다. |
| `gpu_external_setup_too_many` (`429`) | 명령을 너무 많이 만들었습니다. |
| `gpu_external_setup_unavailable` (`503`) | Redis를 사용할 수 없습니다. |
| `gpu_external_setup_not_found` (`404`) | 이 도메인의 명령이 아니거나 이미 지워졌습니다. |
| `gpu_external_setup_busy` (`409`) | 서버를 등록하고 있어 취소할 수 없습니다. |
| `gpu_external_setup_port` | 입력한 포트로 접속할 수 없고 서버가 다른 포트를 알렸습니다. |
| `gpu_external_setup_not_manager` | 명령을 만든 사람에게 관리 권한이 더 이상 없습니다. |
| `gpu_external_setup_interrupted` | 백엔드가 다시 시작되어 중단되었습니다. |
| `gpu_external_setup_packages_later`, `_packages_failed` | 등록은 끝났고 패키지 정보만 아직 없거나 읽지 못했습니다. |

#### 설정과 응답

`GET /settings`는 매니저에게 `external_servers_enabled`, `external_setup_command`(전체 명령), `server_setup_available`(공개 HTTPS 주소가 있어 준비 명령을 만들 수 있음)을 반환합니다. 상주 인스턴스 응답에는 모두에게 `capabilities`(`gpu_selection`, `packages`, `reboot`, `resize`, `disk_protection`, `delete_disk`, `volumes`, `shared_volumes`, `vpn`)와 외부 서버의 `gpus`가 있고, 매니저에게만 `external: {address, ssh_port, os, host_key_fingerprint, reboot_allowed}`가 있습니다. 외부 서버의 `management`는 `external`, `gpu_profile`은 빈 문자열, `instance_id`는 `null`입니다. 지원하지 않는 작업은 `409 gpu_resident_external_unsupported`로 거부합니다. 예약의 `access.command`와 `access.port`에 SSH 포트가 들어갑니다.

| 코드 | 의미 |
|---|---|
| `gpu_external_address_refused` (`422`) | 정책이 허용하지 않는 주소입니다. 어떤 규칙인지는 알리지 않습니다. |
| `gpu_external_address_openstack` (`422`) | 이 클라우드의 인스턴스나 floating IP입니다. 기존 인스턴스를 연결하세요. |
| `gpu_external_address_unverified` (`503`) | 인프라 주소를 확인하지 못해 접속하지 않았습니다. |
| `gpu_external_unreachable` | SSH에 접속할 수 없습니다. |
| `gpu_external_login_failed` | 관리 계정의 로그인이 거부되었습니다. |
| `gpu_resident_host_key_mismatch` | 확인한 호스트 키와 다릅니다. 서버는 `error`가 되고 다시 접속하지 않습니다. |
| `gpu_external_sudo`, `_systemd`, `_tools`, `_sshd_layout`, `_sshd_allow_list`, `_reply_invalid` | 로그인한 뒤 확인한 조건이 부족합니다. |
| `gpu_external_already_registered` | 같은 주소·포트나 호스트 키가 이미 등록되어 있습니다. 다른 도메인의 서버인지는 알리지 않습니다. |
| `gpu_external_reboot_confirmation` | 다시 시작을 허용하려면 서버 이름을 정확히 보내야 합니다. |
| `gpu_external_too_many_checks` (`429`) | 한 사용자의 점검이 1분에 6번 또는 1시간에 40번을 넘었습니다. |
| `gpu_external_still_reachable`, `gpu_external_removal_changed`, `gpu_external_removal_confirmation` | 접속할 수 있는 서버이거나 미리 본 내용과 다릅니다. |
| `gpu_resident_account_refused` | 원하는 이름과 접미사 이름이 모두 남의 것이거나 계정을 만들 수 없습니다. 이 예약만 기다립니다. 모든 상주 인스턴스에 적용됩니다. |

### 상주 인스턴스 공유 볼륨

기본 경로: `/api/v1/gpu-reservations/resident-instances/{resident_id}/shared-volumes`. `[gpu] resident_shared_volumes_enabled`가 꺼져 있으면(기본값) 만들기·연결·준비를 `409 gpu_shared_volume_disabled`로 거부합니다. 켜져 있어도 저장소 차단 계정(`[ceph] fence_*`)이 설정되지 않았으면 `409 gpu_shared_volume_fence_missing`으로 거부합니다. 조회·연결 해제·삭제는 계속 사용할 수 있습니다. 외부 서버와 DGX Spark는 `gpu_resident_external_unsupported`로 거부합니다. 재시작 위험과 파일 쓰기 제한은 [평가 문서](../adr/0002-shared-volume-file-system.md)를 참고하세요.

| 메서드 | 상대 경로 | 요청 본문 및 권한 |
|---|---|---|
| GET | 기본 경로 | `{enabled, node, can_prepare, can_write, max_members, volumes, affected}`. 본인의 공유 볼륨을 반환하며, 도메인 매니저는 프로젝트의 모든 공유 볼륨과 재시작의 영향을 받는 예약(`affected`)을 조회할 수 있습니다. |
| POST | 기본 경로 | `{"name":"sets","size_gb":100}`. 새 Cinder 볼륨을 만들어 한 번 포맷하고 이 인스턴스에 연결합니다. 프로젝트 쓰기 권한, 이 인스턴스의 활성 예약, 준비된 인스턴스가 필요합니다. `202`. |
| POST | `/node` | `{"allow_restart":false,"affected_ids":["예약 ID"]}`. 도메인 매니저 전용. 모듈과 도구를 설치합니다. 예약이 있으면 `affected`의 ID를 모두 보내야 합니다. `202`. |
| POST | `/{shared}/join` | 소유자만 가능. 이 인스턴스에 연결합니다. `202`. |
| POST | `/{shared}/leave` | 소유자 또는 도메인 매니저. 마운트를 해제하고 분리합니다. 활성 예약은 필요하지 않습니다. `202`. |
| DELETE | `/{shared}` | `{"confirmation":"볼륨 이름"}`. 소유자 또는 도메인 매니저. 연결된 인스턴스가 없을 때만 삭제합니다. `202`. |

`node`는 `{ready, status, step, last_error_code}`이며 `ready`가 `true`일 때만 공유 볼륨을 쓸 수 있습니다. 볼륨 행은 `id`, `name`, `size_gb`, `is_owner`, `formatted`, `step`, `status`, `last_error_code`, `members`이고, 구성원의 `step`은 `wait` → `attach` → `format`(첫 구성원만) → `mount` → `mounted` → `unmount` → `detach` 순서입니다. 저장소 응답이 멈춘 구성원은 `mounted` → `fence`(Ceph 클라이언트 차단 중) → `fenced`(차단 확인) → `detach`로 가고, 서버가 꺼진 구성원은 `off`에서 기다립니다. 실패한 구성원은 볼륨을 돌려준 뒤 `left`로 남아 이유를 알려 줍니다.

`gpu_shared_volume_` 접두사의 주요 오류는 `disabled`, `active_booking_required`, `not_prepared`, `booking_confirmation`, `in_use`, `in_progress`, `name_taken`, `count_limit`, `member_limit`, `not_formatted`, `type`(다중 연결 유형이 아님), `outside_attachment`(Cinder에 구성원이 아닌 서버의 연결이 있음), `confirmation_required`입니다. 준비 결과는 `unsupported_system`, `install_failed`, `kernel_needed`, `no_kernel`, `driver_mismatch`, `restart_failed`, `booking_started`, 주소 확인 결과는 `other_network`(이미 준비한 인스턴스와 서브넷이 다름), `address_unknown`(Neutron 포트에서 내부 IPv4를 확인할 수 없음), `address_in_use`(제거된 지 1시간이 안 된 인스턴스의 주소), `address_missing`(할당된 주소가 게스트에 없음), `address_pending`(마운트 중이라 새 주소 목록을 적용할 수 없음), 마운트 결과는 `not_empty`(데이터가 있어 포맷하지 않음), `not_ours`, `peer_unreachable`, `unknown_member`, `no_connection`(TCP 7777로 통신할 수 없음), `address_table`(다른 구성원과 주소 목록이 다름), `peer_address_pending`(볼륨을 마운트한 구성원이 이전 목록을 씀. 요청도 `409`로 거부), `detached_outside`, `busy`로 표시됩니다.

### 상주 인스턴스 CPU·메모리 변경

오디오 기능을 함께 요청해 만든 인스턴스는 오디오 요청만 빠진 플레이버로도 바꿀 수 있습니다. GPU 종류와 개수, 다른 PCI·Placement 요청은 같아야 하며 오디오를 새로 붙이는 플레이버는 제시하지 않습니다. 변경에 실패하면 원래 플레이버 ID로 되돌리므로, 그사이 그 플레이버에서 오디오가 제거됐다면 오디오 없이 복구됩니다.

기본 경로: `/api/v1/gpu-reservations/resident-instances/{resident_id}/resize`. 모든 요청에 도메인 매니저 권한이 필요하며 Afterglow가 만든(`managed`) 상주 인스턴스에만 사용할 수 있습니다. GPU 종류와 개수는 바꿀 수 없습니다.

| 메서드 | 상대 경로 | 요청 본문 및 응답 |
|---|---|---|
| GET | 기본 경로 | `{operation, can_start, confirmation_name, affected}`. DB만 읽으므로 서버가 없는 동안에도 조회할 수 있습니다. |
| GET | `/flavors` | `{current, flavors}`. 같은 GPU 구성의 사양만 반환합니다. `selectable: false`이면 `blockers`에 이유가 있습니다. |
| GET | `/composer-options` | 선택할 수 있는 vCPU·메모리 범위. 아래 [vCPU와 메모리로 지정](#vcpu와-메모리로-지정)을 참고하세요. |
| POST | 기본 경로 | `{"vcpus":16,"ram_mb":98304,"confirmation":"인스턴스 이름","affected_ids":["예약 ID"]}`. `202`와 작업을 반환합니다. |
| POST | `/retry` | `attention` 상태의 작업을 현재 남아 있는 서버·디스크·포트를 확인한 뒤 이어서 진행합니다. `202`. |

`affected`는 진행 중인 예약과 2시간 안에 시작할 예약입니다. `affected_ids`는 이 목록과 정확히 같아야 하며, 그사이 목록이 바뀌면 `409 gpu_resident_resize_confirmation`입니다. 작업의 `status`는 `working`, `succeeded`, `restored`(기존 사양으로 다시 만듦), `failed`(삭제 전에 중단하고 기존 서버 유지), `attention`(담당자 확인 필요, 디스크와 포트는 모두 보존)입니다.

#### vCPU와 메모리로 지정

`vcpus`와 `ram_mb`(MiB)는 함께 보내야 합니다. 이전 클라이언트가 쓰는 `{"flavor_id":"…", …}`도 그대로 동작하지만, 두 방식을 섞으면 `422`입니다. `/flavors` 응답도 바뀌지 않았습니다.

`/composer-options`는 VM 생성의 사양 구성과 같은 형식(`gpu_profiles`, `variants[].regions[].{vcpus,ram_mb}.{min,max,step}`, `status`)에 다음 값을 더합니다. `variants`에는 이 인스턴스의 GPU 종류와 개수만 있습니다.

- `current`: 인스턴스의 실제 값 `{vcpus, ram_mb, gpu_profile_id, gpu_count}`. 새로 구성할 수 없는 값(예: 홀수 vCPU)도 그대로 반환합니다.
- `quota`: 프로젝트 할당량으로 가능한 최댓값 `{vcpus, ram_mb}`. 개별 값이 `null`이면 무제한이고, `quota` 자체가 `null`이면 확인하지 못했다는 뜻입니다.

범위와 할당량에는 이 인스턴스가 지금 쓰는 양을 여유로 포함합니다. 자동 구성이 꺼져 있거나 현재 정책의 GPU 요청이 이 인스턴스와 다르면, 이미 있는 사양의 값만 반환합니다. 호스트 상태를 확인하지 못하면 `status`가 `unavailable`이며 아무 값도 허용하지 않습니다.

서버는 GPU 요청이 정확히 같은 사양을 찾고, 없으면 VM 생성과 같은 방식으로 관리형 사양을 만들어 프로젝트에 공개합니다. 만들기 전에 GPU·할당량·호스트 여유를 확인하며, 준비되는 동안 인스턴스는 계속 실행됩니다. 요청 한 번은 약 30초까지 기다립니다. 그때까지 프로젝트에서 쓸 수 없으면 `409 gpu_resident_resize_preparing`을 반환하므로 같은 요청을 다시 보내세요. 새로 만든 사양은 작업이 끝난 뒤에도 남습니다. 새 사양을 만들려면 인스턴스가 있는 프로젝트의 쓰기 권한이 필요하고, 없으면 `403 gpu_resident_resize_project_role`입니다. 이미 있는 사양으로 바꿀 때는 필요하지 않습니다.

워커는 다음 순서로 진행하며 각 단계를 요청 전에 SQL 128 `gpu_resident_resizes`에 저장합니다.

1. `preflight`: 디스크·포트·사양·할당량·호스트 여유를 다시 확인하고 예약자에게 알립니다. 방금 만든 사양이 아직 보이지 않으면 서버를 건드리지 않고 최대 3분 기다립니다.
2. `prepare`: 다시 만든 서버에서 cloud-init이 호스트 키와 계정을 바꾸지 않도록 게스트의 cloud-init을 끕니다. 변경이 끝난 뒤에도 꺼진 상태로 남습니다.
3. `stop`: 기존 서버를 정상 종료합니다.
4. `release`: Nova가 서버와 함께 포트를 지우지 않도록 포트의 연결 정보를 비웁니다.
5. `delete`, `deleting`: 부팅 디스크와 모든 데이터 볼륨의 `delete_on_termination`이 `false`인지, 포트가 분리되었는지 다시 확인한 뒤 서버를 삭제합니다.
6. `create`, `creating`, `building`: 같은 디스크와 포트로 새 서버를 만듭니다.
7. `verify`: 사양, 디스크, 포트, 고정된 SSH 호스트 키, 데이터 볼륨 마운트를 확인합니다.

삭제 전 단계에서 실패하면 `resume`이 포트를 되돌리고 기존 서버를 시작합니다. 새 서버가 실패하면 `discard`로 그 서버만 지우고 기존 사양으로 다시 만듭니다. 기존 사양도 실패하면 더 지우지 않고 `attention`으로 멈춥니다. 응답이 유실되면 요청마다 저장한 표식으로 서버를 찾으며, 디스크와 포트가 비어 있을 때만 다시 요청합니다. `retry`는 `recover`에서 남아 있는 자원을 확인해 이어갑니다. 기존 서버가 있으면 `resume`, 기존 사양으로 되돌리던 중 남은 새 사양 서버나 `ERROR` 서버가 있으면 `discard`, 정상 서버가 있으면 `building`, 서버가 없으면 `create`로 갑니다.

다른 프로젝트에서 빌린 볼륨이 반환되지 않았으면 `volumes_borrowed`로 거부합니다. 예약이 끝나 볼륨이 원래 프로젝트로 돌아가면 서버를 다시 만들 수 없기 때문입니다.

변경 중이거나 `attention`이면 상주 인스턴스 제거, 데이터 볼륨 작업과 새 대여, 접속 권한 부여를 막습니다. 관련 서버·디스크·포트·유동 IP의 ID가 경로, 쿼리, JSON 본문에 들어간 인스턴스·볼륨·네트워크·관리자 쓰기도 `409 gpu_resident_resize_in_progress`로 거부합니다. MCP 변경은 미리 보기와 승인 뒤 실행할 때 모두 확인해 거부하고, 만료 일정과 자동 백업은 끝날 때까지 미룹니다. Horizon이나 OpenStack CLI의 직접 변경은 막을 수 없습니다.

`gpu_resident_resize_` 접두사의 주요 오류는 `linked`, `not_ready`, `in_progress`, `confirmation`, `changed`, `unchanged`, `flavor_unavailable`, `size_unsupported`, `preparing`, `project_role`, `quota`, `quota_unavailable`, `capacity`, `capacity_unavailable`, `volume_busy`, `volumes_borrowed`, `grant_busy`, `storage_attached`, `local_disk`, `delete_on_termination`, `guest_unsupported`, `old_flavor_missing`, `old_flavor_changed`, `network_unsupported`, `nothing_to_retry`입니다. 할당량과 호스트 여유는 예약이 아니라 `preflight` 시점의 확인입니다. 이후 다른 요청이 자원을 차지하면 생성이 실패할 수 있습니다.

### 상주 인스턴스 상태와 사전 점검

기본 경로: `/api/v1/gpu-reservations`. 응답은 `Cache-Control: no-store`입니다.

| 메서드 | 상대 경로 | 설명 및 권한 |
|---|---|---|
| GET | `/resident-instances/status` | 도메인 매니저 전용. 도메인의 상주 인스턴스마다 관측한 상태를 반환합니다. |
| GET | `/resident-instances/preflight?instance_id=` | 도메인 매니저 전용. 토큰의 프로젝트에서 등록을 막을 조건을 읽기만 합니다. |
| GET | `/resident-instances/preflight/private-only?network_id=&security_group=` | 도메인 매니저 전용. 이 선택으로 `vpn_only` 등록을 하면 거부되는지 미리 확인합니다. |
| GET | `/{reservation_id}` | 예약한 본인의 예약 한 건. 다른 사용자·프로젝트·도메인의 예약은 `404`입니다. |

상태 응답은 `{observed_at, residents}`입니다. 각 항목은 상주 인스턴스 필드에 다음을 더합니다.

- `phase`: `queued`, `creating`, `booting`, `address`, `ssh`, `ready`, `removing`, `resizing` 중 현재 단계.
- `check`: 워커가 마지막으로 점검을 마친 시각 `checked_at`과 `state`(`current`, 5분이 지난 `stale`, 기록이 없는 `unknown`, 워커가 더 보지 않는 오류 상태 `stopped`). 기록은 캐시에 있으므로 캐시가 비면 `unknown`입니다.
- `ssh`: 관리 SSH의 `ok`, `failed`, `waiting`, `unknown`. `ok`는 `check.state`가 `current`일 때만 나옵니다.
- `access_mode`(`public`, `private`), `fixed_ip`, `bookings`(`current`, `next`, `count`), `resize`, `volumes`(`total`, `working`, `failed`), `vpn`(`enabled`, `gateway`, `last_error_code`), `created_at`, `changed_at`.

사전 점검 응답은 `limit_reached`, `limit`, `security_groups[]`(`id`, `name`, `ssh`), `default_always_attached`, `instance_ssh`입니다. `ssh`는 IPv4 TCP 22를 모두 허용하면 `open`, 일부 주소만 허용하면 `limited`, 허용하지 않으면 `closed`입니다. Neutron을 읽지 못하면 `security_groups`가 `null`입니다. `private-only`는 `{checked, refusal}`을 반환하며 `refusal`은 등록 요청이 돌려줄 오류 코드입니다. `checked=false`는 확인하지 못했다는 뜻이며 허용을 뜻하지 않습니다.

### 상주 인스턴스 패키지

기본 경로: `/api/v1/gpu-reservations/resident-packages`. 게스트 변경은 해당 도메인의 매니저만 요청할 수 있습니다. 예약자는 자기 예약에 연결된 인스턴스의 조회와 요청만 할 수 있습니다. 전역 템플릿의 작성·확인은 로그인된 시스템 관리자 전용입니다. 응답은 `Cache-Control: no-store`입니다. 운영 조건과 복구 방법은 [상주 인스턴스 패키지 관리](../resident-packages.md)를 참고하세요.

| 메서드 | 상대 경로 | 요청 본문 및 동작 |
|---|---|---|
| GET | (기본 경로) | `{instances, max_packages}`. DB의 상태만 읽고 게스트에 접속하지 않습니다. |
| GET | `/{operation_id}` | 작업 하나의 상세, 패키지 목록과 로그 마지막 부분 |
| POST | `/check` | `{"resident_ids":["…"],"update":"security","packages":["htop"],"include_gpu":false}` |
| POST | `/run` | `{"instances":[{"resident_id":"…","check_id":"…","affected_ids":["…"],"removals":[]}]}` |
| POST | `/reboot` | `{"instances":[{"resident_id":"…","affected_ids":["…"]}]}` |
| POST | `/{operation_id}/cancel` | 본문 없음. 다음 단계 전에 멈추도록 요청합니다. |

`POST`는 `202`를 반환합니다. `/check`, `/run`, `/reboot`의 응답은 `{"items":[{"resident_id","operation","error_code"}]}`이며 인스턴스마다 따로 접수합니다. **일부가 거부되어도 `202`이므로 각 항목의 `error_code`를 확인하세요.** 같은 인스턴스를 `/run`이나 `/reboot`에 두 번 넣으면 `422`입니다. 한 번에 최대 32대까지 보낼 수 있습니다.

**확인.** `update`는 `none`(기본), `all`, `security`입니다. `packages`는 최대 32개의 `이름[:아키텍처][=버전]`이며 파일, URL, apt 옵션은 `422`로 거부합니다. 커널이나 GPU 패키지를 적으려면 `include_gpu`가 `true`여야 합니다. `update: "none"`이고 `packages`가 비어 있으면 상태만 확인하며, 이 확인으로는 실행할 수 없습니다.

**재부팅이 금지된 외부 서버.** [재부팅 금지](../external-servers.md#재부팅-금지)가 켜진 서버(목록의 `reboot_allowed`가 `false`)는 `/reboot`를 `reboot_not_allowed`로, `include_gpu: true`인 `/check`와 `/run`을 `gpu_not_allowed`로 거부합니다. 접수한 뒤 설정이 바뀌면 작업이 같은 코드로 끝납니다. OpenStack의 상주 인스턴스는 항상 `reboot_allowed: true`입니다.

**실행.** `check_id`는 그 인스턴스의 가장 최근 보고여야 하고, 끝난 지 2시간이 지나지 않은 `succeeded` 또는 `partial` 확인이어야 합니다. GET 목록의 `check_id`가 `null`이 아니면 쓸 수 있습니다. 실행 내용은 확인할 때의 `update`, `packages`, `include_gpu`를 그대로 쓰며 다시 보내지 않습니다.

- `affected_ids`는 GET의 `affected`에 있는 예약 ID 전체와 정확히 같아야 합니다. 진행 중인 예약과 2시간 안에 시작할 예약이 들어갑니다. 다르면 `confirmation`입니다.
- `removals`는 비우거나 GET의 `removals` 전체와 정확히 같아야 합니다. 비우면 패키지를 제거하지 않습니다. 제거 없이는 실행할 수 없는 계획이면 `removal_required`, 목록이 다르면 `removals_changed`입니다. 승인된 템플릿과 패키지 요청의 승인은 제거를 허용하지 않습니다.

**다시 시작.** 마지막 보고의 `reboot_required`가 `true`일 때만 받습니다. 실행이 끝나도 자동으로 다시 시작하지 않습니다.

**작업.** `operation`은 `id`, `resident_id`, `kind`(`check`/`run`/`reboot`), `status`(`working`/`succeeded`/`partial`/`failed`/`cancelled`), `step`(`queued`/`starting`/`running`), `phase`, `error_code`, `cancel_requested`, `request`, `actor`, `created_at`, `started_at`, `finished_at`, `report`를 포함합니다. `report`는 끝난 뒤에 채워지며 `os`, `kernel`, `totals`, `steps`, `warnings`, `gpu`, `gpu_before`, `reboot_required`를 담습니다. 상세 응답은 여기에 `pending`, `changed`, `plan`, `removals`, `blocked`, `unknown`, `space_kib`, `log`를 더합니다. 목록은 종류별로 최대 1,000개이고 전체 개수는 `totals`에 있습니다. `log`는 마지막 16 KiB이며 제어 문자와 저장소 URL의 로그인 정보를 지웁니다.

`phase`는 `queued`, `prepare`, `refresh`, `waiting_lock`, `plan`, `download`, `upgrade`, `install`, `finish`, `reboot`입니다. `status`가 `working`인 동안 GET으로 진행을 확인하세요. `working`이면서 `error_code`가 있으면 게스트와 연결하지 못했거나 오래 걸리는 것이며, 워커가 계속 다시 확인합니다.

| 시점 | `gpu_resident_packages_` 접두사의 코드 |
|---|---|
| 접수 거부 | `account`, `not_ready`, `in_progress`, `volume_busy`, `volumes_borrowed`, `volumes_shared`, `confirmation`, `check_required`, `nothing_requested`, `removal_required`, `removals_changed`, `template_required`, `template_changed`, `template_unsupported`, `reboot_not_required` |
| 진행 중 | `unreachable`, `reply_invalid`, `slow` |
| 결과 | `cancelled`, `interrupted`, `state_lost`, `dpkg_interrupted`, `dpkg_failed`, `locked`, `disk_space`, `download_failed`, `refresh_incomplete`, `unauthenticated`, `dependencies`, `held_changed`, `downgrade`, `package_unknown`, `version_unknown`, `protected_package`, `protected_dependency`, `plan_changed`, `gpu_broken`, `reboot_failed`, `unsupported_os`, `unsupported_guest`, `request_invalid`, `apt_failed` |

CPU·메모리 변경 중이면 `gpu_resident_resize_in_progress`, SSH 호스트 키가 다르면 `gpu_resident_host_key_mismatch`가 나옵니다. 다른 도메인의 작업이나 없는 작업은 `404 gpu_resident_packages_not_found`입니다.

실행이나 다시 시작이 진행되는 동안 영향을 받는 예약의 `last_error_code`는 `gpu_resident_packages_running` 또는 `gpu_resident_packages_rebooting`입니다. 예약의 다른 오류를 덮어쓰지 않으며 작업이 끝나면 지웁니다.

#### 저장소 템플릿과 apt 검색

| 메서드 | 상대 경로 | 동작 |
|---|---|---|
| GET | `/templates?offset=0` | 로그인 사용자에게 템플릿별 최신 확인 버전만 반환. `items`, `next_offset`(최대 50개). |
| GET | `/templates/admin?offset=0` | 시스템 관리자에게 초안·이력과 작성/확인 주체·시각 반환. |
| GET | `/templates/prefill/docker` | 시스템 관리자에게 작성용 Docker 예제만 반환. 저장·확인·키 다운로드는 하지 않음. |
| POST | `/templates/admin[/{template_id}]` | 새 템플릿/버전 초안 작성(201). 서명 공개 키를 한 번 가져오고 지문 반환. |
| POST | `/templates/admin/{template_id}/{version}/confirm` | `{ "fingerprint": "<40자리 대문자 HEX>" }`로 최신 초안 확인. |
| GET | `/instances/{resident_id}/apt-cache?q=…&offset=0` | 패키지 이름·설명 검색. `items`에 이름, 설명, 설치·후보 버전 및 공개 출처, `next_offset`에 다음 위치를 반환. 한 페이지 30개, 질의 100자 이내. |
| POST | `/instances/{resident_id}/apt-cache/refresh` | 매니저가 `apt-get update`를 예약. `/check`와 동일한 작업 응답. |
| POST | `/source` | `{ "resident_id": "…", "source": "tpl-<UUID>", "action": "remove" }`. Afterglow가 관리한 저장소 설정만 제거. |

초안 필드: `name`, `description`, `uri`, `key_url`, `suites`, `components`, `architectures`, `releases`, `packages`. URL은 HTTPS만 허용합니다. `suites`에 `{codename}`, `architectures`에 `{arch}`를 쓸 수 있습니다. `releases`는 `ubuntu:24.04` 또는 `debian:12` 형태입니다. 서명 키 원문은 응답에 포함하지 않습니다. 최신 초안이 확인되기 전까지 기존 확인 버전은 활성 상태로 남습니다.

설치와 업데이트는 `/check`에 `resident_ids` 한 개와 `template: { "id": "…", "version": 1 }`을 보내고, `/run`에 `check_id`, `digest`, `affected_ids`를 보내는 같은 절차를 사용합니다. `/requests`로 사용자가 같은 `template`을 요청할 수 있고, 매니저가 `/requests/{request_id}/check` 후 `/approve`로 해당 버전을 확인·승인합니다. 일반 패키지와 템플릿을 함께 지정할 수 없습니다. 초안·구버전·분석 결과를 설치 권한으로 사용하지 못합니다. 버전이 바뀌었으면 `template_changed`로 거부되므로 새 미리보기나 요청이 필요합니다. `/instances/{resident_id}`에 저장소별 적용 버전이 표시됩니다.

### 예약 VPN

기본 경로: `/api/v1/gpu-reservations`. 모든 응답은 `Cache-Control: no-store`입니다. 설정 파일 요청을 뺀 모든 요청은 아래 GET과 같은 현황을 반환합니다.

| 메서드 | 상대 경로 | 요청 본문 및 권한 |
|---|---|---|
| GET | `/vpn` | 본인 예약과 본인 프로필만 반환합니다. 주소는 예약자와 도메인 매니저에게만 보입니다. |
| POST | `/vpn/gateways` | `{"resident_id":"<UUID>"}`. 예약자 또는 도메인 매니저가 게이트웨이를 만들거나 이어서 준비합니다(`202`). 실패한 게이트웨이의 교체는 매니저만 할 수 있습니다. |
| DELETE | `/vpn/gateways/{gateway_id}` | 도메인 매니저. 쓰는 인스턴스가 없거나 접속 제한을 확인할 수 없는 게이트웨이만 삭제합니다(`202`). |
| PUT | `/vpn/gateways/{gateway_id}/profile` | `{"resident_ids":["<UUID>"]}`. 접속할 인스턴스를 고릅니다(`202`, 최대 32개). 본인 예약이 있는 인스턴스만 새로 추가할 수 있습니다. |
| POST | `/vpn/gateways/{gateway_id}/profile/configuration` | 본인의 WireGuard 파일을 한 번만 반환합니다: `{"filename","config"}`. 두 번째 요청은 `409 gpu_vpn_already_issued`입니다. |
| POST | `/vpn/gateways/{gateway_id}/profile/reissue` | 이전 키를 폐기하고 새 키를 준비합니다(`202`). |
| PUT | `/resident-instances/{resident_id}/vpn` | `{"enabled":true,"ports":[8888]}`. 도메인 매니저가 공인 IP 인스턴스에도 VPN을 허용하거나 TCP 포트를 최대 10개 추가합니다. SSH(22)는 항상 포함됩니다. |

GET 응답은 `{available, private_only_available, can_manage, residents, gateways}`입니다. `private_only_available=false`이면 관리 네트워크가 설정되지 않아 `vpn_only` 등록을 받지 않습니다. `available=false`이면 Waygate가 꺼져 있거나 목적지 제한을 지원하지 않는 것이며, 예약 기능은 영향을 받지 않습니다. 게이트웨이 `state`는 `working`, `action`, `ready`, `unsupported`, `failed`, `deleting`, 프로필 `state`는 `working`, `ready`, `blocked`입니다. `residents[].required=false`이고 `enabled=false`이면 VPN 없이 접속합니다.

상주 인스턴스 추가 요청에 `"vpn_only": true`를 넣으면 예약 VPN으로만 접속하는 인스턴스를 만듭니다. 연결형(`linked`)에는 쓸 수 없습니다. Afterglow는 관리 SSH에만 쓰는 floating IP를 따로 만들며 어떤 예약 응답에도 넣지 않습니다. 이런 인스턴스의 `resident_instances[].floating_ip`는 접속할 사설 IP이고 `private_only`가 `true`입니다. 등록은 다음 경우에 거부합니다.

| 응답 | 이유 |
|---|---|
| `409 gpu_vpn_management_unconfigured` | 관리 네트워크 또는 출발지 주소가 설정되지 않음 |
| `409 gpu_vpn_management_network_unrouted` | 네트워크의 라우터가 관리 네트워크에 연결되지 않음 |
| `422 gpu_vpn_private_network_required` | 외부 네트워크를 골랐거나 네트워크를 찾을 수 없음 |
| `422 gpu_vpn_security_group_open` | 고른 보안 그룹이 VPN 밖에 SSH를 엶 |

`GET /api/v1/instances`의 주소와 프로젝트 토폴로지에서는 관리용 floating IP를 뺍니다. `GET /api/v1/networks/floating-ips`에는 남기고 `management_only: true`로 표시합니다.

`gpu_vpn_` 접두사의 주요 오류는 `waygate_disabled`, `waygate_too_old`, `waygate_unavailable`, `project_membership_required`, `reservation_required`, `network_pending`, `gateway_in_use`, `destination_policy_unsupported`, `enforcement_unconfirmed`, `profile_not_ready`, `already_issued`, `changed`입니다. 상태에만 나오는 코드는 `withdrawal_unconfirmed`, `destination_refused`, `owner_not_eligible`, `delegation_unavailable`입니다. 동작과 한계는 [예약 VPN](../reservation-vpn.md)을 참고하세요.
