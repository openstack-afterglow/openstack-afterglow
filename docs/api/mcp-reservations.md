# MCP 고성능 컴퓨팅 예약

동일한 Streamable HTTP MCP 엔드포인트(기본 `/api/v1/mcp`)를 사용합니다. 프로토콜 버전과 **도구 카탈로그 버전**은 별개입니다. `initialize` 결과의 `instructions` 또는 모든 연결에 있던 `afterglow_capabilities_get`에서 현재/최신 버전과 새 기능을 확인합니다. 해당 도구의 `latest_tools`는 현재 연결의 조회/쓰기 수준과 서버 설정을 반영한 최신 카탈로그 이름 목록이며 프로젝트별 권한을 부여하지 않습니다.

- **버전 1**: 기존 `tools/list` 목록 및 권한 유지. 새 이름으로 호출하면 재연결이 필요하다는 오류를 반환합니다.
- **버전 2**: OAuth 클라이언트에서 연결을 끊고 다시 연결해 동의하거나, 계정 → 외부 AI 접근에서 새 개인 MCP 키를 만들어 클라이언트 설정을 교체합니다. OAuth 토큰 자동 갱신은 버전을 바꾸지 않으며 기존 키/승인은 자동 폐기되지 않습니다. 계정의 `GET /api/v1/auth/mcp-tokens` 및 `GET /api/v1/auth/mcp-oauth/grants`는 연결별 `catalogue_version`, `latest_catalogue_version`을 반환합니다. Lumen에 내장된 기본 "Lumen cloud tools" 위임은 버전 1로 만들어지므로 예약 도구가 보이지 않습니다. Lumen에서 예약 도구를 쓰려면 버전 2 개인 키 연결을 선택합니다.- **버전 4**: 버전 3(프로젝트 서비스 도구)에 `afterglow_reservation_key_add`를 더합니다. 버전 2·3 연결에는 보이지 않으며, 같은 방법으로 다시 연결합니다.
- **버전 4**: 버전 3(프로젝트 서비스 도구)에 `afterglow_reservation_key_add`를 더합니다. 버전 2·3 연결에는 보이지 않으며, 같은 방법으로 다시 연결합니다.
- **버전 5**: `afterglow_reservation_finish`를 추가합니다. 버전 1~4 연결의 도구 목록은 바뀌지 않으며, 버전 2와 같은 방법으로 다시 동의하거나 새 키를 만들어야 보입니다.

| 이름 | 인자 (`project_id`는 선택) | 동작 |
| --- | --- | --- |
| `afterglow_reservation_availability_list` | `starts_at`, `ends_at` | 최대 7일 범위의 모드, 자원, 온디맨드 용량과 보수적으로 계산한 전체 자원 빈 슬롯. 실제 승인, 부분 GPU 사용 가능성 또는 게스트 준비를 보장하지 않음 |
| `afterglow_reservation_mine_list` | 없음 | 승인된 대상 프로젝트에서 내가 예약한 현재·예정 건 |
| `afterglow_reservation_connection_get` | `reservation_id` | 내 예약 상태와 만료 전 활성 예약의 SSH 계정·주소·명령 및 VPN 필요 여부 |
| `afterglow_reservation_create` | `booking`, `idempotency_key` | 웹과 같은 상주/온디맨드 요청 모양의 `booking` 사용. `booking.reservation_id` UUID는 필수이며 재시도 시 유지 |
| `afterglow_reservation_extend` | `reservation_id`, `extension: {ends_at}`, `idempotency_key` | 내 활성 예약을 지정 시각까지 연장. 접속 권한 반영은 비동기이며 다시 조회할 수 있음 |
| `afterglow_reservation_cancel` | `reservation_id`, `idempotency_key` | 내 예약 취소. 시작한 예약은 ‘지금 끝내기’처럼 그 시각에 끝남 |
| `afterglow_reservation_key_add` (버전 4) | `reservation_id`, `key: {ssh_public_key \| key_id \| key_name \| github_username}` 중 하나, `idempotency_key` | 내 상주 예약(예정·활성)에 SSH 공개 키 추가. 결과의 `state`는 `scheduled`(접속이 열릴 때 설치)·`pending`(서버 확인 전, `error_code`에 마지막 실패 이유)·`applied` |
| `afterglow_reservation_finish` (버전 5) | `reservation_id`, `idempotency_key` | 실행 중인 내 예약을 지금 끝내기(웹 ‘지금 끝내기’, `POST /gpu-reservations/{id}/finish`와 같은 서비스). 남은 시간은 반납하며 되돌릴 수 없음 |

타임스탬프는 오프셋을 포함해야 합니다. 예약 시작·종료·연장 시각은 15분 경계(분 00·15·30·45)여야 하고 길이는 15분~48시간이며, 어기면 `gpu_reservation_time_step_invalid`로 거부합니다. 앞 예약의 종료 시각에 바로 시작할 수 있습니다. 조회는 `mcp:read`와 대상 프로젝트의 읽기 동의, 변경은 `mcp:write`와 대상 프로젝트의 생성/수정 동의 및 현재 쓰기 역할이 필요합니다. 변경 도구는 `confirmation`을 생략해 미리보기만 호출한 뒤, 사람이 승인하면 같은 인자와 `idempotency_key`에 반환된 `confirmation`을 추가하여 호출합니다. 미리보기가 바뀌면 다시 확인합니다. 실제 생성·연장·취소의 권한, 할당량, 시간 및 잠금은 웹과 같은 예약 서비스가 최종 검사합니다. 응답에는 개인 키, 비밀번호, 다른 사용자 예약 정보가 포함되지 않습니다.

## 지금 끝내기

`afterglow_reservation_mine_list`의 `reservation_id`와 `status`로 대상을 고릅니다. 시작 시각이 지난 `active`·`starting` 예약과, 시작 시각이 지났지만 아직 접속을 기다리는 상주 예약을 끝낼 수 있습니다. 관리자도 자기 예약만 끝낼 수 있고 프로젝트 쓰기 역할(member 이상)이 필요합니다. 미리보기가 돌려주는 거부 코드:

- `gpu_reservation_not_found`: 없거나 내 예약이 아님(어느 쪽인지 구분하지 않음)
- `gpu_reservation_already_ended`: 이미 완료·취소·실패
- `gpu_reservation_not_started`: 시작 전(`afterglow_reservation_cancel` 사용)
- `gpu_reservation_not_active`: 실행 중이 아님
