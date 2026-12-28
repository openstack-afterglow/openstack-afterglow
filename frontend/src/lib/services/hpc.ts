import type { DocSection } from '$lib/docs/types';

export interface TutorialPage {
	slug: string;
	name: string;
	summary: string;
	sections: DocSection[];
}

const gpuSelection = `printf '%s\\n' "\${CUDA_VISIBLE_DEVICES-}"
nvidia-smi --query-gpu=index,uuid,name --format=csv`;
const dockerStart = `systemctl --user daemon-reload
systemctl --user start afterglow-docker.service
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/afterglow-docker/docker.sock"
docker info`;
const dockerGpu = 'docker run --rm --device=nvidia.com/gpu=0 nvidia/cuda:12.8.1-base-ubuntu24.04 nvidia-smi';
const diskCheck = `findmnt --mountpoint /mnt/data
df -h / /mnt/data
test -w /mnt/data`;
const torchInstall = `work=$(mktemp -d /mnt/data/pytorch.XXXXXXXX) &&
  mkdir -p "$work/tmp" "$work/cache" &&
  export TMPDIR="$work/tmp" PIP_CACHE_DIR="$work/cache" &&
  python3 -m venv "$work/venv" &&
  . "$work/venv/bin/activate" &&
  python -m pip install torch &&
  python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'`;

export const hpc: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '서버를 예약하고 SSH로 접속해 계산을 실행한 뒤, 예약이 끝나기 전에 결과를 챙깁니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['콘솔에 로그인하고 작업할 도메인과 프로젝트를 선택한 뒤 컴퓨팅 → 고성능 컴퓨팅 예약을 엽니다. 예약을 만들거나 변경하려면 요청할 프로젝트에서 member 이상이어야 합니다.'], links: [{ label: '고성능 컴퓨팅 예약 열기', href: '/dashboard/compute/gpu-reservations' }] },
			{ id: 'prepare', title: '예약 전에 준비할 것', bullets: ['접속에 사용할 SSH 개인 키를 로컬에 준비하고, 공개 키와 짝이 맞는지 확인합니다.', '작업 시간에 환경 설치와 결과 복사 시간을 포함합니다. GPU 사용이 필요하면 선택한 서버에서 GPU를 요청할 수 있는지 확인합니다.', '서버마다 접속 경로와 설치된 도구가 다릅니다. 아래 절차는 콘솔이 보여 주는 조건을 기준으로 진행합니다.'] },
		]},
		{ slug: 'concepts', name: '주요 개념', summary: '기존 서버 예약과 예약마다 생성되는 VM은 접속과 파일의 수명이 다릅니다.', sections: [
			{ id: 'booking-types', title: '등록 서버와 예약별 VM', paragraphs: ['등록 인스턴스 또는 외부 서버를 예약하면 기존 서버의 예약 계정으로 접속합니다. 등록 VM이 예약에 맞춰 켜지고 꺼지도록 설정되어 있어도 예약마다 새 VM을 만드는 방식과는 다릅니다.', '일부 도메인은 예약별 VM을 생성하는 방식을 사용합니다. 이 예약은 VM과 쿼터가 있는 프로젝트에서 확인합니다. 등록 서버 예약은 같은 도메인의 다른 프로젝트에서도 확인할 수 있습니다.'] },
			{ id: 'session-end', title: '예약 종료 시 멈추는 것', paragraphs: ['등록 서버 예약이 끝나면 GPU를 쓰는 프로그램과 GPU가 연결된 컨테이너를 종료하고 GPU를 차단합니다. 도메인 정책에 따라 열린 SSH 접속, 파일 복사, GPU를 쓰지 않는 프로그램은 잠시(기본 15분) 유지될 수 있고, 그 뒤 예약 계정의 SSH 접근을 닫고 남은 세션과 작업 프로세스를 종료합니다. 유지 시간이 꺼져 있거나 GPU 회수를 확인하지 못하면 바로 닫습니다. tmux나 nohup으로 실행한 작업, 관리형 rootless Docker 데몬과 그 컨테이너도 예약 이후 계속 실행된다고 가정하면 안 됩니다. 다른 사용자의 작업이나 관리자 Docker를 정리하는 절차는 아닙니다.', '예약별 VM은 예약 시각이 끝나도 자동 삭제되지 않습니다. 기본 만료 동작은 경고이며, 다음 예약에 용량이 필요하면 VM을 보관 상태(shelve-offload)로 전환해 실행을 멈출 수 있습니다. 이것은 VM 삭제가 아니지만 실행 중인 작업은 유지되지 않으며 다음 예약으로 VM이나 파일이 자동 이전되지 않습니다.'] },
			{ id: 'files', title: '남는 파일', paragraphs: ['등록 서버의 정상 예약 종료는 예약 계정의 홈을 삭제하지 않습니다. 같은 서버의 같은 Linux 계정에서는 홈 파일과 rootless Docker의 이미지·컨테이너 기록 등 저장 데이터를 다시 볼 수 있습니다. 다른 서버나 계정에는 이어지지 않으며 서버 제거·장애에 대비한 백업도 아닙니다. 종료 전에 필요한 결과를 승인된 별도 위치로 복사하세요.'] },
		]},
		{ slug: 'how-to', name: '예약하고 접속하기', summary: '일정에서 빈 시간을 골라 예약하고 접속 가능 상태가 되면 SSH 명령을 복사합니다.', sections: [
			{ id: 'book', title: '예약 등록', steps: [
				{ title: '서버와 시간 선택', text: ['등록 서버 일정표에서 빈 구간을 끌면 시작과 끝이 15분 단위로 맞춰집니다. 휴대폰에서는 빈 줄을 길게 누른 뒤 끕니다. 사용 등록 버튼으로도 양식을 열 수 있습니다. 예약의 시작·종료·연장은 화면과 API 모두 15분 단위이며 최소 15분, 최대 48시간입니다.'] },
				{ title: 'GPU와 접속 키 확인', text: ['양식에 GPU 선택이 표시되면 작업에 필요한 장치를 선택합니다. 접속 키 옵션에서 사용할 공개 키를 선택하고, 로컬에 대응하는 개인 키가 있는지 확인한 뒤 등록합니다. GitHub 사용자 이름 옵션을 쓰는 경우 키 확인으로 공개 키를 미리 볼 수 있습니다.'] },
			]},
			{ id: 'ssh', title: 'SSH로 접속', steps: [
				{ title: '연결 준비 확인', text: ['예약 화면의 접속 목록에서 사용할 예약을 찾습니다. VPN이 필요하다고 표시되면 접속 VPN 탭에서 받은 설정 파일을 WireGuard에 가져와 연결한 뒤 진행합니다. 설정 파일에는 개인 키가 들어 있으므로 공유하지 마세요. 설정 다운로드에 권한이 없으면 게이트웨이 프로젝트의 권한을 관리자에게 확인하세요.'] },
				{ title: '표시된 명령 실행', text: ['콘솔의 SSH 명령을 복사해 로컬 터미널에서 실행합니다. 기본 키가 아니라면 ssh 명령에 -i 옵션으로 대응하는 개인 키 경로를 지정하세요. 서버 주소나 로그인 계정을 추측해 입력하지 마세요.'] },
			]},
			{ id: 'gpu', title: '세션에서 할당 GPU 사용', paragraphs: ['GPU가 제한된 등록 서버의 관리형 SSH 세션에서는 할당값이 CUDA_VISIBLE_DEVICES와 NVIDIA_VISIBLE_DEVICES에 설정됩니다. 값을 덮어쓰거나 nvidia-smi 목록 전체가 예약에 할당됐다고 가정하지 마세요. CUDA 애플리케이션의 cuda:0은 필터링 후 첫 장치로, 호스트 GPU 번호 0과 같지 않을 수 있습니다.'], commands: [{ label: '예약 세션의 GPU 확인', code: gpuSelection }] },
		]},
		{ slug: 'tips', name: '사용 팁', summary: '준비된 환경에서는 rootless Docker를 사용하고, 설치 공간이 부족하면 실제 데이터 마운트를 먼저 확인합니다.', sections: [
			{ id: 'rootless-docker', title: 'rootless Docker에서 GPU 사용', paragraphs: ['관리형 rootless Docker가 준비된 Ubuntu 22.04·24.04 예약 환경에서만 아래 명령을 사용합니다. 도구 설치는 로그인과 별도로 진행됩니다. 예약 SSH 계정으로 실행하고 docker info의 보안 옵션에 rootless가 표시되는지 확인하세요.', '두 번째 명령은 CDI에서 할당받은 장치 이름이 0이고, 호스트 아키텍처와 드라이버가 예시 CUDA 이미지와 호환될 때의 예입니다. 0은 실제 배정된 CDI 이름으로 바꾸세요. --gpus all이나 sudo로 바꾸지 마세요.'], commands: [{ label: '사용자 Docker 시작 및 확인', code: dockerStart }, { label: '할당 GPU 한 개로 컨테이너 확인', code: dockerGpu }] },
			{ id: 'pytorch', title: '루트 디스크가 찼을 때 PyTorch 설치', paragraphs: ['/mnt/data는 예약이 항상 제공하는 경로가 아닙니다. 아래 확인에서 별도 마운트가 보이고, 충분한 공간이 있으며, 운영자가 사용을 허용했고 쓰기가 가능한 경우에만 진행하세요. 경로가 없거나 /와 같은 파일시스템이면 중단하세요.', '기존 Python과 venv를 사용할 수 있을 때의 예입니다. 가상환경·pip 캐시·임시 파일을 모두 데이터 디스크에 둡니다. 예시는 기본 패키지 인덱스를 사용하며 GPU 지원을 보장하지 않습니다. 필요한 경우 설치 줄을 공식 PyTorch 설치 선택기에서 호스트 OS·아키텍처·드라이버와 호환되는 명령으로 바꾸세요. False는 해당 환경에서 CUDA를 사용할 수 없다는 뜻입니다. 시간이 남았을 때 설치와 결과 백업을 마치세요.'], commands: [{ label: '데이터 마운트와 쓰기 권한 확인', code: diskCheck }, { label: '별도 디스크에 가상환경 만들고 PyTorch 확인', code: torchInstall }], links: [{ label: 'PyTorch 공식 설치 선택기', href: 'https://pytorch.org/get-started/locally/' }] },
		]},
		{ slug: 'troubleshooting', name: '문제 해결', summary: '시간·권한·접속 경로를 먼저 확인하고, GPU와 Docker 문제를 구분합니다.', sections: [
			{ id: 'missing-ssh', title: 'SSH 명령이 없거나 접속이 안 됩니다', bullets: ['예약 시간이 시작됐는지, 콘솔에 접속 정보가 표시되는지, 예약한 도메인에 있는지 확인합니다. 예약별 VM이면 예약한 프로젝트로 전환합니다.', 'VPN이 필요하면 먼저 터널 연결을 확인합니다. Permission denied가 나오면 콘솔의 계정 이름과 개인 키가 예약 공개 키와 맞는지 확인합니다.'], links: [{ label: '예약 접속 기능과 권한', href: 'https://github.com/openstack-afterglow/openstack-afterglow/blob/dev/docs/reservation-connection.md' }] },
			{ id: 'docker-and-gpu', title: 'Docker 또는 GPU가 동작하지 않습니다', bullets: ['docker info가 시스템 Docker를 가리키는지 확인합니다. 사용자 서비스가 없거나 지원되지 않는 경우 관리자에게 문의하세요. 서비스를 시작할 수 없으면 journalctl --user -u afterglow-docker.service에서 실패를 확인합니다.', 'CUDA 이미지가 호스트의 CPU 아키텍처와 드라이버에 맞는지, CDI 이름이 실제 할당된 GPU인지 확인합니다. 세션이나 컨테이너에서 장치가 보이더라도 곧바로 사용 권한을 뜻하지 않습니다.', '설치 시 디스크 공간 오류가 나면 루트와 대상 마운트의 실제 여유 공간을 다시 확인합니다. 별도 쓰기 가능한 마운트가 없으면 관리자에게 작업 공간을 문의하세요.'] },
		]},
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Book a server, connect over SSH, run a workload and collect your results before the booking ends.', sections: [
			{ id: 'start', title: 'Where to start', paragraphs: ['Sign in, select your working domain and project, and open Compute → High-performance computing reservations. Creating or changing a booking requires member or higher in the project making the request.'], links: [{ label: 'Open high-performance computing reservations', href: '/dashboard/compute/gpu-reservations' }] },
			{ id: 'prepare', title: 'Before you book', bullets: ['Have your SSH private key available locally and check that it matches the public key you plan to use.', 'Allow time to set up your environment and copy results. Check that you can request a GPU on the chosen server if you need one.', 'Connection paths and installed tools vary by server. Follow the conditions shown in your console.'] },
		]},
		{ slug: 'concepts', name: 'Key concepts', summary: 'An existing server and a VM created for one booking have different access and file lifetimes.', sections: [
			{ id: 'booking-types', title: 'Registered servers and per-booking VMs', paragraphs: ['A registered instance or external server gives you a booking account on an existing machine. A registered VM may power on or off around a booking; that is different from creating a new VM for every booking.', 'Some domains create a VM per booking. Find that booking in the project that owns its VM and quota. You can find registered-server bookings from other projects in the same domain.'] },
			{ id: 'session-end', title: 'What stops at the end', paragraphs: ['When a booking on a registered server ends, programs and containers that use a GPU are stopped and the GPU is blocked. Depending on the domain policy, open SSH connections, file copies and programs without a GPU may continue for a short time (15 minutes by default); after that the booking account’s SSH access is closed and the remaining sessions and processes are ended. It closes at once when that time is turned off or the GPU cannot be confirmed as released. Do not expect jobs launched with tmux or nohup, or managed rootless Docker and its containers, to keep running. This is not cleanup of other users’ jobs or an administrator’s Docker daemon.', 'A per-booking VM is not automatically deleted at the end. The default expiry action warns, and the scheduler can stop the VM by shelving and offloading it if a later booking needs capacity. This is not VM deletion, but running work does not survive reclamation, and the VM and its files do not automatically move to another booking.'] },
			{ id: 'files', title: 'What remains', paragraphs: ['Normal booking cleanup on a registered server does not delete the booking account’s home. The same Linux account on the same server can see its home files and stored rootless Docker data, such as images and container records. This is not portable across servers or accounts and is not a backup against removal or failure. Copy results you need to an approved separate location before the booking ends.'] },
		]},
		{ slug: 'how-to', name: 'Book and connect', summary: 'Pick a free time on the schedule, submit a booking and copy the SSH command when access is ready.', sections: [
			{ id: 'book', title: 'Create a booking', steps: [
				{ title: 'Choose a server and time', text: ['Drag across a free slot in the registered-server schedule to snap the start and end to 15-minute increments. On a phone, hold a free lane, then drag. You can also open the form with Register usage. Booking start, end and extension use 15-minute steps in both the console and the API, from 15 minutes up to 48 hours.'] },
				{ title: 'Check the GPU and SSH key', text: ['If the form offers a GPU choice, select the device needed for your workload. Choose your public-key option, confirm you have its matching private key locally and submit. With the GitHub username option, you can preview the public keys before booking.'] },
			]},
			{ id: 'ssh', title: 'Connect over SSH', steps: [
				{ title: 'Check connection readiness', text: ['Find the booking in the reservation page’s Connect list. If it requires a VPN, import the configuration from the reservation VPN tab into WireGuard and connect first. The file contains a private key; do not share it. If you cannot download the configuration, ask the administrator to check your access to the gateway project.'] },
				{ title: 'Run the command shown', text: ['Copy the console’s SSH command and run it in a local terminal. If you do not use the default key, supply the matching private key with ssh -i. Use the displayed address and account rather than guessing them.'] },
			]},
			{ id: 'gpu', title: 'Use the assigned GPU in the session', paragraphs: ['A managed SSH session on a GPU-limited registered server sets CUDA_VISIBLE_DEVICES and NVIDIA_VISIBLE_DEVICES for the allocation. Do not overwrite them or assume every device listed by nvidia-smi is yours. In a CUDA application, cuda:0 is the first device after filtering and may not be host GPU 0.'], commands: [{ label: 'Inspect the booking session’s GPUs', code: gpuSelection }] },
		]},
		{ slug: 'tips', name: 'Tips', summary: 'Use rootless Docker where available, and check the actual data mount before moving a large installation.', sections: [
			{ id: 'rootless-docker', title: 'Use a GPU with rootless Docker', paragraphs: ['Use these commands only on a supported Ubuntu 22.04 or 24.04 booking host where managed rootless Docker is ready. Tool installation runs separately from login. Run as the booking SSH user and check for rootless in the docker info security options.', 'The second command assumes that the assigned CDI device name is 0 and that the host architecture and driver support the example CUDA image. Replace 0 with the actual assigned CDI name. Do not switch to --gpus all or sudo.'], commands: [{ label: 'Start and verify the user Docker daemon', code: dockerStart }, { label: 'Check a container on one assigned GPU', code: dockerGpu }] },
			{ id: 'pytorch', title: 'Install PyTorch when the root disk is full', paragraphs: ['Bookings do not always provide /mnt/data. Continue only if it is a separate mount, has enough free space, and is approved for your use and writable. Stop if the path is missing or on the root filesystem.', 'This example requires Python with venv already available. It puts the virtual environment, pip cache and temporary files on the data disk. The default package index does not guarantee GPU support. Replace the install line as needed using the official PyTorch selector for your host OS, architecture and driver. False means CUDA is not available to that environment. Allow time to finish and back up results.'], commands: [{ label: 'Check the data mount and write access', code: diskCheck }, { label: 'Create a virtual environment on the data disk and check PyTorch', code: torchInstall }], links: [{ label: 'Official PyTorch installation selector', href: 'https://pytorch.org/get-started/locally/' }] },
		]},
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Check the booking window, permissions and connection path first, then diagnose GPU or Docker issues separately.', sections: [
			{ id: 'missing-ssh', title: 'No SSH command, or connection fails', bullets: ['Check that the booking has started, the console shows connection details, and you are in the booking’s domain. Switch to the booking project for a per-booking VM.', 'If a VPN is required, check the tunnel first. For Permission denied, confirm the displayed account and that your private key matches the public key used for the booking.'], links: [{ label: 'Booking access and permissions reference', href: 'https://github.com/openstack-afterglow/openstack-afterglow/blob/dev/docs/reservation-connection.md' }] },
			{ id: 'docker-and-gpu', title: 'Docker or the GPU does not work', bullets: ['Check whether docker info is pointing to system Docker. Ask the administrator if the user service is missing or unsupported. For startup errors, check journalctl --user -u afterglow-docker.service.', 'Check that the CUDA image supports the host CPU architecture and driver and that the CDI name is for an assigned GPU. Seeing a device in a session or container does not establish permission to use it.', 'For disk-space errors, check the free space on both the root filesystem and the target mount. If there is no separate writable mount, ask the administrator about workspace options.'] },
		]},
	],
};
