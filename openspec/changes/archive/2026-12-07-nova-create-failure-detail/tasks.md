# 작업 체크리스트

## 구현

- [x] `backend/app/services/nova_failure.py`: fault 재조회(3회), HTML 제거·길이 제한, fault 부재 시 명시 문구
- [x] `backend/app/api/compute/instances.py`: 두 실패 처리 블록을 `_creation_failure_detail`로 통일
- [x] `backend/tests/test_nova_failure.py`: HAProxy 502 본문, 늦게 기록된 fault, fault 부재, 서버 조회 실패, 서버 미생성, 속성형 fault와 길이 제한, 빈 fault
- [x] `ARCHITECTURE.md`, `docs/api/instances.md`, `CHANGELOG.md`: 실패 문구 계약 기록

## 검증 (실행한 것)

- [x] `uv run pytest tests/test_nova_failure.py` — 10 passed
- [x] create 경로 기존 테스트 12개 파일과 새 병렬화 테스트 — 652 passed
- [x] 격리 worktree(`task/vm-create-latency`, dev `f4c9cec4` 기준)에서 `python3 scripts/check_architecture.py --stamp` 후 `PATH=<python3.13>:$PATH npm run test:gate` — exit 0 (백엔드 15813 passed, 프런트 637 files / 8851 passed, `lint:backend` 통과)
- 게이트는 셸 기본 `python3`가 3.9라 `tomllib`이 없어 처음에는 루트 스크립트 테스트가 실패했다. Python 3.13을 PATH 앞에 두고 통과시켰다
- 부하 중 불안정 테스트 2건을 확인했다: `tests/test_redis_failover_retry.py::test_persistent_read_failure_has_only_two_retries[sentinel-disconnect]`는 단독 5회 통과, `ChatPanel.test.ts`는 단독 통과. 이 change와 무관하다

## 아카이브

- [x] `openspec archive nova-create-failure-detail --skip-specs --yes`
