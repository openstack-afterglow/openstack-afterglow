# TOTP 2단계 인증

## 배경

비밀번호 또는 GitLab 계정 하나만 탈취되면 시스템 관리자 권한까지 넘어간다. 두 번째 요소가 없다.

## 결정 (소유자)

- 시스템 관리자는 필수, 일반 사용자는 선택이다.
- 서비스 계정, application credential, trust, 자동화는 제외한다.
- 비밀번호 로그인은 나중에 Keystone이 직접 강제한다(`totp` credential + 사용자별 `multi_factor_auth_rules`).
- GitLab/OIDC 로그인은 provider callback 뒤에 Afterglow가 코드를 묻는다.

## 단계

1. **Slice 1 (이 변경에서 구현):** backend 핵심. 로그인 동작은 바뀌지 않는다.
2. **Slice 2:** 로그인 연결, 등록·초기화 API, Keystone credential과 MFA 규칙.
3. **Slice 3:** 화면.

## Slice 1 설계

- `services/totp.py`: 순수 함수. SHA1·6자리·30초·앞뒤 한 step. HOTP 계산은 이미 직접 의존성인 `cryptography`를 쓴다. Keystone도 같은 구현을 쓰며 새 의존성은 없다. 표준 라이브러리에는 base32·HMAC만 있고 TOTP는 없다.
- `user_totp_factors`(SQL 123): 사용자당 한 행. 활성 비밀은 Keystone에만 있고 SQL에는 credential ID만 둔다. 확인 전 비밀은 HKDF sub-key(`totp_pending_secret`)로 AES-GCM 봉인하고 AAD를 `user_id:factor_id`에 묶는다. 활성화 때 지우며 15분이 지나면 열지 않는다.
- 재사용 방지: `last_step`을 앞으로만 옮기는 조건부 UPDATE다. 같은 코드를 동시에 내도 하나만 통과한다. 등록을 확인한 코드도 사용한 것으로 친다.
- 복구 코드: 80비트 난수 10개. 코드별 salt의 HMAC-SHA256만 저장한다. `revision` compare-and-swap으로 한 번만 쓴다.
- 시도 예산: 사용자당 시간당 15회. 로그인 방법, TOTP·복구 코드, 등록 확인이 하나를 공유하고 성공도 센다. 비교 전에 세며 Redis가 없으면 503으로 거부한다. 카운터와 만료를 한 트랜잭션으로 만들어 만료 없는 카운터가 남지 않는다.
- 정책 `second_factor.requirement(user_id, method)`: `not_required`, `required`, `must_enrol`. 관리자 여부는 호출마다 `_is_system_admin`으로 확인한다. 조회 실패는 503이다. 제외 목록에 없는 method는 사람의 로그인으로 본다.
- 스위치 `[security].totp_enabled`(`TOTP_ENABLED`)는 기본 false다. 꺼져 있으면 정책은 SQL·Redis·Keystone을 읽지 않는다.

## Slice 2 전에 반드시 반영할 사실

Keystone master source(`auth/core.py`의 `UserMFARulesValidator`, `api/_shared/authentication.py`, `auth/plugins/totp.py`)를 읽어 확인했다. 운영 버전에서는 확인하지 않았다.

1. **"Keystone은 federated 로그인에 MFA 규칙을 적용하지 않는다"는 전제는 이 프로젝트에서 성립하지 않는다.** 규칙 검사는 모든 인증 방법에서 실행되고 user ID의 options를 읽는다. Afterglow의 native mapping은 `type: local`로 기존 계정에 연결되므로 `[["password","totp"]]`만 넣으면 그 사용자의 GitLab 로그인이 401이 된다. 규칙에 `["mapped"]`(배포가 쓰는 federation method)를 대안으로 함께 넣어야 하고, 그 경로의 코드는 Afterglow가 책임진다.
2. **Application credential도 같은 검사를 받는다.** 등록한 관리자의 application credential이 끊기지 않으려면 `["application_credential"]` 규칙이 필요하다.
3. **`totp`가 Keystone `[auth] methods`에 없으면 규칙이 조용히 약해진다.** Keystone은 로드되지 않은 method를 규칙에서 빼므로 `["password","totp"]`가 `["password"]`가 된다. 규칙을 쓰기 전에 실제로 비밀번호만으로는 거부되는지 확인해야 한다.
4. **시간 창이 다르다.** Keystone은 현재와 이전 step(`[totp] included_previous_windows`)만 받는다. Afterglow가 받는 다음 step 코드는 비밀번호 로그인에서 Keystone이 거부한다. Keystone에는 재사용 방지가 없다.
5. **Keystone 기본 정책은 본인의 credential 조회·생성을 허용할 수 있다.** 첫 요소만 통과한 native token을 브라우저에 주면 비밀을 읽거나 두 번째 `totp` credential을 추가할 수 있다. 배포 정책을 확인하고 기록된 credential ID만 신뢰한다.

## 남은 위험

- Afterglow 서비스 계정(`service_user_id`)은 제외된다. 사람이 그 계정으로 로그인하면 두 번째 요소 없이 들어온다. 스위치를 켜기 전에 사람과 서비스의 계정을 분리해야 한다.
- 스위치를 켜면 Redis·SQL·Keystone 장애 때 로그인이 거부된다(의도한 fail-closed). 관리자가 모두 잠겼을 때의 host 복구 절차는 slice 2에서 정한다.
- 비밀번호를 아는 공격자는 시도 예산을 소진시켜 최대 한 시간 동안 본인의 로그인을 막을 수 있다.

## 범위 밖 (slice 1)

HTTP endpoint, 로그인 연결, Keystone 쓰기, frontend.
