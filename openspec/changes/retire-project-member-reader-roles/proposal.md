## Why
`project_member`·`project_reader`는 `member`·`reader`와 같은 권한을 두 이름으로 유지한다(#210).

## What Changes
- 코드·프리셋·문구는 `member`·`reader`만 만든다. 계층은 `project_owner → project_admin → member → reader`.
- 마이그레이션 전 설치의 옛 할당은 후속 역할로 읽는다.
- 별도 명령(dry-run 기본, snapshot, rollback)만 Keystone·DB를 이전한다.

## Impact
적용 시 Keystone이 application credential(MCP 연결)을 삭제한다. 절차: `docs/operations/retire-project-roles.md`.
