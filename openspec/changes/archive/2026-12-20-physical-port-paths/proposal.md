# 물리 NIC·스위치 포트와 케이블 경로 시각화 (1.56.0~)

소유자 요청: 인스턴스·네트워크가 실제 물리 NIC 포트와 스위치 포트(포트 정보 포함)를 가진 것처럼 보이고, 참고 화면(Omini/Vantage 네트워크 맵)처럼 케이블로 연결된 모습을 토폴로지와 인스턴스·네트워크·라우터·스위치 상세에 표시한다.

- 데이터 원칙: 케이블은 근거가 있을 때만 그린다. LLDP(observer/SNMP fabric join) 또는 운영자 선언(`infrastructure_declared_links`, migration 120)만 케이블이 되며, 그 외는 "상대 미확인" 점선 stub이다. 연결을 추측하지 않는다.
- 권한: 물리 경로 API와 화면은 시스템 관리자 전용(`require_admin`). 프로젝트 사용자는 스위치·포트·호스트 정보를 보지 못하고 기존 vNIC 화면만 본다.
- 비용: 요청당 Neutron ports 1회·networks batch 1회, agents 60초 cache, fabric snapshot 5초 cache. 포트/호스트별 N+1 금지(테스트로 호출 수 고정).
- 단계: PR1 backend 모델·API·선언 저장소·observer/SNMP 속도·MTU·master 필드. PR2 frontend 재사용 컴포넌트(PortJack·PortStrip·PortPill·CableLink·DeviceChassis)와 인스턴스·네트워크·라우터 상세, 신규 스위치 상세, 인프라 토폴로지 통합.
- 범위 밖: 운영 배포, VLAN membership SNMP polling(Q-BRIDGE-MIB), PoE.
