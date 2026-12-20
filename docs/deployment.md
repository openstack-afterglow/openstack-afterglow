# 배포 가이드

**Language:** 한국어 · [English](en/deployment.md)

Afterglow는 Docker Compose(개발/소규모), Kubernetes(프로덕션), ArgoCD(GitOps) 세 가지 배포 방식을 지원합니다.

Kolla 표준 `reconfigure`는 Cloud Shell 또는 Manila 활성 시 toolbox CLI의 인증 설정을 각 검사보다 먼저 준비한다. 애플리케이션 이미지의 `latest` 자동 선택은 명시적 `*_image_ref`와 버전 pin이 없는 경우에만 적용되며, datastore pin과 migration 전 복구 검증은 별도로 유지한다.
Kolla 이미지 선택의 readiness 오류가 남은 controller에서 발생하면, 첫 targeted controller가 앞선 태스크에서 실패했는지 확인하고 출력에서 그 호스트의 첫 `fatal`을 찾습니다. 선택은 첫 targeted controller에서만 실행되므로 이 오류는 원래 실패의 2차 증상일 수 있습니다.
Kolla의 `afterglow_backend_workers`는 backend **호스트당** Uvicorn 프로세스 수이며 기본값은 기존과 같은 `1`이다. 양의 정수만 허용한다. 증설 전 프로세스별 DB 연결 풀·메모리·백그라운드 작업과 스트림 재연결을 검증하고, 별도 승인된 reconfigure에서 적용한다. 설정 변경만으로 운영에 반영되지 않는다. 자세한 내용은 `deploy/kolla/README.md`를 참조한다.
현재 `/api/v1/metrics`의 counter·histogram은 프로세스별이며 multiprocess collector가 없다. 워커가 여러 개면 scrape마다 다른 registry에 도달할 수 있으므로 이 지표만으로 전체 처리량이나 p95/p99를 판단하지 않는다. 워커 수 비교에는 외부 부하 생성기 또는 ingress의 요청 시간과 스트림 첫 이벤트·완료 시간을 사용한다.

## 자동 백업 시스템 계정 활성화 계획

이 기능은 source에 추가되었으며 운영에 자동 활성화하지 않는다. `[backup_system_account].enabled = false`가 기본값이다. 별도 owner 승인 전에는 계정·role·quota native 쓰기를 수행하지 않는다. 백업/스냅샷 scheduler는 더 이상 `afterglow_admin`의 tenant password scope로 대체하지 않으므로, 새 버전의 실제 예약 실행에는 아래 활성화가 필요하다. 비활성·미준비·역할 누락은 기존300초 fenced 오류/backoff로 표시한다.

### 활성화 전제

1. 모든 같은-cloud API writer를 검증된 동일 버전으로 전환할 계획과 복구 지점을 준비한다. 공유 Redis primary/logical DB·persistence·failover·정책/journal 백업과 기존 `K3S_KUBECONFIG_ENCRYPTION_KEY`의 안전한 보관·복원을 확인한다. 새 operator password secret이나 SQL migration은 없다.
2. 고정 operator identity가 configured user domain에서 전용 user 생성·옵션/활성/password 복구와 exact project `member` assignment의 조회/부여/회수를 수행할 수 있는지 검토한다. Cinder quota 조회/갱신 권한과 전체 프로젝트/assignment inventory 완전성도 필요하다. 운영 자격 증명이나 raw password를 출력하지 않는다.
3. 백업 COUNT quota·각 볼륨의 보존 tier 합계·Ceph backup driver/가용 공간·실제 restore 경로를 따로 검토한다. `backup_gigabytes`3배 규칙은 count나 저장소 가용성·복구 성공을 보장하지 않는다.

### 읽기 전용 검토

설정과 암호화 키가 있는 backend 실행 환경에서 다음 명령만 실행한다.

```sh
uv run python scripts/backup_system_account.py --report
```

명령은 Redis/native 조회만 하고 dispatcher 참여·status 저장·password 생성·Keystone/Cinder 쓰기를 하지 않는다. 같은 보고서는 human system-admin 전용 `GET /api/v1/admin/backup-system-account/report`, 현재 safe 상태는 `GET /api/v1/admin/backup-system-account`에서 읽는다. `complete=false`는 inventory/authority 관측 실패이며 빈 변경 목록을 승인 근거로 삼지 않는다.

DMSLAB와 같은 fake에서 `gigabytes=10868`, `backup_gigabytes=1000`, 정책1개·시스템 계정 부재를 입력하면 전용 account/options 생성, 해당 프로젝트 `member` 부여, backup capacity `1000→32604`가 의도한 변경으로 나온다. 전체 실제 보고서를 검토해야 하며 이 예시는 운영 실행 결과가 아니다.

### 승인 뒤 적용 순서

1. Owner가 읽기 전용 전체 보고서의 account·role·**모든 프로젝트 quota** 변경을 명시 승인한다. 수동 native `backup_gigabytes` 값은 활성 reconciler가 다시 덮어쓴다.
2. 별도 승인된 배포 절차로 모든 API의 같은 effective 설정에서 `[backup_system_account].enabled = true`를 적용하고 재시작한다. K8s/Kolla/Helm 생성 경로는 같은 flag를 전달하며 추가 secret은 만들지 않는다. 이 문서의 계획은 Kolla 실행 승인이 아니다.
3. Leader는 15초마다 리스를 확인하고 전체 검사는 유휴 시 `sweep_seconds`(기본 300초), 준비 영수증 갱신 시 최대 60초 간격으로 실행한다. 정책 registry 변경이나 유예·미완료 작업은 다음 폴에서 확인한다. 한 검사에서 실행 lease 아래 최대20개 native writes/cycle을 처리한다. 계정의 lockout/expiry/first-use 예외·MFA rules 제거, exact `member` readback, quota readback, 관리자 status와 기존 policy `last_error`를 확인한다. Password reset은 unscoped proof 실패 때만900초 최소 간격으로 수행하며 scoped401에는 reset하지 않는다.
4. 실제 target token의 project/user와 backup/snapshot owner·source·최종 상태를 확인한다. Guest/volume restore는 별도 승인된 실제 복구 시험으로 검증한다. Source/local fake 성공을 운영 예약 복구로 보고하지 않는다.

전역 `gigabytes=-1`이면 backup capacity도 `-1`이다. `gigabytes_<type>`는 전역 한도에 더하지 않고 변경하지 않는다. `backups` 개수 기본20은 유지하므로 여러 볼륨·tier 보존 합계가 이를 넘으면 native quota가 생성을 막을 수 있다.

정책이 일시 중지되어도 레코드가 남으면 role을 유지한다. 마지막 정책과 active journal이 모두 사라진 뒤300초 grace와 fresh 완전 관측을 거쳐 회수한다. 직접 Keystone 삭제·비활성·옵션/직접 역할 drift는 건강한 전체 검사 주기+bounded backlog 내에서 복구하지만 native 장애와 password backoff는 지연시킨다. Group/domain/system/inherited 등 지원하지 않는 authority drift는 fail-closed 보고하며 운영자가 exact native 원인을 검토해야 한다. 비활성화는 새 native 복구를 중지할 뿐, 이미 만든 계정·암호문·역할·backup·journal을 삭제하지 않는다.

Leader 인계에는 unique-worker work lease 외에 모든 incarnation이 공유하는90초 stable mutation lease를 사용한다.10초 token 갱신을 이전 SDK/connection drain이 끝날 때까지 유지하므로 새 leader는 이전 lease를 우회하지 않는다. Process crash/Redis partition 뒤 expiry는 in-flight native I/O 취소의 증거가 아니며 password-reset 최소 interval과 exact idempotent role/quota readback 경계를 함께 유지해야 한다.

구버전 Personal 권위 코드는 이 machine member를 허용하지 않으므로 grant를 남긴 image-only rollback은 호환되지 않는다. 활성화 전에 matching reader cohort 유지 또는 writer 정지·active journal drain·exact machine grant의 승인된 disposition을 포함한 rollback 계획을 준비한다. Flag 비활성화만으로 이전 버전의 Personal 접근 호환성이 복구되는 것은 아니다.


## 정식 release/tag 버전 규칙

새 정식 release/tag는 `1.32.1`처럼 접두사 없는 안정 `X.Y.Z`를 사용한다. 기존 `vX.Y.Z`도 version apply/check, Docker/Helm tag trigger와 operator Git tag promotion에서 호환 입력으로 허용하며 기존 불변 tag를 이동하거나 이름을 바꾸지 않는다. Package/Helm metadata는 접두사를 제외한 같은 numeric version이다. Image version tag는 실제 Git tag 이름을 보존한다(새 tag `1.32.1` → image `:1.32.1`; historical `v1.32.0` → `:v1.32.0`).

`npm run version:bump:patch`(또는 minor/major)는 metadata와 lock만 동기화하며 commit/tag를 만들지 않는다. 전체 gate·실행 smoke·dev 게시·정확한 SHA의 CI 성공을 확인한 뒤 그 SHA에 `git tag -a 1.32.1 <sha> -m '1.32.1'`과 정상 tag push를 수행한다. Tag workflow 완료 뒤 release image·`latest`의 revision/digest 및 Helm version/appVersion을 확인한다. 이 발행 성공은 운영 native/schema·cold restore·전체 writer 전환과 실제 사용자 경로 검증을 대신하지 않는다.

버전 상향 요청은 정식 발행까지 포함한다. Metadata·commit만으로 완료하지 않고 dev push·정확한 SHA의 CI·불변 numeric tag·GitHub Release·release 이미지/alias·Helm 검증까지 수행한다. 명시적인 준비 전용 요청만 예외이며, 운영 Kolla/native/schema 배포 승인을 자동으로 뜻하지 않는다.

모든 정식 GitHub Release 메시지는 한국어와 영어를 모두 포함하고, 각 언어에 **버전·배포일자(시간대 포함)·수정 및 변경 사항·지원 중단 또는 삭제된 기능**을 명시한다. 해당 항목이 없을 때는 한국어 `없음`, 영어 `None`으로 적는다. Release 게시 전 한영 양쪽의 모든 필수 항목과 실제 tag·발행일·변경 내용을 검증하며, 산출물 발행과 운영 Kolla 배포는 구분한다.

## 1.32.6 SQL106 Kolla bootstrap·운영 직접 복구

기존 Kolla bootstrap의 `create_tables()`는 모델 기반 테이블 생성과 일부 과거 opportunistic ALTER를 수행하지만 SQL106을 적용·검증하지 않았다. 1.32.6은 API 이미지에 migration manifest·SQL 파일을 포함하고, Kolla에서 `python -m scripts.bootstrap_schema`를 실행한다. 이 전용 runner는 effective DB 설정을 사용하며 schema별 MariaDB advisory lock 안에서 고정 SQL106의 manifest identity·checksum을 확인한다. 모델을 명시 등록하고 같은 연결의 `metadata.create_all`로 없는 테이블만 생성한 뒤 MCP column·type·nullable 만료·CHECK 제약을 검증한다. 기존 token 만료의 DATETIME precision0..6을 수용하고 SQL106으로 nullable DATETIME(6)로 전환한다. 이미 호환되는 schema는 SQL106을 재적용하지 않는다. 검증·잠금·DDL 실패는 bootstrap을 실패시켜 배포를 중단하며, 과거 ALTER를 재실행하거나 오류를 삼키는 legacy helper와 일반 baseline을 사용하지 않는다. Advisory lock은 해당 MariaDB server-local이며 Galera 전체 분산 lock이 아니다. Kolla의 고정 bootstrap 대상과 `run_once`를 유지한다.

SQL106의 원본 checksum은 `b7ca283cceb76d3ce4c741804e828c0073b6694f5ceb592182041151ca0d6ea6`이다. DDL은 implicit commit되므로 runner 성공이 backup/restore·writer 정지·구형 reader 호환성 검토를 대신하지 않는다. 원 DB·암호화 key·finite grant/token을 보존하고 지속 승인 issuer/reader/cleanup cohort를 맞춘다. 실패 뒤 image-only rollback이나 기존 승인 기한의 자동 연장은 하지 않는다. 당시 Afterglow role은 checkout symlink였으므로 image 발행뿐 아니라 배포서버의 해당 role source도 같은 검증된 release로 갱신해야 했다. 아래의 package-private 설치 방식으로 명시 전환한 환경은 검토된 `afterglow-kolla` source/wheel을 설치하고 등록한다. 이 문서 변경은 당시 운영 환경이 새 패키지 방식으로 전환되었다는 뜻이 아니며 sibling operator package 버전 변경도 요구하지 않는다.

**직접 복구 관측(2026-11-03 16:10:03 UTC / 2026-11-04 01:10:03 KST):** 운영1.32.5 revision `92cb744a`의 SQL106 누락에 대해 명시 승인된 native MariaDB Galera TOI 적용을 수행했다. 11개 MCP 테이블의 root-only0600 백업(`/var/backups/afterglow/mcp-before-sql106-20261103T160910Z.sql`,143009bytes, SHA256 `08dbb684cde839c4469201f3ac8f668325bb71e9058d158901e5e58a3102b865`)을 보존했다. 기존 grant5개·token52개의 원본 column row hash는 전후 같고 세 운영 API에서 새 두 column과 nullable DATETIME(6) 만료를 읽었다. 이 schema 복구는1.32.6 발행·배포나 실제 OAuth 사용자 경로 성공을 뜻하지 않는다. 새 runner의 통합 gate·정식 artifact 발행·Kolla rollout과 사용자 경로 수용은 검증 결과가 추가되기 전까지 대기 상태다.

**운영 전환 수용:** 1.32.6 정식 발행 뒤 별도 운영자의 2026-11-04 03:23–03:30 KST addon deploy가 새 SQL106 bootstrap과 전체 failed0 recap으로 종료했다. 실제 세 컨트롤러의 API/frontend/worker가 `0334564d`이고 원 DB·Redis·암호화 key fingerprint가 같으며 두 MCP 목록의 실제 인증 HTTP200을 확인했다. 제 compute reconfigure는 SSH255로 recap 미확보이며 다른 전체 deploy.exit2도 별도 미해결이다. 이미 완료된 control 전환은 중복 실행하지 않았다. 현재 compute12대 관련 containers healthy와 native OVS15개 alive/enabled는 현재 상태의 증거일 뿐 실패한 전체 deploy를 성공으로 바꾸지 않는다. UI 시각 수용은 Chrome relay 버전 불일치로 미관측이다.



## MCP 지속 OAuth 승인 전제 (source 변경, 미배포)

새 지속 승인 writer·reader·cleanup을 시작하기 전에 원래 암호화 키와 DB를 보존하고 additive SQL `106_mcp_oauth_ongoing.sql`을 적용해야 한다. 기존 finite grant는 변경하지 않으며 기존 연결은 소유자가 한 번 새로 승인해야 한다. 이전 API/worker는 새 nullable OAuth 만료와 role-ID ceiling을 해석하지 못하므로 mixed-version 배포·rollback은 안전하다고 가정하지 않는다. 운영 전 일치하는 cohort의 schema/backup·restore와 실제 Keystone의 비만료 restricted credential 발급/현재 역할 회수/삭제 정책을 별도 검증한다. 코드 변경 자체는 운영 migration·인증 정보 교체·배포를 수행하지 않는다.

공개 client의 refresh token이 장기간 유지되므로 유출 시 지속 접근 위험이 있다. 회수는 로컬 grant/epoch와 dispatch를 즉시 차단하지만 Keystone credential 삭제는 소유자의 유효한 native session과 원장 drain이 있어야 확인할 수 있다. 소유자 미복귀 또는 미정산 생성 시 remote cleanup은 대기할 수 있다. 종료 grant의 로컬 암호문 제거는 lease 조정 뒤 수행하며 expired/missing lease의 unknown 조정은 worker 종료 증거가 아니다. Unknown 원장·재전송 금지는 그대로 남긴다. 로컬 제거를 원격 삭제 성공으로 보고하거나 관리자 자격으로 대체하지 않는다.

## 네 서비스 표준 프로젝트 역할 전환 (source/local, 미배포)

Lumen·Drover·Waygate·Palimpsest와 Afterglow의 새 기본 모델은 현재 native `member` 이상이 프로젝트 리소스를 생성·관리하고 `reader`가 비밀 없는 조회/허용된 콘텐츠를 읽는 방식이다. 별도 서비스 grade/leaf 역할은 새 IAM 배정·preset에서 제외하며 기존 IDs·할당·custom/group/domain inference를 자동 삭제하지 않는다. 실제 native inference로 얻은 core member도 그대로 권위이며 임의의 legacy-root heuristic을 추가하지 않는다.

운영 활성화 전에는 네 native API/worker와 Afterglow의 matching version·현재 적용된 `policy.yaml`/`policy.d`를 함께 검토한다. Kolla는 operator 파일을 덮어쓰지 않으므로 오래된 service-role 검사나 제거된 personal-owner flag를 쓰는 custom override는 새 sample과 별도 비교해야 한다. `{}`로 보안 제약을 무조건 초기화하거나 UI만 먼저 열어 기존 native403을 숨기지 않는다. Role floor·owner/private/project·issued-role-ID/API-key scopes·MCP 명시 동의·provider executor/Trust·unknown-I/O 경계는 유지한다.

Preset 적용은 현재 시스템 관리자의 명시 작업이며 정확히 과거 관리 edge만 제거하고 native role ID·직접 할당·custom edge는 보존한다. 사용 종료된 역할 IDs가 포함된 pending 초대는 새 서버에서422를 반환하므로 표준 프로젝트 역할로 명시 재발급한다. Credential role scope를 자동 재작성하거나 기존 read-only grant를 관리 권한으로 승격하지 않는다. 전역 provider secret·통계·공유 catalog/policy·machine 작업은 genuine human system-admin 전용이다.

2026-11-03 읽기 전용 운영 관측은 세 controller의 Afterglow1.32.4/Lumen0.6.12와 전체 실행 이력 helper 부재, 실제 federated human methods `openid`/`token` 누락 분류 문제를 확인했다. Forwarded project-token 자체의 metadata는 새로 발급/관측하지 않았으며 상세 경계는 `~/.local/share/afterglow-proofs/chat-history-admin-20261103/production-openid-evidence.json`에 기록한다. 이 소스·로컬 이미지 검증은 운영403/화면이 이미 고쳐졌다는 증거가 아니다. Lumen 로컬 Pi3/4 cutover와 migration027/원래 key·SQL/PG cohort 호환성도 별도 승인·복원 qualification이 필요하며 운영 migration·native grant·서비스를 이번에 변경하지 않았다.

## MCP 혼합 프로젝트 권한·native policy preflight (source only)

전체 프로젝트 혼합 read/manage 위임과 OAuth/개인키 공통 권한 표는 신규 SQL migration을 추가하지 않으며 기존 MCP schema·원래 암호화 키·restricted credential을 보존한다. Backend의 cheap `/auth/mcp-projects`와 명시 `?preview=true` 계약 및 이를 사용하는 frontend를 맞춰 제공한다. 기존 read grant는 자동 승격하지 않으며 추가 관리 권한은 새 명시 승인/발급이 필요하다.

**운영 cutover 전 필수:** 새 K3s·Waygate adapter는 data 조회 전에 restricted application-credential token으로 native `/v1/policy/capabilities`를 평가한다. 실제 배포 Waygate에는 delegated-token 재발급403 기록이 있으며 Drover가 이 policy 요청의 restricted token을 수용하는지도 아직 검증하지 않았다. 기존 K3s 읽기가 성공한다는 사실은 이 신규 preflight의 호환성 증거가 아니다. 승인된 운영 qualification에서 exact native 버전·원래 subject/target·허용/거부 policy 응답을 먼저 확인하고, 불일치 상태에서 Afterglow만 먼저 배포하지 않는다. Browser/admin token fallback이나 policy check 제거로 숨기지 않는다.

권한 preview의 project worker3개와 native transport/policy5초 한계는 서비스별·project별 unknown 상태를 만들며 기본 membership 목록과 read 키 발급은 독립적이다. 전체35초 deadline과 SDK thread drain이 있어 큰 집합/느린 native 종료의 지연 가능성은 남는다. 정책/identity 결정이 합성인 로컬 HTTP/TLS/browser 결과는 운영 Keystone·서비스 정책·실제 grant 성공을 대신하지 않는다. 이 source 변경은 운영 배포·권한 부여·credential 재발급 승인을 포함하지 않는다.

MCP domain-origin/member preview 보완은 schema 변경이 없다. OAuth 승인 domain projection에는 configured fixed operator의 exact Keystone `get_project`/`get_domain` 권한이 필요하다. 거부/삭제/불일치/조회 장애는 null unknown으로 격리하며 all-unknown 목록을 정상 legacy 판정 증거로 쓰지 않는다. Metadata dispatch shared10초와 개별5초 이후에도 진행 중 SDK worker/authentication은 drain하며 기존 native authentication timeout이 남는다. Keystone `allow_rescope_scoped_token=false` 같은 설정에서는 scoped subject 재발급이 거부될 수 있으므로 검증된 기존 사람의 unscoped session root 전달과 실제 current scope 재사용이 필요하다. 원본이 없는 credential의 파생 거부는 그대로다. 이 수정의 synthetic SDK/HTTP/browser 검증은 운영 설정·현재 세션·정책의 성공을 대신하지 않으며 서비스별 자원 소유권/관리 범위도 유지한다.
운영 원인/완료 판정에는 `docs/testing.md`의2026-11-07 읽기 전용 관측을 따른다. 현재 policy route 존재/무인증401은 member 허용을 뜻하지 않으며 과거 Drover404·Palimpsest403이 현재도 발생한다고 단정하지 않는다. Controller1에서 scoped-rescope false 설정은 확인되지 않았다(override 없음, 설치 기본true). 실제 member 실패 원인과 복구는 미검증이다. Source 보완을 배포하면 모든 서비스 unknown이 해소된다고 약속하지 않으며, 실제 caller/native trace로 확인된 독립 호환성·거부는 해당 서비스에서 별도 처리한다.



## 리소스 정책 자동 초기화·갱신

DB가 설정된 API는 기존 dispatcher에 `resource-policy-reconciliation`을 등록합니다. 역할 획득 직후 및 매60초마다 native 권위를 읽고 DB의11개 local 정책을 재검증합니다. 올바른 ID는 그대로 두고 표시 이름만 갱신합니다. 행이 없거나 저장된 canonical AZ가 완전한 목록에서 사라진 경우에만 Compute/Cinder 각각의 유일한 사용 가능 AZ를 자동 저장합니다. 여러 후보·불완전 응답·조회 실패 또는 아직 존재하지만 일시 중단된 AZ는 기존 선택을 보존합니다. 명시적으로 지운NULL 행은 새 DB의 부재와 구분하여 다시 채우지 않습니다.

Project/network/builder flavor/share 정책의 ID는 자동 추정·교체하지 않습니다. Waygate/Drover의 remote 정책도 쓰지 않습니다. Native 조회 중 SQL session/lock을 유지하지 않고, 저장 직전 전체 row/timestamp와 service-project scope를 대조합니다. 내용이 바뀐 row는 구형 writer가 썼더라도 거부됩니다. 같은 버전 writer는 같은 값을 다시 저장해도 whole-second 후속 timestamp를 남기므로(DATETIME(0)/(6) 공통, 빠른 연속 저장의 updated_at은 실제 시각보다 앞설 수 있음) reconciler가 그 재확인을 감지합니다. **구형 writer의 동일 값 재저장은 UPDATE·timestamp를 남기지 않아 감지할 수 없습니다.** 그러면 AZ catalog가 흔들리는 동안 관리자가 방금 다시 확인한 AZ를 reconciler가 교체할 수 있습니다. 따라서 이 역할은 같은 DB의 모든 API·관리자 policy writer를 새 버전으로 전환하고 구형 writer를 drain한 뒤에만 실행하세요. 외부 직접 SQL 변경은 동기화 계약이 아닙니다. Schema migration이나 별도 환경 설정은 추가하지 않습니다.

Kolla의 기존 `seed_runtime_policies` importer도 실행 중 API와 같은 빈 정책 key를 경쟁할 수 있습니다. Importer는 정책별 SAVEPOINT 뒤 duplicate key일 때만 현재 locking read로 실제 승자를 확인하고 그 값을 보존하며 나머지 seed를 계속합니다. 다른 integrity 오류는 전체 import를 rollback합니다. Importer와 관리자 service-project 변경을 동시에 수행하지 마세요. 이 기존 parent-scope 경합은 이번 변경으로 해결하지 않았습니다.

이 갱신은 Nova/Cinder 조회와 기존 SQL 정책 갱신만 수행합니다. Flavor/VM 생성·삭제, IAM 부여, quota 변경 또는 자동 flavor 활성화를 실행하지 않습니다. 자동 flavor의 관리자 host/GPU 정책·명시 enable은 아래 별도 절을 따릅니다. 현재 대상DB를 확인하고 기존 올바른 정책과 키를 보존하며 빈 DB 문제를 이유로 다른DB 내용을 통째로 복사하지 마세요.

## Afterglow 도메인 정책·표준 flavor 자동화 (source only)

Nova 소스 수정·custom quota driver·전용 capability API·fleet qualification 파일은 필요하지 않습니다. Afterglow의 configured administrator executor가 표준 Nova flavor/spec/access·compute service/hypervisor와 Placement provider/inventory/usage API를 읽고 필요한 flavor·ACL만 변경합니다. 실제 배치는 stock Nova scheduler가 결정하며 기존 프로젝트 quota는 계속 적용됩니다. PCI passthrough/Placement reporting 등 기존 native 설정은 배포자가 유지해야 하고 이 기능이 잘못된 alias 설정을 자동 생성·수정하지 않습니다.

1. 기존 이미지·설정/키·RuntimeSetting·Keystone 정책과 복구 지점을 보존합니다. 같은 DB의 automation writer를 모두 새 버전으로 전환하고 구형 writer를 drain하기 전에는 자동화를 켜지 마세요. SQL DDL·새 migration은 없고 `compute.flavor_automation_policy` JSON key를 추가합니다. 운영 반영·정책 변경·자동 활성화는 별도 승인입니다.
2. 관리자 Flavor의 **호스트 검색**을 실행하여 실제 Nova compute/service와 Placement tree의 지원 사양을 저장합니다. 이후 down/maintenance·연결 끊김·목록 누락·축소된 관측에서도 마지막 사양을 보존합니다. 관리자가 **호스트 제거**를 확인할 때만 제외하며 존재하는 Nova compute service는 표준 disable/readback을 수행합니다. VM·service·provider를 삭제하거나 force-down하지 않습니다. 다시 포함은 카탈로그 복원이며 native maintenance enable은 운영자가 별도 판단합니다.
3. 관리자 Flavor의 **Nova PCI alias와 Placement 관측**에서 정제된 controller 설정과 사용/미매핑 provider를 따로 확인합니다. Kolla는 controller `nova-api/nova.conf`의 alias 공개 필드만 읽어 Afterglow backend에 read-only snapshot으로 제공하며, 전용 디렉터리 마운트로 config-only snapshot 교체도 실행 중 backend에 반영합니다. Nova 원본 설정·비밀은 mount하지 않습니다. 설정 변경 후 snapshot을 새로 생성하기 전에는 이전 관측일 수 있고 실행 중 Nova reload·모든 compute의 설정 일치는 별도 확인해야 합니다. Controller 불일치/누락은 그룹 작성에 사용할 수 없으며 Kolla 외 설치는 `/app/nova-pci-aliases/aliases.json`에 같은 정제 snapshot이 필요합니다. 장치 종류 추정은 관리자가 확인하고 신규 장치를 자동 승인하지 않습니다. GPU alias와 오디오 alias를 하나의 그룹으로 묶어도 Nova가 같은 물리 카드의 두 기능을 선택한다는 보장은 없습니다. Placement 관측은 모든 물리 PCI 장치의 완전한 목록이 아닙니다.
4. 관리자 domain pool에 승인 GPU 모델의 한도를 설정합니다(0/누락=사용 불가, -1=무제한). 해당 모델/장 수를 허용하는 도메인의 모든 enabled 프로젝트에 private flavor access가 동기화되고 새 프로젝트도 다음 pass에 반영됩니다. GPU 접근을 위해 별도 project opt-in이나 CPU/RAM domain 한도 입력은 필요하지 않습니다. 프로젝트별 추가 cap은 생성 admission용이며 flavor 공개 범위를 줄이지 않습니다.
5. 모든 automation writer를 같은 새 버전으로 전환하고 구형 writer를 중지한 뒤 자동화 상태·기존 CPU flavor/spec/ACL과 복구 지점을 검토합니다. 명시 enable/save·지금 동기화 또는 이미 활성화된60초 loop는 기존과 신규 수동 CPU flavor를 확인 후 자동 편입하고 알려진 domain 프로젝트의 private 접근을 변경할 수 있습니다. Public은 native에서 계속 공개되며 직접 Nova 요청은 Afterglow 정책을 우회합니다. GPU·PCI 또는 ownership이 불명인 수동 flavor와 확인되지 않은 ACL은 건드리지 않습니다. CPU 표준 이름 점유·baseline drift·불완전 native 응답은 conflict이며 기존 flavor를 대체하지 않습니다. 응답 불명은 자동 replay하지 말고 fresh policy/status/native readback으로 확인합니다.

자동 편입 전에 별도 Nova 관리자·외부 자동화의 같은 flavor/spec/ACL 쓰기를 중지하거나 직렬화하세요. Graph lease는 Afterglow writer만 조정하며 stock Nova에는 token/spec/ACL 조건부 CAS가 없습니다. 전송 직전·직후 재조회는 관측된 변경과 결과 불명을 식별하지만 직접 Nova 쓰기와의 원자적 경쟁 차단을 보장하지 않습니다. 구형 writer 혼용은 새 CPU claim을 이해하지 못하고 중복 flavor 생성이나 소유정보 노출을 유발할 수 있습니다.

Memory 자동 사양 확장은 GPU 없는CPU당4/8/16GiB와 신규 `mem.*` 이름을 사용하며 기존4/8GiB의 UUID/spec·`cpu.*`/`cpu.ag.*` native 이름·VM 참조를 보존합니다. 새 DDL/config는 없지만 새 writer가 지원되는16GiB-per-vCPU flavor를 추가 생성·ACL 공개할 수 있으므로 기존 automation이 enabled이면 배포 직후 쓰기가 발생할 수 있습니다. 구형 writer는16GiB shape를 모르는 탓에 publication을 회수하거나 새 `mem.*` native 이름을 drift로 판단할 수 있어 mixed-version 실행은 지원하지 않습니다. 승인된 전환은 기존 writer drain·이미지/RuntimeSetting/native snapshot 보존 뒤 같은 버전으로 수행하며 자동 enable·quota 변경·현재 source 작업의 운영 배포는 포함하지 않습니다.

직접 자원 구성은 `composer-options` 읽기와 `compositions` 명시 저장을 분리합니다. 새 frontend·API·automation writer를 같은 버전으로 전환해야 하며 구형 writer가 durable custom shape intent를 모르면 비표준 조합의 ACL/publication을 회수할 수 있습니다. 운영 적용 전 기존 native flavor/spec/ACL·RuntimeSetting·이미지·키 복구 지점과 같은 DB를 사용하는 전체 writer를 확인하고 drain하세요. 기존 RuntimeSetting JSON을 재사용하며 새 DDL/migration·자동화 자동 enable·quota 변경은 없습니다. 자동화가 이미 enabled라면 주기적 표준 생성/ACL 조정은 계속되며 사용자 명시 저장도 새 native flavor/정책상 ACL을 만들 수 있습니다.

저장 이력과 native flavor는 같은 원자적 transaction이 아닙니다. Native 요청 이후 오류·응답 불명은 생성 실패의 증거가 아니며 exact UUID·claim·native spec/ACL을 먼저 읽어 확인하고 blind replay/삭제로 복구하지 마세요. Graph lease는 협조하는 Afterglow writer만 조정하며 외부 Nova writer와 SQL/Redis/native 사이의 원자적 commit은 제공하지 않습니다. Browser 자원 초안은 이 브라우저의 actor/home/target/surface에 속하고 권한·비밀·사용 일정 동의는 저장하지 않습니다. 이 source 변경은 운영 서비스 교체·공유 DB/native 쓰기·실제 GPU guest scheduling qualification을 수행하지 않습니다.

별도 GPU/audio alias 요청은 Nova가 같은 물리 카드의 두 기능을 함께 선택한다는 보장이 없으므로 managed GPU flavor는 GPU alias만 요청합니다. Canonical OpenStack 예시도 단일 GPU alias를 설정하고 guest에서 GPU PCI function만 확인합니다. 같은 IOMMU group의 오디오 function은 guest alias에서 제외해도 host VFIO 바인딩·group viability 검토가 필요할 수 있습니다. 기존 저장 프로필의 audio companion은 관리자 정책 화면에서 해제하고 다시 저장하세요. 이 source 변경은 기존 Nova flavor나 운영 host 설정을 자동 변경하지 않으며 실제 guest scheduling은 운영 환경에서 별도 검증해야 합니다.

Keystone `afterglow_compute_pool`은 Afterglow 정책 권위입니다. CPU/RAM 한도 부재는 추가 domain 제한 없음이며 native project quota는 여전히 검사합니다. Explicit disabled pool은 Afterglow 신규 요청을 차단하지만 직접 CLI/API나 다른 서비스를 전역 집행하지 않습니다. 동시 외부 요청까지 원자적 domain quota를 보장하지 않으며 Placement allocations를 직접 쓰거나 실패 작업의 allocation을 추정 삭제하지 않습니다. 일시적인 가용량 부족은 카탈로그 삭제/ACL 회수 근거가 아닙니다.

Native CPU/RAM quota가 부족한 GPU 프로젝트는 native quota 화면에서 명시 조정해야 합니다. Pool 한도/project cap PATCH는 Nova quota를 바꾸지 않습니다. Native allocation ceiling·프로젝트 quota·새 프로젝트 CPU/RAM defaults는 pool 활성/중지와 독립적으로 편집하며, 신규 프로젝트는 disabled 상태에서 defaults 적용/readback 뒤 enable합니다. 예전 writer가 pool을 이유로 CPU/RAM을 제거하던 동작은 폐기했습니다. 저장되어 있던 native ceilings/defaults도 다시 적용되므로 rollout 전 실제 값·drift를 확인하고 자동 초기화하거나 지우지 마세요.

GPU 추가 요청 기능은 별도의 additive `104_gpu_quota_requests.sql`과 manifest checksum이 필요합니다. 승인된 대상 DB의 기존 ledger·backup/restore와 선행 migration을 확인하고 요청 API를 제공하는 새 backend 전에 적용해야 합니다. SQL table은 요청·결정 이력일 뿐 quota 권위가 아닙니다. 기존 schema에서 새 queue API의 DB 오류는 실패로 표시하며 Redis/빈 목록으로 대체하지 않습니다. 현재 source 작업은 공유 또는 운영 DB에 migration을 실행하거나 API/worker를 재시작한 것이 아니며 기존 writer cutover·배포에도 별도 승인이 필요합니다.

요청 저장·검토의 SQL 응답이 끊기거나 timeout되면 기록이 없다고 가정하지 않습니다. 새 목록에서 정확한 요청과 결정을 확인하고 필요한 경우 DB 소유자가 원래 transaction 종료를 확인합니다. 자동으로 같은 요청을 재전송하거나 요청 이력을 삭제해 복구하지 않습니다. 외부 Keystone 변경은 같은 lease로 직렬화되지 않으므로 수동 quota 검토 중 해당 정책을 동시에 변경하지 않는 운영 절차가 필요합니다.

Rollback은 먼저 automation을 비활성화하고 진행 중 작업·exact flavor/spec/ACL과 두 RuntimeSetting key를 보존·대조해야 합니다. 새 정책을 이해하지 못하는 old writer를 enabled automation과 혼용하지 마세요. 실제 GPU passthrough·운영 cloud 수용은 격리 HTTP/브라우저 증거와 별도입니다.
### Kolla compute-host IOMMU bootstrap (opt-in)

After the plugin installer registers its import in Kolla's stock `kolla-host.yml`, `kolla-ansible bootstrap-servers -i multinode` runs the Afterglow host setup on inventory group `compute`. It is disabled by default. Set `afterglow_iommu_enabled: true` in the targeted compute host_vars/group_vars.

The setup detects `GenuineIntel` or `AuthenticAMD` from `lscpu`, then selects matching IOMMU flags. It resolves GPU allow-lists from Kolla's `nova_pci_passthrough_whitelist` variable and Nova override sources under `node_custom_config` in Kolla merge order. Only PCI Display Controller (`0x03`) and Processing Accelerator (`0x12`) functions are treated as GPUs; a Nova alias alone is not a host device allow-list.

For each selected GPU slot, it includes all functions with the same `domain:bus:slot`, then writes their `vendor:device:subvendor:subdevice` entries to `vfio-pci.ids`, modprobe configuration, and boot arguments. The subsystem pair lets a host with two cards of the same vendor/device ID bind only the approved one. If an entry still matches a PCI function outside the Nova-selected set, bootstrap stops before modifying host files instead of binding an unapproved device. Existing `vfio-pci.ids` in `GRUB_CMDLINE_LINUX` and `GRUB_CMDLINE_LINUX_DEFAULT` are replaced by one current value, and other `/etc/modprobe.d` files that set `vfio-pci` `ids=` are neutralized with a backup so no stale value competes on the kernel command line. A `--check --diff` run previews all edits without changing the host.

Debian-family hosts update GRUB and initramfs; RedHat-family hosts update boot entries with `grubby` and rebuild initramfs with `dracut`. VFIO modules are included in initramfs and configured for module loading. Bootstrap never reboots; all settings take effect at the next operator-planned reboot. Initramfs rebuilding is required so VFIO IDs can claim devices before native GPU drivers.

This automates same-slot GPU functions only. It does not take over unrelated devices sharing an IOMMU group. Inspect group membership and host driver state after reboot: an unrelated group member still bound to a native driver may make VFIO assignment fail. This source change does not execute bootstrap or prove guest passthrough.


### 로컬 Compose PCI snapshot 연결

개발 backend는 루트 `nova-pci-aliases/`를 `/app/nova-pci-aliases/`에 read-only로 mount합니다. 원본 Nova 설정을 복사하지 말고 `deploy/kolla/ansible/roles/afterglow/files/snapshot_nova_pci_aliases.py`의 collect/aggregate 절차로 모든 authoritative controller의 공개 alias만 정제하여 `aliases.json`으로 저장하세요. Controller 전체의 동일한 관측이어야 ready이며, 빈 디렉터리·불완전 snapshot은 그대로 unavailable입니다. Directory mount이므로 이후 snapshot의 원자적 교체는 backend 재기동 없이 읽힙니다.

Snapshot의 `observed_at`은 수집 시각이 아니라 controller `nova.conf`의 수정 시각입니다. 설정이 바뀌지 않으면 새로 수집해도 같은 값이므로 최신 수집 여부와 혼동하지 마세요. 로컬 backend의 enabled 60초 자동화 loop는 공유 Nova에 flavor를 계속 기록하며, 이후 도메인 GPU 한도를 설정하면 해당 도메인 프로젝트에 private ACL이 부여됩니다.

최초 mount 적용은 개발 Compose의 backend만 `--no-deps`로 재생성합니다. 먼저 실제 container의 DB URL·key·image·mount·port를 보존하고 **같은 실행기 환경**에서 render/apply하며 기존의 명시 DB override를 유지하세요. 준비된 env-file만 재사용해도 현재 container와 DB 목적지가 달라질 수 있습니다. 이 작업을 이유로 migration/bootstrap·형제 worker 또는 Kolla 배포를 실행하지 않습니다.

`compute_pool_gpu_accounting_unqualified`는 도메인 프로젝트의 기존 PCI 사용량에 승인된 GPU/companion 분류가 없다는 뜻입니다. Snapshot 연결만으로 승인이 되지 않습니다. 기존 native flavor의 정확한 alias·per-GPU 수량·extra specs와 controller 관측을 대조하여 GPU 그룹을 승인한 뒤 풀을 다시 조회하세요. Enabled 자동화는 승인 직후 다음 pass에서 GPU flavor/ACL을 변경할 수 있으므로 기존 native snapshot과 writer 상태를 먼저 확인합니다. 도메인 GPU 숫자·활성화는 별도 관리 결정이며 복구 과정에서 임의로 설정하지 않습니다.


## 생성용 flavor 사전 관측

DB가 설정된 새 backend는 기존 dispatcher에 read-only `flavor-discovery` 역할을 등록합니다. 역할 소유자는 각 pass 완료 후10초를 기다리며 configured administrator의 Nova 카탈로그·호스트/AZ/aggregate와 Placement shape를 한 번씩 관측해 Redis에 저장합니다. 이 역할은 flavor·ACL·quota·VM·SQL 정책을 변경하지 않으며 `managed-flavor-reconciliation`과 다른 역할입니다. 새 SQL migration이나 환경 설정 필드는 없습니다.

생성용 목록은 metadata90초·capacity30초의 최대 나이를 적용하고 현재 native target visibility/ACL·프로젝트 quota/domain pool을 다시 확인합니다. 관측이 없거나 만료되면 동기 전체 수집으로 요청을 붙잡지 않고 capacity를 미확인으로 표시합니다. 새로 native에 보이는 flavor가 metadata에 없으면 카탈로그만 fresh fallback하며, 해당 shape도 관측되지 않았다면 capacity는 미확인입니다. 여러 backend는 동일 cloud/region/interface/operator scope와 Redis를 사용해야 합니다. 원문 host 관측은 내부 저장소에만 있고 API에 노출되지 않습니다. Redis를 비워도 quota 권위는 달라지지 않지만 다음 수집까지 생성용 목록이 미확인일 수 있습니다.

기존 wildcard catalog invalidation은 새 metadata key도 지우지만 외부 native 쓰기나 다른 프로세스의 수집 완료까지 원자적으로 직렬화하지는 않습니다. 목록은 예약이 아니고 실제 create는 항상 fresh 권한·native flavor·quota·host admission으로 다시 검증합니다. 운영 rollout과 기존 writer의 같은 버전 전환·DB/키 보존은 여전히 별도 승인·검증 사항입니다.

## 인스턴스 사용 일정 운영 (source-only)

현재 source의 background scheduler는 **기본 비활성**입니다. 운영자가 `[instance_usage] scheduler_enabled = true`(Settings의 `instance_usage_scheduler_enabled`, 환경 변수 `INSTANCE_USAGE_SCHEDULER_ENABLED`)로 명시할 때만 API lifecycle에 `instance-usage-dispatch` loop를 등록합니다. False이면 background all-project census·기존 VM enrollment·만료 조치가 시작되지 않으며 metadata API/UI는 계속 사용 가능합니다. 개발 Compose는 `INSTANCE_USAGE_SCHEDULER_ENABLED: "false"`를 명시하여 공유 TOML의 true보다 우선합니다. Live admin 자격을 쓸 수 있는 local stack을 켰다는 이유로 global writer를 시작해서는 안 됩니다.

Enable은 **승인된 동일 cloud writer cohort**에서만 수행하세요. 모든 API/scheduler가 같은 Redis primary·logical DB·dispatcher namespace 및 cloud/project/server lease를 공유하고 old writer를 drain했는지 확인해야 합니다. 설정 true는 운영자의 assertion이지 runtime cohort proof가 아닙니다. SQL108은 도메인 승인 정책과 요청 이력을 추가하지만 일정·만료 동의·revision·operation state는 `afterglow_usage_*` **Nova server metadata만 정본**입니다. SQL migration·복구와 구형 writer의 승인 우회 가능성을 검증하고 API cohort를 함께 전환하기 전 수동 승인 정책을 켜지 마세요. Redis WorkDispatcher/renewable per-instance lease는 coordination일 뿐입니다. Metadata 자체에는 CAS가 없으므로 서로 다른 Redis 환경이나 비협조 native writer를 섞으면 안전한 동시성 제어가 아닙니다. Redis flush/restart를 복구 절차로 사용하지 않습니다.

도입 전 운영자 자격의 all-project native server census·실제 flavor/extra_specs 읽기와 고정 admin-project 인증·검증된 별도 exact-project target binding 및 native 쓰기 정책을 확인해야 합니다. Service credential을 임의 tenant에 password 재스코프하거나 이 기능을 위해 모든 tenant에 역할을 추가하지 않습니다. 모든 GPU,12 vCPU 이상 **또는** RAM65536 MiB 이상, 추가 지정 플레이버의 **기존 VM도 자동 enrollment 대상**입니다. 기본적으로 첫 성공적인 metadata 등록부터 한 calendar month 유예를 부여하며 생성일·배포일로 소급하지 않습니다. Partial/손상 metadata는 자동 재등록하지 않습니다. Native metadata 쓰기 권한자는 날짜를 바꾸거나 모든 prefix key를 지워 새 유예를 유발할 수 있으므로 이를 막아야 하는 환경은 native writer/policy를 별도로 제한해야 합니다. 이 기능을 CLI까지 강제하는 Nova extension으로 소개하지 않습니다.

기존 VM의 **공통 기준 시각**을 원하는 운영자는 `[instance_usage] adoption_reference_at = "2026-11-05T00:00:00Z"`처럼 timezone이 포함된 ISO datetime 문자열을 선택할 수 있습니다. Settings는 `instance_usage_adoption_reference_at`, 환경 변수는 `INSTANCE_USAGE_ADOPTION_REFERENCE_AT`, Helm은 `instanceUsage.adoptionReferenceAt`입니다. 빈 문자열(기본값)은 VM별 등록 시각부터 한 달을 유지하며 환경 변수의 명시적 빈 값도 TOML 기준을 해제합니다. 값이 있으면 모든 신규 adoption의 종료일은 **UTC 기준 시각 + 정확히 한 calendar month**(월말 보정)입니다. 예시의 공통 종료일은 `2026-12-05T00:00:00Z`이며 11월6일·20일에 등록해도 동일합니다. `starts_at`은 실제 등록 시각으로 보존합니다. 등록 시각 + 한 달과 min을 취하지 않으므로 미래 기준을 선택하면 등록 이후 한 달보다 긴 초기 유예가 될 수 있습니다.

잘못된/naive datetime은 설정 로딩에서 실패합니다. Calendar overflow 또는 계산한 종료일이 실제 등록 시각 **이하**이면 해당 VM은 metadata·볼륨 flag·shelve/stop/delete를 쓰지 않고 등록을 거부하며 scheduler cycle 경고를 남깁니다. 즉 이미 만료된 일정을 만들어 다음 tick에 즉시 shelve하지 않습니다. 공통 종료일 뒤 발견된 미등록 VM도 자동 등록되지 않으므로 운영자가 영향 inventory를 재평가한 뒤 새 기준이나 빈 값을 명시해야 합니다. 모든 same-cloud writer에 동일한 기준을 배포하고 구형 writer를 drain하세요. 기준을 변경하거나 해제해도 이미 저장된 Nova 일정·revision을 일괄 재설정하지 않으며 기존 일정의 만료 처리는 계속됩니다. 생성 시 명시하는 일정과 연장 승인 정책에는 이 adoption 설정을 적용하지 않습니다. 이 옵션 자체는 scheduler를 켜거나 운영 rollout을 승인하지 않습니다.

공통 기준은 **유한한 adoption window**로 운영하세요. 종료일 뒤에도 설정을 그대로 두면 CLI/Horizon 등 Afterglow 밖에서 만든 대상 VM이나 `afterglow_usage_*` 전체 key가 지워진 VM은 **일정 없이 미등록 상태로 남아 자동 만료 처리를 받지 않습니다**. Scheduler warning을 확인하고 영향 inventory를 검토한 뒤 기준을 비워 VM별 유예로 되돌리거나 새 기준을 의도적으로 선택해야 합니다. `get_settings()`는 프로세스별 cache이므로 파일만 수정해도 live reload되지 않습니다. 새 설정을 모든 same-cloud API/scheduler writer에 일치시킨 후 승인된 cohort 전체 재시작·cutover 절차를 수행하세요. Tick 시작 후 지연된 native 조회나 metadata preflight 중 공통 종료일이 지나도 새 만료 일정을 전송하지 않도록 전송 직전 현재 시각을 다시 확인합니다. 유효한 unquoted TOML offset datetime도 지원하지만 날짜만/naive datetime은 허용하지 않습니다.

활성화한 scheduler의 주기는 약60초이며 재시작 뒤 native metadata에서 연체/진행 중 작업을 다시 관찰합니다. 정확한 종료 시각 실행·즉시 compute 반환·알림 전달 SLA가 아닙니다. 기본 shelve→offload의 완료는 `SHELVED_OFFLOADED` readback으로 판단합니다. 선택 delete는 실행 중인 VM을 stop한 뒤 정지·소유권·attachment를 확인하고 일반 Nova DELETE를 제출합니다. **Nova microversion2.85 attachment flag 지원**과 exact-project Cinder 소유권·단독 attachment 읽기가 필요합니다. 기본 keep은 root/data 모두 `delete_on_termination=false`로 확인하므로 기존 true flag도 재설정합니다. 명시 동의는 검증된 연결 볼륨(소비자 소유의 단독 lower clone 포함)에만 적용하며 backups/snapshots/Manila/published source images·snapshots/보호된 source artifact는 지우지 않습니다. Unknown/multiattach/foreign attachment면 fail-closed합니다.

관리형 Palimpsest/Union 삭제는 기존 resource/consume ledger·정확한 grant/health/server/port receipt로 전용 credential·접근 규칙·네트워크 자원을 정리하고 보존 disk tombstone을 유지합니다. 보존 lower 및 overlay upper 모두 immutable source 참조를 pin하므로 모든 kept managed disk가 native 부재로 확인되기 전에는 source 참조를 해제하지 않습니다. SQL에 날짜나 schedule authority를 복제하지 않습니다. Metadata-only 전용 grant/health는 quiescent delete-requested 단계에서 DELETE 전에 회수하고, 기존 resource ledger 정리는 native server404 뒤 관찰합니다. Old reclaimer가 retained disk/진행 중 cleanup receipt를 무시하지 않도록 **matching API·scheduler·managed cleanup/reclaimer source를 함께 전환하고 old writer를 drain**해야 합니다. Legacy name-only CephX/정확한 server binding 없는 health receipt는 stop 전 오류로 차단합니다. 과거 receipt를 임의 생성하거나 resource ledger를 지워 차단을 우회하지 마세요.

Native mutation은 redirect/reauth/connect/status retry 없이 호출하며 force·추정 rollback·불명 POST/DELETE replay를 하지 않습니다. Native403/409·502·응답 유실·`*_requested`/`unknown`에서는 metadata의 revision/state/last_error, exact native status/task, attachment flags와 managed resource receipt를 대조해 수동 조정합니다. 요청 거부처럼 보이는 응답도 이미 기록한 intent를 자동 해제할 근거가 아닙니다. Schedule 연장은 미래 날짜·사유·최신 revision을 요구하고 **자동 start/unshelve하지 않습니다**. 이미 offload된(`SHELVED_OFFLOADED`) 서버는 Nova가 metadata 쓰기를 거부하므로 연장이 `deferred` 의도로만 저장되고, 소유자가 unshelve하면 복원이 ACTIVE로 확인된 뒤 연장이 적용됩니다. 복원이 실패하면(예: GPU PCI 그룹 `not viable`, `No valid host`) 의도는 `deferred`로 남고 일정은 바뀌지 않습니다. GPU flavor는 GPU와 audio PCI alias를 따로 요청하므로 두 카드가 있는 호스트에서 서로 다른 IOMMU 그룹의 장치가 배정되면 다음 VM이 시작되지 않을 수 있습니다. 알림 inventory 오류는0건이 아니며 in-app7/3/1일 경고·bell 외 email/push를 약속하지 않습니다.

연장 정책은 기본 자동 승인이고 도메인 manager가 수동 검토로 전환할 수 있습니다. 각 연장은 기존 종료일에서 최대 한 UTC calendar month이며 사유가 필요합니다. 승인 대기는 기존 만료를 늦추지 않습니다. `applying`/`uncertain`은 Nova와 SQL의 실제 결과를 확인하기 전 재전송하거나 성공으로 처리하지 마세요. SQL 정책 저장소 장애는 fail-closed입니다. 현재 source 검증만으로 실제 운영 Nova의 fixed-admin executor 권한이나 SQL108 적용·양방향 호환성을 보장하지 않습니다.

Afterglow 1.33.0은 SQL `111-instance-usage-approval`로 기존 연장 요청에 `approval VARCHAR(16) NOT NULL DEFAULT 'domain'`을 추가합니다. 기존 행을 시스템 요청으로 재분류하지 않습니다. 운영 DB의 실제 컬럼·정의와 복구 지점을 확인하고, 구형 검토 writer가 새 `system` 요청을 처리하지 못하도록 새 API cohort가 준비되기 전 승인 쓰기를 열지 않습니다. Kolla의 canonical bootstrap은 검증된 SQL 111을 상태에 따라 적용하지만, 공유 writer 검토·복구 검증이나 실제 승인 경로 smoke를 대체하지 않습니다. 롤백 시 기존 열을 삭제하거나 시스템 요청을 도메인 요청으로 바꾸지 않습니다.

운영1.32.8에서 enable 후에도 미등록이면 native cycle 로그를 먼저 구분하세요. `get_admin_connection_for_project`→`_prove_project`의 Keystone401은 설정 미반영과 다르며, source는 기존 governance와 같은 fixed-admin executor/target binding으로 수정합니다. 고정 관리자 인증과 exact VM GET 성공은 비밀번호 오류와 구분하는 읽기 증거일 뿐 metadata 쓰기 권한·운영 적용 완료의 증거가 아닙니다. 수정 release의 모든 writer와 cleanup 경로를 함께 검증·전환하고 기존 만료 일정의 영향도 먼저 확인합니다. 날짜 수동 삽입, 기존 metadata 삭제/초기화, 예외 무시·role 확대를 우회 조치로 사용하지 마세요.

이 절은 local source 계약이며 운영 적용·실제 cloud acceptance를 기록하지 않습니다. 승인된 DMSLab 배포는 아래 기존 **compute 전체 → control 전체**의 두 native Kolla reconfigure 명령과 사전 복구/공유 writer 조건을 그대로 따릅니다. 개별 controller 제한·임의 option/timeout·명령 성공만으로 대체하지 않고 대상별 image digest/health/readiness·인증 경로와 실제 schedule/volume 안전 동작을 별도 확인해야 합니다. 이 문서 갱신은 배포나 cloud 작업을 수행하지 않습니다.

## Domain manager workspace cutover (source only)

다중 프로젝트 invitation은 새 요청 `{email,projects:[{project_id,role_ids}]}`와 `kind=invitation_multi`의 기존 JSON column을 사용한다. DDL/migration은 없고 기존 `invitation` row·grant journal은 보존하지만 구형 exact-kind reader는 새 링크를 처리하지 못한다. Old/new API·worker·frontend를 섞은 rollout을 호환 완료로 간주하지 않는다. 승인된 배포에서는 먼저 현재 cohort/source·schema·원래 key와 SQL/Redis 복구 지점을 확인하고 old writers를 drain한 뒤 matching reader/frontend를 함께 전환한다. 운영 snapshot 기반 양방향 writer/복구 qualification은 이 로컬 source 검증에서 수행하지 않았다. 기존 row를 새 kind로 일괄 backfill하거나 old writer에 새 JSON을 읽히도록 marker를 제거하지 않는다.

새 domain eviction은 native 계정·리소스를 삭제하지 않으며 owner/manager·current-home·다른 scope 공유 group은 차단한다. 운영 IAM·provider policy를 자동 갱신하지 않는다. Domain forecast에는 operator 연결의 exact-project Nova simple-tenant-usage2.39 조회 권한과 완전한 과거 window가 필요하다. 미지원·거부·관측 불명은 화면에 그대로 남으며 조회 성공만으로 운영 capacity prediction을 보장하지 않는다.

## 관리자 Swift inventory 선행 조건

관리자 전체 계정 조회에는 RGW의 account-in-URL 지원과 `/swift/v1/AUTH_<executor-project>` 형태의 실제 object-store endpoint가 필요하다. Kolla의 `ceph_rgw_swift_account_in_url`은 Ceph-side `rgw_swift_account_in_url`과 일치해야 한다. Bare `/swift/v1` endpoint에 임의로 account suffix를 붙이거나401/403을 빈 계정으로 추정하지 않는다. Executor의 Keystone `admin` 역할·system-admin UI 권위가 RGW의 모든 프로젝트 읽기 권한을 보장하지 않는다. 실제 native 정책/허용 role과 계정별 GET/HEAD를 별도로 확인하고, 권한 확대나 RGW 설정 변경은 별도 승인한다.

2026-10-25 read-only 점검에서는 배포서버 `/etc/kolla/globals.yml`의 flag가 `yes`, local fixed executor catalog가 `/swift/v1/AUTH_<actual project>`였다. 동일 토큰으로 enabled57계정 HEAD에서 executor204·foreign29개204·27개403이 관찰됐다. 새 API는 이403을 unavailable로 보고 readable inventory는 유지하며 전체 합계를 만들지 않는다. Ceph daemon의 `rgw_keystone_accepted_admin_roles` 실제 effective 값은 storage-hop host-key 검증 차단으로 확인하지 못했다. Host-key 검증을 끄거나 roles/config/스토리지를 변경하지 않았다. 이 읽기 증거는 기존 운영 frontend의 오류가 해결됐다는 배포 증거가 아니다.

## 기존 native ephemeral OIDC mapping 연결

Kolla의 native mapping/handler가 정본이다. 이미 운영 중인 schema-2.0 ephemeral mapping을 local-user/stable-sub 규칙으로 되돌리지 않는다. Exact provider의 `[auth.providers.<key>.native_mapping]`에 `mode="ephemeral"`, `mapping_id`, Accounts/Personal domain IDs를 지정해 기존 배포 어댑터의 동작을 소스 경로로 연결한다. Kolla 배포(1.32.15 이상)의 canonical `sha256`은 `keystone_identity_mappings` 원본 파일의 `{schema_version,rules}` JSON SHA-256으로 유도하며, 운영 설정에 명시하면 그 값과 같아야 한다. 다르면 genconfig가 실패한다. 재기동 전 precheck가 live Keystone mapping digest를 같은 값과 대조한다. Client/issuer/IdP/protocol/token type은 같은 registry 항목에서 계속 고정한다. Mapping ID만 같거나 runtime rules 파일의 bytes hash가 같은 것으로 수용하지 않으며 `{schema_version,rules}` 전체 canonical JSON SHA-256이 일치해야 한다. 설정 예시와 K8s ConfigMap 생성도 이 nested block을 보존한다. Secret은 기존 Secret 경로에 둔다.

Version-bound operator module mount가 있는 배포는 새 이미지가 해당 동작을 포함하는지 검증한 뒤 기존 manifest/base hashes와 비교해 명시적으로 이관해야 한다. Overlay를 새 이미지 위에 무조건 유지하거나 native mapping을 변경해 validator를 우회하지 않는다. 원래 계정/암호/프로젝트/grant와 Personal receipt/history는 보존한다. 이 source 통합은 새 migration이나 운영 IAM 일괄 변경을 요구하지 않는다. 실제 신규 SSO의 native provisioning/metadata writes는 승인된 사용자 로그인에서만 수행하며 synthetic callback proof와 구분한다. 기존 어댑터가 지원하지 않는 다른 provider/Default 버튼을 같은 trust로 자동 확대하지 않는다.

## Account-entry and signup visibility cutover (1.30.23–1.30.24)

Changed enrollment readers require manifest-owned101 before startup; create_tables/bootstrap does not add a column to an existing enrollment_policy table. Qualify encrypted SQL/Redis restore with original keys/engine and drain old native/local writers before that additive schema step. Add only non-null default-true public_signup_button_visible, preserving absent policy row, admission, approval, quotas and revision. Source0.23/candidate ORM compatibility was verified;0.24 changes only the worker dependency environment and introduces no further schema operation.

System administrators control global public-email admission and signup-link visibility independently. Persisted enrollment policy overrides [auth] fallback; hiding a link is not an email/OIDC admission switch. Saved domain-manager signup/host policy only narrows new organization autojoin under operator provider rules; it cannot expand trusted issuers or edit global display policy. Production enables verified-email signup while an unchanged local fallback may remain disabled until an explicit policy save.

Only transfer the approved DMSLab organization provider/selectors/autojoin rules, never whole private local configuration or unrelated Default providers. Issuer DNS must resolve to public HTTPS endpoints under the unchanged SSRF/TLS checks. Public authorize/sign-in handoff and configured production callback are not completed human callback, native identity exchange or mailbox delivery proof.

Worker images must include FastAPI0.136.3 because existing shared Keystone factories raise HTTPException in the real Trove scheduler. Do not disable that scheduler or swallow import errors; exercise the minimal worker image with real Redis membership and inspect Docker stdout AND stderr. Preserve fixed executor/native credentials and every non-target service, then use the complete native inventory from deployment server172.30.0.50, cwd /etc/kolla, standard Afterglow-only pull/prechecks/reconfigure without --limit. The final1.30.24 full-fleet acceptance and explicit human boundaries are in docs/testing.md.

## Lumen provider account cutover (unpublished source)

Afterglow's account/credential administrator panel requires the matching Lumen native admin API, endpoint-owned account schema and private converter companion. The unpublished `027_provider_account_credentials.sql` is a **non-additive credential cutover**, not a safe mixed-writer expansion. Before any promotion, reconcile its migration number/identity with published0.6.9's `027-kubernetes-sandboxes` and the separately repaired shared schema; do not edit applied SQL/checksums or replay027. Only an approved reconciled migration plan may proceed after closing new native/compat/media/realtime/Batch and credential/auth admission, draining HTTP/SSE/WS/durable/auxiliary work, and stopping every old API/online/batch worker/controller writer. Preserve unknown holds, provider-start intent, completed checkpoints and usage identity; never replay uncertain work through a new key or converter. Take a stopped-writer MariaDB/PostgreSQL backup and prove isolated restore with original encryption keys, engine/sql_mode and manifest/checksums. Preserve existing `.env`, private settings, DB/Redis/PG URLs, CA/trust and unrelated state.

After the separate migration-ID/schema reconciliation above is reviewed, run that matching Lumen migration plan and repeat its validation before starting compatible API/workers/controller. The unpublished account027's intended effects are to copy legacy inline material/generation to default account/credential rows, retire endpoint inference secrets, bind credential auth attempts and add backend/allocation identity; this describes source semantics and is not an instruction to replay an applied027 against the repaired shared database. Billing administrator keys stay inference-separated and historical anonymous usage is not backfilled to a fictitious account. The Python wheel does not install a native Go binary: source/wheel services need the current `runtime/bifrost` Go1.27.3 build installed via `BIFROST_EXECUTABLE`/PATH; canonical Lumen runtime images include the matching pinned binary. Qualify version/platform/authenticated single-attempt readiness, worker claims and synthetic selected-key/unknown/one-debit paths before opening the BFF panel. Legacy unstarted snapshots without a full selected reference need explicit current-authority re-admission, never automatic fallback; already submitted/unknown calls are not blindly re-admitted.

Do not roll old/new writers or expose a new account UI against an old Lumen API. Deploy the compatible BFF/frontend only after native account/auth routes are available; retain provider-subtree no-store and transient secret handling. Device OAuth protocol support is not permission for public multi-user consumer-subscription pooling. No Afterglow DB migration or duplicate provider secret/billing database is introduced by this UI.

The2026-10-26 source UI removes the silent legacy single-key replacement surface: provider settings always offers pool management, while missing native account APIs are explicitly unavailable and do not permit pool writes. A read-only inspection of the local0.6.9 module confirmed no selection-policy DTO or account/probe routes; UI source alone cannot make that runtime support pools. Per-key relay history additionally requires matching native receipt capture/private converter headers plus settled-ledger reader; historical rows without receipts remain unknown. These changes introduce no new schema migration here and do not authorize sharedDB reconciliation, image replacement or a provider call.

Rollback closes admission/drains again and uses a qualified image/schema pair or the complete stopped-writer pre-cutover MariaDB/PostgreSQL backup plus original keys/config and old service set. Old endpoint secret columns have been retired: old code on the new schema is not a safe rollback. Reconcile all post-cutover unknown/provider/ledger effects before restoring; no reverse DDL, migration-ledger deletion, volume deletion or inferred provider replay. See sibling Lumen `docs/operations.md` section “Private provider runtime and migration027 cutover” for the canonical procedure and `docs/testing.md` here for incomplete acceptance. This is a runbook, not publication/deployment/real-provider/cloud proof.

### Shared-DB compatibility phase (2026-10-22, local only)

The local development stack and the Kolla-deployed Lumen share one MariaDB (`lumen_kolla`). A local `docker compose up --build` from the development checkout applied `027` while Kolla still ran `0.6.9` (`6ca10eed`), which is the unsupported old/new writer mix described above. 027 had cleared the provider-row credential columns that `0.6.9` reads and replaced the `llm_provider_auth_attempts` primary key. The recovery was a bounded compatibility restore, not a rollback: all eight Lumen writers were stopped, a post-drain backup was proven by restoring it to a matching MariaDB `10.11.19`, and three guarded statements ran with an exact all-table stage check before and after each. Provider-row credential ciphertext was copied back from the account credential rows (no decryption), the auth-attempt key was restored to `provider_id` with `credential_id` nullable and uniquely indexed, and the account/credential tables and all 28 migration-ledger rows were preserved. The six Kolla containers were restarted with identical IDs and images.

While Kolla runs `0.6.9`, keep the local Lumen on the same source revision: set `LUMEN_BUILD_CONTEXT` to an extracted copy of that exact revision. `docker compose` otherwise builds `../lumen`, whose current tree includes the account runtime and 027; an unset or wrong context can therefore start incompatible new writers or pending migrations against the shared database. An existing 027 ledger row is not permission to replay that migration or proof that the repaired legacy schema supports the new runtime. The runner rejects a missing pinned source, but it cannot detect a context that points at the wrong revision, so verify the revision before any `up`. The pinned `0.6.9` migration behavior is bounded to the measured repaired restore below. The Lumen encryption key is `LUMEN_ENCRYPTION_KEY` in the local `.env` (falling back to `AFTERGLOW_LOCAL_ENCRYPTION_KEY` when unset) and is passed to the three Lumen services, so it must equal the key Kolla uses and must not be rotated or copied to other services. Open gap: the dev Compose services all load `.env` through `env_file`, so `.env` names also appear in non-Lumen containers until that isolation decision is made.

Measured behavior of the pinned `0.6.9` migrate CLI: against a restore of the drained recovery point with the compatibility repair applied (ledger of 28 rows including the `027-provider-account-credentials` entry that `0.6.9` does not know), both the dry run and `--apply` exited 0 and left the ledger, provider and credential fingerprints and the repaired `PRIMARY KEY(provider_id)`/nullable `credential_id` unchanged. It neither failed on the unknown ledger entry nor re-applied anything, so `docker compose up -d --build` with the pinned context does not undo the repair. This was observed on a network-isolated restore, not on the shared database.

This state keeps two copies of each credential: the restored provider-row fields are authoritative for `0.6.9`, and the account/credential rows are non-authoritative snapshots. Edits made through `0.6.9` do not update the snapshots. Promoting to the account runtime therefore requires its own drain and an explicit reconciliation of the two copies; do not simply replay 027, which would copy possibly stale values back. Image rollback does not reverse this DDL. Not verified: any live provider call, OAuth flow or authenticated administrator session.


---

## 사전 요구사항

### OpenStack 서비스

| 서비스 | 필수 여부 | 용도 |
|---|---|---|
| Keystone | 필수 | 인증 |
| Nova | 필수 | VM 컴퓨트 |
| Glance | 필수 | 이미지 관리 |
| Cinder | 필수 | 블록 스토리지 |
| Neutron | 필수 | 네트워크 |
| Manila | 선택 | 공유 파일시스템 (OverlayFS 기능) |
| Octavia | 선택 | 로드밸런서 |

Ceph NFS(NFS-Ganesha)로 Manila NFS share를 제공하는 경우, `cmount_path`가 없는 예전 export가 하나라도 있으면 Ceph 20.x에서 NFS share 삭제와 접근 규칙 회수가 실패한다. DMS Lab의 전환 절차는 [Ceph NFS legacy export 전환 런북](ceph-nfs-legacy-export-migration.md)에 있다.

---

## Docker 빌드 캐시

`Dockerfile`은 오래 걸리는 설치를 애플리케이션 소스보다 먼저 수행한다. Backend/worker는 lock과 crypto manifest → 외부 의존성 → crypto 소스 설치 → 런타임 앱 순서이며, uv의 다운로드/빌드 캐시는 BuildKit cache mount에 보존한다. `backend-runtime`의 ffmpeg/QEMU/Ceph, `native-runtime`의 MariaDB/Redis, `native-cloud-runtime`의 amd64 kernel/initramfs 설치는 앱 코드 변경으로 재실행되지 않는다. Runtime은 `COPY --chown`을 사용하며 개발 backend의 writable venv 소유권 설정도 앱 복사 전에 캐시한다.

Frontend는 Bun build 의존성과 Node 운영 의존성을 각각 manifest/lock만으로 먼저 설치한다. Node의 `npm ci --omit=dev --ignore-scripts` 이후 compiled build와 runtime script를 복사하므로 화면 코드만 바뀌면 npm 설치는 캐시된다. 실제 Bun/SvelteKit 컴파일은 소스가 바뀌면 필요하며 생략하지 않는다. `.dockerignore`는 로컬 DB 파일·agent/browser 상태·graphify 산출물·frontend 로그를 빌드 컨텍스트에서 제외한다.

```bash
docker compose -f docker-compose.dev.yml --profile notion-worker build backend frontend notion-worker
docker buildx build --platform linux/amd64 --target backend --progress=plain --load -t afterglow-api:local .
```

소스만 변경한 두 번째 빌드에서 apt/uv/npm 설치 단계의 `CACHED`를 확인한다. Lock·패키지 manifest·base image나 해당 시스템 설치 명령 변경은 정상적으로 그 의존성 레이어를 무효화한다. 광역 prune/`--no-cache`는 이 비교에 사용하지 않는다. Native cloud target은 여전히 amd64 전용이며 container 안의 supervisor 실행은 실제 systemd/KVM boot 검증이 아니다. 전후 시간과 로컬 실행 범위는 [검증 기록](testing.md#docker-빌드-레이어-캐시-최적화-2026-10-18)을 따른다.

## Docker 없는 OCI-root VM 후보 (미배포)

별도 `Dockerfile` target `native-vm`은 Afterglow API·Notion worker·빌드된 SvelteKit, Node 22, MariaDB/client, Redis를 미리 설치합니다. BuildKit/Docker는 **빌드 호스트**에서만 사용하며 이미지 entrypoint는 `appuser`로 서비스 프로세스를 직접 실행합니다. 기존 Compose·Kolla 배포나 형제 Drover/Lumen/Waygate/Palimpsest Hub를 대체하지 않습니다.

```bash
docker buildx build --platform linux/amd64 --target native-vm \
  --output type=oci,dest=afterglow-native-amd64.oci.tar .
```

Linux amd64/KVM Palimpsest OCI-root의 검증된 kernel/config/packer, libvirt/KVM 권한과 **별도 승인된** 실행 호스트가 필요합니다. macOS Lima의 conventional cloud-image에 설치한 Docker Compose 앱과 다른 경로입니다. 현재 로컬 image smoke 성공은 실제 VM의 `/`·파일 소유권·retained-root persistence 증명이 아닙니다. OCI-root 부팅·인증된 OpenStack 기능은 아직 검증하지 않았으며, CI 프로젝트 member-only credential과 구체 자원 승인 전에는 신규 VM을 만들거나 관리자 자격으로 우회하지 않습니다.

런타임 계약:

- `/var/lib/afterglow` 전체를 UID 1000 소유로 영속화합니다. `credentials.json`·SQL/Redis 데이터·설정·로그를 함께 보존합니다. 초기화가 중단된 `mariadb.installing`이나 marker 없는 SQL 디렉토리는 보존하고 기동을 거부합니다. 재시도를 위해 기존 데이터를 삭제하지 않습니다.
- `/app/afterglow.conf`는 private state의 설정을 가리킵니다. 기존 설정·override는 덮어쓰지 않습니다. 처음에는 앱 암호화 키만 생성하므로 실제 Keystone URL·프로젝트·형제 서비스 설정은 운영자가 안전한 private 설정으로 제공해야 합니다. 자격을 이미지에 넣지 않습니다.
- SQL은 Unix socket만 사용하고 Redis는 암호 인증이 필요한 loopback 6379입니다. 공개할 서비스는 frontend 3080, API 8000뿐입니다. entrypoint의 `--frontend-origin`·`--api-origin`은 브라우저에서 접근하는 실제 origin을 지정합니다. 직접 외부 공개 대신 승인된 TLS ingress 또는 SSH tunnel을 사용합니다.
- HTTP `/health`·`/api/v1/health`가 모두 준비된 뒤 ready를 알립니다. 인증된 dashboard/OpenStack readiness와는 별도입니다. child 종료는 전체 실패이고 SIGTERM/SIGINT는 앱→datastore 순서로 종료합니다.
- 2026-10-02 arm64·emulated amd64 로컬 smoke는 UID 1000·cap-drop ALL·no-new-privileges에서 실제 API/frontend HTTP 200, 37개 schema table, SQL/Redis·키 보존, child 실패/복구, graceful 종료를 확인했습니다. amd64 OCI archive는 22 layers입니다. 상세 증거와 미검증 경계는 root `ARCHITECTURE.md`의 Native OCI-root VM candidate 절을 따릅니다.

### 일반 direct-Nova 디스크 (`native-cloud-vm`)

`Dockerfile --target native-cloud-vm`은 `native-vm`을 기반으로 Debian trixie kernel/initramfs, BIOS GRUB 모듈, systemd, cloud-init, sshd와 같은 supervisor를 `appuser`로 실행하는 `afterglow-native.service`를 추가합니다. guest에는 여전히 container engine이 없습니다. `--platform linux/amd64 --output type=tar`로 빌드한 뒤 Linux amd64 builder에서 root로 `scripts/export_native_cloud.py --rootfs ROOTFS.tar[.gz] --output DISK.raw --size-gib 8 --source-sha256 HEX`를 실행해 BIOS 부팅 raw 디스크와 `.sha256`·`.metadata.json` sidecar를 만듭니다. 운영 설정은 cloud-init `write_files`로 `/etc/afterglow/afterglow.conf`(0600)에 전달합니다. root prestart가 이를 한 번만 `appuser`로 `/var/lib/afterglow`에 복사하며 기존 설정은 바꾸지 않습니다. 로그인은 cloud-init `debian` 사용자와 Nova keypair로 하며, host key는 serial console에 출력됩니다.

국가 DB 경계: cloud root의 `/etc/afterglow`은 root:root `0700` cloud-init staging 디렉터리입니다. `appuser` API는 그 아래 파일을 읽을 수 없으므로 `[traffic_analytics].geoip_mmdb`를 이 경로 아래로 지정하지 마세요. 2026-10-15 OCI smoke에서 그렇게 mount한 complete MMDB는 `database_unavailable`이었습니다. Root-owned read-only `/usr/local/share/afterglow/geoip/country.mmdb`와 `TRAFFIC_ANALYTICS__GEOIP_MMDB`로 제공했을 때만 `offline_mmdb`/US·CA·KR이 확인됐습니다. 이 변경은 direct-Nova 디스크에 pinned DB를 넣거나 전달하는 경로를 추가하지 않습니다. 별도로 검토한 image/volume으로 제공하기 전에는 설정하지 않고 unconfigured로 표시합니다.

2026-10-06 SYSTEM 프로젝트 실기: 승인 baseline `ff007ed`와 native overlay(bundle `8f28a712…`)로 만든 디스크(sha256 `c8c33ab1…`)가 Nova(`cpu.2c_8g`, `ceph_hdd`)에서 직접 부팅됐습니다. systemd PID 1, `appuser` supervisor active, engine binary 없음, API/frontend HTTP 200, 37 tables, socket-only SQL·loopback-only Redis를 확인했습니다. 재부팅 뒤에도 MariaDB/Redis·Cinder data volume·CephFS marker가 유지됐고 RGW checksum 왕복도 통과했습니다. member 계정 password 로그인은 SYSTEM·member/reader·system admin 아님으로 확인했고, logout과 SYSTEM network 불변도 확인했습니다. 소유 자원은 모두 삭제하고 부재를 확인했습니다. 이 결과는 OCI root에 선언된 부팅 추가물을 더한 일반 cloud 디스크이며 protected OCI-root stage-1, untouched OCI 실행, 보안 동등성 증명이 아닙니다. 따라서 native OCI-root 변경의 task 6/7은 그대로 열려 있습니다.

## Docker Compose 배포

Compose 파일은 합쳐 쓰는 환경 overlay가 아니라 **각각 독립 실행하는 세 가지 계약**입니다. 항상 명시적인 `-f`로 선택합니다.

| 파일 | 실행 목적 | 통신·데이터 경계 |
|---|---|---|
| `docker-compose.yml` | published Afterglow frontend/backend 두 개만 실행 | Redis·DB·OpenStack·형제 서비스는 외부 설정 |
| `docker-compose.dev.yml` | 현재 Afterglow·Lumen·Waygate·Drover·Palimpsest 소스를 빌드해 개발 실행 | Compose service DNS, 기본 private local DB/cache/checkpointer; 명시한 DB URL은 외부 대상 허용 |
| `docker-compose.prod.yml` | GHCR 이미지를 pull·동기화해 운영 실행 | HAProxy TLS/LB, 일반 경로는 인증된 Keystone catalog endpoint; Palimpsest 패키지는 신뢰된 명시 URL 필수 |

Dev와 prod를 같은 project/volume에 겹쳐 실행하지 않습니다. 기존 로컬 project는 dev 전환 후에도 `afterglow-local-services`이며 데이터나 암호화 키를 다시 만들지 않습니다.

기능테스트도 `docker-compose.dev.yml`의 `test` profile을 사용합니다. `npm run test:functional`은 별도 `afterglow-test` project에서 전용 3307/5434/6380의 MariaDB/PostgreSQL/Redis 세 개만 실행하고 종료합니다. 테스트 데이터는 tmpfs이며 개발 앱·volume·키를 삭제하지 않습니다. Cloud 자격 증명 없는 테스트 단독 실행과 `--no-start`/`--keep` 사용법은 [기능테스트 가이드](testing.md#일회용-국소-기능테스트-환경-functional-lifecycle--ports)를 따릅니다.

### 1. 저장소 클론 및 설정

```bash
git clone git@github.com:openstack-afterglow/openstack-afterglow.git
cd openstack-afterglow
cp afterglow.conf.example afterglow.conf
cp .env.example .env
```

`afterglow.conf` 필수 항목 설정:

```toml
[openstack]
auth_url             = "https://keystone.example.com:5000/v3"
project_name         = "myproject"
project_domain_name  = "Default"
user_domain_name     = "Default"
region_name          = "RegionOne"

[app]
secret_key = "openssl-rand-hex-32-output"  # 반드시 32자 이상 random 값으로 변경

[nova]
default_network_id = "your-network-uuid"
```

기본 Compose backend는 `.env`를 선택적으로 읽지만 frontend에는 backend 시크릿을 주입하지 않습니다. Dev runner는 별도의 private random key를 생성·보존하며 insecure 기본 키 허용에 의존하지 않습니다. `.env.example`의 dev-only allow 플래그를 운영에 사용하지 마세요. Prod manifest는 이를 `0`으로 고정하고 실제 운영 키를 요구합니다.

### K8s·Helm 로컬 설정 편집과 생성

Python 3.11+에서 `python3 /path/to/openstack-afterglow/setup.py`를 **설정을 보관할 디렉터리**에서 실행합니다. 메뉴는 설정 편집, Kubernetes, Helm, 두 형식 생성, 취소입니다. 비밀 입력은 숨기고 마지막 저장·생성 확인 전에는 파일을 쓰지 않습니다. 없던 base만 `afterglow.conf.example`에서 초기화하며 signing key를 한 번 생성합니다. 기존 키·주석·미선택 설정·사용자 확장은 보존하고, 기존의 잘못된 키도 몰래 교체하지 않습니다.

```bash
python3 /path/to/openstack-afterglow/setup.py --non-interactive --target both \
  --config ./afterglow.conf --output-dir ./generated --namespace afterglow-dev \
  --set 'app.site_name="My cloud"' \
  --set-file openstack.password=/protected/openstack-password \
  --set-file database.url=/protected/database-url \
  --set-file k3s.kubeconfig_encryption_key=/protected/kubeconfig-key
```

`--set`은 알려진 공개 TOML 값만 받습니다. 비밀은 hidden prompt나 보호 파일의 `--set-file`로 전달하며 argv에 넣지 않습니다. 파일 입력은 마지막 줄바꿈까지 UTF-8 byte를 보존하므로 URI·단일 비밀에는 불필요한 줄바꿈을 넣지 않습니다. 생성물·base backup은 0600입니다. 모든 artifact를 먼저 준비하고 일반 쓰기 실패에는 이전 파일을 복원하지만 여러 파일의 crash-atomic commit을 보장하지는 않습니다.

병합은 base → 정렬된 nonempty sibling override와 `config.gpu.toml` → 반복 `--override`의 인자 순서입니다. `afterglow.frontend.conf`는 backend override가 아닙니다. Namespace는 namespace만 선택하며 DMSLab의 domain profile을 자동 적용하지 않습니다. 필요하면 `--override /path/to/deploy/afterglow-dev.conf`처럼 명시합니다.

출력은 `generated/k8s/`의 local-only 전체 application Kustomize tree, `generated/helm/afterglow/`의 allowlisted chart와 private `values-local.yaml`, `generated/generation.json`입니다. 설치·클러스터 생성·apply는 하지 않습니다. 실제 OpenStack/DB/Redis·공개 origins·TLS·ingress-controller/cert-manager와 활성 기능의 키는 운영자가 준비해야 합니다. Helm이 Secret을 소유할 때의 필수 DB/암호화 키 검증도 그대로 유지합니다.

`scripts/setup.sh`가 포함된 GitHub ref 게시 뒤에는 같은 workflow를 curl로 실행할 수 있습니다. 호출 shell의 `pipefail`로 첫 raw-script 다운로드 오류도 전파합니다.

```bash
set -o pipefail
curl --fail --location --show-error --silent \
  https://raw.githubusercontent.com/openstack-afterglow/openstack-afterglow/dev/scripts/setup.sh | bash
```

Entry point는 `AFTERGLOW_SETUP_REF`(기본 dev)를 한 번 SHA로 고정하고 그 전체 GitHub source bundle을 받습니다. 재현 시 raw URL과 Bash 쪽 ref를 모두 검토한 SHA로 고정하세요. Piped interactive 입력은 `/dev/tty`로 연결하며 controlling terminal이 없으면 `--non-interactive`가 필수입니다. 임시 source는 종료·signal에 정리하고 caller cwd/input은 보존합니다. 새 source의 원격 게시·실행 검증 여부는 `docs/testing.md`의 해당 기록과 구분합니다.


### 애플리케이션 진단 로그 (`DEFAULT.debug`)

```toml
[DEFAULT]
debug = false # 애플리케이션 DEBUG 진단을 켜려면 true

[logging]
log_level = "INFO" # root/dependency 기본 로그 수준; debug와 별도
```

`[DEFAULT]`와 `debug`는 대소문자를 구분합니다. TOML boolean은 따옴표 없는 소문자
`true` / `false`만 사용합니다. `debug = True` 또는 `False`는 유효한 TOML이 아니며,
설정 로더·생성기는 오류를 내고 소문자로 자동 수정하지 않습니다. 섹션이나 키가 없는
기존 설정도 그대로 사용할 수 있으며 기본값은 `false`입니다.

실제 backend 프로세스에 주입된 `DEBUG` 환경변수(예: `DEBUG=true` 또는 `DEBUG=false`)가
병합된 TOML보다 우선합니다. 따라서 `DEBUG=false`는 TOML의 `debug = true`도 끕니다.
호스트 shell에 변수를 설정하는 것만으로 컨테이너에 전달되지는 않습니다. 기본/dev Compose
backend는 `.env`를 읽지만 prod/Kolla/Kubernetes에서는 명시적으로 backend 환경에 주입해야
합니다. manifest에는 TOML을 가리는 기본 `DEBUG=false` 환경변수를 추가하지 않습니다.

`debug = true`는 `app` namespace의 애플리케이션 로그만 DEBUG로 활성화합니다.
`[logging].log_level`(또는 `LOG_LEVEL`)은 root/dependency 기본 수준을 계속 제어합니다.
OpenStack/HTTP/SDK/SQL 및 `uvicorn.access`의 보호된 logger는 WARNING 제한을 유지합니다.
출력 handler도 이 제한을 적용하므로 하위 logger가 명시적으로 DEBUG를 설정해도
전파된 낮은 수준의 wire/access record를 출력하지 않습니다.
DEBUG는 HTML traceback이나 HTTP wire dump, 인증·인가 우회, insecure 모드 또는 시크릿
출력을 허용하는 스위치가 아닙니다. 진단은 method·등록된 route template·status·duration·
outcome과 module/function/line 같은 제한된 메타데이터이며 실제 URL path 값, query,
header, body, cookie를 기록하지 않습니다. 예외는 type·각 예외의 안쪽 function/line 최대12개·
최대8개 원인 예외의 구조와 정수 HTTP status/errno만 기록합니다. `root_cause`는 확인된 마지막
원인이며 순환/개수 제한이면 null과 truncation 표식을 남깁니다. 예외 문자열·소스 줄·locals·
렌더링된 traceback/chain은 제외합니다. 민감 key와 인식된 credential 패턴은
값 전체를 `***`로 마스킹합니다. 텍스트의 민감 assignment(`key`, `cephx_key`,
`kube_config`, API key/authorization 변형, headers/body 포함)는 뒤의 나머지 텍스트도
마스킹합니다. 공백·중첩 JSON·이스케이프 따옴표·여러 줄 값의 경계는 신뢰할 수 없으므로
안전한 구조는 문자열 덤프가 아닌 제한된 extra 메타데이터에 둡니다. 호출자는 정적 event
메시지와 코드가 소유한 제한된 메타데이터만 기록해야 합니다. 문자열 패턴 마스킹은
defense-in-depth이며 모든 임의의 사용자 텍스트·객체·설정 덤프를 안전하게 만드는 보장이
아닙니다. opaque 비문자열 메시지, dict/extra key와 builtin subclass는 객체의 문자열
표현을 호출하지 않고 제외합니다. 중첩 한도를 넘는 extra 값은 마스킹되지만, 이것을
request/response 전체 덤프의 허가로 해석하지 않습니다.

API와 standalone Notion worker는 `app.utils.structured_logging`의 공통 JSON formatter/setup을
사용합니다. Runtime metadata의 `entrypoint`는 explicit `api|worker|unknown`이고 argv나 임의
환경 문자열을 복사하지 않습니다. Worker CLI 시작에서만 handler를 초기화하여 API 안에서
worker module을 import하는 도구·테스트가 기존 request diagnostics를 지우지 않게 합니다.
Pytest는 configured log directory 아래 PID별 test sink로 분리합니다. 고정 진단 reason/stage와
실제 driver integer code는 허용하되 임의 exception/SQL/parameter 원문은 추가하지 않습니다.
성공 operational probe는 ASGI final body send와 정상 반환을 확인한 뒤에만 request log를
샘플링하고 metrics는 모두 유지합니다. 실패·불완전·취소 응답은 생략하지 않습니다.

생성/배포 경로:

- `generate_k8s.py`: 병합된 `[DEFAULT].debug`를 ConfigMap의 `afterglow.conf`에
  소문자 TOML boolean으로 렌더링합니다. 생략 시 `false`를 제공합니다.
- `config2helm.py`: `[DEFAULT].debug`를 최상위 Helm `debug` boolean으로 변환합니다.
  차트 `values.yaml`의 기본값은 `false`이고 ConfigMap에 `[DEFAULT]`로 렌더링합니다.
  이전 values 파일에 키가 없어도 호환됩니다. 변환한 `logging.logLevel`, `logDirectory`,
  `maxBytes`도 ConfigMap의 `[logging]`에 렌더링되므로 DEBUG와 별개인 root 수준·파일 경로·
  회전 크기를 유지합니다. 생략 시 backend 기본값(`INFO`, `logs`, 52428800)을 사용합니다.
  Helm upgrade/ArgoCD 도구는 values를 전달하므로 별도 변환이 필요 없습니다.
- `setup.py`: Compose용 TOML과 setup K8s ConfigMap 모두 같은 renderer로
  `[DEFAULT].debug`를 보존하고, wizard의 미지정 값은 `false`입니다.
- Kolla: base에 `debug = false`를 제공합니다. private backend operator TOML에서
  `[DEFAULT]\ndebug = true`를 지정할 수 있습니다. sanitizer는 값을 보존하며 final
  Kolla overlay는 debug를 덮어쓰지 않습니다. public frontend projection에는 포함하지 않습니다.
- Compose manifest와 `scripts/local-services.mjs`는 TOML을 재직렬화하지 않고 mount/복사하므로
  변경하지 않습니다. Dev는 루트 `afterglow.conf`를 직접 mount하므로 수정 뒤 `npm run services:up`으로
  입력을 다시 전달합니다. 환경별 override에는 강제 debug 값을
  넣지 않습니다. 정적 `deploy/k8s-template/configmap.yaml`에도 기본 `false`를 제공합니다.

변경 후 해당 설정을 사용하는 프로세스를 재시작/재생성해야 합니다. 환경변수로 TOML 오류를
덮어 정상 설정처럼 취급하거나, 생성된 private 설정/로그를 시크릿과 함께 공개하지 않습니다.

로그인 진단은 `auth_operation`, 서버가 생성한 `auth_correlation`, `auth_stage`,
`auth_function`, `auth_line`, `outcome`, `duration_ms`로 연결합니다. 도메인 해석·비밀번호
교환·프로젝트 목록/토큰 교환·도메인/프로젝트/system 권한 확인·세션 저장의 시작/완료는
DEBUG, 실패는 debug를 꺼도 WARNING으로 남습니다. 인증 route가 401/403/409/503을 직접
응답하는 경우도 예외 구조를 기록하며 클라이언트 오류 응답과 no-store 정책은 바꾸지 않습니다.
실제 Keystone SDK의 `keystoneauth` namespace도 wire DEBUG 차단 대상입니다.

Dev 로그인 문제는 실제 mount인 루트 `afterglow.conf`의
`[DEFAULT] debug = true`와 컨테이너에 주입한 `DEBUG` override를 확인합니다. 파일 변경 뒤에는
프로세스 재생성이 필요하며 `npm run services:up`으로 입력을 다시 전달해 재생성합니다.
Keystone HTTP 성공과 별개로 권한 조회 단계에서 지연/실패할 수 있으므로 각 stage의 duration과
원인 구조를 확인합니다. Native Keystone client도 설정된 `openstack.interface`와 `region_name`을
사용하며 public endpoint로 조용히 바꾸지 않습니다. 권한 읽기 재사용은 한 번의 조회 안으로
제한되고 다음 호출의 revoke·group membership·disabled 상태는 native에서 다시 확인합니다.

### 의미 기반 경험 관측 v2의 전환과 보존

다음은 source의 opt-in 계약이며 운영 활성화/SQL 적용 증거가 아닙니다.

```toml
[experience]
enabled = false
anonymous_read_enabled = false
detail_retention_days = 30
aggregate_retention_days = 90
```

Detail은1–365일, aggregate는1–3650일이며 aggregate가 detail보다 짧으면 설정을 거부합니다.
공개 site config는 enabled boolean만 투영하고 private 보존·익명 열람 정책을 노출하지 않습니다.
설정 예시·K8s generator·config2helm·Helm values/configmap은 같은 계약을 생성합니다.

1. 기존 DB/key·실행 image/API/worker/frontend revision·manifest/schema·복구 지점을 먼저
   확인합니다. DB 영향 평가와 별도 운영 승인을 유지하며 private key를 새로 만들지 않습니다.
2. 승인된 격리 복원 환경에서 SQL107과 backup/restore, 기존 writer/신규 schema 및 신규
   writer/기존 schema의 제한을 확인합니다. SQL107은 업무 컬럼을 바꾸지 않는 additive
   `experience_events/catalogs/operation_links/holds/aggregates/maintenance` 여섯 테이블입니다.
3. 새 canonical `scripts/bootstrap_schema.py`는 packaged manifest/checksum으로107을
   제한하고 columns/types/PK/index/JSON guard/engine/binary collation/catalog FK를 검증합니다.
   이미 있는 비호환 테이블을 자동 수정하거나 전 migration을 replay하지 않습니다. DDL은
   implicit commit이므로 bootstrap 실패가 앞선 DDL 전체를 rollback한다는 뜻이 아닙니다.
   SQL107 pinned SHA256은 `1ce65e8130e89107a765dfec5ae3d31d431343f864e93bbf0e2e93b8fdfb8881`입니다.
4. Schema를 준비한 뒤 matching API/worker/frontend cohort와 실제 browser/API/worker 경로를
   검증합니다. 새 frontend는 off/구 cohort의 contract404·unsupported를 관측 불가로 처리하며
   업무 요청을 재실행하지 않습니다. 구 writer는 새 진단을 남기지 않습니다. 신규 enabled
   writer를107 없는 schema와 혼용하면 진단은503/누락이므로 opt-in 수용으로 인정하지 않습니다.
5. 정확한 source·권위·성능·canary·수집/열람 정책을 확인한 경우에만 enabled를 별도로 켭니다.
   익명 열람은 필요할 때만 별도 승인하며 live global-admin/unscoped gate도 유지합니다.
   끌 때는 수집을 중단할 뿐 기존 행을 지우지 않습니다. Image rollback만으로 새 진단과
   hold/catalog 보존·DDL·backups가 되돌아가지 않으며 운영 image/schema rollback은 별도 계획입니다.

삭제는 자동 scheduler가 아니라 explicit maintenance CLI입니다. 기본 dry-run이며 counts만
반환합니다. URL은 승인된 private 실행 환경에서 공급하고 shell history·출력·CI artifact에
credential을 남기지 않습니다. 다음의 `APPROVED_DIAGNOSTIC_DATABASE_URL`은 운영자가 설정한
정확한 유지보수 목적지이며 임의 기존 공유 DB를 선택하라는 예제가 아닙니다.

```bash
python scripts/retain_experiences.py --database-url "$APPROVED_DIAGNOSTIC_DATABASE_URL"
python scripts/retain_experiences.py --database-url "$APPROVED_DIAGNOSTIC_DATABASE_URL" \
  --hold "$SEGMENT_UUID" --user-id "$EXACT_USER_ID" --project-id "$EXACT_PROJECT_ID"
```

첫 명령은 삭제 후보, 둘째는 exact-owner existing segment의 hold 후보만 보여줍니다.
실제 변경은 backup·hold·목적지를 별도 확인한 뒤 같은 명령에 `--apply`를 붙여 수행합니다.
해제는 `--hold` 대신 `--release`를 사용하며 user/project를 생략하거나 지원 코드만으로
다른 owner를 추정하지 않습니다. `--batch-size`는1–2000(기본500)이고 한 호출은 bounded
batch만 처리합니다. 실패·commit 불명은 success receipt가 아니며 자동 재실행하지 않습니다.

Hold/release와 적용 삭제는 하나의 SQL maintenance row를 lock/write하여 직렬화합니다.
단일 native MariaDB 동시성 qualification과 별개로 실제 다중 Galera writer의 충돌/복구
수용이 필요합니다. Held owner/segment의 detail/link는 보존하며 참조 중 catalog는 정확한
revision/locale FK로 보호합니다. 만료 detail은 제한된 aggregate로 집계하고 orphan catalog만
삭제합니다. 이 CLI는 기존 business audit·SMTP unknown·claim journal을 삭제하지 않습니다.

Backup과 이미 내려받은 export는 원본 retention과 함께 자동 소거되지 않습니다. 운영자는
사본의 접근·보존 기한·hold·삭제를 별도로 관리하고, 복원에서는 detail/catalog/link/hold/
aggregate/maintenance 여섯 테이블의 일관성을 확인합니다. 현재 격리 native MariaDB에서 실제
hold→비보호 detail 삭제→새 DB6-table snapshot 복원·원 catalog/FK·hold readback과 구1.32.6
ORM writer/새 schema·새 API/구 schema 경계를 실행했습니다([검증 기록](testing.md#직전24시간-운영-마찰의미-기반-경험-v2-2026-11-04-sourcelocal-진행-기록)).
이는 production backup 복구·전체 Galera 동시성·운영 SQL107/수집 활성화의 증거가 아닙니다.

2026-11-05 source/local 수용은11계열 분류·현재4대표 episode·실제 worker/SMTP/SQL·추가 standalone detail 및 full-quota 경계를 포함합니다([검증 기록](testing.md#남은-운영-마찰경험-관측-경계-2026-11-05-sourcelocal)).
새 full-quota의 nullable Trove/Swift·availability와 `quotas:native-v2` 계약은 matching backend/frontend cohort로 전환하며, old fake0와 혼합 응답을 정상 native0으로 인정하지 않습니다.
이 검증 snapshot은 다른 작업의 SQL108 등을 포함하는 공유 dev이므로 그 전체를 최소 운영 진단 릴리스로 자동 채택하지 않습니다.
선택한 실제 release의 schema/manifest·원 key·복구·cohort 정합성을 따로 검증한 후 운영 승인을 받습니다.
현재 사람/native 권위 미확인·Hub legacy journal outcome unknown·controller1 실패 stage 미관측은 source green으로 해소하지 않으며 수집/보존 삭제·unknown replay·서비스 재시작을 자동 수행하지 않습니다.



### 1-b. 설정 오버라이드 (선택)

긴 옵션 섹션(GPU 디바이스 맵 등)은 별도 오버라이드 파일로 분리할 수 있습니다.  
`afterglow.conf`와 같은 디렉토리에 `afterglow.<name>.conf` 또는 `config.gpu.toml`을 두면 백엔드 기동 시 알파벳순으로 딥 머지됩니다. 브라우저 공개 projection인 `afterglow.frontend.conf`은 백엔드 오버라이드에서 제외됩니다.

**머지 규칙**: `dict`는 재귀 병합, `list`와 스칼라는 오버라이드 파일이 덮어씁니다.

```bash
# GPU 디바이스 맵 활성화 예시
cp config.gpu.toml.example config.gpu.toml
# config.gpu.toml 을 편집하여 실제 환경의 GPU PCI ID 반영
```

여러 오버라이드 파일을 동시에 사용할 수 있습니다:

```
afterglow.conf        ← 베이스 설정
config.gpu.toml       ← GPU 디바이스 맵 오버라이드 (레거시 이름도 계속 지원)
afterglow.openstack.conf  ← OpenStack 자격증명 오버라이드 (선택)
```

파일명 예시 처럼 알파벳순(`g` < `o`)으로 적용되며 뒤 파일이 앞 파일을 이깁니다.

### 브라우저 세션의 sliding 7일·최대 30일 유지 선행 조건

Source 기본 `[session] jwt_access_ttl=3600`, `jwt_refresh_ttl=604800`, `timeout_seconds=2592000`은 access 1시간, refresh 미사용 허용 7일, 최초 로그인부터 절대 최대 30일입니다. Refresh·scope 전환은 refresh 만료를 지금부터 다시 7일로 연장하지만 30일 절대 수명과 native 만료는 넘지 않습니다. 더 짧은 명시 정책은 유지하며 backend는 절대 수명을 30일로 제한합니다. 기존 private TOML/환경의 override(예: `timeout_seconds=604800` 또는 3600)는 새 기본값으로 자동 대체되지 않습니다.

Refresh JWT는 HttpOnly `afterglow_refresh` cookie(Path `/api/v1/auth`, SameSite=Strict)로만 전달됩니다. Frontend와 API가 다른 site이면 cookie가 전송되지 않으므로 같은 host(포트만 다름) 또는 first-party reverse proxy를 사용하고 `cors_origins`에 frontend origin을 둡니다. `/auth/refresh`는 `frontend_base_url`과 정확히 같은 Origin만 받으므로 이 값이 실제 브라우저 origin과 일치해야 합니다. HTTPS 운영(`AFTERGLOW_ENV=production` 또는 https `public_api_base`)에서는 Secure로 발급합니다. 이 변경을 배포한 직후 기존 브라우저 세션은 cookie가 없으므로 access 만료 시 한 번 재로그인합니다.

2026-10-31 사용자는 native 7일 정책 동시 적용을 승인했고, 2026-12-13 30일 native 정책을 승인했습니다(아래 DMS Lab 적용 기록). Protected `/etc/kolla/config/afterglow/backend/afterglow.conf`의 관련 값만 조정하고 나머지 설정·비밀을 보존합니다.

```toml
[session]
timeout_seconds = 2592000
jwt_access_ttl = 3600
jwt_refresh_ttl = 604800
```

Keystone token-auth exchange는 원래 `expires_at`을 보존하므로 native token이 1일이면 Afterglow JWT를 30일로 바꿔도 1일 뒤 로그인이 끝납니다. Kolla-Ansible 2025.2 keystone precheck는 `fernet_token_expiry`를 604800초 이하로 제한하므로 `globals.yml`에 2592000을 넣으면 실패합니다. 30일은 `globals.yml`에서 `fernet_key_rotation_interval: 86400`을 명시하고(기본값 expiry+window는 1주를 넘을 수 있고 cron 생성기가 거부함), `/etc/kolla/config/keystone.conf`(keystone과 keystone-fernet 모두에 병합되는 경로; `config/keystone/keystone.conf`는 keystone 컨테이너에만 적용)에 `[token] expiration = 2592000`과 `[fernet_tokens] max_active_keys = 34`(=ceil((2592000+172800)/86400)+2)를 함께 override합니다. `max_active_keys`를 함께 올리지 않으면 key가 먼저 폐기되어 token이 만료 전에 무효가 됩니다. 이 설정은 모든 OpenStack native token에 적용됩니다. 출처: [Kolla keystone.conf.j2](https://opendev.org/openstack/kolla-ansible/raw/branch/stable/2025.2/ansible/roles/keystone/templates/keystone.conf.j2), [precheck](https://opendev.org/openstack/kolla-ansible/raw/branch/stable/2025.2/ansible/roles/keystone/tasks/precheck.yml), [config merge](https://opendev.org/openstack/kolla-ansible/raw/branch/stable/2025.2/ansible/roles/keystone/tasks/config.yml).

Native 설정·키 repository를 먼저 보존하고 controller 전체의 key retention·동기화와 실제 token 만료를 검증합니다. Key 재생성/삭제, 서명키 교체, 세션 flush는 하지 않습니다. 기존 token에는 수명이 소급 적용되지 않으므로 새 로그인으로 검증합니다. 짧은 정책으로 rollback해도 이미 발급된 native token 만료를 자동 축소하지 않으며 별도 회수 정책이 필요합니다. 표준 배포 절차·검증 게이트를 따르고 Keystone이 포함된 승인된 native rollout을 app-only tag 성공으로 대신하지 않습니다.

Keystone 반영은 [Kolla 운영 가이드](../deploy/kolla/README.md)와 같이 controller 하나씩 `kolla-ansible reconfigure -i multinode --limit <controller> --tags keystone --skip-tags haproxy`로 진행하고, 다음 controller로 넘어가기 전에 container health와 HAProxy `UP`을 확인합니다. `--skip-tags haproxy`가 없으면 HAProxy·ProxySQL·keepalived가 함께 재생성되어 VIP가 이동할 수 있습니다. VIP를 가진 controller는 마지막에 합니다. 모든 controller를 동시에 reconfigure하면 Keystone이 함께 재시작되어 클라우드 인증이 잠시 끊깁니다. 일부 controller만 새 설정인 동안 이전 설정의 `keystone_fernet`이 key를 회전하면 key 수를 이전 `max_active_keys`로 줄여 다른 controller에 push하므로, 시작 전에 모든 controller의 `/etc/kolla/keystone-fernet/crontab`에서 회전 시각을 확인하고 다음 회전보다 충분히 앞서 끝나는 시간대에 rolling합니다. `--limit`과 `-C`를 함께 쓴 check-mode 미리보기만 Fernet guard가 실패하며, 실제 rolling 실행은 영향이 없습니다. `--limit` 없이 `-C -D`로 전체 controller를 미리 보면 변경 범위를 확인할 수 있습니다. Kolla는 매 reconfigure마다 OIDC metadata·cert·mapping을 지우고 다시 만들며, 이것은 정상 동작입니다.

**DMS Lab 적용 기록(2026-12-13).** `fernet_key_rotation_interval: 86400`은 `globals.yml` 대신 `/etc/kolla/globals.d/98-keystone-token-lifetime.yml`에 두어 rollback 대상을 한 파일로 모았고, `/etc/kolla/config/keystone.conf`를 새로 만들었습니다. 백업은 operator `/etc/kolla/.afterglow-rollout-backups/keystone-30d-20261213T095606Z`와 각 controller `/var/backups/keystone-30d-20261213T095606Z`(생성 설정 tar와 fernet key, root 0700)입니다. dms-controller1 → dms-controller3 → VIP holder dms-controller2 순서로 10:00–10:16 UTC에 적용했고 각 호스트 `failed=0`이었습니다. 호스트마다 `keystone`·`keystone_fernet`만 재생성되어 healthy·restart 0이었고, 생성 설정과 컨테이너 안 설정이 `expiration = 2592000`·`max_active_keys = 34`, fernet key 집합은 세 호스트가 같았으며, HAProxy keystone backend 6개가 모두 `UP`, VIP는 dms-controller2에 유지됐습니다. 호스트별로 발급한 시험 token은 만료가 발급 시각 +30일이었고 세 controller 모두에서 검증된 뒤 회수했습니다. 새 회전 일정은 controller1 일·수·토, controller2 월·목, controller3 화·금 00:00 UTC입니다. key 수는 매일 하나씩 늘어 약 32일 뒤 34개가 됩니다. 브라우저 로그인으로 30일 세션을 끝까지 확인하지는 않았습니다.

Refresh receipt는 rotation과 같은 Redis Lua commit에 최대30초 보관하며 exact successor·원래 수명·current native/provider authority를 다시 확인한 뒤만 같은 응답을 돌려줍니다. 구형 writer는 receipt를 발행하지 않으므로 mixed-version에서는 복구가 완전하지 않습니다. 동일 backend cohort로 전환하고 기존 Redis primary/DB·namespace·signing/encryption keys를 유지합니다. 새 SQL migration은 없습니다. 비동기 replica가 commit을 잃는 failover는 receipt로 보장하지 않습니다.

### Multi-controller JWT clock tolerance

Kolla HAProxy round-robins API requests across controllers; access and refresh JWTs may therefore be issued and verified on hosts with small clock differences. `jwt_service` permits `iat` up to 30 seconds in the future, while keeping `exp` verification strict. Larger skew remains an authentication failure and should be corrected through controller time synchronization. Access/refresh JWT rejection logs include only the exception class, never the token. This does not share session state or replace the shared Valkey Sentinel requirement.

근거: [Keystone 원래 만료 보존](https://docs.openstack.org/keystone/2025.2/_modules/keystone/auth/plugins/token.html), [Kolla Keystone 변수](https://docs.openstack.org/kolla-ansible/2025.2/reference/shared-services/keystone-guide.html), [stock retention 계산](https://opendev.org/openstack/kolla-ansible/raw/branch/stable/2025.2/ansible/roles/keystone/templates/keystone.conf.j2).

### 공통·도메인별 로그인 공급자

`afterglow.conf`의 `[auth.providers.<key>]`는 공급자 레지스트리이고 `[auth.default].allow_providers`, `[auth.domain."<canonical Keystone domain ID>"].allow_providers`는 **파일·SQL 공급자 모두의 허용 목록**입니다. GitLab.com(`gitlab_com`, `https://gitlab.com`)과 DMSLab GitLab(`dmslab_gitlab`, `https://git.dmslab.re.kr`)의 독립 client ID/secret/native IdP 및 선택적 도메인 제한 전체 예제는 [인증 API](api/auth.md#afterglowconf의-공통도메인별-로그인-방법)와 `afterglow.conf.example`을 참고하세요. 도메인 키는 `openstack domain show <name> -f value -c id`로 얻은 정확한 ID이며 표시 이름·namespace를 쓰거나 대소문자를 바꾸지 않습니다. 예제의 도메인 자리표시자는 반드시 실제 ID로 교체합니다.

- **기본은 무제한**입니다. Default의 `allow_providers` 생략은 활성 레지스트리와 해당 도메인의 eligible SQL 공급자를 모두 허용합니다. 도메인 테이블/필드 생략은 default를 상속하며, 명시적 `[]`는 그 범위의 federated provider를 전부 거부합니다. 비어 있지 않은 도메인 목록은 default를 **대체**하고 SQL 공급자도 자동 추가하지 않습니다. 비밀번호/이메일/회원가입 정책이나 SQL 행은 변경하지 않습니다.
- 항목은 bare registry key 또는 소문자·하이픈 포함 canonical SQL provider UUID이며 표시 이름이나 `cfg:` ID가 아닙니다. 명시적 목록은 최초 중복을 제외한 목록 순서, 무제한은 레지스트리 선언 순서 다음 SQL name/ID 순서입니다. 비활성 공급자는 목록에 있어도 사용할 수 없으며 SQL UUID도 도메인 소속·사용 가능 여부를 검사합니다. Resolve·authorize·callback·provider-bound session refresh에서 같은 제한을 집행합니다.
- **Breaking migration:** 옛 `[auth.default]`/`[auth.domain.*]`의 additive selector `providers`는 거부됩니다. `allow_providers`로 이전하면서 계속 허용할 SQL UUID까지 포함한 전체 대체 목록을 작성하세요. 단순 필드명 변경은 과거 common+domain 추가 의미를 보존하지 않습니다. 무제한/상속을 원하면 필드를 생략하며 `[]`를 기본값으로 쓰지 않습니다. `[auth.providers.<key>]` 레지스트리는 유지됩니다.
- 비밀은 보호된 TOML의 `client_secret` 또는 `AUTH__PROVIDERS__<대문자 공급자 키>__CLIENT_SECRET`로 주입합니다. 두 GitLab에는 `AUTH__PROVIDERS__GITLAB_COM__CLIENT_SECRET`와 `AUTH__PROVIDERS__DMSLAB_GITLAB__CLIENT_SECRET`를 별도로 사용합니다. Nested env는 해당 leaf만 덮어쓰고, 최상위 `AUTH` JSON은 auth 객체 전체를 대체합니다. 활성 공급자의 명시적 빈 secret은 오류입니다. Registry key는 소문자로 시작하는 최대32자의 소문자/숫자/단일 내부 밑줄이며 끝/연속 밑줄과 알 수 없는 참조는 거부됩니다.
- Kubernetes 생성물은 auth의 비밀 없는 metadata/선택만 ConfigMap에, 비밀 값은 `afterglow-secrets`의 nested env 키에 둡니다. 생성된 API·Notion worker patch가 해당 키를 참조합니다. 별도 관리 Secret을 사용할 때도 같은 키를 준비해야 합니다. Optional Secret 참조가 있어도 활성 공급자의 누락 자격을 허용하지는 않습니다.
- Helm 변환도 `auth.configToml`/`auth.providerKeys`와 `secrets.authProviders`로 같은 계약을 사용합니다. K8s/Helm 생성 과정에서 **생략된 `allow_providers`는 생략된 채로, 명시적 `[]`는 `[]`로 보존**합니다. 생략 필드를 빈 배열로 채우면 무제한/상속이 전체 거부로 바뀝니다. `--no-secrets`/`--dry-run`은 비밀을 출력하지 않으며 실제 실행에는 외부 Secret이 필요합니다. Frontend에 auth Secret을 주입하지 않습니다.
- Keystone의 각 실제 IdP/protocol/mapping과 각 GitLab/GitHub application callback `<frontend_base_url>/auth/callback`은 별도 선행 조건입니다. 선택한 작업 도메인과 계정 home을 혼동하지 않습니다. Native는 연결된 canonical user ID와 실제 home을 반환해야 하며 Afterglow가 Keystone mapping을 생성하거나 서비스 계정으로 사용자를 가장하지 않습니다. Stable-sub user-only mapping과 full federated tuple PATCH 선행 조건은 아래 cutover를 따릅니다.
- 새 지원 인스턴스(OIDC/GitHub)의 연결 데이터는 설정으로 추가합니다. 레지스트리/Secret, 대상 도메인의 전체 `allow_providers`, native IdP/protocol/mapping과 upstream generic callback을 준비한 뒤 아래 재시작 절차를 따르며 애플리케이션 source/image를 바꾸지 않습니다. 같은 issuer/application도 protocol/mapping이 다르면 별도 키로 등록합니다. [설정만으로 로그인 연결 추가](api/auth.md#설정만으로-로그인-연결-추가)의 예시를 따르며 지원하지 않는 wire protocol을 설정만으로 구현했다고 취급하지 않습니다.
- 설정은 시작 시 cache됩니다. Config/Secret/허용 목록 변경 후 artifact를 재생성·적용하고 **모든 API·worker를 정상 재시작**합니다. 파일 변경이나 ConfigMap/Secret 적용만으로 실행 중 process에 반영되지 않으며 구형 process와의 혼합 집행을 전제로 하지 않습니다. 기존 SQL 공급자·정책·암호화 키·Redis discovery pin을 보존합니다. OIDC 목적지 변경은 secret 교체를 동반하며 pin을 지워 우회하지 않습니다. TTL 없는 Redis pin도 영속 보장은 아니며, eviction/flush/유실/이전 snapshot 복원으로 pin을 잃으면 같은 자격에 새 목적지가 고정될 잔여 위험이 있습니다([상세 계약](api/auth.md#afterglowconf의-공통도메인별-로그인-방법)).

사용하지 않는 구형 `[gitlab_oidc]`의 `default_domain`/`domain_protocols`는 별도 설정 경로로 유지하지 않습니다. 보호된 원본 백업·동시 변경 fence 아래 해당 블록만 제거하고 모든 나머지 TOML 값과 실제 image의 effective settings가 동일함을 확인한 경우에는 operator source 정리일 뿐 실행 설정 변경이 아닙니다. 이 경우 controller 파일을 손대거나 불필요하게 재시작하지 않으며, 다음 정식 genconfig/reconfigure에서 정리된 source를 사용합니다. 실제 auth 값 변경의 전체 API/worker 재시작 계약과 구분합니다. GitLab redirect URI 등록은 별도 upstream 작업이고 application 등록값 조회·수정 없이 완료했다고 보고하지 않습니다.

`allow_providers` selector 변경 자체에는 별도 DB migration이 없지만 **아래 canonical 계정·전역 가입·복구 cutover는096/097 schema가 필요**합니다. 이 문서는 운영 schema 적용·real mailbox 수신·실제 GitLab federation·rolling/mixed-version 수용이나 배포 완료 증거가 아닙니다.

### Canonical 계정·공개 가입·복구 cutover

현재 source는 전역 signup 식별자 유일성·필수 이메일 검증, 운영자 OIDC verified-email Accounts 연결/생성 확인, tenant SQL/GitHub의 명시 proof 연결과 local-password 복구를 함께 집행합니다. API payload/error의 정본은 [인증 API](api/auth.md), manager 경계는 [IAM API](api/iam.md)입니다. 아래 source 계약은 운영 schema 적용·native 계정 이관·실제 provider/mailbox 수용이나 배포 실행 기록이 아닙니다.

#### 설정과 admission

```toml
[auth]
public_signup_enabled = false
signup_email_domains = ["example.org"]

[auth.default.auto_join_email_domains]
dmslab_gitlab = ["example.org"]

[auth.domain."<exact-working-domain-id>"]
allow_providers = ["dmslab_gitlab"]
auto_join_email_domains = {}
```

- Public signup 기본은false입니다. `signup_email_domains=[]`는 host 제한 없음이며 nonempty 목록은 exact IDNA host만 허용합니다. Signup/recovery readiness는 SMTP enabled/host/from-address와 frontend base URL 구성 여부입니다. SMTP 인증/TLS/발신 권한·실제 mailbox 수신은 별도 운영 수용이 필요합니다. 복구는 signup opt-in과 독립이며 SMTP readiness가 있어도 부적격 계정은 발급하지 않습니다.
- SMTP 접수만으로 가입할 수 없습니다. 전달된 한 시간 one-use token이 pending일 때만 이메일 소유를 증명하고 최종 native 생성 전에 normalized username/email·cross-alias·미확정 journal 충돌을 재검사합니다. 공개 이메일 요청은 기존 주소도 같은202이며 소유권 안내는 비밀 링크 뒤에만 공개합니다.
- 운영자 OIDC의 최초 로그인은 확인된 이메일로 **Accounts 안에서만** 계정을 찾습니다. 기존 사용자는 연결 확인, 없는 사용자는 새 계정 생성 확인을 표시하며 local password를 요구하지 않습니다. 기존 stable Accounts 연결은 바로 로그인합니다. Compose·K8s·Helm·Kolla에 별도 자동 연결 flag나 이메일 검증 해제 옵션을 추가하지 않습니다. Native stable-sub user-only mapping·전체 federated tuple PATCH·canonical readback 권한이 필요하며 UUID를 source에 고정하거나 mapper를 mutable email key로 바꾸지 않습니다.
- 이 이메일 trust는 운영자 `[auth.providers.<key>]`의 cfg OIDC에만 적용합니다. Tenant-managed SQL provider는 기존 조직 멤버여도 first-link에 명시 canonical proof가 필요합니다. SQL provider를 허용 목록에 넣는 것만으로 전역 이메일 소유권 증명자로 승격되지 않습니다.
- 같은 verified 이메일의 enabled Default 사용자가 정확한 기존 issuer/sub·native tuple을 소유하면 **사용자 확인 뒤 로그인 연결만** Accounts로 이전합니다. 기존 user UUID/home/password/프로젝트·grant/resource는 병합/이전하지 않습니다. SQL102 `account_identity_transfers` additive journal을 backend/frontend cutover 전에 적용합니다. 암호화된 association snapshot에는 bearer가 없습니다. 확정된 `attached` 뒤 native-token 실패만 자동 exact 보상 대상이며, applying/recovery_required·미확정 native call은 OAuth를 다시 했다고 재전송하지 않고 운영자의 native 종료 확인과 명시 settlement가 필요합니다. 기존096–101와 미완료 journal을 보존하고 old-writer drain·backup/restore·정확한 image cutover 승인 뒤 활성화합니다. 운영 DB에서 이 문서 작업이 migration을 실행한 것은 아닙니다.
- SQL102는 legacy transfer 때만 필요한 선택 schema가 아닙니다. `directory`가 stable/native 소유권 확인 전에 journal fence를 조회하므로 **이미 Accounts에 연결된 사용자까지 포함한 provider callback의 hard prerequisite**입니다. Table 미적용 상태에서 새 image를 먼저 기동하면503으로 fail-closed합니다. 배포 readiness에서 전체 manifest102 적용과 실제 ORM SELECT를 확인한 뒤 API/frontend를 cutover하며, `create_all`이나 old image/new schema 혼합으로 우회하지 않습니다.
- **1.30.26 정정:** 운영자 registry OIDC의 의도된 native mapping은 Accounts의 `type: local` email 매핑입니다(`name: {0}`·`email: {1}`, remote `OIDC-preferred_username`/`OIDC-email`). 계정 선택은 검증된 이메일의 유일한 Accounts ID이며 GitLab username이 달라도 계정 UUID는 바뀌지 않습니다. 별도 stable-sub mapping은 요구하지 않고 issuer/sub 연결은 보조 소유권 보호로 남습니다. 서명된 group claim 조건의 로그인 조직 기존 그룹만 허용하며 project/role·cross-domain·무조건 group은503 `native_mapping_unsafe`로 거부합니다. 아래의 user-only stable-sub 서술은 tenant SQL·GitHub 등 email 매핑을 쓰지 않는 공급자와 과거 운영 기록에 해당합니다.
- 설치된 Keystone user PATCH는 `federated:[]`를 기존 연결 보존으로 처리하고, nonempty IdP의 빈 protocols는 schema에서 거부합니다. 따라서 마지막 native federation 연결을 없애는 이전/보상은 이 API만으로 지원되지 않습니다. Source에서 제거 후 배열이 비면 journal/native write 전에409 `native_binding_conflict`로 중단합니다. 별도 검증된 operator-native unlink 없이 이 상태를 성공 처리하거나 dummy 연결·user 삭제·직접 SQL로 우회하지 않습니다. Accounts에 새 연결을 추가하는 정상 경로와 다른 유효 연결이 남는 nonempty replacement는 별개입니다.
- 전역 signup은 `/auth/registrations`의 검증 email proof 뒤 shared account user와 shared personal primary만 생성합니다. 임의 조직 등록 route는403 invitation_required이며 조직 참여는 manager 초대 수락 또는 명시 trusted-provider admission입니다. OIDC organization 설정의 stable id/name/manager_subjects는 operator trust 입력이고 exact issuer+org ID만 binding identity입니다. 첫 조직은 명시 manager subject만 만들며 mutable email/name/client/provider alias로 조직·manager를 추정하지 않습니다. Common provider origin은 조직 membership이 아닙니다.
- 기존 조직 auto_join_email_domains는 provider bare key 또는 canonical SQL UUID→exact host 배열 map입니다. Domain map 생략은 default 상속, 명시 map은 전체 대체이고 빈 map/누락 provider/빈 host 배열은 admission을 허용하지 않습니다. Provider 허용/활성·검증 email·현재 email 정책과 준비된 target Default가 필요하며 reader만 additive로 부여합니다. Accounts OIDC 연결과 별개이고 legacy 계정 proof나 manager/owner/group 생성을 대체하지 않습니다.
- Config/Secret·K8s/Helm artifact를 재생성할 때 위 auth metadata와 **생략/명시 빈 map/list의 차이**를 유지합니다. Protected provider secret·암호화 키·Redis pin·SQL 정책을 보존하고 모든 API/worker를 일관된 설정으로 재시작합니다. Nested env secret leaf와 최상위 AUTH 전체 대체를 혼동하지 않습니다. Hot reload·구형 process와 혼합 집행을 가정하지 않습니다.
- 새 writer+구 schema는099의 enrollment 컬럼과099/100 intent/binding table이 없으면 호환되지 않습니다. `create_all`이나 config fallback을 migration으로 대신하지 않습니다. 구 writer+새 additive schema도 storage 보존과 별개로 **동시 운용할 수 없습니다**. 구 login/Default bootstrap·IAM reader는 identity-only account와 공통 personal의 권한 경계를 모릅니다. Signup만 끄고 구 source로 되돌리는 것은 안전한 rollback 증거가 아니며 관련 auth/enrollment/bootstrap 소비자를 모두 drain하고 호환성이 입증된 source를 유지해야 합니다. Existing identity·grant·resource·미완료 receipt의 자동 이동/삭제·DDL DROP은 복구 방법이 아닙니다.
- 이번 검증은 폐기 가능한 격리 schema와 합성 native/SMTP에서 수행합니다. 실제 운영 revision·migration ledger/checksum·schema/charset/sql_mode·backup 복원·암호화 키·외부 IdP mapping 및 mixed-version 수용 증거는 수집하지 않았습니다. 따라서 운영 DB 동기화·rolling upgrade·image-only downgrade의 안전성을 선언하지 않으며 별도 승인과 증거가 필요합니다.

#### 가입 승인·개인 quota 정책 전환

`098_enrollment_policy.sql`과 migration manifest를 **새 writer보다 먼저** 적용합니다. 기존 가입 writer를 drain하고 모든 API/worker를 함께 전환합니다. 구형 writer 혼합 운용은 승인·quota 정책을 우회할 수 있으므로 지원하지 않습니다. Migration은 `enrollment_policy`, `signup_requests`, enrollment의 nullable JSON `personal_quotas`를 추가하며 기존 사용자·home·권한·진행 중 intent를 이전하지 않습니다.

시스템 관리자 → 설정의 가입 정책은 공개 email 가입·auto/admin 승인·미래 personal project의 sparse quota template을 저장합니다. 최초 row 부재만 config flag·auto와 source 기본2 vCPU/4096MiB RAM/1024GiB Cinder 및 보조 count를 사용합니다. 기존 저장 정책(0 포함)과 frozen intent는 그대로이며 새 제공값은 draft→명시 저장으로 채택합니다. SQL 장애는503입니다. Host allowlist/SMTP/provider 설정 및 별도의 조직 생성 정책은 계속 필요합니다.

Quota blank는 native 기본값,0은 금지,-1은 unlimited입니다. 새 project는 disabled staging에서 본인 직접 native member·provenance·동결 quota readback 뒤 활성화하고 shared Personal의 Default/manager/allocation pool은 만들지 않습니다. 기존 프로젝트는 새 policy를 숨겨 적용하지 않고 paged inventory→project preview→명시 확인/apply로 usage+reservation·owner/accepted journal을 확인합니다. Native member-only 프로젝트에 owner 프리셋을 추가하지 않습니다. Unknown quota는 기존 DomainQuotaOperation settlement 전 replay하지 않으며 disk1024GiB는 한도이지 신규 볼륨이 아닙니다.

승인은 native 계정이 아닌 verified request에 대한 결정입니다. Password/OAuth code/session을 저장하지 않고 OIDC/GitHub는 승인 뒤 다시 로그인합니다. Email은 공개 가입 enabled일 때 새 링크, 꺼진 invitation-only 환경에서는 기존 검증 초대 재조회 안내를 보냅니다. 승인 메일503은 **이미 확정된 승인**을 뜻할 수 있으므로 자동 승인/재전송하지 말고 현재 queue 상태를 조회합니다. 구버전 rollback 전 새 가입 writer를 중지하고 승인/journal 상태를 보존해야 하며 자동 DROP/backfill/기존 계정 이동은 하지 않습니다.

#### Shared account·personal topology cutover

기존 human의 native ID/home/password/federation/grant/리소스와 과거093/098 journal을 보존합니다. `099_account_topology.sql` → `100_organization_bindings.sql`을 새 writer 전에 manifest checksum대로 적용하고 구형 가입 API/worker를 drain합니다. 099는 enrollment personal-domain/project-name provenance와 shared_domain_intents/personal_project_intents를 추가하고100은 issuer/org binding을 추가합니다. 기존 계정·domain을 옮기거나 합치거나 이름 변경하는 backfill은 없습니다. New writer+old schema는 지원하지 않고 old writer+new schema도 SQL 컬럼 호환만으로 혼합 운용을 수용하지 않습니다.

운영자가 미리 생성한 **실제 native 이름 `Accounts`와 `Personal`**을 사용합니다. 사용자 제공 환경의 UUID는 각각 `3b24b0e94b1d46c9941d515b8c2d397b`, `4661cc1ff17044bfa43f87ded1d8d53f`이며 source에 환경별 UUID를 고정하지 않고 정확한 native 이름으로 조회한 UUID를 사용합니다. 표시 이름은 탐색 근거가 아닙니다. 두 domain은 enabled 상태여야 하고 case-variant 중복·조회 불완전·명시적 kind 충돌은503입니다. CLI 생성 domain은 Afterglow 관리 속성 없이 사용할 수 있으며 kind가 있으면 각각 `account`(단수), `personal`이어야 합니다. 가입/로그인은 shared domain을 생성하거나 수정하지 않습니다. 과거 shared-domain 생성 journal은 원래 이름/UUID/marker로만 별도 settlement하며 새로운 domain에 재바인딩하지 않습니다. 기존 사용자·home·grant는 이동하지 않습니다. Accounts는 identity-only이며 새 Personal 프로젝트는 본인 직접 native member·quota만 사용합니다. Member가 manager/owner/admin을 함의하면 생성은 차단되고 login이 역할 graph를 seed하지 않습니다. 기존 owner 기반 personal은 원래 grant를 유지합니다.

비밀번호 로그인은 서버에서 native `Accounts` UUID를 확인한 뒤 그 domain 안에서만 username/email을 선택하고 한 번 native 인증합니다. 다른 domain의 동명 계정으로 fallback하지 않으며 기존 다른 home의 human/service 계정은 이 로그인 화면을 사용할 수 없습니다. 운영 cutover 전 필요한 관리자 계정의 Accounts 로그인 및 native system 권한을 별도로 확보해야 합니다. 기존 계정의 자동 이동·비밀번호 변경·grant 복제는 없습니다. 웹 조직 생성은 opaque native 이름과 중복 가능한 표시 이름을 계속 분리합니다.

관리자 human의 personal/member landing은 provider의 native admin token이 아닙니다. Stock Nova2025.2 server all-tenants·hypervisor·Flavor access는 project scope을 요구하므로 `[openstack]`의 기존 username/password/project_name/project_domain_name으로 얻는 **고정 configured admin-project executor**의 실제 project scope·admin role과 SDK native admin-project 의미를 확인합니다. 실제 Keystone은 admin 프로젝트에서도 legacy is_admin_project를 생략할 수 있으며 이때 SDK 기본 true를 존중합니다. 명시 false/null/non-boolean은 계속 거부합니다. Fresh native system-admin caller guard 뒤에만 사용하며 workspace·native human grant는 바꾸지 않습니다. 설정 부족·잘못된 scope는503이며 system token fallback·Personal admin grant·임의 project rescope로 우회하지 않습니다. 배포 전 개인 로그인→실제 Nova inventory/hypervisor·선택 domain/project 목록→private Flavor ACL을 native scope enforcement를 켠 상태로 별도 수용해야 합니다. Credential·Aodh/Gnocchi는 기존 caller native 정책을 유지합니다.

관리자 생성 human의 개인 프로젝트는 첫 성공한 로그인까지 deferred 상태다. 기존099의 `personal_project_intents`와 enrollment에 같은 token/name·동결 quota를 보존하며 새 migration은 없다. **이 새 상태를 해석하지 못하는 구형 human/API/worker writer를 모두 drain한 뒤** 새 writer를 시작해야 한다. Safe confirmed/not-sent 단계만 다음 login 또는 `/auth/personal-project/recovery`의 새 password proof로 재개하고 unknown native 요청은 아래 settlement가 필요하다. Active deferred intent가 있는 동안 old writer 혼합 실행·그대로 downgrade하는 호환성을 보장하지 않는다. Rollback 전 새 생성/로그인을 fence하고 원 요청 종료·intent settlement/완료를 검증하며 계정 삭제·DB DROP·grant replay로 처리하지 않는다.

Personal member의 최고 **프로젝트 작업**은 Lumen·Drover·Waygate·Palimpsest의 새 native personal-owner policy 지원이 모두 배포되어야 활성화된다. Keystone에 service admin/leaf role을 추가해 대체하지 않는다. 기존 운영자 YAML override는 registered default를 덮으므로 새 personal-owner alternative가 없는 명시 override는 계속 거부할 수 있고 `!`도 계속 authoritative하다. Global 관리·공유 artifact 삭제/GC·build와 reduced credential/key ceiling은 확대하지 않는다. Hub package metadata 삭제만 exact owned project 안의 verified personal human에 허용된다.

**Known compatibility gate:** 현재 Afterglow shared-domain resolver는 kind absent와 explicit null을 모두 허용하지만 네 서비스의 Personal owner predicate는 absent 또는 정확한 `personal`만 허용하고 explicit null을 거부한다. 진단 projection의 `kind:null`만으로 운영 domain의 키 부재를 추정하지 않는다. Raw exact native domain 응답에서 key presence/type/value를 확인하고 네 서비스의 실제 personal-owner 수용까지 검증하기 전에는 운영 호환성을 승인하지 않는다. 명시 null이 저장돼 있다면 역할 추가로 우회하지 말고 별도로 승인된 metadata 정리·수용 절차가 필요하다. 이번 작업은 그 native 변경이나 운영 호환성을 검증하지 않았다.

프로필 사진은 기존 Keystone user extra `afterglow_profile_image`를 사용한다. Stock `identity:get_user`는 exact self를 허용하지만 `identity:update_user`는 admin 또는 해당 domain manager만 허용하므로 서버의 configured service writer가 **본인 image key 하나만** 갱신한다. Service credential의 native user GET/PATCH·domain GET 권한과 metadata TEXT 용량, 기존 extra 보존·fresh readback을 배포 전에 검증해야 한다. Native policy 자체를 완화하거나 일반 member에게 임의 사용자 수정권을 주지 않는다. Gravatar 선택은 브라우저가 고정 `https://www.gravatar.com`에 email hash를 전송하며 생성/업로드는 외부 이미지 요청이 없다. 운영 image persistence/정책 수용은 local synthetic HTTP 성공과 별도로 확인한다.

Create/activation/SQL finalize의 응답 유실은 native replay나 shared domain 삭제로 복구하지 않습니다. 원 call 종료를 확인한 system-admin이 [topology/organization settlement](api/admin.md#shared-topologyoidc-organization-settlement)의 strict native_calls_settled:true로 exact intent/native marker를 재조회합니다. 기존 enrollment recovery body는 native_writes_settled:true입니다. Partial·ambiguous·foreign marker·quota/member-provenance mismatch는 fenced 상태로 남기며 owned-empty staged personal project 외의 자원을 추측 정리하지 않습니다. 과거 owner 기반 intent는 journal의 실제 계획 role을 보존해 검증합니다.

이번 source 구현과 disposable SQL·synthetic SMTP/IdP/native proof는 운영 호환성/실제 mailbox 수신·provider/native federation 또는 rollout 수용이 아닙니다. 승인된 production snapshot의 engine/schema/ledger·backup/restore·양방향 writer/rollback 평가와 정확한 native 정책·stable-sub user-only mapping을 별도 검증해야 합니다. Rollback은 새 writer를 중지하고 journal·schema·기존 identity를 보존하는 source 전환이며 DROP/자동 replay나 old mixed-writer 재개를 보장하지 않습니다.


#### Native Keystone 선행 조건

Keystone 자체의 [mapping auto-provisioning](https://docs.openstack.org/keystone/2025.2/admin/federation/mapping_combinations.html#auto-provisioning)은 기존 group 연결, project 자동 생성과 기존 role의 직접 할당을 지원합니다. Auto-provisioning의 신규 resource는 project이며 role은 미리 존재해야 합니다. 생성 project domain은 IdP domain 또는 schema2.0 이상에서 명시한 mapped domain입니다. Schema3.0의 [`projects_json`](https://docs.openstack.org/keystone/latest/admin/federation/dynamic_project_assignments.html)은 IdP가 보낸 project/role 목록도 해석할 수 있습니다. 이는 Keystone의 기능 범위이지 현재 Afterglow가 이 권한 위임을 허용한다는 뜻이 아닙니다.

이번 연결은 **mapping=검증된 stable-sub identity 식별**, **Afterglow enrollment=native accounts user+personal member project**, **명시 organization admission=조직 Default project_reader**로 분리합니다. User-only mapper는 immutable tuple로 이미 준비된 canonical 계정을 재사용해야 합니다. Username+random 이름을 최초 native dispatch 전에 journal에 동결하고 승인·disabled staging·quota/readback·unknown-write recovery를 같은 경계로 보장하므로 개인 프로젝트나 조직 역할을 mapper의 projects/groups/roles에 중복 선언하지 않습니다. Native member는 미리 존재하고 owner/manager/admin으로 승격되지 않는 실제 inference graph여야 하며 login/signup이 role을 자동 seed하거나 global DAG를 바꾸지 않습니다. 별도 임의 auth-plugin alias나 매 로그인마다 재실행하는 provisioning hook은 추가하지 않습니다.

Email 매핑을 쓰지 않는 공급자는 Apache/upstream verifier가 검증된 bearer의 immutable subject를 전달하고, enabled IdP/protocol이 **user-only stable-sub mapping**을 가리켜야 합니다. 운영자 registry OIDC의 Accounts email 매핑은 위 1.30.26 정정을 따릅니다. OIDC 예시는 다음과 같으며 실제 설치가 전달하는 stable claim/header 이름과 정확히 맞춰 검토합니다:

```json
{"rules":[{"local":[{"user":{"id":"{0}","type":"ephemeral"}}],"remote":[{"type":"OIDC-sub"}]}]}
```

허용 subject source는 OIDC `OIDC-sub`, `OIDC_CLAIM_sub`, `HTTP_OIDC_SUB`, `HTTP_OIDC_CLAIM_SUB`, `sub`이며 GitHub는 stable numeric ID의 `HTTP_X_GITHUB_ID`, `GITHUB_ID`, `github_id`, `id`도 가능합니다. 실제 원본 header 검증 없이 이름만 바꾸지 않습니다. `user.id`는 remote index를 직접 참조해야 하며 mutable `preferred_username`/email/name을 identity key로 사용하지 않습니다. Afterglow용 mapping은 email을 덮어쓰거나 local groups/projects/roles를 provision하도록 설정하지 않습니다. 각 rule은 user 하나만 허용하며 callback/link가 native exchange 전에 검사합니다. Unsafe·조회 불가 mapping은503 `native_mapping_unsafe`입니다. IdP의 default domain이 선택 작업 도메인과 같다는 것만으로 canonical 연결을 입증하지 못합니다.

Native protocol ID는 URL label일 뿐 아니라 설치된 Keystone이 로드할 auth-method 이름이다. 실제 `keystone.auth.<method>` entrypoint와 primary-auth 분류를 설치 버전에서 확인하고, 모든 원본 설정·현재 프로토콜/소비자·exact backup을 보존한 뒤 별도 프로세스에서 정식 config option 등록 및 `core.load_auth_methods()`를 먼저 실행해야 한다. 현재 stevedore loader는 `[auth] <새 이름> = <Python 클래스 경로>`만으로 미등록 namespace를 만들지 않으며, 이런 설정을 reload하면 기존 method 전체의 로딩도 깨질 수 있다. Builtin `mapped`가 필요한 경로는 승인된 해당 protocol/mapping을 이관하거나 정식 native plugin/image를 별도 준비하며 실행 중 컨테이너에 import/entrypoint shim을 주입하지 않는다. 실제 custom plugin을 사용하는 설치에서만 그 설치가 지원하는 `additional_primary_auth_methods`도 검토한다. 이는 token-rescope 제한을 끄라는 뜻이 아니다.

Shared protocol을 여러 클라이언트가 사용할 때는 live API binding만 수정하지 말고 **실제 배포 writer의 선언과 source JSON을 먼저** 같은 계약으로 바꿉니다. Kolla의 `keystone_identity_providers[].attribute_mapping`과 `keystone_identity_mappings[].name/file`, `globals.d`·관리 scripts·automation을 함께 검토합니다. 도메인 접두사 mapping으로 되돌리는 bootstrap/reconcile 명령은 퇴역시키고 grant migration을 로그인 복구에 실행하지 않습니다. 기존 사용자·grant·legacy protocol을 삭제하는 보상 rollback은 금지하며 timed-out native write는 readback 후 판단합니다.

과거(1.30.24 이전) DMSLab shared 계약은 `gitlab/mapped → afterglow_gitlab_stable_sub`, schema1.0, 위 정확한 user-only `OIDC-sub` 규칙과 `remote_id_attribute=HTTP_OIDC_ISS`였습니다. 현재 운영 의도는 Accounts email 매핑이며1.30.24에서는 operator overlay로, 1.30.26부터는 source로 적용합니다. Native `openid → sso_oidc_mapping`의 rules·null attribute는 유지합니다. `scripts/reconcile-keystone-domain-protocols.py`의 audit/apply는 stable-sub 계약 기준이므로 email 매핑 운영에서 실행하면 매핑을 되돌릴 수 있습니다. Private before-state를 보존하고 구형 binding으로 자동 복귀하지 않습니다.

Horizon은 설치된 `openstack_auth`의 `WEBSSO_IDP_MAPPING`을 확인하고 Default/dmslab의 selector 둘 다 `('gitlab','mapped')`로 보냅니다. Selector 이름은 native protocol 이름이 아닙니다. Credentials form·CSRF·unknown-domain 거부·exact WebSSO redirect와 trusted dashboards를 실제 Django Client 및 public browser에서 검증합니다. Kolla `genconfig -i /etc/kolla/multinode --tags keystone`는 operator venv의 `ansible-playbook`이 PATH에 있어야 하며, generated mapping source·runtime auth/Apache bytes·metadata의 정합성을 확인합니다. 실제 사용자 GitLab→canonical native token 수용은 별도로 확인합니다([실행 증거](testing.md)).



설치된 Keystone은 기존 local user에 `PATCH /v3/users/{exact-user-id}`로 **전체 `federated` 배열**을 적용·조회할 수 있어야 합니다. Payload의 개념적 shape는 `{"user":{"federated":[{"idp_id":"exact-idp","protocols":[{"protocol_id":"exact-protocol","unique_id":"URL-quoted-stable-sub"}]}],"afterglow_external_identities":[{"issuer":"exact-verified-issuer","subject":"stable-sub"}]}}`입니다. 실제 쓰기에서는 현재 배열의 **모든 다른 IdP/protocol tuple**과 stable metadata를 보존해 합치며 기존 password/home/name/email/default project를 바꾸지 않습니다. Password proof가 확인된 경우만 `afterglow_local_password=true`를 추가합니다. SDK update는 이 full native PATCH와 readback을 수행하고, 최종 OS-FEDERATION이 같은 canonical user ID/home을 반환해야 합니다. Mutable-name으로 새 shadow user를 만들거나 service token을 반환하는 대체 경로는 없습니다. 이 native 동작은 source/API 또는 합성 provider 성공만으로 최종 GitLab acceptance를 주장할 수 없는 운영 prerequisite입니다.

계정 proof와 native attachment는 같은 identity graph lease 안에 있습니다. Authenticated 연결은 native token 및 origin refresh record의 exact user/home·blacklist·`exp`·최초 `started_at` 절대 deadline을 다시 확인하며 만료/회수된 origin은401입니다. 직접 password proof뿐 아니라 살아 있는 **password-origin authenticated 세션**도 local-password marker를 확정할 수 있지만 federated-origin bearer만으로는 확정하지 않습니다. 이 원자적 경계와 refresh-record 보존을 구형 writer 혼합이나 legacy session origin 추정으로 우회하지 않습니다.

SQL/GitHub password/authenticated 연결의200은 `ProviderLinkResponse`이며 로그인 성공이 아닙니다. 이 연결 API는 native attachment readback에서 종료하고 frontend는 도메인 힌트 없는 `/login?reauthenticate=1`로 새 인증을 안내합니다. 반면 운영자 cfg OIDC의 Accounts 연결/생성 확인 `POST /auth/providers/entry`는 동일한 browser-bound verified proof로 canonical native ID/home·provider origin/admission을 재검증한 뒤 Personal scope와 application session까지 발급합니다. 최초 project scope를 provider origin이나 identity-only Accounts의 Default로 바꾸지 않습니다. 사용자 확인 전후·거부/충돌·native readback과 실제 세션 발급을 각각 검증합니다.

로그인 cutover는 backend/frontend를 함께 반영합니다. Password body는 `{username,password}`뿐이며 origin discovery는 기존 provider 정책을 유지합니다. 모든 interactive human(기존 관리자 포함)은 personal primary를 지연 준비하고, 본인 opt-in 마지막 workspace만 native 권위를 새로 확인해 복원합니다. Redis persistence가 선호 보존을 결정합니다. 기존 운영 enrollment093/098–100 컬럼·intent schema와 native member graph를 먼저 검증하고 old writer를 drain하세요. `create_all`·프로젝트 없는 관리자 fallback·다른 home password retry로 미준비 schema를 우회하지 않습니다. 소스의 격리 검증은 공유 운영 migration/quota 적용 승인이 아니며 backup/호환성 검토와 별도 운영 수용이 필요합니다. 기존 계정/home/password/grant·자원은 이동/삭제하지 않습니다.

#### Schema-before-writer와 rollback

운영자는 아래 순서를 [운영 데이터와 양방향 호환성 평가](#운영-데이터와-양방향-호환성-평가)의 승인된 backup/snapshot·실제 ledger/schema·원래 키 증거와 함께 적용합니다. 이 문서 작성으로 live migration/write 권한이 생기지 않습니다.

1. 구형 enrollment/registration API·worker와 검증 없는 profile email writer를 **먼저 drain**합니다. 미완료 native intent는 원 요청 종료·exact readback을 확인하며 replay하지 않습니다. Schema 확장이 additive여도 old/new public registration 의미를 혼합하지 않습니다.
2. 기존 manifest의 선행 migration들을 실제 DB와 대조한 뒤 `096_public_signup.sql`을 writer 전에 적용합니다. `domain_enrollments.domain_id`를 nullable로 확장하여 global registration의 미확정 personal home을NULL로 나타냅니다. Null은 invitation target이 아닙니다. 과거 nonnull-domain registration 중 `pending`/`delivery_pending`만 revoked로 바꾸며 accepted identity·invitation·중단된 native-write recovery journal은 건드리지 않습니다. Native 사용자/password/domain/grant를 이동/reset하지 않습니다.
3. `097_account_recovery.sql`을 recovery/email-change writer mount 전에 적용합니다. `account_recoveries`는 SHA-256 token hash PK, kind, exact user/home/original_email/new-or-recovery email, status, expiry·consume·create 시각과 user/status index를 추가합니다. 평문 token/password를 저장하지 않습니다. 기존 writer는 이 새 table을 쓰지 않지만 unverified profile writer로 rollback하면 email 소유권 bypass가 다시 열립니다.
4. Native stable-sub mapping/full tuple PATCH·canonical 소유권 검토와 설정을 준비한 후 새 API/worker/frontend를 일관되게 cutover합니다. Provider-origin 없는 legacy federated 세션은 재로그인이 필요합니다. Public signup은 readiness와 native role/quota baseline 준비 후 명시적으로 opt-in하며 옵션 flag/SMTP 접수만으로 실제 전달·native 로그인 수용을 선언하지 않습니다.
5. Recovery `dispatching/outcome_unknown/sessions_failed`와 enrollment native journal은 재시작·image rollback 후에도 보존합니다. Recovery token은1시간·1회용이고 dispatch 전 소비를 commit하므로 실패했다고 다시 pending으로 돌리거나 password write를 replay하지 않습니다. Afterglow session family는 Redis에서 원자적으로 제거·native token을 캡처한 뒤 각 exact token을 operator 인증으로 revoke합니다. 정확한 native token404 `Failed to validate token`/`Could not recognize Fernet token`만 이미 무효로 인정하고 proxy/directory404·권한·연결 오류는 회수 실패로 조사합니다. Native 쓰기 불명502와 회수 불완전503을 성공으로 닫지 않습니다.
6. 096 rollback은 **새 writer도 drain**하고 nullable global registration row를 검토·해소한 뒤에만 NOT NULL 복원을 계획합니다. Pending NULL row를 정리하더라도 interrupted journal을 임의 삭제하지 않습니다. Image-only rollback으로 과거 공개 target-domain 링크를 복원하거나 global 링크를 그 의미로 재해석할 수 없습니다. 097 journal을 삭제하거나 구형 profile writer를 다시 열어 rollback을 대신하지 않습니다. 새 writer/이전 schema 및 이전 writer/새 schema·mixed-version 수용 증거가 없으면 지원한다고 주장하지 않습니다.

#### 프로필 password·native first-password guard (source-only)

현재 source의 기존 password 변경과 외부 계정의 **최초 local password 생성**은 별도 경로입니다. 기존 password 변경은 현재 password로 exact user/home의 새 **unscoped** native proof를 얻은 뒤 `POST /v3/users/{exact-user-id}/password`에 `original_password`와 새 password를 한 번 전달합니다. 일반 user PATCH나 service-admin password reset으로 대체하지 않습니다. 이 경로는 아래 extension·SMTP에 의존하지 않으며 native self-service 정책을 별도 검증해야 합니다. Credential POST는 redirect·401 reauthentication·connection/status retry와 HTTP body logging을 비활성화합니다. 응답 유실의502는 실패 확정이 아니므로 새 password를 자동 재전송하지 않습니다. Native password 변경은 user-wide token revocation을 일으킬 수 있으므로 새 로그인을 요구하며 기존 세션이 유지된다고 가정하지 않습니다.

최초 생성과 **모든 password 메일 복구 및 SSO 관리자 초기화**는 `services/keystone-first-password`의 Keystone28.1.0 전용 API revision `first-password-galera-v2`를 요구합니다. 기존 Afterglow103·native DB guard/schema v1이 필수이며 새 migration은 없습니다. Snapshot은 actual valid history의 existing/현재-history-absent만 관측하고 malformed/NULL을 거부합니다. 생성은 ANY retained history를 거부하고 `/users/{id}/OS-AFTERGLOW/password-reset`은 existing history만 exact home/email/revision CAS transaction에서 변경합니다. Native manager/setter·정책/hash/history·감사/회수와 단일 dispatch를 유지합니다. Privileged SQL로 history가 제거된 과거의 영구 ever-set 증명은 없습니다. Extension 불가 시 공개/프로필 요청은202/no-mail, SSO 관리자 요청은409으로 변경 전에 거부합니다. 현재-password self-service·일반 local 관리자 PATCH는 기존 별도 경로입니다.

**배포 전 요구사항이며 완료 증거가 아닙니다:** 아래는 source에서 확인한 설치·안전 경계입니다. 이 문서는 extension의 native qualification 통과, 운영 image/DB/config 반영, 실제 mailbox 전달 또는 실제 사용자 인증 수용을 주장하지 않습니다. Capability의 `supported:true`도 해당 요청의 source/schema/membership 검사 결과이지 모든 native writer의 실전 qualification이나 IdP MFA proof가 아닙니다.

**선택적 native image 발행:** 일반 app release workflow는 native Keystone을 자동 배포하지 않습니다. 수동 Docker workflow의 `publish_native_keystone=true`는 `services/keystone-first-password/release-image.json`에 검토한 secret-free image export asset을 release에서 내려받아 SHA256·loaded image ID·linux/amd64·실제 pinned Keystone version/build manifest를 검증한 뒤 독립 `ghcr.io/<owner>/keystone-first-password` tag로 발행합니다. GitHub CLI/local registry token의 package-write 권한을 가정하거나 credential을 asset에 넣지 않습니다. CI token은 해당 수동 job에서만 사용합니다. App tag/latest는 이 job이 바꾸지 않으며 native multi-member race·rollback 검증을 registry digest로 다시 통과하기 전에는 운영 native/schema를 전환하지 않습니다.

1. **승인된 offline build·전면 writer 중지:** 정확한 Keystone28.1.0 source/wheel과 extension package를 immutable image로 준비합니다. `install.py`는 positional `keystone_root`와 선택 `--upstream-wheel`을 받으며, wheel 경로는 pinned SHA-256 및 추출 native bytes를, checkout 경로는 pinned commit·clean tracked tree를 검사합니다. 양쪽 모두 pinned native 파일 digest·hook anchor를 검증한 뒤 build manifest를 생성합니다. 설치된 process를 수정·reload하는 도구가 아니며 package 설치나 native DDL을 대신하지 않습니다. Source commit/wheel digest·native/extension manifest·image digest를 보존하고, 모든 API node·worker·CLI/admin/password/federation writer와 직접 DB writer를 inventory·drain한 뒤 native schema 작업을 시작합니다. 자동 Kolla 통합이나 rolling mixed-version 지원을 추정하지 않습니다. 기존의 승인된 전체-group 배포 절차를 대체하지 않습니다.
2. **두 DB의 schema-before-writer:** 실제 Afterglow migration ledger의 모든 선행 항목을 대조하고 `103_password_creation_revision.sql`을 **새 `AccountRecovery` 모델을 포함한 backend/worker image를 하나라도 시작하기 전에** 적용합니다. 새 ORM은 first-password 기능 활성화 여부와 무관하게 모든 recovery SELECT에 `native_identity_revision`을 포함하므로 proof 발급 직전까지 migration을 미루면 기존 recovery 조회도 실패합니다. 이 migration은097의 `account_recoveries`에 nullable `native_identity_revision VARCHAR(128)`만 추가합니다. Legacy NULL proof는 새 first-password 권한으로 승격하지 않고 거부합니다. Native Keystone DB는 정식 `db_sync` 이후 별도의 extension `schema.sql`이 필요합니다. 영구 `afterglow_password_guard`와 password/local-user/user/federation·IdP/protocol/mapping/remote-ID trigger를 설치하고 기존 user key를 seed합니다. Guard는 FK 없이 user 삭제·같은 UUID 재생성 후에도 남아 revision이 되돌아가지 않으며 email을 담은 extras 변경·되돌림도 이전 mailed proof를 무효화합니다. Afterglow103만으로 native guard가 설치되지는 않습니다.
3. **잠긴 Galera 전제:** 현재 validator의 지원 범위는 MariaDB **10.11.19**, 모든 대상 table의 InnoDB 및 pinned Keystone의 exact column/PK/unique/FK/cascade shape입니다. 모든 설정 member가 Primary/ready/connected/Synced이고 동일 state UUID·configuration ID·cluster size를 보여야 합니다. Native writer와 각 member의 별도 auditor는 같은 exact DB를 보며 auditor의 `CURRENT_USER()`는 writer와 달라야 합니다. `[afterglow_initial_password]`의 `enabled`·exact `service_user_id`·명시 `peer_connections`·중복 없는 exact `cluster_members`를 준비합니다. DSN은 secret이며 로그/명령 인수/문서에 넣지 않습니다. Validator는 writer의 SELECT/INSERT/UPDATE/DELETE/USAGE, auditor의 SELECT/TRIGGER/USAGE만 허용하고 grant-option·role grant·더 넓은 privilege를 거부합니다. 별도 offline DDL principal과 신뢰된 trigger definer를 관리하고 runtime writer에 DDL/TRIGGER/SUPER/동등 우회 권한을 주지 않습니다. Session은 REPEATABLE-READ, `wsrep_on=ON`, `foreign_key_checks=ON`, TOI, `wsrep_retry_autocommit=0`이어야 하며 guard는 causal barrier `wsrep_sync_wait=15`를 설정하고 pool 반환 시 기존 값을 복원합니다. Peer metadata lock과 transaction 전후 membership 검사는 유지해야 하며 read replica·부분 census·임의 engine/version·RSU·권한 완화 fallback은 없습니다.
4. **offline schema CLI를 검토한 적용:** package entrypoint는 `afterglow-keystone-password-schema`이며 source의 `migrate.py`가 정본입니다. 필수 `--all-writers-stopped`와 exact `--database`를 받아 기본은 검증만 수행하고 `--apply`가 있을 때만 DDL을 실행합니다. 연결 정보는 `AFTERGLOW_PASSWORD_SCHEMA_URL`(DDL), `AFTERGLOW_PASSWORD_WRITER_URL`, `AFTERGLOW_PASSWORD_AUDIT_URLS`(member별 auditor DSN JSON 배열), `AFTERGLOW_PASSWORD_CLUSTER_MEMBERS`(exact node-name JSON 배열) 환경 변수로 받습니다. Flag는 실제 writer 중지의 자동 증명이 아닙니다. DDL은 AUTOCOMMIT/TOI이며 transactional rollback·`IF NOT EXISTS` 재실행을 제공하지 않습니다. 부분 실패 시 **모든 writer를 계속 중지**하고 실제 각 node schema·trigger bytes·권한·ledger를 승인된 snapshot/복구 절차로 대조합니다. Blind rerun이나 일부 member만 재개하지 않습니다. 여기의 인수/환경 계약은 source inspection이며 이 문서에서 실행한 설치 명령이나 성공 receipt가 아닙니다.
5. **재개 전 qualification·정책 승인:** 동일 immutable artifact로 각 native process·전 member schema/trigger·restricted grants·정확한 service authorization을 확인해야 합니다. 다중 node 동시 first-create/일반 native password writer 경합, email/identity·federation/IdP 변경과 ABA, user/local-user/cascade 삭제·재생성, certification/commit 실패·응답 유실·회수 실패, member churn·schema tamper·원래 pool session 복원과 기존 self-service 변경을 격리 환경에서 qualification해야 합니다. 합성 backend/UI 성공이나 test source의 존재를 이 증거로 대체하지 않습니다. 외부 사용자에게 local password를 허용하면 **IdP MFA와 IdP account disablement를 우회하는 별도 native 로그인 경로**가 생깁니다. 조직 보안 정책의 명시적 수용과 실제 native password/MFA/차단 정책·운영 recovery owner 확인 없이는 활성화를 수용하지 않습니다.
6. **proof·unknown outcome·rollback 보존:** 최초 생성은 global unique 현재 email의1시간·1회용 mailed proof, 발급 시 native revision, 발급 이후 시작되고15분 이내인 **동일 외부 계정의 새 Afterglow/provider session**을 요구합니다. 이는 provider roundtrip의 시각이며 IdP password 재입력/MFA 수행 증거가 아닙니다. Native POST 전에 journal `dispatching`을 commit하며 그 proof는 native 거부·timeout·crash에도 재사용하지 않습니다. `dispatching/outcome_unknown/sessions_failed`가 있으면 새 발급/완료를 차단합니다. 원 native 호출이 실제 종료했는지 확인한 fresh system-admin만 exact user/home/operation의 근거와 strict `native_calls_settled:true`로 명시 정산할 수 있습니다. `existing` 정산의 marker true는 제출 password의 효력 증거가 아니고 `retry`의 false는 password history 부재 증거가 아닙니다. 정산은 세션 회수·감사를 수행할 뿐 credential을 쓰지 않으며 retry도 **새 mailed proof·새 session·native atomic guard**를 요구합니다. Rollback은 양방향 writer를 drain하고 journal·103 column·영구 native guard/history·기존 password/federation을 보존한 상태에서만 계획합니다. Trigger 제거·revision reset·journal 삭제·consumed proof 재활성화나 구형 unguarded create writer 재개로 rollback하지 않습니다. Native/image/schema downgrade는 전체 writer census·원 schema/trigger/definer/grant backup·검증된 cold restore 및 양방향 호환성/실제 password 변경 영향 평가가 없는 한 지원된 것으로 취급하지 않습니다.

**API v2/메일 복구 후속 cutover:** 새 revision을 처리하지 않는 Keystone/API cohort와 혼용하지 않습니다. 기존 pending recovery/creation proof를 drain·만료 또는 검토한 뒤 동일 cohort로 전환합니다. Local을 포함한 password proof의 legacy NULL revision은 새 reader가410으로 거부하며 구형 writer가 다시 unconditional PATCH를 실행하게 두지 않습니다. DB additive는 mixed writer 수용 증거가 아닙니다. Password-login 현재-password 폼은 관리자 directory·SMTP·extension 가용성과 분리되며 외부 상태 불명은 현재-password 경로만 제공하고 최초 생성으로 fallback하지 않습니다.

**관리자 난수 메일:** 기존097/103 journal과 ActivityLog를 사용하고 새 schema/config를 만들지 않습니다. 원 관리자 token의 native `identity:update_user`, 등록 메일의 유일한 canonical addr-spec, SMTP `smtp_use_tls=true`·검증된 STARTTLS/인증/relay 권한·Redis 회수 store를 준비해야 변경할 수 있습니다. SMTP disabled/평문/연결 실패는 변경 전에 차단합니다. Native 성공 뒤 delivery failure는 password 미변경이 아니며 `changed/delivered` 효과·감사·회수 상태를 대조해야 합니다. Unknown 요청은 실제 native 종료/계정을 확인하지 않고 재실행하지 않습니다. 메일함에 password가 남고 강제 만료는 없으므로 사용자 즉시 변경을 안내하며, 공개 분실 요청은 기본 일회용 폼 링크를 유지합니다. Source/local TLS fixture 성공을 운영 mailbox 수신 증거로 대체하지 않습니다.

SSO 계정도 marker와 무관하게 native actual state/revision을 증명하면 최초 생성·초기화할 수 있습니다. Stock Keystone28 PATCH의 federated shadow 최초 생성은 `local_user.name` NULL IntegrityError로500을 낼 수 있으므로 조건부 native POST로만 처리합니다. 프로필 생성 또는 등록 이메일 복구의 absent SSO 링크는 발급 뒤 같은 사용자의 새 SSO 로그인을 요구하고 existing은 일회용 메일 reset을 사용합니다. Fresh system-admin의 별도 명시 요청은 actual state에 따라 atomic create/reset하고 난수 비밀번호를 등록 주소에 전송합니다. Native 확장/snapshot 불가 또는 미정산 최초 생성은 `409 admin_password_reset_external_account`로 cooldown·감사 dispatch fence·native 쓰기·메일·세션 회수 전에 거부합니다. `users.list(name=)`나 metadata marker는 password 존재 증명이 아닙니다. 이 source는 운영 native image/schema를 자동 변경하지 않으며 활성화는 기존 OpenSpec `deploy-keystone-first-password`의 별도 qualification/cutover를 따릅니다.


#### 웹 이메일 관리·outbox (source-only)

관리자 **설정 → 이메일**은 파일 SMTP 기본값을 보존한 채 private DB override를 저장한다. SMTP host/port·TLS/STARTTLS·timeout·계정/secret·sender, optional IMAP 계정/secret·readonly mailbox와 global 알림 gate를 관리한다. 기존 파일을 덮어쓰지 않고 password 생략은 유지, 명시 교체/삭제만 허용하며 새 목적지에 기존 password 사용은 별도 동의가 필요하다. DB가 설정되어 있는데 읽지 못하면 secret override를 모르는 상태이므로 파일 credential로 fallback하지 않는다.

**Schema-before-writer:** 기존 ledger104까지 대조한 뒤 `105_web_email_delivery.sql`을 새 API/worker 중 하나라도 시작하기 전에 적용한다. 네 mail table/unique dispatch intent/event marker·home preference·cursor만 additive로 추가하고 기존 계정/native schema를 변환하지 않는다. 현재 운영 ledger/복원 snapshot은 이 source 작업에서 조사·변경하지 않았다. 구형 source는 새 table을 읽지 않지만 web override를 무시하고 파일 SMTP로 계속 발송하므로 old/new mail writer 혼용은 지원하지 않는다. 새 source+old schema는 outbox/announcement 경로가 실패하므로 feature-off로 schema 순서를 미루지 않는다. 승인된 snapshot 복원·old/new read/write·rollback 검증 후 동일 API/worker cohort를 drain/cutover해야 한다.

**비밀·의존성:** 기존 `K3S_KUBECONFIG_ENCRYPTION_KEY`를 모든 API/worker에서 같은 값으로 보존하고 DB ciphertext와 함께 backup한다. Key만 새로 만들거나 runtime row를 지워 복구하지 않는다. Config-to-Helm/K8s 두 경로와 shared setup은 SMTP/IMAP nonsecret 설정을 ConfigMap에, `SMTP_PASSWORD`·`IMAP_PASSWORD`를 Secret에 두고 API/worker에 주입한다. Web secret은 DB에서 purpose-bound v3로 저장한다. Worker는 `uv sync --only-group worker`에도 aiosmtplib와 기존 identity helper가 요구하는 PyJWT가 있어야 하며 API 환경의 우연한 의존성으로 수용하지 않는다.

**실제 수용:** 저장된 연결 검사 후 명시적 test mail을 보내고 per-recipient 상태를 refresh한다. `accepted`는 SMTP 접수, IMAP exact Message-ID `confirmed`는 **지정 수신함** 관측이며 spam placement/열람/다른 mailbox 수신까지 증명하지 않는다. TLS 인증서·relay 권한·실제 recipient/IMAP mailbox 일치·현재 native membership을 승인된 운영 경로로 확인한다. Optional IMAP이 꺼져 있으면 SMTP만 검증할 수 있다. Legacy file plaintext relay/긴 timeout은 web의 secure mode·bounded timeout 계약과 같지 않으며 plaintext AUTH는 거부한다.

**Runtime/rollback:** DB-backed API와 Notion worker의 shared `email-delivery` role이 명시 메일을 먼저 처리하고 공지 audience·safe future event/current-resource 알림을 진행한다. Global resource alerts와 본인 opt-in은 기본 off이며 공지는 명시 요청만 메일로 발송한다. Unknown/crashed dispatch를 pending으로 되돌리거나 자동 재전송하지 않는다. 이미 접수된 메일은 image rollback으로 취소되지 않는다. 모든 새 writer를 drain하고 encrypted intent/marker·원 key를 보존한 채 실제 SMTP 결과를 대조해야 한다. 이 source/local 검증은 정식 image/architecture publication·Compose/Kolla 운영 cutover를 수행했다는 뜻이 아니다.

#### 기존 중복·legacy 연결의 검토된 이관

정규화 이메일이 여러 home에 있거나 issuer/sub/native tuple이 서로 다른 사용자에 연결돼 있으면 자동 merge하지 않습니다. 운영자는 exact canonical user/home을 사용자의 password 또는 authenticated native proof와 대조하고, 보존할 password·이메일 소유권·stable issuer/sub·URL-quoted native tuple 및 모든 멤버십/그룹·역할·프로젝트 소유권·application credential을 inventory로 검토해야 합니다. 선택한 정확한 ID별 변경·회수·복구 지점을 승인받은 뒤 이관하며 mutable username, 표시 이름, email host만으로 계정을 선택/삭제하지 않습니다. Explicit account+external proof는 untracked legacy mutable-name tuple의 제한된 교체만 허용하며 이미 기록된 stable issuer 연결을 덮어쓰는 일반 merge API가 아닙니다. 비슷한 username/email로 native 사용자를 자동 이동·복제/reset하지 않습니다.

사람의 system admin/manager는 global unique email의 local-password 계정이면 이메일 복구 대상입니다. Operational `os_username`, effective service 계정과 external-only 계정은 제외하며 기존 federated 계정의 local-password capability는 추정하지 않습니다. 실제 mailbox 전달·one-use 처리·기존 password 보존·동일 native user/home·세션 회수까지의 운영 수용은 별도 증거가 필요합니다. **이 문서는 배포됨, 실물 메일 수신 성공 또는 최종 real GitLab/native acceptance를 주장하지 않습니다.**

### 1-c. 관리자 볼륨 삭제 Ceph RBD 검사 (선택)

`error_deleting` 볼륨 복구는 기본적으로 Cinder/Nova API만 사용합니다. RBD backend를 직접 확인하려면 아래 네 항목을 모두 설정해야 하며, 하나라도 빠지면 기능은 비활성입니다. 비활성 상태에서는 Cinder 삭제를 요청할 수 있지만 backend 삭제를 증명하지 못하므로 결과는 `backend_unverified`이고 성공으로 닫히지 않습니다.

```toml
[ceph]
rbd_conf_path = "/etc/ceph/ceph.conf"
rbd_keyring_path = "/etc/ceph/ceph.client.afterglow-rbd.keyring"
rbd_client_name = "client.afterglow-rbd"
rbd_cluster_fsid = "01234567-89ab-cdef-0123-456789abcdef"
rbd_command_timeout_seconds = 30

# Cinder volume.host의 `@`와 `#` 사이 backend 이름을 실제 RBD pool에 연결한다.
[ceph.rbd_volume_pools]
ceph = "volumes"
```

`rbd_cluster_fsid`는 `ceph fsid`와 정확히 같아야 합니다. 불일치·timeout·권한 거부·해석할 수 없는 CLI 응답은 모두 `unknown`이며 복구를 중단합니다. 각 backend 이름은 정확히 한 pool에 대응시킵니다. clone parent가 다른 pool에 있으면 그 parent pool의 read/class-read 권한도 추가해야 합니다.

CephX identity는 전용 `client.afterglow-rbd`를 사용하고 `client.admin`을 사용하지 않습니다. 필요한 권한 경계는 다음과 같습니다.

- monitor: cluster FSID와 RBD client metadata를 읽는 `profile rbd` 수준
- manager: 대상 volume pool의 `profile rbd-read-only` 수준
- OSD: 대상 volume/parent pool의 `rbd_` object read와 class-read, 대상 volume pool의 `rbd_id.` object write

Afterglow는 image data/header/trash를 삭제하지 않습니다. 쓰기는 누락된 `rbd_id.volume-<uuid>` 복원과, Cinder·RBD image/header/data/trash 부재가 모두 증명된 뒤 동일 object를 정리하는 경우뿐입니다. Ceph release별 RBD class method cap 요구가 다를 수 있으므로 운영 반영 전에 전용 identity로 `ceph fsid`, `rbd info`, `rbd status`, `rbd snap ls`, `rbd children`, `rbd trash ls`, `rados stat/getomapval/getxattr/ls`를 staging pool에서 실행해 권한을 검증합니다. 권한을 넓혀 오류를 숨기지 말고 필요한 pool/object prefix만 추가합니다.

배포별 파일 연결:

- Dev runner: `.env`(또는 셸)의 `AFTERGLOW_LOCAL_CEPH_CONF`, `AFTERGLOW_LOCAL_CEPH_KEYRING`에 host 파일 경로를 지정하면 backend에 `/etc/ceph/`로 read-only mount합니다. 루트 `afterglow.conf`의 `[ceph]` 경로·FSID·pool map도 같은 파일을 가리키도록 설정합니다. 미지정이면 `/dev/null` 자리표시자가 마운트되어 기능이 비활성입니다.
- 직접 dev Compose: `AFTERGLOW_LOCAL_CEPH_CONF`, `AFTERGLOW_LOCAL_CEPH_KEYRING`에 host 파일 경로를 넣습니다.
- Prod Compose: `CEPH_RBD_CONF_FILE`, `CEPH_RBD_KEYRING_FILE`에 host 파일 경로를 넣고 container config는 `/etc/ceph/` 경로를 가리킵니다.
- 로컬 Compose 설정 입력: 루트 `afterglow.conf`와 `.env`를 직접 사용하며 private 복사본을 만들지 않습니다. `[local]` 허용 키는 `drover_callback_base_url`, `waygate_public_base_url`, `waygate_key_name`, `lumen_mcp_control_plane_url`, `lumen_build_context`, `traffic_analytics_ingest_url`, `traffic_analytics_geoip_mmdb_file`, `palimpsest_ssl_verify`, `forwarded_allow_ips`뿐입니다(예제는 `afterglow.conf.example` 주석). 우선순위는 셸 환경변수 > `.env` > `afterglow.conf`입니다. 허용 목록 밖의 키(비밀번호·키·토큰·DB URL 등)는 값을 출력하지 않고 거부합니다. `.env`와 셸 값은 Compose가 직접 읽고, `afterglow.conf`의 값은 `services:up`이 전달합니다.
- Kolla: `afterglow_rbd_conf_source`, `afterglow_rbd_keyring_source`, `afterglow_rbd_cluster_fsid`, `afterglow_rbd_volume_pools`를 설정합니다. 두 source가 모두 있을 때만 mount됩니다.
- Kubernetes: private generation config의 `[ceph]`에 `rbd_conf_content`와 secret `rbd_keyring`을 추가한 뒤 `generate_k8s.py`를 실행합니다. ConfigMap의 `ceph.conf`와 Secret의 `ceph.client.afterglow-rbd.keyring`이 backend에 0400 read-only로 mount됩니다. repository의 빈 placeholder를 운영 key로 착각하지 않습니다.

배포 뒤 backend container의 non-root 사용자로 `rbd --version`, `rados --version`, `ceph fsid`를 확인합니다. 진단 API에서 `backend_fsid=present`와 mapped pool을 확인하되, 기존 Cinder 장애 볼륨을 자동 복구 검증 대상으로 사용하지 않습니다. Keyring 본문·CLI argv 전체·Ceph auth output은 로그나 이슈에 붙이지 않습니다.

### Ceilometer·Gnocchi 실측 자동 발견

Afterglow는 요청자의 Keystone catalog `metric` endpoint와 기존 SDK session을 사용합니다. 별도 Gnocchi URL·관리자 비밀번호·service-account fallback 설정은 추가하지 않습니다. Ceilometer pollster/pipeline/publisher와 Gnocchi archive policy·endpoint·native read policy는 OpenStack 운영자가 배포해야 합니다. 이 기능은 그 서비스를 설치하거나 활성화하지 않습니다. Ceilometer REST endpoint를 요구하지 않습니다.

서비스가 없거나 meter/policy가 허용되지 않으면 기존 exporter 모니터링·Nova inventory/할당량을 유지하며 native 상태를 따로 표시합니다. Guest RAM 수집은 환경의 guest agent/pollster, GPU는 실제 per-instance vGPU meter/분모에 달려 있습니다. 상주 메모리·디스크 allocation·볼륨 backend GiB 용량을 guest filesystem 사용량으로 해석하지 않습니다. 운영 acceptance는 해당 사용자 native 정책과 실제 표본·수집 주기·archive retention을 확인해야 하며 합성 HTTP 검증으로 대체하지 않습니다.

Reader는 collection당 6초 deadline, 요청당 1.5초, 최대 96 HTTP 요청·4페이지 × 32행·128 resource·meter 결과당 2,048표본·응답당 512KiB·총 4MiB를 적용합니다. 긴 요청 구간은 공식 `granularity`/`resample` mean 조회로 읽고 최대 세 archive tier 중 하나만 사용합니다. Counter/vCPU resampling은 window당 최대 2,048 native 표본으로 reset/gap/resize를 검증하며 이전 표본과 invalid interval만 보존합니다. 모든 window가 같은 총 요청·byte·deadline 제한을 공유합니다. 한계 도달은 partial/안전한 실패로 표시하며 전체 cloud coverage를 주장하지 않습니다. Caller plugin의 기존 blocking Keystone/DNS discovery thread는 async 응답 deadline 뒤에도 자체 session timeout까지 남을 수 있습니다. Redirect·재시도·전역 native cache는 사용하지 않습니다.

참고: [Ceilometer measurements](https://docs.openstack.org/ceilometer/latest/admin/telemetry-measurements.html), [공식 Gnocchi resource mapping](https://github.com/openstack/ceilometer/blob/master/ceilometer/publisher/data/gnocchi_resources.yaml), [Gnocchi REST](https://gnocchi.osci.io/rest.html).

### 관리자 Aodh·Gnocchi 운영 전제

관리자 [Aodh 경보](/admin/monitoring/aodh)·[설정](/admin/monitoring/aodh/settings)은 caller `alarming` catalog의 native Aodh를 사용합니다. [Gnocchi 서비스](/admin/monitoring/gnocchi)는 `metric` endpoint를 읽기만 합니다. Afterglow 설정에 별도 URL·password를 넣거나 daemon을 설치하지 않습니다. Aodh api/evaluator/notifier/listener와 DB·메시징·Gnocchi 수집/보존 정책 및 caller native 권한은 운영자가 준비합니다. Afterglow system-admin 여부와 native project/system scope 정책은 독립적입니다.

알림은 Aodh가 수행합니다. 기본 `http(s)://...`는 경보 전이 JSON을 POST하는 receiver, `trust+http(s)://...`는 Keystone 위임을 받아 처리하는 신뢰 receiver여야 합니다. URL에는 trust ID를 직접 넣지 않습니다. `log://`는 notifier 로그를 위한 방식이며 운영 통지 전달의 증명이 아닙니다. `zaqar://?topic=ops&subscriber=mailto%3A//ops%40example.org&ttl=3600` 또는 signed queue URL은 Aodh Zaqar plugin·클라이언트·catalog/credentials와 Zaqar subscription driver가 실제로 설치되어야 합니다. `trust+zaqar://?queue_name=ops`는 caller 위임 queue를 사용합니다. `trust+heat://`는 load-balancer member health/Heat autohealing용이며 일반 메일 통지나 arbitrary webhook 대체가 아닙니다.

직접 SMTP·Slack·Telegram endpoint는 native 전이 JSON 형식을 수용하지 않을 수 있습니다. 그 경우 호환 webhook relay나 설치된 Zaqar subscriber로 변환해야 합니다. Afterglow는 메시지를 대신 발송하지 않고 native credentials·notifier/plugin policy도 변경하지 않습니다. API capabilities에는 설치된 모든 plugin 목록이나 전달 성공 여부가 없으므로 운영에서는 허용된 시험 경보와 승인된 receiver로 evaluator→notifier→receiver 수신까지 별도로 확인해야 합니다. Trust action은 native 권한 위임·외부 효과가 있어 대상과 범위를 검토한 후 저장합니다. Webhook path/query와 Zaqar signed query는 비밀로 취급합니다.

Gnocchi 화면의 pending measures/metrics는 `/status`의 backlog snapshot입니다. `0`은 확인된 대기량0일 뿐 Ceilometer polling·publisher·metricd 전체 건강을 보장하지 않습니다. Native policy가 `/status`를 거부해도 readable archive 정책/rule·resources·metrics는 계속 점검할 수 있습니다. 경보 granularity는 실제 metric archive policy와 일치시켜 insufficient-data 반복을 피해야 하며 API에서 보이는 raw counter를 CPU-percent로 해석하지 않습니다.

관리자 adapter는 호출당 최대12 HTTP·협력적8초 deadline·socket 요청당최대2초, 응답당1MiB·총4MiB·diagnostic section당256개·measures512개를 제한합니다. 시간 범위는1–168시간, inventory page는1–100개이며 한계는 partial/truncated로 표시합니다. Caller 인증·DNS/discovery 또는 blocking socket read는 hard-cancel하지 않으므로 해당 native timeout까지 초과할 수 있습니다. Native 요청은 redirect·connect/status retry·재인증 replay를 하지 않습니다. 변경 응답이 불확실하면 `telemetry_mutation_uncertain`을 읽고 native 목록/정의를 재조회한 뒤 재제출 여부를 결정합니다.

공식 근거: [Aodh alarms/actions](https://docs.openstack.org/aodh/latest/admin/telemetry-alarms.html), [Aodh REST](https://docs.openstack.org/aodh/latest/contributor/webapi/v2.html), [표준 notifier entrypoints](https://github.com/openstack/aodh/blob/master/pyproject.toml), [Zaqar URL 형식](https://github.com/openstack/aodh/blob/master/aodh/notifier/zaqar.py), [Gnocchi REST/status](https://gnocchi.osci.io/rest.html).
### 관리자 호스트 관측과 트래픽 분석 운영

이 절은 [관리자 API](api/admin.md#호스트-건강-관측-host-health)의 host health, [인프라 토폴로지](api/admin.md#인프라-토폴로지와-호스트-관측), [트래픽](api/admin.md#트래픽-분석)의 **운영자가 준비하는 수집 경계**입니다. Afterglow는 node_exporter·observer·LLDP daemon·traceroute를 노드에 자동 설치하거나 방화벽·NIC·OpenStack 설정을 변경하지 않습니다. 관리자 UI는 [하이퍼바이저](/admin/hypervisors), [인프라 토폴로지](/admin/infrastructure-topology), [트래픽](/admin/monitoring/traffic), [로그인](/admin/monitoring/logins)입니다. [애플리케이션 자격 증명](/admin/application-credentials)과 [사용자 자격 증명](/admin/user-credentials)은 별도 caller-scoped Keystone API이며 observer/writer token을 대신하지 않습니다.

#### `[monitoring]` 호스트 관측 설정

| 키 | 기본값·범위 | 운영 의미 |
|---|---|---|
| `host_healthcheck_enabled` | `true` | main-process lifespan의 nominal 10초 node_exporter collector 활성화 |
| `host_healthcheck_targets` | `[]`, 최대 64개 | `{name,address,role,port?}`. role은 `compute/controller/storage`, port 기본 9100·1–65535 |
| `infrastructure_topology_enabled` | `false` | observer report/job API와 관리자 topology 활성화 |
| `infrastructure_topology_observers` | `[]`, 최대 256개 | `{host_id,token,addresses?}` per-host 신원. host_id/token 및 등록 주소의 소유자는 유일해야 함; host당 canonical literal IPv4/IPv6 최대 32개 |
| `infrastructure_topology_trace_targets` | `[]`, 최대 16개 | 관리자 요청으로 실행할 literal unicast IP allowlist. 중복·DNS·CIDR·loopback/link-local/multicast/unspecified 금지 |
| `infrastructure_topology_peer_targets` | `[]`, 최대 64개 | `{source_host_id,target_host_id,address,port?}` directed TCP tuple. port 기본 9100 |
| `infrastructure_topology_retention_seconds` | `3600`, 300–86400 | Redis observation 및 trace 보존 TTL/표시 cutoff; NIC history 최대 60표본, trace history 최대 20개 |

```toml
[monitoring]
host_healthcheck_enabled = true
host_healthcheck_targets = [
  { name = "controller-1", address = "controller-1.example.org", role = "controller", port = 9100 },
  { name = "storage-1", address = "storage-1.example.org", role = "storage", port = 9100 }
]
infrastructure_topology_enabled = true
infrastructure_topology_observers = [] # 실제 host/token 목록은 backend 전용 Secret으로 주입
infrastructure_topology_trace_targets = [] # 승인한 literal IP만 운영자가 채움
infrastructure_topology_peer_targets = []  # 승인한 source→target IP/port만 운영자가 채움
infrastructure_topology_retention_seconds = 3600
```

`host_healthcheck_targets`의 name은 1–253자의 영문/숫자로 시작하는 영문·숫자·`_`·`.`·`-` 이름이며 동일 role/name(대소문자 무시)은 중복할 수 없습니다. Bare address DNS/IP만 허용합니다. URL·path·query·인증 정보, local/link-local/metadata/special 주소 및 그런 주소를 반환하는 DNS는 거부합니다. Private 관리망 IP는 허용되며 DNS의 모든 응답을 검사한 뒤 선택한 IP로 probe를 고정합니다. Compute는 Nova `host_ip`, controller는 scheduler/conductor host DNS로 자동 발견하고 설정은 동일 identity의 주소/포트를 override합니다. Nova에 없는 controller와 storage는 명시적으로 추가해야 하며 storage heartbeat는 미관측입니다.

Collector는 인증 없는 **관리망 HTTP `/metrics`**만 읽습니다. 전용 node_exporter를 설치하고 backend에서 해당 주소/포트로만 접근 가능하도록 운영자가 제한하세요. Public internet에 exporter를 공개하지 않습니다. TLS/basic-auth exporter 또는 Prometheus 서버를 대신 조회하는 계약은 아닙니다. NIC 주소를 표시하려면 exporter의 `--collector.netdev.address-info`가 필요하며 미제공 주소는 null입니다. Probe당 3초·동시 8개·body 2 MiB, snapshot staleness 30초, metric history 600초/최대 60 points는 코드의 고정 제한이지 추가 설정 key가 아닙니다.

모든 backend replica는 같은 cloud 설정과 Redis primary/DB/namespace를 공유해야 합니다. Redis 30초 lease를 5초마다 갱신한 단일 소유자만 probe/discovery를 하고 fenced publication을 사용합니다. Redis 장애를 process-local collection으로 우회하지 않으며 API는 미수집/stale/unknown을 그대로 보여줍니다. Nova heartbeat, Afterglow→exporter 연결, observer의 directed peer 연결은 서로 다른 증거입니다.

Observer token은 **호스트별 서로 다른 32–256자의 URL-safe random 문자열**(`A–Z`, `a–z`, `0–9`, `_`, `-`)을 운영자의 secret 생성/배포 경로에서 준비합니다. 실제 token을 예시·명령 인자·로그·공개 frontend 설정에 넣지 않습니다. Backend 환경변수 `MONITORING_INFRASTRUCTURE_TOPOLOGY_OBSERVERS`에 `{host_id,token,addresses}` 객체의 **JSON 배열**을 Secret으로 주입하면 `[monitoring].infrastructure_topology_observers`를 override합니다. `addresses`는 실제 host 소유권을 검토한 canonical literal 주소만 등록하며 다른 host와 공유하거나 IPv4-mapped IPv6 alias로 중복 등록하지 않습니다. 각 Linux 호스트에는 자기 token 하나만 배포하고 frontend/browser 및 flow collector에는 어느 token도 전달하지 않습니다. Backend 설정 변경·회수 뒤 해당 프로세스를 재시작하여 반영합니다.

`host_id`는 `compute:compute-1`, `controller:controller-1`, `storage:storage-1`처럼 role과 **소문자 inventory 이름**의 정확한 값입니다. Observer가 hostname에서 추정하지 않습니다. Peer의 source는 configured observer여야 하고 target은 다른 host_id여야 합니다. Source/target 쌍은 유일해야 하며 address는 literal unicast IP, port는 1–65535입니다. Target host_id를 선언한 것만으로 그 IP의 실제 소유권·물리 연결을 자동 증명하지 않습니다. 운영자가 host/주소 매핑과 허용 통신 방향을 검토해야 합니다.

#### 각 Linux 호스트에서 observer 실행

Linux와 **Python 3.12+**(stdlib만 사용), JSON 출력을 지원하는 iproute2의 `ip`, 읽을 수 있는 `/proc/net/dev`·boot_id·sysfs가 필요합니다. Trace를 사용할 때는 `-n/-q/-m/-w/-4/-6`를 지원하는 Linux `traceroute`를 사전 설치합니다. LLDP는 선택 사항으로 기존 lldpd의 이웃을 읽으며 **현재 스크립트가 실행하는 명령은 `lldpcli -f json show neighbors`**입니다. `lldpctl`만 있는 설치는 충분하지 않으므로 같은 패키지의 `lldpcli` 지원을 확인하세요. Tool 부재는 `unsupported`, 잘못된/과대/실패 출력은 `error`이며 자동 설치·scan·packet capture·다른 도구 fallback은 없습니다.

전용 최소 권한 사용자로 먼저 passive 읽기·`lldpcli` socket 접근·승인된 TCP/UDP outbound가 가능한지 확인합니다. 기본 실행을 root로 하거나 전체 NIC/방화벽 변경 권한을 주지 않습니다. 필요한 경우 배포판의 traceroute 실행 권한 및 LLDP 읽기 group만 별도로 검토하고, 권한 부족을 전체 관리자 권한으로 숨기지 않습니다. 보고 시간 검증과 counter rate를 위해 호스트와 backend의 clock을 동기화하세요.

```bash
# 승인된 스크립트를 해당 호스트에 배포한 뒤 전용 사용자로 1회 보고
python3 scripts/host_observer.py \
  --base-url https://console.example.org \
  --host-id compute:compute-1 \
  --token-file /etc/afterglow/host-observer.token \
  --once

# 동일 신원으로 계속 실행. TEST-NET 목적지는 문법 예시일 뿐 실제 도달 검증 대상 아님
python3 scripts/host_observer.py \
  --base-url https://console.example.org \
  --host-id compute:compute-1 \
  --token-file /etc/afterglow/host-observer.token \
  --interval 10 \
  --trace-target 192.0.2.1
```

| CLI / 환경 | 계약 |
|---|---|
| `--base-url` | 검증된 **HTTPS origin**, 선택 deployment path prefix. `/api/v1` suffix·query·fragment·userinfo 없음 |
| `--host-id` | backend에 등록된 정확한 host ID |
| `--token-file` | regular·nonsymlink 파일, 실행 사용자가 소유하고 **정확히 0600**; 마지막 newline 하나만 허용 |
| `HOST_OBSERVER_TOKEN` | token-file 생략 시 secret 환경 주입 대안. Child command에는 전달하지 않음; `--token` 인자는 없음 |
| `--ca-file` | 사설 CA를 쓸 때 신뢰할 CA bundle. 생략하면 system CA; hostname 검증 유지 |
| `--interval` | 기본/최소 10초, 최대 3600초. Slow cycle 중복·catch-up burst 없음 |
| `--once` | report와 poll 한 cycle 및 가능한 trace result 제출 후 종료 |
| `--trace-target` | 반복 가능한 local literal-IP allowlist. 생략하면 trace 실행 안 함; 서버 target 허용도 별도로 필요 |

HTTP·insecure TLS·redirect·proxy 환경 전달은 지원하지 않습니다. Passive command는 1.5초/256 KiB 출력, API body/response도 256 KiB, trace는 16 hops/40초 deadline으로 제한합니다. HTTPS 작업은 bounded이며 origin DNS는 OS resolver timeout을 따릅니다. 정상 mode의 단일 trace worker는 passive report와 peer admission을 계속 진행하고 busy poll에 `claim=false`를 사용합니다. Trace 접수는 90초 job 만료·host당 60초 rate limit을 가지며 임의 반복 측정/역방향 진단을 하지 않습니다.

Peer targets는 **매 cycle authenticated poll**에서 받은 정확한 IP/port만 사용합니다. 최대 8 workers·각 3초·batch 8초와 cleanup으로 제한하고 미완료 probe는 unknown입니다. Admission 실패 시 cached tuple은 최대 20초 동안 unknown으로만 보존하며 재probe하지 않습니다. 물리 링크는 LLDP 증거로만 표시하고 neighbors/routes·NIC counters·directed TCP reachability·outbound trace를 별도로 검토하세요. `*` hop을 장애 위치로 단정하거나 target IP만 보인 trace를 reached로 표시하지 않습니다.

Afterglow는 daemon/service unit도 자동 설치하지 않습니다. 운영자가 승인한 supervisor로 실행·재시작/Secret 회수를 관리하고 `--once` 결과와 관리자 snapshot의 freshness/source state를 확인합니다. Fixed diagnostic code만 수집하며 token·명령 출력·API 오류 body를 troubleshooting 로그에 복사하지 않습니다.

#### 별도 승인된 passive flow collector 설치

`scripts/flow_collector/`는 기존 observer와 **별도 권한 경계**입니다. 운영자가 host·주소·physical NIC 관측 지점과 설치를 승인한 뒤에만 사용합니다. Linux ≥5.8의 `CAP_BPF` 모델, 배포판 `python3-bpfcc`/`libbpfcc`(PyPI `bcc` 아님), Clang/LLVM, **현재 실행 kernel과 정확히 일치하는 distro headers**와 지원되는 socket-filter helper가 필요합니다. BTF 존재나 다른 노드의 성공은 해당 노드 qualification이 아닙니다.

Registry JSON은 `host_id`, `hosts=[{id,addresses}]`, `interfaces=[{name,ifindex,mac}]`, `interval_seconds`를 포함합니다. 한 collector는 최대 128hosts/1024주소/host당32주소/8NIC, interval1–10초입니다. Local host 및 peer 주소는 backend 등록 소유권과 일치해야 합니다. NIC는 sysfs의 PCI/device·iflink 근거, 안정된 ifindex와 unicast MAC으로 검증하며 bond/bridge/VLAN/tunnel/virtual NIC를 physical 관측점으로 대신 지정하지 않습니다. 예시의 TEST-NET 주소와 MAC을 실제 registry로 그대로 쓰지 않습니다.

승인한 source bundle을 **root-owned·group/world 쓰기 불가·nonsymlink ancestry**의 설치 staging 경로로 배포하고, registry도 동일한 보호 ancestry의 absolute regular·single-link root-owned0600 파일로 준비합니다. 개발 checkout이나 `/tmp`에서 root import를 실행하지 않습니다. `install.sh`는 source/config/destination ancestry와 소비 inode를 검증한 뒤 source를 명시적으로 읽어 import하며 cwd나 unchecked `__pycache__`를 실행하지 않습니다.

```bash
# /opt/afterglow-flow-source는 운영자가 보호·검토한 source bundle의 예시 경로
sudo sh /opt/afterglow-flow-source/install.sh /etc/afterglow-flow-reviewed/collector.json
# Installer는 설치만 하며 start/enable하지 않는다. unit/config 검토와 별도 승인 후:
sudo systemctl daemon-reload
sudo systemctl enable --now afterglow-flow-collector.service
```

설치 대상은 `/opt/afterglow-flow`, `/etc/afterglow-flow/collector.json`, `afterglow-flow-collector.service`입니다. Collector는 root로 실행하되 bounding/ambient/effective capability는 **CAP_BPF + CAP_NET_RAW만** 허용하고 token은 갖지 않습니다. `CAP_NET_ADMIN`/`CAP_SYS_ADMIN` fallback은 없습니다. Protocol0 socket에 항상0을 반환하는 BPF filter를 붙이고 lock한 뒤 bind합니다. Fixed L2/VLAN·IPv4/IPv6 header와 `skb->len`만 계수하고 bounded non-LRU per-CPU1024-row map을 읽습니다. `recv`/`send`, payload/PCAP, promiscuous membership, TC/XDP/qdisc, NIC/route/firewall/offload 변경을 하지 않습니다.

Unit의 `ProtectKernelModules=yes`는 `/usr/lib/modules`와 build symlink 접근을 가립니다. 현재 unit은 **`Environment=BCC_KERNEL_SOURCE=/usr/src/linux-headers-%v`**로 matching distro headers를 명시합니다. 다른 배포판은 실제 header 경로를 검토해야 하며 오류를 capability 추가·module protection 해제로 숨기지 않습니다. `MemoryDenyWriteExecute`, no-new-privileges·seccomp·host namespace와 나머지 hardening을 유지합니다.

Handoff는 `/run/afterglow-flow`0750 root:`afterglow-flow-read`, atomic `snapshot.json`0640 root regular·single-link inode입니다. `observer-flow-read.conf`를 **실제 기존 observer unit**의 drop-in으로 설치해 `SupplementaryGroups=afterglow-flow-read`와 read-only 경로만 추가합니다. 기존 `ExecStart`의 HTTPS/host/token/CA/interval/trace allowlist는 보존하고 `--flow-snapshot-file /run/afterglow-flow/snapshot.json`만 덧붙입니다. Fresh snapshot을 확인한 뒤 observer를 재시작하며 **nonroot/CapEff0/NoNewPrivs1/Seccomp2**는 유지합니다. Observer는 directory-FD로 ancestry·정확0640·소유권·single-link를 검사하며 누락/변조/stale/overflow는 flow-source error이지 기존 passive 보고 전체의 폐기가 아닙니다.

표시되는 `linux_skb_header_counter`는 Linux AF_PACKET 관측점의 skb 수/길이입니다. GRO/GSO·VLAN offload·관측 지점은 coverage에 영향을 주며 **물리 wire packets가 아닙니다**. 첫 표본·collector/boot/NIC identity 변경·counter reset·stale·overflow·오류는 unknown/null이지0이 아닙니다. 유효한 연속 표본의 변화0만 실측0입니다. NIC 전체 RX/TX를 peer에 배분하거나 여러 NIC·양 endpoint·switch counters를 합산하지 않습니다. Collector를 stop/disable하거나 observer의 snapshot 옵션을 제거하면 미계측 상태로 돌아가며 남은 파일을 fresh로 가장하지 않습니다.

Bridge·bond의 physical member NIC를 관측점으로 지정할 때 주의할 점이 있습니다. 상위 bridge MAC이 member MAC과 다르면, 들어오는 unicast는 member에서 `PACKET_OTHERHOST`로 보입니다. Collector는 promiscuous 계수를 막기 위해 이를 세지 않으므로 그 host는 **송신(egress) 방향만** 계측합니다. 두 endpoint 모두에 collector가 있으면 각 방향을 송신 측이 측정합니다. Collector가 없는 host에서 나가는 방향은 미계측으로 남습니다. 2026-10-15 DMS Lab 운영(mybr0 member, storage 제외)이 이 상태이며 실제 기록은 [testing.md](testing.md)에 있습니다.

#### `[monitoring.infrastructure_fabric]` switch/port 관측

Backend는 **명시적으로 등록한 literal management endpoint**에만 read-only SNMPv3 authPriv GET/GETBULK를 실행합니다. IF-MIB/IF-X-MIB의 counters·ifIndex/ifName/ifType/ifConnectorPresent·discontinuity와 LLDP-MIB·sysUpTime/engine boot/chassis identity를 읽습니다. LLDP 광고 management 주소는 polling 권한이나 target이 아니며 discovery/scan·SNMP SET·default/public community 추측은 없습니다.

| Typed setting | 기본값·범위 |
|---|---|
| `revision` | 0–`2**53-1`; targets가 있으면 양수. source·credential 변경과 disable을 포함한 **모든 편집마다 증가** |
| `targets` | 최대32; backend 전용 Secret/env `MONITORING_INFRASTRUCTURE_FABRIC__TARGETS`의 JSON 배열 권고 |
| `poll_interval_seconds` / `freshness_seconds` | 10(5–300) / 30(5–600), freshness ≥ interval |
| `timeout_seconds` / `retries` / `concurrency` | 2(0.1–10) / 1(0–2) / 4(1–8) |
| `poll_budget_seconds` | 30(1–120) |
| `max_ports` / `max_neighbors` / `max_varbinds` | 256(1–1024) / 256(1–1024) / 16384(256–65536) |
| `retention_seconds` | 3600(10–86400), freshness의 최소2배 |
| `collect_vlans` | `true`. 포트 VLAN 근거(Q-BRIDGE-MIB·LLDP-EXT-DOT1-MIB)를 별도 주기로 수집. 끄려면 `false`와 새 revision |
| `vlan_poll_interval_seconds` / `vlan_freshness_seconds` | 300(30–86400) / 900(60–172800), freshness ≥ interval |
| `vlan_poll_budget_seconds` / `max_vlans` | 20(1–120) / 512(1–4094) |

Target마다 `id`, `name`, expected `chassis_id`, `management_ip`, `username`, protected `auth_key`/`priv_key`가 필요하며 identity/chassis/endpoint는 유일해야 합니다. `port=161`, `auth_protocol=sha256`(sha384/sha512/sha1 지원), `priv_protocol=aes128`, `context_name=""`가 기본값입니다. Secret target 배열을 public ConfigMap/frontend projection·command argv·logs에 넣지 않습니다. Helm은 `monitoring.infrastructureFabric.*`와 `secrets.infrastructureFabricTargets`를 분리하고 Kolla는0600 backend operator TOML 또는 protected backend Secret을 사용합니다. Revision을 내리는 대신 rollback 설정에도 새 revision을 부여하여 lease/generation fence를 갱신합니다.

**포트 VLAN 수집.** 같은 target·자격·lease 아래에서 카운터 주기와 분리된 느린 주기로 BRIDGE-MIB `dot1dBasePortIfIndex`, Q-BRIDGE-MIB `dot1qPvid`·`dot1qVlanCurrentEgressPorts`/`UntaggedPorts`(없으면 Static)·`dot1qVlanStaticName`, LLDP-EXT-DOT1-MIB `lldpXdot1LocPortVlanId`만 읽습니다(GET/GETBULK, SET 없음). 결과는 별도 Redis key에 저장하므로 카운터·케이블 수집과 실패가 격리되고, 한 스위치의 timeout·미지원·한도 초과는 그 스위치의 VLAN 상태에만 남습니다. SNMP read view에 `1.3.6.1.2.1.17`(BRIDGE/Q-BRIDGE)이 포함되지 않으면 VLAN은 "수집 안 됨"으로 남고 카운터는 그대로 동작합니다. 새 다섯 설정이 기본값이면 generation이 바뀌지 않으므로 업그레이드만으로 revision을 올릴 필요가 없습니다. 값을 바꿀 때는 다른 편집과 같이 revision을 올립니다. 장비가 표준 MIB를 제공하지 않거나 SNMP 대상이 없으면 호스트 LLDP TLV와 운영자 선언(migration 121 `infrastructure_declared_port_vlans`, 스위치 상세 화면)이 근거가 됩니다.

측정된 cable join은 **ifType6 + ifConnectorPresent1**인 physical port, actual chassis, 모호하지 않은 exact port alias와 physical host NIC evidence가 함께 맞을 때만 허용합니다. LLDP localPortNum은 ifIndex가 아닙니다. Logical/LAG/unknown port·bond 광고·불명확 alias는 cable rate로 승격하지 않고 진단 근거만 남깁니다. Uptime wrap 뒤에도 discontinuity를 보존하며 reboot/identity/reset/stale·누락 packet component는 rate null입니다. Cumulative uint64는 decimal string, rate는 bounded number로 처리합니다. Switch port counters는 해당 port 전체 관측이지 특정 host peer traffic의 대체 측정이 아닙니다.

현재 운영 prerequisite는 **승인된 management endpoint 또는 jump 경로**, read-only SNMPv3 authPriv view, operator-side0600 credential-file의 실제 위치입니다. 사용자에게 물리 switch/port와 Afterglow/collector-only rollout 승인은 받았지만 이 입력은 아직 확보되지 않았습니다. LLDP로 관측한 SG3210X-M2/SG3428X-M2의 광고 주소 `192.168.0.2/.3`는 operator/controller1에서 HTTP/HTTPS timeout이었으며 authorized/reachable 관리 대상으로 단정하지 않습니다. 실제 switch counters·port 매핑·운영 수용은 이 prerequisite를 확보한 뒤 별도 검증해야 합니다.
#### 트래픽 분석 설정

| `[traffic_analytics]` 키 | 기본값·범위 | 운영 의미 |
|---|---|---|
| `enabled` | `false` | Backend HTTP 집계 및 frontend ingest 활성화 |
| `retention_days` | `30`, 1–30 | UTC hourly bucket 시작부터 Redis 보존기간. 늦은 event로 연장하지 않음 |
| `geoip_mmdb` | `""` | backend가 읽을 수 있는 complete offline DB-IP IPv4/IPv6 country MMDB 경로. 미설정은 unconfigured/XX |
| `cluster_cidrs` | `[]`, 최대128 | 검토한 실제 cluster canonical CIDR만 internal로 분류; RFC1918 전체를 자동 신뢰하지 않음 |
| `backend_trusted_proxy_cidrs` | `[]`, 최대128 | backend analytics만의 exact socket-peer/XFF trust |
| `frontend_trusted_proxy_cidrs` | `[]`, 최대128 | frontend reporter evidence를 해석하는 backend analytics만의 exact proxy trust |
| `site_country` | `""` | 운영자가 지정한 서비스 인입 국가. 대문자 ISO-3166 alpha-2를 사용하며 `XX` 금지; 빈 값은 미설정 |
| `hmac_key` | `""` | IP identity HMAC용 backend 전용 secret |
| `frontend_ingest_key` | `""` | 별도 frontend server writer용 bearer secret |

Enabled일 때 두 secret은 **각각 최소 32자이며 서로 달라야** 합니다. Backend Secret 환경 `TRAFFIC_ANALYTICS__HMAC_KEY`, `TRAFFIC_ANALYTICS__FRONTEND_INGEST_KEY`로 주입하고 public TOML/이미지/브라우저 `PUBLIC_*`에 넣지 않습니다. Writer key는 frontend server와 backend ingest만 공유하고 HMAC key는 backend에만 둡니다. HMAC key 교체는 이미 보존된 HLL과 새로운 identity의 연속성을 끊으므로 변경 시 기간 비교·unique 해석을 재검토하세요.

```toml
[traffic_analytics]
enabled = true
retention_days = 30
geoip_mmdb = "/etc/afterglow/geoip/country.mmdb"
cluster_cidrs = [] # 실제 승인 CIDR로 채움; canonical network만, /0 금지
backend_trusted_proxy_cidrs = [] # 실제 ingress peer만, 인증 proxy trust와 별도
frontend_trusted_proxy_cidrs = []
site_country = "KR"
# hmac_key / frontend_ingest_key 실제 값은 backend Secret 환경에서 주입
```

`site_country`는 `coverage.site_country`로 반환하며 빈 값은 null입니다. 현재 validator는 빈 값 또는 `XX`가 아닌 대문자 영문 2자리 형식을 검사하므로 **실제 ISO-3166 국가 코드 선택은 운영자의 책임**입니다. 관리자 세계 지도는 client-country→service-location 논리적 접속 흐름만 그리며 GeoIP 위치를 실제 network route·LLDP·traceroute 증거로 사용하지 않습니다. 서비스 국가를 설정해도 미확인 client IP에 국가를 만들어 주지 않습니다.

Complete [DB-IP IP to Country Lite MMDB](https://db-ip.com/db/download/ip-to-country-lite)를 운영자가 사전에 provision하고 provider release·source URL·**압축 해제된 database의 SHA-256**을 보존합니다. CSV 범위표를 CIDR 표로 간주하거나 행/국가 일부를 잘라 넣지 않습니다. 2026-10 qualification dataset은 8,348,509bytes, SHA-256 `dbd70ccfa2a13627eaf4913d19920a1a229f1b3c5439ac01c509995b6364202a`, build metadata version `2026-10-01`이며 다른 release의 pin으로 재사용하지 않습니다. 압축 archive의 checksum과 database checksum은 다릅니다. Lite의 **CC BY4.0 attribution** `IP Geolocation by DB-IP (https://db-ip.com), CC BY 4.0`을 결과 화면/coverage에 유지합니다. Runtime download·외부 IP lookup/IP 전송은 없습니다. 미설정·DB 오류·주소 누락·nonglobal·DB 미일치를 `XX`와 별도 사유로 표시하고 `site_country`로 대체하지 않습니다.

배포 경로(backend read-only, 모든 replica가 같은 bytes/revision 사용):

- Compose 세 manifest: `TRAFFIC_ANALYTICS_GEOIP_MMDB_FILE`에 검토된 absolute host MMDB 파일을 지정하면 `/etc/afterglow/geoip/country.mmdb:ro`로 mount합니다. `[traffic_analytics].geoip_mmdb` 또는 `TRAFFIC_ANALYTICS__GEOIP_MMDB`도 이 container 경로와 맞춥니다. 기본 `/dev/null` mount는 국가 DB가 아닙니다. Dev runner 사용 시 실제 private snapshot/env에 반영합니다.
- Kolla: `afterglow_traffic_analytics_geoip_mmdb_source` + `afterglow_traffic_analytics_geoip_mmdb_sha256`를 함께 제공합니다. 기본 target-host `afterglow_traffic_analytics_geoip_mmdb_runtime_path={{ afterglow_runtime_config_dir }}/traffic-country.mmdb`, container `afterglow_traffic_analytics_geoip_mmdb_path=/etc/afterglow/geoip/country.mmdb`입니다. Config/start tasks는 absolute path·regular/nonsymlink/readable·0<size≤64MiB·lowercase64hex pin 일치를 요구합니다. Root-owned0644 copy를 backend에 read-only mount하고 final TOML에 경로를 연결하며 source/pin/installed checksum을 restart identity에 포함합니다. Source가 비어 있으면 별도 operator MMDB 경로를 덮어쓰지 않습니다. 자세한 필드는 [Kolla guide](../deploy/kolla/README.md#offline-country-mmdb-and-observation-settings)를 따릅니다.
- Helm: `trafficAnalytics.geoipExistingClaim`에 **사전 provision한 PVC**를 지정하고 `trafficAnalytics.geoipMmdb=/etc/afterglow/geoip/country.mmdb`를 함께 지정합니다. PVC root에 `country.mmdb`가 있어야 하며 `/etc/afterglow/geoip`에 backend 전용 read-only mount합니다. 다른 path 조합은 template에서 거부합니다. PVC 생성/download/checksum 검증은 chart가 대신하지 않습니다. 스케줄되는 모든 backend replica가 같은 pinned dataset을 읽을 수 있는 storage/access mode가 필요합니다.
- 정적 Kubernetes: `deploy/k8s-template/overlays/traffic-country-mmdb`는 `afterglow-country-data`라는 existing PVC를 backend에만 read-only mount하고 `TRAFFIC_ANALYTICS__GEOIP_MMDB`를 설정합니다. 해당 namespace의 PVC를 먼저 provision합니다. `generate_k8s.py`는 TOML 경로를 렌더링하므로 생성 manifest에도 실제 PVC mount를 명시해야 하며 path만 설정하는 것으로 파일을 만들지 않습니다.

Lookup는 memory-mapped reader를 재사용하므로 dataset 교체 뒤 backend process를 rollout/restart합니다. 운영자는 mount 전 pin을 검증하고 기존 dataset/metadata/pin을 복구용으로 보존합니다. 권한·파일 오류를 빈 DB 또는 다른 provider fallback으로 숨기지 않습니다.

Frontend **서버 프로세스** 환경은 다음과 같습니다.

Kolla는 native deployment 변수로 `[traffic_analytics].frontend_ingest_url`, `frontend_ingest_key`, `peer_is_socket` 기본값을 만든 뒤 protected operator TOML의 명시 값을 병합해 frontend 서버 환경에 전달합니다. 빈 URL과 `peer_is_socket = false`도 기본값으로 되돌리지 않습니다. Backend loader는 frontend 전용 `frontend_ingest_url`·`peer_is_socket` 두 키만 analytics model 입력에서 제외합니다. `frontend_ingest_key`와 나머지 backend 설정의 검증은 유지하며 `geoip_csv`, `trust_frontend_client_address`, `trust_client_address` 및 unknown key는 여전히 `extra="forbid"`로 거부합니다. 이 handoff는 backend launcher의 `FORWARDED_ALLOW_IPS`나 source별 analytics CIDR 신뢰를 바꾸지 않습니다.


| 환경변수 | 값·주의 |
|---|---|
| `TRAFFIC_ANALYTICS_INGEST_URL` | backend의 `/api/v1/monitoring/traffic/events` 전체 URL. Frontend server가 실제 도달하는 internal HTTP 또는 HTTPS 경로 사용; userinfo/query/fragment 금지 |
| `TRAFFIC_ANALYTICS_INGEST_KEY` | backend `frontend_ingest_key`와 동일한 secret, 최소 32자 |
| `TRAFFIC_ANALYTICS_PEER_IS_SOCKET` | **정확히 `true`**, `ADDRESS_HEADER` 미설정일 때만 adapter `getClientAddress()`를 원래 socket peer로 증명; 아니면 peer_unverified |

URL/key가 없거나 invalid면 frontend reporter는 비활성입니다. `ADDRESS_HEADER`는 unset으로 유지하고 `XFF_DEPTH`나 기존 client-address trust 스위치로 provenance를 대신하지 않습니다. Reporter는 schema_version2의 bounded `peer_ip`/`peer_verified`/`forwarded_for` evidence만 보호된 writer 경로로 전달합니다. 최종 국가/origin 판정은 backend의 `frontend_trusted_proxy_cidrs`가 맡습니다. Malformed/과대 XFF는 원문을 자르거나 부분 신뢰하지 않고 invalid evidence로 처리합니다. 원본 peer가 allowlist 밖이면 위조 헤더는 주소 권한을 얻지 않습니다.

Backend는 **`uvicorn app.middleware.traffic_address:create_app --factory --no-proxy-headers`**로 실행합니다. 가장 바깥 wrapper가 원래 TCP peer를 private ASGI extension에 보존한 뒤 안쪽 `ProxyHeadersMiddleware`만 기존 **`FORWARDED_ALLOW_IPS`**로 인증/URL scheme 주소 rewrite를 수행합니다. Outer Uvicorn `--proxy-headers` 또는 `app.main:app` 직접 실행으로 먼저 rewrite하면 analytics provenance를 잃어 unknown이 됩니다. `backend_trusted_proxy_cidrs`/`frontend_trusted_proxy_cidrs`는 이 인증 trust 및 `TRUSTED_PROXIES`/rate-limit/session binding과 독립입니다. Exact proxy와 전체 bounded XFF chain을 검증하고 오른쪽의 trusted hop만 제거합니다. Canonical CIDR·/0 금지·각128개 한도를 지키며 인터넷 전체나 모든 private 대역을 신뢰하지 않습니다. Cluster CIDR에 속한 검증 주소만 internal, 그 밖의 global 주소만 external, 나머지는 unknown입니다. `/api/monitoring`, UA, HTTP status, proxy 경유 여부만으로 origin을 정하지 않습니다.

Frontend reporter는 SSR/server 요청만 보내고 backend 요청과 별도 집계합니다. Browser-only SPA 이동·CDN/static bypass·edge request는 누락되며 정상 화면이라도 관측 coverage가 완전하지 않을 수 있습니다. Writer는 2 KiB·±120초 event만 수락하며 frontend 16 inflight/2초 deadline·backend Redis write 250 ms 제한에서 실패한 보고가 원래 사용자 응답을 막지 않습니다. `available/partial/unavailable/disabled`, drop counts·geo state·observed interval을 같이 확인하고 빈 store/null을 정상 0으로 취급하지 않습니다.

원문 IP는 frontend→backend 보호된 전송 및 메모리 계산에만 필요합니다. Durable 집계는 IP HMAC의 HLL 추정치와 country/고정 route/origin별 수치이며 사람이 아니고 packet bandwidth가 아닙니다. Request/response body, cookie, user agent, token, raw IP, URL/query는 분석 저장소에 보관하지 않습니다. 중복 방지 UUID만 bounded Redis table에 TTL 300초로 남습니다. MMDB/secret mount·Redis 접근·로그 정책도 이 경계에 맞춰 운영하고 request payload를 별도 수집하는 것으로 확대하지 않습니다. 로그인 모니터링은 기존 ActivityLog와 session store를 읽을 뿐 실패 로그인 수집을 추가하지 않으며, Redis/SQL 보존 정책 밖 이력·현재 온라인 상태를 보장하지 않습니다.

#### 설정 migration·rolling 순서·rollback

이 관측 변경은 **SQL migration이 없습니다**. 기존 Redis primary/DB/namespace·hourly bucket/HLL/dedupe/history와 HMAC/writer/observer·app encryption/auth key를 보존합니다. 과거에는 raw IP가 없으므로 기존 bucket은 `legacy_unclassified`로 표시하며 국가/origin을 소급 판정하거나 store를 flush하지 않습니다. Config 모델은 `extra="forbid"`이므로 `geoip_csv`, `trust_frontend_client_address` 등 obsolete TOML key를 base와 모든 active override에서 제거해야 합니다. Merge는 삭제를 표현하지 않으므로 새 override를 덧씌우는 것만으로 해결되지 않습니다. 이전 frontend `TRAFFIC_ANALYTICS_TRUST_CLIENT_ADDRESS` 및 Kolla `afterglow_traffic_analytics_trust_client_address`도 사용하지 않고 현재 socket-peer contract로 전환합니다.

1. Original private inputs/env·generated layers·image digests·Redis history/기존 key·MMDB bytes/pin·collector/observer unit/config을 보호된 복구 지점에 보존합니다. 실제 proxy chain, cluster 주소 소유권, PVC access와 각 host의 headers/capability 조건을 먼저 승인합니다.
2. Complete dataset을 provision하고 새 key가 아닌 **기존 key**를 유지한 정리된 TOML·Secret·factory launcher를 준비합니다. Kolla는 Afterglow-only genconfig→pull→prechecks 후 승인된 controller별 reconfigure를 사용하며 sibling/stock service·inventory·network를 바꾸지 않습니다.
3. **Backend reader/API/factory를 먼저**, 그 다음 frontend schema-v2 reporter, 그 다음 확장 observer/collector를 전환합니다. Old observer의 flow 미제공은 unsupported이고 old frontend event는 legacy-unclassified로 유지합니다. 신/구 backend writer가 섞인 동안 전체 origin coverage를 선언하지 않으며 모든 backend/API 및 해당 worker 설정 consumer가 새 config를 읽은 뒤 frontend/new observation을 활성화합니다. 실제 운영 mixed-version·rollback 호환성은 별도 qualification 전에는 보장하지 않습니다.
4. 승인된 별도 collector 설치/start와 fresh read-only handoff 후 observer를 전환합니다. LLDP 도구/read socket 및 switch credential/view는 독립 prerequisite입니다. 새로운 fabric source·credential·disable마다 revision을 증가시키고 모든 backend에 동일 revision을 배포합니다. Rollout 후 direct/untrusted 헤더·HTTPS redirect·writer/observer/admin 인가·fresh/reset/stale/unknown과 기존 history를 각각 확인합니다.

Rollback은 새 collector를 먼저 stop/disable하고 old observer command/drop-in을 복원한 뒤 frontend writer를 호환 버전으로 내리거나 수집을 중지합니다. 보호된 old TOML/env/launcher/MMDB bytes+pin과 image를 함께 복원하여 backend/API/설정 consumer를 되돌립니다. New-only TOML을 old binary에 남기지 않으며 이미지 downgrade만으로 config 호환을 보장하지 않습니다. 새 binary를 유지하며 fabric 설정을 되돌릴 때는 **이전 값 + 더 높은 revision**을 사용합니다. Redis/history·키·volume·system Python·network를 삭제/재생성하지 않으며 별도 schema migration의 rollback과 혼동하지 않습니다. 기존 배포1.30.x 수용 기록은 해당 시점의 역사적 증거로 유지하고 이 기능의 새 운영 수용으로 승격하지 않습니다.

#### DMS Lab 운영 활성화 기록 (2026-10-14 UTC)

이 기록은 기존 `v1.30.16` 기능의 운영자 승인 수집기/설정 배포이며 제품의 자동 노드 설치나 새 이미지 release가 아닙니다. Operator의 `/etc/kolla/config/afterglow/backend/afterglow.conf`(0600)에 관측18개·명시 host-health 대상18개·controller1↔나머지17대의 기존 node_exporter9100 peer34개를 등록했습니다. Traffic은 enabled·retention30일·site_countryKR와 서로 다른 HMAC/writer secret으로 활성화하고, frontend writer만 protected `secrets.yml`의 `afterglow_traffic_analytics_ingest_key`와 공유합니다. 실제 API listener는 controller별18020, frontend18081이며 기존 ingest URL을 유지했습니다. 원문 IP를 추가 저장하거나 proxy trust를 넓히지 않았습니다.

- 대상: native inventory의 `dms-compute{1,2,3,5..13}`12대와 `dms-controller{1..3}`3대, 기존 Ceph monitor 주소에서 실제 hostname을 확인한 `dms-storage{1..3}`3대. Kolla `storage` 그룹의 controller를 Ceph host로 잘못 재분류하지 않았습니다.
- 각 노드: `afterglow-observer` nologin system user, root-owned `/opt/afterglow-host-observer/libexec/host_observer.py`, 본인만 읽는0600 `/etc/afterglow-host-observer/observer.token`, `afterglow-host-observer.service`와 동일 sandbox의 once unit. Verified public HTTPS·10초 주기·restart-on-failure·boot enablement; root/capability·NIC·firewall 변경 없음.
- Storage Python: 시스템3.10은 보존하고 verified standalone3.12.11을 `/opt/afterglow-host-observer/python/cpython-3.12.11-linux-x86_64-gnu`에 격리했습니다. 원 binary의 GNU stack 정보 부재로 동일 sandbox의 thread가 `can't start new thread`, `mprotect(...PROT_EXEC) = EPERM`으로 실패했습니다. 공식 CPython main을 Ubuntu22.04 GCC11.4로 nonexec-stack build하고 executable만 교체했습니다. 최종 binary sha256 `5bdf8ff4706057021354b54ce0fff23f1a08fba6db28c6638ec9d75ffcb59bb8`, tree sha256 `4f16088bdc2348c266b0caf16629a582f265876fe61c43dd8153d12972289e43`. 모든 systemd hardening, 특히 `MemoryDenyWriteExecute=yes`는 유지했습니다.
- Canonical Kolla 네 단계는 모두3controller failed0/unreachable0으로 완료했습니다. 기존 API/frontend image와 worker image를 유지했고, 변경하지 않은 container629개의 id/image/start/state가 baseline과 동일했습니다. 운영 volume·기존 암호화/auth key·inventory·다른 서비스/HAProxy를 변경하지 않았습니다.
- 실제 수용: observer18개 active/enabled·nonroot·cap0·seccomp, 모두 fresh·NIC rates 진행, peer34 up/0down. Real public backend health와 frontend `/login` HTML GET3쌍 뒤 native route 집계가 backend requests/2xx/body-known 각각+12, frontend requests/2xx/pageviews/body-known 각각+3 증가했습니다. 운영 동시 요청이 있으므로 단독 원인 귀속은 하지 않습니다. 관리자 topology/두 traffic source200과1440/390px 실제 화면·overflow0을 확인했습니다.
- 권한: unauth/bad/cross-host observer401, 해당 observer jobs200·관리자 읽기401; writer unauth/bad/read401·valid key invalid body422. 실제 일반 계정 me200·topology/traffic403·logout 이후 JWT401. **별도 logout 자체는503**이었고 서버의 `Keystone revoke 실패 / Unauthorized`를 확인했습니다. 원격 Keystone 회수 성공은 미검증이며 권한 확대·인증 코드 변경으로 숨기지 않았습니다. 해당 실패 때문에 combined observation smoke의 전체 `passed`는 false; 관측·인가 결과와 이 독립 실패를 분리합니다. 전체 source `test:gate`/새 image build/commit/push는 수행하지 않았습니다.

Coverage: LLDP/traceroute 도구와 진단 allowlist는 미설정이므로 물리/송신 trace를 만들어 내지 않습니다. Offline GeoIP filename은 비어 있어 국가가 unknown/XX입니다(디스크 전체의 DB 부재를 단정하지 않음). Frontend 주소 trust는 false이고 방문자 추정은 null입니다. Initial traffic smoke에서 frontend cumulative reporter drop65를 관측했고 후속 snapshot은 backend recovered drop19, frontend recovered2/reporter69로 partial이었습니다. 누락을 지우거나 완전 집계·대역폭·실제 사람 수로 승격하지 않으며 활성화 이전 트래픽을 소급 수집하지 않습니다.

보호된 복구 지점은 operator `/etc/kolla/.afterglow-observation-backups/activate-observation-20261014T143303Z`의 original inputs·controller별 generated tar·container census·Kolla logs입니다. Observer installer receipts/runtime pin은 operator `~/.local/share/afterglow-host-observer/`에 있고, storage의 original executable/marker는 각 노드 `/var/lib/afterglow-host-observer-backups/activate-observation-20261014T143303Z`에 있습니다. Rollback은 observer를 먼저 disable/stop한 뒤 보호된 original operator inputs를 복원하고 같은 Afterglow-only canonical sequence로 설정을 재적용합니다. 원 executable만 복구하려면 해당 runtime pin/marker도 함께 복원해야 하며 system Python·공유 data/volume을 삭제하지 않습니다. 공개 operation 기록은 OpenSpec archive, 비밀 없는 상세 proof는 `~/.local/share/afterglow-proofs/activate-observation-20261014T143303Z/`에 보존합니다.

### Agent Vault dashboard ingress

Set one private, random secret of at least 32 UTF-8 bytes on both APIs. Afterglow reads `[services] lumen_ingress_secret` from private TOML or `SERVICE_LUMEN_INGRESS_SECRET` from the process environment. Lumen reads the same value from `LUMEN_AFTERGLOW_INGRESS_SECRET`.

- Compose dev and prod take `SERVICE_LUMEN_INGRESS_SECRET` from the Compose shell or private environment file and give both APIs the same value. Minimal Compose runs only Afterglow; set the corresponding value on the externally deployed Lumen API.
- Generated Kubernetes manifests and Helm `secrets.lumenIngressSecret` set `SERVICE_LUMEN_INGRESS_SECRET` through a Kubernetes Secret, never a ConfigMap. Keep private generated values and manifests out of version control. Supply the same key through the separately deployed Lumen API's Secret.
- Kolla shares `lumen_afterglow_ingress_secret` through the private plugin `secrets.yml`; see [Kolla configuration setup](../deploy/kolla/README.md#configuration-setup). Do not print the value or overwrite an existing secret during rollout.

The internal Lumen endpoint must preserve the raw path and use synchronized clocks; Lumen verifies proof freshness within 120 seconds. Roll out matching settings to both APIs. With signing unset or mismatched, Lumen refuses Vault access rather than allowing direct Keystone credentials to stand in for dashboard ingress.

### 2. 기본 서비스 시작

```bash
# frontend/backend만 실행. 먼저 외부 DB·Redis 및 인증 설정을 준비한다.
docker compose -f docker-compose.yml up -d
```

### 3. 현재 형제 소스를 포함한 로컬 서비스 스택

로컬 개발은 아래 root 명령으로 `afterglow-local-services` **한 project만** 실행합니다.
`docker-compose.dev.yml` 하나가 frontend `3080`, backend `8000`과 필수 sibling 서비스를
기본 실행합니다. 기존 `afterglow` project의 컨테이너가 남아 있으면 시작 전에 거부합니다.
Runner는 다른 project를 자동 삭제하지 않습니다.

사전 조건은 다음과 같습니다.

- Docker Compose **2.24 이상** (optional env file 지원).
- Python **3.12 이상**과 이 checkout의 `afterglow.conf`, `.env`. Python은 `backend/.venv/bin/python`을 우선 사용하고, 없으면 `python3`를 사용합니다.
  루트 `afterglow.conf`와 `.env`를 직접 읽습니다. private 복사본과 생성 키 파일은 없습니다. 비밀이 아닌 OpenStack·`[local]` 값은 셸 환경변수 > `.env` > `afterglow.conf` 순서로 적용됩니다.
  비밀은 `.env` 또는 셸 환경변수에만 둡니다. 필수 값은 `AFTERGLOW_LOCAL_SECRET_KEY`, `AFTERGLOW_LOCAL_ENCRYPTION_KEY`, `AFTERGLOW_LOCAL_SERVICE_TOKEN`이며 각 64자리 hex(`openssl rand -hex 32`)입니다. 없거나 형식이 틀리면 `services:config`가 이름만 알려주고 중단합니다.
  `AFTERGLOW_LOCAL_OS_PASSWORD`도 `.env`에 둘 수 있습니다. `afterglow.conf`는 컨테이너가 읽을 수 있도록 0644 등 읽기 권한이어야 하며, `[local]` 허용 키 밖의 값은 거부합니다.
  `services:config`는 값 대신 출처만 출력합니다. 기존 로컬 키를 옮길 때는 값을 출력하지 말고 `.env`에 복사하세요. 암호화 키를 바꾸면 기존 로컬 암호화 데이터가 복호화되지 않습니다.
  `afterglow.conf`를 바꾼 뒤에는 `npm run services:up`을 실행해 입력을 다시 전달합니다. Compose는 `.env`만 직접 읽으므로 `afterglow.conf`의 값은 `services:up`을 통해서만 전달됩니다.
  로그는 루트 `logs/`에, nova PCI 별칭은 루트 `nova-pci-aliases/`에 생기며 Git에서 제외됩니다. 개발 Compose는 정책 파일을 mount하지 않습니다.
  Lumen 암호화 키는 `.env`의 `LUMEN_ENCRYPTION_KEY`(미설정 시 `AFTERGLOW_LOCAL_ENCRYPTION_KEY`)로 Lumen 서비스 3개에 전달됩니다. 단, 개발 Compose의 모든 서비스가 `env_file: .env`를 읽으므로 `.env`의 이름은 Lumen이 아닌 컨테이너에도 보입니다. 이 격리는 아직 열린 결정입니다.
  OpenStack 인증은 `afterglow.conf`/`.env`의 실제 자격 증명을 사용합니다. 로컬 DB가 격리되어도 OpenStack 자체는 실제 환경이므로 smoke는 resource mutation이나 provider completion을 하지 않습니다.
- Drover readiness에는 dedicated service project UUID가 필요합니다. `afterglow.conf`의 `[openstack] service_project_id` 또는 `.env`의 `OS_SERVICE_PROJECT_ID`로 명시합니다. 시작 전에 누락을 거부하고, admin 프로젝트로 fallback하지 않습니다.
- 로컬 Drover API/worker/migration은 `SENTINEL_ENABLED=false`, `SENTINEL_HOSTS` 빈 값으로 고정하여 private TOML의 운영 Sentinel 설정을 상속하지 않습니다. 실제 cache client도 local Redis를 사용하며 runner가 이 격리를 검사합니다.
- Kubernetes 환경에서 복사한 public OpenStack 경로가 로컬 Docker에 맞는지는 별도로 확인합니다. VPN/internal catalog 접근이 가능한 로컬 환경은 루트 `afterglow.conf`의 `[openstack] auth_url`에 검증한 versioned internal Keystone URL을, `interface`에 `internal`을 지정할 수 있습니다. 원본 설정과 secret은 보존하고 파일을 바꾸기 전 `afterglow.conf` 백업을 mode 0600으로 둡니다. Internal 경로도 503이면 상류 OpenStack 장애이며 로컬 재배포나 timeout 연장으로 정상 처리하지 않습니다.
- 현재 소스 build 모드에는 sibling checkout `../lumen`, `../drover`, `../waygate`,
  `../palimpsest`가 필요합니다. 앞의 세 checkout에는 `docker/Dockerfile`, Palimpsest에는
  `docker/hub/Dockerfile`이 있어야 합니다. 이 Dockerfile은 `hub/src`와 Hub package metadata를
  복사하므로 Compose는 `../palimpsest` repository root를 build context로 사용합니다.
- Backend source build는 BuildKit `TARGETARCH`의 `amd64` 또는 `arm64`에 맞는 OpenTofu archive를 선택합니다. Release archive는 일시적 GitHub 5xx에 bounded retry를 적용하고 공식 release manifest에서 고정한 SHA-256과 일치해야 설치됩니다. 지원하지 않는 architecture는 명시적으로 실패하며, OpenTofu download stage는 대용량 runtime package 설치와 분리됩니다.
- 격리된 개발 DB에 실제 provider key를 추가하려면 해당 Lumen 관리 UI/API에 등록합니다.
  운영 snapshot의 암호문을 평가하려면 승인된 경로로 원래 암호화 키도 준비해야 합니다.
  키 없는 metadata/context-preview 성공은 실제 provider completion 검증이 아닙니다.

**서비스별 DB URL 계약**은 다음 다섯 입력입니다. Shell 값이 선택한 Compose env-file보다
우선합니다. Runner의 `services:config/up`은 `.env`를 선택하고, 직접 Compose는
`--env-file`로 명시한 파일(생략하면 자동 `.env`)을 사용합니다. Shell의 명시적 빈 값도
env-file 값을 덮어쓰며, dev에서는 unset/empty일 때 아래 local fallback을 사용합니다.

| Compose 입력 | dev unset/empty fallback |
|---|---|
| `AFTERGLOW_DATABASE_URL` | `mysql+aiomysql://afterglow:dev@afterglow-mariadb:3306/afterglow` |
| `WAYGATE_DATABASE_URL` | `mysql+aiomysql://waygate:dev@service-mariadb:3306/waygate` |
| `DROVER_DATABASE_URL` | `mysql+aiomysql://drover:dev@service-mariadb:3306/drover` |
| `LUMEN_DATABASE_URL` | `mysql+aiomysql://lumen:dev@service-mariadb:3306/lumen` |
| `PALIMPSEST_DATABASE_URL` | `mysql+asyncmy://palimpsest:dev@service-mariadb:3306/palimpsest` |

최소/prod Compose는 nonempty `AFTERGLOW_DATABASE_URL`이 필수이며 local fallback을
사용하지 않습니다. Sibling profile을 실행할 때는 해당 서비스 URL도 준비합니다.
각 서비스의 API·worker·migration/bootstrap은 **같은 서비스 DB**를 사용하며 위 입력이
컨테이너의 `DATABASE_URL`로 전달됩니다. 일반 `DATABASE_URL`은 이 다섯 Compose 목적지를
선택하는 입력이 아닙니다. Kubernetes/Kolla의 기존 runtime secret 이름과는 구분합니다.

`services:config/up`은 외부 DB 목적지를 허용하고, 셸·`.env`의 URL을 Compose가 직접 읽습니다(복사본을 만들지 않습니다). URL·비밀번호나 전체
resolved config를 출력·커밋하지 않습니다. 셸 값이 `.env`보다 우선하므로 대상 선택을 승인된 비밀 관리 경로에서
확인한 뒤 실행합니다. 같은 명령을 다른 셸에서 실행하면 목적지가 달라질 수 있습니다.
`services:config`는 입력 준비이며
DB 호환성 검증이 아닙니다. `services:up`은 선택한 DB에서 migration/bootstrap과 실제
API·worker를 실행하므로 외부 URL 설정만으로 live write 승인이 생기지 않습니다.

기본 local MariaDB/PostgreSQL은 host port를 공개하지 않습니다. Redis와 Lumen
checkpointer는 별도 local 대상이며, 시작 전 cache·volume/network·mount·loopback 경계를
검사하고 implicit `docker-compose.override.yml`은 읽지 않습니다. API health와
migration 완료는 대시보드·OpenStack 통신이나 운영 schema 호환성의 증거가 아닙니다.

이미 빌드한 이미지로 복구할 때도 먼저 `services:config`로 입력을 확인하고 `services:up`을 사용합니다.
키와 볼륨은 보존하지만 선택 DB에서 migration/bootstrap을 실행할 수 있으므로,
외부 대상은 아래 평가와 기존 실행 승인이 선행되어야 합니다.

```bash
npm run services:config
npm run services:up
```

외부 DB를 가리킨 Palimpsest bootstrap의 exit 0은 운영 무변경 증거가 아닙니다.
Bootstrap은 설정된 DB에 `create_all`을 실행하므로 누락된 테이블·index·constraint를
생성할 수 있습니다. 과거 실행의 효과는 별도 read-only 운영 검토 대상이며, 복구를 위해
운영 bootstrap을 다시 실행하거나 migration ledger/credentials를 변경하지 않습니다.

#### 외부 DB timeout과 Docker subnet 겹침

Image build 성공 뒤 migration/bootstrap의 DB connect가 timeout이면 build 실패와
구분합니다. 먼저 원래 실패 container의 exit/OOM/시각·sanitized DB host와 log를
보존하고 host TCP와 실제 container TCP를 비교합니다. 현재 `compose config`의
선택 입력은 이미 생성된 container 입력과 다를 수 있으며 비밀번호·전체 env는
출력하지 않습니다.

Host는 연결되는데 container가 실패하면 모든 Docker bridge의 IPAM subnet을
VPN/OpenStack DB route와 비교합니다. 2026-10-11에는 완료된 Lumen QA bridge의
`172.30.0.0/16`이 외부 DB 대역과 겹쳤습니다. 사용자 승인 뒤 해당 bridge만
검증된 비중복 대역으로 옮겨 세 기존 datastore의 ID·PID·StartedAt·host port·mount와
DNS alias를 보존했고, 실제 dev container의 controller/VIP TCP와 SELECT-only 인증을
확인했습니다. 새 대역은 환경의 모든 Docker/host/VPN route와 비교하여 정하며
특정 사설 대역을 모든 머신의 안전한 기본값으로 취급하지 않습니다.

네트워크 복구는 schema/writer 호환성 승인이 아닙니다. 운영 URL을 선택한
`up --build` 재시도는 migration/bootstrap·writer를 실행할 수 있으므로 아래
snapshot·키·양방향 호환성과 기존 운영 실행 승인을 먼저 충족합니다. 기존 DB·volume을
삭제하거나 전체 network prune, 타 project 중지, 인증/에러 우회로 복구하지 않습니다.

#### MariaDB1047: Galera WSREP 미준비

이미지 빌드가 성공해도 선택된 외부 DB가 `WSREP has not yet prepared node for application use`(1047)를 반환하면 migration/bootstrap과 그 뒤 API·worker 시작은 실패합니다. 로컬 `service-mariadb`의 healthy는 **명시한 외부 DB**의 readiness가 아닙니다. 실제 실패 container의 DB 목적지와 현재 render를 비밀 출력 없이 비교하고 기존 로그를 먼저 보존합니다. SQLAlchemy dialect 초기화 자체가1047에 막힐 수 있으므로 승인된 read-only DB 관리 연결에서 `SHOW GLOBAL STATUS`의 `wsrep_ready`, `wsrep_connected`, `wsrep_cluster_status`, `wsrep_local_state_comment`를 확인합니다.

`OFF / OFF / Disconnected / Initialized`이면 DB 소유자가 quorum·primary component와 노드 연결을 복구해야 합니다. 임의 cluster bootstrap/restart, `wsrep_on=OFF`, 오류 우회나 local fallback으로 바꾸지 않습니다. `services:up`의 셸·`.env`·`afterglow.conf` 선택과 직접 Compose의 `.env` 읽기는 다를 수 있으므로 env-file이나 셸 값을 추가하는 것만으로 복구하지 마세요. DB의 `ON / ON / Primary / Synced` 및 기존 migration/backup·호환성 승인이 확인된 뒤 원래 목적지를 보존한 정본 startup을 재개합니다. Frontend 단독 health 성공은 전체 스택·실제 채팅 복구와 구분합니다.

먼저 **모든 member**를 읽어 Primary 유무를 구분합니다. 다른 두 member가 같은 UUID의 `Primary/Synced`라면 뒤처진 노드에서 새 cluster bootstrap·`pc.bootstrap`·`safe_to_bootstrap` 강제를 실행하지 않습니다. 명시 승인과 현재 정상 donor/cold recovery 자료를 확보한 뒤 분리된 노드만 기존 Primary로 정상 재합류시킵니다. 이 환경의 MariaDB는 Kolla container가 아니라 native `mariadb.service`일 수 있으므로 실제 process owner를 먼저 확인합니다. `SELECT 1`은 WSREP 미준비에서도 성공할 수 있어 **실제 application table SELECT**와3-member readiness를 함께 검증합니다. 2026-10-30의 승인된 controller1 재합류·원래5DB read 성공은 [검증 기록](testing.md#2026-10-30-원래-db-목적지-복구와-앱-기동-차단)을 따릅니다.

같은 날 현재 운영 Lumen은0.6.12(`9d94d0b51f2dcee9d47fdb05004de4c7558fa661`)였으며, 위2026-10-22의0.6.9 고정은 **그 당시의 호환성 복구**입니다. 현재 `credential_id NOT NULL PRIMARY KEY`와028 ledger를 가진 공유 DB에 옛0.6.9 writer를 시작하지 않습니다. 승인된 local build source만 정확한0.6.12로 바꾸고 API/worker arm64·amd64를 빌드·실행했지만 앱 writer는 시작하지 않았습니다. Afterglow/Waygate/Drover local master key가 기존 운영 key와 다르고 SQL103 column도 없었으며, 사용자가 key·운영 앱 변경을 거부했으므로 live DDL·전체 Compose 재시도·인증 smoke는 차단 상태입니다. DB readiness 복구를 전체 application compatibility나 운영 upgrade 완료로 확대하지 않습니다.


#### 운영 데이터와 양방향 호환성 평가

외부 DB를 허용하는 이 정책은 과거의 무조건 local-only 정책을 대체합니다. 기존
architecture/release 장애 기록은 당시의 기록으로 보존하며, 이 변경으로 과거 실행이
안전했다고 재해석하지 않습니다. **운영과 같은 URL은 같은 DB를 직접 공유하는 것**이지
동기화/replication이나 자동 데이터 복사가 아닙니다. 운영 DB를 개발 평가 대상으로
시작하지 말고, 승인된 격리 환경에 복원한 production snapshot을 우선 사용합니다.
개발 qualification은 disposable 대상에서 수행하고 운영 DB를 조회·변경하지 않습니다.
현재 운영 증거는 운영자가 승인된 경로로 제공한 자료로 평가합니다.

1. 운영자가 제공한 현재 배포 source SHA·image revision/digest와 후보 버전을 비교합니다.
   Schema 증거의 시점·대상을 기록하고 각 서비스 manifest의 logical ID·SQL 경로·SHA-256을
   적용 ledger 및 실제 schema와 대조합니다. Afterglow는 `backend/migrations/manifest.txt`,
   Drover/Lumen/Waygate는 각 sibling의 `<service>/migrations/manifest.txt`가 기준입니다.
   알 수 없는 ledger 항목, 더 최신 schema 또는 checksum drift를 자동 호환으로 취급하지
   않습니다. 증거가 없으면 운영 qualification 미확인으로 명시합니다.
2. Pending migration의 DDL·backfill·constraint·삭제/변환·lock 영향을 검토하고 승인 범위를
   정합니다. 현재 Compose one-off는 `python -m drover.scripts.migrate --apply`,
   `python -m lumen.scripts.migrate --apply`, `python -m waygate.scripts.migrate --apply`와
   `palimpsest-hub-bootstrap`입니다. 앞의 세 runner는 manifest checksum과
   `schema_migrations`를 검사하지만 **`--apply` 없이도 ledger 테이블을 생성할 수 있어
   read-only 운영 검사 명령이 아닙니다**. Lumen apply에는 history backfill/검증도 있습니다.
   Palimpsest bootstrap은 `Base.metadata.create_all`이며 기존 테이블 변경을 수행하는
   migration이나 schema 호환성 판정이 아닙니다. Exit 0만으로 승인/무변경을 주장하지 않습니다.
3. 복원한 disposable DB에서 후보 writer/이전 schema와 이전 배포 writer/후보 schema의
   read/write·암호문 복호화·제약·데이터 의미를 **양방향** 검증합니다. 실패 시 필요한
   migration/중지 순서를 기록하고, API와 worker의 mixed-version 및 rolling upgrade 중
   queue payload·동시 writer 동작도 검증합니다. 새 빈 DB 테스트 성공으로 대체하지 않습니다.
4. 원래 ciphertext 키와 key 식별/rotation 상태를 승인된 비밀 경로로 보존합니다. 현재
   dev runner가 생성하는 local 키는 외부 DB 암호문과 호환된다는 증거가 아닙니다.
   다섯 URL만 설정해도 외부 키, Redis, PostgreSQL 또는 Palimpsest CAS/blob를 자동으로
   가져오지 않습니다. Lumen durable checkpointer·필요한 memory PostgreSQL, Redis
   queue/cache/session과 CAS 참조/실제 blob의 일관된 복원·격리도 별도 확인합니다.
5. 운영 snapshot과 평가 DB의 engine/version·charset·collation·`sql_mode`를 비교하고,
   DB뿐 아니라 관련 key/checkpointer/Redis/CAS의 backup+restore를 실제 시험합니다.
   DDL implicit commit·backfill·삭제 데이터 때문에 image downgrade만으로 schema/data가
   돌아오지 않을 수 있습니다. 복구 시점·허용 데이터 손실·writer 정지 순서·rollback 제한을
   명시하고 검증하지 않은 downgrade를 약속하지 않습니다. 기존 live write/migration 승인,
   volume·key 보존과 `down --volumes`/prune 금지는 그대로 적용합니다.

전체 dashboard가 필요 없는 서비스 개발은 아래와 같이 선택적으로 실행합니다.

```bash
npm run services:config -- --only lumen,palimpsest
npm run services:up -- --only lumen,palimpsest
```

`--only`는 `lumen`, `waygate`, `palimpsest`의 comma-separated 선택을 받으며 선택한 API/worker·migration/bootstrap와 필요한 local datastore만 시작합니다. 기존 canonical project·port·volume·key를 그대로 사용하고 이미 실행 중인 다른 service를 종료하거나 orphan을 삭제하지 않습니다. 선택하지 않은 sibling checkout·Drover service-project·Waygate callback 검사는 하지 않습니다. `--only lumen`은 ordinary Lumen API key로 검증할 수 있어 OpenStack credential을 config 사전 조건으로 요구하지 않습니다. Hub는 genuine Keystone 인증과 system-admin 확인에 실제 service credential이 필요합니다. Waygate를 선택하면 기존 VM-reachable `WAYGATE_PUBLIC_BASE_URL` 요구는 유지됩니다.

`npm run services:verify -- <lumen|waygate|palimpsest>`는 Docker 기동·전체 config와 독립적이며 `<SERVICE>_API_BASE_URL`로 로컬 프로세스나 별도 HTTP(S) 테스트 endpoint를 직접 지정합니다. 기본 모드는 인증된 read-only 연결 확인입니다. `--exercise`만 provider 또는 run-owned client/blob mutation을 수행하며 필수 scope·model·server·artifact 및 정리를 검증합니다. URL/auth/project 입력, 서비스별 시나리오와 미검증 경계는 [Service-real 가이드](testing.md#독립-서비스-실제-로직-검증-service-real)를 따릅니다. 기존 `services:smoke`의 full-stack/read-only dashboard 경로는 그대로 유지합니다.

```bash
# 현재 sibling source와 Afterglow source를 build하고, migration/bootstrap 뒤 API+worker를 시작
npm run services:up

# migration/API readiness, Lumen billing 계약, BFF/context와 실제 대시보드 summary/quotas 확인
# 아래 BFF 검사는 shell에만 둔 short-lived Afterglow access token과 해당 사용자가 소유한
# conversation 및 model ID/이름이 필요하다. token 값은 출력되지 않는다.
export AFTERGLOW_SMOKE_TOKEN='<short-lived-afterglow-access-token>'
export LUMEN_SMOKE_MODEL_ID='<active-lumen-model-id>'
export LUMEN_SMOKE_CONVERSATION_ID='<conversation-owned-by-the-smoke-user>'
# 필요할 때만 token의 허용된 project UUID를 지정
export AFTERGLOW_SMOKE_PROJECT_ID='<project-uuid>'
npm run services:smoke

# 이 project만 정지한다. named volumes, 이미지, 다른 Compose project는 보존한다.
npm run services:down
```

`services:smoke`는 migration/bootstrapping container의 successful exit, worker의 running
state, backend/frontend와 모든 service API endpoint를 확인합니다. Drover는 실제
`/v1/health/ready`로 DB·Redis·migration ledger·Keystone service credential readiness를
확인합니다. 인증 BFF는 Waygate/Drover/Palimpsest discovery와 각 service의 read-only list
endpoint, Lumen `/chat/models`를 통과한 뒤 model provider를 호출하지 않는 read-only
`context-preview`를 호출하고 현재 breakdown 계약과 완료된 토큰 합계를 검증합니다.
추가로 Lumen OpenAPI의 `billing_admin_key`와 bulk billing GET 계약을 검사하여 구 API 연결을
거부합니다. 마지막에는 cache를 사용하지 않는 dashboard overview summary/quotas와
`k3s-stats`를 모두 조회합니다. Drover 통계는 HTTP 200만으로 통과하지 않고
`available: true` 및 유효한 total/active 수가 있어야 합니다. SDK가 보내는 기존 Keystone
token의 project scope도 보존되어야 하므로, 기본 project가 있는 관리자 계정의 성공만으로
일반 사용자 통신을 검증했다고 판단하지 않습니다. 하나라도 실패하면 smoke는 nonzero로
종료합니다. 예를 들어 Nova가 503이면 다른 service BFF가 정상이어도 전체 smoke는 실패합니다.
model 또는 conversation이 없는 새 환경에서는 provider/model metadata와 smoke 사용자의
conversation을 먼저 정상 **로컬** 관리 UI/API로 준비해야 하며, runner는 이를 만들지 않습니다.

각 HTTP smoke 요청의 deadline은 30초입니다. 실제 Keystone 확인을 포함하는 readiness에
더 짧은 별도 deadline을 덧씌우지 않으며, timeout이나 비정상 응답을 성공으로 바꾸거나
자동 재시도하지 않습니다. Provider key가 없는 모델 metadata/context-preview 성공은
실제 Sonar completion이나 검색 출처 반환의 성공 증거가 아닙니다.

현재 sibling source가 없으면 `services:up`은 시작 전에 중단합니다. 오래된 이미지로
fallback하는 개발 모드는 없습니다. Published image 실행은 prod manifest를 사용합니다.

```bash
# .env와 afterglow.conf 입력을 확인한 뒤 dev stack을 시작·갱신
npm run services:config
npm run services:up

# 기존 선택적 개발 모니터링 profile
docker compose --env-file .env -f docker-compose.dev.yml --profile monitoring up -d
```

Lumen migration이 `ModuleNotFoundError: lumen_plugin_api`로 SQL 실행 전에 종료되면 sibling Lumen의 workspace dependency/lock/runtime source가 일치하는 이미지인지 확인합니다. 현재 Lumen Docker build는 `uv sync --locked`와 최종 non-root runtime의 migration CLI import 검사를 수행합니다. 컨테이너에 임시 package를 설치하거나 migration ledger/volume을 삭제하지 말고, `lumen-api`/`lumen-worker`를 중지하고 local schema를 백업한 뒤 source build → migration → API/worker 시작 순서로 복구합니다. `npm run services:up`은 같은 dev manifest와 project를 사용해 전체 local readiness를 확인합니다.

### 로컬 서비스 포트와 경계

| 서비스 | Loopback port | 확인 경로 | 비고 |
|---|---:|---|---|
| frontend | 3080 | `/health` | 유일한 로컬 UI 주소 |
| Afterglow BFF | 8000 | `/api/v1/health` | 기본 local DNS, 명시 endpoint override 가능 |
| Redis | 6379 | container 내부 `redis:6379` | Compose project별 volume |
| Waygate API | 8010 | `/v1/health` | API + worker |
| Drover API | 8011 | `/v1/health/ready` | API + worker + migration |
| Lumen API | 8012 | `/v1/health` | API + worker + checksum migration |
| Palimpsest Hub | 8020 | `/v1/health` | API + worker + bootstrap |
| service-mariadb | 공개 안 함 | Compose healthcheck | 로컬 service schemas 전용 |
| afterglow-mariadb | 공개 안 함 | Compose healthcheck | Afterglow schema bootstrap 전용 |
| lumen-postgres | 공개 안 함 | Compose healthcheck | API·worker 공통 durable checkpointer |

이전 alternate port(`13080`/`18000`/`1801x`) 스택은 더 이상 별도로 운영하지 않습니다.
기존 `afterglow`에서 전환할 때는 소유권을 확인한 컨테이너와 앱 이미지만 제거하고 named
volumes·설정·키와 다른 프로젝트는 보존합니다. `docker system prune`이나 `down --volumes`는
사용하지 않습니다. 정상 운영 중 정지는 `npm run services:down`으로 이 project에만 한정합니다.

### 로컬 API endpoint 선택과 원격 OpenStack

Keystone·Nova·Neutron 등 실제 OpenStack은 원격 클라우드를 그대로 사용합니다. 독립 서비스만
로컬로 연결하려면 `SERVICE_WAYGATE_INTERNAL_URL`, `SERVICE_DROVER_INTERNAL_URL`,
`SERVICE_LUMEN_INTERNAL_URL`, `SERVICE_PALIMPSEST_INTERNAL_URL` 또는 `[services]`의
동명 `*_internal_url`을 설정합니다. BFF와 Drover/Waygate SDK에 함께 적용됩니다.

Dev runner는 shell/`.env` → 루트 `afterglow.conf`의 nonempty `[services]` → Compose DNS를
선택합니다. 일반 경로는 명시적 빈 환경 변수로 해당 서비스만 카탈로그로 돌립니다. `services:up`은
셸·`.env`·`afterglow.conf`에서 고른 값을 Compose에 전달합니다. 설정을 바꾼 뒤에는 `services:up`을 다시 실행합니다. 기본·운영 실행의 일반 경로는
override가 없으면 카탈로그를 사용합니다. 아래 패키지 예외와
[주소 예시와 우선순위](openstack-service-catalog.md#로컬-direct-서비스-엔드포인트-오버라이드-direct-service-endpoint-overrides)를 따르세요.

**Palimpsest 패키지 예외:** 허용된 native package key 경로와 브라우저 package BFF는
신뢰된 nonempty `SERVICE_PALIMPSEST_INTERNAL_URL` 또는 `[services] palimpsest_internal_url`이
필수입니다. 환경 변수가 TOML보다 우선하며 최종 URL이 없거나 빈 값이면 패키지 요청은 **503**입니다.
카탈로그·관리자 자격 증명으로 endpoint를 탐색하거나 토큰을 교환하지 않습니다. Native key는 그대로,
브라우저 요청은 원래 사용자/프로젝트의 Keystone 토큰으로 Hub에 전달합니다. 일반 legacy JWT Hub
경로의 기존 카탈로그 동작은 유지합니다. 운영 URL은 **HTTPS**여야 하며 패키지 프록시는 redirect를
거부하고 다운로드를 스트리밍하며 응답에 `Cache-Control: private, no-store`를 적용합니다.

읽기 쉬운 namespace는 등록 전에 Hub 운영자가 `PALIMPSEST_HUB_PACKAGE_NAMESPACE_BINDINGS`로
정확한 Keystone project UUID/ID에 바인딩해야 합니다. ID는 opaque 값이므로 대소문자·하이픈을
정규화하거나 project 표시명에서 추론하지 않습니다. 복사할 참조의 `package_authority`는 Hub의
신뢰된 HTTPS `PALIMPSEST_HUB_PACKAGE_PUBLIC_ORIGIN`에서 제공하며, 내부 서비스 URL이나 브라우저
origin에서 추론하지 않습니다. Public origin이 없으면 authority는 `null`이며 대체 host를 만들지 않습니다.

`LUMEN_MCP_CONTROL_PLANE_URL`은 Lumen이 Afterglow를 호출할 주소입니다. 브라우저의
`PUBLIC_API_BASE`와 Waygate callback origin은 별도입니다. 전체 local stack을 준비하거나
Waygate API/worker를 시작할 때는 `WAYGATE_PUBLIC_BASE_URL=https://waygate.example.com`처럼
gateway VM에서 도달 가능한 HTTP(S) origin을 명시해야 합니다. `services:up`은 검증된 값을
Compose에 전달하고, Compose가 이를 `WAYGATE_CALLBACK_BASE_URL`로 사용합니다.
새 VM callback은 이 origin의 direct Waygate `/v1/servers/.../agent` 경로를 사용합니다.
개발 컨테이너 DNS, `localhost`, loopback 주소와 Afterglow BFF 경로를 사용하지 않습니다.
Waygate가 이미 실행 중일 때 `--no-deps`로 frontend/backend만 재생성하는 명령은 이 값 없이도
manifest를 parse할 수 있지만, 빈 값으로 Waygate 자체를 시작하면 service startup validation이
fail-closed합니다.

### 4. 운영 이미지와 TLS HAProxy

Prod는 `afterglow-production` project에서 frontend/backend, private persistent Redis,
HAProxy **3.2**를 기본 실행합니다. 앱 컨테이너는 host port를 열지 않고 HAProxy만
80/443 및 선택 서비스용 TLS listener 8010/8011/8012/8020을 공개합니다. `/api/`,
`/v1/`, `/.well-known/`, API docs는 backend, 나머지는 frontend로 전달합니다.
SSE와 WebSocket 연결은 유지하며, 외부 `X-Forwarded-*`는 edge에서 덮어씁니다.

HTTPS 요청의 slash 정규화307이 `Location: http://...`를 반환하면 경로를 고치거나 redirect를 끄지 말고 기존 `FORWARDED_ALLOW_IPS`를 확인합니다. 현재 backend launcher는 `app.middleware.traffic_address:create_app --factory --no-proxy-headers`로 원래 socket peer를 먼저 보존하며, **안쪽** Uvicorn `ProxyHeadersMiddleware`만 같은 환경 변수로 인증/HTTPS scheme을 rewrite합니다. 바깥 `--proxy-headers`를 다시 켜지 않습니다. Kolla의 `afterglow_backend_forwarded_allow_ips`는 loopback 및 `loadbalancer` inventory API IP를 유지합니다. 별도 ingress는 실제 proxy peer IP/CIDR만 override하며 host network에서 `*`를 쓰지 않습니다. Prod Compose의 기존 `FORWARDED_ALLOW_IPS=*`는 host port가 없는 private app network 계약으로 보존하며 analytics CIDR allowlist로 대체하거나 확대하지 않습니다.

Kubernetes 생성기의 `[app].trusted_proxies`와 Helm의 `app.trustedProxies`는 backend `FORWARDED_ALLOW_IPS`로 전달됩니다. 실제 Ingress peer 범위를 명시해야 하며 기본값은 loopback 전용입니다. 정적 ConfigMap은 해당 환경 변수 key와 인라인 `trusted_proxies`를 함께 맞추고 backend를 rollout합니다. 검증은 공개 HTTPS slash URL의307 Location이 HTTPS인지, query/method가 보존되는지, 정규화 URL의 인증 거부가 유지되는지와 direct HTTP·비신뢰 peer의 위조 헤더 무시를 구분합니다. 공개 `ORIGIN`/OAuth URL은 내부 HTTP service URL과 별개입니다.

국가/origin 분석의 `backend_trusted_proxy_cidrs`·`frontend_trusted_proxy_cidrs` 및 `cluster_cidrs`는 **별도의 관측 권한**입니다. 기존 `FORWARDED_ALLOW_IPS` 변경이 분석 허용 목록을 채우지 않으며 그 역도 마찬가지입니다. Frontend adapter는 `ADDRESS_HEADER` 없이 socket peer를 보존하고 `TRAFFIC_ANALYTICS_PEER_IS_SOCKET=true`로 증명합니다. 실제 edge header overwrite와 전체 chain을 검토한 뒤 source별 analytics CIDR만 지정합니다.

운영 주의사항: Uvicorn이 HAProxy 등의 리버스 프록시 IP를 신뢰하게 되면, 프록시가 주입하는 `X-Forwarded-For`가 Uvicorn의 클라이언트 IP로 해석됩니다. 기존에 프록시가 비신뢰 상태여서 프록시 내부 VIP/IP 대역으로 발급되었던 세션 토큰은, `token_ip_binding_mode = "subnet"` 활성화 시 프록시 전환 직후 클라이언트 실제 공인 IP와의 서브넷 불일치로 401(토큰 출처 불일치)이 발생하여 재로그인이 요구될 수 있습니다. 이는 의도된 보안 바인딩 동작입니다.

운영자가 별도 mode 0600 env 파일에 `SECRET_KEY`, `OS_PASSWORD`, `AFTERGLOW_DATABASE_URL`,
HTTPS `ORIGIN`, HTTPS `PUBLIC_API_BASE`, 절대 경로 `TLS_CERTS_DIR`를 설정합니다.
`afterglow.conf`에는 해당 환경의 Keystone URL·사용자·domain/project 등 나머지 설정을
준비합니다. 인증서 디렉터리에는 실제 도메인에 유효한 certificate chain과 matching
unencrypted private key를 포함한 PEM을 둡니다. Mount는 read-only이고 인증서가
없거나 잘못되면 HAProxy가 시작하지 않습니다. 자동 self-signed 발급은 없습니다.

```bash
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml pull
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait

# Docker DNS round-robin pool: frontend/backend 각각 최대 10 replicas
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait --scale frontend=2 --scale backend=2
```

이미지 registry 기본값은 `ghcr.io/openstack-afterglow`입니다. 배포 시 검토한 `IMAGE_TAG`
또는 개별 service tag를 고정하세요. `AFTERGLOW_BACKEND_IMAGE`, `AFTERGLOW_FRONTEND_IMAGE`,
`AFTERGLOW_WORKER_IMAGE`, 각 sibling의 `*_API_IMAGE`/`*_WORKER_IMAGE`에는 tag 또는 digest를
포함한 **완전한 image reference**를 지정할 수 있습니다. 현재 Afterglow CI는 amd64를
발행하므로 ARM에서 published 이미지를 실행하려면 호환 manifest 확인 또는 명시적
`DOCKER_DEFAULT_PLATFORM=linux/amd64` emulation이 필요합니다. Dev 소스 빌드는 native입니다.

Backend와 Notion worker가 사용하는 `afterglow-crypto`의 정본은 이 저장소의
`services/afterglow-crypto`입니다. uv는 이를 regular path distribution으로 설치하므로
최종 image가 build-context source path를 필요로 하지 않습니다. Worker image를 게시하기
전에는 실제 배포 architecture로 build한 뒤 최종 image 안에서 다음 smoke를 실행합니다.

```bash
docker buildx build --platform linux/amd64 --target worker --load \
  -t afterglow-worker:test .
npm run test:worker:image -- afterglow-worker:test
```
Notion worker는 SIGTERM/SIGINT에서 대기·동기화 task를 취소하고 스케줄러와 DB 연결을
정리합니다. 배포 전에는 최종 이미지의 기본 `python -m app.notion_worker` 명령을 격리해서
실행하고, 초기 대기 또는 동기화 확인 사이클 뒤 정상 `docker stop`이 timeout 내 exit 0으로
끝나는지도 확인하세요. Crypto smoke 성공과 실제 Notion 동기화 성공은 별도 증거입니다.



일반 경로의 기본 운영은 이미 설치된 형제 서비스의 **Keystone internal catalog endpoint**로
통신합니다. 운영 backend/Notion worker는 unset endpoint를 덮어쓰지 않으므로 TOML 또는 카탈로그를
사용합니다. 명시적인 `SERVICE_*_INTERNAL_URL`/TOML override는 신뢰된 **HTTPS** URL만
허용하고 일반 경로의 빈 환경 변수는 카탈로그를 선택합니다. 위 Palimpsest 패키지 경로에는
신뢰된 nonempty URL이 필수이며 없으면 503입니다. 같은 호스트에 형제 서비스를 이미지로
설치해야 할 때만 `--profile waygate`, `--profile drover`, `--profile lumen`,
`--profile palimpsest`를 명시합니다. 이 API·worker는 각각 migration/bootstrap 완료 뒤
시작합니다. `--profile notion`은 선택적 Notion worker입니다.

- 각 sibling의 외부 운영 DB URL, Keystone service credentials, callback URL과 기존
  암호화 키를 준비합니다. Dev의 `dev` DB 계정이나 local snapshot을 복제하지 않습니다.
- Drover는 `DROVER_OS_SERVICE_PROJECT_ID`에 전용 service project UUID가 필요합니다.
- Lumen은 `LUMEN_CHECKPOINTER_POSTGRES_URL`, `LUMEN_ENCRYPTION_KEY`, 공유
  `LUMEN_MCP_SERVICE_TOKEN`과 catalog에 공개한 Afterglow endpoint인
  `LUMEN_MCP_CONTROL_PLANE_URL`을 설정합니다. `http://backend:8000`은 운영 값이 아닙니다.
- 선택 API catalog URL은 운영 DNS·인증서에 맞는 `https://<service-host>:8010/v1` 등
  HAProxy listener를 가리켜야 합니다. 이 Compose는 Keystone catalog를 자동 변경하지
  않습니다. Profile을 끈 서비스는 HAProxy 시작을 막지 않으며 해당 listener만 503입니다.

---

## System 관리자 서비스 작업의 native 선행 조건

Afterglow는 현재 human system authority·선택 target 경계를 확인하고 원본 credential을 전달한다. 실제 service action은 native Lumen·Drover·Waygate·Palimpsest의 `oslo.policy`가 인가하며 BFF의 고정 service leaf-route 규칙으로 운영자 YAML을 덮어쓰지 않는다. 이것은 native 공급자 권한을 발급하거나 운영 IAM을 변경하는 기능이 아니다. Native directory reader는 exact user/project/domain, 현재 user-group membership, raw user/group system assignment, 전체 role catalog/inference를 읽어야 한다. `effective=True` system 조회가 비어 있어도 raw grant와 ID graph가 권위이며 불완전한 응답·읽기 장애를 빈 성공으로 처리하지 않는다.

Drover·Waygate의 **실제 provider 변경**에는 운영자가 미리 등록한 별도 non-admin executor가 대상 프로젝트의 필요한 provider 역할을 가지고 있어야 한다. 요청자에게 프로젝트 역할을 추가하지 않는다. Native의 private TOML에서 다음 쌍을 설정한다. 빈 쌍은 미설정이며 실행은503으로 차단된다. Password는 source·frontend·public ConfigMap에 넣지 않는다.

```toml
# Waygate private runtime TOML
[admin_executor]
user_id = ""
password = ""

# Drover private runtime TOML
[drover]
system_admin_executor_user_id = ""
system_admin_executor_password = ""
```

Waygate executor는 native `member`와 그 `reader` 범위만 허용한다. Drover는 기존 `delegated_required_roles`·`delegated_optional_roles`의 provider-only ceiling을 사용한다. Admin/service 역할·현재 user/home-domain/target-domain 비활성화·권한 회수는 새 I/O를 차단하며 서비스 운영자 자격이나 요청자 impersonation으로 대체하지 않는다. Kolla는 각 native 저장소의 defaults/precheck/private template을 사용한다. 로컬 Compose는 루트 `afterglow.conf`를 native API/worker가 함께 읽는다. Afterglow의 K8s/Helm 생성기는 별도 native 서비스를 배포하지 않으므로 이 비밀을 Afterglow ConfigMap에 복제하거나 자동 role-grant 경로를 추가하지 않는다.

새 writer 전에 native API/worker를 drain·중지하고 **Drover005 / Waygate007**을 각 서비스 정본 migrate 경로로 적용해야 한다. Palimpsest Hub offline bootstrap은 기존 key table에 nullable `admin_issuer_context`를 추가하고 upload/publication의 key audit ID를 nullable로 확장한다. 기존 key의 issuer를 human admin으로 backfill하지 않는다. Lumen은 기존 capability JSON에 원본 reduced-credential의 nonsecret source/issued-role-ID ceiling을 보존하며 새 schema는 추가하지 않는다. 과거 run에 없는 원본 provenance를 복원했다고 간주하지 말고 기존 실행·복구/settlement와 새 I/O 경계를 native 운영 지침대로 drain·분리한다.

새/기존 writer의 schema·queue 호환성, backup/restore와 rollback 제한, 실제 directory RBAC 및 Nova/Neutron 등의 provider policy는 별도 운영 qualification이다. Local HTTP/SDK·SQLite·합성 공급자 smoke는 실제 cloud VM/K3s 준비 완료나 Kolla 배포의 증거가 아니다. 검증한 조건과 남은 공백은 [서비스 작업 검증 기록](testing.md#system-관리자의-서비스-작업-검증-2026-10-17-local-only)을 따른다.

## 서비스별 oslo.policy 운영

Lumen·Drover·Waygate·Palimpsest는 실제 OpenStack `oslo.policy`의 등록 기본 규칙과 운영자 YAML override를 사용한다. 기본 파일은 각각 `/etc/lumen/policy.yaml`, `/etc/drover/policy.yaml`, `/etc/waygate/policy.yaml`, `/etc/palimpsest/policy.yaml`이다. 각 서비스의 private TOML `[oslo_policy]`에서 `policy_file`·`policy_dirs`를 선택한다. Afterglow의 공용 TOML·ConfigMap에 네 서비스 정책이나 비밀을 혼합하지 않는다.

기본 정책 sample은 해당 서비스를 설치한 환경에서 `oslopolicy-sample-generator --namespace <service> --output-file /tmp/<service>-policy.sample.yaml`로 생성한다. 코드의 등록 기본값은 유지되므로 운영 파일에는 변경할 action만 둔다. 기존 native role 이름을 그대로 쓰며 `drover_admin`을 `drover-admin`으로 rename하거나 별칭 role을 생성할 필요가 없다. 예시는 현재 Drover 등록 이름을 사용한다.

```yaml
"drover:clusters:create": "role:admin or role:drover_admin"
"drover:clusters:delete": "role:admin or role:drover_admin"
"drover:clusters:get": "role:admin or role:drover_admin or role:drover_reader"
"drover:clusters:list": "role:admin or role:drover_admin or role:drover_reader"
```

표준 `role:`, `rule:`, `and`·`or`·`not`·괄호·target 비교를 사용할 수 있다. YAML은 비어 있지 않은 rule 이름에서 문자열 check expression으로 가는 mapping이어야 한다. `!`는 거부, `@`와 따옴표로 명시한 빈 문자열은 허용이다. `null`·boolean·list·object 값을 빈 허용 규칙으로 취급하지 않으며 잘못된 문서·파싱 오류는 `503`으로 닫고 수정한 파일은 다시 평가한다. `policy.d`를 사용하려면 main `policy.yaml`이 있어야 하며 override가 없으면 `{}`를 쓴다. 파일 변경은 native Enforcer가 다음 평가에서 읽으며 API와 worker에 같은 파일 집합을 mount한다. Unknown action·잘못된 정책·읽기 실패를 전권 fallback으로 처리하지 않는다. YAML 허용은 인증·project/resource/user ownership·원래 credential/key ceiling·verified human system-only 경계를 해제하지 않는다.

개발 Compose는 정책 파일을 mount하지 않고 서비스 코드의 기본값을 사용합니다. 운영 Compose는 `./policy/<service>`를 기본 host directory로 mount하며, 서비스별 `LUMEN_POLICY_DIR`·`DROVER_POLICY_DIR`·`WAYGATE_POLICY_DIR`·`PALIMPSEST_POLICY_DIR`로 외부 운영자 디렉터리를 선택할 수 있다. Directory bind는 read-only이고 atomic file replacement도 반영한다. 운영 파일·API/worker UID의 읽기 권한은 운영자가 준비한다. Kolla는 각 native role의 config directory와 동일 정책 파일을 사용한다.

Palimpsest Kolla는 비밀 `/app/palimpsest.conf`의 root:root `0640`을 그대로 유지한다. Nonroot Hub는 읽을 수 있는 정책 전용 `/etc/palimpsest/palimpsest.conf`를 `PALIMPSEST_CONFIG`로 선택한다. 해당 TOML은 `[oslo_policy]`의 `policy_file = "/etc/palimpsest/policy.yaml"`·`policy_dirs`만 포함하며 read-only 정책 directory 안에 root:root `0644`로 둔다. 비밀 TOML을 공개하거나 runtime user/group을 높여 정책 파일 읽기를 해결하지 않는다.

Lumen의 Nova managed guest에 사용자 정책을 적용하려면 운영자가 guest 내부 정책 파일 배포와 API/worker의 같은 설정을 별도로 준비·검증해야 한다. 호스트 Kolla directory mount만으로 이미 실행 중인 guest에 파일이 전달되지는 않는다.

**전환 순서:** 정책 지원 native API/worker와 원본 scope·system/provider 선행 조건을 먼저 배포·검증한다. 같은 원본 caller로 `GET /v1/policy/capabilities`의 `service`, `actions`, `capabilities` 및 실제 허용/거부 API를 확인한다. 이후 Afterglow 관리자 preset 미리보기의 추가 project edge·제거 service edge와 보존 role ID/직접 할당을 검토하고 명시적으로 적용한다. 로그인·조회·startup은 기존 운영 edge를 자동 삭제하지 않는다. 구형 native 서비스가 남은 상태에서 service edge만 제거하면 접근이 끊길 수 있으므로 mixed-version cutover를 승인된 운영 절차 없이 실행하지 않는다.

공급자 제약·원래 인증 scope와 현재 policy는 별개다. `drover_admin`만으로 Nova member나 tenant credential을 발급하지 않는다. Guest provider application credential은 필요한 최소 native role로 제한하며 서비스 role 목록을 VM user-data에 직접 기록하지 않는다. 실제 cloud의 크기 오류·VM/guest 수용은 해당 cloud 정책과 생성 payload를 별도로 확인한다. 이 source 변경만으로 운영 VM 문제 해결·IAM 변경·배포를 선언하지 않는다.

참고: [OpenStack 등록 기본값과 generator](https://docs.openstack.org/oslo.policy/latest/user/usage.html), [policy.yaml 문법과 reload](https://docs.openstack.org/oslo.policy/latest/admin/policy-yaml-file.html), [policy_file·policy_dirs 설정](https://docs.openstack.org/oslo.policy/latest/configuration/index.html).

## kolla-ansible 배포

DMSLab 정식 배포는 배포서버 `172.30.0.50`의 `/etc/kolla`에서 다음 두 표준 명령을 순서대로 실행합니다. `control`과 `compute`는 반드시 전체 그룹으로 선택하고 controller를 개별 분할하지 않습니다. 추가 옵션은 `--limit`와 `--tag`/`--tags`만 허용하며, 긴 실행에 임의의 3600초 제한을 두지 않습니다.

```bash
cd /etc/kolla
kolla-ansible reconfigure -i multinode --limit compute
kolla-ansible reconfigure -i multinode --limit control --tags afterglow,lumen,waygate,drover,palimpsest
```

각 명령의 전체 recap과 대상별 이미지 digest·health를 확인하고, 공개 readiness와 실제 사용자 경로를 별도로 검증합니다. 두 명령의 inventory/tag에 포함되지 않는 별도 plugin 호스트는 성공으로 간주하지 않고 별도 확인·승인합니다. 실행 전에는 공유 DB writer, migration 및 복구 조건을 확인하고 기존 설정·키·데이터를 보존합니다. 과거 1.30.22의 `--limit` 없는 실행과 `--skip-tags haproxy`는 당시 배포 receipt이며 현재 기본 명령이 아닙니다.
Keystone의 버전 없는 기본 endpoint는 version discovery용 HTTP `300`과 v3 목록을 반환할 수 있습니다. Afterglow precheck는 v3가 확인되는 유효한 Keystone `300` 또는 `/v3`의 `200`을 허용합니다. 그 외 300 응답, 5xx, malformed discovery 문서, TLS·연결 오류는 계속 차단합니다. 이 동작은 `globals.d` override 없이 Kolla 기본값을 사용할 수 있게 하며 운영자 설정을 재생성하거나 제거하지 않습니다.

**Kolla toolbox 인증 (2026.1 이상):** Kolla의 `openstack_auth`는 bootstrap용 password만 제공할 수 있다. `openstack.cloud` 호출에는 `auth: "{{ openstack_auth }}"`와 `cloud: "{{ openstack_auth_cloud }}"`를 함께 전달한다. CLI용 `kolla` 항목은 각 Afterglow controller의 toolbox에서 Kolla가 만든 `openstack_auth_cloud` 항목을 복제하고 password override만 병합해야 한다. controller1에만 설정하지 않는다. Manila precheck의 `share list --limit 1`은 설정된 microversion과 native 인증·endpoint 접근을 함께 확인하며, 실패하면 자세한 오류는 `no_log` 상태로 확인 가능한 인증정보를 출력하지 말고 별도 읽기 전용 toolbox 명령으로 진단한다.

최초 한 번 [Kolla 설치·설정 가이드](../deploy/kolla/README.md)에 따라 다음을 준비합니다.

- `/etc/kolla/multinode`의 `afterglow`, `lumen` 그룹과 기존 OpenStack inventory
- 실제 Python3.11+ Kolla 가상 환경에 명시 설치한 `afterglow-kolla` root 배포 자산과, 검토된 operator lock의 `drover`·`lumen`·`waygate`·`palimpsest-client` tag/version에 일치하는 네 sibling 역할 패키지. 이미지 tag나 checkout 버전만으로 설치 역할을 판단하지 않습니다. [`deploy/kolla/operator/uv.lock`](../deploy/kolla/operator/uv.lock)의 기존 sibling pin은 이번 패키징 변경에서 승격하지 않았으며 `afterglow-kolla`도 이 lock의 dependency가 아닙니다.
- `/etc/kolla/config/afterglow/globals.yml` 및 `secrets.yml`, globals.d 연결
- 기존 MariaDB·Valkey, Lumen PostgreSQL 설정, 고정 이미지와 API 공개 경로
- 대상 호스트에서 암호 입력 없이 sudo를 사용할 수 있는 배포 SSH 계정
- stock `site.yml`에 서비스 플레이북을 연결하는 설치된 `share/afterglow/kolla/install.sh`

**Afterglow root 패키지의 명시 설치·등록:** `afterglow-kolla`는 backend의
`afterglow-api`와 별개인 배포 자산 distribution입니다. 검토된 source checkout
또는 실제 wheel 경로를 지정해 같은 Kolla 가상 환경에 설치합니다. Operator
manifest와 이 배포 자산 패키지는 Python 3.11 이상을 요구합니다.
아래 설치는 검증된 불변 release tag의 정확한 version을 사용한다. `afterglow-kolla`는 root package로 release tag에 포함되며 PyPI 게시를 전제하지 않는다.

```bash
# 실제 패키지를 포함하는 검토된 불변 tag가 발행된 후 X.Y.Z를 대체
cd /etc/kolla
uv add --no-sync --tag X.Y.Z \
  "afterglow-kolla @ git+https://github.com/openstack-afterglow/openstack-afterglow.git"
# pyproject.toml과 uv.lock 변경 검토 후 동기화
UV_PROJECT_ENVIRONMENT=/etc/kolla/.venv uv sync --locked --inexact --no-install-project
```

미발행 source 검토 시에는 다음 local artifact 중 하나를 사용합니다.

```bash
# 검토된 checkout의 절대 경로: editable이 아닌 wheel로 설치
uv pip install --python /etc/kolla/.venv/bin/python \
  --reinstall-package afterglow-kolla /absolute/path/to/afterglow
# 또는 검토한 실제 wheel 경로와 version을 지정
uv pip install --python /etc/kolla/.venv/bin/python \
  --reinstall-package afterglow-kolla \
  /absolute/path/to/afterglow_kolla-X.Y.Z-py3-none-any.whl
```

검토된 artifact를 갱신할 때는 같은 version의 wheel을 포함해
`--reinstall-package afterglow-kolla`를 유지합니다. 이미 설치된 version만
보고 건너뛰지 않고 해당 package의 cache를 refresh하고 재설치하도록 강제합니다.

**PyPI 이름 충돌:** 공개 index의 `afterglow`는 관련 없는 프로젝트입니다.
`pip install afterglow`, `pip install -U afterglow` 및 동등한 `uv` 명령을
이 통합의 설치·갱신에 사용하지 않습니다. 새 distribution 이름은
`afterglow-kolla`이며 대응 release가 PyPI에 발행되었다고 가정하지 않습니다.
디렉터리 이름 `share/afterglow/kolla`는 그대로 유지합니다.

`pip`도 같은 Kolla interpreter와 명시 artifact로 설치할 수 있습니다.

```bash
/etc/kolla/.venv/bin/python -m pip install --force-reinstall --no-deps \
  /absolute/path/to/afterglow_kolla-X.Y.Z-py3-none-any.whl
# 검토된 non-editable checkout 절대 경로를 wheel 대신 지정할 수도 있습니다.
```

**기존 distribution 이관(설치되어 있을 때만):** 같은 환경에 예전
`openstack-afterglow`가 설치되어 있다면 **먼저 제거한 다음**
`afterglow-kolla`를 설치합니다.

```bash
uv pip uninstall --python /etc/kolla/.venv/bin/python openstack-afterglow
# 그 다음 위 명령으로 검토된 afterglow-kolla source/wheel 설치
# pip 대안: /etc/kolla/.venv/bin/python -m pip uninstall openstack-afterglow
```

두 이름은 동일한 private `share/afterglow/kolla` 파일을 소유하므로 공존시키지
않습니다. 새 패키지를 먼저 설치하고 이전 것을 제거하면 새 자산도 삭제될 수
있습니다. 이미 둘 다 설치했다면 이전 distribution을 제거한 뒤 검토된 artifact로
`afterglow-kolla`를 반드시 재설치합니다. 설치기는 이전 distribution metadata가
남으면 등록을 거부합니다. 제거부터 재설치·등록 완료까지 Kolla를 실행하지 않습니다.
안정 링크는 이 사이 잠시 끊길 수 있습니다. 기존 source checkout·설정·비밀값이나
관련 없는 자산을 삭제하지 않습니다. Checkout 링크만으로 예전 distribution 설치를
판단하지 않으며, 이 조건부 절차는 production 이관을 수행했다는 보고가 아닙니다.

패키지는 `<environment-prefix>/share/afterglow/kolla`라는 private 경로의
Afterglow role·aggregate playbook·helper·sample·installer를 소유합니다.
설치기는 active Python의 distribution metadata로 소유권을 확인한 뒤
Kolla의 `ansible/roles/afterglow`와 `ansible/afterglow-site.yml`을 각각
private `ansible/roles/afterglow`와 `site.yml`로 연결합니다. 이 안정 symlink
경로 자체에는 wheel이 role 파일을 쓰지 않으므로 기존 checkout 링크를
통해 사용자 source를 덮어쓰지 않습니다. 네 sibling role은 각 root 패키지의
실제 디렉터리로 유지하며 설치기는 임의 복제하거나 교체하지 않습니다.

```bash
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash /etc/kolla/.venv/share/afterglow/kolla/install.sh
```

기존 checkout 링크가 같은 root라면 위 명령에
`AFTERGLOW_REPO_DIR=/absolute/path/to/the/legacy/afterglow`를 명시합니다.
두 링크의 현재 `readlink` text가 각각 그 경로의
`deploy/kolla/ansible/roles/afterglow`와 `deploy/kolla/site.yml`에 **정확히**
일치할 때만 private package 자산으로 전환합니다.

Role과 aggregate playbook의 옛 checkout이 서로 다르면 각각 확인한 **전체 절대
링크 text**를 다음처럼 별도 지정합니다. 한 링크의 root에서 다른 값을 추측하지
않습니다.

```bash
AFTERGLOW_LEGACY_ROLE_TARGET=/absolute/old-role-checkout/deploy/kolla/ansible/roles/afterglow \
AFTERGLOW_LEGACY_SITE_TARGET=/absolute/old-site-checkout/deploy/kolla/site.yml \
AFTERGLOW_OPERATOR_LOCK=/absolute/path/to/the/synced/operator/uv.lock \
KOLLA_ANSIBLE_BIN=/etc/kolla/.venv/bin/kolla-ansible \
KOLLA_ANSIBLE_DIR=/etc/kolla/.venv/share/kolla-ansible \
bash /etc/kolla/.venv/share/afterglow/kolla/install.sh
```

각 explicit target은 해당 `AFTERGLOW_REPO_DIR` fallback보다 우선합니다.
두 경로를 모두 먼저 검사하고 다른 링크·실제 파일·디렉터리는 거부합니다.
상대 경로는 허용하지 않으며 기존 checkout 파일은 변경하지 않습니다. Checkout의
`deploy/kolla/install.sh`를 직접 실행하면 그 checkout을 legacy 경로의
기본값으로 사용하고, 설치된 script는 legacy 전환 시 명시 변수가 필요합니다.
이 변수들은 이전 링크의 신원일 뿐 새 역할 source 선택자가 아닙니다.
기존 exact package 링크는 그대로 유지합니다. 퇴역 sibling checkout 링크는
[별도의 exact-match 절차](../deploy/kolla/README.md#1-legacy-symlink-migration)를
따라 정리하며 이 두 링크의 자동 전환과 혼동하지 않습니다.

설치기에는 해당 Kolla 환경을 실제 동기화한 검토된 lock을
`AFTERGLOW_OPERATOR_LOCK`으로 반드시 지정합니다. 패키지에 포함된 lock은
더 오래될 수 있으므로 자동 선택하지 않습니다. 이 설정은 package를 설치하지 않습니다.
현재 저장소 operator lock의 승격, 운영 venv 동기화와 운영 배포는 별도 승인입니다.
이번 source/package 변경만으로 production 설치·배포·service restart·이미지 발행
또는 실제 사용자 경로 수용이 수행되었다고 보고하지 않습니다. 기존 설정·비밀값을
sample로 덮어쓰지 않습니다.

표준 Kolla 실행은 stock `site.yml`의 marker-delimited `afterglow-site.yml`
import에 의존합니다. 역할 링크만으로는 충분하지 않으며 Kolla 재설치가 stock
파일을 교체하면 설치기를 다시 실행해 import를 복원해야 합니다.
`--list-tasks`에서 활성 custom play를 확인하는 것은 dispatch 증거일 뿐
migration·서비스 기동·운영 health 증거가 아닙니다. 이 import 등록은 custom
playbook·wrapper 없이 아래 표준 명령을 유지합니다.

```bash
source /etc/kolla/.venv/bin/activate
cd /etc/kolla
kolla-ansible deploy -i multinode
```

이 명령은 활성화된 stock OpenStack 서비스도 실행합니다. Afterglow/Lumen만
설정 반영할 때는 같은 명령에 `--tags afterglow,lumen`을 추가합니다.
custom service와 HAProxy 플레이에 `become: true`가 선언되어 있어 별도
`--become`, `-p`, `-e @...` 인자가 필요하지 않습니다.

```bash
kolla-ansible prechecks -i multinode --tags afterglow,lumen
kolla-ansible reconfigure -i multinode --tags afterglow,lumen
```

Kolla는 매 `genconfig`/`reconfigure`/`upgrade`에서 현재 globals/passwords(연결된 plugin globals/secrets 포함)로 native base를 다시 만들고, `afterglow_operator_config_source`가 지정한 TOML의 **존재하는 key만** 최종 병합합니다. False·0·빈 문자열·빈 배열도 override입니다. 원본은 수정하지 않고 backend/API·Notion worker·bootstrap·policy seed가 같은 private `afterglow.generated.conf`를 `/app/afterglow.conf`로 읽습니다. 과거 final-wins layer와 config-owned backend/worker 환경변수는 더 이상 명시한 값을 덮지 않습니다. Frontend는 effective backend와 별도 public override를 closed allowlist로 투영합니다.

직접 편집할 파일은 sparse operator source이고 generated 파일은 아닙니다. 전체 예시를 operator source로 복사하면 secret/DB URL까지 전부 고정되어 native rotation이 반영되지 않습니다. 전환 전 실제로 고정하려는 key만 남기고 연결 DB·서명/암호화 키를 검토하세요. Key를 source에서 제거하면 다음 생성에서 현재 native 값으로 돌아갑니다. `genconfig`는 파일 생성이며 실행 중 process의 hot reload가 아닙니다. 적용은 승인된 native prechecks/reconfigure 절차를 따릅니다.

### 볼륨 자동 백업의 다중 컨트롤러 실행

- 이 dispatcher를 포함한 동일 backend 소스를 모든 replica에 적용하고, 같은 Redis/Valkey primary·logical DB와 기존 `afterglow:auto_backup` namespace를 사용합니다. Controller마다 독립 Redis를 띄우면 분산 조정이 되지 않습니다. 기존 Redis/Sentinel 설정 경로를 유지하며 새 scheduler 설정·cron·worker service를 추가하지 않습니다.
- 각 API process의 hostname/PID/random incarnation은 자동 생성됩니다. 리더 하나만15초 정책 스캔을 수행하고, 새 작업·사라진 소유자의 작업을 살아 있는 process들의 배정 개수 기준으로 분배합니다. 정상 pending/active 소유권은 유지하며 동일 volume/slot 중복 제출은 별도의90초 renewable lease/durable journal로 방어합니다. Worker 수가 다르면 물리 controller별 가중치는 같지 않습니다.
-45초 member/leader lease와10초 heartbeat는 Redis server time을 사용합니다. SDK 실행과 스캔은 독립이고, 정상 종료는 SDK drain 뒤 회수합니다. Hard crash 인계는 membership/leader 만료와 다음 heartbeat/poll, 해당 볼륨의 남은90초 lease를 기다립니다. 진행 중인 Cinder data copy를 취소하거나 재시작하는 기능이 아닙니다.
- 정책·slot·active journal은 캐시가 아닌 정본입니다. Redis persistence/backup·failover 데이터 보존과 controller 시간 동기화를 유지합니다. Key 삭제/독립 Redis/journal 유실을 복구 작업으로 사용하지 않습니다. Redis 조정 불능에는 새 백업을 local로 실행하지 않으며, 이미 접수되었거나 결과가 불명확한 백업은 재발행하지 않습니다.
- 1.30.16 전환은 구형 process가 새 membership/assignment에 참여하지 않으므로 혼합 cohort의 rolling upgrade로 수행하지 않습니다. 기존 API·Notion worker 전체를 drain·중지한 뒤 같은 새 버전으로 함께 교체합니다. [SQL088/089 및 writer cohort 업그레이드 순서](#13016-업그레이드-sql-088089와-writer-cohort)를 따르세요. 2026-10-14 운영 전환은 이 순서로 완료했으며 [운영 receipt](testing.md#production-rollout-2026-10-14)에 기록합니다. Cold DB/Redis restore 검증은 live Cinder data copy/restore 증거가 아닙니다.

### 공유 background process의 다중 컨트롤러 분배

- 모든 Afterglow API·Notion worker replica는 같은 Redis/Valkey primary·logical DB와 같은 SQL DB를 사용해야 합니다. Namespace는 `afterglow:background:api`(API 유지보수 역할), `afterglow:auto_backup`, `afterglow:builds`, `afterglow:notion:work`, `afterglow:db_auto_backup`, `afterglow:worker_runtime:<mode>:<hash>`입니다. 새 설정 키·cron·worker service는 없습니다.
- API의 snapshot·block-consumer·host-health·GPU exporter 보안 그룹 재부착(`gpu-monitoring-security-groups`, `[monitoring] auto_sg_enabled`와 `scrape_cidr`가 있을 때)·Swift trash·MCP·Cloud Shell 정리 루프는 설정된 역할만 살아 있는 API process에 나뉘며, process가 합류·이탈하면 재분배합니다. Cinder/Trove 백업·Notion 대상·build/import·worker-runtime 대상은 모든 process가 참여하고 leader만 registry를 발행합니다. 분배는 process 단위이므로 controller별 worker 수가 다르면 물리 가중치는 같지 않습니다.
- 정상 종료(SIGTERM)는 진행 중 SDK·HTTP를 drain한 뒤 lease를 회수하고 membership에서 빠집니다. Hard crash 인계는45초 membership 만료와 다음 heartbeat/scan을 기다리며 해당 대상의 남은90초 execution lease를 우회하지 않습니다. Leader crash 동안에도 정상 실행자의 배정은 후계 leader 스캔까지 유지됩니다.
- Worker runtime 관리는 Docker는 Engine ID, Kubernetes는 `notion-worker` Deployment UID 단위로 조정합니다. Kubernetes는 기존 Deployment `get`과 `deployments/scale` `patch` 권한만 쓰며, scale PATCH에 UID·resourceVersion precondition을 포함하므로 재생성·동시 변경된 Deployment는 409로 거부되고 다음 주기에 다시 읽습니다.
- 이미 접수되었거나 결과가 불명확한 CREATE·백업은 재발행하지 않고 관측합니다. 이 보장은 공유 Redis persistence·failover 데이터 보존, 시간 동기화와 모든 replica의 동일 버전 전환을 전제로 합니다. 구형 process와 혼합 실행하지 말고 전체 API·worker를 함께 교체하세요. Drover·Lumen·Waygate·Palimpsest Hub는 각 저장소의 rollout 절차(구형 SQL worker·controller 중지 후 교체)를 따릅니다.

### 애플리케이션 이미지 채널 자동 해석 및 롤백

표준 Kolla 환경에서 Afterglow, Drover, Waygate, Lumen, Palimpsest의 application image는 `*_image_tag: "latest"`(또는 게시된 `stable`) 채널을 기본으로 따릅니다.
- `kolla-ansible`의 `prechecks`, `pull`, `deploy`, `reconfigure`, `upgrade` 실행마다 서비스별 첫 번째 대상 컨트롤러에서 Docker descriptor API로 manifest/index sha256 다이제스트를 해석합니다. `--limit`과 serial batch를 따르며 다음 명령은 채널을 새로 해석합니다.
- 태그를 생략한 image ref도 implicit `latest`로 해석합니다. 레지스트리 주소의 포트(`registry:5000/repository`)는 이미지 태그가 아니며, 컨트롤러별로 원래 bare ref를 pull하지 않습니다.
- 한 실행에 포함한 컨트롤러의 component enable flag는 동일해야 합니다. 차이가 있으면 첫 레지스트리 조회·역할 실행 전에 중단합니다. 서로 다른 배치는 동일한 flag를 가진 대상별로 `--limit`을 지정합니다.
- Published-image consumer는 첫 대상에 해당 서비스의 완료된 selection이 있어야 합니다. 앞 서비스가 남긴 readiness/ref는 재사용하지 않으며, 첫 대상이 비활성/source mode이고 이후 대상만 published mode인 경우 해당 소비자를 실행하기 전에 차단합니다. 이런 대상은 `--limit`으로 분리합니다.
- 해석된 불변 다이제스트는 해당 실행의 모든 serial batch에 동일하게 공유되므로, 롤링 배포 중 컨트롤러 간 버전 불일치가 발생하지 않습니다.
- 해석 단계는 레이어를 pull하지 않습니다. `pull`은 다운로드만 하며 컨테이너 교체는 `deploy`·`reconfigure`·`upgrade`에서 수행합니다. 레지스트리 조회 실패 시 이전 이미지로 넘어가지 않고 해당 rollout을 차단합니다.
- 특정 릴리즈 고정 또는 롤백이 필요한 경우 `globals.yml`에 명시적인 `*_image_ref`(예: `afterglow_backend_image_ref: "ghcr.io/openstack-afterglow/afterglow-api@sha256:<digest>"`)를 선언하면 레지스트리 동적 해석을 건너뛰고 해당 다이제스트가 유지됩니다.
- 기존 globals/globals.d/CLI extra-vars에 mutable 또는 bare `*_image_ref`가 있으면 제거하고 `*_image_tag`로 채널을 선택합니다. Native Kolla extra-vars는 `set_fact`보다 우선하므로 해석한 digest를 덮어쓰는 ref는 역할 실행 전에 거부합니다. 고정 ref는 그대로 유지합니다.
- 비활성 component와 source-build mode는 이 해석을 건너뜁니다. 이미지 채널은 별도로 고정·승격하는 root-role Git 패키지나 DB migration 승인, 미래 버전의 API/schema 호환성을 대신하지 않습니다.
- stock Kolla 2025.2 기본 서비스와 datastore(MariaDB, Valkey, PostgreSQL)의 버전/다이제스트 고정은 변경되지 않습니다.

Notion worker만 복구할 때는 backend/frontend를 검증한 현재 manifest digest에
명시적으로 고정합니다. 이 ref가 없으면 `--tags afterglow`도 활성 component의 최신
채널을 함께 선택합니다. `/etc/kolla/config/afterglow/globals.yml`의
`afterglow_worker_image_ref`만 `ghcr.io/openstack-afterglow/afterglow-worker@sha256:<digest>`로
바꾸고 backend/frontend의 현재 pin은 유지합니다. SSH host identity를 먼저 검증하고,
배포 계정으로 `/etc/kolla`에서 다음 표준 경로를 실행합니다.

```bash
source /etc/kolla/.venv/bin/activate
cd /etc/kolla
kolla-ansible prechecks -i multinode --tags afterglow
kolla-ansible reconfigure -i multinode --tags afterglow
```

완료 판정에는 각 controller의 running image digest와 restart count, worker startup/error
로그뿐 아니라 `Notion target ... 동기화 완료` 로그와 배포 전보다 증가한
`notion_targets.last_sync`가 필요합니다. Container가 `running`이어도 실제 timestamp가
전진하지 않으면 복구되지 않은 상태입니다. Rollback은 이전 worker digest를 복원하고 같은
service-scoped reconfigure를 반복합니다.


배포 후 각 대상에서 `afterglow_backend`, `afterglow_frontend`, `lumen_api`,
`lumen_worker` 상태와 공개 health 경로를 확인합니다. liveness HTTP 200과
실제 DB·Redis·PostgreSQL 연결 또는 인증된 채팅 동작은 구분해 검증합니다.
`--limit`을 사용해도 DB 마이그레이션과 PostgreSQL은 첫 서비스 컨트롤러에
위임될 수 있으므로 해당 호스트의 설정과 공유 데이터 저장소도 필요합니다.

Afterglow의 Kolla 최종 설정은 `valkey` inventory 전체를 Sentinel 주소로 사용하고
Kolla의 monitor 이름으로 현재 master를 찾습니다. `redis_url`은 사용자명·
`valkey_master_password`·전용 DB index(기본 5)를 계속 전달하지만 첫 controller
주소를 고정 master로 취급하지 않습니다. Valkey promotion 뒤에는 Sentinel이
보고하는 master와 인증된 `/api/v1/auth/refresh` 쓰기 경로를 함께 확인하세요.
단순 health 200이나 replica에서 성공하는 `GET`만으로는 세션 쓰기 가능 여부를
증명하지 못합니다.

서비스 카탈로그 검증은 [등록 튜토리얼](openstack-service-catalog.md)을 참고하세요.

### GPU DCGM 수집을 Afterglow 서비스 디스커버리로 전환 (Kolla Prometheus)

DMSLab 운영의 `dgcm-exporter.yml`은 `openstack_sd_configs`의 `__meta_openstack_instance_flavor`를 `(?i).*gpu.*`로 거르지만, 현재 이 SD는 flavor 이름이 아니라 flavor UUID를 돌려주므로 어떤 GPU 인스턴스도 맞지 않습니다. Afterglow의 `GET /api/v1/sd/prometheus/targets`는 Nova의 flavor 이름과 설치기 자가 등록(`POST /api/v1/sd/dcgm/register`)을 모두 반영하므로 `http_sd_configs`로 읽는 새 job을 추가합니다. 버전 관리되는 파일은 `deploy/kolla/config/prometheus/prometheus.yml.d/dcgm-afterglow-sd.yml`입니다.

사전 조건과 주의:

- 운영 `afterglow.conf`의 `[monitoring] sd_token`이 비어 있으면(`""`) SD 엔드포인트는 503입니다. 줄 끝의 "secret.yaml에서 주입" 주석은 실제 주입을 의미하지 않습니다. 강한 무작위 값(`openssl rand -hex 32`)을 정하고 **같은 값**을 두 곳에 둡니다: `/etc/kolla/config/afterglow/backend/afterglow.conf`의 `sd_token`(0600)과 `/etc/kolla/config/afterglow/secrets.yml`의 `afterglow_monitoring_sd_token`. 값은 출력·커밋하지 않습니다. 변수가 없으면 템플릿 렌더링이 실패하므로 인증 없이 긁지 않습니다.
- 기존 `dcgm-exporter-internal/external` job(`dgcm-exporter.yml`)은 flavor UUID 때문에 아무것도 맞지 않았고, 새 job 확인 뒤 같은 VM이 두 job에서 수집되는 중복 시리즈를 막으려고 DMSLab 운영에서는 이 파일을 `prometheus.yml.d` 밖(`/etc/kolla/config/prometheus/disabled/`)으로 옮기고 `reconfigure --tags prometheus`를 다시 실행했습니다(2026-12-06). 되돌리려면 파일을 `prometheus.yml.d`로 복원하고 같은 reconfigure를 실행합니다.
- Prometheus가 `/etc/kolla/config/prometheus/prometheus.yml.d/`의 파일을 병합하므로 `kolla-ansible reconfigure --tags prometheus`가 prometheus_server를 컨트롤러별로 재시작합니다. 짧은 수집 공백이 생길 수 있습니다.

적용 순서(별도 승인된 변경 창에서):

```bash
source /etc/kolla/.venv/bin/activate && cd /etc/kolla
B=/etc/kolla/afterglow-release-backups/dcgm-http-sd-$(date -u +%Y%m%dT%H%M%SZ); sudo install -d -m 700 $B
sudo cp -p config/afterglow/backend/afterglow.conf config/afterglow/secrets.yml $B/; cp -a config/prometheus/prometheus.yml.d $B/
# 1) 토큰을 두 곳에 설정(값 출력 금지) 2) 새 job 파일 배치
# (저장소의 dcgm-afterglow-sd.yml을 배포 호스트로 복사해 config/prometheus/prometheus.yml.d/ 에 0664로 둔다)
kolla-ansible reconfigure -i multinode --limit control --tags afterglow --skip-tags haproxy    # backend가 토큰을 읽음
kolla-ansible reconfigure -i multinode --limit control --tags prometheus                       # 새 job 적용
```

검증: Bearer 토큰으로 SD 엔드포인트가 200과 `dcgm_exporter` 그룹을 반환하는지, Prometheus `/api/v1/targets`의 `scrapePool=dcgm-exporter-afterglow-sd`가 `up`인지, 등록된 GPU 게스트의 `DCGM_FI_DEV_GPU_UTIL{instance_id="<uuid>"}` 시리즈가 보이는지 확인합니다. 롤백은 백업한 `prometheus.yml.d`와 `afterglow.conf`/`secrets.yml`을 복원하고 같은 두 reconfigure를 반복합니다(새 파일을 지우면 job이 사라집니다).

---

## 전역 Cloud Shell 선택 배포

Cloud Shell은 Afterglow backend Pod/container 안에서 shell을 실행하지 않습니다. 운영자가 미리 만든 **전용 OpenStack 프로젝트**에서 사용자별·논리 프로젝트별 Cinder 홈과 세션별 Zun 컨테이너를 실행합니다. 일반 Afterglow 서비스 프로젝트, 사용자 tenant 프로젝트, Cloud Shell 프로젝트는 서로 달라야 합니다.

#### OpenStack 선행 조건

1. `afterglow-cloud-shell` 같은 전용 프로젝트를 하나 만들고 UUID를 고정합니다. 이름이 중복되면 활성화하지 않습니다.
2. Afterglow service user가 이 전용 프로젝트에서 Zun·Cinder·Neutron 자원을 관리할 역할을 받아야 합니다. 세션 정리는 owner 권한의 `stop=true` 삭제를 사용하므로 기본 policy에서는 `member`로 충분하며, Kolla Keystone setup은 기존대로 전용 프로젝트 `admin`을 부여합니다. 사용자 Keystone token으로 Zun/Cinder lifecycle을 관리하지 않습니다.
3. `network_id`는 선택 사항입니다. 비우면 전용 프로젝트의 기존 default-network 정책을 따릅니다. 선택 네트워크는 subnet과 external 연결이 필요하며 명시적 override는 전용 프로젝트 소유여야 합니다. `security_group`은 exact project-owned ID로 확정하고 실제 규칙이 모두 egress이며 ingress·remote-group/address-group이 없어야 합니다. Self-ingress가 있는 `default`는 거부되므로 별도 egress-only 그룹을 준비합니다. Kolla가 기존 규칙을 자동 변경하지 않으며 backend default-network 준비 정책은 유지합니다.
4. Zun, Kuryr, etcd, Docker/containerd Zun integration, Cinder-backed Zun volume mount와 하나 이상의 `zun-compute`를 준비합니다. Backend에서 Keystone/Cinder/Zun API와 Zun exec WebSocket endpoint에 접근할 수 있어야 합니다. Zun API는 container microversion 1.36 이상을 지원해야 하고, zun-compute는 Cinder volume을 attach해 처음 mount할 때 ext4로 format할 수 있어야 합니다.
5. Image 정본은 [openstack-afterglow/openstack-client](https://github.com/openstack-afterglow/openstack-client)이며 GitLab 최신화 소스와 Afterglow의 보안 bootstrap을 함께 빌드합니다. 기본은 `ghcr.io/openstack-afterglow/openstack-client:slim`(Debian), 대안은 `:alpine`입니다. 운영 설정에는 `linux/amd64`와 `linux/arm64` manifest의 실제 `@sha256:<manifest-digest>`를 사용하고 이동 태그나 bare image는 사용하지 않습니다. Afterglow monorepo는 별도 Cloud Shell image를 빌드하지 않습니다.
6. Cinder volume count/gigabytes와 Zun container/CPU/RAM quota는 **전용 프로젝트**에 적용합니다. 사용자 tenant quota를 Cloud Shell 용량으로 사용하거나 늘리지 않습니다. 최대 동시 세션은 전역 사용자당 1개지만 영구 홈은 사용자×논리 프로젝트마다 하나이므로 예상 project 수를 volume quota에 반영합니다.
7. **모든 eligible compute**에 `services/zun-cloud-shell`의 pinned native integration을 설치·qualification한 다음 strict backend를 활성화합니다. Stock Zun의 CPU shares는 quota가 아니고 container1.36에 임의 PID/rootfs/I/O 제어 옵션을 보내지 않습니다. Native proof가 없거나 불일치하면 셸은 `ready`에 도달하지 않습니다. 이 변경은 compute 이미지·rootwrap·네트워크를 자동 배포하지 않습니다.

기본 runtime 설정 예시:

```toml
[services]
zun = true
cloud_shell = true

[cloud_shell]
service_project_id = "<dedicated-project-uuid>"
image = "ghcr.io/openstack-afterglow/openstack-client@sha256:<64-hex-digest>"
image_pull_policy = "" # Zun 기본값; always / ifnotpresent / never 선택 가능
registry_id = "" # 비공개 registry는 전용 프로젝트의 Zun registry UUID
network_id = "" # 전용 프로젝트 default 네트워크
security_group = "cloud-shell-egress-only"
auth_url = "https://keystone.example.com:5000/v3"
interface = "public"
volume_type = "ceph"
home_size_gib = 5
cpu = 1.0
memory_mib = 1024
# 세 mandatory metadata 주소 + 실제 operator 관리망. Native compute와 exact 일치.
blocked_cidrs = ["169.254.169.254/32", "fd00:ec2::254/128", "fe80::a9fe:a9fe/128"]
idle_timeout_seconds = 1200
max_session_seconds = 3600
ticket_ttl_seconds = 60
reconcile_interval_seconds = 60
zun_websocket_origin = "wss://zun.example.com"
```

`auth_url`과 `zun_websocket_origin`은 backend가 신뢰하는 고정 HTTPS/WSS endpoint입니다. 브라우저에 공개되는 값이 아니며 redirect나 untrusted HTTP fallback을 허용하지 않습니다. `SECRET_KEY`는 관리 volume/container metadata HMAC에도 쓰이므로 홈을 유지하는 동안 회전하면 기존 리소스를 자동 채택하지 않습니다.

#### Native build·host qualification

`services/zun-cloud-shell`은 Zun commit `17a8a03d19ac0a063ff7bb7e54e8503bd60536cd`만 설치 대상으로 받습니다. `prepare_build.py`는 requirements commit·constraints/source digest·전체 입력 manifest를 검증하고 binary wheel만 다운로드합니다. 각 `linux/arm64`, `linux/amd64`용 Python3.12 builder에서 architecture-matching 승인 wheelhouse를 준비합니다. Wheel 없는 sdist를 networked install로 우회하지 말고 별도 offline builder에서 준비한 wheel을 제공합니다. 빌드는 network 없이 수행하며 approved digest-pinned base에 git·cc/static libc·nsenter·iproute2와 wheel의 native library가 필요합니다.

```bash
# 저장소 root. 각 architecture builder에서 TARGET_ARCH와 승인 base digest를 설정한다.
python services/zun-cloud-shell/prepare_build.py --prepare "services/zun-cloud-shell/build-inputs/${TARGET_ARCH:?}" --wheelhouse "${APPROVED_WHEELHOUSE:?}"
docker build --network none --platform "linux/${TARGET_ARCH}" --build-arg PYTHON_IMAGE="${APPROVED_NATIVE_BASE:?}" -f services/zun-cloud-shell/Dockerfile -t "afterglow-cloud-shell-native:${TARGET_ARCH}" services/zun-cloud-shell
docker build --network none --platform "linux/${TARGET_ARCH}" --build-arg COMPILER_IMAGE="${APPROVED_NATIVE_BASE}" -f services/zun-cloud-shell/sandbox/Dockerfile -t "afterglow-cloud-shell-holder:${TARGET_ARCH}" services/zun-cloud-shell
```

첫 Dockerfile은 installed-native 검증 image입니다. 운영 Kolla Zun image 자체를 자동 생성·승격하지 않습니다. 운영 builder도 같은 pinned pristine Zun source에 `install.py`를 실행하고 extension package를 설치해야 합니다. Installer는 index의 assume-unchanged/skip-worktree나 replace object를 신뢰하지 않고 전체 실제 bytes/mode·고정 anchor를 쓰기 전에 검증하며 이미 patch된 tree 재적용도 거부합니다. 기존 실행 중 파일을 덮어쓰지 말고 새 image의 loaded-driver/module 경로와 receipt digest를 확인합니다.

운영 Zun 설정의 `[afterglow_cloud_shell]`에는 `enabled=true`, 정확한 `service_project_id`/`service_user_id`, backend와 동일한 `blocked_cidrs`, 게시·확인한 holder의 digest-pinned `sandbox_image`, host-local worker들이 공유하는 `lock_path=/var/lib/zun/cloud-shell-locks`를 둡니다. Default는 disabled이며 사용자 label로 enforcement를 우회하지 않습니다. Root-owned effective rootwrap filter에 installer의 `afterglow-cloud-shell` registration(`afterglow_zun_cloud_shell.namespace.context`)을 반영하고 host `/proc/<pid>/ns/net` 및 `/var/run/docker/netns/*`가 실제 Docker daemon의 namespace와 동일하게 보여야 합니다. Remote Docker·다른 VM의 PID·필요한 host visibility/capability가 없는 topology는 지원하는 척하지 않고 거부합니다.

Native holder가 Kuryr network를 먼저 확보하고 host privsep가 **사용자 container 생성/시작 전** metadata/관리망 policy denial을 설치·readback합니다. Holder는 static `/pause`, UID65534·cap-drop-ALL·no-new-privileges·RO·CPU0.1/RAM32MiB/PID8/log없음이며 user container는 그 network namespace에 들어갑니다. Session당 holder overhead도 호스트 capacity에 포함합니다. User runtime은 CFS CPU0.01..1.0, RAM256..1024MiB/swap동일, PID512, RO rootfs, tmpfs128MiB/shm64MiB, json-file8m×3, private runc/no-restart를 확인합니다. 최초 setuid bootstrap을 깨는 container-wide no-new-privileges/cap-drop-ALL/nosuid를 user workload에 임의 추가하지 않습니다.

Mandatory deny는 IPv4 metadata와 두 IPv6 metadata 경로뿐이며 실제 관리망은 운영자가 추가해야 합니다. CLI가 필요한 catalog endpoint까지 차단하지 않도록 positive control과 함께 검증합니다. Lifecycle/show/sync/exec·동시 reboot/readback, 정확한 user-before-holder/own-port cleanup, Cinder attach/detach·보존, 두 architecture holder 실행을 staging에서 검증합니다. 공유 kernel·user namespace remapping·RBD I/O QoS는 이 profile의 보장이 아니며 별도 host/storage 정책입니다. Local fake Docker/Kuryr tests나 별도 Linux namespace smoke는 실제 compute fleet 수용 증거가 아닙니다.

롤아웃 순서는 신규 승인을 비활성화하고 활성 lease/기존 stock container를 보존 정리 → 전체 eligible native compute image/config/privsep/Kuryr qualification → backend/frontend strict admission 전환 → disposable identity live smoke입니다. Native hook을 먼저 활성화하면서 이전 stock 관리 세션을 채택하지 않습니다. DMSLab의 승인된 실제 재설정은 `/etc/kolla`에서 `kolla-ansible reconfigure -i multinode --limit compute`, 이어서 `kolla-ansible reconfigure -i multinode --limit control --tags afterglow,lumen,waygate,drover,palimpsest` 순서와 전체 group 범위를 유지하며 실행 전 별도 운영 승인이 필요합니다.

Resource-owner fence/strict receipt reader를 모르는 구형 API와 혼용하지 않습니다. 기존 승인/lease/receipt를 drain하고 matching API cohort를 전환합니다. No-TTL owner는 liveness TTL 만료만으로 지우지 않으며 receipt 유실·손상·unknown CREATE/home은 exact native inventory/소유권/완료 증거를 복구하는 운영자 reconciliation 대상입니다. Redis `resource-owner` key 삭제를 자동 복구나 재접속 요령으로 사용하지 않습니다.

#### 이미지 소스와 가져오기 정책 선택

- `image`에는 GHCR 또는 호환 registry의 전체 image reference를 지정합니다. 원본 GitLab 주소는 `glcr.dmslab.re.kr/system/openstack/openstack-client`입니다. 어느 registry든 Afterglow bootstrap helper와 위 PTY protocol을 포함한 이미지만 사용할 수 있습니다. 일반 CLI image로 자동 대체하지 않습니다.
- `image_pull_policy`의 빈 값은 요청 필드를 생략해 Zun 기본값을 따릅니다. `always`는 매번 pull, `ifnotpresent`는 로컬에 없을 때 pull, `never`는 로컬 image만 사용합니다. Stock Zun의 명시적 pull policy는 `container:create:image_pull_policy` 관리자 권한이 필요하므로 member 전용 서비스 계정은 빈 값을 유지합니다. 권한 오류 때 임의로 다른 정책으로 재시도하지 않습니다.
- 비공개 GHCR/GitLab은 전용 Cloud Shell 프로젝트에 registry 인증정보를 등록하고 해당 UUID를 `registry_id`로 지정합니다. GHCR은 최소 `read:packages` 권한의 credential을 사용합니다. 비밀번호·PAT는 Zun에서 관리하며 Afterglow 설정·브라우저에는 넣지 않습니다. Zun POST는 `image_driver="docker"`와 선택 시 `registry=<UUID>`를 사용합니다(`registry_id`는 응답 필드).
- 환경 변수 `CLOUD_SHELL_IMAGE`, `CLOUD_SHELL_IMAGE_PULL_POLICY`, `CLOUD_SHELL_REGISTRY_ID`가 TOML보다 우선합니다. Kolla는 `afterglow_cloud_shell_image{,_pull_policy}`와 `afterglow_cloud_shell_registry_id`, Helm은 `cloudShell.image`, `cloudShell.imagePullPolicy`, `cloudShell.registryId`로 같은 값을 전달합니다. Helm의 이 정책은 backend Pod의 Kubernetes pull policy가 아니라 Zun workload 설정입니다.
- 아직 image가 게시되지 않았으면 `cloud_shell=false`로 설정을 준비할 수 있습니다. 활성 세션의 pull 실패는 오류이며 fallback image나 가짜 ready를 만들지 않습니다. 생성된 세션 container는 기존 exact-owner cleanup을 따르고 영구 홈은 유지합니다. 비공개 package의 게시 여부와 pull 권한은 별도로 준비해야 합니다.


#### Kolla

`/etc/kolla/config/afterglow/globals.yml`에 `afterglow_service_zun_enabled: true`, `afterglow_service_cloud_shell_enabled: true`와 `afterglow_cloud_shell_*` 값을 설정합니다. Image는 digest-pinned manifest이며 project ID, public auth URL, Zun WSS origin을 지정합니다. Network ID는 기본 선택 시 비워 두고 security group의 기본값은 `default`입니다. Stock Kolla 변수 `enable_zun`, `enable_kuryr`, `enable_etcd`, `docker_configure_for_zun`, `containerd_configure_for_zun`, `zun_configure_for_cinder_ceph`도 모두 활성화합니다.

```bash
cd /etc/kolla
kolla-ansible prechecks -i multinode --tags afterglow
kolla-ansible deploy -i multinode --tags afterglow
```

Kolla precheck는 static CPU/RAM/CIDR bounds, 전용 project 분리, network/security-group 소유권, project-scoped Zun/Cinder list, 선택 volume type과 compute image 접근을 확인합니다. **실제 SG 규칙/namespace/runtime proof/fleet qualification은 이 precheck의 보장이 아닙니다.** Backend가 홈 생성 전에 실제 SG 규칙을 검증합니다. Keystone 단계는 미리 만든 project와 기존 service-user grant만 처리하며 이 source 변경을 운영 권한 변경으로 간주하지 않습니다.

비공개 image는 각 compute의 Docker client가 manifest를 검사할 credential도 준비해야 합니다. Zun registry credential과 호스트 Docker login은 별개이며 `registry_id`를 설정했다고 Kolla precheck 인증이 자동으로 이전되지 않습니다.

Stock `kolla_toolbox` may omit `python-zunclient`, so `openstack appcontainer list` is not a dependable deployment prerequisite. The Afterglow role uses its packaged `check_cloud_shell_zun.py` inside the existing toolbox instead: it loads the same `kolla` cloud credentials/TLS/catalog, removes the original project/system selectors, authenticates the exact dedicated project, verifies the token project and reads native Zun1.36 containers with limit1. Any denial, substituted scope, invalid list or transport error fails the precheck without printing credentials or resource bodies. It does not install a client package or replace the shared toolbox image. Runtime service-user access and real shell provisioning remain separate acceptance checks.



#### Kubernetes와 Helm

`config2helm.py --config <경로>/afterglow.conf`는 `[services].cloud_shell`과 `[cloud_shell]` 전체 runtime 설정을 Helm 값으로 변환합니다. 수동 values 편집 없이 선택한 image/pull policy/registry UUID를 유지하며, registry 비밀은 이 변환에 넣지 않습니다.

`generate_k8s.py`는 같은 `[services]`와 `[cloud_shell]` 값을 ConfigMap의 `afterglow.conf`에 렌더합니다. Helm은 `services.zun`, `services.cloud_shell`, `cloudShell.*` values를 같은 계약으로 렌더합니다. Backend Pod는 Keystone/Cinder/Zun HTTP·WSS와 DNS에 접근해야 하며, 실제 image pull과 registry 접근은 Zun compute가 담당합니다. Kubernetes backend Pod의 `imagePullSecrets`로 Zun workload를 인증하지 않습니다. Browser ingress는 기존 `/api/` WebSocket upgrade를 보존합니다.

#### 확인, live smoke, rollback

```bash
# 정적/모의 lifecycle과 배포 계약
npm run test:cloud-shell
npm run test:kolla:contract
# Image build/CLI/PTY bootstrap smoke는 openstack-client 저장소의 GitHub Actions와 README를 따릅니다.

# 실제 승인 → OpenStack CLI → 종료 → 홈 재사용 → 초기화 (resource mutation)
# username은 tests/integration/credentials.toml [user]의 disposable identity와 정확히 일치해야 한다.
CLOUD_SHELL_LIVE_USER_IDENTITY=cloud-shell-smoke \
CLOUD_SHELL_LIVE_CONFIRM=reset-disposable-home \
npm run test:live:cloud-shell
```

Live target은 일반 사용자 integration credential, Redis, 활성화된 Cloud Shell 설정, 실제 Zun/Cinder/Neutron, 게시된 이미지를 요구합니다. `CLOUD_SHELL_LIVE_USER_IDENTITY`는 선택된 integration username과 정확히 일치해야 하고 `CLOUD_SHELL_LIVE_CONFIRM=reset-disposable-home`을 별도로 지정해야 합니다. Test는 첫 조회에서 active session 또는 기존 home이 하나라도 있으면 mutation 전에 실패하므로 운영 사용자 workspace를 채택하거나 삭제하지 않습니다. 오직 absent/inactive baseline에서 자신이 만든 홈만 마지막에 초기화합니다. 별도로 shell에서 catalog/DNS와 허용한 outbound 목적지를 확인하되 secret/token을 출력하지 않습니다. 기본 최대 세션은 1시간이므로 expiry·재조정은 unit contract와 운영 staging의 짧은 허용 설정에서 확인하고 production 값을 검증 목적으로 낮추지 않습니다.

명령 자동완성·`cloud-shell-help`는 workload image 기능입니다. 독립 `openstack-client` 저장소의 네 조합(slim/alpine × amd64/arm64) image smoke가 실제 setuid PTY에서 Tab 결과와 빈/기존 Cinder 홈, 중첩 Bash를 검증한 뒤 게시된 manifest digest로만 `afterglow_cloud_shell_image`를 갱신합니다. 갱신은 기존 표준 Kolla Afterglow reconfigure를 따르며 새 세션부터 적용됩니다. 열린 세션 종료·사용자 홈 reset·dotfile 재작성은 하지 않습니다. Source 변경이나 로컬 image만으로 운영 image가 바뀌었다고 보고하지 않습니다.

Rollback은 먼저 `cloud_shell=false`로 재배포해 새 승인과 router mount를 중지합니다. 최대 세션 시간과 reconciler 정리가 지난 뒤 전용 프로젝트의 managed Zun container가 0인지 확인합니다. 사용자 홈 Cinder volume은 자동 삭제하지 않습니다. 보존/백업/삭제 정책을 정한 뒤 managed metadata가 일치하는 volume만 처리하고, 마지막에 service-user role·network·project를 운영 절차로 제거합니다. 설정을 되돌리는 과정에서 tenant volume이나 이름만 같은 resource를 삭제하지 않습니다.

---

## Kubernetes 배포

프로덕션 환경 배포. Kustomize 기반 base + overlay 구조로 dev/prod 환경을 분리합니다.

### 사전 요구사항

| 항목 | 최소 버전 |
|---|---|
| kubectl | 1.28+ |
| k3s 또는 Kubernetes | 1.28+ |
| (선택) ArgoCD | 2.8+ |

### 디렉토리 구조

```
deploy/k8s-template/
├── configmap.yaml      # afterglow.conf ConfigMap
├── secret.yaml         # afterglow-secrets 예시
├── ingress.yaml
├── cert-manager.yaml
├── base/              # 공통 Deployment/Service 리소스
│   ├── namespace.yaml
│   ├── backend/
│   ├── frontend/
│   ├── redis/
│   └── worker/
└── overlays/
    ├── dev/           # 개발 오버레이
    └── prod/          # 프로덕션 오버레이
```

### 1. 설정·Secret과 전체 Kustomize tree 생성

위의 `setup.py` workflow에서 Kubernetes 또는 두 형식을 선택합니다. 기존 base를 자동 모드로 변환할 때도 동일 경로를 씁니다.

```bash
python3 setup.py --non-interactive --target k8s \
  --config ./afterglow.conf --output-dir ./generated --namespace afterglow
kubectl kustomize ./generated/k8s
```

생성된 root tree에는 선택 namespace의 ConfigMap·Secret·Ingress와 application base/monitoring resources가 함께 있습니다. private `secret.yaml`과 원본/backup을 Git에 추가하지 않습니다. 생성은 배포가 아니므로 실제 secret·DB·ingress/TLS·권한을 검토한 뒤 승인된 cluster에 적용합니다.

### 2. 검토한 application tree 적용

```bash
kubectl apply -k ./generated/k8s
```

### 3. 배포 확인

```bash
kubectl get all -n afterglow
kubectl get ingress -n afterglow

# 로그 확인
kubectl logs -f deployment/backend -n afterglow
kubectl logs -f deployment/frontend -n afterglow
```

### ConfigMap 주요 설정

`deploy/k8s-template/configmap.yaml`은 `afterglow.conf`를 인라인으로 제공합니다. `generate_k8s.py`로 생성하는 경우 ConfigMap에는 브라우저/프론트엔드용 `APP_REDIS_URL`, `APP_ORIGIN`, `PUBLIC_S3_BASE`, `APP_GRAFANA_BASE`와 런타임 설정 `afterglow.conf`가 들어갑니다.

```yaml
data:
  APP_ORIGIN: "https://afterglow.example.com"
  APP_REDIS_URL: "redis://redis:6379/0"
  PUBLIC_S3_BASE: "https://s3.example.com"
  APP_GRAFANA_BASE: "https://grafana.example.com"
  afterglow.conf: |
    [openstack]
    auth_url = "https://keystone.example.com:5000/v3"
    # password는 afterglow-secrets/OS_PASSWORD 환경변수로 주입
```

비밀 값은 ConfigMap에 넣지 않습니다. `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL`, `PROMETHEUS_PASSWORD`, `BUILDER_SSH_PRIVATE_KEY`는 `afterglow-secrets`에서 환경변수 또는 Secret volume으로 주입됩니다. 도메인 로그인 공급자 client secret은 배포 설정이 아니라 도메인 IAM이 Afterglow DB에 암호화해 저장합니다.

`generate_k8s.py --config ./afterglow.conf --output-dir deploy/k8s-template`는 `configmap.yaml`, `secret.yaml`, `grafana-deployment.yaml`, `ingress.yaml`을 생성합니다. `[app].secret_key`가 빈 값, `change-me-in-production`, 32자 미만이면 `secret.yaml` 생성을 실패시켜 Kubernetes production guard와 맞춥니다.

공개 개인 MCP에는 `[services] mcp = true`와 `[mcp] public_url = "https://cloud.dmslab.re.kr/mcp"`를 설정합니다. Web/API origin과 resource를 함께 읽어 생성한 `ingress.yaml`을 static base/overlay 적용 **뒤 마지막으로** 적용합니다. MCP를 켜면 main web/API Ingress와 priority1000의 별도 MCP Ingress 두 문서가 포함되며, Exact `/mcp`·Prefix `/mcp/`·Prefix `/.well-known/`만 backend로 갑니다. `/mcpevil`·`/mcp-other`·frontend consent는 기존 frontend에 남습니다. Explicit root resource는 dedicated host에만 허용하고 shared web/API host root는 생성 전에 실패합니다. Main Ingress의 TLS hosts에는 MCP host가 포함되며 Secret과 credential은 출력물을 커밋하지 않습니다. Helm의 `services.mcp`·`mcp.publicUrl`도 같은 경계입니다.

### Ingress 도메인 설정

`deploy/k8s-template/ingress.yaml`:

```yaml
spec:
  rules:
    - host: afterglow.example.com
      http:
        paths:
          - path: /.well-known
            pathType: Prefix
            backend:
              service:
                name: backend
                port:
                  number: 8000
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
                  number: 3080
```

> **주의**: 프론트엔드 `PUBLIC_API_BASE` 환경변수는 브라우저에서 직접 접근 가능한 외부 URL로 설정해야 합니다. 클러스터 내부 주소(`http://backend:8000`)로 설정하면 브라우저에서 접근할 수 없습니다.

```yaml
# frontend Deployment 환경변수
- name: PUBLIC_API_BASE
  value: "https://afterglow.example.com"
- name: ORIGIN
  value: "https://afterglow.example.com"
```

### 모니터링 스택

```bash
# 전체 모니터링 배포
kubectl apply -k deploy/k8s-template/monitoring/

# 포트 포워딩으로 로컬 접근
kubectl port-forward svc/grafana 3001:3000 -n afterglow
kubectl port-forward svc/prometheus 9090:9090 -n afterglow
```

### 런타임 설정·시크릿 계약

Kubernetes의 Python 서비스는 Docker Compose 개발 모드와 다르게 항상 production guard를 사용합니다.

| Deployment | 설정 파일 | Secret 참조 |
|---|---|---|
| `backend` | `/app/afterglow.conf` | `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL`, `PROMETHEUS_PASSWORD`, `BUILDER_SSH_PRIVATE_KEY` |
| `notion-worker` 외의 독립 Drover | Afterglow chart가 배포하지 않음 | 독립 Drover 정본 배포가 소유 |
| `notion-worker` | `/app/afterglow.conf` | `OS_PASSWORD`, `SECRET_KEY`, `K3S_KUBECONFIG_ENCRYPTION_KEY`, `DATABASE_URL` |

Afterglow의 두 Python 서비스는 `AFTERGLOW_ENV=production`으로 실행되며 `AFTERGLOW_ALLOW_INSECURE=1`을 manifest에 넣으면 안 됩니다. 삭제된 `app.worker`를 실행하던 오래된 `drover` Deployment는 더 이상 생성하지 않습니다. `[app].secret_key`가 비어 있거나 `change-me-in-production`이거나 32자 미만이면 Kubernetes Secret 생성을 중단합니다.

### Helm 배포

Helm chart도 같은 계약을 사용합니다. `backend`, `notion-worker`는 `afterglow-config/afterglow.conf`를 `/app/afterglow.conf`로 마운트하고 `afterglow-secrets/SECRET_KEY`를 읽습니다. `setup.py --target helm` 또는 `both`의 `values-local.yaml`을 사용하면 로컬 TOML을 중복 수작업으로 옮길 필요가 없습니다.

Secret 소유 방식은 두 가지입니다.

1. **ExternalSecret/ArgoCD가 `afterglow-secrets`를 소유**: `values.yaml`의 `secrets.osPassword`를 비워 두면 Helm은 Secret을 렌더하지 않고 Deployment만 기존 Secret을 참조합니다.
2. **Helm이 Secret 직접 렌더**: `secrets.osPassword`를 설정하면 Helm이 `afterglow-secrets`를 만들며, 이때 `secrets.secretKey`, `secrets.databaseUrl`, `secrets.k3sKubeconfigEncryptionKey`도 필수입니다. Prometheus/Builder/Grafana 등 선택 Secret 키는 값이 비어 있어도 Secret에 포함됩니다. 필수 값이 하나라도 빠지면 template 단계에서 실패합니다. Domain provider secret은 Helm/환경 변수가 아니라 IAM의 encrypted database 값입니다.

```bash
helm template afterglow helm/afterglow --namespace afterglow \
  --set secrets.osPassword='<openstack-password>' \
  --set secrets.secretKey="$(openssl rand -hex 32)" \
  --set secrets.k3sKubeconfigEncryptionKey="$(openssl rand -hex 32)" \
  --set secrets.databaseUrl='mysql+asyncmy://afterglow:<db-password>@mariadb/afterglow'
```

---

## ArgoCD GitOps 배포

`dev` 브랜치의 변경사항을 자동으로 클러스터에 동기화합니다.

### 1. ArgoCD 설치 (없는 경우)

```bash
kubectl create namespace argocd
kubectl apply -n argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
```

### 2. Application 등록

```bash
kubectl apply -f argocd/00-namespace.yaml
kubectl apply -f argocd/01-appproject.yaml
kubectl apply -f argocd/03-ingress.yaml
kubectl apply -f argocd/04-server-config.yaml

# Helm Application 생성 — 생성물에는 Secret 값이 들어가므로 커밋하지 않음
backend/.venv/bin/python argocd/generate_helm_application.py dev
KUBECONFIG=/Users/pieroot/code/afterglow/deploy/k8s/kubeconfig \
  kubectl apply -f deploy/k8s/argocd-application-dev.yaml

backend/.venv/bin/python argocd/generate_helm_application.py prod
KUBECONFIG=/Users/pieroot/code/afterglow/deploy/k8s/kubeconfig \
  kubectl apply -f deploy/k8s/argocd-application-prod.yaml
```

`generate_helm_application.py`가 dev/prod Application의 유일한 생성 경로입니다.
Application은 모두 `helm/afterglow`를 source로 사용하며, Helm valuesObject,
`selfHeal`, Image Updater 설정, `afterglow-config`/`afterglow-secrets`의
`ignoreDifferences`가 함께 생성됩니다. 삭제된 `argocd/02-application.*.yaml`
Kustomize Application은 다시 적용하지 않습니다.

### 3. 동기화 확인

```bash
argocd app list
argocd app sync afterglow-dev
argocd app sync afterglow-prod
argocd app get afterglow-dev
```

### 3. 동기화 확인

```bash
argocd app list
argocd app sync afterglow-dev
argocd app get afterglow-dev
```

---

## TLS / HTTPS 설정

cert-manager를 사용하여 Let's Encrypt 인증서를 자동으로 발급합니다.

```bash
# cert-manager 설치
kubectl apply -f deploy/k8s-template/cert-manager.yaml
```

ClusterIssuer 생성:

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

Ingress에 TLS 추가:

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

## 업그레이드

### Docker Compose

```bash
# Development: update reviewed source, then rebuild the dev manifest.
npm run services:up

# Production: select the reviewed published tag/digest and synchronize images only.
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml pull
docker compose --env-file /path/to/production.env -f docker-compose.prod.yml up -d --no-build --wait
```

### 데이터베이스 스키마 마이그레이션

`auto_create_tables`/ORM `create_all`은 manifest 기반 schema upgrade가 아닙니다. 누락 table 생성과 일부 과거 ad-hoc DDL을 수행할 수 있어도 기존 table의 신규 column·backfill·constraint·migration ledger를 모두 적용/검증하지 않습니다. 새 writer가 참조하는 schema는 **API/UI/worker 롤아웃 전에** 승인된 SQL 마이그레이션으로 준비해야 합니다. 적용 대상·순서·SHA-256은 `backend/migrations/manifest.txt`의 논리 ID를 기준으로 판단하며 숫자 접두사나 bootstrap exit0만으로 판단하지 않습니다. `backend/scripts/baseline_migrations.py`는 일반 apply runner가 아니고 자동 pre-037 baseline도 거부합니다. 이 도구로 운영 ledger를 임의 채우지 않습니다.

`118_domain_owners.sql`은 도메인별 Afterglow owner 한 행을 저장하는 추가 전용 table이며 기존 row·grant·계정을 바꾸지 않습니다. 새 writer가 117 없이 실행되면 owner 확인이 `domain_owner_storage_unavailable`(503)로 실패해 사용자 비활성화·삭제·내보내기·등급 변경이 막히므로 backend 롤아웃 전에 적용합니다. 이전 writer는 이 table을 읽지 않아 새 schema에서도 동작합니다. 기존 도메인은 owner가 비어 있어 시스템 관리자가 `PUT /api/v1/admin/domains/{domain_id}/owner`로 지정하기 전까지 manager 등급 변경만 막힙니다. 이는 소스 평가이며 운영 snapshot 검증이나 live 적용이 아닙니다.

2026-10-22 사용자 승인 로그인 복구로 현재 공유 `afterglow_kolla`의093/098/099 enrollment10누락컬럼과096 `domain_id NULL` 선행 조건을 보완했습니다. Local API와 운영3controller API/Notion worker를 drain한 protected backup의 동일 MariaDB10.11.19 isolated restore·전체102table/4697row fingerprint 일치를 먼저 증명하고 누락된7statement만 적용했습니다. 운영VIP를 쓰는3controller와 local 실행 backend 모두 enrollment29컬럼·nullable을 확인했으며 기존 image/env/config/key/native identity/grant는 보존했습니다. 상세 운영 receipt는 [로그인 스키마 복구](testing.md#로그인-enrollment-스키마-복구-2026-10-22-shared-operational-db)에 있습니다.

이 사실은 **그 대상/시점의 schema 선행 준비**이며 다른 DB에 migration을 자동 적용하거나 새 release·mixed writer/rolling 수용·사용자의 fresh-password 로그인 성공을 증명하지 않습니다. 정상 Kolla bootstrap의 table creation으로 이 SQL upgrade를 생략하지 않으며, 이후 배포는 현재 manifest/schema·protected recovery point·old writer drain·동일 effective DB/key/config와 전체 native 선행 조건을 다시 대조합니다. DDL rollback은 image downgrade만으로 수행하지 않고 기존 intent·새 nullable row·재시작 뒤 사용자 쓰기를 보존하며 복구 범위를 정합니다.

도메인 격리 cutover는 `090-domain-auth`(`domain_login_policies`, `domain_identity_providers`)와 `091-domain-iam`(`domain_enrollments`)의 manifest checksum·schema를 확인한 뒤 API/UI/worker를 함께 전환합니다. 기존 Default 사용자·프로젝트·grant는 이동하지 않으며 시스템 관리자를 자동 부여하지 않습니다. 운영자가 사전에 실제 `system:all admin` 계정과 각 작업 도메인의 canonical Default에 필요한 live `manager` 할당, native federation IdP/protocol·정책 및 SMTP를 준비해야 합니다. 일반 project/domain의 `admin` 이름만으로 domain IAM authority가 되지 않습니다. `scripts/manage_system_admins.py`의 명시적 grant/list/recovery 이외에 project-admin 자동 승격은 없습니다.

Global GitLab 설정·callback과 old invitation API는 제거되었습니다. OIDC/GitHub provider는 domain IAM에서 재구성하고 actual native login에 성공한 revision을 확인한 뒤에만 password를 끕니다. Frontend와 API는 same-site여야 하며 genuinely cross-site 배포에는 first-party API proxy가 필요합니다. Provider/state/session 암호화·서명 키를 보존하고 domain 없는 과거 session은 재로그인합니다. 구형 writer는 새 policy를 집행하지 않으므로 혼합 버전을 안전하다고 가정하지 마세요. 운영 snapshot/ledger·backup/restore·원래 키의 증거 없이 test DB 성공을 양방향 호환성으로 승격하지 않습니다. Image downgrade가 새 인증 정책을 보존하는 rollback은 아닙니다. 상세 계약은 [Auth](api/auth.md), [IAM](api/iam.md), [관리자 API](api/admin.md)를 따릅니다.

로그인 Default 자동 준비는 새 schema를 추가하지 않지만 기존 `094-project-ownership-transfers`와 quota/enrollment schema를 사용합니다. API·worker의 동일한 DB/원래 키와 native `project_owner → project_admin → project_member → project_reader → reader` 및 native member 연결을 먼저 확인합니다. 역할/edge를 로그인·startup에서 자동 seed하지 않습니다. 기존 Default·소유자·grant는 그대로이고 Default가 없는 기존 도메인의 첫 authorized 로그인은 신규 Default의 owner+reader만 받습니다. 새 도메인의 실제 creator만 manager도 받습니다. 소유권 applying/unknown·disabled Default는 반복 로그인으로 복구하지 말고 native 요청 종료 확인 후 exact journal settlement/reconciliation을 사용합니다. 구형 writer는 이 새 bootstrap/owner 동작을 수행하지 않으므로 old/new 혼합 동작과 운영 snapshot·restore/rollback을 별도로 평가하고 API/UI를 함께 전환합니다.

#### Domain/project workspace cutover

이 절은 현재 source의 배포 계약이며 이 기능의 gate 통과·운영 배포/승인 증거가 아닙니다. 기존 도메인 격리 schema 위에 다음 **정확한 manifest ID**를 순서대로 적용/대조합니다.

| Logical ID | SQL | 변경·보존 경계 |
|---|---|---|
| `090-domain-auth` | `backend/migrations/090_domain_auth.sql` | 도메인 로그인 정책/provider 저장소 |
| `091-domain-iam` | `backend/migrations/091_domain_iam.sql` | durable enrollment intent·보상 저장소 |
| `092-domain-quotas` | `backend/migrations/092_domain_quotas.sql` | `domain_quota_policies`, `domain_quota_operations`; 기존 native quota를 재작성하지 않음 |
| `093-personal-domains` | `backend/migrations/093_personal_domains.sql` | 기존 `domain_enrollments`에 personal domain/account/project provenance·uncertainty·multi-project `added_grants` journal 추가; NULL journal을 빈 배열로 backfill |
| `094-project-ownership-transfers` | `backend/migrations/094_project_ownership_transfers.sql` | project별 durable ownership transfer fence·operation ID·stage·status 저장 |

`093`의 nullable `added_grants`는 old insert가 SQL 수준에서 가능하도록 한 것이지 혼합 writer의 enrollment 의미·안전성을 보증하지 않습니다. 기존 user/service account·domain을 personal domain으로 이동하거나 이름을 바꾸는 data migration은 없습니다. 새 human만 별도 personal home에 생성합니다. 새 관리 domain의 native name은 opaque unique `afterglow-<uuid4 hex>`, 표시 이름은 중복 가능한 `afterglow_display_name`입니다. 기존 domain은 native name을 표시 fallback으로 유지하고 operator의 OpenStack domain 설정은 바꾸지 않습니다. Immutable home/login-provider origin과 선택 작업 domain을 혼동하지 않으며 과거 identity/working 문맥 없는 session은 재로그인합니다.

운영 전환 순서:

1. 승인된 대상 DB/schema·native cloud·runtime config·image digest를 확정하고 SQL snapshot/restore, 원래 암호화·서명 키, 현재 역할 ID/DAG·owner·manager·quota inventory와 미해결 operation을 보존합니다. private credential이나 journal 원문을 공개 evidence에 복사하지 않습니다. `093`은 기존 table ALTER/backfill이므로 lock·중복 적용·부분 적용 상태를 검토하고 manifest checksum 및 실제 postcondition을 대조합니다. Kolla bootstrap이나 신규 빈 DB 성공으로 대신하지 않습니다.
2. **구형 project-create/quota/ownership/enrollment 및 관련 role/account writer를 먼저 drain**합니다. API replica·background worker·자동화·관리자 alternate route도 포함합니다. `092`를 모르는 writer는 domain ceiling을 무시하고 `094`를 모르는 writer는 unresolved transfer fence를 무시합니다. Native 권한 graph/할당을 동시에 바꾸는 외부 자동화도 전환 중 정지/조정해야 합니다. 일반 rolling restart 명령만으로 이 feature의 mixed-version 안전성이 성립하지 않습니다.
3. Schema를 먼저 적용한 뒤 동일한 새 계약의 API/UI/affected worker를 전환합니다. Role catalog는 명시적 system-admin preset preview/apply로 `project_creator`를 준비합니다. 로그인/startup은 creator capability를 자동 seed하지 않습니다. Manager는 canonical Default의 live authority, creator는 native domain-scoped capability이며 ordinary project owner와 분리됩니다. Manager→owner inference를 추가해 다중 owner를 만들지 않습니다. 기존 missing Default·multi-owner·외부 graph drift는 명시적 관리자 검토 대상이며 자동 선택·revocation으로 정리하지 않습니다.
4. 기존 project native limits를 먼저 읽어 baseline/drift를 확인한 후 ceiling/default를 설정합니다. Domain ceiling은 **프로젝트 native limit 합의 allocation budget**이며 aggregate resource usage 강제가 아닙니다. Disabled project도 할당에 포함합니다. Future defaults는 기존 project를 덮지 않고 생성 시 예산 아래 적용합니다. Afterglow의 project-create·quota·compute-policy writer는 같은 mutation boundary를 사용하지만 외부 native admin은 우회할 수 있으므로 drift를 관측·조정합니다. Unlimited(-1), zero, unknown/unavailable, used/reserved/limit를 구분하고 미확인을0으로 간주하지 않습니다.
5. 새 native mutation을 허용하기 전에 pending/unknown enrollment·quota·ownership journal을 검토합니다. Timeout·readback 일치만으로 native 실행 settlement를 단정하지 않고 원래 mutation을 blind retry하지 않습니다. Quota/owner manual reconciliation은 실제 native in-flight 작업이 끝났음을 운영자가 별도로 확인한 후 시스템 관리자 경로로 수행합니다. Resource/child project 존재 또는 삭제 점검 unavailable이면 삭제를 차단하며 force·resource teardown으로 우회하지 않습니다.

Rollback은 writer stop과 실제 native 상태의 disposition을 포함합니다. `domain_enrollments`의 새 provenance·quota policy/operation·ownership transfer table/journal과 키를 **그대로 보존**합니다. Image만 downgrade하면 새 budget·unique-owner·personal-domain enrollment 정책과 durable fence를 집행하지 못하므로 구형 writer를 다시 활성화할 수 없습니다. 복원 시점 뒤 native domain/user/project/grant/quota는 SQL snapshot rollback으로 되돌아가지 않습니다. 승인된 복원 rehearsal과 SQL/native 양쪽의 작업별 판정 없이 자동 rollback·retry·table/column drop을 약속하지 않습니다. 현재 runtime·native·브라우저·image 및 생산 승인 증거는 별도 [테스트 기록](testing.md)과 해당 OpenSpec evidence를 확인합니다.

로컬 fallback `afterglow-mariadb`를 사용하는 격리 DB에 한정한 2026-08-02 채팅 메시지
시간대 컬럼 마이그레이션 예시입니다. 외부 `AFTERGLOW_DATABASE_URL`을 선택한 경우 이
명령은 선택 DB가 아니라 local MariaDB를 변경하므로 외부 대상 절차로 사용하지 않습니다.

```bash
docker compose --env-file .env -f docker-compose.dev.yml exec -T afterglow-mariadb sh -c \
  'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE"' \
  < backend/migrations/070_chat_message_local_timestamps.sql
```

Kubernetes 또는 외부 MariaDB에서는 운영 DB 접근 권한을 가진 관리 경로에서 같은 SQL 파일을 실행합니다. 비밀번호를 명령행이나 Git에 기록하지 않습니다. 적용 후 다음 두 컬럼을 확인한 뒤 backend를 롤아웃합니다.

```sql
SHOW COLUMNS FROM chat_messages LIKE 'created_at_local';
SHOW COLUMNS FROM chat_messages LIKE 'created_timezone';
```

Kolla Afterglow `deploy`·`reconfigure`는 생성된 config를 사용해, `upgrade`는 pull한 image와 기존 생성 config를 사용해 backend를 시작하기 **전에** 일회성 DB bootstrap을 실행합니다. 운영 API에서 `auto_create_tables=false`여도 누락 ORM table이 생성될 수 있지만, 이 단계는 manifest SQL/ledger 적용이나 기존 schema upgrade를 보증하지 않습니다. 특히 기존 `domain_enrollments`의 `093-personal-domains` column/backfill은 위 schema-before-writer 절차로 준비해야 합니다. Bootstrap 성공이나 `/api/v1/health`200만으로 schema 호환성·인증된 업무 경로·native recovery가 검증된 것은 아닙니다.

#### 1.30.16 업그레이드: SQL 088/089와 writer cohort

1.30.16은 Palimpsest block source/consumer의 기존 테이블 컬럼을 읽고 쓰므로 **새 API·Notion worker를 시작하기 전에 SQL 088 다음 089를 명시 적용**해야 합니다. 2026-10-14 전환 전 read-only baseline은 운영 081–087 적용·088/089 미적용이었으나, 이후 cold backup/격리 restore와 writer 전체 중지 뒤 **088→089 적용을 완료**했습니다(필수 컬럼 0→5, row count 불변, bootstrap 뒤 90 tables). [운영 receipt](testing.md#production-rollout-2026-10-14)를 참고하세요. 다른 적용 대상은 현재 schema와 `backend/migrations/manifest.txt`를 다시 대조하여 정합니다. Kolla bootstrap의 `create_tables()`나 `auto_create_tables`는 이 기존 컬럼을 추가하지 않습니다.

1. [운영 데이터와 양방향 호환성 평가](#운영-데이터와-양방향-호환성-평가)의 승인·snapshot·원래 key/Redis/CAS 보존·복원 시험·rollback 제한을 충족합니다. **보호된 backup과 격리 restore 확인이 SQL 적용보다 먼저**입니다. 기존 SQL084–087 cutover의 protected backup/restore 후 필요한 statement만 적용한 패턴을 따르되, 당시의 idempotence/호환성 결과를 088/089로 확대하지 않습니다([1.30.14 receipt](testing.md#13014-운영-기준-통합-검증-2026-10-13)). 없는 ledger를 만들거나 historical migration 전체를 replay하지 않습니다.
2. 위 `SHOW COLUMNS` 패턴으로 적용 **전** 컬럼을 확인합니다. **089는 `IF NOT EXISTS`가 없어 idempotent가 아닙니다**. 모두 없을 때만 전체 089 SQL을 실행하고, 모두 있으면 정의/type/default/nullability가 파일과 일치하는지 확인합니다. 일부만 있거나 정의가 다르면 blind 재실행하지 말고 중단하여 승인된 schema 복구 절차를 정합니다.

   ```sql
   SHOW COLUMNS FROM layer_artifacts LIKE 'block_source';
   SHOW COLUMNS FROM layer_consumes LIKE 'transport';
   SHOW COLUMNS FROM layer_consumes LIKE 'run_id';
   SHOW COLUMNS FROM layer_consumes LIKE 'resources';
   SHOW COLUMNS FROM layer_consumes LIKE 'cleanup_state';
   ```

3. 운영 DB 접근 권한을 가진 기존 관리 경로에서 **`backend/migrations/088_layer_block_sources.sql` → `backend/migrations/089_layer_block_consumes.sql`** 순서로 적용합니다. 088은 nullable JSON `layer_artifacts.block_source`를 `IF NOT EXISTS`로 추가합니다. 089는 `layer_consumes.transport`를 `VARCHAR(16) NOT NULL DEFAULT 'nfs'`로, `run_id`·`resources`·`cleanup_state`를 nullable 컬럼으로 추가하여 기존 NFS consumer를 보존합니다. 위 local fallback Compose SQL 예시는 외부/운영 DB 적용 명령이 아닙니다. 비밀번호를 명령행이나 Git에 기록하지 않습니다. 적용 후 같은 컬럼 검사로 정의를 확인하고 기존 row/state 보존을 대조합니다. Additive nullable/defaulted DDL을 구형 writer가 허용하는 것과 새 durable state의 downgrade 안전성은 별개입니다.
4. SQL 적용·확인 후에만 1.30.16 writer를 시작합니다. Redis 기반 분산 background ownership 전환은 **구형 API·Notion worker 전체의 SDK/HTTP drain·중지 후 모든 replica를 같은 새 버전으로 함께 교체**하며 구형/신형 cohort를 혼합하지 않습니다. Controller별 reconfigure 중에도 구형 writer를 재시작하지 않습니다. Lumen **0.6.8**, Drover **0.4.15**, Waygate **0.3.4**, Palimpsest **0.3.5**의 publication/operator promotion과 각 sibling rollout 절차도 충족해야 합니다. Health/bootstrap exit 0만으로 완료 처리하지 말고 authenticated 업무/UI와 기존 데이터·키·비대상 runtime 보존을 확인합니다.

위 내용은 재사용할 업그레이드 절차입니다. 2026-10-14의 1.30.16 exact-SHA CI·Helm/tag image 발행·operator promotion·production cutover 및 범위가 제한된 authenticated GET-only UI/Bklit 검증은 완료했으며 [운영 receipt](testing.md#production-rollout-2026-10-14)에 결과·미검증 범위·잔여 관측을 기록합니다. SQL088/089와 새 writer가 live인 현재 **image-only rollback은 허용되지 않으며**, cold DB/Redis backup·이전 image·`preafterglow` config snapshot을 함께 사용하는 복구 경계를 따릅니다.


### 선택적 OpenStack notification 수집

관리자 이벤트 뷰어의 Afterglow 요청 기록은 기본 동작이지만, **Afterglow 이외의 CLI/Horizon/OpenStack 내부 이벤트는 자동으로 나타나지 않습니다.** 각 Nova/Cinder/Neutron/Keystone 등의 `oslo_messaging_notifications` driver와 `transport_url`·topic/routing key를 실제 운영 설정에서 확인하고, Afterglow가 접근하는 전용 최소 권한 RabbitMQ 계정과 durable queue를 준비하세요. 서비스별 exchange·notification topic은 설치마다 다릅니다. `afterglow.conf.example`의 `[openstack_notifications]`와 `bindings`는 예시이며 해당 서비스가 발행하지 않는 이벤트는 소비할 수 없습니다.

운영 DB에 `083_activity_event_metadata.sql` migration을 **backend 롤아웃 전에** 적용하고, AMQP URL은 공개 ConfigMap 대신 비밀 환경변수 `OPENSTACK_NOTIFICATIONS_AMQP_URL` 또는 보호된 private config로 주입합니다. TLS `amqps://`와 broker 인증서를 사용하고 알림 exchange의 read/bind 및 Afterglow queue 관리만 허용하세요. 처음에는 `enabled=false`로 배포하여 기존 활동 이력과 관리자 권한을 확인한 뒤 수집을 켜고, Nova `instance.create.error`와 정상 종료 이벤트 각각이 별도 source `openstack` 행으로 나타나는지 검증합니다. 서버가 여러 replica여도 같은 durable queue 이름을 사용해 메시지를 경쟁 소비하고 `external_id`의 DB UNIQUE 제약으로 중복을 차단합니다. DB 장애 시 ack하지 않고 재전달하지만, 알림 발행자의 persistent delivery와 broker 내구성 설정 없이는 재시작 후 전달을 보장할 수 없습니다. broker/발행자 장애나 알림 자체 미발행도 누락 가능성이 남습니다. 알림은 원본 응답 본문/credential을 저장하지 않으며 actor가 없는 이벤트에 사용자를 추정하지 않습니다. API 사용법과 조사 범위는 [관리자 이벤트](api/events.md)를 따릅니다.

### Kubernetes

```bash
# 이미지 또는 ConfigMap/Secret 업데이트 후 Python 서비스 롤링 재시작
kubectl rollout restart deployment/backend -n afterglow
kubectl rollout restart deployment/frontend -n afterglow
kubectl rollout restart deployment/drover -n afterglow
kubectl rollout restart deployment/notion-worker -n afterglow
kubectl rollout status deployment/backend -n afterglow
```

ArgoCD를 사용하는 경우 `dev` 브랜치 푸시 시 자동 동기화됩니다.

---

## 문제 해결

### 백엔드가 OpenStack에 연결되지 않음

```bash
# 로그 확인
docker compose --env-file .env -f docker-compose.dev.yml logs backend
kubectl logs -f deployment/backend -n afterglow

# Keystone 연결 테스트
curl -s https://keystone.example.com:5000/v3 | python3 -m json.tool
```

### Redis 연결 오류

```bash
docker compose --env-file .env -f docker-compose.dev.yml exec redis redis-cli ping
# 또는
kubectl exec -n afterglow deployment/backend -- redis-cli -u redis://redis:6379 ping
```

### 프론트엔드 API 연결 오류

1. `PUBLIC_API_BASE`가 브라우저에서 접근 가능한 외부 URL인지 확인
2. 도메인 변경 후 프론트엔드 재시작:
   ```bash
   kubectl rollout restart deployment/frontend -n afterglow
   ```

### Pod가 Pending 상태

```bash
kubectl describe pod -l app=backend -n afterglow
# PVC 바인딩 또는 리소스 부족 여부 확인
kubectl get pvc -n afterglow
kubectl describe nodes
```

---

## 보안 체크리스트 (배포 전)

자세한 보안 모델은 [docs/security.md](security.md) 참고.

### 필수 환경 변수

| 변수 | 운영 시 |
|---|---|
| `AFTERGLOW_ENV=production` | 필수 |
| `AFTERGLOW_ALLOW_INSECURE` | **설정 금지** (production 과 결합 시 백엔드가 ValueError 로 부팅 실패) |
| `SECRET_KEY` | 32 자 이상 random hex (`change-me-in-production` default 금지) |
| `K3S_KUBECONFIG_ENCRYPTION_KEY` | 64 hex chars (`openssl rand -hex 32`) — kubeconfig/node_token/manager_password/notion 의 마스터키. HKDF 로 도메인별 sub-key 자동 파생 |
| `NOTION_CONFIG_ENCRYPTION_KEY` | 선택. 미설정 시 K3S_KUBECONFIG_ENCRYPTION_KEY 와 동일 마스터로 fallback (HKDF 로 분리됨) |
| `TRUSTED_PROXIES` | 리버스 프록시의 CIDR 리스트. 기본 `127.0.0.1/32, ::1/128` — 실제 LB IP 추가 필요 |
| `CORS_ORIGIN_LIST` | 신뢰할 수 있는 origin 만. wildcard 금지 |

### 부팅 가드 검증

```bash
# 의도적으로 잘못된 조합으로 부팅 시도 → ValueError 가 떠야 함
AFTERGLOW_ENV=production AFTERGLOW_ALLOW_INSECURE=1 \
  uv run uvicorn app.main:app --port 8000
# 예상: "AFTERGLOW_ALLOW_INSECURE=1 must NOT be set when AFTERGLOW_ENV=production"
```

### 정기 점검

- **audit_log retention** — `kubeconfig_download` row 가 적정 기간 (예: 90일) 보관되는지
- **Health Bearer 토큰** — `redis-cli SCAN MATCH afterglow:health:token:*` 의 TTL 이 7일 이내인지
- **K3s ciphertext 버전** — `encrypted_kubeconfig NOT LIKE 'v3:%'` 행의 갯수 (1.15.0 전에 모두 v3 로 마이그레이션 권장)

### 1.13.x → 1.14.0 업그레이드

- **Backward-compatible**, 마이그레이션 작업 불필요
- 다른 프로젝트의 ID 로 자원에 접근하던 자동화 스크립트는 404 를 받게 됨 — admin 토큰 또는 application credential 로 전환 필요
- 첫 v2/legacy ciphertext 복호화 시 워커당 1회 deprecation warning 로그 확인 (스팸 X)

### 1.14.0 → 1.15.0 (예정) 전 필수 작업

- 별도 PR 로 제공될 마이그레이션 스크립트로 모든 v1/v2 ciphertext 를 v3 로 batch re-encrypt
- 미실행 시 v1/v2 ciphertext 가 영구 복호화 불가
