# Nova 인스턴스 생성 실패 원인 표시 개선

## 배경

2026-12-06 14:09 UTC에 `cpu.10c_32g` + `ubuntu:24.04-nvidia-v3-2026-09-26` 생성이 `인스턴스 생성 실패: Server:1550785a-… transitioned to failure state ERROR`로 끝났다. 이 문장은 SDK `wait_for_server`의 예외 문구일 뿐 원인이 아니다.

실제 원인은 Nova 이벤트와 `dms-compute9`의 nova-compute 로그로 확인했다. Neutron API가 약 3분 동안 HAProxy 502를 반환했다. 포트 생성(23:10:35 KST)과 포트 삭제(23:11:37 KST)가 각각 60초 뒤에 `502 Bad Gateway`로 실패했고, 정리 실패 이후 23:11:38경 인스턴스가 ERROR가 됐다. Nova는 이 경로에서 `fault`를 남기지 않았고 인스턴스 액션 이벤트의 `message`와 `traceback`도 null이었다.

현재 `create_instance`와 `create_instance_async`의 실패 처리(서로 복제된 두 블록)는 ERROR가 보이는 즉시 `get_server`를 한 번만 호출한다. Nova는 ERROR 상태를 먼저 저장하고 fault를 나중에 기록하므로 이 한 번의 조회는 fault를 놓칠 수 있다. fault가 있어도 Neutron/HAProxy 장애의 본문은 `<html><body><h1>502 Bad Gateway</h1>…` 원문 그대로 관리자 화면과 활동 로그에 들어간다. fault가 없을 때는 관리자가 SDK 문구만 본다.

## 변경

- `backend/app/services/nova_failure.py`(신규): `resolve_create_failure_detail`이 ERROR 서버를 최대 3회(대기 0.5초, 1.0초) 다시 읽어 fault를 찾는다. HTML 태그를 제거하고 공백을 접어 300자로 제한한 평문 한 줄을 반환한다. 서버를 읽을 수 없으면 기존 문구를 그대로 둔다. fault가 끝내 없으면 기존 문구에 "Nova가 실패 원인(fault)을 기록하지 않았습니다"와 서버 ID, 확인할 위치를 덧붙인다.
- `backend/app/api/compute/instances.py`: 복제된 두 fault 조회 블록을 `_creation_failure_detail` 호출 하나로 바꾼다.
- 비관리자에게 보이는 문구("인스턴스 생성에 실패했습니다. 관리자에게 문의하세요.")와 Windows 비밀번호 오류 마스킹은 바꾸지 않는다. 새 문구는 기존에 `error_detail`이 노출되던 곳(시스템 관리자 응답, `instance.create` 활동 로그 `error_message`)에만 들어간다.

## 범위 밖

- 이 실패의 근본 원인(Neutron API/HAProxy 502)은 Afterglow 코드가 고칠 수 없다. 일시적 인프라 5xx에 대한 자동 재시도는 중복 생성·쿼터 위험이 있어 포함하지 않는다.
- 비관리자에게 Nova fault를 노출하지 않는다.
- 프론트엔드 변경은 없다. 백엔드가 같은 `error` 필드에 더 읽기 쉬운 문자열을 담는다.
