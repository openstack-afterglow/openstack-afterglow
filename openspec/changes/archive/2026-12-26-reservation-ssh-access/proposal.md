# 예약이 끝나면 상주 GPU 인스턴스 접속을 완전히 종료

## Why

예약 계정의 키를 홈의 `authorized_keys`에 두고 회수할 때 그 파일만 비웠다. 사용자가 `authorized_keys2`에 추가한 키는 예약이 끝나도 작동했고, 열린 SSH 세션과 프로세스, cron 작업도 남았다.

## What changes

- 예약 계정은 홈 밖의 root 소유 키 파일만 사용한다. 다른 인증 방법은 계정별 `Match User` 블록에서 모두 끈다.
- 예약이 끝나면 새 로그인을 막고, 기록된 UID의 프로세스·사용자 유닛·linger·cron·at 작업을 끝낸다. 파일은 유지한다.
- 예약 종료로 볼륨을 반환할 때는 프로세스 종료를 기다린 뒤 일반 umount를 한다. 사용 중인 볼륨은 강제로 해제하지 않는다.
- `sshd -t`와 `sshd -T`로 확인한 설정만 적용하고 실패하면 되돌린다.
- 상주 점검이 이전 릴리스의 계정을 옮긴다. 진행 중인 예약은 끊지 않고, 예약이 없는 계정은 닫는다.

## Limits

- `/etc/ssh/sshd_config`가 `Match`보다 먼저 `sshd_config.d/*.conf`를 포함해야 한다. 그렇지 않으면 `gpu_resident_ssh_config_unsupported`로 거부한다.
- root 권한 취약점, 매니저가 따로 준 권한(sudo, `docker` 그룹), 다른 계정으로 실행된 프로그램, 커널에서 멈춘 프로세스는 막거나 끝낼 수 없다.
