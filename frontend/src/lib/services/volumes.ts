import type { TutorialPage } from './hpc';

export const volumes: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '볼륨을 만들어 인스턴스에 연결하고, 서버와 별개로 데이터를 보관합니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['작업할 프로젝트를 선택하고 볼륨 화면을 엽니다. 튜토리얼 버튼으로 만들기를 따라 할 수 있습니다. 볼륨과 용량 쿼터가 필요합니다.'], links: [{ label: '볼륨 열기', href: '/dashboard/volumes' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '연결, 파일시스템, 스냅샷, 백업은 서로 다른 작업입니다.', sections: [
			{ id: 'parts', title: '구분해서 알아 둘 것', bullets: ['연결(attach)은 디스크를 서버에 붙일 뿐이며 포맷하거나 마운트하지 않습니다.', '스냅샷은 특정 시점의 사본이고, 백업은 별도 저장소에 보관하는 사본입니다.', 'available은 연결되지 않은 상태, in-use는 연결된 상태입니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '만들고, 연결하고, 서버 안에서 마운트합니다.', sections: [
			{ id: 'create', title: '새 볼륨 사용하기', steps: [
				{ title: '볼륨을 만듭니다', text: ['이름과 크기(GB)를 입력하고 available이 될 때까지 기다립니다.'] },
				{ title: '인스턴스에 연결합니다', text: ['같은 프로젝트의 인스턴스를 골라 연결합니다.'] },
				{ title: '서버 안에서 마운트합니다', text: ['lsblk로 새 장치를 정확히 확인합니다. 빈 새 볼륨만 파일시스템을 만들고 마운트합니다. 데이터가 있는 볼륨을 포맷하지 마세요.'] },
			] },
			{ id: 'cleanup', title: '분리하고 삭제하기', paragraphs: ['서버 안에서 쓰기를 멈추고 마운트를 해제한 다음 연결을 해제합니다. 삭제한 데이터는 되돌릴 수 없으며, 스냅샷이 남아 있으면 삭제가 막힐 수 있습니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: '중요한 데이터는 복원까지 확인합니다.', sections: [
			{ id: 'backup', title: '백업', bullets: ['쓰기 중인 상태의 사본은 애플리케이션 일관성을 보장하지 않습니다. 가능하면 쓰기를 멈춘 뒤 만듭니다.', '백업은 새 볼륨으로 복원해 내용을 확인해 보세요.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '볼륨 상태와 서버 안의 인식을 나눠 확인합니다.', sections: [
			{ id: 'common', title: '자주 겪는 문제', bullets: ['in-use인데 서버에 안 보임: 연결된 인스턴스가 맞는지 확인하고 lsblk와 게스트 로그를 봅니다.', '크기를 늘렸는데 df가 그대로: 서버 안에서 파티션과 파일시스템도 확장해야 합니다.', 'error 상태: 임의로 강제 삭제하지 말고 ID, 상태, 시각을 관리자에게 전달합니다.'], links: [{ label: '자세한 Cinder 가이드', href: '/docs/cinder' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Create a volume, attach it to an instance, and keep data apart from the server.', sections: [
			{ id: 'start', title: 'Where do I start?', paragraphs: ['Select your project and open Volumes. The tutorial button walks you through creating one. You need volume and capacity quota.'], links: [{ label: 'Open volumes', href: '/dashboard/volumes' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'Attaching, file systems, snapshots and backups are different things.', sections: [
			{ id: 'parts', title: 'Keep these apart', bullets: ['Attaching only connects the disk to a server. It neither formats nor mounts it.', 'A snapshot is a copy of one moment; a backup is a copy kept in separate storage.', 'available means not attached, in-use means attached.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Create, attach, then mount inside the server.', sections: [
			{ id: 'create', title: 'Use a new volume', steps: [
				{ title: 'Create the volume', text: ['Enter a name and size (GB) and wait until it is available.'] },
				{ title: 'Attach it to an instance', text: ['Choose an instance of the same project.'] },
				{ title: 'Mount it inside the server', text: ['Identify the new device exactly with lsblk. Create a file system only on an empty new volume, then mount it. Never format a volume that holds data.'] },
			] },
			{ id: 'cleanup', title: 'Detach and delete', paragraphs: ['Stop writing and unmount inside the server, then detach. Deleted data cannot be recovered, and remaining snapshots can block deletion.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'For important data, check that it restores.', sections: [
			{ id: 'backup', title: 'Backups', bullets: ['A copy taken while data is being written is not application-consistent. Stop writes first when you can.', 'Restore a backup to a new volume and check what is in it.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Check the volume status and the server separately.', sections: [
			{ id: 'common', title: 'Common problems', bullets: ['in-use but missing in the server: check that it is attached to the right instance, then look at lsblk and guest logs.', 'Resized but df is unchanged: grow the partition and file system inside the server too.', 'error status: do not force-delete it; send your administrator the ID, status and time.'], links: [{ label: 'Detailed Cinder guide', href: '/docs/cinder' }] },
		] },
	],
};
