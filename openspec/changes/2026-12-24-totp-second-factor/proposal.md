# TOTP 2단계 인증

## 배경

비밀번호 또는 GitLab 계정 하나만 탈취되면 시스템 관리자 권한까지 넘어간다. 두 번째 요소가 없다.

## 결정 (소유자)

- SQL 125의 리비전 기반 단일 정책으로 등록을 선택 사항(`none`, 기본), 시스템 관리자만 필수(`admins`), 모든 대화형 사용자 필수(`all`) 중에서 정한다. 적용 범위를 넓히는 관리자는 먼저 활성 요소를 갖춰야 한다. 이미 등록한 사용자는 계속 요소를 사용한다. 정책 변경은 기존 세션을 끝내지 않으며 다음 로그인에서 적용된다.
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
- 현재 정책에 해당하는 사람은 해제할 수 없다(403 `second_factor_required_by_policy`). 관리자 초기화는 본인에게 쓸 수 없다(403 `second_factor_self_reset`). 초기화된 사용자는 정책상 필수일 때 다음 로그인에서 `must_enrol`이 된다.
- 서비스 계정은 등록할 수 없다(403 `second_factor_exempt`).
- 등록 confirm은 사용자의 기록되지 않은 `totp` credential을 지운다. Keystone은 사용자의 모든 `totp` credential을 받으므로 Afterglow가 모르는 비밀이 남으면 안 된다.

## Slice 2b 설계 (로그인 연결)

### Rollout 전제 (필수)

스위치를 켜기 전에 두 가지가 모두 참이어야 한다.

1. Keystone `[auth] methods`에 `totp`가 있다. 없으면 규칙이 조용히 `["password"]`로 약해진다. Afterglow는 probe로 확인해 등록과 요소가 있는 사용자의 로그인을 거부하지만, Keystone에 직접 하는 비밀번호 로그인은 막지 못한다.
2. Keystone 정책에서 `identity:get_credential`·`list_credentials`·`create_credential`·`update_credential`·`delete_credential`이 admin 전용이다. Keystone 29.1.0 기본 정책에서는 일반 사용자 token이 자기 `totp` credential의 비밀을 읽고(200) 두 번째 `totp` credential을 만들 수 있었다(201). `identity:ec2_*`(OS-EC2 API)는 그대로 둔다. Afterglow의 S3 연결이 사용자 token으로 `/users/{id}/credentials/OS-EC2`를 쓴다.

Afterglow가 generic credential API를 부르는 곳은 두 군데이고 둘 다 서비스 admin 연결이다: `second_factor_enrolment`와 관리자 화면 `/api/v1/admin/user-credentials`. 사용자 token으로 부르는 곳은 없다. 관리자 화면 API는 시스템 관리자가 다른 사용자의 `totp` credential을 읽거나 만들 수 있게 한다(남은 위험).

### 비밀번호 로그인

Ticket 없이 같은 요청에 코드를 받는다. 브라우저는 두 번째 요청에 username·password·code를 함께 보내고 서버는 비밀번호를 어디에도 저장하지 않는다. 가장 단순하고, 훔칠 ticket도 서버에 둘 비밀번호도 없다.

1. 지금처럼 비밀번호만으로 Keystone에 인증한다. 틀리면 지금과 같은 401이고 정책은 읽지 않는다. 그래서 틀린 비밀번호의 응답으로는 요소가 있는지 알 수 없다.
2. Keystone이 401 receipt(`MissingAuthMethods`)를 주면 비밀번호는 맞고 규칙이 실제로 강제되고 있다는 뜻이다. Token이 나오면 기존 검사 뒤에 정책을 읽는다.
3. `required`: `ensure_enforced` → 준비 확인 → 코드가 없으면 401 `second_factor_required`. 코드가 있으면 Afterglow가 먼저 검증한다(예산, 재사용 방지, 복구 코드). 그 뒤 Keystone에 `password`+`totp`로 인증하고 그 token으로 세션을 만든다.
4. Keystone에 보내는 passcode는 사용자가 입력한 값이 아니라 Afterglow가 비밀로 계산한 현재 step의 코드다. Keystone은 복구 코드를 모르고 다음 step 코드를 거부하기 때문이다. Keystone 시계가 늦을 수 있어 거부되면 이전 step으로 한 번 더 시도한다. 둘 다 거부되면 503 `second_factor_unavailable`이고 비밀번호 실패로 세지 않는다.
5. 비밀번호만으로 token이 나왔는데 정책이 `required`이면 Keystone이 강제하지 않고 있던 것이다. 그 token은 폐기하고 규칙을 복구한 뒤 probe를 새로 실행한다. `totp`가 없으면 503 `second_factor_not_ready`다.
6. Afterglow가 쓰지 않은 규칙 때문에 receipt가 오면 503 `second_factor_unavailable`이다.

### Provider 로그인

`_finish_provider_login` 맨 앞에서 검사한다. `required`이면 native token을 포함한 로그인 정보를 AES-GCM으로 봉인해 Redis에 5분 두고, 일회용·브라우저 결속 ticket을 401 `second_factor_required`로 돌려준다. `POST /providers/second-factor`가 ticket을 `GETDEL`로 소비하고 코드를 검증한 뒤 `issue_federated_login`을 처음부터 실행한다. TOTP 코드는 `active_secret`로, 복구 코드는 직접 사용한다.

- 틀린 코드: ticket은 소비되고 남은 시간만큼 유효한 새 ticket이 403 `second_factor_invalid` 응답에 온다. 추측은 사용자 예산(시간당 15회)이 막는다.
- 다른 브라우저, 예산 초과, 장애, 요소 제거: native token을 폐기하고 로그인을 끝낸다.
- 만료: Redis가 ticket을 지운다. 이때는 봉인된 token을 폐기할 수 없고 Keystone 만료까지 남는다. 봉인 키 없이는 꺼낼 수 없다.

### 정책 적용 대상 사용자 등록 (`must_enrol`)

세션을 만들지 않고 native token을 폐기한다. 403 `second_factor_enrolment_required`로 등록 전용 ticket(10분, 브라우저 결속)을 준다. 이 ticket은 `POST /providers/second-factor/enrolment`와 `.../enrolment/confirm`에서만 통하고 확인이 성공하면 지워진다. 등록 시작·재시도를 위해 일회용은 아니며 코드 시도는 사용자 예산을 쓴다. 등록 뒤에는 새로 로그인한다.

모든 관리자가 잠겼을 때는 host에서 `backend/scripts/reset_second_factor.py --user-id <id>`를 실행한다(`docs/deployment.md`).

### 준비 확인 (probe)

`POST /v3/auth/tokens`에 `{"methods":["totp"],"totp":{}}`를 인증 없이 보낸다. Keystone은 로드되지 않은 method를 plugin 실행 전에 401 "unsupported method"로 거부하고, 로드된 `totp` plugin은 `user`가 없는 요청을 400으로 거부한다. 400, 또는 "unsupported"가 없는 401만 준비됨으로 본다. 결과는 60초(실패는 10초) process 안에 둔다. Keystone source 기준이며 실제 Keystone에서 확인하지 않았다.

### 세션

등록·해제·초기화가 끝나면 그 사용자의 모든 Afterglow 세션을 폐기한다(현재 세션 포함). 비밀번호만으로 만든 세션의 token은 규칙이 생긴 뒤 rescope가 401이므로 project 전환에서 실패하는 대신 다시 로그인하게 된다. 폐기 실패는 등록 결과를 되돌리지 않는다(복구 코드는 한 번만 보인다).

### 세션을 만드는 경로

Afterglow 세션은 `_build_token_response`의 `session_store.store_session` 한 곳에서만 만들어진다.

| 경로 | 상태 |
|------|------|
| `POST /auth/login`, `POST /auth/personal-project/recovery` (`_login`) | 적용 |
| `POST /auth/providers/callback`, `/providers/entry` (`_finish_provider_login`) | 적용. 가입 승인 뒤 첫 로그인과 계정 연결 확인(entry)도 이 경로다 |
| `POST /auth/providers/second-factor` | 코드 확인 뒤에만 세션 |
| `POST /auth/refresh`, `/token/project`, `/token/domain`, `/token/workspace` | 기존 세션의 연장. 새 검사는 없다. 스위치를 켜기 전의 관리자 세션은 만료까지 남는다(미해결) |
| `/providers/link`, `/providers/link/authenticated` | 세션을 만들지 않는다. 요소가 있는 사용자의 비밀번호 증명은 실패한다(미해결) |
| `/providers/signup*` | 세션을 만들지 않는다 |
| MCP OAuth 동의, chat | Afterglow 세션을 만들지 않는다(`store_session`·`sign_access`·`sign_refresh` 호출자는 `_build_token_response`뿐). MCP 동의 endpoint는 이미 있는 세션(`get_current_user`)을 요구한다. MCP는 application credential로 Keystone에 인증하며 규칙의 `application_credential`로 통과한다(제외, 사람이 없는 경로) |
| API 파일 로그인 | backend에 별도 세션 발급 경로가 없다. `store_session` 호출자를 기준으로 확인했다 |

## 남은 위험

- Afterglow 서비스 계정(`service_user_id`)은 제외된다. 사람이 그 계정으로 로그인하면 두 번째 요소 없이 들어온다. 스위치를 켜기 전에 사람과 서비스의 계정을 분리해야 한다.
- 스위치를 켜면 Redis·SQL·Keystone 장애 때 로그인이 거부된다(의도한 fail-closed). 관리자가 모두 잠겼을 때는 `backend/scripts/reset_second_factor.py`를 쓴다.
- 스위치를 켜기 전에 만들어진 관리자 세션은 만료까지 유지된다. 스위치를 켤 때 세션을 폐기한다.
- 요소가 있는 사용자는 비밀번호 변경, 이메일 변경, 비밀번호로 증명하는 provider 연결을 할 수 없다. Keystone이 비밀번호만으로는 인증을 거부하기 때문이다.
- 시스템 관리자는 `/api/v1/admin/user-credentials`로 다른 사용자의 `totp` credential을 읽거나 만들 수 있다.
- Provider 로그인 ticket이 만료되면 봉인된 native token은 폐기되지 않고 Keystone 만료까지 남는다.
- 비밀번호를 아는 공격자는 시도 예산을 소진시켜 최대 한 시간 동안 본인의 로그인을 막을 수 있다.

## 범위 밖

Slice 1: HTTP endpoint, 로그인 연결, Keystone 쓰기, frontend. Slice 2a: 로그인 연결(2b), frontend, 세션 폐기, host 복구 스크립트.

### 관리자 정책 설정

`GET`/`PUT /api/v1/admin/second-factor-policy`는 `require_admin` 전용이다. GET은 기능이 꺼져도 저장된 `scope`, `revision`, 서버 `enabled`를 알려 준다. 기능이 꺼져 있으면 PUT을 거부한다. PUT은 리비전 비교 후 저장하고 범위 변경을 감사 기록에 남긴다. SQL 조회 장애는 `second_factor_unavailable`로 거부한다. SQL 123은 SQL 124가 적용된 DB에도 추가되며 SQL 125는 부트스트랩과 검증에 포함한다.
