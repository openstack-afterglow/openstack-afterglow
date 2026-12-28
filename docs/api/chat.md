---
title: 채팅 (Chat)
parent: API 레퍼런스
nav_order: 64
---

# 채팅 (Chat) API (Lumen AI API 프록시)

> 태그: `chat`
> 기본 경로: `/api/v1/chat`

Afterglow 백엔드는 독자적인 AI 모델·에이전트 실행 엔진 및 공급자 API 키를 포함하지 않으며, 외부 **Lumen AI API** 서비스의 인증된 **BFF(Backend-For-Frontend) 프록시** 역할을 수행합니다. Pi 실행 엔진과 내구성 복구는 Lumen이 소유합니다.

직접적인 OpenAI / Anthropic 호환 API 호스팅은 Lumen 서비스가 전담합니다.

## 공급자별 모델 선택

`GET /api/v1/chat/models`의 `id`는 모델 레코드 ID다. 같은 `model_name`을 여러 공급자가 등록할 수 있으므로 dashboard는 `provider_id`로 선택지를 묶고 종류에 맞는 `id`를 보낸다.

- 채팅 완료·재생성·임시 채팅·컨텍스트 미리보기/정리, Decision·이미지·음성·실시간 실행은 기존 선택자에 양의 정수 `model_row_id`를 추가한다. 임베딩은 기존 정수 `model_id`를 그대로 사용한다.
- 에이전트 생성·수정은 선택한 `model_name`과 `model_row_id`를 저장한다. 변경하지 않은 레거시 모델 이름은 고유한 경우에만 정확한 행으로 이관한다.
- 저장된 실행 재시도는 실행 이력에 제공된 `execution.model_row_id`를 원래 경로의 확인값으로 전송한다. 레거시 이력에 값이 없으면 빈 요청을 보내고 Lumen이 스냅샷으로 판단한다.
- BFF는 기존 세션과 선택 프로젝트를 전달하며 Lumen이 활성 상태, 모델 종류, 기존 선택자 일치 및 실행 가능 여부를 검증한다.

## Chat model tiers

The administrator configures four tiers and one default model per non-chat role through `PUT /api/v1/chat/admin/model-tiers`:

```json
{
  "tiers": { "exp": [12], "slow": [12, 34], "default": [34, 56], "smol": [78] },
  "role_defaults": { "search": 34, "image": 90, "tts": null, "stt": null, "realtime": null, "embedding": 91, "decision": null }
}
```

Every tier and role key is required. A tier is an ordered chain of at most 16 distinct active text models: the first is the tier's primary model and the rest are its fallbacks, as in omp's role models with `retry.fallbackChains`. A model may appear in several tiers. A role default is `null` or an active model of the matching kind (`search` needs a text model with web search). `GET` returns the same shape. The model catalog includes each model's `tiers` (`[{ "tier", "position" }]`) and `role_defaults`.

### Replacing a model

`/admin/chat/models` offers two ways. Both use the endpoints of Lumen 0.6.56; there is no new endpoint.

- **Change** on a tier entry or role puts another model in the same position. The page keeps the change as a draft (marked, can be undone, survives a list refresh and a token renewal) until **Save model tiers** sends the whole configuration.
- **Replace everywhere** on a model card reads the registry and the tiers, shows every place that names the model, and sends only what changed, in this order:
  1. `GET /admin/models` and `GET /admin/model-tiers` again. When they differ from the confirmed preview nothing is sent and the new state is shown.
  2. `PUT /admin/model-tiers`: all tiers and role defaults in one transaction.
  3. `PUT /admin/title-model`, then `PUT /admin/memory-model`.
  4. Only when chosen, and only after another read shows that nothing uses the old model: `PATCH /admin/models/{id}` with `{"is_active": false}`.

The old model stays active until the last step, so a failure after any step leaves a working configuration. The dialog lists each step as done, refused or unknown (no answer), and **Continue** reads the state first and sends only the rest. The successor must be active and of the same kind. When it is already in a tier, the old entry is dropped there. A web search default stays when the successor has no web search, and the old model then cannot be deactivated. When model limits leave no active API key for the successor, the change is refused; limits themselves are never changed.

Lumen does not report agents and conversations that name a model directly, so they are neither listed nor changed. `PUT /admin/model-tiers` has no revision check: two administrators who save at the same moment can still overwrite each other.

The composer lists the tiers that have a usable primary model. Choosing a tier selects its primary and sends `features.model_tier`; choosing a model by name sends no tier and therefore no fallback. Without a saved selection the composer uses the first usable model of the `default` tier. Reasoning effort defaults to `auto`.

During durable chat execution, Lumen may try the next usable model of the selected tier's chain, in order, and only before assistant output or tool calls begin. `model_fallback` is exposed as a named run SSE event and as a persisted `execution.activity` item. The response's `message.model_name` identifies the model that answered; `execution.model_row_id` retains the originally selected model.

The expanded work log shows about ten standard-height rows at a time (`min(18rem, 50vh)`). Longer records scroll inside the log instead of extending the message page.

## Agent Vault

채팅 설정의 **Agent Vault**는 대시보드 로그인 세션 전용이다. 같은 사용자의 도메인 노트는 해당 도메인의 프로젝트 간에 공유되며 전역 노트는 사용자의 다른 도메인에서도 보인다. 메모리는 대시보드 채팅에서만 사용하며 API 키와 외부 MCP로 조회할 수 없다.

아래 경로 앞에 `/api/v1/chat`을 붙인다. BFF는 기존 Keystone token과 현재 프로젝트를 사용해 각각 Lumen `/v1/vault/*`로 전달한다. 조회는 `lumen-history_reader`, 수정은 `lumen-history_editor`를 요구하며 결과는 `Cache-Control: no-store`다.

`X-Lumen-Ingress` is private to Afterglow and Lumen. Afterglow drops browser-supplied values and signs the exact forwarded method, encoded path (without query), Keystone token fingerprint, connection project and optional target project. Lumen requires valid proof for Vault; a matching private key on both services is required in addition to normal dashboard authorization.

| 메서드 · 경로 | 동작 |
| --- | --- |
| `GET /vault/notes`, `GET /vault/search?query=…` | 유형·범위·프로젝트 키·역할로 거르고 `limit`/`before`로 페이지를 이동한다. |
| `GET /vault/document` | Lumen이 생성한 `memory.md`의 `filename`, `content_type`, `content`를 반환한다. |
| `POST /vault/notes` | 수동 메모리를 `user_note`로 만든다. Append-only 유형은 별도 새 기록을 추가한다. |
| `GET /vault/notes/{id}`, `GET /vault/notes/{id}/revisions` | 노트 또는 읽기 전용 버전 기록을 조회한다. |
| `PATCH /vault/notes/{id}` | `expectedHash`가 최신일 때만 내용과 선택적 제목을 교체한다. |
| `GET\|PUT /vault/profile`, `/vault/coding-standards`, `/vault/short-term` | 프로필·코딩 규칙·단기 메모리를 읽거나 쓴다. 기존 노트 수정에는 `expectedHash`가 필요하다. |
| 채팅 프로젝트 노트 | 목록·검색·상세·수정·버전 조회에 `workspace_id` 쿼리를 추가한다. `POST /vault/notes`에서는 JSON 본문에 넣고 `kind=user_note`, `scope=domain`을 사용한다. |

선택 가능한 채팅 프로젝트는 `GET /api/v1/chat/workspaces`에서 읽는다. Lumen이 현재 사용자와 도메인의 프로젝트임을 확인한다. 채팅 프로젝트를 선택하지 않으면 workspace-private 노트는 목록·검색·`memory.md`에 포함되지 않는다. 쓰기 요청은 `chat_vault_note` 감사 유형으로 기록한다. 노트 본문, 제목, 응답과 쿼리는 감사 데이터에 포함하지 않는다.

`409 hash_mismatch`에서는 원본을 다시 읽고 초안을 비교한다. `422 secret_detected`에서는 비밀번호·토큰·키를 제거한 뒤 다시 저장한다. 실패한 쓰기는 자동 재전송하지 않는다.

## MCP 개인·조직 연결

브라우저의 `/api/v1/chat/mcp-settings`는 Lumen `/v1/mcp-settings`로 전달된다. 브라우저 access JWT는 Afterglow가 검증하고 실제 Lumen 요청에는 검증된 native identity와 프로젝트를 전달한다. 클라이언트가 보낸 domain/manager 표시는 권위가 아니다.

- `GET /mcp-settings`: registry 검색·페이지네이션과 개인/조직/전역 연결 상태, 실제 managed sandbox 가용성을 반환한다.
- `POST /mcp-connections`, `PATCH|DELETE /mcp-connections/{id}`: 본인 템플릿 연결을 관리한다.
- `/domains/{domain_id}/mcp-connections`: 해당 domain 구성원은 비밀 없이 조회하고 본인의 활성화만 변경한다. 조직 연결 생성·수정·삭제와 공유 OAuth 관리는 exact-domain manager 또는 unrestricted human system admin만 가능하다. 프로젝트 admin 역할만으로 허용하지 않는다.
- 기존 `/mcp-servers/{id}/activation` 및 OAuth 흐름은 유지된다. Catalog 설치와 조직 연결은 `implicit_selection=false`이며 활성화한 정확한 `config_version`과 현재 membership을 실행 전 재검증한다.
- `GET /archived-connections`, `POST /archived-connections/{archive_id}/restore`: 현재 사용자의 도메인에서 보관된 중복 MCP 연결과 HTTP 도구를 조회·복원한다. `GET`은 `limit`(기본 100, 최대 200) 및 `before_id`를 받는다. 관리자는 `/domains/{domain_id}/archived-connections`의 동일 경로로 조직 소유 항목만 관리한다. Lumen이 현재 멤버십과 조직 관리자 권한을 다시 확인하며 BFF는 선택한 프로젝트의 인증 정보만 전달한다. 응답에는 연결 비밀이 없으며 캐시하지 않는다.
- Playwright·Markitdown은 HTTPS 연결을 허위 생성하지 않는다. 검증된 실행별 sandbox profile이 있어야 사용 가능하고 미설정 상태에서는 그 이유를 표시한다.

클라우드 VM 생성은 별도의 Afterglow MCP `manage` 동의와 프로토콜 v2가 필요하다. 모델은 실제 이미지·flavor·네트워크·부팅 볼륨 크기·사용자 SSH 키·보안그룹을 명시하고 사용자가 기존 승인 카드에서 확인한 뒤에만 변경 도구를 실행한다. API 요청 수락은 guest readiness가 아니다.

## 출처와 진행 이력 (local source, 2026-11-03)

- `source.registered`는 `message_id`와 canonical citation을, `tool.call.progress`는 `call_id/name/text`를 전달한다. Progress는 최대4,000 Unicode code point이며 canonical tool part에 최근32개 실제 업데이트를 보존한다. `child.created`는 요청 시점 정보일 뿐 현재 실행 단계 추정이 아니며, `child.completed`는 실제 완료/실패/취소·summary·artifact metadata다. 내부 사고과정·성공 예측·가상 백분율을 생성하지 않는다.
- Citation은 web/document/data_source/tool_result/user_input/asset, 서버 발급 `source_id`, 선택적 `asset_id/observed_at/provenance`를 지원한다. Root별128개 출처와64 call/result 쌍·text/reasoning을 수용하는 canonical258 parts, 사용자 입력32 parts를 구별한다. 실제 조회·입력 자료를 모두 최종 답변의 명시적 인용으로 표시하지 않는다.
- Native SSE는 선택적 citation range·text metadata, image alt text, audio transcript, structured validation error와 tool progress를 명시적 `null`로 직렬화할 수 있다. Optional null/빈 text는 부재로 정규화하되 필수 text·range 쌍·progress 배열 상한·safe locator 검증은 유지한다. `waiting_children`·`waiting_resource`는 tool name 없는 정식 run stage다.
- Native paged message 응답은 보이는 whole-run 마지막 assistant에 기록된 model/context/tool/child 실행 이력을 제공한다. 페이지 안의 중간 assistant를 마지막으로 추측하거나 보이지 않는 future/sibling 이력을 붙이지 않으며, 실제 전체 prefix가 남은 소유자 fork는 보존한다.
- `GET /api/v1/chat/runs/{run_id}/sources/{citation_id}`는 현재 owner/project·native read 권한 아래 저장된 관측만 반환한다. Persistent 출처는 root user와 해당 citation-bearing turn을 보존하는 qualified view, temporary/child 출처는 유효한 root 문맥에 묶인다. 원본 view 삭제 후에도 해당 prefix의 fork가 남으면 유지하며, 마지막 문맥 삭제/만료는410이다. SSE event 삭제가 persistent 근거를 새 조회로 대체하지 않는다.
- `GET /api/v1/chat/assets/{asset_id}/download-link`는 현재 asset read 권한·소유권·clean 상태를 확인한 뒤 `{url, expires_in}`을 반환한다. 명시 다운로드만 안전한 원래 UTF-8 파일명·MIME의 attachment 응답을 서명하여 교차 출처에서도 저장하도록 하며 provider 입력용 URL의 inline 동작은 바꾸지 않는다. 기존 `/download` 인증 스트리밍은 유지하며 성공·실패 응답은 no-store다. 발급된 bearer 링크는 만료 전까지 사용될 수 있어 세션 변경만으로 즉시 회수되지는 않는다.
- 복사는 원본 Markdown을 유지하고 같은 user turn으로 접은 중간 assistant 출처도 합친다. 실제 Markdown destination을 비교하므로 URL prefix나 code sample 때문에 다른 출처를 누락하지 않는다. 같은 외부 URL의 서로 다른 datasource observation ID도 합치지 않는다. 절대 출처 origin은 admission 때 고정한 `frontend_base_url`뿐이며 업로드 파일만 `source://assets/{asset_id}` fallback을 쓴다. OAuth/Swift/signed credential query·fragment는 저장/추가할 출처 URL이 아니고 일반 anchor/search 값은 유지한다. 운영 RGW 외부 DNS/TLS·서명·CORS/다운로드·만료 수용은 별도다.
- 저장/임시 대화는 관측한 model/context/tool/approval/child 경과를 실제 journal 순서로 유지하고 완료/실패/취소 뒤 같은 disclosure에서 상세를 열 수 있다. 실패가 assistant 생성 전 끝났다면 기존 user row에 실제 terminal journal을 붙이며 답변을 가상 생성하지 않는다. Persistent 재시도 최신성은 encrypted admission ordinal로 판단하고 같은 초 legacy attempt는 UUID/수정시간으로 추측하지 않는다.
- `GET /api/v1/chat/temp-threads/{id}`는 기존 `public_history`와 `active_run`/`latest_run`, 표시용 `messages` 외에 `unpositioned_runs`, `active_run_positioned`, `latest_run_order_unknown`, `run_history_has_more`/`run_history_after`/`run_history_revision`을 제공한다. Owner/project/thread/만료 경계 아래 canonical 배열 순서는 그대로 두고 `_temp_history_index`/`_temp_attempt_ordinal`로 입증된 gap에만 미게시 실행을 끼운다. 순서를 입증할 수 없는 legacy는 별도의 접힌 실행 기록에서 입력·실제 경과·답변을 확인하며 대화 뒤에 임의로 붙이지 않는다.
- 임시 실행 metadata 검사는 `run_limit` 기본40/최대100, UUID inspection cursor `run_after`, source fence `run_revision`, 같은 owned thread의 정확한 `run_include`를 지원한다. Cursor는 시간 순서 근거가 아니다. 현재 active와 정확히 선택/게시된 root 추가 조회도 bounded이며 canonical public history는 보존한다. Canonical history/admission source 변경409에서는 이미 관측한 기록을 남기고 명시적인 새 조회만 허용한다. 모델 요청·추론·취소를 자동 재실행하지 않는다. Scoped session key는 identity home/user/project에 묶이며 늦은 응답에 selection/token/readiness fence를 적용한다.


> **활성화 조건:** `afterglow.conf [services] chat = true` 및 `[services] lumen_internal_url` (또는 Keystone 서비스 카탈로그).
> 비활성화 상태에서는 `/api/v1/chat` 라우터가 마운트되지 않습니다.

대시보드 사이드바의 **AI 채팅**에는 `Lumen`(`/dashboard/chat`), `이미지 Studio`(`/dashboard/chat/images`), `오디오 Studio`(`/dashboard/chat/audio`), `임베딩 Studio`(`/dashboard/chat/embeddings`), `의사결정 Studio`(`/dashboard/chat/decisions`)가 있다. 모든 항목은 공개 site config의 `services.chat`이 true일 때 노출되며, Studio 경로에서 부모 Lumen 항목을 함께 활성 표시하지 않는다. 이미지 생성·편집, 유한 TTS/STT, 임베딩은 각각 `model_kind=image|tts|stt|embedding` 카탈로그를 조회한다. 의사결정은 `decisions` capability가 있는 접근 가능한 text 모델과 Gemini decision 모델을 조회한다. 메뉴 노출이나 컨테이너 health는 provider 키·모델·정확한 가격·asset storage/scanner의 준비 또는 실제 생성 성공을 의미하지 않는다.

Lumen 텍스트 채팅 상단에는 모델·에이전트 선택과 기록·출처·임시 채팅 컨트롤만 둔다. 이미지 Studio·오디오 Studio·실시간 음성 바로가기는 상단에서 제거하며, 기존 Studio 사이드바·전체 메뉴·command palette 목적지와 서비스 인가·API는 변경하지 않는다.

오디오 Studio는 GPT·Gemini 음성 모델을 한 화면에서 다룬다. `텍스트 → 음성`·`음성 → 텍스트` 탭은 유한 TTS/STT 모델을, `실시간 음성` 탭은 realtime API 모델(대화·실시간 전사·번역)을 같은 모델 선택 방식으로 보여 준다. 실시간 세션이 연결된 동안과 마이크 녹음 중에는 다른 탭으로 전환하지 않는다. 예전 `/dashboard/chat/realtime` 주소는 `/dashboard/chat/audio?mode=realtime`으로 308 redirect한다.

새 채팅의 작성창은 최대48rem이며 초안이160자 이상 또는 명시적3줄 이상일 때만 본문과 같은80rem까지 확장한다. 초안을 짧게 줄이면 다시 좁아지고 기존 대화에서는80rem을 유지한다. 모바일에서는 내부 스크롤바를 제외한 가용 폭 안에 머문다. 밝은 테마는 기존 semantic 색상을 유지하며 canvas/sidebar/raised message의 표면 계층과 메시지·도구·프로젝트·선택 기록의 경계를 구분한다.

사이드바 프로젝트 목록·상세와 채팅 간 전환은 `page.state.chatWorkspacePath`를 사용하는 shallow history다. 같은 ChatPanel과 sidebar/transcript/editor를 유지하므로 선택된 대화로 돌아올 때 목록·메시지를 다시 읽거나 초안·스크롤·실행 연결을 초기화하지 않는다. 실제 다른 대화를 선택하면 해당 대화의 latest page를 읽고 기존 selection/identity fence를 적용한다. 직접 URL 진입과 browser back/forward를 지원하며 설정·Studio는 기존 일반 route를 유지한다.

프로젝트 화면에서 숨겨진 editor를0px로 측정하지 않으며 실제 폭·표시 복귀를 `ResizeObserver`로 감지해 textarea 높이를 다시 맞춘다. 높이 변화만으로 observer를 반복 실행하지 않고, compact drawer의 Escape는 실제로 열었던 현재 화면 trigger로 focus를 돌려준다.

이미지 Studio는 생성/수정 선택 없이 `이미지 만들기`로 요청한다. 첨부가 없으면 `/api/v1/chat/images/generations`에 제출하고, 첨부가 있으면 업로드된 `input_asset_id`와 사용자 `prompt`를 `/api/v1/chat/images/edits`에 함께 보낸다. 참고 이미지로 새 결과를 만드는 요청도 입력 이미지를 받는 `edits` 경로를 사용하며, 참고 생성/원본 수정의 의미는 이미지 모델이 프롬프트와 이미지를 보고 처리한다. 별도 분류 모델·키워드 heuristic·숨겨진 프롬프트 재작성은 없다. 아래의 명시적인 생성·편집 API 계약은 변경하지 않는다.

업로드 중이거나 실패한 첨부는 제출을 막고 미리보기를 유지한다. 모델 준비·입력 가격·provider 오류 뒤에도 첨부를 버리거나 `generations`로 자동 재시도하지 않는다. 사용자가 명시적으로 제거한 경우에만 이미지 없는 생성으로 전환하며 실제 입력 asset ID가 바뀌면 새 idempotency intent를 사용한다. 프로젝트 전환의 업로드·응답 격리와 기존 스타일 지시문·결과 조회·다운로드는 유지한다.

이미지 Studio의 스타일 썸네일은 provider 옵션이 아니다. 제출 `prompt` 끝에 화면에 표시한 `스타일: …` 지시문을 붙이고, 스타일 식별자도 idempotency fingerprint에 포함한다. 오디오 Studio의 TTS는 선택 모델 capability의 `available_voices`/`available_formats`만 노출하고, 응답 오디오 Blob을 object URL로 재생·다운로드한다. STT는 capability `available_timestamp_granularities`에 `segment`가 있을 때만 `timestamp_granularities: ["segment"]`를 보낸다. 응답 `segments`는 시간순·비중첩·범위를 다시 검사한 뒤 구간 표와 TXT/SRT로 내보내며, 요청한 timing이 빠진 응답은 실패로 처리하고 구간을 추정하지 않는다. Timing을 지원하지 않는 모델은 TXT만 제공한다. 브라우저 CSP는 이 재생에 `media-src 'self' blob:`만 허용한다.

제출 `style` 식별자는 갤러리 표시용 메타데이터이며 provider 옵션이 아니다. 공유는 기본 꺼짐이다. 요청 `share: true`는 완료한 결과를 같은 조직 도메인에 공유하며, 이후 소유자가 공유 상태를 바꿀 수 있다. Lumen의 `generate_image` 기본 제공 도구가 성공한 경우, 텍스트 채팅은 반환된 canonical 이미지 또는 이미지 파일을 현재 사용자의 세션으로 조회해 대화 내에 표시한다. 그 전까지는 run journal 이벤트만으로 대화에 진행 자리표시자를 표시한다: 승인 직후 `tool.call.started` 전에는 시작 대기, 호출 중에는 생성 중, `tool.call.completed`의 실패나 run의 실패·취소 뒤에는 움직임 없는 실패·취소 문구다. 진행률은 제공되지 않으므로 표시하지 않는다.

## Lumen 표준 프로젝트 권한

Native Lumen의 fresh Keystone core role·유효 할당과 실제 `oslo.policy` action이 정본입니다. `reader`는 본인/허용된 모델·asset·대화·실행·키 metadata를 조회하고, `member`·`manager`·`admin`은 해당 프로젝트에서 추론·미디어·도구 실행과 본인/허용된 대화·파일·agent·MCP·키의 생성·관리·삭제를 수행합니다. 별도 `lumen_*` 등급이나 `lumen-*` leaf IAM 역할을 배정할 필요가 없습니다. 기존 capability/action 이름은 API 내부 식별자이며 새 역할 배정 항목이 아닙니다.

BFF·UI는 native capability 결과를 사용하고 표시 역할 배열/`can_write`로 장애를 우회하지 않습니다. 현재 core role floor는 operator policy보다 먼저 적용하여 `@`로 reader의 mutation/paid inference를 허용하지 않습니다. Provider/model/pricing/quota 및 전역 통계 API는 project member와 별개인 genuine human system-admin 전용입니다. Original credential/issued-role-ID, API key scope, owner/private content와 frozen budget/approval/tool 권한은 각각 유지됩니다.


개인 API 키는 프로젝트에 묶이지 않고 발급 사용자에게 귀속됩니다. 서비스 키는 도메인 소유이며 발급자가 도메인을 떠나도 유지됩니다. 두 키 종류 모두 모델 조회·채팅·임베딩·이미지·오디오·실시간·의사결정의 허용된 모델 API만 호출할 수 있습니다. 사용량 조회, native 이미지·실시간 run, 배치·파일, 클라우드 도구, 대화 이력, 메모리 및 키 관리에는 사용할 수 없습니다. 클라이언트가 요청에 선언하고 직접 실행하는 도구(OpenAI `function`·`custom`·`local_shell`·`apply_patch`·`environment.type: "local"`인 `shell`, Anthropic custom·`bash_*`·`text_editor_*`·`memory_*`, Gemini `functionDeclarations`)는 허용되며 Lumen은 도구 호출만 반환하고 실행하지 않습니다. 따라서 Codex CLI와 Claude Code는 개인 키로 동작합니다. 웹 검색·파일 검색·코드 실행·컴퓨터 사용·이미지 생성·MCP 같은 서버/호스팅 도구는 모든 키에서 크레딧 예약 전에 `403 server_tool_not_allowed_for_key`로 거부됩니다([도구 호출](../lumen-sdk.md#도구-호출)). 개인 키 발급 화면은 `GET /api/v1/chat/api-keys/issuance-policy`, 서비스 키 발급 화면은 `GET /api/v1/chat/service-keys/issuance-policy`의 `allowed_scopes`만 표시하며 별도 scope 목록을 두지 않습니다. 서비스 키 정책은 매니저 본인의 프로젝트 역할과 무관하게 서비스 키 발급이 허용하는 scope를 반환합니다. 개인 키의 발급 및 관리에는 계속 native keys action이 필요합니다. 서비스 키는 현재 도메인 매니저만 관리할 수 있습니다.

`GET /api/v1/chat/api-keys`와 `GET /api/v1/chat/service-keys`의 각 항목에는 Lumen이 제공하는 다음 선택 필드가 포함됩니다.

| 필드 | 형식 | 의미 |
| --- | --- | --- |
| `created_domain_id` | `string \| null` | 키 발급 당시 선택한 프로젝트의 Keystone 도메인 ID. 발급 도메인을 알 수 없는 기존 개인 키는 `null`. |
| `created_domain_name` | `string \| null` | 해당 도메인의 표시 이름. 도메인을 알 수 없거나 현재 이름을 조회할 수 없으면 `null`. 서비스 키는 소유 도메인의 이름. |

도메인 매니저용 서비스 키 목록은 `created_by_user_name`(표시 이름을 조회할 수 없으면 `null`)을 추가로 제공한다. `GET /api/v1/chat/service-keys/member-keys`는 현재 도메인을 소속 도메인으로 둔 구성원의 개인 키 공개 metadata 배열을 반환한다. 각 항목에는 `owner_user_id`와 `owner_user_name`(표시 이름을 조회할 수 없으면 `null`)이 포함된다. 평문 키는 반환하지 않으며 이 경로의 쓰기 메서드는 지원하지 않는다.

개인 키 목록은 현재 프로젝트나 도메인으로 필터링하지 않습니다. 채팅 설정에서 이름이 없으면 ID의 앞 8자를 표시하며, ID가 없으면 생성 도메인 정보를 알 수 없다고 표시합니다. 서비스 키는 기존 `owner_domain_id`를 사용합니다. 이전 Lumen에서는 두 선택 필드가 생략될 수 있습니다.

동일 user/project의 token 갱신·권한 확인 pending/error 동안 Studio는 입력·이미 표시한 결과 Blob을 메모리에 유지하되 미리보기/다운로드·새 액션을 숨기거나 차단합니다. 현재 권한이 복구되면 같은 Blob을 다시 보여 줍니다. 확인 중 완료한 새 응답은 게시하지 않으며 같은 입력의 명시적 재요청은 기존 idempotency intent를 재사용합니다. Native 사용 capability의 확정 회수와 user/project 전환은 해당 결과·요청·object URL을 폐기합니다.


---

## 인증 방식

### 1. 사용자 세션 인증 (Browser BFF Routes)
웹 프론트엔드의 모든 `/api/v1/chat/*` 엔드포인트 요청은 사용자의 세션 토큰 인증이 필수입니다.

| 헤더 | 설명 |
|------|------|
| `Authorization` | `Bearer <access_token>` (로그인 응답의 access JWT) |
| `X-Project-Id` | (선택) 프로젝트 UUID — 생략 시 토큰의 기본 프로젝트 사용 |

### 2. 쿠키 기반 인증 콜백 (OAuth Callback)
`GET /api/v1/chat/mcp-oauth/callback` 경로의 브라우저 리다이렉트 콜백은 Bearer 토큰 없이 상태 쿠키(`Cookie`)를 보존하여 Lumen 상위 경로로 전달합니다.

### 3. 워크로드 인증 (Delegated MCP Control-Plane Bridge)
Lumen 워크로드가 Afterglow의 MCP 제어면을 호출하는 `/api/v1/mcp/lumen/*` 경로는 워크로드 전용 공유 비밀문자열로 인증합니다.

| 헤더 | 설명 |
|------|------|
| `Authorization` | `Bearer <LUMEN_MCP_SERVICE_TOKEN>` |

---

## 주요 프록시 엔드포인트

Afterglow 백엔드는 대부분의 `/api/v1/chat/{path}` 요청을 내부 Lumen 서비스 URL의 `/v1/{path}` 경로로 위임한다. `models`, `images/generations`, `images/edits`, `audio/speech`, `audio/transcriptions`, `embeddings`, `decisions`는 각각 `/v1/chat/...` 경로로 명시적으로 매핑한다. 요청 본문과 콘텐츠 유형을 보존하고, SSE 및 바이너리 응답을 재인코딩하지 않고 스트리밍한다. Provider/admin metadata와 embedding/decision input/output은 no-store다. Realtime admission/WS만 별도 scoped ticket route가 소유한다.

| 메서드 · 경로 | 상위 위임 경로 | 설명 |
|--------------|----------------|------|
| `GET /api/v1/chat/models` | `/v1/chat/models` | 사용 가능한 LLM 모델 목록 조회. `reasoning_none_supported`가 true인 모델에만 추론 강도 "없음"(`reasoning_effort="none"`)을 노출한다. Lumen은 그 밖의 모델에서 `none`을 422로 거부하며, 값이 없으면(구버전 Lumen) 숨긴다. 텍스트 모델의 `domain_billing: {ready, reason_code}`(`pricing_unavailable`·`output_budget_unenforced`·`context_limit_unknown`)이 `ready: false`이면 대시보드 선택기는 사유와 함께 비활성으로 표시하고 자동 선택하지 않는다. 필드가 없으면(구버전 Lumen) 준비된 것으로 취급하며, Lumen의 422 `domain_billing (<reason>)` 거부도 같은 사유로 표시한다 |
| `POST /api/v1/chat/images/generations`, `/images/edits` | `/v1/chat/images/generations`, `/edits` | durable image run 접수. 두 경로 모두 JSON `prompt`와 UUID `Idempotency-Key` 필수. `generations`는 입력 이미지를 받지 않고, `edits`는 소유한 scanned `input_asset_id`를 요구한다 |
| `GET /api/v1/chat/images/gallery` | `/v1/chat/images/gallery` | `view=shared` 또는 `view=mine`, `limit=1..50`, `before`(이전 응답의 opaque `next`), 결과 `{items, next}`. 새 작업 우선, 공유는 현재 조직 도메인, 내 이미지는 현재 프로젝트의 본인 완료 작업. `native:runs:read` |
| `GET /api/v1/chat/images/gallery/{run_id}/assets/{asset_id}` | `/v1/chat/images/gallery/{run_id}/assets/{asset_id}` | 현재 사용자가 조회할 수 있는 갤러리 작업의 출력 이미지 바이트만 스트리밍. 접근할 수 없는 경우 404. `variant=thumb`(512px)·`preview`(1600px)는 Lumen의 WebP 변형이며 그대로 전달한다. `If-None-Match`를 전달하고(자산 다운로드 `assets/{asset_id}/download`도 동일), 상위가 `private`로 표시한 200/304만 `Cache-Control`·`ETag`·`Vary`를 유지하며 그 밖은 `no-store`. `native:runs:read` |
| `PUT /api/v1/chat/images/runs/{run_id}/share` | `/v1/chat/images/runs/{run_id}/share` | `{ "shared": true }` 또는 `{ "shared": false }`. 현재 프로젝트에서 본인이 완료한 이미지 작업만 변경하고 갱신된 gallery item을 반환. `native:images:write` |
| `POST /api/v1/chat/audio/speech` | `/v1/chat/audio/speech` | 음성 생성 요청을 전달하고 오디오 응답 바이트와 Content-Type을 보존 |
| `POST /api/v1/chat/audio/transcriptions` | `/v1/chat/audio/transcriptions` | 저장된 오디오 asset ID와 선택 `language`·`prompt`, capability가 광고할 때만 `timestamp_granularities: ["segment"]`를 담은 JSON 전사 요청을 전달하고 응답 바이트와 Content-Type을 보존. 응답은 `{text}` 또는 timing 요청 시 `{text, segments:[{start,end,text}]}` |
| `GET /api/v1/chat/models?model_kind=embedding` | `/v1/chat/models?model_kind=embedding` | 사용자에게 허용된 embedding model과 `embeddings` readiness gate 조회 |
| `GET /api/v1/chat/capabilities?model_id={id}&model_kind=embedding` | `/v1/chat/capabilities?...` | 선택 모델의 최대/기본 vector 차원·입력 제한·차원 축소 지원 조회 |
| `POST /api/v1/chat/embeddings` | `/v1/chat/embeddings` | Keystone 세션으로 1–16개 텍스트를 임베딩; provider key는 브라우저에 전달하지 않으며 응답은 no-store |
| `GET /api/v1/chat/models?model_kind=decision` | `/v1/chat/models?model_kind=decision` | 접근 가능한 decision 전용 모델 목록 및 비용 추정용 유효 입력 토큰 단가(`effective_input_price_per_million`) 조회 |
| `GET /api/v1/chat/capabilities?model_id={id}&model_kind=decision` | `/v1/chat/capabilities?...` | 등록된 decision 모델의 readiness 확인 |
| `POST /api/v1/chat/decisions` | `/v1/chat/decisions` | 등록 text 모델의 `decisions` capability 또는 Gemini decision 모델로 구조화된 질문을 실행한다. 세션/현재 프로젝트를 전달하고 대화 내용을 저장하지 않으며 no-store를 적용한다. 다른 HTTP method는 405, 본문 20 MiB 초과는 413 |
| `POST /api/v1/chat/realtime/sessions` | `/v1/chat/realtime/sessions` | 인증된 current user/project로 Lumen session을 접수하고 60초 one-use browser ticket만 반환 |
| `WS /api/v1/chat/realtime/ws?ticket=<opaque>` | `WS /v1/chat/realtime/sessions/{session_id}/ws` | 동일 origin 정책과 한 번 쓰는 browser ticket 검사 후 Lumen connect token을 internal 헤더로 전달. Provider key는 브라우저에 미노출 |
| `GET /api/v1/chat/conversations` | `/v1/conversations` | 대화 목록 조회 |
| `POST /api/v1/chat/conversations` | `/v1/conversations` | 신규 대화 생성 |
| `GET /api/v1/chat/conversations/{id}/messages?anchor=latest\|first&limit=40` | `/v1/conversations/{id}/messages` | active-path message page; opaque `before_cursor`/`after_cursor`를 후속 `cursor` query로 그대로 전달 |
| `PATCH /api/v1/chat/conversations/{id}/active-leaf` | `/v1/conversations/{id}/active-leaf` | sibling message ID와 `descend=true`로 selected branch의 newest descendant까지 활성 경로 전환 |
| `POST /api/v1/chat/conversations/{id}/completions` | `/v1/conversations/{id}/completions` | 실행을 접수하고 `202` run descriptor 반환; 이후 events URL로 SSE 구독 |
| `POST /api/v1/chat/conversations/{id}/context-preview` | `/v1/conversations/{id}/context-preview` | 현재 모델·기능·작성 중 입력까지 반영한 context token 예산과 압축 권고를 읽기 전용으로 계산 |
| `POST /api/v1/chat/conversations/{id}/compactions` | `/v1/conversations/{id}/compactions` | `expected_context_revision`과 `Idempotency-Key`로 수동 압축 run을 접수하고 `202` descriptor 반환 |
| `GET /api/v1/chat/temp-threads/{id}?run_limit=40` | `/v1/temp-threads/{id}` | 현재 owner/project의 유효 임시 대화와 bounded 실행 이력 검사; `run_after/run_revision/run_include`를 그대로 native에 전달하며 stale continuation은409 |
| `POST /api/v1/chat/temp-threads/{id}/context-preview` | `/v1/temp-threads/{id}/context-preview` | 임시 대화의 context 예산을 저장 대화와 같은 규칙으로 계산 |
| `POST /api/v1/chat/temp-threads/{id}/compactions` | `/v1/temp-threads/{id}/compactions` | 임시 대화의 수동 압축 run 접수; thread 만료 시 checkpoint도 함께 삭제 |
| `GET /api/v1/chat/runs/{run_id}/events` | `/v1/runs/{run_id}/events` | 실시간 실행 이벤트 스트림 (SSE 스트리밍) |
| `POST /api/v1/chat/runs/{run_id}/cancel` | `/v1/runs/{run_id}/cancel` | 실행 중인 에이전트 중단 |
| `POST /api/v1/chat/runs/{run_id}/approvals/{call_id}` | `/v1/runs/{run_id}/approvals/{call_id}` | 사용자 승인/거절 상태 제출 |
| `GET /api/v1/chat/usage` | `/v1/usage` | 호출자 본인 사용량(개인 지갑·도메인 풀 등 모든 결제 주체, `view`·`by_payer` 포함, 한도는 본인 월간 한도). 모든 보기에 현재 도메인의 `domain_pool`(`exists`·`funded`·잔액·예약·월 사용량·유효 월 한도, 무제한이면 `null`; 풀이 없으면 `exists:false`)이 포함되어 구성원 누구나 풀 집계를 본다. `scope=domain`은 live 도메인 매니저만 도메인 풀 사용량과 풀 잔액·예약·월간 사용량/한도를 받고 그 외는 403 `domain_manager_required` |
| `GET /api/v1/chat/usage/timeseries` | `/v1/usage/timeseries` | `bucket`·`range`·`group_by=source|model|api_key`·선택 `scope=domain`; 항목마다 `credited_cost_by_payer`, domain 키 이름·접두사 마스킹 |
| `GET /api/v1/chat/usage/models` | `/v1/usage/models` | 선택 기간의 모델별 토큰·요청·크레딧 합계, 시스템 사용 제외, 선택 `scope=domain` |
| `GET /api/v1/chat/usage/records` | `/v1/usage/records` | 사용 기록 페이지(`limit`·`before_id`·`source`·선택 `scope=domain`); 행마다 `billing_scope`, 도메인 보기에서 다른 구성원 ID는 `null`. 모든 usage 응답은 `no-store` |
| `GET /api/v1/chat/usage/rates` | `/v1/usage/rates` | 호출 속도와 한도(`window=hour\|day\|month`, 선택 `scope=domain`·`api_key_id`·`model`). 지난 1분·60분·24시간의 요청·거부·오류·토큰, 최고 RPM·TPM, 빈 구간을 0으로 채운 시계열, 모델별 합계, 크레딧 한도(`limits`)와 제공자 한도 관측값(`provider_limits`)을 반환한다. 권한과 마스킹은 다른 usage 경로와 같다. 이 경로가 없는 이전 Lumen의 404는 그대로 전달되며 대시보드는 화면을 숨긴다 |
| `GET/POST /api/v1/chat/api-keys` | `/v1/api-keys` | 개인 키 목록·발급. 프로젝트 선택 없음 |
| `GET /api/v1/chat/api-keys/issuance-policy` | `/v1/api-keys/issuance-policy` | 허용된 모델 scope와 사용자 한도 |
| `DELETE /api/v1/chat/api-keys/{id}` | `/v1/api-keys/{id}` | 본인 개인 키 폐기 |
| `PATCH /api/v1/chat/api-keys/{id}` | `/v1/api-keys/{id}` | 본인 API 키 이름 변경 |
| `PATCH /api/v1/chat/api-keys/{id}/limits` | `/v1/api-keys/{id}/limits` | 본인 API 키의 월·주간 크레딧 한도 설정(`null`은 해제) |
| `GET/POST /api/v1/chat/service-keys` | `/v1/service-keys` | 현재 도메인 매니저: 서비스 키 목록·발급 |
| `GET /api/v1/chat/service-keys/issuance-policy` | `/v1/service-keys/issuance-policy` | 현재 도메인 매니저: 서비스 키 발급 가능 scope `{allowed_scopes}` |
| `GET /api/v1/chat/service-keys/member-keys` | `/v1/service-keys/member-keys` | 현재 도메인 매니저: 구성원 개인 키의 읽기 전용 metadata |
| `DELETE /api/v1/chat/service-keys/{id}` | `/v1/service-keys/{id}` | 현재 도메인 매니저: 서비스 키 폐기 |
| `GET/PATCH /api/v1/chat/domain-pool` | `/v1/domain-pool` | 현재 도메인 매니저: 선불 잔액, 예약, 월간 사용량·한도·상한 조회; `manager_monthly_limit_credits` 변경 |
| `GET /api/v1/chat/admin/stats/user-usage` | `/v1/admin/stats/user-usage` | 시스템 관리자: 필터 없이 이번 달(또는 `7d`·`30d`·`90d`) 상위 사용자·서비스 키의 토큰·요청·대화·크레딧·월/주 한도와 사용량. `domain_id`, `sort=cost\|tokens\|requests`, `limit`, `offset` 지원 |
| `GET /api/v1/chat/admin/stats/domain-usage` | `/v1/admin/stats/domain-usage` | 시스템 관리자: 사용량이 있거나 선불 풀이 있는 모든 도메인의 사용량·활성 사용자/서비스 키·풀 |
| `GET /api/v1/chat/admin/domain-pools` | `/v1/admin/domain-pools` | 시스템 관리자: 도메인 크레딧 풀 목록 |
| `PATCH /api/v1/chat/admin/domain-pools/{domain_id}` | `/v1/admin/domain-pools/{domain_id}` | 시스템 관리자: `admin_ceiling_credits`·`is_active` 변경 |
| `POST /api/v1/chat/admin/domain-pools/{domain_id}/topups` | `/v1/admin/domain-pools/{domain_id}/topups` | 시스템 관리자: `amount_credits`, 선택 `note`, 필수 `Idempotency-Key`로 충전 |
| `GET /api/v1/chat/admin/domain-pools/{domain_id}/topups/{idempotency_key}` | `/v1/admin/domain-pools/{domain_id}/topups/{idempotency_key}` | 시스템 관리자: 그 키의 충전 원장 조회. `{found: true, entry}` 또는 `{found: false, entry: null}`(404 아님). 키는 `[A-Za-z0-9_-]{1,120}`만 전달 |
| `GET /api/v1/chat/admin/service-keys` | `/v1/admin/service-keys` | 시스템 관리자: 서비스 키 metadata. `owner_domain_id`·`before_id`·`limit` 지원 |
| `GET /api/v1/chat/admin/quotas` | `/v1/admin/quotas` | 관리자: 시스템 기본 월 한도·credit 환산 정책·사용자별 상속/override와 현재 사용량 목록 |
| `PUT /api/v1/chat/admin/quotas/defaults` | `/v1/admin/quotas/defaults` | 관리자: 시스템 전체 기본 월 한도 설정(`null`은 무제한) |
| `PUT /api/v1/chat/admin/quotas/{user_id}` | `/v1/admin/quotas/{user_id}` | 관리자: 사용자 개인 월·주간 override 설정(`null`은 명시적 무제한) |
| `DELETE /api/v1/chat/admin/quotas/{user_id}` | `/v1/admin/quotas/{user_id}` | 관리자: 개인 override를 지우고 시스템 기본값 상속으로 복원 |
| `GET /api/v1/chat/admin/stats` | `/v1/admin/stats` | 관리자: 선택 project-domain/project의 전체·모델·월·사용자·API key 통계 |
| `GET /api/v1/chat/admin/stats/users` | `/v1/admin/stats/users` | 관리자: 동일 교집합의 사용자 집계, limit/offset 적용 |
| `GET /api/v1/chat/admin/stats/timeseries` | `/v1/admin/stats/timeseries` | 관리자: 동일 교집합의 버킷 시계열 |
| `GET /api/v1/chat/admin/stats/users/{user_id}` | `/v1/admin/stats/users/{user_id}` | 관리자: 기간·모델·web/API source·timestamp/token/cost별 사용자 usage ledger |
| `GET /api/v1/chat/admin/models` | `/v1/admin/models` | 관리자: 등록 모델과 수동/유효 입력·출력/캐시 가격, `provider_family`, `price_origin`, `catalog_version`, `catalog_entry` 조회. 기존 `cache_read_price_per_million`, `cache_write_price_per_million`, `cache_write_1h_price_per_million` slot 이름은 유지하며 native cache TTL은 catalog 출처를 따른다 |
| `GET /api/v1/chat/admin/models/native-catalog?provider_type=openai` | `/v1/admin/models/native-catalog?...` | 현재 system-admin 전용 읽기 전용 bundled catalog. `schema_version`, `catalog_version`, provider별 모델·단가·공식 출처·검증일을 반환한다. 다른 HTTP method는405 |
| `POST /api/v1/chat/admin/models` | `/v1/admin/models` | 관리자: 모델 등록. Native는 저장 수동 단가가 없으면 공시 catalog 가격을 따르고, custom base의 호환 API는 관리자가 모델·필수 수동 단가를 제공해야 한다 |
| `PATCH /api/v1/chat/admin/models/{model_id}` | `/v1/admin/models/{model_id}` | 관리자: 가격·활성 상태·모델 표시 `sort_order` 변경. 가격 수정은 바뀐 key만 보내며, `null`은 해당 수동 단가 해제, key 생략은 기존 값 유지다. Native 모델의 공시 가격 따르기는 저장된 단가 override를 명시적으로 해제한다 |
| `POST /api/v1/chat/admin/models/reorder` | `/v1/admin/models/reorder` | 관리자: 프로바이더 내 모델 카탈로그 순서 일괄 원자적 변경. `{provider_id, expected_model_ids, model_ids}`를 전달하며, 현재 순서 대조 후 한 트랜잭션 안에서 `0..n-1`로 rank만 정규화한다 |
| `PATCH /api/v1/chat/admin/providers/{provider_id}` | `/v1/admin/providers/{provider_id}` | 관리자: 표시 `name`, API 선택자 `api_provider`, 표시 `sort_order` 및 별도 credential 설정 변경. 표시 설정 화면은 이름·선택자·순서만 보낸다 |
| `GET /api/v1/chat/admin/providers/billing` | `/v1/admin/providers/billing` | 관리자: 모든 configured provider의 Lumen 귀속 일·주·월·누적 request/token/raw USD cost, OpenAI/Anthropic 공식 조직 report, OpenRouter/DeepSeek live 잔액/한도, 공식 console URL을 한 번에 조회 |
| `POST /api/v1/chat/claude-gateway/authorize` | `/v1/claude-gateway/authorize` | authenticated current user/project가 8자리 Claude Code device user code를 approve/deny |
| `GET /api/v1/chat/mcp-oauth/callback` | `/v1/mcp-oauth/callback` | MCP OAuth 브라우저 콜백 전달 |

### Native catalog와 의사결정 입력

지원 native 종류는 OpenAI·Anthropic·Gemini·Perplexity다. 기존 OpenAI/Anthropic 구독 인증을 유지하고, 타사 제품은 OpenAI/Anthropic protocol과 custom base를 명시한 호환 API로 등록한다. 호환 API는 native catalog의 모델·가격·기능을 상속하지 않는다. `provider_family`, `price_origin`, `catalog_version`, `catalog_entry`는 Lumen의 유효 응답을 표시하며 브라우저가 모델명으로 추정하지 않는다. 과거 `price_source`는 provenance일 뿐 현재 가격의 권위가 아니다.

기존 `/admin/models/pricing/models-dev/providers`, `/providers/{id}`, `/import`는 BFF에서도404로 거부하며 upstream으로 전달하지 않는다. Native catalog는 읽기 전용이고 변경은 Lumen source의 공식 자료 검토·catalog 갱신 절차를 따른다.

카탈로그 provider 그룹은 처음에 접혀 있으며 ID/표시 이름·모델 종류로 필터링합니다. 펼친 그룹의 현재 페이지만 실제 모델 내용을 렌더링하고, preview/deprecated 상태를 별도 badge로 표시합니다. 기본/장기 문맥 token 단가는 USD/1M token 표에서 입력·출력·캐시 읽기·TTL별 쓰기를 비교하며, 미디어 단가와 embedding 차원도 이름 있는 항목으로 표시합니다. 관리자 화면은 원시 JSON을 노출하지 않습니다.

Embedding Studio는 native capability의 `default_dimensions`, `supports_dimensions`, `min_dimensions`, `max_dimensions`, `allowed_dimensions`를 그대로 사용합니다. 공시 범위는 숫자 입력의 경계가 되고, 명시적인 유한 allowed 목록이 있을 때만 선택 목록으로 제한합니다. 권장 차원 몇 개를 임의의 전체 allowed 목록으로 추정하지 않으며, 입력을 비우면 공급자 기본값을 사용합니다. 차원 metadata가 없으면 사용자 지정 차원을 허용하지 않습니다.

OpenAI 의사결정 요청은 등록 `model` 이름, shared `input`, 1–400개 `questions`를 전송한다. 질문 종류는 predicate, choice(고유 value·설명 2–255개), score(label·설명 level 2–10개)이며 선택한 name은 요청 안에서 고유해야 한다. Shared 입력은 text, JSON, http(s) 이미지 URL 또는 로컬 이미지 data URL이다. Studio는 로컬 이미지 4 MiB·직렬화 요청 8 MiB로 제한하며 JSON은 compact 256 KiB·깊이 32·값 10,000개까지 검사한다. OpenAI Lumen 경로의 raw body 상한은 16 MiB이며 URL 이미지를 Afterglow/Lumen이 직접 가져오지 않는다.

OpenAI 응답은 predicate 확률, choice와 각 후보 확률·confidence, score와 level 확률 또는 refusal, 실제 `usage`, `cost_usd`와 usage-log identity를 반환한다. 두 provider 모두 브라우저가 입력·답을 저장하거나 mutation을 자동 재전송하지 않는다. 최종 인가·가격·quota는 Lumen이 확인한다. 튜토리얼 응답·catalog는 합성이며 운영 provider 검증이 아니다.

#### Gemini Decision 1

Studio는 선택 모델의 `provider_type="gemini"`와 `model_kind="decision"` 또는 `capabilities.decisions=true`를 확인한 뒤 Gemini 편집기를 표시한다. 등록 모델을 `lumen/{provider_id}/{model_id}`로 정확히 선택하며, Lumen이 반환하는 `model`은 등록 이름이다. 예시:

```json
{
  "model": "lumen/14/19",
  "input": [
    {"type": "text", "text": "The mug arrived cracked."}
  ],
  "questions": {
    "damaged": {"type": "noul", "instructions": "Did the mug arrive damaged?"}
  }
}
```

- JSON 객체·배열은 최대 100단계로 검사하고 정밀도를 유지하도록 원문을 별도 텍스트 블록으로 그대로 보낸다. 이미지 첨부는 `{"type":"image","data":"<base64>","mime_type":"image/png","resolution":"low"}` 형태다. PNG·JPEG·WebP·HEIC·HEIF·GIF·BMP·TIFF, `low|medium|high|ultra_high` 또는 생략(공급자 기본값)을 지원한다. 브라우저가 MIME을 제공하지 않는 HEIC/HEIF 파일은 확장자를 사용한다.
- 질문 키는 `[A-Za-z0-9_-]{1,64}`에 맞는 고유 키를 1–1,000개 쓴다. `noul`은 선택적으로 `criteria.true_description`과 `criteria.false_description`을 보낸다. `choice`는 키→설명 맵(2–255개, 빈 설명 허용), `score`는 낮은 순서부터 비어 있지 않은 설명 배열(2–255개)을 보낸다.
- Gemini 응답은 `{model, answers, usage}`이며 `answers`는 질문 키에 대응하는 `noul|choice|score` 결과와 confidence를 포함한다. Choice와 score는 확률 맵을, score는 수준별 설명 `legend`도 제공한다. 명세 예시는 [Google Decisions API](https://aistudio.google.com/docs/decisions-api)를 참고한다.
- 브라우저와 BFF는 인코딩을 포함한 전체 JSON 본문을 20 MiB로 제한하며 BFF는 초과 시 Lumen에 보내지 않고 413을 반환한다. 현재 오디오·동영상·PDF는 422 `decision_input_modality_unsupported`다. 400 안전 차단은 허용된 코드만 전달하며 공급자의 원문은 표시하지 않는다.
- BFF는 `Content-Length`만으로 초과가 확정되면 본문을 읽지 않고 413을 반환한다. 그 외에는 Lumen의 `lumen-chat_user` 권한을 확인한 다음 스트림의 실제 바이트 수를 제한한다. 두 공급자 모두 BFF에서 125초의 upstream 읽기 타임아웃과 브라우저의 150초 요청 기한을 적용하며, 취소·기한 만료 후 자동 재전송하지 않는다. Gemini capability 조회가 422이면 Studio에서 Lumen 업데이트를 안내한다.
- Gemini 정산에는 입력 토큰만 사용한다. Studio는 `usage.total_input_tokens`와 모델 목록의 `effective_input_price_per_million`으로 USD 비용을 추정하며, 원장 청구로 표시하지 않는다. 레지스트리 `decision` 모델은 네이티브 Gemini에만 등록하며 출력·캐시·미디어 단가가 없다.

### 통계의 독립 도메인·프로젝트 조건

위 네 `/admin/stats` 경로는 선택 `domain_id`와 `project_id`를 AND 조건으로 받습니다. 도메인은 **프로젝트 소유 도메인**이며 사용자 identity home이 아닙니다. Native Lumen이 fresh Keystone 프로젝트 UUID 집합을 만들고 모든 SQL aggregate·project option·사용자 offset/ledger cursor 이전에 적용합니다. 불일치 교집합은 빈 결과이고 디렉터리 실패를 전역 결과로 대체하지 않습니다. 사용자/대화 수는 도메인 전체에서 distinct이며 프로젝트별 집계의 합이 아닙니다.

관리자 통계 화면은 이 독립 project-domain picker를 사용합니다. 기존 chat quota 화면의 필수 identity-domain은 사용자 관리 경계이므로 그 사용자 quota 상세의 account-wide usage를 project-domain으로 임의 축소하지 않습니다. 기존 `/admin/quotas` 정책·사용자 quota 의미와 native `require_admin`은 유지합니다. 이 계약에는 BFF뿐 아니라 대응 native Lumen source의 동시 반영이 필요하며 현재 운영 배포 수용을 의미하지 않습니다.

### 프로바이더 표시 설정·등록 모델 필터·순서

관리자 Lumen의 기본 `/admin/chat` 진입은 **프로바이더 설정**입니다. `/admin/chat/models`는 등록 inventory와 `모델 추가` button을 기본 표시하고, button을 누른 뒤에만 별도 창의 provider·`프로바이더에서 찾기`/`직접 입력`·종류/가격 입력이 나타납니다. 발견한 모델은 항목별로 선택하고 같은 창의 review에서 이름·표시명·종류·독립 text/media/cache 단가를 검토해 등록합니다. 생성 창의 provider와 등록 목록 filter는 독립이고 nested review modal은 없습니다. Close/provider/method/scope 전환의 늦은 응답을 버리며 결과 불명인 등록은 같은 actor/scope에서 이름을 다시 입력하거나 창을 재열어도 자동 재전송하지 않습니다. Fresh inventory의 부재만으로 원 요청 실패를 확정하지 않습니다.

관리자 `/admin/chat`의 **표시 설정 수정**은 표시 이름 `name`, 외부 요청의 `provider` 값인 `api_provider`, 프로바이더 표시 `sort_order`를 편집한다. `provider_type`은 실제 연결 방식이며 별개다. 예를 들어 NVIDIA NIM을 `name="NVIDIA"`, `api_provider="nvidia"`로 바꿔도 OpenAI-compatible `provider_type="openai"`, API Base, 인증 방식, 저장된 키 및 ID는 그대로 유지된다. 선택자를 바꾸면 이전 값은 해당 프로바이더와 더 이상 일치하지 않으므로 외부 클라이언트의 body `provider`/`X-Lumen-Provider`도 새 값으로 바꾼다. 이전 값의 alias는 만들지 않는다.

`api_provider`는 소문자 영문자로 시작하는 1~40자의 영문 소문자·숫자·`_`·`-` 식별자다. 표시 이름은 공백만일 수 없으며 `sort_order`는 `0..2147483647`의 정수다. 작은 값이 먼저, 같은 프로바이더 순서는 provider ID, 같은 모델 순서는 model ID가 먼저다. 변경 실패 시 편집 draft를 유지하고, 성공 시 서버 목록을 다시 읽고 기존 credential-free 모델 무효화 신호로 사용자 선택창을 갱신한다. 진행 중인 run이 사용하는 설정은 기존 mutation fence에 따라 409를 반환할 수 있다.

관리자 `/admin/chat/models`는 등록된 모델이 있는 AI 프로바이더별 탭을 표시하고, 각 탭에서 모델 종류 칩을 여러 개 선택해 필터링한다. 프로바이더·종류 변경 시 선택 상태를 비우며 전체 선택·선택 삭제는 현재 보이는 모델만 대상으로 한다. 순서 조정은 같은 프로바이더·종류의 모델 안에서만 가능하고, 다른 종류의 모델 순위 슬롯은 보존한다. 모델 카드는 전체 영역을 위·아래로 끌어 순서를 바꾸며, 위/아래 이동 버튼으로 키보드·터치 조작도 지원한다. 순서 변경은 `POST /api/v1/chat/admin/models/reorder`로 저장되어 가격·기능·활성·제목 요약 설정을 덮어쓰지 않고 rank만 단일 트랜잭션으로 원자 변경한다. 표시 순서는 실행에 영향을 주지 않으므로 진행 중인 채팅 run이 있어도 변경할 수 있다. 다른 사용자의 변경으로 기대 순서나 목록이 달라진 경우에만 409를 반환하고 목록을 최신화한다.

Lumen migration `021-provider-identity-catalog-order`를 먼저 적용한 API/worker가 필요하다. 기존 `api_provider`는 `provider_type`, 두 표시 순서는 0으로 backfill하며 기존 중복 선택자는 보존한다. `/api/v1/chat/models`는 `provider_id`, `provider_type`, `provider_sort_order`, `sort_order`와 공개 선택자를 반환하고 `(provider_sort_order, provider_id, sort_order, id)` 순으로 정렬한다. 사용자 선택창은 이 순서를 그대로 유지하고 mutable 표시 이름 대신 provider ID로 필터를 고정한다. 표시 순서로 실행 endpoint를 선택하지 않으며 한 공개 model/selector가 여러 provider에 일치하면 409로 거부한다.

### 모델 종류 수정과 종류별 필터

수동 등록은 `model_kind=text|image|tts|stt|realtime|embedding`를 항상 명시합니다. 후보·등록 목록의 종류 필터는 저장된 종류를 사용하며 이름·이미지 입력 단가로 재분류하지 않습니다. Embedding은 직접 OpenAI/Gemini API-key route만 등록할 수 있고 input-token 가격만 사용합니다(출력 토큰 단가와 media reservation 불필요). 등록 카드의 **모델 종류 수정**은 기존 `PATCH /api/v1/chat/admin/models/{model_id}`에 종류와 `is_active=false`를 함께 보냅니다. 모델 ID, 텍스트·공유 token 단가는 보존하고 이전 종류 전용 media 단가와 미디어에서 지원하지 않는 cache-write는 명시적으로 제거합니다. 새 종류의 가격과 실행 경로 검토 뒤 재활성화는 별도입니다. 제목 요약·메모리 지정 모델은 먼저 지정을 해제해야 미디어로 변경할 수 있으며 active-run mutation fence도 유지됩니다. 운영 데이터의 자동 일괄 재분류는 하지 않습니다.

Image model inventory uses Lumen's effective `media_pricing` and `price_origin` (`native_catalog` for catalog defaults). Catalog rates never prefill administrator overrides. Availability and credential/pricing/asset gates remain separate from the price source. Chat uses the declared `reasoning_options` and explicit `reasoning_none_supported` flag, so GPT‑6.2 Sol/Astra do not offer an explicit `none` effort.

### 여러 provider 키와 명시적 연결 검사

Account-capable native provider의 **계정·인증 정보 관리**에서 같은 provider account 아래 여러 키를 추가·수정·비활성화할 수 있습니다. 선택 정책·model/operation 제한과 credential generation은 Lumen이 소유합니다. 키의 저장 여부는 실제 연결 성공과 별개입니다.

API 키 풀은 계정별로 키 이름·마스킹된 접두사(`key_hint`)·상태·이번 달 원장 사용량·최근 사용을 표시합니다. 구형 Lumen, 환경 변수 키, 구독 인증에는 키 미리보기가 없습니다. 순서 버튼은 계정 목록 또는 한 계정의 키 목록 안에서 우선순위를 연속 값으로 저장합니다. 가중치 전략에서는 계정과 키의 가중치를 직접 편집할 수 있습니다. 제한, 등록일, 누적 사용량, 연결 설정과 중계 기록은 **상세**에서 확인합니다.

현재 UI는 pool 진입을 single-key legacy 화면으로 대체하지 않습니다. Native account API가 없는0.6.9 등의 runtime은 명시적인 미지원/조회 실패를 표시하며 키를 임시 local 상태로 관리하거나 provider 단일 key로 덮어쓰지 않습니다. Matching native schema/API/worker/converter cutover는 [별도 배포 선행 조건](../deployment.md#lumen-provider-account-cutover-unpublished-source)이며 이 source UI 변경은 배포 승인이 아닙니다.

`POST /api/v1/chat/admin/providers/{provider_id}/accounts/{account_id}/credentials/{credential_id}/probe`는 `{model_id, generation}`을 받아 해당 키 하나로 활성 text 모델에 32-token/30초 한도의 단일 요청을 보냅니다. 지원 metadata가 명시되면 JSON `{"response":"pong"}`을 요구하고, 미지원이면 전송 전에 일반 ping을 선택해 정상 비어 있지 않은 응답을 확인합니다. 전송 뒤 format 재시도·키 fallback은 없고 raw 응답·secret도 반환하지 않습니다. 응답은 `{status,reason,mode,model_id,generation,checked_at,elapsed_ms}`이며 `reason=auth_rejected|timeout|invalid_response|provider_error|null`입니다. Stale generation/ownership/config는 `404/409`, 출력 한도 미지원은 전송 전 거부합니다. Provider 비용이 발생할 수 있으므로 사용자 버튼으로만 실행하며 결과는 검사 시점 관측이지 지속 health 보장이 아닙니다. Matching account schema/native Lumen 배포가 선행되어야 하며 legacy runtime의 미지원은 UI에서 숨기거나 단일 key 교체로 대체하지 않습니다.

키별 기록은 `GET /api/v1/chat/admin/providers/{provider_id}/accounts/{account_id}/credentials/{credential_id}/relays?limit=10&before_id=<ledger-id>`로 조회합니다. `limit`은1–50, `before_id`는 선택 양수이며 정확한 provider/account/credential 소유 관계를 native에서 검증합니다. 응답은 `{provider_id,account_id,credential_id,boundary:'settled_usage',items,next_before_id}`; item은 `ledger_id,generation,settled_at,settled_model,status:'settled',dispatches`입니다. Dispatch는 `attempt_id,endpoint,model,operation,status,status_code,recorded_at` whitelist만 제공합니다. 저장된 실제 dispatch receipt가 없는 과거 row의 dispatches는 null이며 현재 provider API Base로 보충하지 않습니다. 이 목록은 정산된 usage의 기록이지 실패/미정산 send 전체나 live 연결·청구서가 아닙니다. Prompt/출력/customer identity/API key·ciphertext/auth header와 endpoint userinfo/query/fragment는 공개하지 않습니다.

### 대시보드 채팅 오류 진단

대시보드의 영속 채팅은 `POST /api/v1/chat/conversations/{id}/completions`(임시 채팅은 `/temp-completions`)로 `202` run을 만든 뒤 `GET /api/v1/chat/runs/{id}/events`를 구독합니다. 아래의 API-key 전용 `/v1/responses`를 호출하는 Codex와 달리 대시보드의 native 경로는 사용자의 Keystone 토큰·프로젝트와 Lumen worker의 모델 실행을 사용합니다. 어느 한 경로의 성공은 다른 경로의 credential, provider 지원 여부나 실행 성공의 증거가 아닙니다.

모델 목록 실패는 HTTP 상태를 표시합니다. 채팅 `202` 이전의 비-2xx 응답은 BFF가 보존한 HTTP 상태와 응답의 제한된 `detail`(유효성 오류라면 제한된 필드·메시지)을 표시합니다. 대화 생성 등 다른 요청의 원문 오류를 신뢰할 수 없는 경우에는 상태만 표시합니다. 상위 서비스가 응답하지 않거나 detail이 없으면 상태에 기반한 오류를 표시하며 HTML·원본 오류 본문을 노출하지 않습니다. `202` 이후에는 새 HTTP 상태가 없으므로 `run.failed`의 `safe_message`, `error_code`, run ID를 표시하고 취소를 실패와 구분합니다. 추가 조사에는 실패 단계, 모델 ID, HTTP 상태/detail 또는 run ID·안전한 오류 코드를 사용합니다. 키, 토큰, 프롬프트, provider 예외 원문은 수집하거나 화면에 표시하지 않습니다.

채팅 응답의 **TTFT**는 브라우저가 전송을 수락한 시점부터 첫 비어 있지 않은 **답변 텍스트를 수신**할 때까지의 시간입니다. 새 대화 생성, 최신 기록 조회, run 접수, 큐·네트워크 대기를 포함하며 추론(reasoning), 상태·도구 이벤트는 제외합니다. `part.delta` 없이 `part.completed`로 텍스트가 처음 도착해도 측정합니다. 첫 수신 뒤 값은 고정되고 기존 tok/s·생성 시간과 별도로 표시됩니다. 일반/임시 채팅·재생성·재시도는 각 요청에서 새로 측정합니다. 시작을 관측하지 않은 과거 기록·재접속 resume와 텍스트 없는 실패/취소에는 값을 만들지 않습니다. 이 값은 화면의 일시 계측이며 서버/DB에 저장되는 provider TTFT나 첫 화면 paint 시간은 아닙니다.

### 이미지 Studio의 모델별 출력 옵션

`GET /api/v1/chat/capabilities?model_kind=image&model_id=<id>` exposes `available_image_variants`, `max_image_count` and optional `image_custom_size`, `image_backgrounds`, `image_output_formats`, `image_complexities`, `image_gif`, and `image_output_price_per_million`. Missing optional capabilities mean unsupported. Image Studio forwards the supported opt-ins `complexity`, `background`, `output_format`, `output_compression`, `frame_count` and `frame_duration_ms` unchanged via `POST /api/v1/chat/images/generations|edits`; the BFF does not own their validation or prices.

Custom `size` uses `WxH`: positive multiples of 16, longest edge 3840, ratio at most 3:1, and 655,360–8,294,400 pixels. Transparent output requires PNG or WebP. Compression is an integer 0–100 for JPEG/WebP only. GIF uses advertised frame limits and Lumen's explicit-size total-pixel guard. SVG is generation only, one output. GIF and SVG require a route that advertises them; the Studio previews them as owned `blob:` image resources, never inline markup.

The estimate uses the published OpenAI raster output formula with explicit size/quality and the model's effective output price. It excludes prompt and reference-image input, and is neither a hold nor a charge. Completed runs use `usage.updated`: token-priced runs display token counts and `raw_cost`; unit-priced runs display the `image_units` component's quantity and cost instead of token placeholders. No usage is inferred from missing or expired journal data.

When advertised, `image_moderation_options` permits `moderation`, and an SVG generation may select `svg_model` and a `svg_reasoning_effort` from `image_svg_author_models`. `max_image_input_count` governs ordered edit sources (`input_asset_ids` for multiple, or legacy `input_asset_id` for one). `image_mask_supported` and `image_markup_supported` permit one auxiliary PNG matching the first source (`mask_asset_id` or `markup_asset_id`); GIF does not accept a mask. `image_input_fidelities` governs `input_fidelity`. The Studio keeps incompatible attachments visible and requires explicit removal or an option change rather than silently omitting them.

### 실시간 음성 browser session

`GET /api/v1/chat/models?model_kind=realtime`와 `GET /api/v1/chat/capabilities?model_id=<id>&model_kind=realtime`의 양방향 오디오 gate, 정확한 USD 가격, voice·sample-rate readiness를 먼저 확인합니다. 사용자가 **음성 세션 시작**을 누를 때에만 `getUserMedia` permission을 요청하고, `POST /api/v1/chat/realtime/sessions`에 `{model_id:"<id>",voice:"alloy",max_duration_seconds:300}` 및 UUID `Idempotency-Key`를 보냅니다. BFF는 Lumen의 provider key나 `connect_token`을 반환하지 않고 `{session_id,status,model_name,provider_type,expires_in_seconds,expires_at,ticket,websocket_path:"/api/v1/chat/realtime/ws",realtime_image_input}`만 반환합니다. `realtime_image_input`은 Lumen이 2 MiB 프레임을 승인한 conversation에서만 `true`입니다. `ticket`은 Redis 60초, project-scoped, 단일 소비이며 일반 auth token을 WebSocket URL에 넣지 않습니다.

`model_row_id`는 선택된 카탈로그 행을 가리키는 JSON 정수(1–2⁶³−1)입니다. Studio는 기존 `model_id` 문자열과 함께 이 값을 보냅니다. API는 두 필드 중 하나 이상을 요구하며, BFF는 두 값이 있으면 그대로 전달합니다. Lumen이 두 선택 및 `provider_id`의 일치 여부를 검증합니다. BFF는 `model_id`나 `model_row_id`가 생략되거나 `null`이면 해당 필드를 전달하지 않습니다. `model_row_id`를 보내려면 이 필드를 지원하는 Lumen이 필요합니다.

브라우저는 반환된 경로에 ticket으로 WSS 연결하고 `session.ready`의 `input_sample_rate_hz`(Gemini 16 kHz/OpenAI 24 kHz)에 맞춰 mono PCM16 worklet을 시작합니다. `audio.input.append`의 base64 chunk, `audio.output.delta`의 24 kHz playback, 자막 delta, `session.interrupted`, `response.cancel`을 처리합니다. 브라우저 프로젝트/사용자 변경·로그아웃·세션 종료 시 microphone track, AudioContext, playback, socket과 표시 자막을 즉시 정리합니다. 원본 오디오는 Afterglow→Lumen→선택 provider로 전송되며 Afterglow/Lumen은 원본 PCM·실시간 자막을 DB/S3에 보존하지 않습니다. Provider의 데이터 처리 정책은 별도로 확인해야 합니다. 생성 이미지·유한 오디오의 durable run/asset·usage는 **Lumen**이 소유합니다. 장애 시 upstream usage가 확정되지 않으면 Lumen hold가 unknown으로 남으며 BFF는 이를 임의 정산하지 않습니다.

OpenAI의 **응답 끊기**는 `response.cancel`로 세션을 유지하지만 Gemini Live에는 동일한 wire 명령이 없어 버튼을 **응답 끊기 · 세션 종료**로 표시하고 microphone/WS를 종료합니다. Gemini의 대화 중 자동 barge-in은 provider VAD가 담당합니다.

Models advertising `realtime_kind=translation` accept `kind:"translation"` and required `output_language` (for example `es` or `pt-BR`), without voice or instructions. `realtime_kind=live` accepts `kind:"live"`, optional voice and instructions, but no delegation or tools. Both keep the same ticket and normalized PCM16 frames. GPT-Live supports `audio.input.mute`/`audio.input.unmute`. These modes do not send `response.cancel` or `audio.input.commit`. The explicit stop stops capture and waits for `session.closed`; final transcripts remain in the current view only, never stored. Missing terminal confirmation is a connection error, not successful settlement.

Conversation requests may send `reasoning_effort` only when listed in `realtime_session_fields` and `available_reasoning_efforts`. The Studio never offers `none`. A Live transport close without a terminal frame leaves final usage unconfirmed; the Studio does not estimate the charged duration.

Lumen sends `session.ready` only after setup completes. An `error` event (including `realtime_hold_limit` when a request exceeds the existing hold) reports a rejected operation, not a session close. The Studio shows localized feedback while leaving the session running; `session.closed` or a transport close determines the terminal state.

If both model capabilities and the native admission grant `realtime_image_input`, a conversation can send `{"type":"conversation.input_image","image_url":"data:image/png;base64,..."}`. The Studio converts local PNG/JPEG/WebP to PNG or JPEG, with each edge at most 2,048 px and at most 1 MiB decoded per image, up to eight per session. Picks stay in browser memory and are not uploaded as durable assets. Admission freezes the relay limit in the private ticket: **2 MiB UTF‑8 per JSON message in either direction** for image sessions, **64 KiB** otherwise. Oversize messages close the browser socket with `1009` and are not forwarded. The 960-second relay lifetime and the existing upstream limits still apply.

The internal Afterglow-to-Lumen WebSocket does not negotiate compression. Message limits apply to the original UTF‑8 input; the relay does not forward a clipped payload.

Realtime function calling remains **native Lumen API only**: capability `realtime_function_calling`, admission `tools` / `tool_choice`, events `function_call.arguments.delta` / `function_call.arguments.done`, and client result `function_call.output`. The Studio neither declares nor executes arbitrary client functions.

The Studio lists an advertised, priced `gpt-transcribe` realtime row in transcription mode with the existing audio-append, commit, and transcript events. A finite `stt` row is not a realtime registration. To keep both kinds with the same model ID, register them under separate provider entries and configure realtime input pricing on the realtime row.

관리자 provider 화면의 **사용량 키 설정**은 direct OpenAI API와 Anthropic API에만 표시됩니다. 이 키는 Lumen이 inference key와 다른 AES-GCM/HKDF domain으로 암호화해 저장하며 organization cost/usage report에만 사용합니다. 브라우저와 API read 응답에는 키 값 대신 설정 여부만 반환됩니다. OpenAI는 현재 UTC 일·주·월 공식 비용·요청·토큰, Anthropic은 공식 비용·토큰을 표시합니다. Anthropic 공식 report에 없는 요청 수와 현재 달 범위로 계산할 수 없는 누적값은 `—`로 표시합니다. 두 provider의 공식 organization API는 현재 선불 잔액이나 구매 충전액을 반환하지 않으므로 UI는 비용에서 잔액을 역산하지 않고 공식 결제 console을 정본으로 안내합니다.

DeepSeek의 공식 `/user/balance`는 통화별 총 account balance, 구매 충전액, 지급 credit을 제공하므로 `계정 크레딧`에 그대로 표시합니다. OpenRouter inference key의 `/api/v1/key`는 해당 key의 limit/remaining만 제공하므로 account-wide prepaid balance가 아니라 `API 키 한도`로 표시합니다. 계정 전체 구매/사용 credit API에는 별도 Management key가 필요하며 현재 Lumen credential 계약에는 포함되지 않습니다. Gemini의 선불 잔액·거래 내역은 Google AI Studio 결제 화면에서만 확인합니다. Perplexity Enterprise Computer Analytics API는 Computer 제품 분석용이므로 Sonar/API Platform 크레딧으로 표시하거나 그 key를 요청하지 않습니다. Provider별 실패와 bulk 실패는 provider CRUD를 막지 않습니다.

배포 순서는 Lumen migration `011_provider_billing_admin_key.sql` → 호환 Lumen API → Afterglow backend/frontend입니다. 구 Lumen에는 bulk `GET /v1/admin/providers/billing`보다 동적 `PATCH /v1/admin/providers/{provider_id}`만 있을 수 있어, 새 Afterglow UI의 GET이 `provider_id="billing"` route에 매칭된 뒤 HTTP 405를 반환합니다. 이 오류는 관리자 키 부족이 아니라 Afterglow/Lumen 버전 불일치입니다.

### Active-path 기록 탐색

대화 화면은 Lumen의 전체 message graph를 다운로드하거나 browser에서 parent graph를 재구성하지 않습니다. Initial/latest page와 cursor page는 active-path projection에 이미 root-to-leaf로 정렬되어 있으며 각 message의 `branch.previous_id`/`next_id`가 version 탐색을 제공합니다. Browser는40개 page를 최대3개(120 messages)만 보존합니다. 상단 처음/이전/다음/최신 막대는 없으며 transcript의 위·아래 edge에 도달하면 해당 opaque cursor로 한 page를 가져옵니다. 요청 중 반복 scroll은 중복 요청하지 않습니다.

이전 page prepend는 첫 visible `data-history-message-id`의 top offset을 render 전후 비교해 viewport를 보존합니다. Opposite edge page를 버려도 edge cursor가 남아 다시 가져올 수 있습니다. Selection generation, local mutation epoch, token/project와 conversation identity가 바뀐 response는 적용하지 않습니다. Branch change로 cursor revision이 stale해져 409가 오면 alert를 표시하고 latest page를 한 번만 다시 조회합니다.

사용자가 old window를 읽는 동안 run이 끝나면 transcript를 강제로 latest로 이동하지 않고 **새 응답이 도착했습니다** action을 표시합니다. Old window에서 전송하면 input을 지우기 전에 latest page를 먼저 가져와 새 turn parent를 live edge에 연결합니다. Stream draft도 old window 위에 섞지 않습니다.

### Claude Code 연결과 legacy device endpoint

현재 Claude Code 연결은 채팅 설정 **API 키 → 연결 방법**의 ordinary Anthropic API 설정을 사용합니다. `GET /api/v1/chat/compat`의 `endpoints.anthropic.sdk_base_url`을 `ANTHROPIC_BASE_URL`로, 발급한 일반 Lumen API 키를 `ANTHROPIC_AUTH_TOKEN`으로 전달하며 선택한 public model ID를 Claude model 환경 변수에 지정합니다.

`/oauth/claude/authorize`와 `/api/v1/chat/claude-gateway/authorize`는 Lumen이 구현한 기존 custom device flow 승인 화면입니다. Claude Code 2.1.278의 현재 Claude Apps Gateway login은 administrator-managed settings, 공식 gateway `/protocol`, OIDC device authorization, refresh session을 요구하므로 이 custom flow와 호환되지 않습니다. 설정 화면은 이를 Claude Code 연결 방법으로 광고하지 않습니다. 공식 Claude Apps Gateway를 별도로 배포하지 않은 환경에서는 직접 API-key 경로를 사용합니다.

### Context 사용량과 압축

작성창은 lifetime 청구 token이 아니라 선택 모델에 실제로 보낼 입력의 context 점유율을 표시합니다. 입력 예산은 모델 context limit에서 응답 token reserve와 안전 reserve를 뺀 값입니다. 70%부터 이전 대화 요약을 권고하고 80% 이상이면 다음 provider 호출 전에 Lumen이 자동 압축을 시도합니다. 사용자는 작성창의 **압축**으로 같은 작업을 먼저 실행하거나 진행 중인 수동 압축을 중단할 수 있습니다.

압축은 저장되거나 화면에 보이는 메시지를 삭제하지 않습니다. Lumen이 이전 active-branch prefix의 암호화 summary checkpoint를 만들고 후속 모델 입력에서만 summary와 최근 원문을 사용합니다. `run_kind="compaction"`은 일반 응답 bubble을 만들지 않으며 완료·실패·취소 상태는 기존 run SSE로 전달됩니다. 컨텍스트 상세 버튼은 사용/입력 예산, 남은 token과 tokenizer/추정치 구분을 키보드·터치로 보여 줍니다. 모델 한도 미확인(`context_window_unknown`), 계산 불가능한 입력(`token_count_unavailable`), 유효하지 않은 예산(`invalid_budget`)은 0% meter 없이 별도 이유를 표시합니다. 텍스트 계수 실패의 길이 기반 fallback은 `token_counter_failed` 추정치이며, preview HTTP/네트워크 실패는 오래된 용량을 지우고 정제된 오류 설명을 제공합니다.

신규 저장 대화는 `title: null`로 즉시 history에 나타납니다. 첫 정상 user/assistant 교환 뒤 durable worker가 의미 기반 제목을 한 번 생성하고, 이후 일반 turn에서는 재생성하지 않습니다. 브라우저는 서버 `title_status`를 정본으로 사용하며 30초 뒤에도 pending을 실패로 바꾸지 않고 15초 간격으로 계속 확인합니다. worker는 아직 예약되지 않은 active `auto/idle/revision=0` 대화의 완료된 첫 교환을 보수적으로 복구하며 빈 대화, 기존 job, legacy/수동/실패/삭제된 대화는 재실행하지 않습니다. 수동 제목 수정은 revision을 올려 뒤늦은 첫 요약이 덮어쓰지 못하게 합니다. 성공한 conversation compaction은 전체 누적 active path를 반영해 제목을 다시 정하며 실패·취소 시 기존 제목을 유지합니다.

### 안전한 응답 렌더링

`MarkdownMessage`는 DOMPurify로 정제한 Markdown만 삽입하고, 완료된 응답에서 KaTeX(`trust: false`)와 fenced Mermaid를 렌더합니다. Mermaid는 `securityLevel: strict`, root `htmlLabels: false`로 native SVG text label을 사용합니다. SVG-only sanitizer의 `foreignObject`·event-handler 차단은 유지합니다. HTML label을 허용하는 대신 renderer와 sanitizer 형식을 일치시켜 도형의 label 누락을 막습니다. 실패한 diagram source는 읽을 수 있는 code block으로 남습니다. 이것은 브라우저 표시 계약이며 모델/provider 실행 성공이나 실제 Keystone 인증 증거가 아닙니다.

### Native Search와 출처

모델 선택창은 Lumen의 `capabilities.web_search`가 참인 모델에 **Search** 배지를 표시합니다. 작성창에서는 `feature_gates.web_search`의 `mode="native"`, `available`, `pricing_available`을 함께 확인하고 선택 가능한 **Search** 버튼을 제공합니다. 구독 인증 등 지원하지 않는 경로를 모델 이름만 보고 활성화하지 않습니다.

선택한 native 검색은 completion·context-preview·regenerate 요청의 `features.web_search`에 `enabled: true`, `mode: "native"`, `provider_id: null`로 전달합니다. 검색 provider를 별도로 고르는 기존 managed 검색은 `mode: "managed"`(생략 시 기본)이며 native 요청과 섞이지 않습니다. `web_search_required` 모델은 `Search · 기본`으로 표시하고 끄는 동작을 제공하지 않습니다.

출처는 canonical `citation` part를 통해 SSE와 저장된 history에 동일하게 전달됩니다. LiteLLM Chat Completions의 `citations`/`search_results`/annotations와 Perplexity Agent의 reasoning search-result 이벤트, 완료된 search-result output item 및 최종 response output을 보존합니다. 각 assistant 답변 위에 번호·제목·도메인·반환된 snippet을 가로 목록으로 표시하고, 작은 화면에서는 목록 안에서 스크롤합니다. HTTP(S) 이외 링크는 렌더하지 않으며 입력 문서 출처에는 URL을 만들지 않습니다. 모델이 실제 출처를 반환하지 않은 답변에는 임의의 출처를 만들지 않습니다. 상단 **출처 N**은 현재 불러온 대화의 중복 제거 목록, 전체 URL/snippet 또는 정직한 빈 상태를 공통 SlidePanel로 표시합니다.

모든 화면 폭에서 채팅 영역 상단 **기록**과 **출처 N**을 사용할 수 있습니다. 모바일은 모델/에이전트와 기록/출처를 두 행으로 배치합니다. 1024px 미만의 기록은 bounded drawer, desktop은 inline sidebar이며 설정 메뉴의 기존 **채팅으로 돌아가기**와 project별 선택 복원을 유지합니다. 출처 패널은 mobile에서 full-screen modal, tablet/desktop에서 공통 비모달 panel 계약을 따릅니다. Escape/바깥 영역으로 닫으면 trigger로 focus가 복원됩니다.

가격 admission과 실행은 Lumen 소유입니다. Native direct route의 유효 token/media 단가는 저장된 관리자 수동 단가 → source-tracked native catalog → 미설정 순서이며, catalog는 공식 출처와 검증일을 함께 제공합니다. 호환 custom-base route는 catalog의 모델·가격·기능을 상속하지 않고 필수 단가를 관리자가 입력합니다. 미확인 모델의 입력·출력 가격을 0으로 추정하지 않습니다. OpenAI Decisions는 input·cache-read·30분 cache-write만 청구하며 output/reasoning token은 0이고, 보고된 cache usage의 유효 단가가 없으면 엄격히 거부합니다. Gemini Decisions는 입력 토큰만 청구합니다. 기존 정산 snapshot은 재작성하지 않습니다. Native Search의 별도 검색 요청/툴 부가요금은 기존 로컬 billing이 명시적으로 지원하는 항목만 포함하며 token 요금에서 추정하지 않습니다.

---

## MCP 카탈로그와 명시적 승인

설정의 **MCP 서버 → 승인된 MCP 서버**는 Afterglow MCP를 항상 표시하며 최초 상태는 비활성이다. 열기·조회·취소·채팅 접수만으로 Keystone 자격을 만들지 않는다. **활성화**에서 현재 프로젝트와 `read`(기본) 또는 `manage` 권한을 검토하고 **승인하고 활성화**해야 내부 위임을 만든다. `manage`는 현재 프로젝트의 실제 쓰기 권한이 있어야 하며 기존 개별 도구 실행 승인을 대체하지 않는다.

| 메서드 · 경로 | 계약 |
|---|---|
| `GET /api/v1/chat/cloud-tools` | 구성 가능 여부 `available`, 실제 승인 `enabled`, 접근 수준·허용 프로젝트·만료를 조회. 승인 없음은 `enabled=false`, `allowed_projects=[]`, `tool_count=0`. |
| `POST /api/v1/chat/cloud-tools` | `{access_level:"read"|"manage"}`로 현재 사용자·프로젝트에 명시 승인. 브라우저 같은 사이트 검증과 현재 native Lumen 정책의 도구 사용 capability를 요구하며 bearer를 반환하지 않음. 특정 leaf role 이름을 BFF에서 다시 요구하지 않음. |
| `DELETE /api/v1/chat/cloud-tools` | 선택 해제 및 내부 위임 폐기. 뒤늦은 준비·발급이 다시 활성화하지 못하도록 owner generation을 변경. 개인 토큰 자체는 폐기하지 않음. |

권한 거부는 `403`, 승인 중·상태 변경·한도 충돌은 `409`, 구성·authority 장애는 `503`이다. 응답은 no-store/no-cache다. 과거 암묵적 `source="lumen"` grant는 migration086 뒤에도 `consented_at=NULL`이며 새 승인 없이는 선택·실행하지 않는다. 사용자가 계정에서 선택한 개인 토큰은 조회·채팅에서 자동 교체하지 않는다.

관리자 승인 remote MCP는 global publication과 사용자·프로젝트별 활성화가 별개다. `GET /api/v1/chat/mcp-servers`는 카탈로그이며 채팅 picker는 `?active_only=true`로 실행 가능한 행만 읽는다. `PATCH /api/v1/chat/mcp-servers/{id}/activation`에 `{is_active:boolean,config_version:positive integer}`를 보내 표시한 설정 버전을 승인한다. Native `native:mcp:write`/현재 MCP editor 권한이 필요하다. 다른 owner 선택은 공유하지 않고 설정 변경은 재승인을 요구한다. OAuth 서버는 opt-in 뒤 기존 PKCE 연결까지 완료해야 실행되며 연결 대기 중에도 **비활성화**할 수 있다. 직접 사용자 MCP 등록·관리자 global CRUD는 유지한다.

브라우저 승인·비활성화·OAuth 시작 요청은 이를 시작한 token/user/project scope에 속한다. 인증 준비·프로젝트 전환·로그아웃/계정 교체·ABA 또는 설정 화면 종료 때 요청을 취소하고, 늦은401을 새 계정의 승인으로 재전송하거나 종료한 화면에서 OAuth 이동을 시작하지 않는다. 카탈로그의 `project_id`/`project_name`은 선택 grant의 기본 실행 target이며 개인 토큰의 승인 목록에서 현재 chat 프로젝트가 제외되면 그 승인 target을 표시한다. 기본 위임 설명은 접근 수준 중립이고 별도 chip이 실제 `read`/`manage`를 표시한다.


## 위임 MCP 제어면 브릿지 (`/api/v1/mcp/lumen`)

Lumen 서비스가 Afterglow 사용자의 MCP 도구 권한 상태를 검증하고 도구를 실행하기 위해 호출하는 제어면 API입니다.

| 메서드 · 경로 | 설명 |
|--------------|------|
| `POST /api/v1/mcp/lumen/snapshot` | 사용자/프로젝트 단위 MCP 승인 불투명 스냅샷 조회 |
| `POST /api/v1/mcp/lumen/preview` | 변개(Mutation) 도구 실행 전 제어면 사전 검증 |
| `POST /api/v1/mcp/lumen/execute` | 격리된 MCP 도구 단일 실행 및 원장(Ledger) 기록 |

명시적으로 승인한 `manage`/`mcp:write` grant는 같은 registry의 `afterglow_vm_create`, `afterglow_volume_create`, `afterglow_vm_network_attach`도 사용할 수 있다. 기본 승인 선택은 읽기 전용이고 조회·채팅이 이를 자동 확대하지 않는다. Optional `project_id`는 승인된 target만 지정할 수 있고 target-project restricted credential로 실행한다. Preview는 리소스를 만들지 않으며 execute는 별도 `idempotency_key`, 현재 grant/selection generation·target·final SDK deadline 검증과 durable mutation ledger를 적용한다. 완료 재호출은 결과를 재사용하고 불확실한 결과는 `unknown`으로 유지하여 새 key의 같은 작업도 자동 재전송하지 않는다. 도구별 입력·접수/ready 구분은 [MCP 프로젝트 리소스 생성·네트워크 연결](auth.md#mcp-프로젝트-리소스-생성네트워크-연결)을 따른다.

Preview는 provider 변경 없이 기존 grant의 read 호출량과 동시 실행 budget을 사용한다. Execute는 read 또는 external mutation budget을 사용하며 target binding·원장·SDK worker/connection 정리까지 같은 slot을 유지한다. Public MCP와 동일하게 한도 초과는429, Redis coordination 장애는503이며 provider 호출이나 mutation claim 전에 거부한다. 취소·deadline 뒤에도 실제 SDK worker가 drain될 때까지 slot을 자동 회수하지 않는다.

---

## 외부 호환 API SDK 연결

Lumen은 외부 프로그램을 위한 OpenAI/Anthropic 호환 API를 제공한다. Afterglow는 API 키 관리 화면과 인증된 BFF를 제공하며, 모델 실행·키 검증·사용량 기록은 Lumen이 담당한다.

### 연결 주소 확인

채팅 설정은 `/dashboard/chat/settings?section=…` 전용 페이지다. 사이드바 사용자 메뉴의 **설정** 또는 작성창의 사용량 명령은 이 route로 이동하고, 사용량·API 키·메모리·MCP·도구·스킬을 desktop side navigation 및 mobile horizontal navigation으로 전환한다. MCP OAuth는 `section=mcp`, API 키 자동화는 `section=apikeys` deep link로 같은 페이지의 지정 section에 복귀한다. **API 키 → 연결 방법**은 인증된 `GET /api/v1/chat/compat` BFF를 통해 Lumen `GET /v1/compat`의 SDK/CLI별 base URL을 표시한다.

연결 방법의 Codex·Claude Code·OpenAI·Claude 선택 탭은 자체 스크롤바 없이 모두 표시된다. 모바일(`<768px`)에서는 두 열로 배치되고, 태블릿에서는 필요하면 줄바꿈한다. 긴 설정 예제 코드만 가로로 스크롤할 수 있다.

- OpenAI: `endpoints.openai.sdk_base_url`을 그대로 사용한다. `/v1`이 포함된다.
- Anthropic SDK와 Claude Code: `endpoints.anthropic.sdk_base_url`을 그대로 사용한다. client가 `/v1/messages`를 붙이므로 직접 `/v1`을 추가하지 않는다.
- Codex: `clients.codex.base_url`을 custom provider의 `base_url`로 사용하고 `wire_api = "responses"`를 선택한다. 일반 Lumen API 키를 환경 변수로 읽는다.
- 대시보드 호스트 앞에 `api.`를 붙여 추측하지 않는다. localhost에서 실행하는 Afterglow도 연결된 Lumen의 공개 주소를 사용한다. Discovery 조회 실패 시 화면은 주소를 추측하지 않고 오류와 재시도를 표시한다.
- **SDK 예제** 패널은 discovery가 아니라 설치기와 같은 `[services] lumen_external_url`을 사용한다. 공개 site config의 `lumen_external_url`로 이 검증된 공개 주소만 받아 OpenAI(`<url>/v1`)·Anthropic(`<url>`)·Google GenAI(`<url>`, `v1beta`) 예제에 넣고, 값이 없으면 패널을 숨긴다. 전체 튜토리얼은 [Lumen API를 SDK로 사용하기](../lumen-sdk.md)다.

2026-09-06 실제 SDK로 확인한 DMSLab 배포 주소:

| 용도 | URL |
| --- | --- |
| Discovery | `https://lumen.dmslab.re.kr/v1/compat` |
| OpenAI `base_url` | `https://lumen.dmslab.re.kr/v1` |
| Anthropic `base_url` | `https://lumen.dmslab.re.kr` |

이 표는 해당 배포의 검증 결과다. 다른 배포는 자신의 Lumen discovery 응답을 따른다. Lumen의 공개 주소 설정, ingress 및 인증서가 서로 일치해야 한다.

> 과거 안내 주소 `https://api.cloud.dmslab.re.kr/v1`은 이 배포에서 사용하지 않는다. 실제 서버 인증서의 `*.dmslab.re.kr`은 `lumen.dmslab.re.kr`은 포함하지만 두 단계 하위 이름인 `api.cloud.dmslab.re.kr`은 포함하지 않는다. 기존 주소는 SDK의 TLS 호스트 검증에서 `APIConnectionError`로 실패했다. `verify=False`로 우회하지 않는다.

### 로컬 CLI 자동 설정

설정 **API 키 → 연결 방법 → Codex + Claude Code 자동 설정**에서 대시보드가 제공하는 스크립트를 확인하고 복사한다. Codex CLI 0.160.0+와 Claude Code 2.1.257+를 먼저 설치해야 한다. 설치기는 바이너리를 설치하거나 추론을 호출하지 않으며, 일반 Lumen API 키의 **전체 값**(`models:read` 권한)으로 Codex base의 `GET /cli/models`만 읽는다. 목록의 key prefix와 대시보드 로그인 토큰은 사용하지 않는다. `/cli/models`가 없는 이전 Lumen(404)이면 업그레이드 안내와 함께 아무 파일도 바꾸지 않고 중단하므로 Lumen을 Afterglow보다 먼저 배포한다.

복사 명령에는 현재 대시보드의 다운로드 주소만 들어간다. Afterglow는 시작할 때 `[services] lumen_external_url`을 검증하고 두 설치기에 삽입한다. Codex는 공개 주소에 `/v1`을 붙이고 Claude Code는 공개 주소를 그대로 사용한다. 별도의 Lumen URL 인자나 환경 변수는 받지 않는다. 비밀 키는 실행 뒤 로컬의 숨김 프롬프트에만 입력한다.

```sh
curl -fsSL 'https://dashboard.example/install/lumen.sh' | sh
```

```powershell
irm 'https://dashboard.example/install/lumen.ps1' | iex
```

- **다운로드 신뢰:** 실행 전에 주소와 스크립트 내용을 확인한다. 공개 Lumen 주소는 절대 HTTPS URL이어야 하며 자격 증명·쿼리·프래그먼트를 허용하지 않는다. 개발 환경의 루프백 Lumen과 루프백 대시보드만 HTTP를 허용한다. 공개 주소를 구성하지 않으면 UI에 명령을 표시하지 않는다. 직접 다운로드한 스크립트도 안내 메시지와 함께 실패하며, PowerShell에서는 현재 터미널을 닫지 않는다. HTTPS 목록 조회는 TLS를 검증하고 리디렉션을 따르지 않는다. 인증 실패·빈 목록·형식 오류는 정적 목록이나 수동 ID로 대체하지 않고 변경 없이 중단한다. 목록의 사용 가능 표시는 서버 구성 증거이며 provider의 실제 추론 응답을 검증하지 않는다.
- **역할 선택:** 실제 provider 그룹별로 번호, 표시 이름·공개 ID, `lumen/<provider>/<model>` route ID, 알려진 context·입출력 단가, 지원 프로토콜(`messages`/`responses`)을 보여 준다. Codex Sol·Luna(Responses)와 Claude Fable·Opus·Sonnet·Haiku(Messages)를 각각 번호로 고르고 Claude 시작 역할(기본 `sonnet`)을 정한다. 같은 모델을 여러 역할에 쓸 수 있고, 같은 공개 ID가 여러 provider에 있어도 route ID로 구분되어 선택한 provider에서 실행·정산된다. 구독 프로토콜 미지원처럼 사용할 수 없는 행은 사유를 표시하고 선택을 거부한다. Lumen 0.6.6부터 custom OpenAI 호환 base 행은 native Responses 지원을 증명하지 못해 `messages`만 광고하므로 Claude 역할에서만 고를 수 있다. 역할명은 위치일 뿐 모델 크기·품질 주장이 아니다. Lumen의 cross-protocol adapter가 비-Claude 모델도 Claude Code에 연결하지만 Anthropic 공식 지원 범위는 아니다.
- **macOS/Linux:** POSIX `sh`, Python **3.11+**의 `tomllib`, controlling terminal이 필요하다. pipe stdin이 아닌 `/dev/tty`에서 키를 echo 없이 받는다. 키는 `${XDG_CONFIG_HOME:-$HOME/.config}/lumen/key.sh`(0600), 전용 디렉터리는 0700이며 TOML과 일반 셸 프로필에는 평문 키를 넣지 않는다. `~/.bashrc`, 첫 기존 `.bash_profile`/`.bash_login`/`.profile`(없으면 `.profile`), `${ZDOTDIR:-$HOME}/.zshrc`의 한 marker block을 갱신한다. 기존 profile mode와 unrelated 설정을 유지한다. 안전하지 않은 소유권·권한·symlink/hardlink·잘못된 TOML·불완전한 marker는 변경 없이 거부한다. 지원되지 않는 dotfile 구성을 삭제하거나 강제로 덮어쓰지 않는다.
- **CA:** POSIX는 읽을 수 있는 검증 가능한 시스템 PEM 번들을 사용한다. `LUMEN_CA_BUNDLE` > 사용자 `CODEX_CA_CERTIFICATE` > platform default 순이며 사용자 지정 번들은 Claude Code의 `NODE_EXTRA_CA_CERTS`에도 적용한다. 선택 경로가 symlink여도 read-only 실제 PEM·소유권·권한을 검증하고 인증서에 chmod/write하지 않는다. 새 configured shell의 inherited CA와 기존 Node 공유 의도를 보존해 rerun 때 trust 설정·backup이 불필요하게 바뀌지 않는다. TLS 검증을 끄지 않는다. Windows도 명시적인 `LUMEN_CA_BUNDLE` > 기존 `CODEX_CA_CERTIFICATE`를 검증·선택하고 지정이 없으면 OS trust를 사용한다. Windows의 Claude trust 환경은 변경하지 않는다.
- **Windows:** Windows PowerShell 5.1 또는 PowerShell 7에서 `Read-Host -AsSecureString`으로 키를 받는다. `%LOCALAPPDATA%\Lumen\cli\api-key.dpapi`는 **CurrentUser DPAPI**와 사용자 전용 ACL로 보호하며 plaintext fallback은 없다. `$PROFILE.CurrentUserAllHosts`가 같은 Windows SID에서만 키를 복호화한다. edition별 profile 위치가 다르므로 사용하는 edition마다 실행한다. `-NoProfile` 및 다른 셸에서는 자동 로딩하지 않는다. execution policy는 자동 변경하지 않으며 조직의 허용·서명 정책을 따른다. TOML은 valid UTF-8, profile은 UTF-8 또는 BOM-marked UTF-16만 허용한다. Inline/dotted `model_providers` 등 안전하게 갱신할 수 없는 TOML은 변경 없이 거부하고 수동 설정을 안내한다.
- **기존 설정:** `${CODEX_HOME:-$HOME/.codex}/config.toml`은 데스크톱용 `[model_providers.lumen]`만 갱신하고 기존 header(예: `X-Lumen-Provider`)와 기본 `model`/`model_provider`를 보존한다. 명시적으로 동의한 경우에만 top-level `model`을 Sol 공개 ID로 바꾼다. CLI 역할은 native profile `lumen-cli`(Sol)·`lumen-sol`·`lumen-luna.config.toml`에 `model_provider = "lumen-cli"`, 선택 route ID, `model_catalog_json`을 쓴다. Profile은 `config.toml` 위에 deep merge되므로 설치기 소유 `[model_providers.lumen-cli]` table을 따로 두어 데스크톱 header가 CLI 역할 요청에 상속되지 않게 한다. `lumen-models.json`은 두 역할의 표시 이름·context·입력 형식과 Codex 0.160의 기본 instruction(rust-v0.160.0 `models-manager/prompt.md`, SHA-256 검증)만 담는다. 변경 파일은 private POSIX `.lumen-backup-*` 또는 Windows timestamped `.bak`로 백업하고 같은 내용의 재실행은 block/backup을 중복 생성하지 않는다. 키 파일의 평문 백업은 만들지 않는다.
- **새 터미널:** `codex`는 Sol, `codex --profile lumen-luna`는 Luna로 실행되고 `/model`에는 두 역할의 provider/model 이름이 표시된다. Terminal-only `codex` 함수는 Codex 0.160 root parser를 따라 세션 명령(대화·`exec`·`review`·`resume`·`fork` 등)에만 `--strict-config`와 `--profile lumen-cli`를 붙이고, `debug prompt-input`에는 profile만, `login`·`mcp`·`features`·`completion` 같은 관리 명령에는 아무것도 붙이지 않는다. 사용자가 준 `-p/--profile`, `--strict-config`, `-m`, `-c`가 우선하며 `command codex`(PowerShell은 실제 binary 직접 실행)는 데스크톱 기본값을 그대로 쓴다. Claude Code는 `ANTHROPIC_DEFAULT_{FABLE,OPUS,SONNET,HAIKU}_MODEL`에 각 route ID, `_NAME`/`_DESCRIPTION`에 역할·provider·모델 이름, `ANTHROPIC_MODEL`에 시작 역할 alias를 받으며 `/model`에 네 역할이 표시된다. 키는 `LUMEN_API_KEY`와 `ANTHROPIC_AUTH_TOKEN` process 환경에 들어가므로 이후 env dump·trace·자식 프로세스에 주의한다. 전체 키를 프로필/TOML/명령 history에 붙여 넣지 않는다.
- **Claude Code 모델 인식:** route ID는 Claude Code 내장 catalog에 없으므로 2.1.292는 `isn't described by this version's model catalog`와 `[claude-code:unrecognized_model]`을 stderr에 표시하고 auto-compact 창을 200k로 가정한다. 같은 버전은 이 ID에도 adaptive thinking·effort 요청을 그대로 보냈다. 실제 창이 다르면 `CLAUDE_CODE_MAX_CONTEXT_TOKENS`를, 실제 Claude 모델이면 사용자 설정 `modelPicker` 행의 `behavesAs`를 직접 지정할 수 있다. 설치기는 Claude Code가 관리하는 `settings.json`을 쓰지 않으며, gateway에서 효과가 없는 `_SUPPORTED_CAPABILITIES`도 내보내지 않는다. `/v1/messages/count_tokens`는 Anthropic API-key route에서만 upstream 값을 전달하고 그 밖의 route는 추정치 없이 `501 token_count_unavailable`이다.
- **Provider 선택자:** 셸 환경 또는 Claude 사용자 `settings.json`의 `env.ANTHROPIC_CUSTOM_HEADERS`에 `X-Lumen-Provider` header가 있으면 다른 provider로 지정된 역할을 Lumen이 fail-closed로 거부하므로 키 입력 전에 설치를 중단한다. 다른 custom header는 허용한다. Codex 데스크톱의 selector header는 위 provider 분리로 그대로 보존된다.
- **Claude auto mode:** Lumen 0.6.4부터 지원하지 않는 `safeguards` 요청을 필드 이름이 포함된 Anthropic 400으로 반환한다. Claude Code는 자동 재시도 후 자체 classifier로 검사하므로 별도의 `CLAUDE_CODE_AUTO_MODE_SERVER` 설정을 추가할 필요가 없다. 자체 classifier 요청도 과금 대상이다. Claude Code 2.1.292는 classifier에 `claude-sonnet-5`를 별도로 요청하므로 이 모델도 Lumen에서 활성화·가격·키 권한을 갖춰야 한다. 아직 구버전 Lumen인 배포에서는 운영자 업데이트가 필요하다.

### Codex CLI (Responses)

설정 **API 키 → 연결 방법**의 Codex 프로바이더 블록은 Lumen discovery의 `clients.codex.base_url`을 그대로 표시한다. 아래 블록만 `~/.codex/config.toml`에 추가한다. 기존 기본 provider/model을 바꾸지 않으므로 Codex 데스크톱 앱이나 다른 CLI 설정을 덮어쓰지 않는다.

```toml
[model_providers.lumen]
name = "Lumen Responses"
base_url = "https://lumen.example/v1"
env_key = "LUMEN_API_KEY"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false

# 같은 모델 ID가 여러 프로바이더에 있을 때만 설정한다.
# http_headers = { "X-Lumen-Provider" = "provider-id" }
```

발급 직후 한 번만 표시되는 **전체 키**를 사용한다. 목록에 남은 `sk-afgl-…` prefix만으로는 인증할 수 없으며 키를 분실했다면 새로 발급해야 한다. 모델 선택창의 **ID 복사** 값에서 active Responses 호환 공개 model ID를 선택한다(표시명·내부 ID가 아님). 키는 TOML에 쓰지 않는다. 먼저 아래 한 줄만 실행하고 표시되지 않는 프롬프트에 전체 키를 입력해 Enter를 누른다. 다음 명령과 함께 붙여 넣으면 다음 명령이 키로 입력될 수 있다.

```bash
printf 'Lumen API key: '; read -rs LUMEN_API_KEY; printf '\n'; export LUMEN_API_KEY
```

그다음 실제 모델 ID로 placeholder를 바꿔 **같은 셸**에서 실행한다. CLI override를 쓰면 사용자 기본 provider가 Lumen이 아니어도 이 실행만 Lumen으로 연결한다. Codex CLI는 기본적으로 provider 호스팅 `web_search` 도구를 함께 보내고 Lumen API 키는 이를 `403 server_tool_not_allowed_for_key`로 거부하므로 `-c web_search=disabled`를 함께 지정한다. 이 설정은 Codex CLI 0.160.0과 0.170.0에서 `--strict-config`와 함께 동작함을 확인했다.

```bash
codex --strict-config -c model_provider=lumen -c web_search=disabled -m "replace-with-active-Responses-model-ID"
```

사용자 설정의 최상위 `model`이 사용할 Lumen Responses 공개 모델 ID이고 선택한 profile·project 설정이 이를 덮어쓰지 않으면 다음처럼 실행한다. 설치기가 기본 모델 변경을 제안해도 기존 모델은 기본적으로 보존하며, 변경은 사용자 opt-in과 백업을 거친다. `model_provider=lumen`만으로 모델이 자동 선택되지는 않는다. 기존 다른 모델 또는 model override가 있으면 위의 `-m`을 사용한다.

```bash
codex --strict-config -c model_provider=lumen -c web_search=disabled
```

Codex는 full-input Responses tool continuation을 Lumen에 보낸다. 브라우저·curl은 정상인데 Codex만 TLS 연결 오류로 실패할 때 `CODEX_CA_CERTIFICATE`에 **자기 장치가 신뢰하는 검증 가능한 PEM CA 번들**을 지정한다. macOS의 확인된 경로와 Debian/Ubuntu 계열 Linux의 일반적인 경로는 다음과 같다. 파일 존재·읽기 가능 여부를 먼저 확인하고 배포판이 다르면 해당 장치의 경로를 사용한다. TLS 검증을 끄지 않는다.

```bash
# macOS
export CODEX_CA_CERTIFICATE="/private/etc/ssl/cert.pem"

# Linux · Debian / Ubuntu 계열
export CODEX_CA_CERTIFICATE="/etc/ssl/certs/ca-certificates.crt"
```

인증서 오류가 없는 장치에 수동 override를 강요하지 않는다. CLI 환경과 셸 프로필 설정이 Codex 데스크톱 앱에 적용된다고 주장하지 않는다.

### Claude Code CLI (Anthropic Messages)

현재 Claude Code는 Lumen의 ordinary Anthropic Messages endpoint에 일반 API 키로 직접 연결한다. 키를 분실했다면 목록 prefix 대신 새 키를 발급한다. 모델 선택창에서 **활성 Anthropic Messages 호환 모델**의 공개 API ID를 복사한다. 먼저 아래 한 줄만 실행하고 표시되지 않는 프롬프트에 전체 키를 입력해 Enter를 누른다. 다음 명령과 함께 붙여 넣으면 다음 명령이 키로 입력될 수 있다.

```bash
printf 'Lumen API key: '; read -rs LUMEN_API_KEY; printf '\n'; export LUMEN_API_KEY
```

그다음 placeholder를 선택한 모델 ID로 바꾸고 같은 셸에서 실행한다.

```bash
export LUMEN_MODEL="replace-with-active-Anthropic-model-ID"
export ANTHROPIC_BASE_URL="https://lumen.example"
export ANTHROPIC_AUTH_TOKEN="$LUMEN_API_KEY"
export ANTHROPIC_MODEL="$LUMEN_MODEL"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$LUMEN_MODEL"
export ANTHROPIC_DEFAULT_OPUS_MODEL="$LUMEN_MODEL"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$LUMEN_MODEL"

# 같은 공개 모델 ID가 여러 provider에 있을 때만 설정한다.
# export LUMEN_PROVIDER="replace-with-provider-id"
# export ANTHROPIC_CUSTOM_HEADERS="X-Lumen-Provider: $LUMEN_PROVIDER"

claude
```

설정 화면의 복사 명령은 discovery가 반환한 Anthropic base URL을 그대로 사용한다. Lumen은 Claude Code가 보내는 native tool/thinking block, `context_management`, `output_config`, `anthropic-*` protocol header를 Anthropic-format provider 경계까지 보존하되 caller의 `Authorization`/`x-api-key`는 upstream provider credential로 전달하지 않는다. Current Claude Apps Gateway의 `/login`은 위 직접 API 경로와 다른 제품이며 Lumen custom device endpoint로 대체할 수 없다.

### API 키와 모델 ID

1. **설정 → API 키 → 새 API 키** 또는 `/dashboard/chat/settings?section=apikeys`에서 개인 키를 발급한다. 프로젝트를 고르지 않고 현재 세션의 허용 scope, 선택적 이름, 만료, 월 크레딧 한도를 지정한다. 평문 키는 발급 직후 한 번만 표시한다. 폐기 키는 기본 숨김이며 만료와 폐기는 별도 상태다. 이름 변경과 월·주간 키 한도 수정은 같은 화면에서 수행하며 다른 사용자 키는 여기에 표시하지 않는다. 도메인 매니저는 **사용자·접근 관리 → API 키 관리**에서 서비스 키를 발급·폐기하거나 구성원 개인 키 metadata를 조회할 수 있다.
2. 메시지 작성창의 **모델 선택**에서 원하는 모델 옆의 **ID 복사**를 누른다.
3. 복사되는 **API ID**는 `api_model_name`이다. 표시 이름, 내부 숫자 ID, 운영용 `model_name`/LiteLLM route가 아니며 따옴표·`model=` 접두사를 포함하지 않는다.
4. 목록의 **Provider**는 `api_provider`다. 같은 공개 API ID가 여러 provider에 있을 때 SDK 요청의 `provider` 선택자로 사용한다.
5. **ID 복사**는 선택 모델을 변경하거나 선택창을 닫지 않는다. 다음 웹 메시지의 모델을 바꾸려면 모델 이름을 선택한다.
6. 실행 환경의 `LUMEN_API_KEY`에 발급 키를, `LUMEN_MODEL`에 복사한 API ID를 설정한다. route 충돌 시 `LUMEN_PROVIDER`에 Provider를 설정한다. 키를 소스·노트북 출력·로그에 기록하지 않는다.

호환 API는 API 키를 사용하며 Keystone 토큰은 사용하지 않는다. 기본 scope는 모델 조회용 `models:read`와 completion용 `compat:completions:write`다.

개인 키 사용량은 해당 사용자에게 청구된다. 대시보드 모델 요청과 서비스 키 사용은 같은 도메인의 선불 크레딧에 청구된다. 풀 월 한도의 `null`은 생략 가능한 한도 자체를 해제하고 `0`은 새 이용을 차단한다. 도메인 매니저 한도는 시스템 관리자 상한을 초과할 수 없다. 관리자 충전 확인에는 대상 도메인 ID·금액·메모를 표시한다. 충전 결과가 불명확하면 같은 요청의 본문과 `Idempotency-Key`를 재사용하며, 다른 본문과 같은 키는409를 반환한다. 전송 직전 관리자 사용자 ID·도메인·요청 키·금액·메모(자격 증명 없음)를 브라우저 `localStorage`에 기록하므로 응답 유실 뒤 새로고침·재방문해도 같은 관리자·도메인에만 "확인되지 않은 충전"이 표시된다. 기록을 쓰고 다시 읽어 일치하지 않으면(저장소 차단·용량 초과 포함) 충전을 보내지 않는다. 다른 탭이 같은 관리자·도메인에 다른 키의 미확인 기록을 남겼으면 덮어쓰지 않고 그 기록을 가져와 표시하며 새 충전을 보내지 않는다. 전송 직전 취소되어 네트워크에 나가지 않은 첫 전송은 기록을 남기지 않는다. 화면은 자동 재시도하지 않는다. 다시 확인은 시스템 관리자 전용 `GET /v1/admin/domain-pools/{domain_id}/topups/{idempotency_key}`(BFF `/api/v1/chat/admin/...` 그대로 전달, 키는 `[A-Za-z0-9_-]{1,120}`만 허용)로 그 키의 원장 항목을 조회한다. `found: true`면 금액·반영 후 잔액·시각을 보여 주고 확인된 충전으로 기록을 지운다. `found: false`는 "아직 반영되지 않음"일 뿐이라 늦게 도착한 원래 요청이 나중에 반영될 수 있으므로 기록을 유지하고 같은 키 재시도와 다시 확인만 제공한다. 기록은 확인된 성공, 첫 전송의 확정 거절, 원장 조회 `found: true`에서만 지운다. 재시도·조회의 401/403/408/429/5xx/네트워크 오류는 원래 요청에 대해 아무것도 알려 주지 않으므로 기록을 유지한다. 보류 항목 삭제는 같은 키 재시도가 확정 4xx로 거절된 뒤 다시 확인이 `found: false`를 돌려주고, 관리자가 중복 충전 위험을 감수한다는 문구를 직접 입력했을 때만 가능하다. 키·풀 BFF 응답은 `no-store`이고 Lumen의 원본 상태/오류 코드는 보존한다. Afterglow와 Lumen이 현재 권한을 독립적으로 확인하며 추가 신뢰 헤더는 없다.

Personal 도메인에는 크레딧 풀이 없다. 대시보드는 현재 작업 도메인(`available_domains[].kind === "personal"`)을 기준으로 채팅 입력창과 Studio에 조직 전환·생성 안내를 미리 표시하고 전송·실행과 메시지 재시도·재생성을 비활성화한다. 대화 기록(버전 이동·분기 포함)·에이전트·연결·Vault·API 키 관리는 청구 대상이 아니므로 막지 않는다. 이 판단은 표시용이며 허용 여부는 Lumen이 결정한다. Lumen은 풀이 없거나 부족한 도메인을 `domain_credit_insufficient`로 거부한다. 응답 형태는 경로마다 다르다. 채팅 run 생성은 본문 `detail`/`code`(BFF `ChatHttpError.code`), native Studio와 실시간 세션 생성은 HTTP 402·409·429의 `detail`, durable run은 `run.failed.error_code`, 연결된 실시간 WebSocket은 종료 코드 `4429`(사유 `domain_credit_insufficient`)로 전달한다. 대시보드는 상태 코드와 관계없이 이 코드를 개인 프로젝트에서는 조직 전환 안내로, 조직에서는 "도메인 크레딧이 부족합니다. 도메인 관리자 또는 시스템 관리자에게 충전을 요청하세요."로 표시한다.

`/api/v1/chat/realtime/ws` relay는 Lumen의 종료 코드 중 애플리케이션 범위 `4000`–`4999`와 `1000`·`1001`·`1008`·`1011`만 브라우저에 그대로 전달하고, 종료 사유는 UTF-8 123바이트 이내에서 글자 단위로 자른다. 그 밖의 코드나 종료 frame 없는 비정상 종료는 사유 없이 `1011`로 닫는다. BFF 내부 예외 문구는 종료 사유로 보내지 않는다.

- OpenAI 인증: `Authorization: Bearer <API 키>`
- Anthropic 인증: `x-api-key: <API 키>`

SDK는 `.env` 파일을 자동으로 읽지 않는다. 로컬 테스트에서 `.env`의 `LUMEN_TEST_API_KEY`를 쓰려면 예제 실행 전에 다음처럼 명시적으로 읽는다 (`python -m pip install python-dotenv` 필요).

```python
import os

from dotenv import dotenv_values

os.environ["LUMEN_API_KEY"] = dotenv_values(".env")["LUMEN_TEST_API_KEY"]
os.environ["LUMEN_MODEL"] = "gpt-5.6-luna"
# os.environ["LUMEN_PROVIDER"] = "perplexity"  # 같은 공개 ID가 여러 provider에 있을 때만
```

### Lumen 공개 엔드포인트

아래 경로는 Afterglow 대시보드 주소가 아니라 Lumen의 공개 API 주소를 기준으로 한다.

| 형식 | 메서드 · 경로 | 설명 |
| --- | --- | --- |
| Discovery | `GET /v1/compat` | SDK/Gateway별 연결 정보, 인증 scope, stream 안내 |
| OpenAI | `GET /v1/models` | API 키로 사용 가능한 모델 조회 |
| OpenAI | `POST /v1/chat/completions` | 일반·스트리밍 Chat Completions |
| OpenAI | `POST /v1/responses` | stateless Responses object와 native SSE events |
| Codex | `POST /v1/responses` | custom `responses` provider의 text·function-call·full-input continuation |
| Anthropic | `POST /v1/messages` | Anthropic-native 일반·스트리밍 Messages |
| Anthropic | `POST /v1/messages/count_tokens` | Anthropic-native input token count |
| Legacy Lumen device API | configured base의 `/oauth/device/code`, `/oauth/token`, `/v1/messages` | custom 24시간 credential protocol. Claude Code 2.1.278의 current Apps Gateway login과 호환되지 않으며 연결 가이드에 노출하지 않음 |

`GET /v1/models`의 `data[].id`가 SDK의 공개 `model` 값이고 `data[].providers`는 같은 ID를 제공하는 활성 `api_provider` 선택자 목록이다. 실제 연결 방식인 `provider_type`이나 표시 이름이 아니다. 모델 선택창에서 복사한 API ID와 같은 값이다. OpenAI 전용 가상 모델 `lumen`이 목록에 있다면 서버 기본 모델을 사용하는 durable 실행을 의미한다. 특정 모델을 호출하거나 Anthropic 예제를 실행할 때는 모델 선택창에서 복사한 공개 API ID를 사용하고 내부 route는 사용하지 않는다.

### 실행 가능한 Python 예제

먼저 `python -m pip install openai anthropic`으로 SDK를 설치하고 위 환경 변수를 설정한다. 아래 코드는 실제 요청을 보내며 API 사용량이 차감된다. 다른 배포에서는 `base_url`만 그 서버의 discovery 값으로 교체한다.

#### OpenAI

```python
import os

from openai import OpenAI

with OpenAI(
    base_url="https://lumen.dmslab.re.kr/v1",
    api_key=os.environ["LUMEN_API_KEY"],
) as client:
    response = client.chat.completions.create(
        model=os.environ["LUMEN_MODEL"],
        messages=[
            {"role": "user", "content": "Write a short poem about the ocean."}
        ],
        extra_body={"provider": os.environ["LUMEN_PROVIDER"]}
        if os.environ.get("LUMEN_PROVIDER")
        else None,
    )
    print(response.choices[0].message.content)
```

스트리밍은 `stream=True`로 요청한다. 선택적으로 `stream_options={"include_usage": True}`를 지정하면 마지막 usage chunk를 받을 수 있다.

```python
import os

from openai import OpenAI

with OpenAI(
    base_url="https://lumen.dmslab.re.kr/v1",
    api_key=os.environ["LUMEN_API_KEY"],
) as client:
    with client.chat.completions.create(
        model=os.environ["LUMEN_MODEL"],
        messages=[{"role": "user", "content": "Write a short poem about the ocean."}],
        stream=True,
        stream_options={"include_usage": True},
        extra_body={"provider": os.environ["LUMEN_PROVIDER"]}
        if os.environ.get("LUMEN_PROVIDER")
        else None,
    ) as stream:
        for chunk in stream:
            for choice in chunk.choices:
                print(choice.delta.content or "", end="", flush=True)
```

#### Anthropic

```python
import os

from anthropic import Anthropic

with Anthropic(
    base_url="https://lumen.dmslab.re.kr",
    api_key=os.environ["LUMEN_API_KEY"],
) as client:
    response = client.messages.create(
        model=os.environ["LUMEN_MODEL"],
        max_tokens=1024,
        messages=[
            {"role": "user", "content": "Write a short poem about the ocean."}
        ],
        extra_body={"provider": os.environ["LUMEN_PROVIDER"]}
        if os.environ.get("LUMEN_PROVIDER")
        else None,
    )
    for block in response.content:
        if block.type == "text":
            print(block.text)
```

Anthropic 스트리밍은 client가 열린 상태에서 `client.messages.stream(...)` context manager와 `stream.text_stream`을 사용한다.

### 기능 및 제한

- Provider 모델 ID의 호환 completion은 stateless 요청이다. `messages`에 필요한 대화 이력을 전달한다.
- 다른 공통 분모(타 provider)가 없는 모델(예: Perplexity 단독 제공 모델인 `sonar`, `kimi-k3`, `deepseek-v4-flash-0731`)은 `provider` 인자 없이 모델명만으로 정상 라우팅된다. 복수 provider가 동일 공개 ID를 제공하는 충돌 상황에서만 `provider` 선택자가 필수다.
- 실시간 웹 검색 기능을 지원하는 모델(예: Perplexity Agent API 및 Sonar 모델)은 요청 시 `web_search` 도구가 자동으로 활성화되어 모델이 최신 정보 검색이 필요할 때 자동으로 웹 검색을 호출한다.
- 관리자 페이지 모델 목록에서도 중복 provider 접두사가 정리된 간결한 이름과 실시간 웹 검색(`Search`) 등 기능 배지가 표시된다.
- 이미지 입력은 vision 지원 모델에서 사용한다.
- 사용량·키별 한도·월 쿼터는 Lumen 정책을 따른다. API 사용량은 웹과 분리해 집계된다.

- `max_tokens` 상한은 서버 정책을 따른다. 폐기된 키는 인증에 사용할 수 없다.
- Discovery의 공개 주소는 SDK 연결 설정이며, health 응답만으로 모델/provider 실행 성공을 판정하지 않는다.

### 모델 발견·검토·등록

관리자 `GET /api/v1/chat/admin/providers/{provider_id}/available-models`는 Lumen의 동일 `/v1/admin/providers/...` 응답을 그대로 전달한다. `models`·`source` 외에 `provider_id`, `fetched_at`, `live_status`, `complete`, safe `error`, 최소 `candidates` metadata를 반환한다. 정상 빈 live 응답은 그대로 유지한다. Live 실패·한도 초과·중간 페이지 실패에는 정적 fallback이나 부분 목록을 주지 않으며, 정적 후보는 미지원 인증/설정에서만 제공한다. 발견된 ID는 가격·고급 capability·추론 성공을 보증하지 않는다. Discovery는 등록된 모델이나 가격을 수정하지 않는다.

신규 후보는 선택 후 provider·ID·표시명과 수동 입력/출력 가격을 검토해 기존 `POST /api/v1/chat/admin/models`로 등록한다. 두 가격을 명시한 경우 등록·활성화할 수 있고, 미확인은 `is_active:false`로 저장한 뒤 기존 가격 수정 또는 models.dev 명시적 mapping을 거쳐 활성화한다. 수동 ID 입력과 독립 optional cache 단가도 유지한다. 알 수 없는 가격은 Lumen admission에서 차단하고 다른 모델의 가격·기능을 이름 유사성으로 추정하지 않는다. API context/token limit은 검토 참고 정보이며 고급 기능 override를 자동 생성하지 않는다.

Discovery 응답은 generation, provider, token/project와 화면 수명으로 격리한다. 순차 등록은 시작 시 provider·credential scope·모델 선택을 고정하며 provider/scope 전환 후 남은 등록을 중단한다. 오래된 성공·실패·finally가 새 provider의 목록·선택·loading을 바꾸지 않는다. 일부 등록 실패는 성공 항목과 구분한다.

관리자 모델 변경 후 `chatModels.ts`가 같은 탭과 BroadcastChannel을 통해 목록 무효화 신호만 보낸다(credential·model payload 저장 없음). 열린 `ChatPanel`은 이 신호와 focus/visible/online 복귀, 모델 선택기의 **목록 새로고침**으로 active 목록을 다시 읽고 유효한 선택을 보존한다. 사라진 선택만 저장된 유효 모델 또는 첫 가용 모델로 대체한다. 세대·token/project fence가 늦은 응답을 버리고 일시적 조회 실패는 현재 목록을 비우지 않으며 선택기 안에서 오류와 재시도를 제공한다.

### 관리자 quota·사용량·provider 결제 화면

`/admin/chat/users`(사용자 통계)는 도메인을 고르지 않아도 `GET /api/v1/chat/admin/stats/user-usage`로 이번 달(`7일`·`30일`·`90일` 선택) 사용량이 많은 사용자와 서비스 키부터 보여 준다. 서비스 키는 Lumen 장부의 행위자(`lumen:key:<id>`)라 키 이름·prefix·소유 도메인과 함께 사용자 행으로 나오며 비용은 도메인 풀이 부담하므로 개인 한도 조정 대신 안내만 표시하고 키별 한도는 소유 도메인이 관리한다. 행의 사용자는 이름(없으면 이메일)과 짧은 ID, 이메일, 소속 Keystone 도메인으로 식별하며 Lumen이 서비스 신원으로 사용자별 조회한 `identity_status`가 `not_found`면 "Keystone에 없음", `unavailable`이면 "신원 확인 불가"(삭제로 단정하지 않음), 계정이 비활성이면 "비활성 계정"을 표시한다. 행마다 입력·출력·전체 token, 요청·대화 수, 차감 credit과 USD 원가, 도메인 풀 부담분, 마지막 사용 시각, 도메인을 보여 주고 도메인·정렬(금액/token/요청)로 좁힐 수 있다. 같은 행에서 Lumen quota envelope의 시스템 기본 월 한도와 사용자 개인 override를 분리해 월 한도 사용률·주간 한도를 보며 **한도 조정**과 **기본값 복원**을 한다. `기본값 복원`은 해당 지갑의 월·주간 설정만 `NULL` 상속 상태로 되돌리며 과거 usage ledger를 삭제하지 않는다. 독립 주간 ceiling이 없으면 **월 한도 내 무제한**으로 표시하지만 Lumen 월 admission은 계속 강제된다. 환산 안내는 Lumen이 반환한 `credit_per_usd`, `usd_per_credit`을 사용하므로 frontend 상수가 아니다. 이 목록은 사용 기록이 있는 행위자만 포함하므로 해당 기간에 쓰지 않은 사용자는 나오지 않고 기본 한도를 따른다.

`/admin/chat/domains`(도메인 통계)는 `GET /api/v1/chat/admin/stats/domain-usage`로 도메인별 토큰·요청·크레딧·도메인 풀 부담분·활성 사용자와 서비스 키 수를 기간별로 보여 주고, 도메인 카드에서 **사용자별 사용량 보기**로 그 도메인의 사용자·서비스 키별 내역(`user-usage?domain_id=`)을 연다. 같은 카드에서 선불 풀을 충전하고 월 상한·활성 상태를 수정한다. 도메인이 없는 사용량은 두 카드로 나눈다: **개인 API 키 사용량**(개인 키는 도메인이 아니라 소유자에게 속하고 소유자 지갑에서 차감되므로 도메인 풀과 도메인 합계에 포함되지 않음)과 **도메인 미기록**(Lumen이 도메인을 기록하기 전의 행). 개인 API 키 카드는 그 키를 쓴 사용자(이름·이메일·키 이름·요청 수)를 함께 보여 준다. 사용자 통계의 행은 사용한 개인 API 키 이름과 웹/API 요청 수를 보여 준다. `/admin/chat/stats`(채팅 통계)는 모델별 사용량을 상위 10개만 먼저 보여 주고 **전체 보기**에서 모두 열며(검색은 전체 모델에 적용), 사용자별 표는 없다. 별도 서비스 키 인벤토리 화면은 없다: 서비스 키는 소유 도메인의 매니저가 관리하고 관리자는 사용자 통계·도메인 통계에서 사용량으로 본다.

사용자 행의 **사용량**은 modal을 열어 `7d`, `30d`, `90d`, `1y`, 전체 기간과 web/API source를 필터링한다. 모델별 및 source별 aggregate와 timestamp, 입력/출력/총 token, raw USD, 차감 credit, API key attribution이 있는 cursor ledger를 표시한다. 숫자는 Lumen immutable usage log의 projection이며 Afterglow가 별도 accounting state를 저장하지 않는다.

`/admin/chat/models`의 모델 등록 form과 **가격 수정** modal은 모델 종류와 무관하게 텍스트 입력·출력 단가를 각각 저장한다. 한 방향만 설정하거나 해제할 수 있고 빈 값은 미설정이며 명시적인 `0`과 다르다. 기존 `model_kind=text` 또는 종류가 없는 레거시 이미지·음성 모델에도 같은 저장 규칙을 적용하며 모델명으로 종류를 추정하거나 실행 capability를 바꾸지 않는다. 가격 수정은 바뀐 텍스트 key만 보내고 기존 값을 비우면 해당 key를 `null`로 보내며, 다른 방향·캐시·미디어 단가는 그대로 보존한다. Text 모델에 수동 텍스트 단가가 하나라도 남으면 `manual`, 둘 다 해제하면 미설정 출처가 된다. 입력·출력 key를 수정하면 models.dev metadata가 해제되므로, 캐시·미디어만 수정할 때에는 텍스트 key를 보내지 않는다. 저장 허용과 실행 허용은 별개다. Text admission은 여전히 fallback을 포함한 실제 입력·출력 단가를 모두 요구하고 media admission은 사용하는 텍스트 방향과 해당 모달리티 단가를 확인한다.

조회 후보의 **비활성으로 저장**도 단방향 텍스트 단가를 허용한다. **가격 확인 후 등록·활성화**는 기존대로 텍스트 모델의 입력·출력 단가를 모두 명시해야 하며, 미디어 후보의 실행을 discovery metadata만으로 허용하지 않는다.

입력·출력 가격 아래에는 선택 항목인 **프롬프트 캐시 단가**(캐시 읽기, 캐시 쓰기 5분, 캐시 쓰기 1시간, USD / 1M tokens)가 있다. 세 항목은 서로 및 텍스트 단가와 독립이다. 음수가 아닌 일반 소수(`^\d+(\.\d+)?$`)만 받고, 오류는 제출 전에 `Field` error로 표시한다. 입력한 문자열은 trim만 하고 float로 변환하지 않은 채 전달하며, 정밀도 한도는 Lumen이 검증한다. 등록 시 비운 캐시 항목은 보내지 않는다. 가격 수정은 prefill과 달라진 key만 보내고 기존 값을 비우면 `null`로 해제하며, 손대지 않은 항목은 보내지도 검증하지도 않는다. 바뀐 항목이 없으면 요청 없이 닫는다. Lumen이 저장된 캐시 0을 `0E-10` 같은 지수 표기로 돌려주면 목록과 prefill은 `0`으로 표시한다. 모델 목록은 설정된 캐시 단가를 표시하고, 설정되지 않은 항목은 캐시 token이 단가 설정 전까지 0 USD로 청구된다고 표시한다. 응답에 cache key 자체가 없으면(cache 단가 이전 Lumen) 0 USD 안내 대신 미지원으로 표시하고 가격 수정의 cache 입력을 숨기며, 불러온 모델이 모두 그런 응답이면 등록 form의 cache 입력도 숨긴다. models.dev 가져오기는 여전히 캐시 단가를 적용하지 않고 가격 수정에서 설정하도록 안내한다. Afterglow BFF는 모델 schema 없이 요청·응답 byte를 그대로 전달한다(`backend/tests/contracts/test_lumen_proxy.py`). 배포 순서는 Afterglow frontend → cache 단가를 지원하는 Lumen이다. 새 Lumen은 `usage.updated`에 `cache_read_input_tokens`, `cache_creation_5m_input_tokens`, `cache_creation_1h_input_tokens`, `advisor_cache_read_tokens`, `advisor_cache_creation_5m_tokens`, `advisor_cache_creation_1h_tokens` component를 보내며, 이 kind를 모르는 이전 frontend의 strict parser(`frontend/src/lib/api/chatContracts.ts`)는 그 event에서 멈춰 캐시 토큰이 있는 web run을 완료하지 못한다. 새 frontend는 이전 Lumen에서도 동작한다: 모델이 하나 이상 로드되면 cache key가 없는 응답을 미지원으로 표시하고 cache key를 보내지 않는다. 모델이 하나도 없으면 Lumen 버전을 구분할 수 없어 등록 form이 cache 입력을 유지하므로, 이전 Lumen에서 cache 단가를 채워 첫 모델을 등록하면 Lumen이 422로 거절한다.

미설정 text cache의 기존 과금 규칙은 `model_kind=text`에 해당한다. Image/TTS/STT/realtime은 적용하는 text 방향의 실행 가격만 필요하다. 종류별 discovery/등록/목록 필터와 전용 가격 modal에서 image/audio `input_per_million`, `cache_read_per_million`, `output_per_million`을 `media_pricing.token_rates`에 독립 저장하며 빈 값은 explicit 0과 다르다. Text cache 열은 그대로 보존하고 JSON의 바뀐 leaf만 merge해 unknown metadata·다른 기준 가격·시간 alias를 지우지 않는다. Media token 과금 중 사용한 cache rate가 없거나 usage split이 불명확하면 0/다른 가격으로 대체하지 않고 Lumen이 정산을 미확정으로 남긴다.

이미지 모델의 등록 검토·직접 등록·가격 수정은 **요금 적용 방식**을 `토큰 단위` 또는 `이미지 단위` radio로 고른다. 토큰 단위는 OpenAI 가격표와 같은 두 그룹을 USD / 1M tokens로 표시한다. **텍스트 토큰**의 입력·캐시 입력은 기존 `input_price_per_million`·`cache_read_price_per_million` 열에, **이미지 토큰**의 입력·캐시 입력·출력은 `media_pricing.token_rates.image`에 저장한다. 이미지 모델에는 modality checkbox가 없으며, 오디오 토큰 그룹은 catalog modality나 저장 값이 있을 때만 보인다. 이미지 단위는 기본 이미지 단가와 정확한 `size:quality` 변형 단가를 그대로 제공한다. Lumen 이미지 단위 실행은 모델이 지원하는 정확한 `size:quality`의 양수 변형 단가만 사용한다(예: Gemini 2.5는 `auto`만). 화면은 기본 단가만 있는 등 명백히 비어 있는 draft만 막고, 실제 활성화 준비는 Lumen의 `image_pricing_readiness`(`ready`, `reason`, `executable_variants`, `unsupported_variants`, `supported_variants`)를 따른다. **가격 확인 후 등록·활성화**는 이미지 모델을 먼저 비활성으로 만들고 응답이 `ready`일 때만 `is_active: true`로 PATCH한다. 준비되지 않으면 비활성으로 남기고 사유와 지원하지 않는 변형을 검토 항목에 표시하며, 가격 수정 화면은 지원 변형 목록과 지원하지 않는 저장 변형을 inline으로 표시한다. 목록의 활성화도 준비되지 않은 이미지 모델이면 사유를 보여 주고 요청하지 않는다. 방식을 바꿔도 두 draft가 유지되고 저장 시 선택한 방식만 적용한다.

**직접 등록**도 이미지 모델은 `is_active: false`로 만든 뒤 응답 readiness가 `ready`일 때만 활성화한다(Lumen은 `is_active` 생략 시 활성으로 만든다). Lumen이 활성화나 활성 행을 준비되지 않은 상태로 만드는 저장을 HTTP 409 `detail.code = "image_pricing_not_ready"`(`reason`, `unsupported_variants`)로 원자적으로 거부하면 등록 검토·직접 등록·목록 활성화·가격 수정 모두 사유와 지원하지 않는 변형을 표시하고 행을 기존 상태(비활성)로 둔다. 가격 수정 화면은 거부된 draft를 유지한다.

같은 provider·kind의 native catalog 항목이 있으면 검토 화면이 catalog 방식(GPT Image 2.6은 토큰 단위)과 공식 가격을 입력란에 미리 채우고 **공식 가격**으로 표시한다. 손대지 않은 공식 leaf는 요청에서 빠져 Lumen catalog 갱신을 계속 따른다. 수정한 leaf만 수동 가격(manual > official)으로 보내며, 필드별 **공식 가격으로 복원**은 해당 leaf를 다시 생략하거나 기존 저장 값에 `null`을 보낸다. 이 UI가 저장하는 이미지 미디어 가격은 `media_pricing.override_mode: "leaf"` 희소 patch이고 Lumen이 catalog 위에 leaf별로 overlay한다. Mode가 없는 기존 행은 **수동 가격 (미디어 단가 전체)**으로 표시하고 기존 replace 의미로 바뀐 leaf만 merge하며, 관리자가 명시적으로 선택할 때만 leaf mode로 전환한다. 가격 수정 화면은 Lumen 응답의 저장 값(`media_pricing`, text 가격 열)과 `catalog_entry.token_pricing`/`media_pricing`을 비교해 출처를 표시한다.

OpenAI 이미지 토큰 방식은 `reservation_usd`를 비워도 Lumen이 요청별 bounded hold를 계산하므로 저장할 수 있다. 다른 provider는 양수 예약 상한이 필요하다. 이미지 단위로 저장하면 Lumen 규칙에 따라 저장된 예약 상한을 지운다. 활성화 준비는 텍스트 입력과 이미지 출력 단가를 요구하며 이미지 편집은 이미지 입력 단가도 필요하다는 안내를 inline으로 표시한다. 이미지 캐시 입력 단가는 저장할 수 있지만 현재 direct Images API는 캐시된 이미지 token을 별도로 보고하지 않으므로, provider가 분리된 cached image count를 보고할 때만 청구된다.

과금 기준은 image unit, audio duration/characters, realtime session, 실제 provider tokens를 분리한다. `audio_{input|output}_per_{second|minute|hour}`, `realtime_{input|output}_per_{second|minute|hour}`, `realtime_session_per_{second|minute|hour}`는 선택 단위를 정확한 Decimal 문자열로 보존하며 충돌 alias는 Lumen이 거부한다. Session은 최대 연결 시간만큼 예약하고 실제 경과 시간을 분 올림 없이 청구하며 PCM 합계를 더하지 않는다. Tokens의 양수 `reservation_usd`는 요청/세션 전체의 자금 상한으로 사용 단가가 아니다. 실제 modality 상세가 없으면 추정하지 않으며 OpenAI Images output split 누락은 paid unknown hold, OpenAI binary TTS/whisper-1 token basis는 I/O 전 거부한다. 기존 media omission은 legacy unit/duration이다. 가격 설정은 새로운 실행 protocol을 추가하지 않는다.

새 Lumen ledger의 `image_*_tokens`, `audio_*_tokens`, `audio_input_characters` 및 `realtime_session_seconds`는 대응 frontend strict parser가 필요하다. 세션 원문·마이크 recording persistence를 추가한 변경은 아니다. 배포·유료 호출 없이 synthetic identity/catalog의 실제 관리자 HTTP와 SQLite를 연결해 image 선택/등록/활성/가격 저장·재열기, exact hourly audio/session rate, no-op save, 숨겨진 선택 초기화와 390px modal을 확인했다. 운영 사용자 인증이나 provider 청구서를 검증한 결과가 아니다.

`/admin/chat` provider 설정은 모든 configured provider에 Lumen 귀속 일·주·월·누적 request/token/raw USD cost를 표시한다. 별도 `계정 크레딧` 영역은 DeepSeek가 공식 반환한 통화별 총 잔액·구매 충전액·지급 credit을 표시하고, OpenRouter는 inference key의 limit/remaining을 account balance와 명확히 구분한다. Direct OpenAI/Anthropic의 공식 organization report는 비용·요청·token 사용량만 제공하므로 현재 잔액이나 충전액을 사용량에서 역산하지 않고 `공식 API 조회 미지원`과 결제 console action을 표시한다. Gemini와 그 밖의 console-only provider도 같은 fail-honest 규칙을 따른다. Subscription credential, custom OpenAI-compatible base, local/unknown provider에는 오인 가능한 결제 링크를 제공하지 않는다. 결제 상태 조회 실패는 provider CRUD·실행 상태를 바꾸지 않으며 secret이나 upstream 원문 오류를 표시하지 않는다.

### 실제 검증 기록

2026-09-06, `LUMEN_TEST_API_KEY` 및 `gpt-5.6-luna`로 TLS 검증을 유지하고 확인했다.

- OpenAI SDK 3.8.0: 모델 목록 HTTP 200, 일반 completion HTTP 200 및 시 응답, 스트리밍 HTTP 200 및 `finish_reason="stop"`/usage.
- Anthropic SDK 1.4.0: 일반 completion HTTP 200, 스트리밍 완료 및 `stop_reason="end_turn"`.
- 수정된 Afterglow 설정 화면에서 렌더링된 두 Python 예제를 그대로 추출해 실행했으며 모두 실제 응답을 출력했다.
- 2026-09-08 합성 provider HTTP 경계에서 OpenAI·Anthropic SDK 요청이 공개 ID와 `provider="perplexity"`를 Lumen resolver에 전달하고 Perplexity Agent API `/v1/responses` transport로 실행되며 응답 model은 공개 ID를 유지함을 확인했다. 실제 provider credential이나 외부 배포는 사용하지 않았다.
- 2026-09-20 설치된 Codex CLI 0.154.0을 격리된 Lumen process stack과 합성 provider에 직접 연결해 text turn과 실제 `exec_command` function call, `function_call_output`을 포함한 full-input 후속 요청, 최종 응답을 확인했다. `prompt_cache_key`는 provider로 전달되고 로컬 session/turn 정보가 든 `client_metadata`는 Lumen 경계에서 제거됐다. 이는 실제 Codex wire 호환성 증거이며 live 외부 provider·Keystone 배포 증거는 아니다.
- 2026-09-20 설치된 Claude Code 2.1.278을 격리된 Lumen process stack과 합성 Anthropic provider에 직접 연결해 streaming text 응답과 실제 local `Bash` tool 실행, `tool_result` 후속 요청, 최종 `CLAUDE_TOOL_CONTINUATION_OK`를 확인했다. 최초 실행에서 422를 만든 `context_management`/`output_config` 수용과 `anthropic-*` protocol header 전달을 수정한 뒤 확인했으며, live Anthropic credential·운영 배포 증거는 아니다. 같은 버전의 current Apps Gateway login contract는 Lumen legacy device API와 호환되지 않으므로 UI의 device-login 주장을 제거했다.
- 키 발급·폐기나 서버 배포 설정 변경 없이 검증했다.
- 2026-09-16 provider credit 표시는 focused provider-page 21건과 전체 frontend 1,331건을 통과했다. 실제 Vite surface에 합성 bulk billing boundary를 연결해 light/dark 각각 390·767·768·1023·1024·1440px에서 OpenRouter key-limit provenance, DeepSeek account balance, breakpoint 전환, action 배치와 horizontal overflow 부재를 확인했다. 이는 UI/contract 증거이며 live provider credential이나 배포 검증이 아니다.
- 2026-10-01 CLI bootstrap의 최종 `npm run test:target:js`는 orchestration 102건, Kolla contract 26건, installer 27건을 통과했고 Windows CurrentUser DPAPI/ACL 전용 1건은 macOS에서 명시적으로 skip했다. `npm run test:lumen`은 backend 41건·frontend 131건, focused `ChatApiKeysManager`는 11건을 통과했고 frontend check는 0 errors/warnings, production build도 통과했다. macOS에서 실제 대시보드의 `curl | sh`를 controlling PTY로 실행하고 fresh bash의 키·모델·CA·기본 설정 보존·stale direct-provider key 제거를 확인했다. Linux `python:3.12-slim`에서는 network를 끄고 UID 65534로 실제 installer와 fresh bash를 실행해 HTTPS subpath·private mode를 확인했다. portable PowerShell 7.6.6의 실제 대시보드 `irm | iex`는 non-Windows host를 변경 전에 거부했다. production preview는 두 installer bytes가 source와 동일했고 합성 Chromium 화면은 6개 breakpoint에서 단일 panel·prerequisite·모델 override 안내와 page overflow 부재를 확인했다. 실제 Windows 숨김 입력·DPAPI/ACL·profile startup, authenticated Codex/Claude 요청, 운영 TLS/배포는 미검증이다. 프로젝트 전체 `npm run test:gate`와 commit/push는 수행하지 않았다.
