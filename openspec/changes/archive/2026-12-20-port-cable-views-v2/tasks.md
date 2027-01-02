## Implementation
- [x] #132 전체 diff 목록화, dev(#134/#135)와 비교해 이식·폐기 분류
- [x] Backend `GET /api/v1/admin/physical-paths/cables` + pytest(근거 있는 케이블만, Neutron 포트 조회 0회, tenant 403, 불일치·부분 오류)
- [x] `radialGraph` 선언 케이블·선언 전용 스위치·`ends`, `adjacency.ts`, 지도 근거 범례·tag 충돌 생략·RJ45 glyph, inspector 인접성과 선언 케이블 상세
- [x] 하이퍼바이저 VM 칩, 논리 캔버스 케이블 끝 라벨(겹침 생략)
- [x] i18n `physical-ports` 9개 로케일 9개 키, `infra-topology` `workspace.physicalNotice` 9개 로케일 갱신, experience catalog 재생성, 튜토리얼 `/cables` fixture
- [x] 검증: 관련 vitest·pytest, svelte-check 0 errors, i18n check/scan, Chrome headless에서 임시 하네스로 1440(light/dark)·390px 측정(가로 넘침 없음, tag·라벨 겹침 0, 선언/불일치/LLDP stroke 구분 확인)
- [x] 버전 1.57.4, CHANGELOG ko/en, ARCHITECTURE·DESIGN·API 문서
- 미검증: 운영 OpenStack·실제 스위치(LLDP/SNMP) 데이터, 스크린샷 육안 검토(측정값으로만 확인). 운영 배포 제외.
- 후속 후보: 지도에 인프라 토폴로지 튜토리얼 fixture, 네트워크 상세의 테넌트용 논리 포트 목록(RJ45가 아닌 표현으로).
