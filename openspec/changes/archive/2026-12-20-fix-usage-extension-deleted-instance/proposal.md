# 삭제된 인스턴스의 사용 기간 연장 요청 종료 (1.55.17)

운영 로그에서 시스템 승인(`approval=system`)이 503 "내부 서버 오류"로 실패했다. 대상 인스턴스가 요청 당일 사용자에 의해 삭제되어 `review_request`의 fresh `get_server`가 Nova 404(`ResourceNotFound`)를 냈고, `session_scope`가 HTTPException이 아닌 모든 예외를 "storage unavailable; do not retry an uncertain write" 503으로 바꿨다. 요청은 닫히지 않아 대기열에 계속 남았다.

- 승인 시 Nova 404면 요청을 종료 상태 `instance_deleted`(VARCHAR(16), DB 제약·migration 없음)로 commit하고 410을 반환한다. 거절은 Nova를 읽지 않으므로 유지된다.
- `session_scope`는 `SQLAlchemyError`만 503 저장소 장애로 바꾼다.
- Afterglow 삭제 경로(`_record_instance_deletion`)는 `pending`/`deferred` 요청을 best-effort로 닫는다. 목록은 행별 Nova 조회를 추가하지 않는다.
- 프론트엔드 관리자 대기열·도메인 검토 패널은 새 상태 라벨(9개 언어)과 409/410 후 목록 재조회를 제공한다.
- 범위 밖: 운영 배포, Afterglow 밖(Horizon/CLI·만료 스케줄러)에서 삭제된 인스턴스 요청의 일괄 정리(검토 시점에 닫힌다).
