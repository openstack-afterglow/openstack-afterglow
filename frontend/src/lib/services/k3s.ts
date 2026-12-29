import type { TutorialPage } from './hpc';

const kubectl = `export KUBECONFIG=~/Downloads/kubeconfig-my-cluster.yaml
kubectl get nodes`;

export const k3s: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: 'Drover로 k3s 클러스터를 만들고 kubeconfig로 접속합니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['작업할 프로젝트를 선택하고 Drover 화면을 엽니다. 메뉴가 없거나 생성이 거부되면 운영자의 서비스 설정이 필요합니다. VM·vCPU·메모리·볼륨·포트 쿼터가 필요합니다.'], links: [{ label: 'Drover 열기', href: '/dashboard/drover' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '클러스터 상태와 노드 상태는 따로 확인합니다.', sections: [
			{ id: 'parts', title: '알아 둘 것', bullets: ['server 노드는 클러스터를 관리하고, agent(worker) 노드는 작업을 실행합니다.', 'CREATING·PROVISIONING은 준비 중, ACTIVE는 구성 완료, ERROR는 실패입니다.', 'ACTIVE여도 노드가 Ready인지는 헬스 체크와 kubectl로 확인합니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '만들고, 기다리고, kubeconfig를 받습니다.', sections: [
			{ id: 'create', title: '클러스터 사용하기', steps: [
				{ title: '클러스터를 만듭니다', text: ['이름, OS, 에이전트 수(0–10), 네트워크와 키페어를 고릅니다. 요청이 접수되면 목록에서 진행 상태를 확인합니다. 창을 닫았다면 다시 만들기 전에 목록부터 새로고침합니다.'] },
				{ title: 'ACTIVE를 기다립니다', text: ['진행률 100%는 생성 요청이 끝났다는 뜻이며 노드 설치는 이어질 수 있습니다.'] },
				{ title: 'kubeconfig를 내려받아 접속합니다', text: ['상세 화면에서 내려받은 파일을 지정합니다. API 주소까지 가는 네트워크 경로가 필요합니다.'], command: { label: '노드 확인', code: kubectl } },
			] },
			{ id: 'cleanup', title: '삭제하기', paragraphs: ['삭제는 백업이 아닙니다. 필요한 데이터와 설정을 먼저 옮기고, PVC나 LoadBalancer처럼 클러스터가 만든 자원의 처리 방식을 확인합니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: 'kubeconfig는 비밀번호처럼 다룹니다.', sections: [
			{ id: 'safety', title: '안전하게 쓰기', bullets: ['kubeconfig를 저장소나 채팅에 올리지 않습니다.', '노드 수는 상세 화면에서 조정하고 SCALING이 끝나 ACTIVE로 돌아오는지 확인합니다.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '상태 사유를 먼저 확인합니다.', sections: [
			{ id: 'common', title: '자주 겪는 문제', bullets: ['kubeconfig 404: 초기화가 끝났는지 확인합니다.', 'UNREACHABLE 또는 시간 초과: API 주소, VPN·라우팅, 보안 그룹을 확인합니다. TLS 검증을 끄지 않습니다.', 'NotReady 또는 Pending: 노드 상태, Pod 이벤트, 자원 용량을 확인합니다.'], links: [{ label: '자세한 Drover 가이드', href: '/docs/drover' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Create a k3s cluster with Drover and connect with its kubeconfig.', sections: [
			{ id: 'start', title: 'Where do I start?', paragraphs: ['Select your project and open Drover. If the menu is missing or creation is refused, the operator has to configure the service. You need quota for VMs, vCPUs, memory, volumes and ports.'], links: [{ label: 'Open Drover', href: '/dashboard/drover' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'Check the cluster status and the node status separately.', sections: [
			{ id: 'parts', title: 'Good to know', bullets: ['Server nodes manage the cluster; agent (worker) nodes run your workloads.', 'CREATING and PROVISIONING are still preparing, ACTIVE is set up, ERROR has failed.', 'Even when ACTIVE, confirm that nodes are Ready with the health check and kubectl.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Create, wait, then download the kubeconfig.', sections: [
			{ id: 'create', title: 'Use a cluster', steps: [
				{ title: 'Create the cluster', text: ['Choose the name, OS, agent count (0–10), network and keypair. Once accepted, follow it in the list. If you closed the window, refresh the list before creating again.'] },
				{ title: 'Wait for ACTIVE', text: ['100% progress means the creation request finished; node installation may still be running.'] },
				{ title: 'Download the kubeconfig and connect', text: ['Point to the file downloaded from the detail page. You need a network path to the API address.'], command: { label: 'Check the nodes', code: kubectl } },
			] },
			{ id: 'cleanup', title: 'Delete', paragraphs: ['Deleting is not a backup. Move the data and settings you need first, and check what happens to resources the cluster created, such as PVCs or load balancers.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Treat the kubeconfig like a key to your cluster.', sections: [
			{ id: 'safety', title: 'Use it safely', bullets: ['Do not commit or paste your kubeconfig anywhere shared.', 'Change the node count on the detail page and check that SCALING returns to ACTIVE.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Read the status reason first.', sections: [
			{ id: 'common', title: 'Common problems', bullets: ['kubeconfig 404: check that initialization has finished.', 'UNREACHABLE or timeout: check the API address, VPN or routing, and security groups. Do not turn off TLS verification.', 'NotReady or Pending: check node status, Pod events and capacity.'], links: [{ label: 'Detailed Drover guide', href: '/docs/drover' }] },
		] },
	],
};
