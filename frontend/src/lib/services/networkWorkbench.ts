import type { TutorialPage } from './hpc';

export const networkWorkbench: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '네트워크 토폴로지에서 장치와 연결 경로를 확인합니다.', sections: [
			{ id: 'open', title: '워크벤치 열기', paragraphs: ['콘솔에서 프로젝트를 고르고 네트워크 → 토폴로지를 엽니다. 먼저 현재 구성을 살펴보세요. 장치를 살펴보는 데는 리소스를 만들 필요가 없습니다.'], links: [{ label: '네트워크 토폴로지 열기', href: '/dashboard/network/topology' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '연결 경로와 트래픽 표시는 서로 다른 정보입니다.', sections: [
			{ id: 'path', title: 'Floating IP 경로', paragraphs: ['연결된 Floating IP는 장치 카드에 표시됩니다. 미연결 주소는 외부 네트워크 카드에 점선으로 표시됩니다. 주소를 선택하면 외부 네트워크에서 장치까지 연결 경로가 강조됩니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '장치를 찾고 연결을 따라갑니다.', sections: [
			{ id: 'inspect', title: '연결 확인하기', steps: [
				{ title: '장치 찾기', text: ['장치 목록 또는 이름·IP 검색에서 장치를 찾습니다.'] },
				{ title: '경로 보기', text: ['장치 카드의 Floating IP를 선택해 외부 네트워크, 라우터, 스위치, 장치 순서로 경로를 확인합니다.'] },
				{ title: '상세 보기', text: ['장치를 선택해 인스펙터를 엽니다. 트래픽 데이터가 있으면 수신·송신량과 추세를 확인합니다.'] },
			] },
		] },
		{ slug: 'tips', name: '팁', summary: '선과 화살표로 트래픽을 읽습니다.', sections: [
			{ id: 'traffic', title: '트래픽 표시 읽기', paragraphs: ['선의 굵기와 색은 수집된 전송률을, 화살표는 트래픽이 더 많은 방향을 나타냅니다. 연결 관계만 살펴보려면 트래픽 표시를 끄세요.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '누락된 장치와 수집되지 않은 트래픽을 구분합니다.', sections: [
			{ id: 'missing', title: '장치나 값이 보이지 않을 때', bullets: ['프로젝트와 검색 조건을 확인하세요.', '‘미측정’ 링크는 수집된 값이 없다는 뜻입니다. 트래픽이 0이라는 뜻이 아닙니다. 연결 경로는 계속 확인할 수 있습니다.'] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Inspect devices and connection paths in the network topology.', sections: [
			{ id: 'open', title: 'Open the workbench', paragraphs: ['Select a project in the console and open Network → Topology. Start with the current layout: you do not need to create resources to inspect it.'], links: [{ label: 'Open network topology', href: '/dashboard/network/topology' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'Connection paths and measured traffic tell you different things.', sections: [
			{ id: 'path', title: 'Floating IP paths', paragraphs: ['An attached floating IP appears on its device card. An unattached address appears with a dashed outline on the external network card. Select an address to highlight its path from the external network to the device.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Find a device and follow its connections.', sections: [
			{ id: 'inspect', title: 'Inspect a connection', steps: [
				{ title: 'Find the device', text: ['Use the device list or search by name or IP address.'] },
				{ title: 'Follow the path', text: ['Select the floating IP on the device card and follow the path from the external network through the router and switch to the device.'] },
				{ title: 'Open details', text: ['Select the device to open the inspector. When traffic data is available, check receive and send rates and their trends.'] },
			] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Read traffic from the links and arrows.', sections: [
			{ id: 'traffic', title: 'Read the traffic overlay', paragraphs: ['Link width and colour reflect the collected rate. Arrows indicate the busier direction. Turn off the traffic overlay to concentrate on connections alone.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Distinguish missing devices from unmeasured traffic.', sections: [
			{ id: 'missing', title: 'A device or measurement is missing', bullets: ['Check the project and clear any search filters.', '“Not measured” means no rate was collected for that link, not that its traffic was zero. You can still inspect the path.'] },
		] },
	],
};
