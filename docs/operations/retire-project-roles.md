# `project_member` · `project_reader` 폐지 절차 (#210)

`backend/scripts/retire_project_roles.py`는 옛 역할 할당을 `member`·`reader`로 옮기고, 옛 implied rule과 역할을 지웁니다. 코드 배포와 별개이며 운영자가 명시적으로 실행합니다.

## 순서

1. 이 코드를 포함한 릴리스를 backend·worker·frontend 모두에 배포합니다. 마이그레이션 전에도 옛 할당은 `member`·`reader`로 동작합니다. 구형 프로세스가 하나라도 남은 상태에서는 적용하지 않습니다.
2. Lumen·Drover·Waygate·Palimpsest와 다른 서비스 정책이 옛 역할 **이름**을 직접 검사하지 않는지 확인합니다.
3. backend 컨테이너에서 dry-run을 실행합니다. 건수, 영향받는 ID, 막는 조건을 확인합니다.

   ```bash
   python scripts/retire_project_roles.py --snapshot /안전한/경로/roles.json
   ```

4. 영향받는 사용자에게 알립니다(아래 위험). snapshot 파일(0600, ID만 포함하며 비밀 없음)은 컨테이너 밖 영속 위치에 보관하고, DB와 Keystone DB 백업을 별도로 만듭니다.
5. 적용합니다. 멈춰야 하는 access entry·trust는 소유자 안내 후 ID를 `--accept`로 지정합니다. 중단되면 같은 명령을 다시 실행합니다.

   ```bash
   python scripts/retire_project_roles.py --snapshot /안전한/경로/roles.json --apply --accept ID ...
   ```

6. 로그인, 멤버 편집, 도메인 매니저 접근, MCP 재승인을 확인합니다.

종료 코드: `0` 완료 또는 할 일 없음, `1` 서비스 실패(다시 실행), `3` 거부(사유 출력, 사람이 판단).

## 적용 단계

snapshot → 새 implied rule(`project_admin → member`) → 옛 할당 옆에 새 할당 → 위임·초대 기록 확인 → 옛 할당 회수 → 옛 rule·역할 삭제. 각 단계 뒤에 모든 사용자의 유효 권한이 시작 시점과 같은지 확인합니다.

## 위험

- Keystone은 사용자의 프로젝트 역할을 하나라도 회수하면 그 사용자의 해당 프로젝트 application credential을 **모두 삭제**합니다. 옛 역할을 이름으로 담은 것도 끝납니다. MCP 연결은 소유자가 다시 승인해야 합니다. 삭제된 secret은 rollback으로 복구되지 않습니다.
- 실행 중 서버·빌려 준 볼륨의 trust가 옛 역할을 담고 있으면 `--accept`로도 진행하지 않습니다. 끝난 뒤 실행합니다.
- 진행 중인 가입(enrollment)이 있으면 거부합니다.
- 옛 역할에 걸린 custom 권한처럼 유효 권한이 달라지는 그래프는 첫 쓰기 전에 거부합니다.

## 되돌리기

```bash
python scripts/retire_project_roles.py --snapshot FILE --rollback            # 미리보기
python scripts/retire_project_roles.py --snapshot FILE --rollback --apply
```

역할을 다시 만들면 **ID가 새로 발급**됩니다. 그 사이 운영자가 회수한 접근은 되살리지 않습니다.

이전 릴리스 이미지로 되돌릴 때는 **먼저** 이 rollback을 적용합니다(마이그레이션을 하지 않았어도, 이 릴리스가 manager projection에 `member`를 썼다면 이전 코드는 그 도메인 로그인을 거부합니다). 마이그레이션 전이라면 snapshot이 필요하므로 배포 직후 3번의 dry-run으로 만들어 두고, rollback은 새 릴리스 컨테이너에서 실행합니다.
