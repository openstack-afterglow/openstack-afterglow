# Proposal: 모델 표시 순서 변경은 실행 중인 run을 막지 않는다

## 배경
관리자 모델 설정에서 카드 순서를 바꾸는 `POST /api/v1/chat/admin/models/reorder`가 해당 프로바이더에 진행 중인 채팅 run이 있으면 Lumen에서 409를 반환해 순서를 저장할 수 없었다. 표시 rank는 frozen run snapshot과 route hash에 들어가지 않으므로 이 차단은 불필요하다.

## 변경
- Lumen `POST /v1/admin/models/reorder`는 provider/model 행 잠금과 expected-order CAS는 유지하고 active-run fence만 적용하지 않는다(Lumen `d2171c5`, `feat/model-reorder-no-run-fence`).
- Afterglow BFF는 투명 프록시이므로 코드 변경이 없다. `ARCHITECTURE.md`와 `docs/api/chat.md`의 계약 설명을 새 동작에 맞춘다.
- 409는 기대 순서·목록 불일치에만 발생한다. 가격·설정 변경의 active-run mutation fence는 그대로다.
