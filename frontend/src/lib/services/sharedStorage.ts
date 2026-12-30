import type { TutorialPage } from './hpc';

export const sharedStorage: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '여러 서버에서 같은 데이터를 쓰는 세 가지 방법 중 하나를 고릅니다.', sections: [
			{ id: 'choose', title: '무엇을 쓰면 되나요?', bullets: [
				'서버마다 따로 써도 된다면: 볼륨 복제. 서버마다 사본을 하나씩 연결합니다. 가장 단순하고 안전하므로 먼저 검토하세요.',
				'여러 인스턴스가 같은 파일을 함께 써야 한다면: CephFS 파일 스토리지. 서버 안에서 관리자 권한(sudo)이 있어야 마운트할 수 있습니다.',
				'고성능 컴퓨팅 예약에서 같은 볼륨을 함께 써야 한다면: 공유 볼륨. 관리자가 켜고 서버를 준비한 경우에만 쓸 수 있습니다.',
			], links: [{ label: '볼륨 열기', href: '/dashboard/volumes' }, { label: '파일 스토리지 열기', href: '/dashboard/file-storage' }, { label: '고성능 컴퓨팅 예약 열기', href: '/dashboard/compute/gpu-reservations' }] },
			{ id: 'try', title: '연습하기', paragraphs: ['볼륨 화면의 ‘볼륨 복제’ 튜토리얼과 파일 스토리지 화면의 튜토리얼은 실제 리소스나 예시 데이터로 따라 할 수 있습니다. 공유 볼륨은 여러 서버와 관리자의 준비가 필요하므로 이 안내의 순서를 따르세요.'] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: '동시 연결과 동시 쓰기는 다르며, 외부 서버에는 볼륨을 연결할 수 없습니다.', sections: [
			{ id: 'difference', title: '세 방법의 차이', bullets: [
				'볼륨 복제: 복제한 순간의 내용이 담긴 별도 볼륨입니다. 이후의 변경은 서로 보이지 않습니다.',
				'CephFS: 처음부터 여러 서버가 함께 쓰도록 만든 파일 시스템입니다. 인스턴스가 저장소 네트워크에 연결되어 있어야 합니다.',
				'공유 볼륨: 볼륨 하나를 서버 여러 대(최대 8대)에 연결하고 OCFS2로 함께 마운트합니다. 모든 서버가 같은 프로젝트의 같은 서브넷에 있어야 합니다.',
			] },
			{ id: 'why-not-ext4', title: 'ext4나 XFS로 함께 쓰면 안 됩니다', paragraphs: ['ext4와 XFS는 서버 한 대만 마운트한다고 가정합니다. 볼륨 하나를 두 서버에서 마운트하면 한쪽을 읽기 전용으로 써도 파일 시스템이 손상될 수 있습니다.'] },
			{ id: 'protection', title: '공유 볼륨이 데이터를 지키는 방법', paragraphs: ['서버 한 대의 저장소 응답이 12분 넘게 멈추면 그 서버의 저장소 연결을 차단합니다. 멈춰 있던 쓰기가 나중에 도착해 다른 서버의 데이터를 망가뜨리는 일을 막기 위해서입니다. 차단이 확인될 때까지 다른 서버의 쓰기가 잠시 멈출 수 있습니다.', '저장소 응답이 30분 넘게 멈춘 서버는 재시작합니다. 그 서버를 함께 쓰는 다른 예약자의 작업도 종료됩니다.'] },
			{ id: 'unsupported', title: '쓸 수 없는 서버', paragraphs: ['클라우드 밖의 외부 서버와 DGX Spark에는 복제한 볼륨도 공유 볼륨도 연결할 수 없습니다. 볼륨은 이 클라우드의 인스턴스에만 연결할 수 있기 때문입니다. 예약 창에 표시되는 rsync 명령으로 데이터를 복사하세요.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '세 방법을 각각 순서대로 설명합니다.', sections: [
			{ id: 'clone', title: '볼륨을 복제해 서버마다 하나씩 쓰기', steps: [
				{ title: '원본을 멈춥니다', text: ['정확한 사본이 필요하면 쓰기를 끝내고 원본을 분리합니다. 사용 중에도 복제할 수 있지만 전원이 갑자기 꺼진 순간처럼 복사됩니다.'] },
				{ title: '서버 수만큼 복제합니다', text: ['볼륨 화면에서 원본의 작업 메뉴를 열고 ‘복제’를 누릅니다. 사본마다 용량 쿼터를 사용합니다.'] },
				{ title: '사본을 하나씩 연결합니다', text: ['인스턴스에는 볼륨 상세에서 연결합니다. 진행 중인 예약에서는 ‘볼륨 연결’에서 원본을 고르고 ‘복제본을 만들어 연결’을 선택하면 복제와 연결을 이어서 합니다.'] },
			] },
			{ id: 'verify-clone', title: '사본과 연결 상태 확인하기', paragraphs: ['볼륨 화면에서 새 볼륨과 연결 대상을 확인합니다. 예약 화면에서 연결이 실패하면 복제를 다시 요청하기 전에 사본이 이미 생겼는지 확인하세요. 기존 사본을 연결하거나 필요 없는 사본을 삭제해 쿼터를 돌려받을 수 있습니다. 사본의 데이터가 필요하면 포맷하지 마세요.'] },
			{ id: 'cephfs', title: 'CephFS 파일 스토리지 쓰기', steps: [
				{ title: '파일 스토리지를 만듭니다', text: ['프로토콜로 CephFS를 고르고 이름과 용량을 정합니다. 목록에 CephFS 유형이 없으면 관리자에게 문의하세요.'] },
				{ title: '접근 규칙을 추가합니다', text: ['상세 화면에서 CephX 접근 규칙을 만들고 필요한 권한(읽기 또는 읽기·쓰기)만 줍니다. 표시된 키는 비밀번호처럼 보관하세요.'] },
				{ title: '인스턴스마다 마운트합니다', text: ['아래 명령에서 주소와 경로는 상세 화면의 내보내기 경로로 바꿉니다. 키는 명령에 직접 적지 말고 파일로 전달합니다.'], command: { label: 'CephFS 마운트', code: [
					'sudo apt-get install -y ceph-common',
					'sudo install -m 0600 /dev/null /etc/ceph/share.key   # 편집기로 이 파일에 키를 넣습니다',
					'sudo mkdir -p /mnt/share',
					'sudo mount -t ceph <모니터 주소>:<경로> /mnt/share -o name=<접근 ID>,secretfile=/etc/ceph/share.key',
				].join('\n') } },
			] },
			{ id: 'shared-volume', title: '예약에서 공유 볼륨 쓰기', steps: [
				{ title: '관리자가 서버를 준비합니다', text: ['도메인 매니저가 상주 인스턴스 상세의 ‘공유 볼륨’에서 ‘인스턴스 준비’를 누릅니다. 커널을 바꿔야 하면 재시작 동의가 필요하고, 실행 중인 작업이 종료됩니다.'] },
				{ title: '첫 번째 서버에서 볼륨을 만듭니다', text: ['예약이 진행 중일 때 이름과 용량을 정합니다. 새 볼륨은 자동으로 포맷되고 ~/data/<이름>에 마운트됩니다.'] },
				{ title: '다른 서버에서 연결합니다', text: ['그 서버에도 내 예약이 진행 중이어야 합니다. 같은 볼륨의 ‘이 인스턴스에 연결’을 누르고 준비될 때까지 기다립니다.'] },
				{ title: '서버마다 다른 파일에 씁니다', text: ['같은 파일에 함께 써야 한다면 flock으로 잠급니다. 잠그지 않으면 내용이 사라집니다.'], command: { label: '서버마다 다른 파일에 쓰기', code: [
					'python train.py > ~/data/<이름>/train-$(hostname).log',
					'cd ~/data/<이름> && touch result.lock',
					'flock result.lock sh -c \'echo "$(hostname) done" >> result.txt\'',
				].join('\n') } },
			] },
			{ id: 'cleanup', title: '정리하기', paragraphs: ['열린 파일을 닫고 연결을 해제합니다. 예약이 끝나면 공유 볼륨은 자동으로 마운트 해제됩니다. 사본, 공유 볼륨, 파일 스토리지는 삭제할 때까지 쿼터를 사용합니다. 삭제한 데이터는 되돌릴 수 없습니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: '원본은 한 곳에 두고 결과는 서버마다 나눠 씁니다.', sections: [
			{ id: 'habits', title: '권장 습관', bullets: [
				'학습 데이터는 원본 볼륨 하나로 관리하고, 실험할 때 복제합니다. 끝난 사본은 삭제합니다.',
				'결과 파일 이름에 서버 이름이나 작업 번호를 넣습니다.',
				'공유 볼륨도 백업이 아닙니다. 중요한 결과는 다른 곳에 한 번 더 저장합니다.',
				'오래 걸리는 작업은 체크포인트를 저장합니다. 서버가 재시작해도 이어서 할 수 있습니다.',
			] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '화면에 표시된 사유에 맞게 조치합니다.', sections: [
			{ id: 'shared-volume', title: '공유 볼륨', bullets: [
				'‘보호 기능이 설정되지 않았습니다’: 관리자가 저장소 차단 계정을 설정해야 합니다. 사용자가 할 수 있는 조치는 없으므로 볼륨 복제를 쓰세요.',
				'‘다른 서버의 저장소 응답이 멈췄습니다’: 안전이 확인되면 자동으로 이어집니다. 서버를 강제로 끄거나 볼륨을 직접 마운트하지 마세요.',
				'‘이 서버의 연결을 차단했습니다’: 다른 서버의 데이터는 그대로입니다. 서버가 다시 시작된 뒤 연결하세요. 마지막에 저장 중이던 파일을 확인하세요.',
				'쓰기가 멈춤: 저장소나 다른 서버의 장애일 수 있습니다. 30분 넘게 계속되면 예약 이름과 시각을 관리자에게 알리세요.',
			] },
			{ id: 'clone', title: '볼륨 복제', bullets: ['쿼터 부족: 쓰지 않는 사본을 삭제하거나 쿼터를 요청합니다.', '사본의 파일 시스템 오류: 사용 중에 복제한 사본일 수 있습니다. 원본을 분리한 뒤 다시 복제하세요.'] },
			{ id: 'cephfs', title: 'CephFS', bullets: ['마운트 시간 초과: 인스턴스에서 저장소 네트워크까지의 경로와 방화벽을 확인합니다.', 'permission denied: 접근 규칙의 ID와 키, 읽기·쓰기 권한을 확인합니다.', '예약 계정에서는 sudo를 쓸 수 없어 직접 마운트할 수 없습니다.'], links: [{ label: '자세한 Manila 가이드', href: '/docs/manila' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Pick one of three ways to use the same data on several servers.', sections: [
			{ id: 'choose', title: 'Which one do I need?', bullets: [
				'Each server can work on its own copy: clone the volume and attach one copy to each server. This is the simplest and safest way, so consider it first.',
				'Several instances must share the same files: CephFS file storage. You need administrator rights (sudo) inside the server to mount it.',
				'High-performance computing bookings must share one volume: a shared volume. It is available only when your administrator has switched it on and prepared the servers.',
			], links: [{ label: 'Open volumes', href: '/dashboard/volumes' }, { label: 'Open file storage', href: '/dashboard/file-storage' }, { label: 'Open high-performance computing', href: '/dashboard/compute/gpu-reservations' }] },
			{ id: 'try', title: 'Practice', paragraphs: ['The "Clone a volume" tutorial on the Volumes page and the tutorial on the File storage page run on your real resources or on example data. A shared volume needs several servers and an administrator, so follow the steps in this guide.'] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'Attaching together is not writing together, and external servers cannot use volumes.', sections: [
			{ id: 'difference', title: 'How the three differ', bullets: [
				'Clone: a separate volume with the contents of that moment. Later changes are not visible to the others.',
				'CephFS: a file system made for many servers at once. The instance needs a network path to the storage.',
				'Shared volume: one volume attached to several servers (up to 8) and mounted by all of them with OCFS2. All servers must be in one subnet of one project.',
			] },
			{ id: 'why-not-ext4', title: 'Never share ext4 or XFS', paragraphs: ['ext4 and XFS assume that a single server mounts them. Mounting one volume on two servers can damage the file system, even when one of them only reads.'] },
			{ id: 'protection', title: 'How a shared volume protects your data', paragraphs: ['When the storage of one server does not answer for more than 12 minutes, that server is cut off from the storage. Otherwise its delayed writes could arrive later and damage the data of the others. Until the cut is confirmed, writes on the other servers can pause.', 'A server whose storage does not answer for more than 30 minutes restarts. This also ends the jobs of other people who booked that server.'] },
			{ id: 'unsupported', title: 'Servers that cannot use it', paragraphs: ['External servers outside of the cloud and DGX Spark can use neither cloned nor shared volumes, because a volume can only be attached to an instance of this cloud. Copy your data with the rsync command shown in the booking.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'The steps for each of the three ways.', sections: [
			{ id: 'clone', title: 'Clone a volume and use one copy per server', steps: [
				{ title: 'Stop using the original', text: ['For an exact copy, finish writing and detach the original. You can clone a volume in use, but the copy looks like a disk after a sudden power loss.'] },
				{ title: 'Make one clone per server', text: ['On the Volumes page open the action menu of the original and choose Clone. Every copy uses capacity quota.'] },
				{ title: 'Attach the copies one by one', text: ['Attach a copy to an instance on the volume detail page. In a running booking choose "Attach a volume", pick the original and select "Make a copy and attach it": both steps then run in a row.'] },
			] },
			{ id: 'verify-clone', title: 'Verify the copy and attachment', paragraphs: ['Check the new volume and its attachment in Volumes. If the booking shows an attachment failure, check whether the copy already exists before cloning again. Attach an existing copy or delete the unused copy to free quota. Do not format a copy if you need its data.'] },
			{ id: 'cephfs', title: 'Use CephFS file storage', steps: [
				{ title: 'Create the file storage', text: ['Choose CephFS as the protocol and set a name and size. If no CephFS type is listed, ask your administrator.'] },
				{ title: 'Add an access rule', text: ['Create a CephX access rule on the detail page and grant only what is needed: read, or read and write. Keep the key like a password.'] },
				{ title: 'Mount it on every instance', text: ['Replace the address and path with the export path from the detail page. Pass the key in a file, not on the command line.'], command: { label: 'Mount CephFS', code: [
					'sudo apt-get install -y ceph-common',
					'sudo install -m 0600 /dev/null /etc/ceph/share.key   # put the key into this file with an editor',
					'sudo mkdir -p /mnt/share',
					'sudo mount -t ceph <monitor addresses>:<path> /mnt/share -o name=<access ID>,secretfile=/etc/ceph/share.key',
				].join('\n') } },
			] },
			{ id: 'shared-volume', title: 'Use a shared volume in bookings', steps: [
				{ title: 'A manager prepares the servers', text: ['A domain manager presses "Prepare instance" under "Shared volumes" on the resident instance page. If the kernel has to change, the manager must agree to a restart, which ends running jobs.'] },
				{ title: 'Create the volume on the first server', text: ['During your booking, set a name and size. The new volume is formatted and mounted at ~/data/<name> automatically.'] },
				{ title: 'Connect it on the other servers', text: ['You need a running booking there too. Press "Attach to this instance" on the same volume and wait until it is ready.'] },
				{ title: 'Write to a different file on every server', text: ['If you must write to the same file, lock it with flock. Without a lock, contents get lost.'], command: { label: 'Write to separate files', code: [
					'python train.py > ~/data/<name>/train-$(hostname).log',
					'cd ~/data/<name> && touch result.lock',
					'flock result.lock sh -c \'echo "$(hostname) done" >> result.txt\'',
				].join('\n') } },
			] },
			{ id: 'cleanup', title: 'Clean up', paragraphs: ['Close open files and disconnect. A shared volume is unmounted automatically at the end of the booking. Copies, shared volumes and file storage use quota until you delete them. Deleted data cannot be recovered.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'Keep one original, and separate results by server.', sections: [
			{ id: 'habits', title: 'Good habits', bullets: [
				'Keep training data in one original volume and clone it for experiments. Delete copies that you no longer need.',
				'Put the server name or job number into the names of result files.',
				'A shared volume is not a backup. Store important results in a second place.',
				'Save checkpoints in long jobs, so that you can continue after a restart.',
			] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Act on the reason shown on the page.', sections: [
			{ id: 'shared-volume', title: 'Shared volumes', bullets: [
				'"Protection is not set up": your administrator has to set up the account that cuts servers off from the storage. There is nothing you can do yourself, so use a clone.',
				'"The storage of another server does not answer": it continues by itself when this is safe. Do not force the server off and do not mount the volume by hand.',
				'"This server was cut off": the data of the other servers is intact. Connect again after the server has restarted, and check the files that were being saved.',
				'Writes hang: the storage or another server may be failing. If it lasts longer than 30 minutes, tell your administrator the booking name and the time.',
			] },
			{ id: 'clone', title: 'Clones', bullets: ['Not enough quota: delete unused copies or request more.', 'File system errors in a copy: it may have been cloned while in use. Detach the original and clone it again.'] },
			{ id: 'cephfs', title: 'CephFS', bullets: ['Mounting times out: check the route and firewall from the instance to the storage network.', 'permission denied: check the ID and key of the access rule and whether it allows writing.', 'A booking account has no sudo, so it cannot mount CephFS itself.'], links: [{ label: 'Detailed Manila guide', href: '/docs/manila' }] },
		] },
	],
};
