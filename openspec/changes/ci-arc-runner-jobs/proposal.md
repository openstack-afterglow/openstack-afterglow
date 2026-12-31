## Why

Issue #217: dev/main CI 를 self-hosted ARC 러너(`afterglow-arc`)로 옮긴다. public 저장소의 PR 코드는 자체 러너에서 실행하지 않는다.

## What Changes

- `changes`, `test-frontend`: push/workflow_dispatch 는 ARC, 그 밖은 `ubuntu-latest`.
- `manifest`(PR 제외 잡): ARC. `changes`, `manifest` 에 `setup-node` 추가.
- CI 계약 테스트가 위 expression 하나만 PR 도달 잡에 허용한다.

## Impact

ARC 실측 전이다. 전후 잡 시간(CI 규정 1번)은 병합 뒤 측정한다.
