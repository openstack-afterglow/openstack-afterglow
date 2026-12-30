# `project_member` · `project_reader` 폐지 절차 (#210)

옛 할당을 `member`·`reader`로 옮기고 옛 implied rule과 역할을 지웁니다. 배포 자체는 옛 할당·역할을 지우지 않습니다. 아래 명령은 승인된 작업 창에 운영자가 실행합니다.

## 적용 전 확인

1. 영향받는 MCP 사용자에게 새 연결 승인 방법과 작업 시간을 안내합니다. 권한이 유지되어도 옛 역할 ID를 포함한 연결의 재인증은 실패합니다. 활성 작업에 쓰이는 trust, 미완료 enrollment 또는 실효 권한 차이가 발견되면 적용하지 않습니다.
2. Lumen·Drover·Waygate·Palimpsest와 OpenStack 서비스의 활성 정책·설정·federation mapping이 옛 역할명을 요구하지 않는지 재확인합니다. Backend·worker·frontend에 새 릴리스를 모두 배포하고 구형 프로세스가 남지 않았는지 확인합니다. 작업 창에는 동시 역할 편집·가입·위임 발급을 중지합니다.
3. 배포 전 복구 지점을 마련하고, 적용 직전 정지된 쓰기 구간에 같은 시점의 **Keystone DB와 Afterglow DB**를 백업합니다. Galera의 승인된 일관성 백업을 사용하고 복원 테스트, UTC 시각·복구 지점, 스키마/trigger, 암호화 복구에 필요한 Keystone Fernet·credential 키와 Afterglow 키/설정 보존을 확인합니다. DB 백업은 비밀 자료로 암호화·접근 통제합니다. Snapshot JSON은 DB 백업을 대체하지 않습니다. 정상 rollback에 DB 전체를 덮어쓰지 않습니다.

## 명령

배포된 backend 이미지와 운영 설정으로 실행하는 승인된 단일 운영 컨테이너에서, appuser가 쓸 수 있는 전용 영속 작업 디렉터리를 `/role-retirement`에 마운트합니다(디렉터리 모드 0700). 파일은 외부에 게시하지 않습니다. `--without-database`를 운영에서 사용하지 않습니다.

```bash
cd /app
umask 077
SNAPSHOT=/role-retirement/roles-before.json
python scripts/retire_project_roles.py                              # 검토만, 파일도 쓰지 않음
python scripts/retire_project_roles.py --snapshot "$SNAPSHOT"      # 신규 0600 JSON; 기존 파일이 있으면 중지
```

Snapshot 원본을 안전한 별도 위치에 복사하고, `snapshot.delegations`의 **검토·수용한 ID만** 한 줄씩 `/role-retirement/accepted-ids`에 기록합니다. `NEVER ACCEPTED`는 우회하지 않습니다. 적용은 마지막 역할 삭제 직전에 옛 역할 ID를 참조하는 승인된 application credential(만료분 포함)만 명시적으로 삭제하고 목록을 다시 검사합니다. 직접 회수 예방 목록에만 있는 표준 자격 증명은 이 정리에서 삭제하지 않습니다. 건수나 ID가 사전 안내와 다르면 중지하고 다시 검토합니다. 아래는 Bash에서 승인 목록이 비었을 때도 동작합니다.

```bash
mapfile -t ACCEPTED < /role-retirement/accepted-ids
ARGS=()
if ((${#ACCEPTED[@]})); then ARGS=(--accept "${ACCEPTED[@]}"); fi
python scripts/retire_project_roles.py --snapshot "$SNAPSHOT" --apply "${ARGS[@]}"
python scripts/retire_project_roles.py                              # 옛 역할 없음 확인
```

추가한 rule·할당은 snapshot에 기록됩니다. 중단 뒤 원인을 확인한 다음 **같은 snapshot과 같은 승인 목록**으로 재실행합니다. `0`은 정상 종료, `1`은 서비스 실패, `3`은 수동 확인이 필요한 거부입니다. 적용 뒤 로그인, 멤버 편집, 도메인 매니저 접근, 표준 역할 기반 서비스 접근, MCP 재승인을 확인합니다.

## Keystone 버전별 영향과 운영 읽기 전용 점검

- 운영과 동일한 Keystone **29.1.1.dev3** 이미지의 격리 환경에서 v3 직접 사용자/그룹 프로젝트 할당 회수만으로는 자격 증명이 삭제되거나 인증이 실패하지 않았습니다. 정리 없이 옛 역할을 삭제하면 그 **역할 ID를 담은** 자격 증명의 API 조회·재인증이 실패하지만 DB 행은 남습니다. 남은 행은 그 사용자의 자격 증명 목록까지 깨뜨릴 수 있어 스크립트가 역할 삭제 전에 승인된 참조를 정리합니다. 같은 사용자·프로젝트에서 표준 역할만 담은 자격 증명은 유지됩니다. 다른 Keystone 구현은 직접 회수 때 자격 증명을 일괄 삭제할 수 있으므로 스크립트는 그 후보도 별도 표시하고 수용을 요구합니다.
- 2026-12-30 UTC, 1.58.42 운영 dry-run: `project_member` 9건, `project_reader` 16건(합계 25건); 신규 implied rule 1건(`project_admin → member`), 옛 rule 4건 제거; DB 필드 2건. 옛 역할을 담은 MCP application credential **30개 / 사용자 4명 / 프로젝트 9개**. 만료된 역할 참조, 직접 회수에만 해당하는 자격 증명, 영향받는 trust, 미완료 enrollment, 예상 실효 권한 차이는 각각 0건이었습니다. 적용 직전에 다시 집계합니다.
- node11–13의 네 연동 서비스 활성 이미지·설정, OpenStack의 `/etc/kolla` 정책/설정, 배포 호스트의 활성 override 및 Keystone의 활성 federation mapping 1개에서 옛 이름을 필요로 하는 정책은 발견하지 못했습니다. 배포 호스트의 과거 보고서·플러그인 사본의 참조는 활성 설정과 구별합니다.

## 되돌리기

```bash
cd /app
SNAPSHOT=/role-retirement/roles-before.json
python scripts/retire_project_roles.py --snapshot "$SNAPSHOT" --rollback
python scripts/retire_project_roles.py --snapshot "$SNAPSHOT" --rollback --apply
```

새 릴리스 컨테이너에서 실행한 뒤에만 이전 이미지로 되돌립니다. 마이그레이션 전이라도 새 코드가 manager projection에 `member`를 썼다면 구형 이미지가 해당 도메인 로그인을 거부할 수 있으므로 배포 시점부터 snapshot을 보존합니다. 재생성된 역할에는 **새 ID**가 발급되어 예전 ID를 담은 MCP 연결은 복구되지 않습니다. 정상 rollback은 기존 권한을 되살리는 작업이지 자격 증명이나 trust 복원 작업이 아닙니다. 중간에 별도로 취소된 접근은 복원하지 않습니다. 새 자격 증명이 생긴 사용자·프로젝트에서는 rollback이 새 직접 할당을 보수적으로 남기므로 출력을 검토합니다. 그 할당까지 제거할 필요가 있을 때만 별도로 영향 검토·안내 후 해당 ID를 rollback 명령의 `--accept`에 지정합니다.
