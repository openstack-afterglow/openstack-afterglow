# 관리자 승인 OIDC(GitLab) 가입

## 배경

- GitLab 관리자가 승인하지 않은 사람이 ID token의 `email_verified`만으로 들어올 수 있었다. GitLab ID token/userinfo에는 계정 상태가 없고, 이메일 확인이 꺼져 있으면 증명 없이 verified로 보고한다.
- 운영 Keystone mapping은 ephemeral 규칙을 이미 federate된 소수 이메일로 좁혔고 group 규칙도 이메일 allow-list로 제한했다. 따라서 "확인 버튼 뒤 Keystone이 ephemeral 규칙으로 계정을 만든다"는 직전 커밋(8f47eef4d)의 전제는 틀렸다.

## 목표

1. GitLab 계정 상태(`/api/v4/user`: active·confirmed·같은 sub/이메일)를 로그인과 가입 모두에서 fail-closed로 확인한다(`account_status = "gitlab"`, `read_user` scope 필수).
2. 일치하는 enabled Accounts 계정이 없으면 Keystone 교환 없이 가입 ticket만 준다. 비활성·충돌·모호는 거부한다.
3. 가입 폼: 이메일은 provider 값으로 고정, Afterglow가 mailbox 코드를 직접 확인, 12~1024자 비밀번호. 제출은 로그인이 아니라 관리자 검토 요청이다.
4. 비밀번호는 SQL/Redis/로그에 두지 않는다. 제출 시 역할·프로젝트 없는 `enabled=false` Keystone 사용자를 만들고 marker로 정산한다.
5. 관리자 승인: 재검증 → Personal 프로젝트·쿼터 → OIDC 연결 → enable → consumed → 안내 메일. 거절은 이 신청의 미활성 계정만 삭제한다. OIDC 가입은 `approval_mode`와 무관하게 항상 승인이 필요하다.
6. Pinned mapping과의 연결: 승인 계정의 exact local 규칙을 운영자 문서 앞에 추가하고 SQL에 기록한다. 검증은 "pinned 운영자 문서 + 기록된 규칙 그대로"이며 Kolla 재등록으로 사라지면 lease 아래에서 복원한다.
7. 가입 정책에 허용 이메일 목록(주소/`@domain`)을 추가하고 모든 단계에서 서버가 강제한다.
8. 기존 사용자 로그인과 native mapping 없는 provider는 변하지 않는다.

## 설계 결정

- **연결 방식:** 제안된 "SQL 기록 규칙 + pinned 문서" 설계를 채택했다. 규칙을 Keystone 사용자 속성으로만 증명하는 대안은 검증마다 규칙 수만큼 Keystone 조회가 필요하고, SQL 없이 구조만 검사하는 대안은 기록에 없는 규칙을 구분하지 못한다. 구조 검사(`split_mapping`)는 SQL에 접근할 수 없는 동기 readback 소비자(Personal 조회 등)에 쓰고, 인증을 결정하는 로그인·가입·승인 경로는 SQL 기록과의 정확한 일치(`reconcile`)를 요구한다.
- **규칙 위치:** Keystone은 첫 번째로 일치한 user 규칙을 쓰므로 관리 규칙을 운영자 문서 앞에 둔다. 운영자 문서가 관리 규칙과 같은 형태의 규칙으로 시작할 수 있으므로 digest가 맞는 분할점을 뒤에서부터 찾는다.
- **이메일 철자:** Keystone은 claim 원문을, Afterglow는 정규화 값을 비교하므로 규칙에 둘 다 넣는다. 운영자 문서의 `OIDC-email_verified` fence가 하나로 일관되면 그대로 복제한다.
- **요청 상태:** 승인된 OIDC 가입은 SQL에서 `consumed`로 닫아 다른 경로의 재사용을 막고, 관리자 DTO에는 `approved`로 표시한다.
- **Native mapping이 없는 OIDC provider:** 기존 account-entry 확인 흐름과 `approval_mode` 계약(tenant SQL provider·organization admission 포함, 기존 테스트 28건)을 그대로 둔다. 새 가입 폼과 "항상 승인"은 native provider에만 적용했다. 이 provider들까지 항상 승인으로 바꾸려면 `require_signup_approval`에서 oidc source의 auto 분기를 막으면 되지만 기존 사용자 흐름을 바꾸므로 별도 결정으로 남긴다. `account_status`와 허용 이메일 목록은 두 경로 모두에 적용된다.

## 실패 양상

- Keystone 사용자 생성 응답 유실 → 요청은 `creating`, 다음 callback/제출/검토가 marker로 채택하거나 다시 생성한다(사용자 이름 유일성으로 중복 불가).
- 승인 중 실패 → `approving`, 승인 재실행으로 수렴. 이 상태의 거절은 409.
- 규칙 SQL 기록 뒤 mapping 쓰기 실패 → 다음 reconcile이 복원. Mapping에 기록 없는 규칙 → 모든 native 로그인 503(채택하지 않음).
- 승인 계정 삭제 → 다음 callback이 규칙을 Keystone→SQL 순서로 회수하고 재신청을 허용한다.
- Migration 122 없이 backend 시작 → native 로그인 503.

## 범위 밖

- 운영 배포, 운영 Keystone/GitLab 변경, 운영 mapping 원본 수정.
- 거절된 신청의 재신청 UI(관리자 조치 필요), 승인 도중 실패한 신청의 자동 롤백.
