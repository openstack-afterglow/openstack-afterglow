# 예약 취소와 SSH 키 추가

## 취소

`POST /api/v1/gpu-reservations/{id}/cancel` (프로젝트 쓰기 권한, 본인 예약만)

| 취소한 때 | 결과 |
| --- | --- |
| 시작 전 | `cancelled`. 목록·일정표·`mine`·`GET /{id}`(404)에서 본인을 포함해 누구에게도 보이지 않는다. 행과 원래 시간은 데이터베이스에 남는다. 열려 있던 이른 접속은 바로 닫는다. |
| 시작 후 | `POST /{id}/finish`와 같다. `ends_at`이 지금으로 바뀌고, 도메인 정책의 예약 후 접속 창과 게스트 정리도 같다. 상태만 `completed` 대신 `cancelled`다. |

- 취소 시각은 `instance_request["_cancelled_at"]`에 남는다. 이 값이 없는 이전 행은 활동 기록 `gpu.reservation_cancel`의 시각을, 그것도 없으면 행의 `updated_at`을 쓴다. `updated_at`은 정리 작업이 뒤로 미뤘을 수 있으므로 실제 취소보다 늦을 수 있다. 이전 행의 `ends_at`은 고치지 않고 표시할 때만 줄인다.
- 다른 사용자에게는 `reserved`·`closed`·`cancelled`·`failed`만 보인다. 달력은 `closed`와 `cancelled`를 그린다.
- 비상주 예약은 인스턴스를 만드는 중(`checking`·`preempting`·`provisioning`)이거나, 시작 전에 인스턴스가 이미 만들어졌으면 취소를 거부한다(409).

## SSH 키 추가

`POST /api/v1/gpu-reservations/{id}/keys` (프로젝트 쓰기 권한, 본인 예약만, 분당 10회)

본문은 `ssh_public_key`, `key_id`, `key_name`, `github_username` 중 정확히 하나다. 응답은 예약이며 `ssh_access.keys`에 키 종류와 지문이, `ssh_access.update`에 설치 상태가 있다. 공개 키 원문은 돌려주지 않는다.

| `update.state` | 뜻 |
| --- | --- |
| `scheduled` | 아직 접속이 열리지 않았다. 열릴 때 함께 설치한다. |
| `pending` | 서버가 아직 확인하지 않았다. `error_code`가 있으면 마지막 시도가 실패한 이유이며, 예약이 끝날 때까지 다시 시도한다. |
| `applied` | 서버의 키 파일에 있다. |

- 연장을 적용하는 작업(`gpu-reservation-extensions`, 5초 간격, 실패하면 15초)이 관리 계정으로 설치한다. 열린 세션과 실행 중인 프로그램은 끊지 않는다. 키는 예약의 만료 시각을 그대로 쓰고 예약 정리 때 함께 사라진다.
- 같은 키를 다시 보내면 아무것도 바뀌지 않는다. 예약 하나의 키는 40개까지다(`gpu_booking_key_limit`).
- 거부: `gpu_booking_keys_ended`(끝난 예약), `gpu_booking_keys_resident_only`(비상주 예약: 그 인스턴스에는 관리 계정이 없다), `gpu_reservation_key_invalid`(422).
- 활동 기록 `gpu.reservation_add_key`에 출처와 지문을 남긴다.
