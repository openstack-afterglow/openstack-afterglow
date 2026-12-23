# 작업 체크리스트

## 구현

- [x] `AuthProvider.account_status`(`gitlab`)와 `read_user` scope 검증, provider revision 반영, K8s 생성기 허용 필드
- [x] `_require_gitlab_account`: SSRF-safe client로 `/api/v4/user`, fail-closed `provider_account_not_active`
- [x] `native_oidc`: `split_mapping`/`reconcile`/`link_account`/`unlink_account`/`require_recorded_owner`
- [x] `native_signup`: ticket, mailbox 코드, 제출(신청 행 + 봉인된 비밀번호, Keystone 쓰기 없음), 승인 시 계정 생성·거절, 대기/거절 안내
- [x] 신청 만료(14일): lazy 정리 + `signup-request-expiry` background role, 승인 시 충돌 재검사, `account_status` 없는 provider의 가입 차단
- [x] `account_spaces.provision_signup_primary`(기존 intent 저널 재사용)
- [x] `enrollment_policy`: `allowed_signup_emails`, oidc 항상 승인, DTO 확장, native 검토 위임
- [x] 공개 이메일 가입의 허용 목록 적용
- [x] API: `/auth/providers/signup/code|verify`, `/auth/providers/signup`, callback cookie 연장
- [x] SQL 122 + manifest checksum + ORM(`NativeMappingRule`, `SignupRequest`/`EnrollmentPolicy` 컬럼, `sealed_credential`·`expires_at`)
- [x] Kolla precheck `--live-mapping-digest`
- [x] Frontend: `ProviderSignupForm`, callback 연결, 관리자 패널(허용 이메일·신청 계정 정보), 9개 locale 번역
- [x] 문서: ARCHITECTURE, deployment, api/auth, api/admin, afterglow.conf.example

## 검증 (실행한 것)

- [x] backend `tests/test_native_signup.py`, `tests/test_native_signup_review.py`, 갱신한 `test_native_oidc.py`·`test_enrollment_policy.py`·`test_kolla_native_mapping_pin.py`
- [x] backend identity/auth/enrollment/migration 관련 pytest, ruff check/format
- [x] frontend vitest(콜백·가입 폼·관리자 패널·API), svelte-check, `i18n:check`, `i18n:scan`

## 리뷰 차단 사항 반영 (2026-12-24)

- [x] H1 교환 전 Keystone 규칙 선택을 재현해 계정 ID 하나를 확정, 교환 후 동일 ID 요구(`native_oidc.resolve_account`)
- [x] H2 OIDC 신규 계정은 `approval_mode=auto`에서도 관리자 승인(`require_signup_approval`)
- [x] H3 결정 선커밋·`activating` 저널·재승인 복구·거절 취소(비활성화+규칙 회수)
- [x] H4 SQL 122 적용·검증을 `bootstrap_schema`/`--verify-only` 필수 단계로
- [x] M: provider revision 결속·첫 provider 로그인 게이트, 미확정 생성 중 거절 보류, stale 규칙 미복원, 코드 원자 소비·공유 예산, Kolla/런타임 형태 검사 일치, 봉인 비밀번호 백업 보존 문서화

## 검증 (하지 않은 것)

- [ ] `npm run test:gate` 전체
- [ ] 실제 MariaDB에 SQL 122 적용(functional 계층)
- [ ] 실제 Keystone의 mapping PATCH·local 규칙 federation, 실제 GitLab `/api/v4/user`, 실제 SMTP
- [ ] 지원 언어별 실제 responsive 화면 확인, 원어민 번역 검수

## 운영 (승인 전 금지)

- [ ] SQL 122 적용 → GitLab application `read_user` → 설정 → backend 교체 순서의 배포
