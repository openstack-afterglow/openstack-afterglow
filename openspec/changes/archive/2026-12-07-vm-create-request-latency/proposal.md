# VM 생성 요청이 시작되기까지의 대기 단축

## 배경

2026-12-06 운영 canary(`cpu.1c_1g`, 클릭 16:52:57 UTC)에서 생성 클릭부터 첫 Cinder 호출까지 12.0초가 걸렸다. SSE 요청이 열리기까지 6.8초, 그 뒤 첫 Cinder POST까지 5.2초다. 이 구간은 VM이 만들어지는 시간(ACTIVE까지 약 35–58초)과 별개로 사용자가 아무 진행도 보지 못하는 대기다.

원인은 코드에서 확인했다.

- 프런트 `vmCreateStore.deploy()`는 `POST` 전에 항상 `GET /api/v1/flavors?capacity=create`(관리자는 `/admin/instances/flavors-for-project`)를 기다린다. 운영 로그의 `/api/v1/flavors` 응답은 p50 4.5초, p90 5.3초다. 기존 주기 갱신은 flavor 단계에서만 돌아서, 검토 단계에서 누르는 시점의 snapshot은 보통 몇 분 묵었다.
- 서버 `create_instance_async`는 SSE 응답을 열기 전에 GitHub·이름 확인, `nova.list_flavors`(290개, 독립 실행 측정 약 1.2초), 배치 해석, 용량 승인을 직렬로 실행한다.
- 서버는 생성 때 `admit_flavor`로 flavor·quota·host capacity를 fresh로 다시 검증하므로, 제출 직전의 프런트 재조회는 사용자에게 일찍 알려 주는 advisory 경로다(`docs/api/flavors.md`).

## 변경

- `vmCreateStore`: 마지막 성공 snapshot이 20초 이내이고 갱신 오류가 없으면 제출 때 재조회를 건너뛴다. 검토 단계에 들어갈 때 정상 상태의 snapshot을 백그라운드로 미리 갱신하고, 단계에 머무는 동안에는 12초마다(`REVIEW_WARM_INTERVAL_MS`) 다시 갱신한다. 15초 자동 갱신은 flavor 단계(`FlavorComposer`·`SelectFlavor`)에만 있고 검토 단계에는 갱신이 없어서, 이 타이머가 없으면 20초 넘게 요약을 읽은 사용자는 클릭 때 4.5초 재조회를 다시 기다린다. 제출은 진행 중인 읽기에 합류한다(재시작하지 않음). 타이머는 단계를 떠나거나 제출·삭제 중이거나 갱신 오류가 있으면 멈추며, 이때 제출은 기존과 같이 재조회하고 새로 막힌 선택은 flavor 단계로 되돌린다.
- `create_instance_async`: GitHub·이름 확인 체인과 `nova.list_flavors`를 `asyncio.gather`로 동시에 실행하고, 실패는 기존 순차 흐름과 같은 순서로 다시 올린다. 배치 해석은 기본 네트워크를 만들 수 있으므로 모든 검증 뒤에 그대로 둔다.
- 서버의 생성 admission, 비밀번호·사용 기간 검증 순서, 오류 우선순위는 바꾸지 않는다.

## 범위 밖

- `GET /api/v1/flavors?capacity=create` 자체의 지연(운영 4.5초)은 줄이지 않았다. 독립 실행 프로파일에서 약 11회의 순차 OpenStack HTTP 호출이 큰 비중이지만, 이 경로의 `flavor_eligibility.py`는 다른 작업이 수정 중이라 건드리지 않았다. 운영 DB·인증 구간의 단계별 값은 로그인된 브라우저의 `Server-Timing`이 필요하며 이번에는 측정하지 못했다.
- 백엔드 사전 처리의 실제 절감량은 운영에서 측정하지 않았다. 병렬화한 두 호출은 직렬 합 대신 긴 쪽만 기다리게 되며, 독립 실행 측정 `nova.list_flavors` 약 1.2초가 상한이다.
- 동기 `POST /api/v1/instances`(UI가 쓰지 않음)와 관리자 대상 프로젝트 생성 `POST /api/v1/admin/instances/async`는 `create_instance_async`와 별개로 복제된 사전 처리를 쓰므로 서버 병렬화를 적용하지 않았다. 프런트의 제출 재조회 생략은 일반·관리자 두 경로에 모두 적용된다.
- 스냅샷 신선도 기준 20초는 검토 단계 갱신 주기 12초에 느린 조회(약 5초)를 더해도 넘지 않고, 서버 저장 관측의 용량 수명(30초)보다 짧다. 운영 값 조정은 별도 변경이다.
