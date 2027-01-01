# 작업 카드가 다루는 변경

화면 오른쪽 아래 카드가 어떤 변경을 따라가고 무엇을 근거로 끝났다고 말하는지 적은 표입니다. `frontend/src/lib/operations/catalog.ts`에서 만들며 `coverageDocument.test.ts`가 어긋남을 막습니다. 다시 만들려면 `frontend/`에서 `npx vitest run src/lib/operations -u`를 실행하세요.

`catalog.test.ts`는 백엔드의 모든 변경 경로와 프런트엔드가 보내는 모든 요청을 이 표와 대조합니다. 둘 중 어디에도 없는 요청이 있으면 실패합니다. 새 경로를 추가했다면 `backend/tests/test_operation_card_routes.py`의 안내대로 목록을 갱신하고 카드를 붙일지 정하세요.

## 카드가 있는 변경

| 리소스 | 작업 | 카드가 끝나는 조건 |
|---|---|---|
| 인스턴스 | 시작·중지·재시작·삭제(여러 개), 삭제, 시작, 중지, 재시작, 보관, 보관 해제, 복구, 크기 변경 확정, 크기 변경 되돌리기, 생성 | 서버 상태와 `task_state`. ACTIVE·SHUTOFF·SHELVED 등 목표 상태, 삭제는 사라짐 |
|  | 크기 변경 | 서버 상태와 플레이버. 새 플레이버가 적용됨, 확정을 기다리면 알림 |
|  | 이동, 대피 | 서버 상태와 마이그레이션 상태. 목적 호스트로 옮겨짐 |
|  | 취소 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
|  | 변경 | 응답을 받으면 이미 끝난 변경 |
| 볼륨 | 연결, 연결 해제, 크기 변경, 생성, 삭제, 복원 | 볼륨 상태·크기·연결. available 또는 in-use, 삭제는 사라짐 |
|  | 변경, 복구 | 응답을 받으면 이미 끝난 변경 |
| 볼륨 스냅샷 | 생성, 삭제 | 스냅샷 상태. available, 삭제는 사라짐 |
| 볼륨 백업 | 생성, 삭제 | 백업 상태. available, 삭제는 사라짐 |
| 볼륨 이전 | 생성, 수락, 취소 | 응답을 받으면 이미 끝난 변경 |
| 자동 백업 | 켜기, 끄기 | 응답을 받으면 이미 끝난 변경 |
| 네트워크 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 서브넷 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 라우터 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 라우터 인터페이스 | 연결, 연결 해제 | 응답을 받으면 이미 끝난 변경 |
| 라우터 게이트웨이 | 연결, 연결 해제 | 응답을 받으면 이미 끝난 변경 |
| 플로팅 IP | 연결, 연결 해제, 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 포트 | 연결, 변경, 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
|  | 연결 해제 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 보안 그룹 | 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 보안 그룹 규칙 | 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 로드 밸런서 | 생성, 삭제 | 로드 밸런서의 프로비저닝 상태. ACTIVE, 삭제는 사라짐 |
| 로드 밸런서 리스너 | 생성, 삭제 | 로드 밸런서의 프로비저닝 상태. ACTIVE, 삭제는 사라짐 |
| 로드 밸런서 풀 | 생성, 삭제, 변경 | 로드 밸런서의 프로비저닝 상태. ACTIVE, 삭제는 사라짐 |
| 로드 밸런서 멤버 | 생성, 삭제 | 로드 밸런서의 프로비저닝 상태. ACTIVE, 삭제는 사라짐 |
| 이미지 | 삭제, 변경, 끄기, 켜기 | 응답을 받으면 이미 끝난 변경 |
| 키 페어 | 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 플레이버 | 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 데이터베이스 인스턴스 | 생성, 복원, 삭제, 재시작 | 데이터베이스 인스턴스 상태. ACTIVE·HEALTHY·RUNNING·RESTART_REQUIRED, 삭제는 사라짐 |
| 데이터베이스 백업 | 삭제, 생성 | 백업 목록의 상태. COMPLETED, 삭제는 사라짐 |
| 데이터베이스 | 생성, 삭제 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 데이터베이스 사용자 | 켜기 | 응답을 받으면 이미 끝난 변경 |
|  | 생성, 삭제 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| k3s 클러스터 | 노드 수 변경 | 클러스터 상태와 노드 수. ACTIVE이고 요청한 수와 같음 |
|  | 켜기, 끄기 | 응답을 받으면 이미 끝난 변경 |
|  | 인증서 갱신 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 노드 그룹 | 생성, 변경, 삭제 | 노드 그룹 VM의 상태. 모두 ACTIVE, 삭제는 사라짐 |
| 노드 네트워크 인터페이스 | 연결 | 응답을 받으면 이미 끝난 변경 |
|  | 연결 해제 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| Kubernetes 리소스 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
|  | 삭제, 재시작, 노드 수 변경 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 클러스터 앱 | 설치, 삭제 | 앱 상태. READY, 삭제는 사라짐 |
| 클러스터 템플릿 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 컨테이너 클러스터 | 생성, 삭제 | 클러스터 상태. `*_COMPLETE`, 삭제는 사라짐 |
| 파일 스토리지 | 연결, 연결 해제 | 응답을 받으면 이미 끝난 변경 |
|  | 인증서 갱신 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
|  | 생성, 삭제 | 파일 스토리지 상태. available, 삭제는 사라짐 |
| 파일 스토리지 접근 규칙 | 생성, 삭제 | 접근 규칙 상태. active, 삭제는 사라짐 |
| 파일 스토리지 스냅샷 | 생성, 삭제, 복원 | 파일 스토리지 스냅샷 상태. available, 삭제는 사라짐 |
| 공유 네트워크 | 생성, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 보안 서비스 | 생성, 삭제, 연결, 연결 해제 | 응답을 받으면 이미 끝난 변경 |
| 버킷 | 생성, 삭제, 복원 | 응답을 받으면 이미 끝난 변경 |
| 객체 | 생성, 옮기기, 삭제, 복원 | 응답을 받으면 이미 끝난 변경 |
| 시크릿 | 생성, 삭제, 변경 | 응답을 받으면 이미 끝난 변경 |
| 시크릿 컨테이너 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| 시크릿 발급 요청 | 생성 | 발급 요청 상태. ACTIVE |
|  | 삭제 | 응답을 받으면 이미 끝난 변경 |
| VPN 게이트웨이 | 생성, 삭제 | 게이트웨이 상태. ACTIVE, 삭제는 사라짐 |
|  | 변경, 복원 | 응답을 받으면 이미 끝난 변경 |
| VPN 클라이언트 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
| VPN 네트워크 | 연결 | 연결한 네트워크의 상태. ACTIVE |
|  | 변경 | 응답을 받으면 이미 끝난 변경 |
|  | 연결 해제 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 이미지 빌드 | 생성, 취소 | 빌드 상태. 서비스가 성공이라고 알림 |
|  | 생성 | 가져오기 상태. 서비스가 성공이라고 알림 |
|  | 생성 | Palimpsest 작업 상태. 서비스가 성공이라고 알림 |
|  | 삭제 | 응답을 받으면 이미 끝난 변경 |
| 레이어 | 삭제, 변경 | 응답을 받으면 이미 끝난 변경 |
| 실행 환경 | 생성, 삭제 | 실행 환경 상태. active, 삭제는 사라짐 |
|  | 생성, 삭제 | 실행 환경 상태. 서비스가 끝났다고 알림 |
|  | 생성, 삭제, 상태에 따라, 중지, 시작 | Palimpsest 인스턴스 상태. 요청한 상태에 도달 |
|  | 변경 | 응답을 받으면 이미 끝난 변경 |
| 이미지 내보내기 | 생성 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 상주 GPU 인스턴스 | 삭제 | 상주 인스턴스. 목록에서 사라짐 |
|  | 크기 변경 | 크기 변경 작업 상태. 서비스가 끝났다고 알림 |
|  | 변경 | 공유 볼륨용 노드 준비 상태 |
|  | 재시작 | 패키지 작업 상태. 서비스가 끝났다고 알림 |
| GPU 인스턴스 볼륨 | 생성, 삭제, 크기 변경, 상태에 따라 | 볼륨 작업 상태. ready, 삭제는 사라짐 |
|  | 연결, 생성, 연결 해제 | 볼륨 대여 상태. 연결되거나 반환됨 |
|  | 생성, 연결, 연결 해제, 삭제 | 공유 볼륨 작업 상태. ready, 삭제는 사라짐 |
| GPU 인스턴스 패키지 | 확인, 설치, 상태에 따라, 취소 | 패키지 작업 상태. 서비스가 끝났다고 알림 |
| 예약 VPN | 생성, 삭제 | 예약 VPN 게이트웨이 상태. 준비됨, 삭제는 사라짐 |
| 프로젝트 | 생성, 변경, 삭제 | 응답을 받으면 이미 끝난 변경 |
|  | 정리 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 컴퓨트 호스트 | 삭제, 상태에 따라, 변경 | 응답을 받으면 이미 끝난 변경 |
|  | 이동 | 조회할 상태가 없어 "요청을 접수함"까지만 표시 |
| 남은 리소스 | 정리 | 응답을 받으면 이미 끝난 변경 |

"사라짐"은 조회가 404로 끝났다는 뜻입니다. 조회에 실패하면 마지막으로 확인한 상태를 남기고 "상태를 확인할 수 없음"을 표시하며, 끝난 것으로 보지 않습니다.

## 자체 진행 흐름을 쓰는 변경

| 변경 | 진행을 알려 주는 곳 |
|---|---|
| 인스턴스 생성(사용자·관리자) | 생성 이벤트 스트림. 마법사를 닫으면 카드가 이어받고, 연결이 끊기면 서버 상태를 조회 |
| k3s 클러스터 생성·삭제 | Drover 이벤트 스트림과 작업 기록(`k3sOperations`) |
| k3s 인증서 갱신 | 갱신 이벤트 스트림. 창을 닫으면 카드가 이어받음 |
| GPU 상주 인스턴스 생성·연결, 외부 서버 추가, 고성능 컴퓨팅 예약 | 예약 서비스의 상태(`gpuOperations`) |
| 이미지·객체 업로드 | 브라우저의 업로드 대기열(`uploadQueue`). 취소 가능 |

## 카드가 없는 변경과 이유

| 경로 | 이유 |
|---|---|
| `^/api/v1/(?:auth\|profile\|account)(?:/\|$)` | own account and session: complete at once, and the page says so |
| `^/api/v1/(?:iam\|admin/(?:users\|groups\|roles\|identity\|domains\|signup-requests\|enrollment-policy\|second-factor-policy\|gpu-quota-requests\|user-\w+\|application-\w+\|self-service-\w+))(?:/\|$)` | people and permissions: complete at once, and the page says so |
| `^/api/v1/(?:admin/)?projects/[^/]+/(?:members\|owner\|display-name\|ownership-transfer\|sync-monitoring-sg)(?:/\|$)` | people and permissions: complete at once, and the page says so |
| `^/api/v1/chat(?:/\|$)` | chat and model work show their progress in the conversation or studio |
| `^/api/v1/(?:announcements\|admin/announcements\|admin/email\|admin/notion\|tutorials\|activity\|site-config\|monitoring)(?:/\|$)` | messages, settings and records: no cloud resource |
| `^/api/v1/admin/(?:resource-policies\|runtime-settings\|quotas\|gpu-quotas\|personal-project-quotas\|compute-policy\|key-manager\|gpu-devices\|flavor-automation\|worker-runtime\|telemetry\|physical-paths\|infrastructure-topology\|network-traffic)(?:/\|$)` | settings, limits and catalogues: complete at once, and the page says so |
| `^/api/v1/admin/flavors/[^/]+/(?:access\|extra-specs\|frontend-visibility\|usage-schedule-requirement)(?:/\|$)` | settings of a flavor: complete at once in an open dialog |
| `^/api/v1/admin/hypervisors/[^/]+/removal-check$` | only checks |
| `^/api/v1/palimpsest/builds/dockerfile/(?:fetch-url\|lint\|plan)$` | only checks or reads |
| `^/api/v1/palimpsest/package` | package keys and names: complete at once, and the page says so |
| `^/api/v1/admin/palimpsest/image-quota/` | limits of the Hub: complete at once, and the page reads them again |
| `^/api/v1/.*/(?:download-token\|shell-ticket\|connection-info\|health/check\|export)$` | only reads or opens something |
| `^/api/v1/k3s/clusters/[^/]+/authorization/retire$` | second half of the key rotation, whose dialog reports it |
| `^/api/v1/instances/(?:cloud-init\|github-users\|usage-)` | saved texts, lookups and usage requests: no cloud resource |
| `^/api/v1/(?:admin/)?instances/[^/]+/(?:usage-schedule\|admin-\w+)(?:/\|$)` | complete at once, and the dialog says so |
| `^/api/v1/admin/usage-extension-requests/` | usage requests: no cloud resource |
| `^/api/v1/gpu-reservations/resident-packages/(?:analysis\|templates/admin(?:/.*)?\|requests(?:/[^/]+/(?:cancel\|reject))?)$` | template publication and package requests: complete at once and shown in the panel |
| `^/api/v1/gpu-reservations/(?:external-servers(?:/(?:check\|host-key\|[^/]+/(?:check\|reboot-setting\|monitoring)))?\|resident-instances)$` | followed by gpuOperations in the same dock, or only a check |
| `^/api/v1/gpu-reservations/server-setups(?:/[^/]+)?$` | makes or withdraws a setup command: complete at once, and the wizard shows the progress of the server |
| `^/api/v1/gpu-reservations/(?:settings\|keys\|github-accounts\|resident-protection\|resident-instances/[^/]+/(?:protection\|vpn\|power\|gpu-device-limit\|resource-limits\|display-name)\|vpn/gateways/[^/]+/profile)(?:/\|$)` | settings and keys: complete at once, and the page says so |
| `^/api/v1/gpu-reservations/resident-instances/[^/]+/disconnect(?:/abandon)?$` | disconnect leaves the server running: followed by the resident disconnect status |
| `^/api/v1/gpu-reservations(?:/(?:resident(?:/[^/]+)?\|(?!resident-\|external-\|vpn)[^/]+(?:/(?:cancel\|finish\|extension\|keys))?))?$` | bookings: followed by gpuOperations, or complete at once |
| `^/api/v1/(?:admin/)?instances/async$` | event stream: reported by the creation wizard to the same tracker |
| `^/api/v1/(?:admin/k3s-\|k3s/)clusters/(?:async\|[^/]+/delete-async)$` | event stream: followed by k3sOperations in the same dock |
| `^/api/v1/k3s/clusters/[^/]+/rotate-certs$` | event stream: reported by its dialog to the same tracker |
| `^/api/v1/admin/(?:account-topology\|organization-bindings)/` | people and permissions: complete at once, and the page says so |
| `^/api/v1/admin/(?:libraries/artifacts/[^/]+/block-source\|palimpsest/artifacts/backfill-digest)$` | maintenance interface without a page |
| `^/api/v1/(?:mcp\|sd\|internal\|k3s/callback\|setup)(?:/\|$)\|/health/report$\|/agent/(?:register\|status)$` | called by machines, never by this interface |
| `^/api/v1/(?:images\|object-storage/[^/]+/(?:upload\|objects))$` | upload: followed by the upload queue in the same dock |
