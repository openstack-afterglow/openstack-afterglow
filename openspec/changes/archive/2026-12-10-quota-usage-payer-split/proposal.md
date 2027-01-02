# Proposal: 사용자 쿼터 페이지에서 사용량을 한도 대비·결제 주체별로 보인다

## 배경
관리자 `사용자 쿼터` 페이지는 사용자별 이번 달·주 사용 크레딧만 숫자로 보여 주어 제공된 한도 대비 얼마를 썼는지, 그 사용이 개인 지갑과 도메인 크레딧 풀 중 어디서 나갔는지 알 수 없었다.

## 변경
- Afterglow 페이지는 사용량 아래에 한도 대비 사용률 meter(80% 이상 warm, 100% 이상 danger)를 보이고, 주간 한도가 없으면 주간 meter를 생략한다.
- Lumen `GET/PUT/DELETE /v1/admin/quotas` 항목에 `month_`·`week_`의 `wallet_credited_cost`(`payer_domain_id` 없음)와 `domain_credited_cost`(도메인 풀 결제)를 additive로 추가한다. 합은 기존 `*_credited_cost`와 같고 시스템 호출은 제외한다(Lumen `feat/quota-payer-split`).
- Lumen은 월 한도를 지갑+도메인 풀 합계로, 주간 한도는 사용자 본인 지갑 결제분만으로 집행한다. 따라서 월 meter는 총 사용량, 주간 meter는 `week_wallet_credited_cost`(없는 이전 Lumen은 합계)를 한도와 비교한다.
- Afterglow는 필드가 있을 때만 `지갑 X · 도메인 풀 Y`를 표시하며 이전 Lumen과 호환된다. BFF 변경과 migration은 없다.
