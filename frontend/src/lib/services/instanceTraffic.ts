import type { TutorialPage } from './hpc';

export const instanceTraffic: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '인스턴스나 네트워크별 송수신과 연결 활동을 확인합니다.', sections: [
			{ id: 'open', title: '트래픽 화면 열기', paragraphs: ['사이트에서 기능이 활성화되어 있고 컴퓨팅 노드에 수집기가 설치되어 있어야 합니다. 프로젝트 구성원은 자기 프로젝트의 인스턴스만 조회할 수 있습니다.'], links: [{ label: '인스턴스 트래픽 열기', href: '/dashboard/network/instance-traffic' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '패킷 내용은 읽지 않고 헤더만 집계합니다.', sections: [
			{ id: 'scope', title: '열람 범위', paragraphs: ['인스턴스와 네트워크를 기준으로 집계합니다. 관리자가 별도 관리 화면에서 열람하면 그 사유와 열람 기록을 대상 프로젝트에서 볼 수 있습니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '대상과 조회 기간을 고릅니다.', sections: [
			{ id: 'inspect', title: '트래픽 살펴보기', steps: [
				{ title: '대상 선택', text: ['네트워크 → 인스턴스 트래픽에서 인스턴스나 네트워크를 선택합니다. 상세 화면의 트래픽 바로가기로 대상이 선택된 화면을 열 수도 있습니다.'] },
				{ title: '기간과 지표 확인', text: ['보고 싶은 기간을 고른 뒤 송수신량, 패킷, 연결 시도를 확인합니다. 필요하면 프로토콜·포트·상대 IP의 상세 집계를 확인합니다.'] },
			] },
		] },
		{ slug: 'tips', name: '팁', summary: '연결이 많다는 것과 실패했다는 것을 구분합니다.', sections: [
			{ id: 'compare', title: '한 지표만으로 판단하지 않기', paragraphs: ['응답 없는 연결이나 재설정(RST)이 늘면 같은 기간의 송수신량과 프로토콜·포트 분포를 함께 비교하세요. 집계는 원인 자체를 알려 주지 않습니다.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '권한·수집 상태·조회 기간을 차례로 확인합니다.', sections: [
			{ id: 'missing', title: '대상이나 값이 없을 때', bullets: ['올바른 프로젝트인지, 조회 기간에 인스턴스가 실행 중이었는지 확인하세요.', '수집되지 않은 데이터는 0이 아닙니다. 계속 비어 있다면 관리자에게 해당 노드의 수집기 상태를 문의하세요.'] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Inspect network volume and connection activity by instance or network.', sections: [
			{ id: 'open', title: 'Open instance traffic', paragraphs: ['Your site must enable the feature and run collectors on its compute nodes. Project members can see only instances in their own project.'], links: [{ label: 'Open instance traffic', href: '/dashboard/network/instance-traffic' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'The collectors count packet headers without reading packet contents.', sections: [
			{ id: 'scope', title: 'Who can view traffic', paragraphs: ['Reports aggregate by instance and network. When an administrator uses the separate admin view, the target project can see the access record and its reason.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Choose what to inspect and over which period.', sections: [
			{ id: 'inspect', title: 'Inspect traffic', steps: [
				{ title: 'Select a target', text: ['Open Network → Instance traffic and select an instance or network. The traffic link on a resource details page can open the report with that resource selected.'] },
				{ title: 'Check the period and metrics', text: ['Select a period, then check send and receive volume, packets and connection attempts. Drill into protocols, ports and peer addresses as needed.'] },
			] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Distinguish busy connections from failed ones.', sections: [
			{ id: 'compare', title: 'Compare signals', paragraphs: ['When unanswered connections or resets (RST) rise, compare traffic volume and the protocol and port breakdown for the same period. An aggregate alone does not identify the cause.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Check project access, collector availability and the period.', sections: [
			{ id: 'missing', title: 'A target or measurement is missing', bullets: ['Check that you are in the correct project and that the instance ran during the selected period.', 'Missing measurements are not zero. If the report stays empty, ask your administrator whether the collector is running on the instance’s compute node.'] },
		] },
	],
};
