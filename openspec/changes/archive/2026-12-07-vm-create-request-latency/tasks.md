# 작업 체크리스트

## 구현

- [x] `frontend/src/lib/stores/vmCreateStore.svelte.ts`: 20초 snapshot 신선도, 검토 단계 진입 시 정상 상태 snapshot 사전 갱신, 제출의 진행 중 읽기 합류, 갱신 오류 시 기존 동작 유지
- [x] `backend/app/api/compute/instances.py` `create_instance_async`: GitHub·이름 확인 체인과 `nova.list_flavors` 병렬 실행, 오류 우선순위 보존. 배치 해석은 부작용(기본 네트워크 생성) 때문에 검증 뒤 유지
- [x] `backend/tests/test_create_preflight_concurrency.py`: 두 호출이 동시에 실행됨(barrier), 이름 오류가 flavor 오류보다 먼저, 잘못된 flavor는 배치 해석 전에 거부, 배치 실패는 provider 문구를 숨김
- [x] 프런트 테스트: 신선한 snapshot이면 제출 시 재조회 없음, 검토 진입 사전 갱신에 합류, 사전 갱신이 막으면 flavor 단계로 복귀. "제출 때 재조회" 계약을 검증하던 기존 테스트 22개 케이스는 snapshot을 20초 넘게 노화시킨 뒤 같은 경로를 검증하도록 갱신(`vmCreateStoreLoad`, `vmCreatePassword`, `vmCreateStoreRealClient`, `vmCreateStoreProgress`)
- [x] `ARCHITECTURE.md`, `docs/api/flavors.md`, `CHANGELOG.md`

## 검증 (실행한 것)

- [x] 첫 시도에서 배치 해석까지 병렬화했다가 기존 테스트(`test_instance_usage_routes`, `test_windows_instance_password`)가 "검증 실패 전 자동 네트워크 생성 금지" 계약 위반을 잡아 되돌렸다
- [x] 백엔드 create 경로 652 passed, 프런트 관련 파일 349 passed + 진행 테스트 포함, `npm run check` 0 errors
- [x] 격리 worktree에서 `npm run test:gate` exit 0 (nova-create-failure-detail 체크리스트의 수치와 같은 실행)
- [ ] 운영에서 클릭→요청 시작 시간 재측정: 아직 하지 않았다(로그인된 브라우저 필요). 절감량은 운영 측정이 아니라 코드 경로와 독립 실행 프로파일에 근거한다

## 아카이브

- [x] `openspec archive vm-create-request-latency --skip-specs --yes`
