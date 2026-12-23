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

## Slice 2a 설계 (등록·해제·초기화 API, Keystone 쓰기)

로그인 경로는 아직 바뀌지 않는다. 모든 endpoint는 `[security].totp_enabled`가 꺼져 있으면 403 `second_factor_disabled`로 거부하고 아무것도 읽거나 쓰지 않는다.

### 쓰기 순서

세 저장소(Keystone `totp` credential, SQL 행, Keystone user MFA 규칙)를 하나의 transaction으로 묶을 수 없다. **credential 없이 규칙만 있는 상태**(비밀번호 로그인 잠김)가 절대 생기지 않는 순서를 쓴다.

- 등록 확인: ① credential 생성(같은 비밀의 것이 있으면 재사용) → ② SQL 행 활성화 → ③ 기록되지 않은 `totp` credential 삭제 후 규칙 쓰기(쓴 뒤 다시 읽어 확인).
  - ① 뒤 중단: 행은 `pending`, 규칙 없음. 잠기지 않는다. 같은 코드 창 안의 재시도는 그 credential을 재사용하고, 새로 시작한 등록은 ③에서 지운다. `status`의 `stray_credentials`로 보인다.
  - ② 뒤 중단: 요소는 활성이고 Afterglow는 요구하지만 Keystone은 강제하지 않는다. `status`의 `enforced: false`로 보인다. 새 코드로 confirm을 다시 부르면 ③을 끝내고 복구 코드를 새로 발급한다(중단된 시도의 복구 코드는 보여 준 적이 없다). 로그인 경로는 `ensure_enforced`로 코드 없이 같은 복구를 한다.
  - ③은 기록된 credential이 실제로 있을 때만 규칙을 쓴다. 없으면 409 `second_factor_credential_missing`이고 관리자 초기화가 필요하다.
- 해제·관리자 초기화: ① 규칙 제거 → ② SQL 행 삭제 → ③ 사용자의 `totp` credential 전부 삭제.
  - ① 뒤 중단: 위 "② 뒤 중단"과 같은 상태다. 다시 해제하거나 confirm으로 되돌린다.
  - ② 뒤 중단: 기록되지 않은 credential만 남는다. 다음 등록 또는 관리자 초기화(반복 가능)가 지운다.
- 동시에 온 confirm은 SQL 조건부 UPDATE로 하나만 이긴다. 진 쪽은 자기가 만든 credential만 지운다.

### 규칙 없는 `totp` credential은 무해하지 않다

Keystone은 `totp`를 단독 인증 방법으로도 받는다. `[auth] methods`에 `totp`가 들어간 뒤에는 규칙이 없는 사용자의 `totp` credential만으로 로그인할 수 있고, Keystone에는 시도 제한이 없어 6자리 코드를 추측할 수 있다. 그래서 위의 "강제되지 않는 활성 요소"와 "남은 credential"은 반드시 복구해야 하는 상태로 다룬다. Keystone 문서·source 기준이며 운영에서 확인하지 않았다. Rollout 때 Keystone 앞단의 시도 제한을 검토한다.

### `["token"]` 규칙은 넣지 않는다

- 필요 없다. Keystone `token` 방법은 원래 token의 methods를 이어받고(`auth/plugins/token.py`), 규칙은 "규칙의 method가 모두 포함되면 통과"로 검사한다. `password`+`totp`로 받은 token의 rescope는 `{token, password, totp}`라서 첫 규칙을, federated token은 `mapped`/`openid` 규칙을 통과한다.
- 넣으면 우회가 된다. `["token"]`은 어떤 token이든 통과시키므로 등록 전에 비밀번호만으로 받은 token, 그리고 `totp`가 로드되지 않아 규칙이 `["password"]`로 약해진 동안 받은 token이 두 번째 요소 없이 계속 새 scope의 token을 만든다.
- 결과: 등록 시점에 살아 있던 **비밀번호 세션**은 Keystone이 `totp`를 로드한 뒤 project 전환(rescope)이 401이 된다. 의도한 동작이며 slice 2b가 등록 뒤 재로그인으로 처리한다. Keystone master source로 확인했고 운영 버전에서 실제 rescope는 시험하지 않았다.

### 그 밖의 결정

- 규칙에 `["openid"]`도 넣는다. 운영 Keystone의 methods에 `mapped`와 `openid`가 모두 있다.
- 운영자가 직접 쓴 다른 MFA 규칙이 있으면 등록·초기화 모두 409 `second_factor_rules_conflict`로 거부하고 건드리지 않는다. Options는 두 key만 PATCH하므로 나머지는 Keystone이 보존한다.
- 시스템 관리자는 해제할 수 없다(403 `second_factor_required_for_admin`). 관리자 초기화는 본인에게 쓸 수 없다(403 `second_factor_self_reset`). 초기화된 관리자는 다음 로그인에서 `must_enrol`이 되므로 마지막 관리자 보호는 따로 필요 없다.
- 서비스 계정은 등록할 수 없다(403 `second_factor_exempt`).
- 등록 confirm은 사용자의 기록되지 않은 `totp` credential을 지운다. Keystone은 사용자의 모든 `totp` credential을 받으므로 Afterglow가 모르는 비밀이 남으면 안 된다.

## 남은 위험

- Afterglow 서비스 계정(`service_user_id`)은 제외된다. 사람이 그 계정으로 로그인하면 두 번째 요소 없이 들어온다. 스위치를 켜기 전에 사람과 서비스의 계정을 분리해야 한다.
- 스위치를 켜면 Redis·SQL·Keystone 장애 때 로그인이 거부된다(의도한 fail-closed). 관리자가 모두 잠겼을 때의 host 복구 절차는 slice 2에서 정한다.
- 비밀번호를 아는 공격자는 시도 예산을 소진시켜 최대 한 시간 동안 본인의 로그인을 막을 수 있다.

## 범위 밖

Slice 1: HTTP endpoint, 로그인 연결, Keystone 쓰기, frontend. Slice 2a: 로그인 연결(2b), frontend, 세션 폐기, host 복구 스크립트.
