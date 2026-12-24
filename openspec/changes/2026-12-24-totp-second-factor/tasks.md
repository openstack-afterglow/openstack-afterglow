# 작업 체크리스트

## Slice 1: backend 핵심

- [x] `services/totp.py`: RFC 6238 생성·검증, Keystone 호환 비밀, otpauth URI, 복구 코드
- [x] `models/totp.py`, `123_user_totp_factors.sql`, manifest, `bootstrap_schema`의 `load_`/`_verify_`/`ensure_sql123`
- [x] `services/second_factor.py`: 정책, 시도 예산, 재사용 방지, 복구 코드 사용, 등록 상태
- [x] `[security].totp_enabled` 기본 false, 예시·K8s·Helm 생성 경로
- [x] 테스트: RFC vector, 시계 오차, 재사용, 동시 제출, 예산, Redis·SQL·Keystone 장애, 복구 코드, 정책 표, bootstrap

## Slice 2: 로그인 연결, 등록·초기화 API, Keystone

### 검사를 넣을 함수

새 세션을 만드는 곳은 두 함수뿐이다. 두 곳 모두 세션 발급(`_build_token_response`)보다 앞이어야 한다.

- [x] `backend/app/api/identity/auth.py::_login` — `requirement(account["id"], "password")`. 비밀번호 확인과 `native_signup.require_first_login`·`require_password` 뒤, `_prepare_initial_session` 앞. `must_enrol`은 비밀번호가 증명된 뒤에만 알린다(계정 존재 노출 방지).
- [x] `backend/app/api/identity/auth.py::issue_federated_login` — `requirement(user_id, "federated")`. `_enforce_session_policy`와 두 번째 신원 확인 뒤, `_prepare_initial_session` 앞.

Federated 로그인을 호출하는 경로. Challenge 응답과 브라우저 결속을 여기서 처리한다.

- [x] `backend/app/api/identity/domain_auth.py::_finish_provider_login` — 현재는 모든 예외에서 native token을 폐기하고 state cookie를 지운다. "코드 필요"는 일회용·브라우저 결속 challenge로 바꾸고, 그동안 token은 서버에 봉인해 두거나 폐기 후 다시 교환한다.
- [x] `backend/app/api/identity/domain_auth.py::provider_callback` — `_finish_provider_login` 호출자
- [x] `backend/app/api/identity/domain_auth.py::provider_entry` — `_finish_provider_login` 호출자

이미 있는 세션을 이어 가는 경로. 스위치를 켜기 전의 관리자 세션과 새로 관리자가 된 사용자의 세션이 계속 살아남지 않게 한다. 세션에 두 번째 요소를 통과한 시각을 기록하고 확인한다.

- [ ] `backend/app/api/identity/auth.py::_refresh_token`
- [ ] `backend/app/api/identity/auth.py::_scope_project`
- [ ] `backend/app/api/identity/auth.py::_switch_working_domain`

비밀번호만으로 Keystone에 인증하는 경로. 사용자에게 MFA 규칙이 생기면 코드를 함께 보내지 않는 한 실패한다.

- [x] `backend/app/services/keystone.py::authenticate` — `password`+`totp` 요청을 만드는 단일 지점. 401 receipt(코드 필요)와 비밀번호 오류를 구분한다.
- [x] `backend/app/services/account_identity.py::authenticate_password` — 코드 오류를 비밀번호 잠금 횟수로 세지 않는다.
- [ ] `backend/app/services/domain_auth.py::complete_account_link` — 비밀번호로 증명하는 provider 연결
- [ ] `backend/app/api/identity/profile.py::change_password` — 현재 비밀번호 확인
- [ ] `backend/app/services/account_recovery.py::request_email_change` — 현재 비밀번호 확인

### API와 Keystone

#### Slice 2a (구현됨): 등록·해제·초기화 API와 Keystone 쓰기

- [x] `services/second_factor_enrolment.py`: `begin`·`confirm`·`disable`·`regenerate_recovery_codes`·`admin_reset`·`status`와 로그인 경로용 `ensure_enforced`·`active_secret`
- [x] 규칙 `[["password","totp"],["mapped"],["openid"],["application_credential"]]`와 `multi_factor_auth_enabled`. 다른 user options 보존, 운영자가 쓴 다른 규칙이 있으면 `second_factor_rules_conflict`로 거부. `["token"]` 규칙은 넣지 않는다(`proposal.md`).
- [x] 쓰기 순서와 crash 지점별 상태(`proposal.md` "Slice 2a 설계"), 재시도 가능한 confirm, 남은 credential 회수
- [x] HTTP: `/api/v1/profile/second-factor*`, `/api/v1/admin/users/{user_id}/second-factor*`. 모든 응답 no-store, 스위치가 꺼지면 `second_factor_disabled`
- [x] 관리자 초기화: `require_admin`, 본인 초기화 거부, 활동 기록
- [x] 운영 Keystone의 credential 정책은 기본값(RULE_ADMIN_REQUIRED)이다(요청자가 운영 29.1.1.dev3에서 확인). 그래도 기록된 credential ID만 읽는다.
- [x] pytest `tests/test_second_factor_enrolment.py` (가짜 Keystone client. 실제 Keystone 확인은 아래 항목에 남음)

#### Slice 2b (구현됨): 로그인 연결

- [x] `services/second_factor_login.py`: 비밀번호 로그인(`password_login`), provider 로그인(`federated_gate`·`redeem_federated`), 등록 전용 ticket(`enrol_begin`·`enrol_confirm`)
- [x] 검사 위치는 계획과 다르다. Provider 로그인은 `issue_federated_login` 안이 아니라 그 호출자 `_finish_provider_login`의 맨 앞에서 검사한다. 코드가 확인된 뒤 `issue_federated_login`이 session policy와 신원 확인을 처음부터 다시 실행한다.
- [x] 준비 확인 `second_factor_enrolment.ready`(probe, 60초·실패 10초 cache). 준비되지 않으면 등록과 요소가 있는 사용자의 로그인을 503 `second_factor_not_ready`로 거부
- [x] 등록·해제·초기화 뒤 사용자의 모든 세션 폐기(`end_sessions`)
- [x] Host 복구 `backend/scripts/reset_second_factor.py`
- [x] pytest `tests/test_second_factor_login.py`(Keystone 29.1.0에서 측정한 동작을 흉내 낸 가짜)
- [ ] 스위치를 켜기 전부터 있던 관리자 세션과 새로 관리자가 된 사람의 기존 세션은 만료까지 유지된다(위 "이미 있는 세션" 세 항목). Rollout 때 세션을 폐기한다.
- [ ] 요소가 있는 사용자는 비밀번호 변경·이메일 변경·비밀번호로 증명하는 provider 연결을 할 수 없다(위 세 항목, Keystone이 비밀번호만으로는 401 receipt를 준다). 세션은 만들어지지 않는다.
- [ ] Federated 로그인에 규칙이 걸린 상태, 401 receipt 형식, probe 응답(400/401)은 실제 Keystone에서 확인하지 않았다.

#### Rollout에 남은 것

- [x] 로그인 경로는 활성 요소가 있는 사용자에게 `ensure_enforced(user_id)`를 호출하고, federated 검증은 `active_secret(user_id)`를 `verify_code`에 넘긴다.
- [x] `must_enrol`인 사람을 위한 등록 전용 세션. 2a의 endpoint는 일반 세션을 요구한다.
- [x] 등록 뒤 기존 비밀번호 세션의 project 전환은 Keystone이 거부한다(`proposal.md`). 등록·해제·초기화 뒤 세션 폐기와 재로그인 안내.

- [x] 규칙은 `["password","totp"]`에 `["mapped"]`(배포의 federation method)와 `["application_credential"]`을 더해 쓴다. 기존 규칙과 다른 user options를 보존한다. 이유는 `proposal.md`의 "반드시 반영할 사실" 1·2.
- [ ] 규칙을 쓰기 전 Keystone `[auth] methods`에 `totp`가 있는지, 쓴 뒤 비밀번호만으로 거부되는지 확인한다. 아니면 활성화하지 않는다.
- [ ] 등록 API: `begin_enrolment` → `confirm_enrolment` → Keystone `totp` credential 생성 → `activate` → MFA 규칙. 중간 실패 때 남은 credential을 회수한다. `must_enrol`인 사람은 일반 세션 없이 등록만 할 수 있어야 한다.
- [ ] Federated 검증 때 `credential_id`의 blob을 admin 연결로 읽어 `verify_code`에 넘긴다. 비밀을 로그·응답에 넣지 않는다.
- [ ] 비밀번호 로그인도 Keystone 호출 전에 `spend_attempt`를 거치고 step을 기록한다. Keystone에는 재사용 방지가 없다. 다음 step 코드는 Keystone이 거부하므로 창을 맞춘다.
- [ ] 복구 코드로 비밀번호 로그인할 때의 Keystone 처리(규칙이 코드를 요구함)를 정한다.
- [ ] 해제·재등록과 관리자 초기화: 정책상 필수인 계정의 직접 해제 차단, 두 번째 요소 확인, credential·규칙·행 제거, 세션 폐기, 감사 기록.
- [ ] 모든 관리자가 잠겼을 때의 host 복구 스크립트
- [ ] 만료된 `pending` 행 정리와 사용자 삭제 때 행 제거
- [x] 배포의 Keystone credential 정책이 본인의 `totp` credential 조회·추가를 허용하는지 확인
- [ ] Endpoint별 pytest와 격리 Keystone에서 비밀번호·GitLab·application credential·trust 실제 확인

## Slice 3: 화면

- [x] 로그인 코드 입력 단계(비밀번호·provider callback 공용), 복구 코드 전환, 429·503 안내
- [x] `must_enrol` 등록 단계: QR과 수동 입력 비밀, 첫 코드 확인, 복구 코드 일회 표시·저장 확인
- [x] 프로필: 등록·해제·재등록, 남은 복구 코드 수
- [x] 관리자 사용자 화면: 등록 상태와 초기화
- [x] 기존 UI 컴포넌트·키보드 포커스·접근 가능한 이름, 모든 locale 번역
- [ ] 실제 모바일 브라우저와 스크린리더 수동 검증

## 계정 변경 재인증 보완

- [x] 비밀번호·이메일 변경에 로그인과 같은 2단계 검증을 적용하고 provider 단계의 기능 비활성 응답을 정정한다.
- [x] 두 계정 변경 폼에서만 코드 재시도와 민감 값 정리를 지원한다.


## 관리자 필수 범위 정책

- [x] SQL 125 정책 테이블, SQL 124 적용 후 SQL 123 추가 회귀 테스트
- [x] 관리자 전용 GET/PUT, 리비전 충돌·활성 요소 보호·감사 기록
- [x] 로그인과 본인 해제·상태에 적용, 기능이 꺼진 로그인에서는 조회하지 않음
- [x] 설정 → 보안의 범위 선택·확인·다음 로그인 안내와 API/운영 문서
