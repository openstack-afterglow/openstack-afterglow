# Afterglow — AI 에이전트 개발 규정

## 브랜치 전략

| 브랜치 | 용도 | 관리자 |
| --- | --- | --- |
| `main` | 프로덕션·배포 기준 | pie_root (수동 PR/머지) |
| `dev` | 개발·AI 작업 대상 | Katherine (AI 에이전트) |
| `i18n` | 사용자 승인 현지화 작업·최신 `origin/dev` 통합 | Katherine (AI 에이전트) |

일반 개발은 `dev`에서 진행한다. 사용자 승인 현지화 작업은 별도 `i18n` worktree에서 진행하며 아래 최신 dev 기준을 따른다. 다른 세션이 사용하는 공유 checkout의 브랜치를 전환하지 않는다. `main`에 직접 커밋하지 않으며 PR과 `dev → main` 머지는 pie_root가 수행한다.

### 현지화 작업의 최신 dev 기준

- 현지화 작업을 시작하거나 재개할 때마다 GitHub `origin`에서 최신 `dev`를 fetch하고, 그 내용을 `i18n`에 병합한 뒤 다음 구현·번역 작업을 시작한다. 최초 분기 커밋이나 오래된 로컬 `dev`를 계속 기준으로 사용하지 않는다.
- 명령은 현재 브랜치가 `i18n`인 전용 worktree에서만 실행한다. 기존 미커밋 변경을 덮어쓰거나 임의로 stash/reset하지 않으며, 자신의 변경을 보존한 후 통합한다. 보존을 위한 커밋에도 프로젝트의 검증 규칙을 적용한다.

```bash
git fetch origin dev
git merge origin/dev
git merge-base --is-ancestor origin/dev HEAD
```

- fetch 실패, 미해결 병합 충돌 또는 ancestry 확인 실패 상태에서는 신규 현지화 작업을 진행하지 않는다. 최신 dev의 기능·API 계약·화면 구조를 보존하면서 충돌을 해결하고, 추가·수정된 표시 문구를 함께 현지화한다.
- 이미 게시한 `i18n` 이력은 일반 merge로 갱신한다. rebase·force push로 이력을 다시 쓰지 않으며, 최신 dev 동기화를 이유로 `dev`나 `main`에 직접 현지화 변경을 반영하지 않는다.
- 완료 보고·push 직전에도 `origin/dev`를 다시 fetch한다. 새 dev 커밋이 있으면 병합·현지화·검증을 다시 수행한다. OpenSpec checklist와 완료 보고에는 실제 반영한 dev SHA를 기록하고, 그 SHA 기준으로 번역 누락·변수 검사, 관련 테스트, 실제 화면 및 프로젝트 게이트를 검증한다. 오래된 기준의 통과 결과를 최신 dev 검증으로 보고하지 않는다.


## 개발 워크플로우

인터랙티브 작업은 plan 모드에서 목표·범위·설계·완료 기준·제약을 먼저 확정한다. 하네스 작업은 승인된 태스크 명세를 입력으로 구현한다. 결과는 변경 파일, 검증 증거, 미완료 또는 위험을 정확히 보고한다. 새로운 기능이나 수정은 OpenSpec change를 먼저 만들고, 작업 중 checklist를 갱신하며, 완료 후 archive한다.

### Worktree 작업의 완료·통합·정리 의무

- 별도 worktree나 격리 디렉터리에서 개발하더라도 최종 결과는 반드시 기본 공유 checkout(현재 `/Users/pieroot/code/afterglow`)의 `dev`에 정상 merge하고, 그 디렉터리에 통합된 결과를 검증한다. 작업 브랜치에서만 commit하거나 별도 디렉터리에 결과를 남긴 상태는 개발 완료가 아니다. 이 의무는 배포 요청 여부와 무관하게 모든 개발 작업에 적용한다.
- 공유 checkout의 사용자·다른 세션 변경과 index를 보존한다. 미커밋 변경이나 충돌 때문에 안전한 통합이 불가능하면 worktree와 브랜치를 유지하고 구체적인 차단 사유를 보고한다. 임의 stash/reset, 변경 덮어쓰기, 내용 없는 merge 또는 미반영 결과 삭제로 완료 처리하지 않는다.
- 기본 checkout의 `dev` 통합과 관련 검증이 끝나면 자신이 만든 작업용 worktree·격리 디렉터리를 정리한다. 제거 전 고유 commit·미커밋/미추적 변경·ignored 설정/키·실행 중인 소비자를 확인하고, 필요한 private 파일은 보호된 위치에 보존한다. 기본 checkout이나 진행 중인 다른 작업은 제거하지 않는다. 오래된 결과가 후속 변경으로 달라졌다면 파일 전체의 현재 일치만 보지 말고 dev 이력의 실제 반영 근거를 확인한다.
- 완료 보고에는 기본 checkout의 dev 반영 commit, 실제 검증 결과, 제거한 작업 디렉터리와 남긴 예외를 명시한다. `main` 직접 commit·merge와 기존 release tag 이동은 허용하지 않는다.

### 버전 상향의 완료 계약

- 사용자가 버전 상향을 요청하면 metadata·commit에서 멈추지 않고 dev 정상 push, 정확한 SHA의 CI 성공, 불변 numeric `X.Y.Z` tag, GitHub Release, 해당 release 이미지·alias와 Helm 발행 검증까지 완료한다. 버전 상향은 정식 발행을 포함한다. 단, 사용자가 명시적으로 준비만 요청하면 그 제한을 따른다.
- 진행 중인 다른 세션 변경은 포함하지 않으며 main PR·merge 소유권과 기존 tag 불변성을 유지한다. 운영 Kolla/native/schema 변경은 버전 발행과 별개로 기존 승인·선행 조건을 따른다.
- 모든 정식 GitHub Release 본문은 **한국어와 영어 두 언어 모두**에 버전 정보, 배포일자(시간대 포함), 수정·변경 사항, 지원 중단되거나 삭제된 기능을 각각 명시한다. 해당 항목이 없으면 각 언어에 `없음`/`None`이라고 명시하고, 확인되지 않은 지원 중단이나 운영 배포를 추정하지 않는다. 게시 전 항목과 한영 내용을 확인하며 이 규칙은 모든 후속 release에 적용한다.

### 사용자 요청 “배포”의 완료 계약

별도 지시가 없으면 “배포”는 아래 전 과정을 뜻한다. 단계 경계·push·container running만으로 완료를 보고하지 않는다.

1. 관련 저장소의 완료된 로컬 결과 전체를 필수 gate와 실제 실행 smoke로 검증한다. 공유 checkout의 사용자·다른 작업 변경은 보존하고, 필요하면 최신 `origin/dev` 기반 격리 clone의 local `dev`에서 통합한다.
2. 실제 실패·오류만 최소 수정한다. 기능 변경·개선은 먼저 사용자 동의를 받는다. 최종 관련 worktree/branch를 local `dev`에 정상 merge하고 통합 결과를 검증한 뒤 `origin/dev`로 정상 push한다. 미완료·무관한 작업은 몰래 포함하지 않는다.
3. push한 정확한 SHA의 GitHub CI/CD를 모니터링하고 실패 원인을 해결한다. 보호 규칙·필수 check·human reviewer 승인을 우회하지 않는다. `dev → main` PR·merge 소유권은 위 브랜치 정책을 따른다.
4. CI를 통과한 그 commit에 불변 tag를 붙인다. 사용자가 따로 “버전을 올려라”라고 지시하기 전까지 모든 release·배포는 `X.Y.Z`의 `Z`만 올린다(`1.53.0 → 1.53.1 → 1.53.2`, `npm run version:bump:patch`). 사용자가 버전을 올리라고 하면 그때 `Y`를 올리고 `Z`를 0으로 둔다(`1.53.2 → 1.54.0`, `npm run version:bump:minor`). `X`는 명시적 major 요청일 때만 올린다(2026-12-16 사용자 지시). 필요한 metadata는 CI 전에 동기화하지만 tag는 CI 성공 뒤에 생성하며 기존 tag를 이동하지 않는다.
   - 새 정식 release/tag 이름은 접두사 없는 `X.Y.Z`다(`1.32.1`). 기존 `vX.Y.Z`는 호환 입력으로 계속 지원한다. Package/Helm 버전은 접두사를 제거한 같은 SemVer이며 image version tag는 실제 Git tag 이름을 보존한다. Version bump가 CI 전에 tag를 만들지 않게 metadata만 갱신하고 exact-SHA CI 성공 뒤 불변 tag를 생성한다.
5. tag-triggered workflow의 version image/package 발행과 `latest` 또는 게시된 `stable` alias가 해당 release의 revision/digest를 가리키는지 검증한다. 실제 발행 실패를 해결하며 `dev`/`nightly` 또는 untagged main 이미지를 정식 release 증거로 대체하지 않는다.
6. 앞 단계와 복구 지점·auth/storage 선행 조건이 모두 충족된 뒤 실제 wireguard-server Kolla host에 SSH하여 다섯 서비스를 배포한다. 비밀·기존 datastore/volume·inventory·공유 인프라는 보존한다.
7. DMSLab 표준 inventory는 `/etc/kolla/multinode`다. 실행 전 native inventory parse와 `control`·`compute` 및 plugin 그룹의 실제 대상을 확인한다. 정식 reconfigure는 아래 **배포 실행 단위**를 따른다. `multimode` alias를 생성하거나 복구하지 않으며, 누락된 inventory의 fallback/no-host rc0를 배포 성공으로 대체하지 않는다. 기존 inventory 내용·대상과 과거 실행 기록은 보존한다.
8. 필요한 Afterglow·Lumen·Waygate·Drover·Palimpsest operator package만 정확한 release로 갱신한다. 기존 Kolla와 일반 Python 의존성은 보존하고, 기존 uv 정책·승인 범위 안에서 lock을 도구로 생성한다.
9. `https://cloud.dmslab.re.kr`에서 현재 최신 release의 실제 실행 버전·readiness·인증 경계와 사용자 화면을 확인한다. 로컬/synthetic proof와 운영 proof를 분리하고 미검증·차단 조건은 명시한다.
   - 운영·로컬 사용자 화면의 브라우저 확인은 `agent-browser` CLI로 한다(2026-12-16 사용자 지시). `agent-browser session id --scope worktree --prefix <작업>`로 세션 이름을 정해 모든 명령에 `--session`을 붙인다. 로그인 화면이 필요하면 전용 persistent profile(`--profile ~/.agent-browser/profiles/afterglow-dmslab`)을 쓰고, 로그인이 풀렸을 때만 `--headed` 창에서 사용자가 직접 로그인하게 한다. 비밀번호를 입력하거나 state 파일을 저장소에 두지 않으며, 확인이 끝나면 세션을 `close`한다.

**DMSLab 배포 실행 단위:** 앞으로 wireguard 배포서버(`172.30.0.50`)의 `/etc/kolla`에서 `kolla-ansible reconfigure -i multinode --limit compute`를 실행하고, 이어 `kolla-ansible reconfigure -i multinode --limit control --tags afterglow,lumen,waygate,drover,palimpsest`를 실행한다. 허용되는 추가 옵션은 `--limit`와 `--tag`/`--tags`뿐이다. `control`과 `compute`는 각각 전체 그룹으로만 제한하며 controller1/2/3을 개별 분할하거나 SSH/controller-loop wrapper로 대체하지 않는다. 실행에 임의의 3600초 제한을 두지 않고 전체 recap을 확보한다. 대상 inventory 및 tag에 포함되지 않는 별도 plugin 호스트는 이 두 실행의 성공에 포함시키지 말고 별도 확인·승인한다. 실행 전 DB migration·공유 writer·복구 조건과 기존 이미지/설정/키를 확인하고, 실행 후 각 대상의 digest·health와 실제 사용자 경로를 확인한다. 과거 전체 inventory 실행은 그 당시의 역사적 증거로 보존한다.


## Architecture maintenance

- 작업 시작 전에 root [`ARCHITECTURE.md`](ARCHITECTURE.md)를 읽는다. 이 문서는 현재 source의 정본이며 계획·roadmap·archive는 완료 증거가 아니다.
- code/config/schema/dependency/deploy/test를 변경하면 영향받는 `ARCHITECTURE.md` 본문과 상세 `docs/`를 같은 변경에서 갱신한다. 구조 영향이 없는 bugfix/refactor도 최신 review summary에 no-structure-impact 이유를 남긴다.
- 실제 source를 검토한 뒤 `python3 scripts/check_architecture.py --stamp --summary "<검토 요약>"`으로 stamp하고, 완료/commit 전 `python3 scripts/check_architecture.py --staged`를 통과시킨다. source와 문서가 충돌하면 source가 우선이다.
- 이 저장소의 문서 freshness guard는 표준 라이브러리와 Git만 사용하며 자동 stage/commit하지 않는다. hook이 설치되지 않은 환경에서도 위 명령을 직접 실행한다.

## Docker Compose 배포 계약

- `docker-compose.yml`은 독립 실행 가능한 최소 기본값이며 Afterglow `frontend`와 `backend`만 정의한다. Redis·DB·형제 서비스는 외부 설정을 사용한다. 소스 빌드나 개발/운영 보조 서비스를 이 파일에 추가하지 않는다.
- `docker-compose.dev.yml`은 현재 소스를 직접 빌드하는 개발 환경의 정본이다. Afterglow와 Lumen·Waygate·Drover(기존 Palimpsest 포함)를 개발 실행하고 기본적으로 Compose service DNS로 통신한다. `SERVICE_*_INTERNAL_URL` 또는 private `[services]`로 HTTP 목적지를 선택할 수 있고 명시적 빈 환경 변수는 일반 경로에서 카탈로그를 선택한다. DB는 아래 다섯 URL로 외부 대상을 명시할 수 있으며 cache/checkpointer·설정·키는 별도 계약이다.
- `docker-compose.prod.yml`은 GitHub/GHCR에서 빌드한 이미지를 pull·동기화하여 실행하는 운영 환경의 정본이다. `build:` 및 소스 빌드 fallback을 금지한다. HAProxy가 앞단에서 운영 인증서로 TLS 종료와 LB를 담당한다. 형제 서비스는 기본적으로 인증된 OpenStack service catalog endpoint를 사용하며 명시적 환경 변수/TOML override는 신뢰된 HTTPS endpoint만 허용한다. 개발 HTTP URL, 자동 self-signed 인증서 및 insecure secret 우회를 금지한다.
- 세 파일은 각각 명시적인 `-f`로 선택한다. 개발은 `npm run services:up` 또는 준비된 private env와 `docker-compose.dev.yml`로 실행하며, implicit override나 별도의 installed-image 개발 경로를 두지 않는다.
- 개별 서비스 개발은 `services:config/up -- --only lumen,waygate,palimpsest`에서 필요한 서비스만 선택한다. 선택하지 않은 Drover/Waygate의 callback·service project·checkout을 요구하지 않는다. Waygate를 선택하면 VM provisioning/agent callback 설정은 여전히 필수다.
- 기능테스트 datastore도 `docker-compose.dev.yml`의 `test` profile이 정본이며 별도 test manifest를 두지 않는다. 실행기는 기본 `afterglow-test` project에서 `mariadb/postgres/test-redis`만 명시적으로 기동·종료한다. 전용 loopback 3307/5434/6380과 tmpfs를 사용하고 개발 DB/cache·named volume·orphan을 삭제하지 않는다. 테스트만 실행할 때 cloud credential을 요구하거나 앱을 함께 시작하지 않는다.
- 모드 전환 시 기존 project·volume·암호화 키를 보존하고 다른 프로젝트를 중지/삭제하지 않는다. `down --volumes`와 광역 prune을 사용하지 않는다. Container health와 실제 authenticated dashboard/OpenStack 통신을 별도로 검증하고 upstream 오류를 성공으로 숨기지 않는다.

### DB 목적지와 운영 호환성 평가

- Compose DB 입력은 `AFTERGLOW_DATABASE_URL`, `WAYGATE_DATABASE_URL`, `DROVER_DATABASE_URL`, `LUMEN_DATABASE_URL`, `PALIMPSEST_DATABASE_URL` 다섯 개다. Shell > 선택한 env-file 순서이며 dev unset/empty는 서비스별 local fallback, 최소/prod의 `AFTERGLOW_DATABASE_URL`은 nonempty 필수다. API·worker·migration/bootstrap은 같은 서비스 DB를 사용한다. 일반 `DATABASE_URL`은 컨테이너 내부 설정 이름이지 이 목적지들의 공통 override가 아니다.
- `services:config/up`은 외부 DB를 허용하고 URL을 셸·`.env`에서 Compose가 직접 읽는다(private 복사본 없음, 출력 금지). Runner는 `.env`, 직접 Compose는 명시한 `--env-file`을 사용하며 셸 값이 우선한다. 설정 준비는 호환성 증거가 아니고 `up`은 선택 DB의 migration/bootstrap과 writer를 실행한다.
- Image-only 재기동도 기존 container의 실제 DB URL·key·mount·port와 render 결과를 **실제 apply와 동일한 실행기·환경**에서 비교한다. Bun/Eval preflight 후 별도 persistent shell로 apply하면 shell override가 달라질 수 있으므로 섞지 않는다. 설정 파일 SHA나 health 성공만으로 목적지 보존을 주장하지 않으며, 기존 auto-create 설정은 readiness 전에 schema를 쓸 수 있다. 불일치는 apply 전에 차단하고 사후에도 exact env를 확인하며 비밀 값은 출력하지 않는다.
- **모든 DB 영향 변경은 운영 동기화 영향과 양방향 호환성(새 writer/기존 schema, 기존 writer/새 schema)을 현재 배포 revision·schema 증거로 명시적으로 평가하거나 누락 증거를 밝힌다. 새 test/local DB 성공은 운영 qualification이 아니다.** 같은 운영 URL은 공유 DB 직접 접근이지 synchronization/replication이 아니며 자동 복사를 제공하지 않는다. 과거의 무조건 local-only 정책은 이 명시적 목적지·평가 정책으로 대체하되, 기존 architecture/release 장애 기록은 역사적 증거로 보존한다.
- 평가는 승인된 격리 환경의 복원 production snapshot을 우선한다. Source/image revision·digest, 서비스 manifest/ledger의 logical ID·경로·checksum과 실제 schema, pending/destructive migration·backfill/lock, engine/version·charset/collation·`sql_mode`를 비교한다. 알 수 없거나 더 최신 schema는 자동 호환이 아니다. Disposable 환경에서 양방향 read/write와 mixed-version API/worker·queue/rolling upgrade, backup+restore 및 downgrade/rollback 제한을 검증한다. 개발 qualification에서 운영 DB를 조회·변경하지 않고, 운영 증거는 운영자가 승인된 경로로 제공한 자료를 사용한다.
- Drover/Lumen/Waygate의 `<service>/scripts/migrate.py`와 `<service>/migrations/manifest.txt`가 migration 정본이다. 현재 runner는 `--apply` 없이도 `schema_migrations`를 생성할 수 있으므로 운영 read-only 검사에 사용하지 않는다. Lumen apply는 history backfill/검증도 한다. Palimpsest Hub `bootstrap.py` → `database.create_schema()`는 `Base.metadata.create_all` 뒤 명시한 build lease·key issuer provenance·nullable key-audit column의 offline 확장을 수행한다. API/worker를 중지한 뒤 적용하며 일반 schema migration·기존 데이터 backfill·운영 양방향 호환성 qualification을 대신하지 않는다. Afterglow의 SQL 적용은 `backend/migrations/manifest.txt`와 [배포 가이드](deployment.md#운영-데이터와-양방향-호환성-평가)를 따른다.
- 외부 암호문에는 원래 키·rotation 상태가 필요하다. Dev runner가 생성한 local 키는 ciphertext 호환성 증거가 아니며 다섯 URL은 외부 키·Redis·PostgreSQL/checkpointer·CAS/blob를 자동 import하지 않는다. Companion state의 일관된 복원·격리와 key 보존을 별도 확인한다. Live write/migration은 기존 승인이 필요하고 volume/key 보존·no prune 규칙도 유지한다. Backup 복구가 시험되지 않았거나 irreversible DDL/backfill 이후 image만 내리는 경우 rollback을 보장하지 않는다.


## 태스크 명세

하네스 입력은 다음 형식을 사용한다.

```text
[목표]
<한 문장 목표>

[현재 상태]
<관련 파일 경로와 현재 동작>

[요구 사항]
- <구체적 요구 사항 1>
- <구체적 요구 사항 2>

[제약]
- dev 브랜치에서만 작업
- <기타 제약>

[완료 기준]
- <확인 방법>
```

## 프로젝트와 기술 스택

```text
backend/              FastAPI + openstacksdk
  app/api/            OpenStack 서비스별 라우터
    k3s/              k3s 프로비저닝 API
    union/            Union Mount 레이어 API
  app/services/       OpenStack 클라이언트 래퍼
  app/models/         Pydantic/SQLAlchemy 모델
  app/templates/      cloud-init Jinja2 템플릿
  tests/              pytest
frontend/             SvelteKit + TypeScript + Tailwind CSS 4
  src/routes/         페이지 라우터
  src/lib/components/ UI 컴포넌트
  src/lib/utils/      유틸리티
  src/lib/stores/     Svelte stores
  src/lib/api/        API 클라이언트
openspec/             changes/<slug>/ 진행 기록과 archive/ 완료 기록
milestone.md          OpenSpec redirect stub; append 대상이 아님
```

| 영역 | 기술 |
| --- | --- |
| Backend | FastAPI 0.125, Python 3.12, openstacksdk 3.3 |
| Frontend | SvelteKit 2.50, Svelte 5, Tailwind CSS 4 |
| DB/Cache | SQLAlchemy 2.0 asyncio + asyncmy, Redis 7 |
| 특화 기능 | k3s, content-addressable OverlayFS layer, AES-256-GCM kubeconfig |
| 스토리지 | CephFS via Manila (layer-store-rw / layer-store-ro / manifest-store) |

## 프론트엔드 UI/UX 디자인 시스템

- UI/UX 또는 시각 변경 전 root `DESIGN.md`를 읽는다.
- 시각 변경 전 `DESIGN.md`의 `Layout & responsive hierarchy`까지 읽고, mobile (`<768px`), tablet (`768–1023px`), desktop (`≥1024px`)에서 navigation, columns, table/card fallback, overlay, action placement 계약을 구현·검증한다.
- 권위 순서는 `frontend/src/routes/layout.css` → `frontend/src/lib/design/tokens.ts` → `frontend/src/lib/components/ui` → feature composition이다.
- 새 색상, gradient, 상태 tone, motion, component pattern은 feature 구현 전에 `layout.css`, `tokens.ts`, UI primitive, tests, `DESIGN.md`에 먼저 정의한다.
- 새 frontend 파일에는 raw hex 또는 raw Tailwind palette 색상 클래스를 추가하지 않는다. Legacy 색상은 `legacyVisualDebt.ts` guardrail baseline에만 남긴다.
- status는 `StatusChip`/`Pill`, action은 `Button`, alert는 `Alert`, form은 `Field`/input primitives, table은 `TableShell`을 우선 사용한다.
- 대시보드 자체 수치 시각화는 Bklit UI 기반 공통 component와 `charts/BklitChart.svelte`를 사용한다. Route별 SVG/CSS 차트·새 chart library를 추가하지 않는다. Client-only React 경계·결측/0/무제한·단위/시간·locale/theme/reduced-motion 및 immutable upstream 갱신 절차는 [`../frontend/README.md`](../frontend/README.md#dashboard-charts-bklit-ui)를 따른다. 편집 토폴로지·외부 Grafana·작업 진행 상태는 별도 계약이며 그 내부 수치 그래프만 Bklit로 렌더링한다.
- `DESIGN.md`의 scrim, layer, motion, reduced-motion 규칙을 따른다. 새 route/component은 token/primitive 확장 → primitive test → feature composition → visual-debt 검사 순으로 만든다.
- UI 문구는 한국어 source와 등록된 모든 지원 언어의 동일 키 카탈로그를 사용한다(`frontend/src/lib/i18n/locales.ts`가 locale 정본). `t()`는 markup/derived/getter/event 시점에만 호출하고 모듈 최상위·load에서 호출하지 않는다. 날짜·숫자에는 format 시점의 `intlLocale()`을 사용하고 API 데이터·식별자는 바꾸지 않는다.
- 번역 변경은 [`frontend-localization.md`](frontend-localization.md)의 CSV·검수 계약을 따른다. `npm --prefix frontend run i18n:check`와 `i18n:scan`을 실행하고 지원 언어에서 실제 responsive UI를 확인한다. allowlist에는 UI 누락이 아닌 정확한 데이터 줄과 이유만 추가한다.

## 개발, 테스트, OpenSpec

### 테스트 의무와 4계층 계약

- 백엔드 엔드포인트 구현에는 반드시 `backend/tests/` pytest를 함께 작성한다. 테스트 없는 endpoint는 미완료다.
- 계층별 테스트 계약:
  1. **단위 테스트 (Unit)**: `npm run test:unit:backend`, `npm run test:unit:frontend`, `npm run test:unit` (외부 네트워크·Docker·자격 증명 없음; 전체 unit은 오케스트레이터 회귀 포함). backend unit은 `pytest-xdist -n 4 --dist worksteal`로 실행하며 `backend/tests/_network_guard.py` network guard(`conftest.py`가 autouse로 등록)가 non-loopback connect·UDP `sendto`와 localhost 이외 호스트 이름의 DNS 조회(`socket.getaddrinfo`)를 실패시킨다.
  2. **소비자 계약 테스트 (Contract)**: `npm run test:contract` (`backend/tests/contracts/`의 BFF/SDK/catalog/ingress 경계)
  3. **국소 기능 테스트 (Functional)**: `npm run test:functional` (`docker-compose.dev.yml`의 실제 MariaDB/PostgreSQL/Redis test profile). 기본 전용 project 자동 기동·종료이며 데이터는 tmpfs다. 재사용은 `--no-start`, 실행 중 유지/디버깅은 `--keep`이고 중지 시 데이터는 사라진다.
  4. **실제 환경 테스트 (Live OpenStack)**: `npm run test:live` (`live:{auth,admin,compute,network,storage,layers}`). 자격 증명/도달성 미비는 검증 공백으로 보고하지만, 사전조건 충족 뒤의 테스트 실패는 결함으로 처리한다.
- **독립 서비스 실제 로직 검증 (Service-real)**은 위 계층과 별도다. `test:lumen/waygate/palimpsest`의 BFF mocks, `test:functional`의 실제 DB 또는 synthetic browser fixture 성공을 서비스 실행 성공으로 표기하지 않는다. Lumen·Waygate·Palimpsest 로직 변경은 현재 source API/worker를 로컬 또는 Docker로 실행하고 `npm run services:verify -- <service> --exercise`나 서비스 소유 system runner에서 바뀐 경로를 실제 HTTP로 검증한다. URL·API key/Keystone token·project/model/server/blob는 수동 지정하며 실제 인증/인가를 우회하지 않는다.
- 보고에는 실제인 API·DB·worker·blob/WireGuard kernel과 모의인 identity/provider/cloud 경계를 구분한다. `services:verify` 기본 모드는 인증 조회만 하며 acceptance가 아니다. Lumen provider 호출은 비용 opt-in, Waygate client control과 VM callback/data plane은 별개, Palimpsest Hub와 KVM/OpenStack build/consume도 별개다. 사전조건 누락은 검증 공백이며, 준비된 환경의 assertion/cleanup 실패를 skip·fallback으로 숨기지 않는다.
- 검증 진행 순서: exact selector → named target → cross-cutting target (`npm run test:all`).
- `npm run test:list`로 target을 확인한다.
- named target: `npm run test:target -- <target>`
- backend exact selector: `npm run test:target -- backend:tests/test_file.py::test_name`
- frontend exact selector: `npm run test:target -- frontend:src/path/file.test.ts`
- backend endpoint 변경은 관련 `backend/tests` selector 뒤 도메인 target(`auth`, `access`, `layers` 등)을 실행한다.

### 커밋 전 필수 검증

확정 게이트 명령 하나로 검증한다.

```bash
npm run test:gate
```

`test:gate` (`npm run test:all` + `npm run lint:backend`)가 성공한 경우에만 `git add <변경 파일>`, `git commit -m "type: 요약"`, `git push origin <작업 브랜치>`를 진행한다. 작업 브랜치는 기본 `dev`이며 사용자 승인 현지화 작업은 `i18n`이다. 실패하면 커밋하지 않고 원인을 수정한 뒤 다시 실행한다.
### OpenSpec

- 신규 작업: `openspec new change <slug> --schema rapid`, then `proposal.md`와 `tasks.md`를 채운다.
- 작업 중: `openspec/changes/<slug>/tasks.md`의 `[ ]`를 `[x]`로 갱신한다.
- 완료: `openspec archive <slug> --skip-specs --yes`. 이 프로젝트는 specs 레이어를 두지 않으며 기능 명세는 `docs/`와 `union.md`가 담당한다.
- 현황: `openspec list`. 작업 change는 `openspec/changes/`, 완료분은 `openspec/changes/archive/`.
- OpenSpec slash command/skill은 현재 checkout `.claude/` 아래의 machine-local asset이며 `.git/info/exclude`에 등록된다. 머신별 최초 한 번 `openspec init` 또는 `openspec update`를 실행한다.

### 설정 파일 동기화

`afterglow.conf`가 유일한 base configuration filename이다. 활성 override는 같은 디렉터리의 `afterglow.*.conf`와 선택적 `config.gpu.toml`이다. 예시 정본은 `afterglow.conf.example` 하나다.

`afterglow.conf` 항목 추가·변경 시 함께 갱신한다.

- `backend/app/config.py`: `_load_toml()` flat dict와 `Settings` 필드
- `generate_k8s.py`: 비밀은 `render_secret()`, 나머지는 `_render_toml_for_k8s()`
- `afterglow.conf.example`: 예시와 주석

`backend/app/config.py` 필드 추가·변경 시에도 `generate_k8s.py`와 `afterglow.conf.example`를 갱신한다. password, secret, token, key는 `render_secret()`로 secret.yaml 환경변수에 주입하며 ConfigMap에는 넣지 않는다.

### API 버전

모든 신규 라우터는 `/api/v1` 단독 mount다. 개별 `APIRouter()`에는 prefix를 두지 않고 `backend/app/main.py`에서 `prefix="/api/v1/<resource>"`로 mount한다. baked cloud-init 계약인 아래 세 endpoint만 legacy `/api` dual-mount를 유지한다.

- `POST /api/k3s/callback`
- `POST /api/instances/{id}/health/report`
- `POST /api/instances/{id}/credentials/rotate-cephx`

프론트엔드, 테스트, 배포 설정 모두 `/api/v1/...`을 사용한다. 소유권 검증 대상 리소스 endpoint는 `main.py` `_AUDIT_PREFIX_MAP`에 `/api/v1/<resource>`를 반드시 추가한다. `backend/tests/test_api_v1_legacy_compat.py`의 baked legacy contract는 삭제하거나 무력화하지 않는다.

### Palimpsest

레이어드 VM 작업은 아래 순서로 읽는다.

1. `docs/palimpsest.md`: 도메인 정의, 세대/용어, digest 규칙
2. `docs/squashfs-layer-pipeline.md`: 운영 중인 Palimpsest core pipeline
3. `union.md`: content-addressable, single-parent, 3-lock 불변성, GC 설계 원칙

`.sqsh` blob byte sha256을 digest로 사용한다. 재현은 기존 layer 재사용, 재빌드는 새 digest layer 추가다. 기존 layer를 덮어쓰지 않는다.

## CI 파이프라인 성능 규정

근거는 두 가지다. 하나는 2026-09 afterglow CI 실측이다(실행 40건, `Layered Tests` 크리티컬 패스 중앙값 143초, p90 155초). 다른 하나는 Linear의 CI 개편 사례다. CI를 바꾸는 모든 변경은 아래 규칙을 따른다. 여기에는 `.github/workflows/`의 모든 workflow와 `scripts/ci/`가 포함된다. 현재 구조는 `ARCHITECTURE.md`의 `CI와 이미지 발행`이 정본이다.

1. **측정 먼저, 추정 금지.**
   - CI를 바꾸기 전과 후에 최근 20회 이상 실행의 잡·스텝 시간을 `gh run list` / `gh api .../actions/runs/<id>/jobs`로 수집한다.
   - 크리티컬 패스(실행 생성부터 마지막 필수 잡 종료까지)의 중앙값과 p90을 변경 기록(OpenSpec proposal, PR, 커밋 본문)에 남긴다.
   - 절감 효과는 합산되지 않으므로 가장 긴 잡부터 줄인다. 효과는 실제 CI 전후 수치로만 주장한다.
2. **목표 지표를 먼저 정한다.** 이 저장소는 public이고 무료 GitHub-hosted `ubuntu-latest`(4 vCPU)를 쓰므로 wall-clock(대기 시간)이 목표다. private 저장소나 유료 runner는 runner-minutes(비용)도 함께 본다.
3. **게이트 잡을 다른 잡 앞에 두지 않는다.**
   - 버전·문서·아키텍처 검사 같은 fail-fast 잡은 테스트 잡의 `needs:`로 걸지 말고 병렬로 실행한다. `test.yml`의 `version-check`는 어떤 테스트 잡의 `needs:`도 아니다. 실제 자격 증명을 쓰는 마지막 opt-in 잡 `test-live`만 이를 기다린다.
   - 이미지·패키지 **발행(push)과 배포**는 테스트 워크플로우 전체 결과로 게이팅한다. 아무것도 발행하지 않는 PR 검증 빌드는 테스트와 병렬로 돌려도 되며 이 규칙에 맞는다.
   - 현재 구성: `docker-build.yml`의 Afterglow 이미지 발행(`build`, `manifest`)은 `changes`가 `needs: [test, test-pr]`로 게이팅한다. PR은 이미지를 빌드하지 않으므로 PR 검증 빌드는 없다.
   - 현재 예외: `helm-release.yml`(main push와 안정 `X.Y.Z`·historical `vX.Y.Z` 태그의 Helm chart OCI 발행)과 `docs.yml`(main push의 GitHub Pages 배포)은 별도 workflow라 `Layered Tests` 결과를 기다리지 않는다. 연결 방식은 `openspec/changes/ci-critical-path-review-follow-up`에 남겼다.
   - `promote-kolla-role-tags.yml`은 아무것도 발행하지 않고 `automation/kolla-role-tags` PR만 열므로 위 발행 게이팅 대상이 아니다. 그러나 그 PR은 자동으로 테스트되지 않는다. 이 workflow는 checkout이 남긴 `GITHUB_TOKEN`으로 브랜치를 push하고 `GH_TOKEN: ${{ github.token }}`으로 `gh pr create`를 실행한다. GitHub은 `GITHUB_TOKEN`이 일으킨 이벤트로 새 workflow 실행을 시작하지 않으므로(`workflow_dispatch`·`repository_dispatch` 제외) `docker-build.yml`의 `pull_request` 검사(`Layered Tests (PR)`)가 시작되지 않는다. 이후 매시간 force-push로 PR을 갱신해도 `synchronize`가 발생하지 않는다.
   - 병합 전에 maintainer가 PR의 마지막 갱신 뒤 PR을 닫았다가 다시 열어 사용자 이벤트로 검사를 시작한다. promotion이 병합되지 않은 동안 workflow는 매시간 실행마다 `main`에서 새 커밋을 만들어 force-push한다. 그래서 병합 직전에 PR head가 검사가 실행된 head와 같은지 확인하고, 다르면 다시 닫았다 연다. 이 브랜치에서 `docker-build.yml`을 `workflow_dispatch`로 실행하지 않는다. dispatch는 `test` 뒤 이미지 빌드·발행 경로를 타고, `main`·release 태그가 아닌 ref는 `dev` 계열 태그로 push한다.
   - 병합 뒤 `main` push 실행의 `Layered Tests`는 이미지 발행만 게이팅한다. 병합된 lock이 Kolla operator 환경에 반영되는 것은 막지 않으므로 병합 전 테스트를 대신하지 않는다. GitHub App/PAT 토큰으로 바꾸는 방안(새 secret이 필요한 owner 작업)은 같은 follow-up change에 남겼다.
   - 문서화된 예외: `docker-build.yml`의 `pr-dedup`은 fail-fast 검사가 아니지만 모든 PR에서 `test-pr` 앞에 놓이는 직렬 잡이다. 중복 판단이 `test-pr` 실행 여부의 입력이고, 아래 transitive skip 제약 때문에 조건부로 만들 수 없다. 추가 지연은 추정치(중앙값 약 9초)뿐이며 PR 경로 실측은 같은 follow-up change에 남아 있다.
   - skipped 잡 뒤의 잡은 암묵적 `success()`에 기대지 말고 `!cancelled()`와 앞 잡 결과를 명시한다.
   - `if:`에 `!cancelled()` 같은 status 함수를 쓰면 암묵적 `success()`가 사라진다. skipped 잡의 output은 빈 문자열이므로 `needs.X.outputs.Y != 'true'` 같은 조건은 X가 skipped여도 참이 된다. 특정 이벤트 전용 잡은 `github.event_name` 조건을 맨 앞에 명시한다.
   - reusable workflow caller에는 skipped 조상을 두지 않는다. 내부 잡까지 건너뛸 수 있으므로 push와 PR caller를 분리한다(`test`/`test-pr`). `test-pr`은 `github.event_name == 'pull_request'`에서만 실행된다.
   - 여러 caller 결과로 게이팅할 때는 각 결과를 자기 이벤트에 연결한다. `needs.a.result == 'success' || needs.b.result == 'success'`처럼 합치면 한 caller의 통과가 다른 caller의 실패를 가린다.
4. **잡당 고정비를 측정한다.**
   - checkout, 의존성 설치, 서비스 준비 시간을 잰다. 캐시 복원이 재설치보다 느리면 캐시를 쓰지 않는다.
   - 서비스 컨테이너 health-check는 짧은 interval(예: 2초)과 충분한 retries(또는 start-period)로 설정한다. `test.yml`의 MariaDB/PostgreSQL/Redis(functional·live)는 interval/timeout/retries가 `docker-compose.dev.yml` `test` profile과 같은 2s/5s/20이다.
   - compose test profile은 tmpfs를 쓰지만 CI service는 tmpfs 없이 container 디스크에서 초기화하므로, CI에만 `--health-start-period 30s`를 더한다. Docker 25+는 start period 동안 `--health-start-interval`(기본 5초) 간격으로 검사하므로 이것도 2s로 둔다(API 1.44+). 그래야 정상 경로의 준비 대기가 늘지 않는다.
5. **샤딩은 고정비가 작을 때만 한다.**
   - 테스트 러너가 작업을 나누는 단위(vitest는 파일)로 균형을 맞춘다.
   - 샤드 명령은 러너를 직접 호출한다. 래퍼 스크립트 뒤에 `-- --shard`를 붙이면 인자가 전달되지 않아 전체 스위트가 조용히 돌 수 있다(`npm run test:unit:frontend -- --shard`가 그랬다).
   - 샤드별 실행 파일 수를 CI에서 검증한다(`scripts/ci/verify-vitest-shard.js`).
6. **격리 해제는 opt-in으로만 한다.**
   - `isolate: false`, 워커 간 모듈 공유 같은 최적화는 전역에 적용하지 않는다. `--no-isolate`는 순서 의존 실패와 OOM으로 기각됐다.
   - 먼저 순서를 섞어(shuffle) 2회 이상 실행해 상태 누수를 확인하고, 안전한 파일만 명시적으로 opt-in한다.
   - `vi.stubGlobal`·전역 상태를 바꾼 테스트는 반드시 복원한다.
7. **테스트는 hermetic해야 병렬화할 수 있다.**
   - 단위 테스트는 실제 외부 서비스(Keystone, Prometheus 등)에 접속하지 않는다. 로컬 설정 파일(`afterglow.conf`)이 있느냐에 따라 결과나 시간이 달라지면 결함이다.
   - `backend/tests/_network_guard.py` guard(`conftest.py`가 autouse로 등록)가 강제하는 범위는 unit/contract 계층의 네트워크 접근이다. non-loopback connect·UDP `sendto`와 localhost 이외 호스트 이름의 `socket.getaddrinfo`(DNS 조회)를 차단한다. 앱 코드가 차단 예외를 삼켜도 teardown에서 테스트를 실패시키며, 이 teardown은 별도 pytest 프로세스 테스트가 고정한다. DNS까지 막는 이유는 CI에 `afterglow.conf`가 없어서다. 기본값(`http://prometheus:9090` 등)의 이름은 connect 전에 DNS에서 실패하므로, DNS를 막지 않으면 mock이 빠진 테스트가 CI에서 통과한다.
   - guard가 강제하지 않는 것: 설정 파일 로딩은 격리하지 않는다. 네트워크 호출 없이 `afterglow.conf` 값에만 의존하는 결과 차이는 잡지 못한다. `socket.getaddrinfo`를 거치지 않는 이름 해석과 `sendmsg`도 차단하지 않는다.
   - 병렬 실행(pytest-xdist 등)의 워커 수는 CI vCPU에 맞춰 명시한다(`-n 4`, `-n auto` 금지).
8. **변경 감지의 diff 기준을 정확히 한다.**
   - push는 `github.event.before..github.sha`로 비교한다. zero SHA·forced push·fetch 실패 시에는 전체를 대상으로 한다.
   - PR은 base..head로 비교한다. Afterglow 이미지 target 감지는 PR에서 빌드하지 않으므로 PR diff를 계산하지 않는다.
   - `HEAD^1..HEAD`처럼 push의 마지막 커밋만 보는 비교는 금지한다. 이미지 target 감지(`scripts/ci/detect-build-targets.js`)와 Helm chart 발행 판단(`scripts/ci/helm-publish-decision.js`)이 같은 event 기준 구현을 쓴다.
   - 변경 파일 목록은 rename 감지 없이 만든다(`git diff --no-renames --name-only`). 기본 rename 감지는 경로 규칙 밖으로 옮긴 파일을 도착 경로로만 보고해 원래 대상을 놓친다.
   - 기준을 만들지 못해 전체로 fallback할 때, 예상하지 못한 원인(fetch/diff 실패, 잘못된 before SHA)은 `::warning::`으로 남긴다. 비용 변화가 조용히 지나가지 않게 하려는 것이다.
   - 발행 산출물(이미지 등)은 실제 발행된 revision을 기준으로 판단한다. `org.opencontainers.image.revision` label을 쓰며, 규칙은 `scripts/ci/detect-build-targets.js`에 있다.
   - 발행 revision을 읽지 못한 레지스트리 오류(인증·전송·rate limit)는 부재로 취급하지 않고 더 빌드하며 경고한다. 이미지·label이 없는 bootstrap만 event 기준으로 fallback한다.
9. **중복 실행은 입력 동일성으로만 제거한다.**
   - 같은 저장소의 브랜치에서 온 PR이고 merge 트리가 head 트리와 같을 때만 PR 테스트를 건너뛴다. 현재 구성(`docker-build.yml` `pr-dedup`, 규칙은 `scripts/ci/pr-dedup.js`)은 여기에 두 조건을 더한다. head ref가 `dev`여야 하고, 그 head SHA의 `docker-build.yml` push 실행이 존재해야 한다.
   - fork PR과 dependabot PR은 항상 테스트한다.
   - 브랜치 이름만으로 판단하지 않는다. fork의 동명 브랜치로 우회할 수 있다.
   - tree가 같다고 해서 같은 입력을 테스트한 실행이 있는 것은 아니다. push trigger의 `paths-ignore`에 걸린 push는 실행을 만들지 않는데, 그 경로의 파일도 테스트 입력이다(예: `check_architecture.py`의 source snapshot). 그래서 건너뛰기 전에 그 SHA의 push 실행이 존재하는지 확인한다. 실행이 0건이면 테스트한다. 결론은 보지 않는다. synchronize 시점에는 push 실행이 대개 아직 진행 중이기 때문이다.
   - 판단 오류(git·API·JSON)는 테스트 실행(skip=false)으로 처리한다.
   - 건너뛴 PR은 같은 입력을 테스트한 push 실행에 결과를 맡긴다. 병합자는 dedup notice의 실행 링크에서 그 push 실행이 green인지 확인한 뒤 병합한다. 실행이 존재한다고 해서 그 실행이 통과한 것은 아니다.
   - push 실행에는 `cancel-in-progress`를 두지 않는다. 오래된 실행의 재발행은 발행 revision 가드로 막는다.
   - 가드는 ancestry만으로 판단하지 않는다. 이번 SHA가 태그가 추적하는 브랜치(`:dev`→`dev`, `:nightly`→`main`, 실행 ref가 아님)의 끝이면(force-push rollback 포함) 발행하고, 그 브랜치 끝이 바뀌었고 발행본이 더 새로울 때만 건너뛴다. rollback할 때는 되돌릴 commit의 진행 중인 실행을 취소한다.
10. **보안: public 저장소의 `pull_request` 코드를 self-hosted runner에서 실행하지 않는다.**
    - 예외: `runs-on`이 정확히 `${{ (github.event_name == 'push' || github.event_name == 'workflow_dispatch') && 'afterglow-arc' || 'ubuntu-latest' }}`인 잡은 PR에서 hosted를 쓰므로 `if:` 없이 허용한다. 다른 expression은 허용하지 않는다.
    - 워크플로우 YAML의 `if:` guard를 둔다. PR이 YAML을 수정할 수 있으므로 settings-level 통제(runner group의 저장소 제한, fork PR 승인 설정)로도 보장한다. 두 층이 모두 필요하다.
    - PR 이벤트에서는 레지스트리 자격 증명을 쓰는 step을 실행하지 않는다.
    - PR에서 도달하는 trigger는 `pull_request`만이 아니다. `pull_request_review`, `pull_request_review_comment`, `issue_comment`, `workflow_run`, `merge_group`도 PR 코드를 실행하거나 PR head를 checkout할 수 있다. `pull_request_target`은 쓰지 않는다.
    - 한 줄 리터럴 GitHub-hosted label이 아닌 runner(self-hosted, matrix expression, 목록·group)를 쓰는 잡은 `if:`의 최상위 conjunct로 PR을 제외한다. PR에서 도달하는 trigger가 `pull_request`뿐인 workflow에서는 `github.event_name != 'pull_request'`로 충분하다. 다른 PR 도달 trigger가 있으면 allow-list(`github.event_name == 'push'` 등 PR에서 도달하지 않는 이벤트)를 쓴다. 그 이벤트들에서 `!= 'pull_request'`는 항상 참이기 때문이다. step 출력(`is_pr` 등)만으로 PR을 제외하지 않는다.
    - PR에서 도달하는 잡과 PR caller가 부르는 reusable workflow(`test.yml`)의 모든 잡은 GitHub-hosted `ubuntu-*`에서 실행한다. `scripts/github-actions-contract.test.js`가 모든 workflow를 파싱해 이 YAML guard를 고정한다. PR은 YAML과 계약을 함께 고칠 수 있으므로 아래 settings-level 통제가 함께 필요하다.
    - PR 코드를 실행하는 reusable workflow caller에는 쓰지 않는 `secrets: inherit`를 두지 않는다(`test-pr`). PR 코드를 실행하는 `pr-dedup`·`changes`는 push 전용 registry login step 밖에서 `secrets`를 참조하지 않는다(계약이 고정한다). workflow-level `env`의 `REGISTRY`(`secrets.REGISTRY_URL`, registry host이며 자격 증명이 아니다)는 모든 잡에 상속된다.
    - settings-level 통제는 owner 작업이다. AI 에이전트는 설정을 바꾸지 않는다. 2026-09-24 read-only 조회 결과는 다음과 같다.
      - 저장소는 organization `openstack-afterglow` 소유의 public 저장소이고 org plan은 free다.
      - 저장소 수준 self-hosted runner는 0개다(`GET .../actions/runners`). build matrix가 쓰는 `[self-hosted, linux, x64]` runner는 저장소가 아니라 organization 이상 수준에서 제공된다(목록은 권한 부족으로 확인하지 못했다).
      - runner group 설정은 사용 가능한 토큰으로 읽지 못했다(HTTP 403, `admin:org` 필요). 현재 저장소 제한 상태는 확인하지 않았다.
      - fork PR 승인 정책(`GET repos/openstack-afterglow/openstack-afterglow/actions/permissions/fork-pr-contributor-approval`)은 `first_time_contributors`다.
    - owner가 할 일:
      - org owner: Organization settings → Actions → Runner groups → 그 runner가 속한 group → Repository access에서 그 runner를 쓸 저장소만 선택하고, public 저장소 허용 여부를 확인한다.
      - repo admin: Settings → Actions → General → "Approval for running fork pull request workflows from contributors" → "Require approval for all external contributors"를 선택한다.
11. **CI 형태는 계약 테스트로 고정한다.**
    - 샤드 수, 게이트 병렬성, dedup 조건, diff 기준 같은 불변식을 저장소의 테스트로 검증해 회귀를 막는다. `scripts/github-actions-contract.test.js`, `scripts/test-target.test.js`, `scripts/ci/*.test.js`가 `npm run test:orchestration`에서 실행된다. 모든 `scripts/ci/*.test.js`가 여기에 포함되는지도 계약이 확인한다.
    - 안전 단계는 존재만이 아니라 게이트하는지도 고정한다. 검증·guard step과 필수 테스트 계층 step에 `if:`, `continue-on-error:`, `|| true`가 붙거나, 명령이 바뀌거나, 오류 arm이 사라지면 계약이 실패해야 한다. 실제 자격 증명을 쓰는 opt-in 잡(`test-live`)의 `if:`에는 status 함수(`always()` 등)를 두지 않는다.
    - 판단 로직은 workflow 인라인 쉘보다 `scripts/ci/`의 테스트 가능한 스크립트에 둔다. 계약은 workflow가 그 스크립트를 호출하는지를 고정하고, 규칙은 스크립트의 단위 테스트가 고정한다.
    - 불변식을 바꾸면 계약 테스트를 같은 변경에서 의도적으로 갱신한다.
12. **지속 개선.**
    - CI를 바꾸는 변경에는 전후 실측을 첨부한다.
    - 다음 중 하나가 생기면 위 1번 절차로 다시 측정하고 가장 긴 잡부터 개선한다.
      - 크리티컬 패스 중앙값이 기록된 기준(143초)보다 20% 이상 나빠진다.
      - 테스트 수가 크게 늘어난다.
      - 새 테스트 계층이 추가된다.

## 보안 개발 가이드라인

Afterglow는 cloud-init/SSH root 실행과 OpenStack 멀티테넌트 리소스를 다룬다. 새 코드와 리뷰에 아래를 적용한다.

1. **쉘·cloud-init·템플릿 보간**: 동적 값과 외부 OpenStack API 반환값 모두 Python `shlex.quote()` 또는 Jinja2 `| shlex_quote`로 쿼팅한다.
2. **입력 검증**: 실행 context로 흐르는 입력은 Pydantic whitelist regex로 검증하고 출력에서 다시 쿼팅한다. YAML에 들어가는 값은 newline injection도 막는다.
3. **fail-closed**: 토큰 바인딩, 세션 blacklist, 소유권 검증은 예외 시 거부한다. `except Exception: pass`나 warning 뒤 허용은 금지다. 로그인 잠금의 Redis 장애 fail-open은 의도된 예외다.
4. **timing-safe compare**: API/download token, HMAC, webhook secret은 `==`가 아니라 `hmac.compare_digest`를 사용한다.
5. **인가**: 앱 DB resource는 `resource.project_id == token_info["project_id"]`를 확인한다. admin endpoint는 `Depends(require_admin)`를 선언한다.
6. **시크릿**: 하드코딩·평문 logging·5xx 내부정보 노출을 금지한다. 비밀 설정은 secret.yaml으로만 전달한다.
7. **신규 endpoint 확인**: 인증 dependency, project ownership, Pydantic validation, shell/cloud-init quoting, security/injection regression test를 모두 확인한다.

## 커밋과 금지 사항

- 브랜치: 기본 `dev`; 사용자 승인 현지화 작업은 최신 `origin/dev`를 반영한 별도 `i18n` worktree
- 메시지: `feat`, `fix`, `refactor`, `docs`, `test`, `chore` 중 하나로 시작
- 커밋 전 `git status`로 불필요한 파일을 확인
- `main` 직접 커밋, `git push --force`, `.env`/시크릿 커밋, 플래닝 없는 대규모 refactor, 테스트 없는 backend endpoint 커밋 금지

## Skill routing

- product idea/brainstorm → `/office-hours`
- strategy/scope → `/plan-ceo-review`
- architecture → `/plan-eng-review`
- design system/plan review → `/design-consultation` 또는 `/plan-design-review`
- full review pipeline → `/autoplan`
- bug/error → `/investigate`
- QA/site behavior → `/qa` 또는 `/qa-only`
- code review/diff → `/review`
- visual polish → `/design-review`
- ship/deploy/PR → `/ship` 또는 `/land-and-deploy`
- save/resume context → `/context-save` / `/context-restore`
