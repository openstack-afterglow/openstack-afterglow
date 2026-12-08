# 채팅 사용량 모델·API 키별 집계

## 문제

채팅 설정 사용량 화면은 접근경로(web/API) 누계와 시간 추이만 보여 준다. 실제 원장에는 모델명과 키 ID가 있지만 시간축 그룹 차원과 모델 합계 API는 노출되지 않는다.

## 변경

Lumen usage API가 인증된 self/domain 뷰 범위에서 모델별 합계와 모델/API 키별 시간 버킷을 제공한다. Afterglow는 기간·버킷·그룹을 선택할 수 있는 시간순 차트와 모델별·키별 합계를 표시한다. domain view의 타 구성원 키 이름·접두사는 계속 가린다.

## 범위

읽기 전용. 원장·인증·과금 정책 변경 없음. Lumen이 집계하고 Afterglow는 응답을 표시한다. 시간 범위는 1일·7일·30일·90일·1년이며 시간 버킷은 1일/7일 조회에만 유지한다.

## 검증

Lumen usage route tests, Afterglow ChatUsagePanel/ChatSettings tests, i18n catalog check, Svelte check, architecture guards, responsive browser QA.
