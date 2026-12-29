import type { TutorialPage } from './hpc';

export const instances: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '가상 서버를 만들고 SSH로 접속한 뒤, 필요 없어지면 정지하거나 삭제합니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['작업할 프로젝트를 선택하고 컴퓨트 → 인스턴스를 엽니다. 화면의 튜토리얼 버튼을 누르면 실제 리소스로 따라 하거나 예시 데이터로 연습할 수 있습니다.'], links: [{ label: '인스턴스 열기', href: '/dashboard/compute/instances' }] },
			{ id: 'prepare', title: '만들기 전에 준비할 것', bullets: ['서브넷이 있는 네트워크와 필요한 보안 그룹', 'SSH 키페어와 그 개인 키', '인스턴스·vCPU·메모리 쿼터'] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '이미지, 플레이버, 상태가 각각 무엇을 뜻하는지 알아 둡니다.', sections: [
			{ id: 'parts', title: '구성 요소', bullets: ['이미지: 처음 설치되는 운영체제', '플레이버: CPU·메모리 규격', '볼륨: 디스크', '네트워크: IP와 접속 경로'] },
			{ id: 'states', title: '상태', paragraphs: ['BUILD는 생성 중, ACTIVE는 실행 중, SHUTOFF는 정지, ERROR는 실패입니다. ACTIVE가 SSH 접속이나 앱 정상 동작까지 보장하지는 않습니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '생성 마법사를 따라 만들고 접속합니다.', sections: [
			{ id: 'create', title: '만들고 접속하기', steps: [
				{ title: '생성 마법사를 엽니다', text: ['플레이버를 고른 다음 이미지나 기존 부팅 볼륨을 고릅니다.'] },
				{ title: '이름, 네트워크, 접속 방식을 지정합니다', text: ['보유한 개인 키와 짝이 맞는 키페어를 고릅니다. 부팅 볼륨을 인스턴스와 함께 삭제할지도 확인합니다.'] },
				{ title: '접속합니다', text: ['ACTIVE가 된 뒤 상세 화면의 IP로 접속합니다. 외부에서 접속하려면 Floating IP나 VPN 같은 경로와 22번 포트를 허용하는 보안 그룹 규칙이 필요합니다.'] },
			] },
			{ id: 'cleanup', title: '정리하기', paragraphs: ['삭제 전에 필요한 데이터를 옮깁니다. 정지한 인스턴스와 남긴 볼륨은 계속 쿼터를 사용할 수 있으므로 필요 없으면 삭제합니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: '접속 규칙은 좁게, 큰 플레이버는 예약으로 씁니다.', sections: [
			{ id: 'safety', title: '보안과 용량', bullets: ['SSH 규칙의 원격 대상은 내 접속 IP나 VPN 대역으로 제한합니다. 0.0.0.0/0으로 열지 않습니다.', '고성능 컴퓨팅 기준의 큰 플레이버는 일반 인스턴스로 만들 수 없고 예약이 필요합니다.'], links: [{ label: '고성능 컴퓨팅 예약 튜토리얼', href: '/services/hpc/overview' }] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '생성 실패와 접속 실패를 구분해 확인합니다.', sections: [
			{ id: 'common', title: '자주 겪는 문제', bullets: ['ERROR 상태: 상세 화면의 오류 사유와 쿼터를 확인합니다.', 'SSH 시간 초과: Floating IP(또는 VPN) 경로, 라우터, 보안 그룹 22번 규칙을 차례로 확인합니다.', 'SSH 인증 실패: 키페어와 개인 키의 짝, OS 이미지의 기본 사용자 이름을 확인합니다.'], links: [{ label: '자세한 Nova 가이드', href: '/docs/nova' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Create a virtual server, connect with SSH, then stop or delete it when you no longer need it.', sections: [
			{ id: 'start', title: 'Where do I start?', paragraphs: ['Select your project and open Compute → Instances. The tutorial button on that page guides you on real resources, or lets you practice with example data.'], links: [{ label: 'Open instances', href: '/dashboard/compute/instances' }] },
			{ id: 'prepare', title: 'Before you create', bullets: ['A network with a subnet, and the security groups you need', 'An SSH keypair and its private key', 'Quota for instances, vCPUs and memory'] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'What the image, the flavor and the status mean.', sections: [
			{ id: 'parts', title: 'Parts', bullets: ['Image: the operating system installed at first', 'Flavor: the CPU and memory size', 'Volume: the disk', 'Network: addresses and the path to reach the server'] },
			{ id: 'states', title: 'Status', paragraphs: ['BUILD is being created, ACTIVE is running, SHUTOFF is stopped and ERROR has failed. ACTIVE does not guarantee that SSH or your application is ready.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Follow the creation wizard, then connect.', sections: [
			{ id: 'create', title: 'Create and connect', steps: [
				{ title: 'Open the creation wizard', text: ['Choose a flavor, then an image or an existing boot volume.'] },
				{ title: 'Set the name, network and access', text: ['Choose a keypair that matches a private key you hold. Check whether the boot volume is deleted together with the instance.'] },
				{ title: 'Connect', text: ['When the instance is ACTIVE, use the IP on its detail page. Access from outside needs a path such as a Floating IP or VPN, and a security group rule that allows port 22.'] },
			] },
			{ id: 'cleanup', title: 'Clean up', paragraphs: ['Copy the data you need before deleting. A stopped instance and a kept volume can still use quota, so delete what you no longer need.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Keep access rules narrow, and reserve large flavors.', sections: [
			{ id: 'safety', title: 'Security and capacity', bullets: ['Limit the SSH rule to your own IP or VPN range. Do not open it to 0.0.0.0/0.', 'Large flavors that count as high-performance computing cannot be created as ordinary instances; they need a reservation.'], links: [{ label: 'High-performance computing tutorial', href: '/services/hpc/overview' }] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Tell a failed creation apart from a failed connection.', sections: [
			{ id: 'common', title: 'Common problems', bullets: ['ERROR status: read the reason on the detail page and check your quota.', 'SSH times out: check the Floating IP (or VPN) path, the router, and the security group rule for port 22, in that order.', 'SSH refuses the login: check that the keypair matches your private key, and the default user name of the OS image.'], links: [{ label: 'Detailed Nova guide', href: '/docs/nova' }] },
		] },
	],
};
