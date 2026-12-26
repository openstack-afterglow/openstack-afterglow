# Tasks

- [x] `GpuModeSettings`·상주 인스턴스 관리를 `can_manage`일 때만 표시 (비매니저에게 현재 방식 문구도 숨김)
- [x] 상주 인스턴스 프로젝트 선택 (`X-Project-Id`, 서버가 멤버십·쓰기 권한 확인)
- [x] 상주 인스턴스 사양 선택: GPU·vCPU·RAM·디스크·이미지·네트워크 (VM wizard의 `FlavorComposer` 재사용, `gpuOnly`)
- [x] 상주 인스턴스 목록·관리(프로젝트·사양·상태·IP·삭제)
- [x] 백엔드 관리자 응답에 `image_id`·`network_id`·`boot_volume_size_gb`
- [x] 타임라인에서 시작하는 등록 모달(빠른 길이·잠금 3단계·지금 끝내기)
- [x] 모달 안 접속 정보(단계 배지·아이디·IP·SSH 명령 복사)
- [x] 사용자별 SSH 키 저장소 (사용자 선택 `registry`): migration 114, `GET/POST/DELETE /gpu-reservations/keys`, 예약의 `key_id`, 키 관리 창
- [x] 예약 메모(`note`, migration 115, 최대 120자, 도메인 전체 공개)
- [x] 상주 예약 `booked_by`(예약자 Linux 계정 이름) 도메인 전체 공개; 키·IP·명령·revision은 본인만
- [x] 렌더링 확인(Chromium 1620×1300·390×844)으로 툴바·시간축·막대·저장 라벨 수정
- [x] 문서·ARCHITECTURE·CHANGELOG·테스트·`test:gate`

## 구현하지 않은 것

- 서버가 만든 비밀번호, 예약 뒤 보관·연장, 계정 삭제, API 키: VM 안 에이전트와 메타데이터 설계 변경이 필요하다.
- 등록한 키 전체를 한 계정에 싣기: 기존 상주 VM의 에이전트는 `afterglow_access_key_*`를 이어 붙인 한 줄만 받는다.
- 기준 사이트의 HTML·CSS 화면: 로그인 뒤에만 내려와 확인하지 못했다. 구조와 동작은 공개된 `app.js`에서 가져왔고 시각 요소는 Afterglow 디자인 시스템을 따른다.
