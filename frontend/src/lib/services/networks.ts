import type { TutorialPage } from './hpc';

export const networks: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '내 서버가 쓸 내부 네트워크를 만들고 필요한 경우에만 외부와 연결합니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['작업할 프로젝트를 선택하고 네트워크 화면을 엽니다. 튜토리얼 버튼으로 만들기를 따라 할 수 있습니다.'], links: [{ label: '네트워크 열기', href: '/dashboard/network/networks' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '경로, 외부 주소, 허용 규칙은 서로를 대신하지 않습니다.', sections: [
			{ id: 'parts', title: '구성 요소', bullets: ['네트워크와 서브넷: 서버가 내부 IP를 받는 범위(CIDR)', '라우터: 서브넷과 외부 네트워크를 잇는 경로', 'Floating IP: 내부 IP에 대응시키는 외부 주소', '보안 그룹: 어떤 포트의 트래픽을 허용할지 정하는 규칙'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '네트워크, 라우터, Floating IP 순서로 연결합니다.', sections: [
			{ id: 'connect', title: '외부에서 접속할 수 있게 하기', steps: [
				{ title: '네트워크와 서브넷을 만듭니다', text: ['다른 네트워크나 VPN 대역과 겹치지 않는 CIDR을 사용합니다.'] },
				{ title: '라우터를 연결합니다', text: ['라우터에 외부 게이트웨이를 설정하고 서브넷 인터페이스를 추가합니다.'], links: [{ label: '라우터', href: '/dashboard/network/routers' }] },
				{ title: '보안 그룹과 Floating IP를 설정합니다', text: ['필요한 포트만 내 접속 대역에 허용하고, 서버에 Floating IP를 연결합니다.'], links: [{ label: '보안 그룹', href: '/dashboard/network/security-groups' }, { label: 'Floating IP', href: '/dashboard/network/floating-ips' }] },
			] },
			{ id: 'cleanup', title: '정리하기', paragraphs: ['Floating IP를 해제하고, 서버를 삭제하거나 옮긴 뒤, 라우터 인터페이스와 라우터, 네트워크 순서로 지웁니다. 사용 중인 포트가 있으면 삭제가 거부됩니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: '필요한 것만 외부에 엽니다.', sections: [
			{ id: 'safety', title: '안전한 설정', bullets: ['보안 그룹 규칙의 원격 대상 CIDR을 비우지 않습니다. 비우면 전체 대역이 허용됩니다.', '내부에서만 접속하는 서버에는 Floating IP가 필요 없습니다.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '안쪽부터 바깥쪽으로 확인합니다.', sections: [
			{ id: 'common', title: '연결되지 않을 때', bullets: ['서버에 내부 IP가 없음: 서브넷과 DHCP 설정을 확인합니다.', '외부로 나가지 못함: 라우터의 외부 게이트웨이와 서브넷 인터페이스를 확인합니다.', '밖에서 들어오지 못함: Floating IP 연결, 보안 그룹 규칙, 서버 안의 방화벽과 서비스 포트를 확인합니다.'], links: [{ label: '자세한 Neutron 가이드', href: '/docs/neutron' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Create a private network for your servers and connect it outward only when needed.', sections: [
			{ id: 'start', title: 'Where do I start?', paragraphs: ['Select your project and open Networks. The tutorial button walks you through creating one.'], links: [{ label: 'Open networks', href: '/dashboard/network/networks' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'A route, an external address and an allow rule do not replace each other.', sections: [
			{ id: 'parts', title: 'Parts', bullets: ['Network and subnet: the range (CIDR) that gives servers private IPs', 'Router: the path between a subnet and the external network', 'Floating IP: an external address mapped to a private IP', 'Security group: the rules for which ports accept traffic'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Connect the network, then the router, then a Floating IP.', sections: [
			{ id: 'connect', title: 'Make a server reachable from outside', steps: [
				{ title: 'Create a network and subnet', text: ['Use a CIDR that does not overlap other networks or VPN ranges.'] },
				{ title: 'Connect a router', text: ['Set an external gateway on the router and add an interface for your subnet.'], links: [{ label: 'Routers', href: '/dashboard/network/routers' }] },
				{ title: 'Set a security group and Floating IP', text: ['Allow only the ports you need from your own range, then associate a Floating IP with the server.'], links: [{ label: 'Security groups', href: '/dashboard/network/security-groups' }, { label: 'Floating IPs', href: '/dashboard/network/floating-ips' }] },
			] },
			{ id: 'cleanup', title: 'Clean up', paragraphs: ['Release the Floating IP, delete or move the servers, then remove the router interface, the router and the network. Deletion is refused while ports are in use.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Open only what must be reachable.', sections: [
			{ id: 'safety', title: 'Safe settings', bullets: ['Do not leave the remote CIDR of a security group rule empty: an empty value allows every address.', 'A server you only reach from inside needs no Floating IP.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Check from the inside out.', sections: [
			{ id: 'common', title: 'When it does not connect', bullets: ['The server has no private IP: check the subnet and DHCP.', 'No way out: check the router’s external gateway and subnet interface.', 'No way in: check the Floating IP, security group rules, and the firewall and service port inside the server.'], links: [{ label: 'Detailed Neutron guide', href: '/docs/neutron' }] },
		] },
	],
};
