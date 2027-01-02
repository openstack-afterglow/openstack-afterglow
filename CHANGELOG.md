# Changelog

이 프로젝트의 모든 주요 변경사항은 이 파일에 기록됩니다.

형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 1.1.0 을 따르며,
프로젝트는 [SemVer](https://semver.org/lang/ko/) 2.0.0 을 따릅니다.

## [Unreleased]

## [1.58.50] - 2027-01-02 (UTC)

### Fixed

- 백엔드와 Redis 사이 연결이 잠시 끊기면 **웹 트래픽 기록이 사라지고 `traffic/events`가 503을 반복하던 문제**를 고쳤습니다. 이제 기록을 메모리에 최대 2분 보관했다가 연결이 돌아오면 한 번씩만 집계합니다. 실패 응답이 감사 기록 저장을 기다리느라 수 초씩 늦어지지도 않습니다.
- Web traffic records are no longer lost, and `traffic/events` no longer keeps returning 503, **when the backend briefly loses its connection to Redis**. Records wait in memory for up to two minutes and are counted exactly once when the connection returns. Failed replies also no longer wait several seconds for an audit record to be stored.
- 시스템 관리자가 페이지를 열 때 **동시에 나간 요청이 서로의 인증을 기다린 뒤 처음부터 다시 인증해 최대 두 배로 느려지던 문제**를 고쳤습니다. 예약 화면의 서버 시각은 같은 세션에서 방금 확인한 인증을 써서 바로 응답합니다.
- When a system administrator opens a page, **requests sent together no longer wait for each other's sign-in check and then repeat it, which could double their response time**. The server clock on the reservation page now answers at once from the sign-in check that the same session has just passed.
- 외부 GPU 서버를 동시에 점검하는 수를 8대에서 3대로 줄이고 시작 시각을 분산해 API 응답에 주는 영향을 줄였습니다. 서버별 기한과 정체 감시는 그대로입니다.
- External GPU servers are now checked three at a time instead of eight, at spread-out moments, so that the checks disturb API responses less. The deadline per server and the stall watch stay as they are.
- 서버 로그에 원격 점검 명령의 전문이 남지 않습니다. 대신 점검 단계별 소요 시간이 로그와 `afterglow_gpu_worker_phase_seconds` 지표에 남습니다.
- The server log no longer contains the full text of remote check commands. Instead, the time each part of a check takes appears in the log and in the `afterglow_gpu_worker_phase_seconds` metric.

## [1.58.49] - 2027-01-01 (UTC)

### Added

- 관리자 **하이퍼바이저** 화면에 호스트 온도와 GPU 온도·사용률을 추가했습니다. 표에는 CPU 패키지 온도와 측정된 GPU의 최고 온도·평균 사용률을 최근 1시간 추이와 함께 표시하고, 펼친 행에는 나머지 온도 센서와 VM별 GPU 값을 표시합니다. GPU는 VM 전용이라 호스트가 읽을 수 없으므로 VM 안의 DCGM 수집기가 보낸 값만 쓰며, 값이 없는 GPU에는 이유(수집기 없음·응답 없음·VM 정지·미할당)를 적습니다.
- The administrator **Hypervisors** page now shows host temperatures and GPU temperature and utilization. The table shows the CPU package temperature and the highest temperature and average utilization of the measured GPUs, each with the last hour's trend; the expanded row lists the other temperature sensors and each VM's GPUs. Hosts cannot read GPUs reserved for VMs, so only values from a DCGM collector inside the VM are used, and a GPU without data says why (no collector, no answer, VM stopped or unallocated).
- 관리자 하이퍼바이저 화면에서 호스트를 제공한 조직을 기록하고 볼 수 있습니다. 목록 표시와 필터, 조직별 호스트·GPU 합계, 변경 이력을 지원합니다. 기본값은 플랫폼 소유이며 할당량·배치·과금은 바뀌지 않습니다. [설계](docs/host-providers-design.md)
- Administrators can record and see which organization provided each host on the hypervisors page, with a filter, host and GPU totals per organization, and a change history. Hosts are platform-owned by default; quotas, scheduling and billing do not change.

### Changed

- 관리자 하이퍼바이저 상세의 VM 목록을 하나로 합쳤습니다. 위쪽 칩 목록을 없애고, 한 목록에서 도메인·프로젝트는 이름으로, 서버는 짧은 ID로 보여줍니다(전체 ID는 마우스를 올리거나 눌러 복사). 열마다 있던 정렬·필터 버튼 대신 설정 아이콘 하나와, 이름·ID·도메인·프로젝트·상태·Flavor를 함께 찾는 검색창 하나를 둡니다.
- The VM list in the administrator hypervisor detail is now a single list. The chip list above it is gone; domains and projects show by name and servers by short ID, with full IDs on hover and copy. One settings icon replaces the per-column sort and filter buttons, and one search box matches name, ID, domain, project, status and flavor.
- 고성능 컴퓨팅 예약 도구막대가 어떤 폭에서도 글자를 세로로 쪼개거나 스크롤하지 않습니다. 보기 설정·내 SSH 키·튜토리얼·새로고침 주기는 **더보기** 하나로 모으고, 예약 수는 **사용 등록** 버튼 안에 표시합니다. 좁아지면 확대·축소, 검색, 그래프 선택이 차례로 더보기에 들어갑니다.
- 페이지 머리글과 도구막대의 버튼 높이를 통일했습니다. 볼륨 이전 받기·목록과 볼륨 복제 튜토리얼은 **더보기**로 옮겼습니다.
- The GPU reservation toolbar no longer breaks labels into columns or scrolls at any width. View settings, My SSH keys, the tutorial and the refresh interval share one **More** menu, and the booking count sits inside **Register use**. As space shrinks, zoom, search and the graph choice move into the menu in turn.
- Buttons in page headers and toolbars share one height. Volume transfer actions and the volume clone tutorial moved into **More**.
- 고성능 컴퓨팅 예약의 시작·종료·연장을 15분이 아니라 5분 단위로 정합니다. 최소 5분, 최대 48시간이며 웹·API·MCP에 똑같이 적용됩니다. 예약 전후 SSH 접속 시간(기본 15분)은 그대로입니다. 폼의 기본 시작은 5~10분 뒤입니다.
- High-performance computing bookings start, end and extend in 5-minute steps instead of 15. The shortest booking is 5 minutes and the longest 48 hours, in the console, the API and MCP alike. SSH access before and after a booking (15 minutes by default) is unchanged. The form suggests a start 5 to 10 minutes ahead.

### Fixed

- 온디맨드 예약이 10분보다 짧게 이어질 때, 뒤 예약의 몫 때문에 앞 예약이 시작하지 못하던 문제를 막았습니다.
- An on-demand booking no longer fails to start because of bookings that begin only after it ends, which could happen with bookings in a row shorter than 10 minutes.
- 상주·외부 GPU 서버 하나가 응답 없이 멈추면 **모든 서버의 지표 수집과 상태 점검이 백엔드를 다시 시작할 때까지 멈출 수 있던 문제**를 고쳤습니다. 끊긴 SSH 연결은 제한 시간에 정리하고, 서버마다 점검 기한을 두며, 외부 서버는 동시에 점검합니다. 점검이 오래 걸리면 로그와 `afterglow_gpu_worker_stalls_total` 지표에 남습니다.
- One resident or external GPU server that went silent could **stop metric collection and status checks for every server until the backend was restarted**. A dead SSH connection is now dropped at its time limit, every check has a deadline, and external servers are checked side by side. Checks that take too long appear in the log and in the `afterglow_gpu_worker_stalls_total` metric.

## [1.58.48] - 2026-12-31 (UTC)

### Changed

- 상세 서랍을 열면 목록이 가로로 넘치지 않도록 보조 열을 잠시 숨기고, 닫으면 되돌립니다. 인스턴스·볼륨·네트워크·DB·IAM과 관리자 목록에 적용했습니다. 열이 많은 관리자 표는 셀 안에서 줄바꿈합니다. (#212)
- IAM 로그인 설정·초대·프로젝트 구성원과 k3s Stampede 탭은 영역마다 따로 불러오고, 새로고침에 실패해도 마지막 값을 유지합니다. (#212)
- 탭이 하나뿐인 볼륨 화면에서 탭 줄을 없애고, 휴대폰의 필터 버튼을 다음 버튼과 한 줄에 놓아 목록이 더 위에서 시작합니다. (#212)
- Opening a detail drawer no longer makes the list overflow sideways: secondary columns hide and return when it closes. This covers instances, volumes, networks, databases, IAM and administrator lists. Administrator tables with many columns wrap inside their cells. (#212)
- IAM login settings, invitations, project members and the k3s Stampede tab load each area separately and keep the last values when a refresh fails. (#212)
- The volumes page drops its tab row when there is only one tab, and the phone filter button shares a row with the next control, so lists start higher. (#212)

## [1.58.47] - 2026-12-30 (UTC)

### Added

- 상주 서버 설정에서 **예약별 CPU·메모리 제한**을 켤 수 있습니다(#214, 기본 꺼짐). 예약한 GPU 수에 비례해 CPU·메모리·프로세스 수의 상한을 두며, rootless Docker 컨테이너도 포함됩니다. 예약자는 접속 정보에서 상한과 확인 상태를 봅니다. 디스크 사용량은 제한하지 않습니다. [동작과 한계](docs/resident-resource-limits.md)
- Resident server settings can now turn on **CPU and memory limits per booking** (#214, off by default). CPU, memory and process counts are capped in proportion to the booked GPUs, rootless Docker containers included. The connection details of a booking show the limits and whether the server confirmed them. Disk usage is not limited. [Behaviour and limits](docs/resident-resource-limits.md)
- 토폴로지 워크벤치와 인스턴스 트래픽 한·영 안내를 추가했습니다. 트래픽 안내는 기능이 활성화된 사이트에서만 열립니다. 공유 저장소의 복제·연결 확인 절차를 보강했습니다 (#211).

### Changed

- 관리자 DB 상세 탭과 오브젝트 브라우저의 버킷 요약·휴지통은 다른 영역을 기다리지 않고 갱신하며, 일시적인 조회 실패 시 같은 범위의 마지막 값을 유지합니다. 오브젝트 검색·보기 설정은 접어 첫 화면에 파일을 더 보여 줍니다. (#212)

- 볼륨 상세와 스냅샷, IAM 그룹 구성원과 추가 후보, 관리 설정의 정책과 런타임 값, 공지와 할당량 알림이 서로 기다리지 않도록 했습니다. 채팅은 실행 복구 전에 대화 목록을 표시하며, 오브젝트 목록의 이름·열·행 작업은 좁은 폭에서 줄바꿈됩니다 (#212).

## [1.58.46] - 2026-12-30 (UTC)

### Added

- Lumen 사용 한도(월·주·API 키·조직 크레딧)의 80%와 100%에서 **알림함과 메일로 한 번씩** 알립니다. 사용량·한도·초기화 시각과 429 재시도 안내를 담고, 콘솔이 지원하는 9개 언어로 볼 수 있습니다. 메일은 콘솔에서 마지막으로 고른 언어로 보내며, 모르면 한국어와 영어를 함께 보냅니다. 조직 크레딧의 수치는 조직 관리자에게만 보입니다. SQL152와 Lumen migration 049가 필요합니다.
- Notices at 80% and 100% of a Lumen usage limit (monthly, weekly, API key, organization credits), **once each in the console and by mail**, with use, limit, reset time and advice on 429 retries. Readable in all nine console languages; mail uses the language last chosen in the console, or Korean and English. Organization credit numbers go to its managers only. Requires SQL152 and Lumen migration 049.

## [1.58.45] - 2026-12-30 (UTC)

### Added

- 토폴로지 워크벤치에서 **Floating IP**를 볼 수 있습니다. 주소가 연결된 장치 카드에 그대로 표시되고, 미연결 주소는 외부 네트워크 카드에 점선으로 나옵니다. 주소를 고르면 외부 네트워크 → 라우터 → 스위치 → 장치 경로가 강조됩니다. 장치 목록·검색·인스펙터에서도 찾을 수 있고 버튼으로 끌 수 있습니다.
- The topology workbench shows **floating IPs**. Each address is written on the card of its device, and unattached ones are dashed on the external network. Selecting an address highlights its path from the external network through the router and switch to the device. Addresses are also in the device list, search and inspector, and one button hides them.
- 토폴로지 워크벤치에 **트래픽** 표시를 추가했습니다. 연결선의 굵기와 색은 수집된 전송률, 화살표와 흐름은 더 많이 흐르는 방향입니다. 인스펙터에서 장치별 수신·송신과 추이를 볼 수 있습니다. 라우터 연결처럼 수집하지 않는 구간은 ‘측정 없음’으로 표시합니다. 시스템의 동작 줄이기 설정을 따르며 버튼으로 끌 수 있습니다.
- The topology workbench shows **traffic**. Link width and colour follow the collected rate; arrows and moving dashes show the direction that carries more. The inspector has receive, send and a trend per device. Links that are not collected, such as router links, are marked "Not measured". Reduced motion is respected, and one button turns it off.
- 공유 볼륨(OCFS2, 기본 꺼짐)에 저장소 차단을 추가했습니다(#213). 저장소 응답이 12분 넘게 멈춘 서버의 Ceph 클라이언트를 차단하고, 차단을 확인하기 전에는 다른 서버가 저널을 복구하지 않습니다. `[ceph] fence_*` 계정이 없으면 기능을 켜도 만들기와 연결을 거부합니다. SQL151이 필요합니다. 격리 시험의 대조군에서 손상이 재현되지 않아 차단의 효과를 아직 증명하지 못했습니다. 운영에서 켜지 마세요.
- Shared volumes (OCFS2, off by default) now fence storage (#213). The Ceph client of a server whose storage stalls for more than 12 minutes is blocked, and no other server replays its journal before the block is confirmed. Without the `[ceph] fence_*` account, creating and attaching are refused even when the feature is on. Requires SQL151. The control run of the isolated test did not reproduce the corruption, so the effect of fencing is not proven yet; keep the feature off in production.
- 예약의 볼륨 연결에서 **복제본을 만들어 연결**을 고르면 복제와 연결을 이어서 합니다. 볼륨 화면에 ‘볼륨 복제’ 튜토리얼을, `/services`에 볼륨 복제·CephFS·공유 볼륨을 비교하는 ‘공유 저장소’ 안내를 추가했습니다.
- Attaching a volume to a booking can now copy it first and attach the copy. The volumes page has a clone tutorial, and `/services` has a shared storage guide that compares clones, CephFS and shared volumes.
- **인스턴스 트래픽** 화면을 추가했습니다(#207). 송수신량, 패킷, 연결 시도, IPv4/IPv6, 프로토콜, 포트·서비스, 상대 IP, 국가, 응답 없는 연결과 재설정(RST)을 인스턴스별·네트워크별로 봅니다. 패킷 헤더만 노드에서 집계하며 패킷 내용은 읽지 않습니다. 멤버는 자기 프로젝트의 인스턴스만 보고, 시스템 관리자의 열람은 사유와 함께 대상 프로젝트에 공개됩니다. 기본값은 꺼짐이고 켜기 전에는 메뉴와 링크도 보이지 않습니다. 켠 뒤 컴퓨트 노드에 수집기를 설치해야 합니다. [운영 안내](docs/network-traffic.md)
- New **Instance traffic** pages (#207): volume, packets, connection attempts, IPv4/IPv6, protocols, ports and services, peer addresses, countries, unanswered connections and resets, per instance and per network. Nodes count packet headers only; packet contents are never read. Members see their own project's instances, and an administrator's view is recorded with its reason for the project to see. Off by default, with no menu entry or link until it is enabled; compute nodes need the collector. [Operations guide](docs/network-traffic.md)

### Changed

- 토폴로지 **워크벤치**를 다시 만들었습니다. 도메인·프로젝트를 하나씩 열지 않아도 외부 네트워크, 라우터, 스위치, 인스턴스와 연결을 한 캔버스에서 바로 볼 수 있습니다. 카드에는 장치 아이콘과 상태가 있고, 로드밸런서는 배지로 표시합니다. 고정 IP는 장치를 가리키거나 선택했을 때만 나옵니다. 장치를 끌어 옮긴 위치는 저장되며 확대·이동·화면 맞춤과 검색 강조를 지원합니다.
- The topology **workbench** has been rebuilt. External networks, routers, switches, instances and their links are all on one canvas as soon as it opens, with no domain or project to drill into. Cards carry a device icon and status, load balancers are badges, and fixed addresses appear only when you point at or select a device. Dragged positions are kept, and zoom, pan, fit and search highlighting are supported.

### Fixed

- 토폴로지에서 도메인과 프로젝트가 UUID나 ‘소유자 미확인’으로 보이던 문제를 고쳤습니다. 네트워크가 없는 프로젝트도 실제 이름으로 표시합니다.
- Topology no longer shows domains and projects as UUIDs or "Unknown owner". Projects without a network of their own are named too.
- 워크벤치에서 포트 IP가 겹쳐 읽을 수 없던 문제를 고쳤습니다.
- Port addresses in the workbench no longer pile up on top of each other.

### Documentation

- 공유 볼륨(OCFS2, 기본 꺼짐)의 30분 초과 장애 시험 결과를 기록했습니다. 한 서버의 저장소만 30분 넘게 멈췄다가 돌아오면 볼륨이 손상될 수 있으므로, 해결하기 전에는 이 기능을 켜지 마세요. 자동으로 준비할 수 없는 VM을 위한 수동 절차와 대안 비교도 추가했습니다.

## [1.58.44] - 2026-12-30 (UTC)

### Security

- Dependabot이 보고한 의존성 취약점 185건 중 183건을 해소합니다(180건은 버전 상향, 3건은 이미 제거된 `cloud-shell` 잠금 파일). 주요 상향: `pypdf` 7.2.0, `mcp` 1.30.0, `soupsieve` 4.0, `msgpack` 1.2.3, `setuptools` 84.1.0, `@sveltejs/kit` 3.1.1, `vite` 8.2.6, `dompurify` 3.5.0, `katex` 0.18.2, `es-toolkit` 1.53.1.
- Dependabot에 아직 올라오지 않았지만 `pip-audit`·`npm audit`이 찾은 `pyasn1`(0.6.5)과 테스트 전용 `parse5`(`jsdom` 29.1.1 경유 8.1.1)도 함께 올립니다.
- 남은 2건(`Pillow` GHSA-rr9w-vmjp-9cg9, 같은 취약점의 두 잠금 위치)은 배포된 수정 버전이 없습니다. 취약한 `ImageMath` 나눗셈·나머지 연산은 Afterglow에서 사용하지 않습니다.

### Changed

- 프런트엔드를 SvelteKit 3과 TypeScript 6으로 올렸습니다. 빌드에는 Node 22.17 이상이 필요합니다. 설정은 `svelte.config.js` 대신 `vite.config.ts`에 있습니다. 운영 환경변수(`ORIGIN` 등)는 그대로 씁니다.

### Security (English)

- Resolves 183 of 185 Dependabot alerts (180 by upgrades, 3 belong to the already removed `cloud-shell` lock file). Notable upgrades: `pypdf` 7.2.0, `mcp` 1.30.0, `soupsieve` 4.0, `msgpack` 1.2.3, `setuptools` 84.1.0, `@sveltejs/kit` 3.1.1, `vite` 8.2.6, `dompurify` 3.5.0, `katex` 0.18.2, `es-toolkit` 1.53.1.
- Also upgrades two findings from `pip-audit` and `npm audit` that Dependabot had not raised: `pyasn1` (0.6.5) and the test-only `parse5` (8.1.1 through `jsdom` 29.1.1).
- The remaining 2 (`Pillow` GHSA-rr9w-vmjp-9cg9, one advisory in two manifests) have no released fix. Afterglow does not use the affected `ImageMath` divide or modulo operations.

### Changed (English)

- The frontend now runs on SvelteKit 3 and TypeScript 6. Building needs Node 22.17 or newer. Configuration lives in `vite.config.ts` instead of `svelte.config.js`. Production environment variables such as `ORIGIN` are unchanged.

## [1.58.43] - 2026-12-30 (UTC)

### Removed

- 프로젝트 역할 `project_member`·`project_reader`를 더 이상 사용하지 않습니다(#210). 표준 `member`·`reader`를 사용하고, 프리셋 계층은 `project_owner → project_admin → member → reader`입니다. 옛 역할의 새 할당과 연결은 거부합니다. 역할과 기존 할당은 자동으로 지우지 않습니다.
- The project roles `project_member` and `project_reader` are retired (#210). Use the standard `member` and `reader`; the preset hierarchy is `project_owner → project_admin → member → reader`. New grants and links of the old roles are refused. Existing roles and assignments are not removed automatically.

### Changed

- 마이그레이션 전에도 옛 할당을 가진 사용자의 권한은 그대로이며, 화면·API·MCP는 `member`·`reader`로 보여 줍니다. 멤버 편집에서 역할을 빼면 옛 할당도 함께 회수합니다.
- Before the migration, holders of the old assignments keep their rights and see them as `member`/`reader`; removing a role also revokes the old grant.

### Added

- 운영자용 `backend/scripts/retire_project_roles.py`: 기본 dry-run(건수·ID만 출력), 0600 snapshot, 재실행 가능한 적용, rollback. 옛 역할 ID가 들어 있는 MCP 연결은 적용 뒤 다시 승인해야 합니다. [운영 절차](docs/operations/retire-project-roles.md)를 먼저 확인하세요.
- Operator script `backend/scripts/retire_project_roles.py`: dry run by default (counts and IDs only), 0600 snapshot, repeatable apply and rollback. MCP connections containing retired role IDs must be approved again after applying; see the [procedure](docs/operations/retire-project-roles.md).

## [1.58.42] - 2026-12-29 (UTC)

### Added

- 토폴로지에 **워크벤치** 보기를 추가했습니다. 도메인·프로젝트·네트워크·서브넷·장치를 목록에서 찾아 들어가고, 네트워크를 열면 장치를 직각 케이블로 연결해 보여 줍니다. 장치를 고르면 인터페이스의 상태·MAC·IP·수집된 전송률과 보안 그룹 규칙, 두 인스턴스 사이의 연결 구성 판정을 확인할 수 있습니다. 판정은 구성 분석이며 실제 패킷 시험이 아닙니다.
- Topology has a **Workbench** view. Find domains, projects, networks, subnets and devices in the list; opening a network draws its devices on orthogonal cables. Selecting a device shows its interfaces (state, MAC, IP, sampled rate), security group rules and a configuration check between two instances. The check analyses configuration; it does not send packets.
- 인스턴스·네트워크·라우터 상세에서 일반 사용자도 포트와 연결을 그림으로 볼 수 있습니다. 현재 프로젝트의 논리 연결만 보이며, 물리 배선은 계속 시스템 관리자에게만 보입니다.
- Instance, network and router details draw ports and their connections for every user. Only logical connections of the current project are shown; physical wiring stays limited to system administrators.
- 튜토리얼을 내 실제 리소스로 진행할 수 있습니다. 시작할 때 ‘실제 리소스’와 ‘예시 데이터로 연습’ 중에서 고릅니다. 만들기·정지·삭제는 직접 누를 때만 실행되고, 실제 진행 중 빈 이름 칸은 `tutorial-`로 시작하는 이름으로 채워집니다. 끝나면 남은 리소스 목록과 여는 링크를 보여 줍니다. 모든 사용자에게 영향을 주는 관리자 튜토리얼과 예약 볼륨 튜토리얼은 연습 전용입니다. 개인·계정 공간에서는 예약·프로젝트 관리 튜토리얼을 제공하지 않습니다.
- Tutorials can run on your own real resources. Starting one asks for real resources or practice with example data. Creating, stopping and deleting happen only when you click; during a real run an empty name field is filled with a `tutorial-` name, and the end of the guide lists what is left with links to it. Administrator tutorials that affect everyone and the booking-volume tutorial stay practice-only. Personal and account spaces do not offer the reservation and project-management tutorials.
- `/services`에 인스턴스, 볼륨, 네트워크, k3s, 외부 AI 연결(MCP)의 짧은 사용 안내(한국어·영어)를 추가했습니다.
- Short Korean and English guides for instances, volumes, networks, k3s and external AI access (MCP) are available under `/services`.

### Changed

- 토폴로지는 워크벤치로 열립니다. 이전에 저장한 보기 선택은 한 번 초기화되며 레인·캔버스·그리드는 그대로 고를 수 있습니다.
- Topology opens in the workbench. The previously saved view choice is reset once; lane, canvas and grid remain available.
- `GET /api/v1/networks/ports`와 `GET /api/v1/admin/all-ports`에 선택적 `network_id`·`device_id` 필터를 추가했습니다. 프로젝트·도메인 범위는 그대로입니다.
- `GET /api/v1/networks/ports` and `GET /api/v1/admin/all-ports` accept optional `network_id` and `device_id` filters. Project and domain scope are unchanged.
- 오브젝트 스토리지, 이미지, VM 생성, Waygate, Palimpsest Hub의 목록에서 정규식 검색을 열 필터 또는 일반 텍스트 필터로 바꿨습니다. 서버 검색 범위와 페이지 이동은 유지합니다. (#212)
- Object storage, image, VM creation, Waygate and Palimpsest Hub lists now use column or plain-text filters instead of regex boxes. Server search scope and pagination are unchanged. (#212)

### Fixed

- 일정표를 좌우로 옮겨도 예약 막대의 이름과 설명이 보이는 영역의 왼쪽에서 시작합니다.
- Booking names on the schedule now start at the visible edge while scrolling sideways.

- 오브젝트 스토리지에서 느린 휴지통·계정 통계 요청이 버킷 목록 갱신을 막지 않습니다. 통계는 갱신 실패 시 마지막 성공 값을 유지합니다. (#212)

- 파일 스토리지 정보가 늦게 응답해도 접근 규칙은 먼저 표시되고 독립적으로 갱신됩니다. (#212)

- 클러스터 상세와 스택 탭을 독립적으로 갱신하고, 갱신 실패 시 마지막 성공 결과를 유지합니다. (#212)

- 관리자 오브젝트 스토리지에서 갱신이 실패해도 마지막 성공 목록과 합계를 유지합니다. 일부 계정만 조회된 경우에는 합계를 표시하지 않습니다. (#212)

- 사용량 보고서, 쿼터, 채팅 사용량이 따로 갱신됩니다. 기간 변경에 실패해도 이전 기간의 날짜와 수치를 유지합니다. (#212)

- 관측 화면은 목록을 새로 고치지 못해도 선택한 인스턴스를 유지합니다. 메트릭 차트와 요약은 따로 갱신되며 이전 데이터에는 실제 기간을 표시합니다. (#212)

- 프로젝트 DB 상세에서 자동 백업 설정이 늦어도 백업 목록을 먼저 표시하며, 새로고침 실패 시 같은 범위의 마지막 성공 결과를 유지합니다. (#212)

## [1.58.41] - 2026-12-29 (UTC)

### Added

- MCP 도구 `afterglow_reservation_finish`: 실행 중인 내 고성능 컴퓨팅 예약을 지금 끝냅니다. 웹 ‘지금 끝내기’와 같은 서비스를 쓰며 미리보기·확정이 필요합니다. 도구 카탈로그 5에 추가되며 기존 연결의 도구 목록은 바뀌지 않습니다.
- MCP tool `afterglow_reservation_finish`: end your own running high-performance computing booking now, through the same service as "End now" on the web, after preview and confirmation. It is added in tool catalogue 5; existing connections keep their tool list.

### Changed

- 개인 프로젝트 및 Personal·Accounts 도메인에서는 고성능 컴퓨팅 예약과 일반 프로젝트·도메인 관리 기능을 제공하지 않습니다. API·MCP·예약 워커에 제한을 적용하고, 웹은 관련 메뉴를 숨기며 직접 접속에 안내를 표시합니다. 조직 작업 공간과 시스템 운영 경로의 권한은 유지합니다.

### Fixed

- 관리자 인스턴스 표에서 고정 IP·유동 IP 헤더가 두 번 나오고 값이 다른 열 아래로 밀리던 문제를 고쳤습니다(1.58.39). 열 순서는 생성일, 고정 IP, 유동 IP입니다. 볼륨 백업·스냅샷 표의 빈 상태 행이 마지막 열까지 채우지 않던 문제도 고쳤습니다.
- The admin instances table no longer repeats the fixed and floating IP headers or shifts values under the wrong header (1.58.39); the columns are Created, Fixed IP, Floating IP. The empty-state row of the volume backup and snapshot tables now spans every column.

## [1.58.40] - 2026-12-29 (UTC)

### Added

- 내 상주 서버 예약(예정·사용 중)에 SSH 키를 나중에 추가할 수 있습니다. 공개 키 붙여넣기, 저장한 키, GitHub 계정을 고르면 Afterglow의 관리 계정이 서버에 설치하고, 예약 창이 키 지문과 설치 결과를 보여 줍니다. 추가한 키도 예약과 함께 만료됩니다. MCP 도구 `afterglow_reservation_key_add`(도구 카탈로그 버전 4)도 같은 일을 합니다.
- SSH keys can be added to your own scheduled or active resident booking later: paste a public key, pick a saved one or name a GitHub account. Afterglow's management account installs them, the booking dialog shows the fingerprints and whether that worked, and they expire with the booking. The MCP tool `afterglow_reservation_key_add` (tool catalogue version 4) does the same.

### Changed

- 시작 전에 취소한 예약은 일정표·목록·접속 안내에서 본인과 다른 사용자 모두에게 보이지 않습니다. 기록은 데이터베이스에 남습니다.
- Bookings cancelled before they started are no longer shown to anyone in the schedule, the list or the connection notices. Their record stays in the database.
- 시작한 뒤 취소한 예약은 ‘지금 끝내기’와 똑같이 그 시각에 끝나고 서버도 똑같이 정리되며, 실제로 쓴 시간만큼 ‘취소됨’으로 표시됩니다. 예전에 취소한 예약도 취소 시각까지만 표시합니다.
- A booking cancelled after its start now ends at that moment with the same cleanup as "End now", and is shown as cancelled for the time it really had. Older cancelled bookings are shown until their cancellation too.
- 예약 페이지의 튜토리얼 버튼을 서버 시각 옆에서 ‘사용 등록’ 버튼 옆으로 옮겼습니다.
- The tutorial button of the booking page moved from beside the server clock to beside the registration button.

### Fixed

- 서버 관리자가 예약 계정의 설명(passwd comment)을 바꾸면 사용 중인 예약의 SSH 키가 지워지던 문제를 고쳤습니다. 기록해 둔 UID와 홈 디렉터리로 같은 계정인지 확인합니다.
- Changing the passwd comment of a booking account on the server no longer removes the SSH keys of its running booking; the recorded UID and home directory prove the account.

## [1.58.39] - 2026-12-29 (UTC)

### Added

- 상주 GPU 인스턴스에서 설치된 패키지와 최신 후보 버전을 검색하고, 예약자가 패키지를 요청하면 도메인 매니저가 검토해 설치합니다(SQL 145).
- Booked users can search installed and candidate package versions on resident GPU instances and request packages for a domain manager to review (SQL 145).
- 시스템 관리자가 저장소 서명 키를 확인해 버전별 apt 템플릿을 게시할 수 있습니다(SQL 146). 예약자는 요청하고 도메인 매니저는 상주 Ubuntu/Debian 인스턴스에서 변경을 미리 확인한 뒤 설치합니다. 게스트의 apt 캐시 검색과 후보·설치 버전 조회를 지원합니다.
- System administrators can publish versioned APT templates after verifying the repository signing key (SQL 146). Booked users can request them, and domain managers can preview changes before installation on resident Ubuntu/Debian instances. Guest APT cache search shows candidate and installed versions.
- **Quota administration:** the quota page of the system administrator starts with every domain (domain limit, sum of project quotas and use), opens a domain's projects and edits the quotas of each project. Project management links to it again.
- Domain managers have a **Project quotas** page and a quota action for each project in project management.

### Changed

- GPU limit requests moved to their own tab, which shows the number of open requests.
- A project quota save names the limits that were shown; if someone else changed one in between, nothing is saved. A value below current use asks for confirmation.
- 상주 등록의 **연결만 해제**와 **인스턴스 제거**를 분리했습니다. 인스턴스 제거는 Afterglow가 만든 내부 인스턴스에만 제공됩니다. 연결 해제는 재부팅 없이 Afterglow가 추가한 것으로 확인되는 관리 접근·설정을 정리하고, 예약 홈은 기본적으로 보존합니다.
- Resident management now distinguishes disconnecting from deleting the instance. Only instances created by Afterglow offer deletion. Disconnecting does not reboot the machine, cleans up provably Afterglow-owned access and settings, and keeps booking homes by default.
- 이전 버전이 작성 기록 없이 준비한 서버도 연결을 해제할 수 있습니다. 내용이 정확히 일치하는 관리 키 줄·sudo 규칙·SSH 설정·fstab 줄·공유 볼륨 설정만 정리하며, 관리 계정은 남깁니다.
- Servers prepared by an earlier release, without ownership records, can be disconnected too. Only the management key line, sudo rule, SSH settings, fstab lines and shared volume settings whose content matches exactly are removed; the management account stays.
- 연결 해제는 바인드 마운트 아래의 파일, 관리자가 만든 보존 홈 상위 디렉터리, 기록에 없는 노드가 있는 공유 클러스터를 건드리지 않습니다.
- Disconnect preserves files behind bind mounts, pre-existing retained-home parent directories, and shared clusters with unrecorded nodes.
- 목록의 열 필터를 데스크톱 메뉴와 모바일 시트에서 동일하게 사용합니다. 선택을 모두 해제하면 모든 행이 보이고, 필터를 다시 열어도 선택이 유지됩니다. 이미지 버전 등 기존의 다중 필드 검색은 별도로 유지합니다.
- 주요 목록은 처음 로딩하거나 결과가 없거나 요청이 실패해도 표 안에 상태를 표시합니다. 관리자 그룹·도메인 쿼터 목록은 특정 도메인 선택 없이 전체를 표시합니다.

### Fixed

- 일정표가 다른 사용자의 취소·실패한 예약을 사용 중인 시간처럼 그려 예약이 겹쳐 보이던 문제를 고쳤습니다.
- The calendar no longer draws other users' cancelled or failed bookings as occupied time.

- 연결 없이 쓰는 정리 명령이 예약 전후 접속 창이 열려 있던 서버의 GPU 제한(systemd 설정·부팅 서비스), cron/at 거부 목록 항목, 접속 창 상태 파일까지 지웁니다.
- The manual cleanup command for a server without contact also removes the GPU limits (systemd settings and boot service), cron/at deny entries and state files that open login windows around a booking leave behind.

## [1.58.38] - 2026-12-28 (UTC)

### Fixed

- 예약 볼륨 API의 5xx 안내 코드가 "내부 서버 오류"로 가려지던 문제와, 같은 서버에서 XFS 볼륨과 그 복제본을 함께 마운트하지 못하던 문제를 고쳤습니다.
- Reservation volume errors with a 5xx status keep their reason instead of a generic text, and an XFS volume and its clone can be mounted on the same server.
- SQL148이 없는 데이터베이스를 업그레이드할 때 SQL147 단계가 아직 추가하지 않은 열을 확인하다 실패하던 순서를 고쳤습니다.
- Upgrading a database without SQL148 no longer fails because the SQL147 step checked a column that is added later.
- SQL147 직후 아직 적용하지 않은 SQL148을 검사해 기존 DB 업그레이드가 중단될 수 있던 부트스트랩 순서를 수정했습니다.
- 이미지·채팅·미디어 모델 선택기와 관리자 레지스트리가 Lumen의 공통 표시 순위를 사용합니다. 공급자 그룹과 관리자 수동 순서는 유지하고, 자동 정렬은 높은 티어와 최신 버전을 우선합니다.
- 예약 타임라인을 축소했을 때 짧은 예약 블록이 뒤 예약 영역까지 넘쳐 겹쳐 보이던 문제를 고쳤습니다. 블록 폭은 실제 시간과 같고, 뒤에 빈 자리가 있을 때만 누르기 쉽게 최대 8px까지(다음 예약·현재 시각을 넘지 않게) 넓힙니다. 끌어서 선택하는 미리보기도 테두리가 폭을 늘리지 않습니다.

### Changed

- 다른 프로젝트의 인스턴스에 볼륨을 연결할 때 소유 프로젝트가 잠시 바뀌는 데 대한 명시적 동의가 필요합니다. API의 `POST …/volumes/loans`는 `accept_transfer: true`가 없으면 `409`를 반환합니다.
- Attaching a volume to an instance of another project now needs explicit consent to the temporary change of ownership; `POST …/volumes/loans` answers `409` without `accept_transfer: true`.
- 사용 가이드(`/docs`)와 GitHub Pages 문서의 배치를 바꿨습니다. 헤더는 스크롤하면 사라졌다가 떠 있는 바로 돌아오고, 문서 목록과 목차는 고정되며, 읽는 절이 표시됩니다. 글 끝에는 도움 요청 카드와 이전·다음 링크가 생겼고, 좁은 화면에서는 하단 바의 시트로 목록과 목차를 엽니다.
- New documentation page layout for `/docs` and the GitHub Pages site: a header that returns as a floating bar, sticky page list and outline with the current section marked, a help card and previous/next links, and bottom-bar sheets on narrow screens.
- 새로 만들거나 수정한 상주·외부 서버 예약은 게스트가 GPU 전체 차단을 확인하면 기본 15분 전부터 SSH로 접속할 수 있습니다. GPU 사용은 예약 시간에만 제공하며 시작 시 다시 접속해야 합니다. 주문형 VM은 더 일찍 부팅하지 않습니다.
- 이미지 스튜디오를 화면 전체를 쓰는 갤러리로 다시 설계했습니다. 이미지는 저장된 가로·세로 비율 그대로 자르지 않고 정렬된 행으로 보이며, 프롬프트·작성자·비용은 가리키거나 초점을 두었을 때와 큰 상세 화면에만 보입니다. 입력창은 아래에 작게 붙어 있다가 입력을 시작하면 화면 가운데(휴대폰은 전체 화면)로 올라와 모델·크기·품질·개수·스타일·고급 설정·공유를 고를 수 있고, `Esc`로 닫아도 초안이 남습니다. 진행·실패·취소 작업은 갤러리 타일로 보이며 "작업 결과"와 "이 브라우저의 작업" 영역은 없앴습니다.
- Image Studio is now an edge-to-edge gallery: pictures keep their own aspect ratio in justified rows without cropping, details appear on hover, focus or in a large viewer, and a small docked prompt moves to a centered (full screen on phones) overlay with all options when you start typing. Running, failed and canceled jobs are tiles in the grid; the separate result and browser-job sections are gone.
- 갤러리 이미지는 화면 근처에 온 것만 한 번에 최대 4개씩 내려받고, 받은 이미지는 탭을 바꿔도 다시 받지 않습니다. 완성된 이미지에는 점 효과 대신 단순한 자리 표시를 씁니다.
- Gallery images download only near the viewport, at most four at a time, are not downloaded again after a tab switch, and use a plain placeholder instead of the dot effect.
- 이미지 변형을 제공하는 Lumen이면 갤러리·작업 타일은 512px, 상세 화면과 새 결과는 1600px WebP를 받고 **다운로드**는 원본을 받습니다. 제공하지 않거나 요청이 거절되면 지금처럼 원본을 씁니다. 갤러리 이미지는 서버가 `private`로 표시한 경우에만 브라우저가 보관하고 `ETag`로 다시 확인하므로, 공유 해제·삭제는 이미 받은 화면에 최대 그 보관 시간(Lumen 기본 1시간)만큼 늦게 반영될 수 있습니다.
- With a Lumen that offers image renditions, gallery and job tiles load 512px WebP copies, the viewer and new results 1600px copies, and Download saves the full file; otherwise the full file is used as before. The browser keeps a gallery image only when the server marks it private and revalidates it by ETag, so an unshare or delete can take up to that lifetime (one hour in Lumen) to reach a copy that is already loaded.
- 토폴로지 화면(프로젝트·관리자)은 세 보기 모두 헤더 아래 화면을 그대로 채우고 페이지 스크롤이 생기지 않습니다. 80rem 폭 제한을 없애고, 개수와 레인 범례는 작업 영역 바닥글(범례는 팝오버)로 옮겼습니다.
- 레인 보기는 작업 영역 안에서만 스크롤합니다. 네트워크 헤더 행은 위에, 리소스 열은 왼쪽에 고정되고 검색 줄은 그대로 남으며, 레인은 남는 폭을 나눠 갖습니다.
- 캔버스·그리드 보기는 그리는 면이 영역을 가득 채웁니다. 창 크기나 사이드바를 바꾸면 화면을 다시 맞추고, 그 밖에는 확대·이동한 상태를 유지합니다. 캔버스 툴바는 한 줄(좁은 폭에서는 `생성` 메뉴)이며 범례·도움말은 면 위에 열립니다.

### Added

- 고성능 컴퓨팅 예약 창에서 내 프로젝트의 볼륨을 보고, 연결하거나 새로 만들 수 있습니다. 볼륨마다 유형과 연결 방식(한 번에 한 인스턴스, 여러 인스턴스에 동시 연결)을 표시하고, 따라 하는 튜토리얼과 외부 서버용 `rsync` 명령을 제공합니다. 새 볼륨은 사용자의 프로젝트에 만들며, 서버 원장·Cinder·게스트에서 모두 빈 새 볼륨임을 확인한 뒤 ext4로 한 번만 포맷합니다(SQL150).
- The booking dialog for high-performance computing now lists the volumes of your project and lets you attach one or create a new one, shows the type and whether several instances may attach it, and comes with a tutorial and an `rsync` command for external servers. A new volume is made in your own project and formatted once with ext4, only after the server ledger, Cinder and the guest all agree that it is new and blank (SQL150).
- 볼륨 목록과 상세에 **복제**를 추가했습니다. 할당량과 상태를 먼저 확인하고, 사용 중인 볼륨은 확인을 받은 뒤 복제합니다. 새 동시 연결(multiattach) 볼륨 만들기와 복제는 꺼 두었습니다. 격리 시험에서 데이터 손상이 확인되어 `[gpu] resident_shared_volumes_enabled`(기본 `false`)를 켠 경우에만 API가 허용합니다.
- Volumes can be cloned from the list and the detail page, with quota and state checks and an explicit confirmation for a volume in use. Creating or cloning multiattach volumes is off unless `gpu.resident_shared_volumes_enabled` is set, because isolated tests showed data corruption.
- 기능·API 문서와 분리한 공개 `/services` 튜토리얼을 추가했습니다. 첫 서비스는 고성능 컴퓨팅 예약이며, 한국어·영어로 예약과 SSH 접속, GPU 및 rootless Docker 사용, 종료 전 결과 보관과 문제 해결을 안내합니다.
- Added public service tutorials at `/services`, separate from feature and API docs. The first Korean and English guides cover HPC booking, SSH access, GPU and rootless Docker usage, saving results and troubleshooting.
- 사용 가이드(`/docs`)에 **가이드 / MCP / 변경 이력** 탭을 추가했습니다. MCP 탭은 API 문서처럼 개요와 연결 방법(OAuth 클라이언트·개인 키·카탈로그 버전과 재연결 이유), 서비스별 도구 레퍼런스(읽기/쓰기, 필요한 프로젝트 역할·OAuth scope, 인자·결과·오류, 미리보기·확인, 호출 예시, 대응하는 콘솔 화면)를 보여 줍니다. 도구 정보는 백엔드 MCP 레지스트리에서 스크립트로 생성하며, 어긋나면 테스트가 실패합니다.
- **권한 선택·확인**: 서비스·도구를 고르면 필요한 역할·scope·승인 작업을 보여 주고, 로그인하면 현재 프로젝트 역할과 내 MCP 연결(OAuth·개인 키)로 실제 사용 가능한 도구를 확인합니다(조회 전용). 로그인하지 않으면 정적 표를 보여 줍니다.
- **변경 이력** 탭: `CHANGELOG.md`에서 빌드할 때 만든 버전별 변경 사항(추가·변경·수정, 한국어·영어)을 최신순으로 보여 주며 버전마다 주소(`#v-1.58.34`)가 있습니다. 모든 안내는 9개 언어입니다.
- `GET /api/v1/auth/mcp-tokens`·`/mcp-oauth/grants`의 `projects`에 프로젝트별 승인 작업(`operations`)을 포함합니다(Keystone 역할은 노출하지 않습니다).
- A **Guides / MCP / Release notes** tab bar in the docs. The MCP tab is an API-style reference (overview, how to connect with an OAuth client or personal key, catalogue versions and why to reconnect, and per-service tool pages with read/write, required project role and OAuth scope, arguments, results, errors, preview and confirmation, an example call and the matching console screen), generated from the backend registry with a test that fails on drift.
- A permission selector: choose services or tools to see the role, scope and approved operations they need; signed in, check which tools your project role and MCP connections actually allow (read-only). Signed-out readers see the static table.
- A release-notes tab generated from `CHANGELOG.md` at build time, newest first, with an anchor per version (`#v-1.58.34`), in all nine languages.
- `GET /api/v1/auth/mcp-tokens` and `/mcp-oauth/grants` now include each project's consented `operations` in `projects` (never Keystone roles).
- 도메인 관리자용 예약 SSH 유예 정책 API를 추가했습니다. 예약 전과 후를 각각 0–120분으로 조절하거나 끌 수 있습니다.
- 상주·외부 서버 예약이 끝나거나 **지금 끝내기**를 눌러도 기본 15분 동안 SSH로 파일을 복사할 수 있습니다. GPU를 쓰는 프로그램과 컨테이너만 종료하고 GPU를 차단하며, 반납이 확인되면 같은 GPU의 다음 예약이 바로 시작됩니다. 확인할 수 없으면 기존처럼 즉시 전체 정리합니다.
- 예약 서버에 원래 있던 로그인 계정(이후에 만든 계정 포함)도 rootless Docker를 선택해 쓸 수 있습니다. `docker --context rootless`로 사용하며 기본 `docker`, 시스템 데몬과 컨테이너, `docker` 그룹은 바뀌지 않습니다. linger 없이 첫 명령에서 데몬이 시작하고, 추가한 항목은 서버에 기록되어 되돌릴 수 있습니다.
- Existing login accounts on reservation servers (and accounts created later) can opt into rootless Docker with `docker --context rootless`. The default `docker`, the system daemon and its containers and the `docker` group are unchanged; the daemon starts on first use without lingering, and every addition is recorded and reversible.

## [1.58.37] - 2026-12-28 (UTC)

### Fixed

- 고성능 컴퓨팅 예약 화면 오른쪽 위에 서버 시각을 크게 표시합니다. 끝나거나 취소된 예약의 알림에서 진행 단계와 경과 시간을 없앴습니다.
- The reservation page shows a large server clock at the top right; a finished or cancelled booking notice no longer shows steps or elapsed time.

## [1.58.36] - 2026-12-28 (UTC)

### Added

- 고성능 컴퓨팅 예약 도구 모음에 서버 기준 UTC 시계를 표시합니다. 기기 시각이 5초 넘게 다르면 안내합니다.
- 예약 접속 안내에 GPU가 자동으로 선택된다는 설명을 9개 언어로 추가했습니다. 사용자 가이드에 다시 접속해야 하는 경우와 Blackwell GPU의 PyTorch 요구 사항(CUDA 12.8 이상 빌드)을 적었습니다.

### Changed

- 고성능 컴퓨팅 예약의 시작·종료·연장을 15분 단위로 정합니다. 최소 15분, 최대 48시간이며 경계를 벗어난 API·MCP 요청은 `422 gpu_reservation_time_step_invalid`로 거부합니다. 기존의 분 단위 예약은 그 시각을 바꾸지 않는 한 유지됩니다.
- 예약 폼의 기본 시작이 다음 정시가 아니라 다음 15분이 되고, 15분·30분 빠른 기간 선택, 15분 간격 시각 선택기, 확대한 타임라인의 옅은 15분 안내선을 추가했습니다.

### Fixed

- 상주 예약의 시작·종료 처리를 서버 점검과 분리했습니다. 접속이 불확실했던 요청은 같은 계정으로 재시도하며, 이전 예약의 정리가 접속을 막고 있으면 이유를 표시합니다.
- GPU 일부만 예약한 상주·외부 서버 계정에서 GPU를 찾지 못하던 문제를 고쳤습니다(장치 제한이 켜진 서버에서 `torch.cuda.is_available()`이 `False`). `CUDA_VISIBLE_DEVICES`와 `NVIDIA_VISIBLE_DEVICES`에 서버의 GPU 번호 대신 GPU UUID를 설정합니다. 진행 중인 예약은 다음 점검에서 실행 중인 프로그램을 끊지 않고 자동으로 다시 적용됩니다. 이미 열린 SSH 세션·`tmux`·IDE 원격 서버는 종료한 뒤 다시 접속해야 합니다.
- UUID를 읽지 못하거나 예약한 GPU가 MIG 모드이면 잘못된 장치를 선택하지 않고 그 예약에만 `gpu_resident_gpu_uuid_unavailable` 또는 `gpu_resident_gpu_mig_unsupported`를 표시합니다.
- Bookings of some of a server's GPUs now name them by UUID, so CUDA finds them behind the device limit. Open bookings are updated at the next check; reconnect sessions that were already open.


## [1.58.35] - 2026-12-28 (UTC)

## [1.58.34] - 2026-12-27 (UTC)

### Added

- Afterglow MCP 카탈로그 v3에 Drover·Waygate·Palimpsest 프로젝트 도구 23개(조회 10개, 변경 13개)를 추가했습니다. 변경은 프로젝트 member 이상, 선택한 동의 작업, 서비스 네이티브 인가 및 미리보기 확인이 필요합니다. 기존 연결의 카탈로그 v1·v2 도구 목록은 유지됩니다.
- 채팅 응답이 스트리밍되는 동안 새 글자가 잠깐 뒤섞였다가 왼쪽부터 풀리는 디코드 효과를 보여줍니다. 선택·복사·화면 읽기는 항상 실제 글자를 읽고, 이전 메시지와 동작 줄이기 설정에는 적용하지 않습니다.
- Newly streamed chat characters briefly scramble and resolve left to right; selection, copy and screen readers always get the real text, and history and reduced motion are unaffected.
- 모델 목록, 모델 등급 체인, 제공자 계정·키, 도메인·프로젝트 표시 순서를 끌어서 바꿀 수 있습니다. 키보드(스페이스·방향키·Esc)로도 됩니다.
- Model lists, model tier chains, provider accounts and keys, and domain/project display order can be reordered by dragging or from the keyboard.
- 갱신으로 바뀐 요약 숫자에 공용 숫자 릴을 적용합니다. 첫 값과 모션 감소 설정에서는 즉시 표시하고, 보조 기술에는 정확한 최종값을 제공합니다.
- 생성 이미지(채팅 메시지, 이미지 스튜디오의 대기 상자·결과·갤러리·상세 창)에 대기·도착 효과를 추가했습니다. 만드는 동안 이미지 비율의 상자에서 점이 호흡하며 진행 문구를 보여 주고, 디코딩이 끝난 이미지는 점을 지나 나타납니다. 0.3초 안에 준비되면 바로 보이고, 실패하면 점이 멈춘 채 이유와 **다시 시도**를 보여 줍니다. 동작 줄이기에서는 200ms 페이드만 씁니다.
- Generated images now wait and arrive with an effect in chat messages and Image Studio (waiting box, results, gallery and detail dialog): a breathing dot grid with a status line while the image is made, then a reveal once it is decoded. Images ready within 0.3s appear directly, failures stop the dots and offer a reason and retry, and reduced motion uses a 200ms fade.

### Changed

- MCP 동의 화면은 내부 권한 ID 대신 서비스별 연결 범위를 9개 언어로 설명합니다.
- 채팅 이미지 생성의 정사각형 자리표시자(문자 스피너와 sweep)를 위 효과로 바꿨습니다.
- The square chat image-generation placeholder (character spinner and sweep) is replaced by that effect.
- 첫 화면의 3/4 이상이 본문이 되도록 공용 페이지 머리(제목·탭·설명·도구 줄)를 압축했습니다. 탭 줄에 생기던 세로 스크롤바를 없앴습니다.
- The shared page shell is compact so that content owns most of the first screen, and tab strips no longer show a vertical scrollbar.
- 왼쪽 사이드바는 구분선 하나로 나뉜 열이며 68px 아이콘 레일로 접힙니다. 접힘은 사람별로 기억하고 1024px 미만에서는 스스로 접힙니다. `Ctrl/Cmd+\`로도 접습니다. 개요 화면에도 사이드바가 보이고, 모든 서비스 메뉴는 화면을 덮지 않고 같은 열에 열립니다.
- The left sidebar is a divided column that folds to a 68px icon rail, is remembered per person, and also appears on the overview pages; the all-services menu docks into the same column.
- 1024px 이상에서 오른쪽 패널은 본문 안에 둥근 면으로 열려 본문을 밀어냅니다. 본문은 560px보다 좁아지지 않습니다.
- From 1024px right panels open inset and push the page, which never drops below 560px.
- 휴대폰에서 전체 메뉴를 열면 본문이 오른쪽으로 밀려나며, 뒤로가기가 메뉴를 먼저 닫습니다.
- On phones the page slides off a full-screen menu, and back closes the menu first.

### Fixed

- 대시보드 인스턴스와 쿼터가 독립적으로 표시·갱신됩니다. 메트릭 범위를 변경해도 새 응답 전까지 이전 그래프가 유지됩니다.
- 인스턴스·키페어·키 관리자 목록의 로딩을 표 본문에 표시합니다. 키 관리자의 목록과 쿼터는 다른 탭의 응답을 기다리지 않습니다.
- 네트워크·유동 IP, 보안 그룹·쿼터, 볼륨·스냅샷의 응답을 독립적으로 표시합니다. 느리거나 실패한 갱신은 이미 표시된 다른 데이터를 가리지 않습니다.
- 이미지·라우터·스토리지 등 주요 목록 11개에서 첫 로딩을 목록 또는 카드 영역에 표시합니다. 사용량 화면은 기간 변경 중에도 이전 결과와 해당 기간을 표시합니다.
- 파일 스토리지 목록과 관리 화면은 쿼터·라이브러리 응답이 늦어도 저장소 목록을 표시하고 갱신합니다. 관리 화면은 갱신에 실패해도 기존 목록을 유지합니다.
- 예약 서버의 Rootless Docker: Ubuntu `docker.io` 서버에도 엔진과 컨테이너를 건드리지 않고 Rootless Docker와 NVIDIA Toolkit을 준비합니다. `uidmap`이 `login`/`passwd`의 배포판 보안 리비전을 요구하던 서버(DGX Spark 등)가 `docker_packages`에서 멈추던 문제, 이미 설정된 Docker/NVIDIA 저장소와의 `Signed-By` 충돌, AppArmor 프로파일 중복을 고쳤습니다. 준비 완료는 사용자 데몬이 실제로 시작되어 `docker info`가 응답할 때만 표시하며, 이전에 끝난 서버도 업그레이드 후 자동으로 다시 확인합니다.
- Reservation rootless Docker now works on Ubuntu `docker.io` servers (engine and containers untouched, NVIDIA Toolkit added), no longer stops at `docker_packages` when `uidmap` needs a matching `login`/`passwd` revision (DGX Spark), avoids repository and AppArmor profile conflicts, reports ready only after a user daemon answers `docker info`, and re-checks finished servers after the upgrade.


## [1.58.33] - 2026-12-27 (UTC)

### Added

- 도메인 매니저용 **인스턴스 설정** 화면을 추가했습니다. 인스턴스 목록·상세·패키지의 재부팅 차단 안내에서 열어, 외부 서버의 '이 서버를 재부팅하지 않음' 설정(확인 필요, 재부팅하지 않음)과 표시 이름·전원 방식·GPU 장치 제한을 바꾸고 게스트 도구 상태를 봅니다. 이름 변경·장치 제한·재부팅 설정은 상세에서 이 화면으로 옮겼습니다.
- Added a per-instance settings page for domain managers, linked from the instance list, the detail and the blocked-restart notice in packages. It changes the external server's never-reboot setting (with confirmation; nothing is restarted), display name, power mode and GPU device limit, and shows guest tools status.
- DGX Spark(GB10)처럼 CPU·GPU가 메모리를 공유하는 외부 서버에서 `GPU 점유`·`CPU·시스템`·`여유`를 측정해 누적 그래프로 보여 줍니다. 측정할 수 없으면 `알 수 없음`으로 표시합니다.
- External servers whose CPU and GPU share memory (GB10) now show a stacked graph of GPU, CPU/system and free memory, measured from per-process GPU memory.
- 예약 서버에서 `docker` 그룹 권한 없이 사용자별 Rootless Docker를 준비합니다. Docker, NVIDIA Toolkit, GPU 설정 상태를 구분하며 예약 종료 보고서에 Rootless Docker 정리 결과를 표시합니다.
- Reservation guests can provision per-user Rootless Docker without `docker` group membership, with separate Docker, NVIDIA Toolkit and GPU setup status and a rootless cleanup result in the booking end report.

### Changed

- 예약의 접속 정보는 SSH 명령·계정·외부 IP·포트만 바로 보이고, SSH 키 지문·내부 IP·긴 안내는 "자세히"에 접혀 있습니다. 예약 알림에도 같은 항목과 인스턴스 이름을 표시합니다.
- Connection details show the SSH command, account, external IP and port; fingerprints, the internal IP and long notes are folded away.
- 예약 양식은 마지막 예약에 쓴 SSH 키 입력 방식, 저장된 키, GitHub 사용자 이름을 사용자별로 이 브라우저에 기억해 미리 선택합니다.
- The reservation form preselects the SSH key method, saved key and GitHub user name of your last booking in this browser.
- 고성능 컴퓨팅 예약의 관리자용 예약 한도를 별도 탭으로 옮기고, 이름·사용자 ID 검색과 페이지 탐색을 추가했습니다.
- Moved booking limits to a dedicated manager tab with name and user ID search and pagination.
- 고성능 컴퓨팅 예약 화면: 안내·경고 카드를 오른쪽 위 알림으로 옮기고(닫으면 다음 로그인 때 다시 표시, **1주일간 보지 않기**), 예약 한도는 **+ 사용 등록** 왼쪽의 작은 표시로 줄였으며, 일정표를 도구 줄 바로 아래에서 남은 높이만큼 보여 줍니다. 정렬·표시 옵션은 **보기 설정**으로 모았습니다.
- HPC reservations: notices are now toasts, the booking quota is a short text beside the register button, and the schedule starts under the toolbar.
- 모든 화면의 새로고침을 기호 버튼과 주기 선택이 붙은 하나의 컨트롤로 바꿨습니다.
- Every refresh control is now one split button: force refresh plus the interval selector.
- 상주 인스턴스 일정의 그래프가 레인 바닥의 좁은 높이에만 그려져 90% 위로 큰 빈 공간이 남던 문제를 고쳤습니다. 0–눈금 상한이 레인 전체 높이를 쓰고, CPU·메모리 눈금은 0–100%로 고정합니다. 용량 그래프(VRAM)는 용량이 상단입니다.
- Resident schedule graphs now use the whole lane height, percentages always use a 0–100 scale, and capacity graphs end at the capacity.

### Fixed

- 다른 프로젝트에서 보거나 외부 서버에서 진행 중인 내 예약이 "보기만 할 수 있습니다"로 표시되고 "여기서 끝내기"가 나오지 않던 문제를 고쳤습니다.
- Your own running booking can be ended again when it is viewed from another project or runs on an external server.

## [1.58.32] - 2026-12-27 (UTC)

### Fixed

- 예약 종료 점검이 `nvidia-smi`가 지원하지 않는 항목(`minor_number`)을 물어 이전 예약이 끝나지 않은 것으로 남고, 같은 GPU의 다음 예약이 열리지 않던 문제를 고쳤습니다.
- The end-of-booking check no longer depends on a query field some drivers lack, which left the previous booking unfinished and the next one unopened.

### Added

- 외부 Ubuntu GPU 서버에 공식 NVIDIA DCGM exporter를 설치하고, 외부 포트를 열지 않고 관리 SSH로 약 60초마다 수집합니다. 상세 화면에서 설치 상태와 차단 이유를 확인할 수 있습니다.
- External Ubuntu GPU servers can use the official NVIDIA DCGM exporter over management SSH at roughly 60-second intervals, without opening an inbound port. Server details show installation status and blockers.

### Fixed

- 시작 10분보다 먼저 잡은 예약의 진행 카드가 2/4에 머물던 문제를 고쳤습니다. 시작이 가까워지면 다시 확인해 접속 명령을 보여줍니다.
- The progress card of a booking made ahead now resumes near its start and shows the SSH command instead of staying at step 2 of 4.

## [1.58.31] - 2026-12-27 (UTC)

### Fixed

- 예약 일정표에서 GPU가 1개인 서버의 GPU 줄에 값이 나오지 않던 문제와, 외부 서버 그래프가 규칙적으로 끊기던 문제를 고쳤습니다.
- The calendar shows the GPU line of servers with one GPU, and graphs of external servers no longer break when a sample arrives a few seconds late.

### Added

- 관리자 라이브러리에 **Hub 쿼터** 화면을 추가했습니다. Palimpsest Hub의 무료·유료 등급별 이미지 게시 한도를 보고 바꾸며, 공개 게시는 사용자별, 내부 게시는 프로젝트별 재정의를 설정하거나 되돌릴 수 있습니다. 한도를 낮춰도 기존 이미지는 삭제되지 않습니다. OpenStack 프로젝트 쿼터와는 별개입니다.
- Added **Hub Quotas** to the administrator Libraries page. It shows and changes the image publication limits of the Palimpsest Hub by tier, and sets or resets overrides per user (public) or project (internal). Lowering a limit deletes nothing. These are not OpenStack project quotas.

### Changed

- 고성능 컴퓨팅 예약자는 전원 모드를 선택하지 않습니다. 선택한 인스턴스의 준비 시간이 기본 시작 시각에 적용되고, 시간 안내는 너무 이른 경우에만 표시됩니다. 도메인 예약 방식 카드는 예약마다 VM을 생성하는 기존 도메인에만 남습니다.
- HPC booking no longer asks users to choose a power mode. The chosen instance’s lead time adjusts suggested starts and is explained only when the chosen time is too early. The domain booking-mode card remains only for legacy per-booking domains.
- 도메인 매니저는 인스턴스 관리 목록과 상세에서 전원 모드를 확인하고 양방향으로 바꿀 수 있습니다. 상주형 전환은 꺼진 인스턴스를 켜며, 비상주형 전환은 사용 중이거나 예약이 임박한 인스턴스를 끄지 않습니다.
- Domain managers can confirm power-mode changes from the instance row or detail. Switching to resident starts an off instance; switching to non-resident does not interrupt use or a nearby booking.
- 휴대전화의 고성능 컴퓨팅 예약표에서 상단 도구 모음을 고정하고 필터와 도움말을 시트로 옮겼습니다. 인스턴스 정보 아래에 6시간 일정표를 표시하며, 예약 폼은 하단 버튼이 고정된 전체 화면으로 열립니다. 데스크톱 화면은 그대로입니다.
- On phones, the high-performance computing schedule has a sticky toolbar, filter and help sheets, and a full-width six-hour timeline below each instance header. The booking form opens full screen with sticky actions. The desktop layout is unchanged.


## [1.58.30] - 2026-12-27 (UTC)

### Fixed

- 예약 일정표의 인스턴스 이름과 IP 주소가 겹쳐 보이지 않던 문제를 고쳤습니다.
- The instance name and IP address no longer overlap in the booking timeline.
- DB 초기화가 예약 종료 보고 열(SQL148)을 적용하지 않아, 1.58.28로 업그레이드하면 예약 화면이 503이 되던 문제를 고쳤습니다.
- The database bootstrap now applies SQL148; upgrading to 1.58.28 left the reservation pages failing with 503.

## [1.58.29] - 2026-12-27 (UTC)

### Changed

- 등록 인스턴스·외부 서버의 고성능 컴퓨팅 예약은 같은 도메인의 어느 프로젝트에서든 본인이 조회·접속 확인·변경·취소·종료·연장할 수 있습니다. 요청한 프로젝트의 `member` 이상 권한만 필요합니다. 예약할 때 VM을 만드는 예약은 그 프로젝트에 그대로 묶입니다. 예약 알림은 현재 도메인만 보여 주며, VM 예약은 현재 프로젝트 것만 보입니다.
- Bookings on registered instances and external servers can be viewed, edited, cancelled, finished and extended by their owner from any project of the domain, with `member` or higher on the requesting project only. Per-booking VM bookings stay bound to their project. Booking notices now cover the current domain only, and VM bookings only for the current project.
- 상주 예약의 접속은 사용자가 도메인의 어느 프로젝트에서든 `member` 이상인 동안 유지하고, 예약 변경은 요청 프로젝트와 예약 프로젝트를 활동 기록에 남깁니다.
- Resident access lasts while the user has `member` or higher on some project of the domain, and booking changes record both the requesting and the booking project in the activity log.

### Added

- 이미지 화면에 `서버 가져오기 (P2V)`를 추가했습니다. 꺼진 물리 서버의 전체 디스크 파일(RAW 권장, qcow2 가능)을 비공개 이미지로 올리고 BIOS/UEFI를 지정한 뒤 기존 VM 생성 화면으로 이어갑니다. 이 이미지는 Afterglow에서 public/community로 바꿀 수 없습니다. 절차와 업로드 한도는 [안내서](docs/p2v-import.md)에 있습니다.
- Added `Import server (P2V)` to the Images page. Upload a whole-disk file of a powered-off physical server (RAW recommended, or qcow2) as a private image, choose BIOS or UEFI, and continue in the existing VM wizard. Afterglow refuses to make these images public or community.

### Fixed

- AI 채팅에서 `generate_image`로 이미지를 만드는 동안(승인 뒤 이어서 실행할 때 포함) 대화에 진행 표시가 없던 문제를 고쳤습니다. 시작 대기와 생성 중을 표시하고, 실패하거나 취소되면 움직이는 표시 대신 결과 문구를 남깁니다. 진행률은 제공되지 않으므로 표시하지 않습니다.
- AI chat now shows that `generate_image` is waiting or working, also after an approval. A failure or cancellation leaves a plain message. No percentage is shown, because none is reported.


## [1.58.28] - 2026-12-27 (UTC)

### Added

- 상주 캘린더의 시간 축을 Ctrl+휠·트랙패드 핀치·버튼·키로 확대·축소하고 배율을 사용자별로 기억합니다. Alt+휠로 좌우 이동합니다.
- The resident calendar time axis zooms with Ctrl+wheel, trackpad pinch, buttons and keys, remembers the level per user, and scrolls sideways with Alt+wheel.
- 인스턴스를 vCPU → 메모리 → 전체 VRAM → 단일 최대 VRAM → GPU 수 순으로 정렬하고(기준별 선택 가능), 이름·IP·상태·사용률과 사양을 차례로 보여 줍니다. 외부 서버 사양은 사용량 수집으로 채워집니다.
- Instances are ordered by vCPU, memory, total VRAM, largest single VRAM and GPU count (each selectable), with name, IP, status, usage and sizes. External server sizes are filled in by usage collection.
- 예약 창은 고른 시간에 비어 있는 인스턴스·GPU만 보여 주며, CPU·RAM 줄에는 실제 수집값 그래프를 그립니다.
- The booking form offers only instances and GPUs free in the chosen window, and CPU/RAM rows graph collected samples.
- 등록된 인스턴스와 외부 서버의 상세 화면에 게스트가 보고한 CPU 모델과 코어 수를 표시합니다.
- Registered instance and external server details show guest-reported CPU model and core count.

- 고성능 컴퓨팅 예약 페이지에서 접속 가능한 본인 예약의 SSH 안내를 바로 열거나 나중에 다시 열 수 있습니다.
- Open SSH details for your ready high-performance bookings on entry, or dismiss the notice and reopen them later.
- Ubuntu ARM64 외부 서버에 아키텍처·CPU 표시와 x86 호환성 안내를 추가했습니다. NVIDIA GB10은 CPU/GPU 통합 메모리를 한 번만 표시하고, 미지원 VRAM·전력 한도·팬 등은 0으로 표기하지 않습니다. 타임라인은 확인된 전용 VRAM 용량 순으로 정렬할 수 있습니다.
- External Ubuntu ARM64 servers show architecture, CPU and an x86 compatibility warning. NVIDIA GB10 shows one shared CPU/GPU memory pool; unavailable VRAM, power limits and fan metrics do not become zero. The timeline can sort by known dedicated VRAM.
- 고성능 컴퓨팅 예약의 사용자당 한도를 고정 6건에서 기본 4건(진행 중 + 예정)으로 바꾸고, 도메인 기본값과 사용자별 값을 도메인 매니저가 조정할 수 있습니다. 기존 예약은 취소하지 않습니다. 캘린더와 예약 폼에서 사용량과 다음 종료를 확인할 수 있습니다(SQL 147).
- High-performance computing reservations now limit how many running and upcoming bookings each user may hold across the domain: 4 by default (replacing the fixed limit of 6), adjustable by domain managers per domain and per user. Usage is shown in the booking form and calendar; existing bookings are never cancelled (SQL 147).
- 고성능 컴퓨팅 예약에 사용자별 건수 한도를 추가했습니다. 진행 중·예정 예약을 도메인 전체에서 세며 기본 4건(기존 고정 상한 6건 대체)이고, 도메인 매니저가 도메인 기본값과 사용자별 값을 정합니다. 예약 화면과 달력에 사용량을 표시하며 기존 예약은 취소하지 않습니다(SQL 147).

- 외부 서버나 상주 인스턴스에 같은 이름의 계정이 이미 있으면 거부하지 않고 `이름_<8자리>` 계정을 만들어 씁니다. 기존 계정은 건드리지 않으며, 같은 사용자는 계속 같은 계정을 씁니다. 상주 예약의 계정과 SSH 명령은 접속이 열린 뒤 표시합니다.
- When an account of the wanted name already exists on an external server or resident instance, a `name_<8 hex>` account is used instead of refusing. The existing account is untouched and a user keeps the same account. Resident bookings show the account and SSH command once access is open.
- 상주 예약 종료 결과를 확인해 기록합니다(SQL 148). 정리가 미해결이면 겹치는 GPU의 배정을 보류합니다. 매니저는 종료 보고서를, 예약자는 자신의 세션 종료 상태를 볼 수 있습니다.
- Resident booking shutdown is verified and recorded (SQL 148). Overlapping GPU allocations remain blocked while cleanup is unresolved. Domain managers can view the report; renters see their own session status.

- 고성능 컴퓨팅 예약 인스턴스에 누락된 `curl`, `wget`, CA 인증서와 검증된 `uv`/`uvx`를 백그라운드에서 설치하고 상세 화면에 결과를 표시합니다. 기존 uv와 사용자별 환경은 유지됩니다.
- High-performance reservation guests get missing `curl`, `wget`, CA certificates and verified `uv`/`uvx` in the background, with advisory status in instance details. Existing uv and per-user environments are preserved.
- MCP 도구 카탈로그 2에서 고성능 컴퓨팅 자원·빈 슬롯·내 예약·SSH 접속 정보를 조회하고, 확인 후 예약 생성·연장·취소를 할 수 있습니다. 새 동의 또는 새 개인 키가 필요하며 기존 연결은 카탈로그 1로 유지됩니다(SQL 144).
- MCP tool catalogue 2 adds high-performance computing availability, own bookings and SSH details, and confirmed create, extend and cancel operations. Approve access again or issue a new personal key; old grants remain on catalogue 1 (SQL 144).

- Stampede가 GPU 워커마다 Afterglow에서 quota 예약을 받은 뒤 Nova에 제출합니다. 일반 GPU 생성과 같은 한도를 공유하고, 제출이 불확실한 예약은 만료시키지 않습니다(SQL 143).
- Stampede reserves GPU quota per worker before submitting to Nova. Afterglow direct GPU creation shares the same accounting, and uncertain reservations do not expire (SQL 143).
- 외부 서버를 한 줄 명령(`curl … | sudo bash`)으로 추가합니다. 마법사에서 서버 정보를 입력하고 동의한 뒤 서버에서 한 번 실행하면 준비, 호스트 키 확인, 접속 점검, 등록, 패키지 정보 확인이 이어지고 마법사에 단계가 표시됩니다. 스크립트는 없는 패키지만 설치하며 재부팅하거나 설치된 패키지, 커널, GPU 드라이버, SSH 설정을 바꾸지 않습니다. 명령은 30분 동안 서버 하나에만 쓸 수 있습니다. 기존 인스턴스를 연결할 때도 같은 방식으로 관리 계정을 준비합니다. `public_api_base`가 HTTPS가 아니면 지금처럼 전체 명령을 표시합니다. 데이터베이스 스키마는 바뀌지 않습니다. Kolla 배포는 코드가 접근 로그에 남지 않도록 HAProxy 설정을 함께 갱신하고, 다른 프록시를 쓰면 `/api/v1/setup/`의 접근 로그를 끄세요. [외부 서버 안내](docs/external-servers.md#한-줄-명령으로-추가)
- External servers are added with one command (`curl … | sudo bash`). After the manager has entered the server and agreed, one run on the server prepares it, compares the host key, checks the connection, registers it and reads its package information, and the wizard shows each stage. The script installs only packages that are missing; it never restarts the server or changes installed packages, the kernel, GPU drivers or SSH settings. A command works for 30 minutes and for one server. Linking an existing instance uses the same way to prepare its management account. Without an HTTPS `public_api_base` the wizard shows the whole commands as before. No schema change. Kolla deployments must update the HAProxy configuration as well, so that codes stay out of access logs; turn off access logs of `/api/v1/setup/` in any other proxy.
- 지원되는 상주 GPU 인스턴스에서 예약 계정에 배정된 NVIDIA 장치만 허용하는 인스턴스별 설정과 예약별 확인 상태를 제공합니다. 기존·신규 인스턴스 모두 기본값은 꺼짐이며, 업그레이드만으로 기존 예약 계정의 작업이나 장치 정책을 바꾸지 않습니다. 도메인 매니저가 활성 예약이 있는 인스턴스의 제한을 켜려면 실행 중인 프로그램 종료와 crontab·at·linger 삭제를 명시적으로 확인해야 합니다. 제한을 꺼도 실행 중인 프로그램은 계속 실행됩니다.
- On supported resident GPU instances, managers can opt in to restricting booking accounts to their assigned NVIDIA devices. The default is off for both existing and new instances. Enabling the limit during a booking requires explicit confirmation before stopping its programs and removing crontab, at jobs and lingering. Disabling the limit leaves programs running; renters see the observed enforcement state.
- 상주형 도메인의 등록 인스턴스에 상주·비상주 전원 방식이 생겼습니다. 비상주 인스턴스는 평소에 꺼 두고 예약 전에 켜며, 예약이 끝나고 아무도 쓰지 않을 때 정상 종료합니다. 꺼져 있어도 GPU는 계속 점유합니다. 기존 인스턴스는 모두 상주로 남습니다.
- Registered instances can be non-resident: switched off when unused, started ahead of a booking and shut down gracefully afterwards. A switched-off instance still holds its GPU. Existing instances stay resident.
- Palimpsest Hub 대시보드에서 같은 프로젝트의 본인이 만든 게시 이미지와 종료된 빌드 작업을 삭제할 수 있습니다. 사용 중인 이미지는 거부 사유를 표시하며 레이어 파일은 Hub에 남아 저장 공간이 줄지 않습니다.
- The Palimpsest Hub dashboard can delete eligible own published images and finished build jobs. In-use images are refused with a reason; layer files remain on the Hub and storage does not shrink.

### Changed

- 상주 캘린더의 예약은 드래그로만 만듭니다(한 번 누르기로는 열리지 않음). 이동 간격 선택과 이전·다음 버튼, 상세 그래프의 '값을 볼 시점' 슬라이더를 없애고 그래프 위를 가리켜 값을 읽습니다.
- Resident calendar bookings are drawn by dragging only. The interval choice, previous/next buttons and the detail graphs’ time slider are removed; point at a graph to read a value.
- 인스턴스 상세 패널에서 닫기 버튼 위쪽 여백을 줄이고 사용량 그래프 축의 날짜 표기를 짧게 표시합니다.
- The instance detail panel removes the extra close-button row and shortens usage graph date labels.

- 도메인 매니저가 등록된 인스턴스와 외부 서버의 표시 이름을 수정할 수 있으며, 화면은 전체 이름을 줄바꿈해 표시합니다.
- Domain managers can edit registered instance and external server display names; views wrap the full name.

- 비상주 예약(비상주 인스턴스와 예약마다 생성하는 방식)은 지금부터 30분 뒤 이후에만 시작할 수 있습니다(`[gpu] on_demand_lead_minutes`). 상주 예약과 연장은 그대로입니다.
- Non-resident bookings must start at least 30 minutes ahead. Resident bookings and extensions are unchanged.
- Drover 클러스터 생성에서 워크로드를 먼저 선택하고, 앱 목록 상태·최소 사양·스키마 입력을 표시합니다.
- Drover 관리자 프리셋에서 에이전트 플레이버를 목록으로 선택하고, 클러스터 상세 개요에서 앱 설치 단계와 준비 완료 후 접속 방법을 먼저 표시합니다.

### Fixed

- 튜토리얼을 끝내면 로그인 화면으로 빠지지 않고 시작한 페이지로 돌아갑니다. 로그인 세션은 기존 검증 절차로 복원합니다.
- 큰 창에서도 로그인 화면의 두 패널과 상단 메뉴가 화면을 끝까지 채웁니다.

### Security

- 이미지 처리 라이브러리 Pillow를 12.3.0에서 13.0.0으로, 인증서 묶음 certifi를 2026.10.19로 올려 공개된 보안 권고를 반영했습니다. Pillow의 GHSA-rr9w-vmjp-9cg9는 아직 수정 버전이 없으며, Afterglow는 해당 기능(`ImageMath`)을 쓰지 않습니다.
- Pillow is updated from 12.3.0 to 13.0.0 and the certifi certificate bundle to 2026.10.19 for their published security advisories. GHSA-rr9w-vmjp-9cg9 has no fixed Pillow release yet; Afterglow does not use the affected `ImageMath` feature.

## [1.58.27] - 2026-12-26 (UTC)

### Added

- 시작 한 시간 전부터 종료까지 프로필 옆 배지와 대시보드에 내 고성능 컴퓨팅 예약을 표시합니다. 프로젝트·도메인을 바꾸지 않고 예약 시간, 사양, 준비된 SSH 접속 명령을 확인하고 예약별로 알림을 닫을 수 있습니다.
- Booking notices show your own high-performance computing bookings across projects and domains, starting one hour before each booking. The dashboard shows times, machine specs, and a copyable SSH command when access is ready.

### Changed

- 상주형 고성능 컴퓨팅 예약 캘린더에 최소 44px의 1시간 칸, 고정 날짜·인스턴스 열, 좌우 탐색과 터치 예약을 제공합니다. 일·주 단위 선택은 이전·다음 이동 간격만 바꿉니다.
- 예약 화면이 콘솔 가로 폭을 사용하며 사양 검색, 내 예약 체크 표시, CPU·RAM 사용률 및 간결한 GPU 레인을 제공합니다.
- 상주형 예약과 인스턴스 상세에서 VRAM·전력·온도 등 시간대별 지표를 실제 수집값으로 표시합니다. 미수집값을 0으로 표시하지 않습니다.

## [1.58.26] - 2026-12-26 (UTC)

### Added

- 오른쪽 아래 진행 카드가 GPU 예약뿐 아니라 인스턴스, 볼륨, 네트워크, 서브넷, 라우터, 로드 밸런서, 데이터베이스, 클러스터, 파일·객체 스토리지, VPN, Palimpsest 등 모든 리소스의 생성·변경·삭제에 나옵니다. 완료는 공급자가 확인했을 때만 표시하고, 실패는 이유와 함께 닫을 때까지 남으며, 읽지 못한 상태는 그렇다고 알립니다. 새로고침해도 이어지고 다른 계정이나 프로젝트에서는 보이지 않습니다. 범위는 [작업 카드 표](docs/operation-cards.md)에 있습니다.
- The progress card at the bottom right now covers every resource type, not only GPU bookings. It says "done" only when the provider does, keeps failures with their reason until dismissed, and says so when a state cannot be read.
- GPU가 없어도 vCPU 12개 이상이면서 메모리가 32 GiB를 초과하는 시스템(정확히 32 GiB는 일반 인스턴스)을 예약할 수 있습니다. 비상주형 예약과 상주 인스턴스 모두 지원하며, 관리자는 기준과 예약 필수 여부를 리소스 정책에서 바꿀 수 있습니다.
- Systems without a GPU that have at least 12 vCPU and more than 32 GiB of memory can be booked, on demand or as resident instances. Administrators can change both limits and whether a reservation is required.

### Changed

- GPU, k3s, 업로드 카드를 하나의 카드 영역으로 합쳤습니다. 여러 작업이 겹치면 최근 카드만 펼치고 나머지는 접거나 요약하며, 대화상자, 여러 항목 선택 막대, 채팅 입력창의 버튼을 가리지 않습니다. 카드가 보이면 같은 내용의 성공 메시지는 따로 띄우지 않습니다.
- 인스턴스를 만드는 중에 마법사를 닫아도 브라우저가 생성 연결을 끊지 않고 카드가 결과까지 이어서 알려 줍니다.
- GPU, k3s and upload cards share one dock. Closing the creation wizard no longer ends the connection on which the instance is created; a card follows it to the end.
- "GPU 예약"의 이름을 "고성능 컴퓨팅 예약"으로 바꿨습니다(9개 언어). 화면 주소와 API는 그대로입니다.
- "GPU reservations" are now "High-performance computing reservations" in all nine languages. Page addresses and the API are unchanged.
- 고성능 크기는 일반 생성과 크기 늘리기(관리자·MCP·Heat 포함)에서 `409 high_performance_reservation_required`로 거부하고 예약을 안내합니다. 기존 인스턴스와 k3s·데이터베이스·빌드처럼 서비스가 만드는 서버는 막지 않습니다. 계속 실행할 서버는 도메인 매니저가 상주 인스턴스로 만듭니다. 시스템 관리자만 사유를 남기고 예외를 둘 수 있습니다.
- Ordinary creation and resizing up to such a size are refused and lead to the reservation. Existing instances and servers made by services are not blocked. Permanent servers of that size are made by a domain manager as resident instances. Only a system administrator may make an exception, with a recorded reason.

### Fixed

- 볼륨 스냅샷·백업, 파일 스토리지 스냅샷, 로드 밸런서, 컨테이너 클러스터, 시크릿 발급의 단건 조회가 공급자 장애를 404(없음)로 답하던 문제를 고쳤습니다. 이제 503으로 답합니다.
- Single reads of volume snapshots and backups, share snapshots, load balancers, container clusters and secret orders answer 503 instead of 404 when the provider is down.

## [1.58.25] - 2026-12-26 (UTC)

### Added

- 관리자 모델 설정의 모델 등급에서 주 모델과 fallback을 **변경** 버튼으로 바로 다른 모델로 바꿀 수 있습니다. 순서는 유지되고 같은 등급에 있는 모델은 고를 수 없습니다. 저장하지 않은 변경은 표시되고 되돌릴 수 있으며, 목록을 새로 고쳐도 유지되고, 페이지를 나갈 때 확인합니다.
- 모델 카드의 **모든 곳에서 교체**로 등급, 역할 기본 모델, 제목 요약 모델, 메모리 추출 모델에서 쓰는 모델을 한 번에 바꿀 수 있습니다. 바뀌는 내용을 먼저 보여 주고, 도중에 실패하면 단계별 결과를 표시하며 이어서 진행할 수 있습니다. 원하면 기존 모델을 마지막에 비활성화하며 삭제하지는 않습니다. Lumen 0.6.56의 기존 API를 사용합니다.
- 공급자가 지원 중단을 예고했거나 종료한 모델이 등급이나 역할에 남아 있으면 그 자리에 안내와 교체 버튼이 나옵니다.
- Administrators can change the main model and every fallback of a tier in place, with unsaved changes marked, undoable and protected when leaving the page.
- **Replace everywhere** on a model card changes a model in all tiers, role defaults, the title model and the memory model after a preview, reports each step, can continue after a failure, and optionally deactivates the old model. It never deletes it and uses the existing Lumen 0.6.56 API.
- Tier entries and roles that still use a deprecated or retired model say so and offer the change.

### Changed

- 모델 카드의 작업을 같은 모양의 버튼 네 개(수정, 모든 곳에서 교체, 활성화/비활성화, 삭제)로 정리했습니다. 이름, 가격, 종류, 기능, 제목 요약 모델 지정은 **수정** 창에 모았습니다.
- Model cards have four equal buttons: edit, replace everywhere, activate or deactivate, and delete. Name, price, kind, capabilities and the title model are grouped under edit.

### Fixed

- Grafana가 GitLab 같은 공급자로 자동 로그인할 때 모니터링 화면이 "차단된 콘텐츠"로 나오던 문제를 고쳤습니다. `[monitoring].grafana_sign_in_url`에 공급자 주소를 넣으면 그 주소로의 이동을 허용합니다.
- The monitoring pages no longer show blocked content while Grafana signs in through a provider such as GitLab. `[monitoring].grafana_sign_in_url` names the provider whose redirects the frame may follow.

## [1.58.24] - 2026-12-26 (UTC)

### Changed

- 관리자 모니터링의 Grafana 화면 아래에 새 창으로 여는 링크와 로그인 안내를 넣었습니다. Grafana의 GitLab 자동 로그인(`auto_login`)을 켜면 같은 GitLab 로그인을 그대로 사용합니다.
- The Grafana frames of the monitoring pages have a link to a new window and a note on signing in. With `auto_login` of Grafana's GitLab sign-in they use the same GitLab session.

### Fixed

- 외부 접근을 제한한 환경에서 서비스 상태의 네트워크와 오케스트레이터(Heat) 목록이 비어 보이던 문제를 고쳤습니다. 공개 주소 대신 백엔드가 쓰는 내부 주소로 조회하고, 조회에 실패하면 "없음"이 아니라 조회 실패로 표시합니다.
- The service status shows network agents and Heat services again when the public API addresses are restricted. It uses the interface of the backend, and a lookup that failed is shown as failed instead of as an empty list.

## [1.58.23] - 2026-12-26 (UTC)

### Fixed

- 옆에서 열리는 상세·생성 패널에 스크롤바가 두세 개 겹치고, 패널이 창 아래에서 20px 위에 끝나 뒤 페이지가 보이고, 스크롤하면 닫기 버튼이 내용과 "새로 시작"을 가리던 문제를 고쳤습니다. 이제 제목 줄은 고정되고 내용 한 곳만 스크롤되며, 열려 있는 동안 뒤 페이지는 움직이지 않습니다. 콘솔 페이지에 스크롤바가 하나 더 생기던 문제도 고쳤습니다.
- 외부 서버를 추가할 때 진행 화면과 카드가 "기존 인스턴스 연결"이라고 표시하던 문제를 고쳤습니다. 완료되면 "닫고 계속하기" 대신 상세와 닫기를 보여 줍니다.
- 상주 인스턴스 만들기의 확인 단계에서 내용이 길면 "수정" 버튼이 왼쪽 아래로 밀리던 문제를 고쳤습니다.
- Side panels have one scroll area below a fixed title row, reach the bottom of the window and keep the page behind them still. Console pages no longer get a second scrollbar. Adding an external server is reported as such, and the finished state offers actions that fit. "Edit" stays at the right of every review row.

### Changed

- 외부 서버 추가 화면을 번호가 있는 다섯 부분으로 나누었습니다. 준비 명령은 바로 복사하고 필요할 때 펼쳐 보며, 호스트 키의 종류와 비교 방법을 함께 안내합니다. 새 서버는 ED25519 호스트 키로 확인하고, 이미 등록한 서버는 확인했던 키를 그대로 사용합니다.
- 상주 인스턴스의 진행 단계를 한 번만 표시하고, 관리 목록의 줄 간격과 부팅 디스크 보호 목록의 열을 맞췄습니다.
- The external server form has five numbered sections, names the type of the host key, and asks new servers for their ED25519 key. Registered servers keep the key they were confirmed with. The progress of a resident instance shows its steps once.

- S3 액세스 키 삭제 창과 사용자 가이드에서, 삭제한 키가 S3 서버에 반영되기까지 몇 분(보통 5분 안팎) 동안 쓰일 수 있다고 안내합니다.
- The dialog that deletes an S3 access key and the user guide say that the deleted key may still work for a few minutes, usually about five.

## [1.58.22] - 2026-12-26 (UTC)

### Changed

- 외부 서버는 도메인 매니저가 서버마다 허용하지 않으면 재부팅하지 않습니다. 이미 등록한 서버에도 적용됩니다. 금지된 동안에는 커널과 GPU 드라이버 업데이트도 거부하고, 다른 패키지 업데이트는 그대로 사용할 수 있습니다. 설정은 추가 마법사와 인스턴스 상세에 있으며, 허용하려면 서버 이름을 입력해야 합니다. 접수한 뒤 금지하면 대기 중인 재부팅을 보내지 않습니다. 데이터베이스 스키마는 바뀌지 않습니다. 1.58.20이나 1.58.21로 되돌리면 이 보호가 사라집니다.
- External servers are never rebooted unless a domain manager allowed it for that server, also when they were registered before. Kernel and GPU driver updates are refused meanwhile; other package updates still work. Allowing restarts needs the name of the server. A queued restart is not sent after the setting was turned off. No schema change. Releases 1.58.20 and 1.58.21 do not know this protection.

## [1.58.21] - 2026-12-26 (UTC)

### Fixed

- 일반 사용자가 계정 화면에서 S3 액세스 키를 발급하거나 볼 때 403으로 거부되던 문제를 고쳤습니다. 관리자 전용으로 유지해야 하는 Keystone 일반 자격 증명 경로 대신 본인 EC2 키 경로를 사용합니다. 키 이름과 만든 시각은 Afterglow가 저장하며(SQL 142 `own_access_keys`, 추가만 하는 migration) 비밀 값은 저장하지 않습니다. Keystone 정책은 바꾸지 마세요.
- 브라우저 업로드는 웹에서 발급해 사용자가 삭제할 수 있는 키를 쓰지 않습니다. 이를 확인할 데이터베이스를 읽을 수 없으면 업로드를 503으로 거부합니다.
- People without an administrator role can issue, see and delete their own S3 access keys again. Afterglow now uses Keystone's path for a person's own EC2 keys and keeps the name and time of each key itself (SQL 142, additive, never the secret). No Keystone policy changes. Browser uploads never use such a key, and answer 503 while the records cannot be read.

### Changed

- 관리자의 사용자 자격 증명 목록에 웹에서 발급한 S3 키의 이름이 나옵니다.
- The administrator list of user credentials shows the names of S3 keys that were issued on the web.

## [1.58.20] - 2026-12-26 (UTC)

### Added

- OpenStack이 모르는 물리 서버나 다른 클라우드의 VM을 **외부 서버**로 상주 GPU 예약에 추가할 수 있습니다(SQL 140). 호스트 키 지문을 확인한 뒤 SSH로 예약 계정, GPU 선택, 상태와 사용량, 패키지 업데이트를 관리하며 서버를 끄거나 데이터를 지우지 않습니다. 기본값은 꺼짐이며 시스템 관리자가 `[gpu] resident_external_networks`에 접속할 네트워크를 정해야 합니다. `resident_external_denied_networks`와 컨트롤러·서비스·컴퓨트 노드 주소는 항상 거부합니다. 켜기 전에 [외부 서버 안내](docs/external-servers.md)를 확인하세요.
- Domain managers can add servers that OpenStack does not know, such as bare metal, to resident GPU bookings. The feature is off until a system administrator allows networks, and every connection is checked against that policy and the confirmed SSH host key.

### Fixed

- 상주 인스턴스에 예약자와 이름이 같은 다른 계정이 있으면 인스턴스 전체가 준비되지 않은 상태로 바뀌던 문제를 고쳤습니다. 이제 해당 예약만 이유와 함께 기다립니다.
- A booking whose account name already belongs to somebody else on the guest no longer takes the whole resident instance out of service.

## [1.58.19] - 2026-12-26 (UTC)

### Added

- 공유 볼륨 화면과 사용자 가이드에 준비, 만들기, 연결, 안전하게 쓰기, 해제, 삭제 순서의 사용 방법을 추가했습니다. 예약이 끝나면 연결이 풀리고 다음 예약에서 다시 연결해야 한다는 점도 알립니다.
- The shared volume screen and the user guide explain its use step by step, including that a volume is detached when a booking ends and has to be attached again in the next one.

### Changed

- 공유 볼륨을 함께 쓰는 인스턴스는 같은 프로젝트뿐 아니라 같은 서브넷에 있어야 합니다. 다른 서브넷의 인스턴스는 준비 단계에서 이유와 함께 거부합니다.
- Instances that share a volume must be in the same subnet, not only in the same project. An instance in another subnet is refused with the reason when it is prepared.

### Fixed

- 플로팅 IP를 쓰는 두 번째 인스턴스가 공유 볼륨을 마운트하지 못하던 문제를 고쳤습니다. 모든 인스턴스가 같은 내부 주소 목록을 쓰고, 보안 그룹에 모든 구성원의 규칙이 유지됩니다. 1.58.17에서 볼륨을 마운트해 둔 인스턴스는 연결을 한 번 해제하면 새 목록으로 바뀝니다. 볼륨을 마운트하지 않은 인스턴스는 자동으로 바뀝니다.
- A second instance behind a floating IP can mount a shared volume. All instances now use the same list of internal addresses, and the security group keeps the rules of all members. An instance that mounted a volume with 1.58.17 gets the new list after the volume is detached from it once; instances without a mounted volume are updated automatically.
- 공유 볼륨을 마운트하지 못하면 통신 문제인지 주소 목록 문제인지 알려 주며, 원인을 해결한 뒤 다시 연결할 수 있습니다.
- When a shared volume cannot be mounted, the screen says whether the connection or the address list is the cause, and the instance can be attached again afterwards.
- 공유 볼륨 사용 방법의 잠금 예시가 잠금 파일을 먼저 만들도록 고쳤습니다. 여러 인스턴스가 잠금 파일을 동시에 처음 만들면 한쪽의 쓰기가 실행되지 않을 수 있습니다.
- The locking example for shared volumes creates the lock file first. When several instances created it at the same moment, one of them could fail and not write.

## [1.58.18] - 2026-12-26 (UTC)

### Added

- 사용 중인 GPU 예약을 연장할 수 있습니다. 이어지는 시간에 같은 GPU를 쓰는 다른 예약이 없을 때만 가능하며, 연장할 수 있는 최대 시각과 그 이유를 보여 줍니다. 열려 있는 세션과 실행 중인 프로그램, 볼륨, 접속 VPN은 그대로 유지됩니다. 종료 한 시간 전부터 예약 화면에서 연장을 안내합니다. 인스턴스에 아직 적용되지 않은 연장은 완료로 표시하지 않고 자동으로 다시 시도합니다.
- The owner of a GPU booking in use can extend it while the time after it is free. The latest possible end and the reason for it are shown, open sessions and programs keep running, and an extension that the instance has not applied yet is shown as such and retried.

### Changed

- 상주 GPU 인스턴스의 볼륨 연결·해제·대여와 패키지 작업이 단계 사이에서 기다리는 시간을 줄였습니다. 전체 점검 사이의 30초 동안에도 5초마다 다음 단계를 진행합니다.
- Volume and package work on resident GPU instances waits less between its steps: it goes on every 5 seconds during the 30 seconds between full checks.

## [1.58.17] - 2026-12-25 (UTC)

### Added

- 상주 GPU 인스턴스의 데이터 볼륨이 홈 디렉터리의 `~/data/<볼륨 이름>`에 자동으로 나타납니다. 여러 볼륨을 함께 쓸 수 있고 기존 `/mnt/afterglow` 경로도 그대로 동작합니다.
- 현재 로그인한 프로젝트의 볼륨을 상주 GPU 인스턴스에 연결할 수 있습니다. 인스턴스와 같은 프로젝트의 볼륨은 바로 연결하고, 다른 프로젝트의 볼륨은 예약하는 동안 빌려 옵니다.
- 여러 상주 GPU 인스턴스에서 동시에 읽고 쓰는 공유 볼륨을 추가했습니다(OCFS2, SQL 134). 기본값은 꺼짐이며 `[gpu] resident_shared_volumes_enabled`로 켭니다. 저장소나 인스턴스 사이의 네트워크가 30분 넘게 끊기면 인스턴스가 재시작되어 GPU 작업이 종료되고, 같은 파일에 동시에 쓰면 내용이 사라질 수 있으므로 켜기 전에 [평가 문서](docs/adr/0002-shared-volume-file-system.md)를 확인하세요.

### Fixed

- 패키지 일괄 관리가 기다리는 동안 Ubuntu 자동 업데이트 등 다른 프로그램이 바꾼 패키지를 자신의 변경으로 집계하고, 시작하지 못한 작업을 "일부 완료"로 표시하던 문제를 고쳤습니다.
- A package operation no longer counts packages that another program, such as unattended-upgrades, changed while it waited for the package lock, and an operation that changed nothing is reported as failed instead of partly done.

## [1.58.16] - 2026-12-25 (UTC)

### Added

- GPU 예약 화면에 도메인 매니저용 **인스턴스 관리** 탭과 단계별 상주 인스턴스 생성 마법사를 추가했습니다. VM 생성과 같은 방식으로 프로젝트와 방식, 이미지, GPU와 크기, 네트워크와 접속, 이름과 디스크를 차례로 고릅니다. GPU 할당이 없거나 쿼터가 찼거나 보안 그룹이 관리 SSH를 막으면 만들기 전에 이유를 알려 줍니다.
- 상주 인스턴스 생성과 GPU 예약의 진행 상황을 오른쪽 아래의 작은 카드로 보여 줍니다. 실제 서버 상태로 단계를 표시하고, 다른 화면으로 옮기거나 새로고침해도 유지되며, 접속할 수 있게 되면 SSH 명령을 복사할 수 있습니다.
- GPU 예약과 접속, 상주 인스턴스 생성 튜토리얼을 추가했습니다. 예시 데이터로만 진행되어 실제 자원을 만들지 않습니다.
- A resident GPU instance is now created in a step-by-step wizard like a VM, conditions that would stop it are shown before you create it, and a small card at the bottom right follows creations and bookings with the real server state. Two tutorials with example data show how to book and how to create an instance.

### Changed

- GPU 예약 화면을 **예약**, **접속 VPN**, **인스턴스 관리** 탭으로 나눴습니다. 접속 VPN 탭은 필요한 사용자에게만 보이고, VPN이 필요한 예약에서 바로 열 수 있습니다.
- 상주 인스턴스 목록이 실제 상태를 보여 줍니다. 진행 단계, 문제의 이유와 해결 방법, 관리 SSH 접속 여부, 주소, 지금과 다음 예약, 사용량, 볼륨·VPN 상태와 마지막 점검 시각이 표시되며, 오래되었거나 확인하지 못한 상태는 정상으로 표시하지 않습니다.
- The GPU reservation page is split into tabs, and the resident instance list shows the observed state of every instance. Old or unread states are never shown as healthy.

### Fixed

- 튜토리얼 중에 GPU 종류 같은 선택 메뉴를 마우스로 고를 수 없던 문제를 고쳤습니다.

## [1.58.15] - 2026-12-25 (UTC)

### Added

- 계정 설정의 "API 자격 증명" 화면에서 누구나 자신의 애플리케이션 자격 증명과 S3 액세스 키를 발급하고 삭제할 수 있습니다. 비밀 값은 한 번만 보여 주며 `clouds.yaml`, `openrc.sh`, AWS 프로필 파일로 내려받을 수 있습니다. 로그인한 지 10분이 지났으면 비밀번호와 2단계 인증 코드를 다시 확인합니다.
- 관리자는 자격 증명 화면에서 사용자의 직접 발급을 종류별로 끌 수 있습니다. 내려받는 파일에 넣을 공개 주소는 `[openstack] public_auth_url`과 `public_s3_endpoint`로 지정합니다.

### Changed

- 관리자의 "애플리케이션 자격 증명"과 "사용자 자격 증명" 화면이 도메인이나 사용자를 고르지 않아도 모든 도메인의 자격 증명을 보여 줍니다. 표에서 사용자, 사용자 도메인, 프로젝트, 프로젝트 도메인, 유형, 만료 상태로 좁힐 수 있고 검색·정렬·개수는 전체 목록에 적용됩니다. 읽지 못한 부분이 있으면 어디가 빠졌는지 알려 줍니다.
- 관리자 화면에서 TOTP처럼 시스템이 관리하는 자격 증명은 개수만 보여 주며, 열거나 수정하거나 삭제할 수 없습니다. 삭제는 행의 사용자와 도메인을 서버가 다시 확인한 뒤에만 실행합니다.

### Fixed

- 상주 GPU 인스턴스에 GNU awk(`gawk`)가 설치돼 있으면 패키지 일괄 설치·업데이트가 실패하던 문제를 고쳤습니다. 설치 직전 안전장치가 중단시켜 패키지는 바뀌지 않았습니다.
- `admin`처럼 다른 역할을 포함하는 역할로 애플리케이션 자격 증명을 발급하면, 정상 발급된 자격 증명을 잘못된 결과로 보고 취소하던 문제를 고쳤습니다.

## [1.58.14] - 2026-12-25 (UTC)

### Added

- 관리자가 GPU 모델마다 따로 HDMI 오디오 PCI 요청을 제거하거나 되돌릴 수 있습니다(**플레이버 → 호스트 인벤토리와 GPU 승인 → GPU 오디오 기능**). 바뀔 내용을 먼저 보여 주고, 관리형 플레이버의 이름·ID·접근 권한·쿼터는 그대로 둡니다. Afterglow가 관리하지 않는 플레이버는 선택한 것만 바꿉니다. 중단되면 다시 실행해 남은 것만 이어서 바꿉니다. 실행 중인 인스턴스는 바뀌지 않습니다. DB migration은 없습니다. 모든 컨트롤러를 이 버전으로 올린 뒤 실행하고, 이전 버전으로 내리기 전에는 되돌리세요. 절차는 [배포 문서](docs/deployment.md#gpu-오디오-요청-제거)에 있습니다.

### Fixed

- 오디오 요청이 있는 GPU 프로필이 하나라도 남아 있으면 다른 프로필도 저장할 수 없던 문제를 고쳤습니다. 새 오디오 요청은 계속 거부합니다.
- 오디오를 함께 요청해 만든 상주 GPU 인스턴스도 오디오 요청이 없는 사양으로 CPU와 메모리를 바꾸고, 실패하면 되돌릴 수 있습니다. 같은 크기의 플레이버가 여러 개면 오디오를 제거한 모델에서는 오디오 요청이 없는 것을 먼저 씁니다.
- 같은 카드의 오디오나 GPU를 다른 서버가 쓰고 있으면 그 카드를 여유 용량으로 세지 않습니다. 이런 카드로는 서버를 시작할 수 없습니다.

## [1.58.13] - 2026-12-25 (UTC)

### Added

- 도메인 매니저가 여러 상주 GPU 인스턴스의 apt 패키지를 한 번에 업데이트하거나 설치할 수 있습니다(SQL 131). 먼저 업데이트를 확인하고, 영향을 받는 예약과 제거되는 패키지에 동의해야 실행됩니다. 도메인마다 최대 4대가 동시에 작업하며, 연결이 끊기거나 Afterglow가 다시 시작되어도 인스턴스 안의 작업은 계속됩니다. 자동으로 다시 시작하지 않고, 필요하면 따로 요청합니다. Ubuntu와 Debian을 지원합니다. 중단된 작업의 복구 방법과 한계는 [상주 인스턴스 패키지 관리](docs/resident-packages.md)를 참고하세요.
- 상주 인스턴스 패키지 작업은 커널과 NVIDIA·CUDA 패키지를 현재 버전으로 유지합니다. 매니저가 **커널과 GPU 패키지도 변경**을 켠 경우에만 바꿉니다.
- 예약한 상주 인스턴스의 패키지를 업데이트하거나 인스턴스를 다시 시작하는 동안 예약자에게 예약 화면과 이메일(설정한 경우)로 알립니다.
- 상주 GPU 인스턴스의 부팅 디스크 스냅샷과 백업을 주기적으로 만들 수 있습니다. 새 인스턴스에는 매일 스냅샷 3개, 매주 전체 백업 2개 보관을 제안하며, 실행 중인 디스크 복사에 동의해야 켜집니다. 상세 화면에서 다음 실행, 마지막 결과, 복구 지점을 보고 변경·일시 중지·끄기를 할 수 있고, 여러 인스턴스를 한 번에 설정할 수 있습니다. 기존 인스턴스는 직접 켤 때까지 꺼져 있습니다.
- 켜기 전에 프로젝트 할당량이 충분한지 확인하고, 나중에 할당량 때문에 실패하면 이유를 표시합니다. 실행은 07:00~23:00(한국 시각)에만 시작하며, 여러 인스턴스의 백업은 하나씩 차례로 실행합니다. 보관 개수 기본값과 시간대는 `[gpu]` 설정에서 바꿀 수 있습니다.
- 상주 인스턴스를 제거할 때 **부팅 디스크도 삭제**를 선택할 수 있습니다. 함께 삭제할 스냅샷을 보여 주고 인스턴스 이름을 입력해야 하며, 백업은 남깁니다. 디스크가 실제로 삭제될 때까지 목록에 진행 상황이나 실패 이유를 표시합니다.

### Changed

- 상주 인스턴스를 제거하면 부팅 디스크를 남기고, 남은 디스크의 이름과 프로젝트를 알려 줍니다. 제거된 인스턴스의 디스크는 이름에 인스턴스 이름과 제거 날짜가 들어갑니다. 자동 스냅샷과 백업은 멈추지만 기존 복구 지점은 유지합니다.
- 부팅 디스크를 복사하는 중에는 상주 인스턴스의 CPU·메모리 변경을 시작하지 않습니다.

## [1.58.12] - 2026-12-25 (UTC)

### Added

- 관리자 하이퍼바이저 화면의 할당 표와 실측 표를 호스트당 한 행인 표 하나로 합쳤습니다. 할당(vCPU·RAM·GPU)과 실측(CPU·메모리·파일시스템)을 이름으로 구분하고, 컨트롤·스토리지 노드도 함께 표시하며 역할로 거를 수 있습니다. 네트워크, 추이와 최소·최대, 점검 시각은 행을 펼치면 나옵니다. 새로고침 버튼과 마지막 수집 시각은 하나입니다.
- 불러오는 동안 표의 자리를 미리 잡아 화면이 밀리지 않습니다. 먼저 온 정보부터 표시하고, 실패하거나 오래된 출처는 출처별로 알리며 0이나 정상으로 표시하지 않습니다. 한쪽 출처에만 있는 호스트는 이유와 함께 남습니다.
- 관리자 API `GET /api/v1/admin/hypervisors`에 `service_host`·`host_ip`·`collected_at`을, `GET /api/v1/admin/gpu-hosts`에 `collected_at`·`unread_hosts`를 추가했습니다. 기존 필드는 그대로입니다.
- 상주 GPU 인스턴스의 예약이 끝나면 실행 중이던 프로그램이 모두 종료됩니다. SSH 세션, 백그라운드 작업, 사용자 systemd 서비스와 cron·at 작업이 포함되며 홈과 볼륨의 파일은 유지됩니다. 이전에는 새 로그인만 막았습니다.
- 상주 GPU 인스턴스의 예약 계정에는 예약할 때 고른 SSH 키만 작동합니다. 사용자가 인스턴스에 직접 추가한 키는 예약 중에도, 끝난 뒤에도 쓸 수 없습니다. 기존 인스턴스에는 자동으로 적용되며 진행 중인 예약은 끊기지 않습니다. 지난 예약의 계정은 접속이 막히고 남은 프로그램이 종료됩니다. `/etc/ssh/sshd_config`가 `sshd_config.d`를 포함하지 않는 연결형 인스턴스는 `gpu_resident_ssh_config_unsupported`로 표시되고 새 예약의 접속을 열지 않습니다.
- 관리자 사용자 목록에서 시스템·도메인·프로젝트 역할과 생성 경로(이메일 가입, 초대, 관리자 생성, OIDC, 외부 인증 연동, 서비스 계정, Keystone 직접 생성)를 확인하고 필터링할 수 있습니다. 그룹이나 상속으로 받은 역할을 구분해 표시하며, 조회하지 못한 역할은 "역할 없음"이 아니라 "확인하지 못함"으로 표시합니다.
- 새 계정이 처음 확인된 시점을 기록해 Afterglow 밖에서 만든 사용자의 생성 시기도 표시합니다(SQL 135).
- 관리자 사용자·프로젝트 페이지가 도메인을 먼저 고르지 않아도 모든 도메인의 목록을 최신 생성순으로 보여 줍니다. 도메인은 표의 필터로 고르며 검색·필터·정렬·개수는 전체 목록에 적용됩니다. 도메인이 들어 있는 기존 링크는 해당 도메인으로 필터링된 상태로 열립니다.
- 사용자와 프로젝트를 만들 때 생성 창에서 대상 도메인을 선택합니다.
- 사용자 목록이 첫 활동일을 근거 표시 없이 생성일 대신 사용하던 문제를 고쳤습니다. 이제 추정한 날짜에는 추정이라고 표시합니다.
- The administrator users and projects pages list every domain, newest first, without choosing a domain first. The domain is a table filter, and search, filters, order and counts cover the whole list.
- Users can be filtered by system, domain and project role and by creation path. Roles from groups and inheritance are marked, and roles that could not be read are shown as "could not be checked". Estimated creation dates are marked (SQL 135).

## [1.58.11] - 2026-12-25 (UTC)

### Changed

- 사설 IP 전용 GPU 인스턴스를 예약하면 VPN 게이트웨이가 켜진 뒤 네트워크 연결까지 자동으로 이어집니다. 전에는 예약자가 화면에서 **이어서 준비**를 눌러야 했습니다.
- 현재 배분보다 낮은 도메인 상한은 확인한 뒤에만 저장됩니다. 이때 기존 프로젝트 한도와 자원은 줄어들지 않고 늘리는 것만 막힙니다. 줄이는 변경은 도메인이 이미 상한을 넘었거나 다른 프로젝트가 무제한이어도 항상 가능합니다.
- 유한한 도메인 상한 아래에서는 프로젝트를 무제한(-1)으로 둘 수 없고 이유를 따로 알립니다. 새 프로젝트의 서비스 기본 한도가 상한에 맞지 않아 생성이 거부되면 원인 항목을 표시합니다.
- 서비스가 명확히 거부한(HTTP 4xx) 할당량 변경은 도메인의 다른 할당량 작업을 더 이상 막지 않습니다. DB migration은 없으며 상한이 없는 도메인과 기존 한도는 그대로입니다.
- 상주 GPU 인스턴스의 CPU·메모리 변경에서 사양 목록 대신 vCPU와 메모리를 따로 고릅니다. 현재 값에서 시작하고 현재 값과 변경할 값을 나란히 보여 주며, 할당량과 호스트 여유로 가능한 값만 고를 수 있습니다. 선택할 수 없는 값에는 이유를 표시합니다. 없는 조합은 자동으로 준비하고 기다립니다. API는 `vcpus`와 `ram_mb`를 받으며 기존 `flavor_id` 요청도 그대로 동작합니다.
- 이름이나 문구를 입력해 확인하는 모든 창에서 입력할 문구를 코드 상자로 보여 주고 **복사** 버튼을 제공합니다. 붙여 넣을 때 딸려 온 앞뒤 공백은 자동으로 뺍니다.
- 상주 GPU 인스턴스는 기본으로 만료되지 않으며, 만료를 표시하던 화면에 "만료 없음"으로 나옵니다. 이전 버전이 자동으로 넣은 한 달 만료일은 업데이트 후 Afterglow가 인스턴스마다 한 번 제거합니다. 관리자가 직접 정한 만료일, 연결한 기존 인스턴스, 일반 인스턴스의 일정은 바뀌지 않습니다.

### Changed (English)

- Changing the CPU and memory of a resident GPU instance now has separate vCPU and memory choices instead of a list of sizes. They start at the current values, current and new values are shown side by side, and only values that the quota and the hosts can provide are offered; other values explain why they are not possible. A new combination is prepared automatically. The API accepts `vcpus` and `ram_mb`; existing `flavor_id` requests keep working.
- Every dialog that asks you to type a name or phrase now shows it in a code box with a **Copy** button. Whitespace that a paste adds around the text is dropped.

### Added

- 볼륨 백업 개수 한도를 볼륨·스냅샷·용량과 함께 편집하고 사용량을 볼 수 있습니다. 관리자, 도메인 관리자, 새 프로젝트 기본값, 개인 프로젝트 정책에 모두 적용됩니다. 백업 용량은 볼륨 용량의 3배로 자동 계산되어 읽기 전용으로 표시합니다. 프로젝트별로 볼륨 하나의 최대 크기도 정할 수 있습니다.
- 관리자 할당량 화면이 도메인부터 시작합니다. 도메인 상한, 프로젝트 배분 합계, 실제 사용량, 초과분을 함께 보여 줍니다. 프로젝트 하나를 직접 고치는 일은 "예외 편집 열기"를 눌러야 하며, 이전 한도와 새 한도를 활동 로그에 남깁니다.
- 도메인 관리자는 프로젝트 한도를 고칠 때 도메인 상한 안에서 더 줄 수 있는 양을 봅니다. 일부 서비스가 거부한 변경은 서비스별로 표시되고, 끝나지 않은 서비스만 다시 시도할 수 있습니다.
- 상주 GPU 인스턴스를 예약할 때 GitHub 사용자 이름으로 SSH 키를 등록할 수 있습니다. `ssh-import-id gh:<사용자>`처럼 그 계정의 지원되는 공개 키가 모두 예약 시간 동안 접속할 수 있고, 예약하기 전에 키의 형식·지문·설명을 확인할 수 있습니다. 키는 예약할 때와 시작할 때 GitHub에서 읽으며, 시작할 때 GitHub에 연결할 수 없으면 예약할 때 확인한 키를 사용하고 그 사실을 표시합니다. **내 SSH 키**에 GitHub 계정을 저장해 둘 수 있습니다. DB migration은 없습니다.

## [1.58.10] - 2026-12-25 (UTC)

### Fixed

- 상주 GPU 인스턴스에서 데이터 볼륨 추가·확장과 빌려온 볼륨 마운트가 실패하던 문제를 고쳤습니다. 게스트 스크립트를 `systemd-run` 인자로 넘기면 systemd가 `${...}`를 빈 값으로 바꿉니다. 이제 root 전용 파일로 저장해 실행합니다. 이 문제로 돌려보내지 못한 볼륨은 업그레이드하면 자동으로 이어서 반환합니다.

## [1.58.9] - 2026-12-25 (UTC)

### Added

- 사설 IP만 쓰는 상주 GPU 인스턴스가 준비되지 않던 문제를 고쳤습니다. 컨트롤러에서 테넌트 네트워크로 가는 경로가 없어도 됩니다. Afterglow가 관리 SSH에만 쓰는 floating IP와 보안 그룹을 따로 두고, 예약자는 Waygate 게이트웨이로만 접속합니다. 화면과 API에는 사설 IP만 표시합니다. 1.58.8에서 멈춘 인스턴스는 자동으로 이어서 준비하거나 그대로 제거할 수 있습니다.
- SSH 포트가 닫힌 일반 상주 인스턴스가 계속 "시작 중"으로만 보이던 문제를 고쳤습니다. 이유를 오류로 표시하고, 매니저가 포트를 열면 이어서 준비합니다.
- 사설 IP 전용 인스턴스를 등록하려면 `[reservation_vpn]`의 `management_network_id`와 `management_source_cidrs`가 필요합니다. 없으면 등록을 거부합니다. DB migration은 없습니다. 설정 방법은 [예약 VPN](docs/reservation-vpn.md#관리-경로-설정)을 참고하세요.
- 사설 IP 전용 인스턴스는 VPN 밖에 SSH나 추가 포트를 여는 보안 그룹을 받지 않습니다.

### Changed

- 사용자가 만든 프로젝트와 개인 프로젝트의 볼륨을 상주 GPU 인스턴스에서 빌릴 수 없던 문제(`source_unavailable`)를 고쳤습니다. 이제 요청자의 위임(Keystone trust)으로 볼륨을 옮기고, 요청자가 원래 프로젝트의 권한이나 계정을 잃어도 원래 프로젝트로 돌려보냅니다(SQL 132). 돌려보낼 수 없는 볼륨은 옮기기 전에 이유를 알리고 거부합니다.

## [1.58.8] - 2026-12-25 (UTC)

### Added

- 도메인 매니저가 상주 GPU 인스턴스의 vCPU와 메모리를 변경할 수 있습니다(SQL 128). GPU 종류·개수, 부팅 디스크, 데이터 볼륨, IP 주소, 계정과 키는 유지되며 실행 중인 작업은 종료됩니다. 영향을 받는 예약은 시작 전에 확인하고 예약자에게 알립니다. 새 사양으로 시작하지 못하면 기존 사양으로 되돌립니다.
- 사설 IP만 있는 상주 GPU 인스턴스를 예약하면 Waygate VPN으로 접속할 수 있습니다(SQL 129). 예약 시간에 본인이 예약하고 선택한 인스턴스만 게이트웨이에서 열리고, 예약이 끝나면 닫힙니다. WireGuard 설정 파일은 본인만 한 번 받을 수 있습니다. 목적지 제한을 지원하는 Waygate가 필요하며, 없으면 이 기능은 표시되지 않습니다.
- 채팅 설정의 사용량에 "속도와 한도" 탭을 추가했습니다. 분·시간·일 단위 요청과 토큰, 최고 RPM·TPM, 성공과 거부를 구분한 추이, 모델별 호출, 크레딧 한도와 초기화 시각, 모델 제공자의 조직 공유 한도를 볼 수 있습니다. 이 정보를 제공하지 않는 이전 Lumen에서는 탭이 나타나지 않습니다.
- API 키 목록에 키별 한도 상태를 표시하고, `GET /v1/limits`로 한도를 확인하는 방법과 429 응답 처리 방법을 안내합니다.
- 채팅 요청이 거부되면 원인이 된 한도와 초기화 시각을 알려 주거나 모델 제공자의 제한임을 밝히고, "속도와 한도" 화면으로 연결합니다.

## [1.58.7] - 2026-12-25 (UTC)

### Added

- 상주 GPU 인스턴스를 예약한 동안 내 다른 프로젝트의 볼륨을 빌려 쓸 수 있습니다. 포맷하지 않고 마운트하며, 사용을 마치거나 예약이 끝나면 원래 프로젝트로 돌려보냅니다. 파일이 사용 중이면 강제로 해제하지 않고 다시 시도하며 알려 줍니다.
- Drover가 제공하는 Argo CD, Ray, Slurm, Kubeflow Trainer 템플릿의 설명, 최소 사양, 입력 도움말, 설치 후 접속 방법을 9개 언어로 표시합니다. 기본 제거는 영구 볼륨이나 직접 만든 사용자 지정 리소스가 있으면 삭제 없이 중단되며, 템플릿 이름을 입력해 확인하면 데이터까지 제거할 수 있습니다. Slurm은 상태 볼륨 때문에 항상 이 확인이 필요합니다.

### Fixed

- 2단계 인증 등록 확인이 거의 동시에 두 번 처리되면 활성화된 인증 정보가 지워져 로그인할 수 없게 되던 문제를 고쳤습니다.

## [1.58.6] - 2026-12-25 (UTC)

### Added

- 상주 GPU 인스턴스에 예약자별 데이터 볼륨을 추가·확장·삭제할 수 있습니다. 데이터는 예약 종료 후에도 남으며, 볼륨이 남아 있으면 상주 인스턴스를 제거할 수 없습니다.
- Drover 0.4.21의 k3s 애플리케이션 템플릿을 생성 시 선택하거나 기존 클러스터에서 설치, 상태 확인, 다시 시도, 제거할 수 있습니다. 첫 템플릿은 GitHub Actions 러너이며 개인 키 등 쓰기 전용 입력은 브라우저 초안이나 활동 기록에 보존하지 않습니다.

### Fixed

- 상태 점검 실패로 `ERROR`가 된 k3s 클러스터에도 재인가 안내와 버튼이 나옵니다(Drover 0.4.22 이상).

### Changed

- GPU 예약 일정과 관리 목록에서 상주 인스턴스 이름을 누르면 일정 상태를 유지한 채 오른쪽 상세 패널이 열립니다. 패널에서 전체 페이지로 이동할 수 있습니다.
- GPU 예약 일정을 새로고침해도 가로 스크롤 위치가 현재 시각으로 돌아가지 않습니다.

### Changed (English)

- Resident instance names in the GPU schedule and management list now open a right-hand detail panel without resetting the schedule. A standalone detail page is still available.
- Refreshing the GPU schedule no longer moves its horizontal scroll back to the current time.

## [1.58.5] - 2026-12-24 (UTC)

### Added

- 관리자 설정 → 보안에서 TOTP 2단계 인증을 선택 사항, 시스템 관리자만 필수, 모든 대화형 사용자 필수로 설정할 수 있습니다(SQL 125). 기능을 켜도 기본 정책은 선택 사항입니다. 범위를 넓히려면 먼저 본인 계정에 등록해야 하며 변경은 다음 로그인부터 적용됩니다.

## [1.58.4] - 2026-12-24 (UTC)

### Added

- 상주 GPU 인스턴스에 예약자별 데이터 볼륨을 추가·확장·삭제할 수 있습니다. 데이터는 예약 종료 후에도 남으며, 볼륨이 남아 있으면 상주 인스턴스를 제거할 수 없습니다.

- 다중 GPU 상주 인스턴스의 장치별 사용률·VRAM과 예약 레인을 표시하고, 서로 다른 사용자가 겹치지 않는 GPU를 동시에 예약할 수 있습니다. 기존 예약은 전체 GPU를 사용하며, 게스트 GPU 표시 설정은 권고용입니다(SQL 124).
- 관리자 전체 인스턴스의 표와 모바일 카드에서 고정·유동 IPv4/IPv6 주소를 각각 보여줍니다. 정확한 IP 주소와 CIDR 범위로 전체 목록을 검색할 수 있습니다.
- GPU 예약 화면에 새로고침 버튼과 자동 갱신을 추가했습니다. 일정표, 목록, 상주 인스턴스 상태를 다시 읽으며 작성 중인 입력은 유지합니다.
- 예약 목록에서 바로 "지금 끝내기"로 예약을 조기 완료할 수 있습니다.

### Changed

- 모든 표의 검색과 필터를 하나의 형식으로 통일했습니다. 전체 목록은 검색과 필터를 한 줄에 두고, 상세 화면 안의 목록은 필터 버튼 안에서 검색합니다. 항목이 없는 목록에는 표시하지 않습니다.
- 볼륨 상세의 이름 변경을 상단 새로고침 위로 옮겼습니다.

### Fixed

- 목록이 빈 상태에서 필터를 초기화하면 필터 창이 닫히던 문제를 고쳤습니다.
- 시작 시각이 지난 본인 예약이 "보기만 할 수 있습니다"로 표시되던 문제를 고쳤습니다. 접속 준비 중인 예약도 끝낼 수 있습니다.

## [1.58.3] - 2026-12-24 (UTC)

### Added

- 관리자 도메인 상세의 "멤버" 탭에서 다른 도메인의 사용자를 초대할 수 있습니다. 기본 프로젝트 읽기 또는 도메인 접근만 중에서 고르고, 도메인 안의 프로젝트별로 읽기·쓰기·프로젝트 관리자 권한을 함께 줄 수 있습니다. 도메인 접근만 받은 사용자는 로그인해도 기본 프로젝트 권한이 자동으로 추가되지 않습니다.
- 관리자 서브넷 상세에서 이름, 게이트웨이, DHCP, IP 할당 풀, DNS 서버를 편집할 수 있습니다. 바뀐 항목만 저장하며, 편집하는 동안 다른 곳에서 서브넷이 바뀌었으면 덮어쓰지 않고 거부합니다.

### Changed

- 도메인 관리자가 자기 도메인의 모든 프로젝트에서 인스턴스·볼륨 등을 변경할 수 있습니다. 이전에는 읽기 권한만 있어 인스턴스 정지나 볼륨 이름 변경을 OpenStack이 거부했습니다. 관리자에서 해제되면 이 권한도 함께 사라집니다. 배포할 때 모든 노드를 함께 올려야 합니다(`docs/api/iam.md`).

### Fixed

- OpenStack이 권한 부족으로 거부한 인스턴스 작업(정지·시작·재부팅 등)을 "내부 서버 오류"가 아니라 권한이 없다고 표시합니다. 볼륨 이름 변경도 같은 이유를 알려 줍니다.
- 인스턴스를 선택했을 때 상태에 맞는 일괄 작업만 표시합니다. 정지된 인스턴스는 시작·삭제, 실행 중인 인스턴스는 종료만 보입니다.
- Keystone에서 `manager`가 `project_admin`을 포함하면 프로젝트 멤버 화면이 "Project management role graph is unsafe"로 열리지 않던 문제를 고쳤습니다. `project_owner`나 `admin`을 포함하는 구성은 계속 거부합니다.

## [1.58.2] - 2026-12-23 (UTC)

### Fixed

- 브라우저에 만료된 세션이 남아 있을 때 GitLab/OIDC 로그인이 "로그인 화면으로 돌아가기"에서 멈추던 문제를 고쳤습니다. 서버가 거부한 이전 세션은 로그아웃으로 취급하지 않으며, 명시적 로그아웃은 계속 로그인을 중단합니다.

## [1.58.1] - 2026-12-23 (UTC)

### Fixed

- Kolla 배포에서 backend 컨테이너의 열 수 있는 파일 수(nofile) 한도를 65,536으로 고정해, 컨테이너를 다시 만들어도 1,024로 돌아가지 않습니다.

### Changed

- GitLab(OIDC) 로그인으로는 더 이상 계정이 자동으로 만들어지지 않습니다. Provider가 이메일을 확인했다고 알려 주고(`email_verified`) GitLab 계정이 활성 상태(`account_status = "gitlab"`, `read_user` scope)일 때만 로그인·가입이 진행됩니다. 일치하는 계정이 없으면 가입 폼이 열리며 이메일은 provider 값으로 고정되고, 그 주소로 받은 일회용 코드 확인과 12자 이상 비밀번호가 필요합니다. 제출은 가입 신청만 만들고 계정·프로젝트·역할은 시스템 관리자가 승인할 때 만들어집니다(일반 승인 모드가 자동이어도 항상 승인 필요). 관리자는 가입 정책에서 신청 가능한 이메일 주소·도메인을 제한할 수 있습니다. 배포 전에 SQL migration 122 적용이 필요합니다(`docs/deployment.md` "관리자 승인 OIDC 가입").

## [1.58.0] - 2026-12-20 (UTC)

### Removed

- OpenStack Zun(컨테이너 서비스) 지원을 모두 제거했습니다. 대시보드·관리자의 Containers(Zun) 화면과 메뉴, `/api/v1/containers` 계열 API, MCP 컨테이너 도구, 컨테이너 쿼터·인벤토리 항목, 튜토리얼과 번역 문구가 사라집니다. Magnum 클러스터, Drover k3s, Swift 컨테이너(버킷), Barbican 시크릿 컨테이너는 그대로입니다.
- Zun을 사용하던 전역 Cloud Shell 구현(API, 백엔드 서비스, `services/zun-cloud-shell`, 화면 dock, Kolla/Helm 설정과 사전 점검)을 제거했습니다. kata-container 기반 대체 기능은 이후 별도로 제공할 예정이며 기존 구현은 git 기록에 남아 있습니다.
- Kolla 사전 점검에서 원격 `openstack-client:slim` 이미지를 검사하던 단계를 제거했습니다.

### Changed

- 기존 `afterglow.conf`에 남은 `[services] zun`/`cloud_shell`, `zun_websocket_origin`, `[cloud_shell]` 섹션 같은 제거된 설정 키는 무시되며 시작을 막지 않습니다. 운영 설정을 바꿀 필요가 없습니다. 데이터베이스 변경은 없습니다.

### Removed (English)

- Removed all OpenStack Zun (container service) support: the Containers (Zun) dashboard/admin pages and menus, the `/api/v1/containers` API family, MCP container tools, container quota and inventory entries, tutorials and translations. Magnum clusters, Drover k3s, Swift containers (buckets) and Barbican secret containers are unchanged.
- Removed the Zun-based global Cloud Shell (API, backend services, `services/zun-cloud-shell`, the dock UI, Kolla/Helm settings and prechecks). A kata-container based replacement is planned separately; git history keeps the old implementation.
- Removed the Kolla precheck step that inspected the remote `openstack-client:slim` image.

### Changed (English)

- Retired keys that may remain in an existing `afterglow.conf` (`[services] zun`/`cloud_shell`, `zun_websocket_origin`, the `[cloud_shell]` section) are ignored and never block startup, so production configuration needs no change. There is no database change.

## [1.57.5] - 2026-12-20 (UTC)

### Added

- 관리자 스위치 상세에서 포트별 PVID·태그·네이티브 VLAN과 근거(SNMP, LLDP, 운영자 선언)를 확인할 수 있습니다. 미수집 값은 추정하지 않으며 SNMP VLAN 폴링은 기본 비활성입니다.

### Added (English)

- Admin switch details show per-port PVID, tagged and native VLANs with SNMP, LLDP or operator-declared evidence. Missing data stays unknown; SNMP VLAN polling is off by default.

## [1.57.4] - 2026-12-20 (UTC)

### Added

- 인프라 토폴로지 지도가 운영자가 선언한 케이블도 그립니다. LLDP로 확인된 케이블은 초록 실선, 운영자 선언은 파란 점선, 선언과 LLDP가 서로 다른 포트를 가리키면 양쪽 모두 주황 점선으로 표시하고, 케이블 양 끝에 포트 이름(속도가 보고되면 속도 포함)을 붙입니다. 선언에만 나오는 스위치는 "운영자 선언"으로 구분된 노드가 됩니다. 근거가 없는 포트는 지도에서 연결하지 않습니다.
- 지도에서 호스트를 선택하면 inspector가 물리 NIC 포트마다 케이블 상대를 보여 줍니다. 상대는 LLDP 확인·운영자 선언으로 구분하고, 근거가 없는 NIC는 점선 "상대 미확인"으로 둡니다. 스위치를 선택하면 포트별로 연결된 호스트 NIC와 스위치 간 업링크를 보여 주고, 근거가 없는 나머지 포트 수를 알려 줍니다. 상대를 누르면 반대편 장비로 이동합니다.
- 하이퍼바이저 상세의 VM 목록 위에 그 호스트의 VM을 이름·ID 앞 8자·상태가 있는 칩으로 한눈에 보여 줍니다. 칩을 누르면 인스턴스 상세가 열립니다.
- 프로젝트·관리자 네트워크 토폴로지 캔버스는 85% 이상으로 확대했을 때, 선택하거나 가리킨 노드의 케이블 양 끝에 NIC 이름·라우터 포트·VIP와 Neutron 포트 ID 앞 8자를 표시합니다. 케이블이 20개 이하인 지도는 선택 없이도 표시합니다. 라벨끼리 겹치면 겹치는 쪽을 생략합니다.
- 관리자 API `GET /api/v1/admin/physical-paths/cables`를 추가했습니다. LLDP로 확인됐거나 운영자가 선언한 호스트↔스위치 케이블 전체와 스위치 목록을 반환하며 Neutron 포트를 조회하지 않습니다. 프로젝트 사용자는 접근할 수 없습니다(403).

### Fixed

- 인프라 토폴로지 지도에서 스위치 포트 쪽에서 시작하는 방향(TX)의 케이블에 호스트 NIC 이름과 스위치 포트 이름이 서로 바뀌어 붙던 문제를 고쳤습니다. 관측된 케이블 하나에는 포트 이름을 한 번만 붙이고, 다른 라벨을 가리는 라벨은 생략합니다.

### Added (English)

- The infrastructure topology map now also draws operator-declared cables. LLDP-verified cables are solid green, operator-declared cables are dashed blue, and when a declaration and LLDP name different ports both are dashed amber; each cable end carries its port name (with the speed when it was reported). A switch named only by a declaration becomes a node marked "Operator declared". Ports without evidence are never connected on the map.
- Selecting a host on the map lists each physical NIC port with its cable peer in the inspector. Peers are marked LLDP verified or operator declared, and a NIC without evidence stays a dashed "Unknown peer". Selecting a switch lists the host NICs and switch-to-switch uplinks per port and says how many remaining ports have no evidence. Clicking a peer opens the device at the far end.
- The hypervisor detail shows the host's VMs as chips (name, first 8 characters of the ID, status) above the VM table. A chip opens the instance detail.
- The project and admin network topology canvas labels both ends of the cables of the selected or hovered node with the NIC name, router port or VIP and the first 8 characters of the Neutron port ID, once zoomed to 85% or more. Maps with 20 cables or fewer show the labels without a selection. A label that would overlap another is left out.
- New admin API `GET /api/v1/admin/physical-paths/cables`: every host-to-switch cable that LLDP verified or an operator declared, plus the switch list, without any Neutron port read. Project users cannot call it (403).

### Fixed (English)

- On the infrastructure topology map, a cable drawn from the switch port side (TX) had the host NIC name and the switch port name swapped. An observed cable is now labelled once, and a label that would cover another is left out.

## [1.57.3] - 2026-12-20 (UTC)

### Fixed

- 사용자·관리자 DB 개요의 인스턴스 삭제 버튼이 공통 위험 작업 스타일을 사용하도록 수정했습니다. 삭제 확인과 권한 검사는 그대로입니다.

### Fixed (English)

- The delete action on project and admin database overviews now uses the shared danger button style. Confirmation and permission checks are unchanged.

## [1.57.2] - 2026-12-20 (UTC)

### Fixed

- 사용 기간 스케줄러가 오프로드된 인스턴스에 Nova 메타데이터 쓰기를 반복하지 않습니다. 오프로드로 보관은 충족되지만 삭제는 완료로 간주하지 않습니다. 삭제는 경고와 함께 보류하며 상태가 바뀌면 기존 볼륨 보호 검사를 거칩니다.

### Fixed (English)

- The usage scheduler no longer repeatedly writes Nova metadata to offloaded instances. Offload satisfies shelving, not deletion. A pending delete is reported and must pass the normal volume checks when the server leaves that state.

## [1.57.1] - 2026-12-20 (UTC)

### Changed

- 사용자·관리자 DB 인스턴스 상세를 개요, 연결 정보, 데이터베이스, 유저, 백업 탭으로 나눴습니다. 상태는 계속 표시하며, 선택한 탭에 필요한 데이터만 조회합니다. 탭 링크를 공유하거나 브라우저 뒤로 가기로 이전 탭에 돌아갈 수 있습니다.

### Changed (English)

- Project and admin database instance details now have Overview, Connection, Databases, Users and Backups tabs. Status stays visible and reads are scoped to the current tab. Tab links can be shared and browser Back restores the previous tab.

## [1.57.0] - 2026-12-20 (UTC)

### Added

- 시스템 관리자는 인스턴스·네트워크·라우터 상세의 "물리 연결" 섹션에서 가상 NIC → 호스트 가상 스위치(OVS bridge·bond) → 호스트 물리 NIC 포트 → 케이블 → 스위치 포트를 실제 장비처럼 볼 수 있습니다. 포트는 RJ45/SFP 모양으로 속도별 색(10G 보라, 1G 초록 등)·링크 상태(끊김 ×, 미확인 ?)·트래픽 LED를 표시하고, 케이블 양 끝에 "포트 | 속도" 라벨이 붙습니다. LLDP로 확인된 케이블은 실선, 운영자 선언은 점선, 상대를 모르는 포트는 짧은 점선 stub으로 구분합니다. 섹션은 기본으로 접혀 있고 펼칠 때만 불러옵니다.
- 새 관리자 화면 "스위치"(인프라 토폴로지 › 스위치·포트 보기): 스위치 목록과 운영자 선언 케이블 추가·삭제, 스위치 상세(랙 형태 포트 배열, 포트별 속도·상태·수신/송신·별칭, 연결된 호스트 NIC와 스위치 간 업링크, 선언된 VLAN, 연결된 호스트별 인스턴스·라우터·DHCP 포트 수).
- 인프라 토폴로지 지도는 확대하거나 링크를 선택하면 물리 링크 양 끝에 포트 이름·속도를 표시하고, 스위치를 선택하면 inspector에 포트 배열과 스위치 상세 링크를 보여 줍니다.
- 프로젝트 사용자 화면은 바뀌지 않으며 물리 인프라 정보를 요청하지 않습니다.

### Added (English)

- System administrators get a "Physical connections" section on instance, network and router details showing virtual NIC → host virtual switch (OVS bridge, bond) → host physical NIC port → cable → switch port like real hardware. Ports are drawn as RJ45/SFP jacks with speed colours (10G purple, 1G green, …), link state (down ×, unknown ?) and a traffic LED, and each cable end carries a "port | speed" label. LLDP-verified cables are solid, operator-declared cables are dashed, and ports with an unknown peer show a short dotted stub. The section starts collapsed and loads only when opened.
- New admin "Switches" pages (Infrastructure topology › Switches and ports): the switch list with operator-declared cable add/delete, and a switch detail with a rack-style port panel, per-port speed/state/RX/TX/alias, connected host NICs and switch uplinks, declared VLANs and per-host instance/router/DHCP port counts.
- The infrastructure topology map labels both ends of physical links with port name and speed when zoomed in or selected, and selecting a switch shows its port panel and a link to the switch detail in the inspector.
- Project user pages are unchanged and never request physical infrastructure data.

## [1.56.0] - 2026-12-20 (UTC)

### Added

- 관리자용 물리 경로 API(`/api/v1/admin/physical-paths/...`)를 추가했습니다. 인스턴스·네트워크·라우터마다 vNIC(Neutron 포트·MAC·IP·VLAN/VXLAN·tap) → 호스트 가상 스위치(OVS bridge·bond) → 호스트 물리 NIC(속도·링크 상태·MTU·bond 소속) → 케이블 → 스위치 포트를, 스위치마다 포트 목록·이웃·연결된 호스트와 인스턴스를 반환합니다. 케이블은 LLDP로 확인됐거나 운영자가 선언한 경우에만 표시하고, 나머지는 "상대 미확인"으로 둡니다. 연결을 추측하지 않습니다.
- 운영자가 LLDP로 보이지 않는 케이블을 호스트 NIC와 스위치 포트 사이에 선언·수정·삭제할 수 있습니다(감사 로그 기록, migration 120). LLDP와 일치하면 하나의 확인된 케이블로, 다르면 충돌로 표시합니다.
- 호스트 관측기는 NIC 속도·MTU·bond/bridge 소속을, SNMP 수집기는 스위치 포트 속도(ifHighSpeed)와 별칭(ifAlias)을 함께 보고합니다. 구버전 관측기는 빈 값으로 남습니다.
- 프로젝트 사용자는 이 정보에 접근할 수 없습니다(403). 요청당 Neutron 조회 수가 포트 수와 무관하게 고정됩니다.

### Added (English)

- Admin physical path API (`/api/v1/admin/physical-paths/...`): for an instance, network or router it returns vNIC (Neutron port, MAC, IP, VLAN/VXLAN, tap) → host virtual switch (OVS bridge, bond) → host physical NIC (speed, link state, MTU, bond membership) → cable → switch port; for a switch it returns its ports, neighbours and attached hosts and instances. A cable is shown only when LLDP verified it or an operator declared it; everything else stays an "unknown peer". Connections are never guessed.
- Operators can declare, edit and delete cables that LLDP does not see between a host NIC and a switch port (audit-logged, migration 120). A declaration matching LLDP becomes one verified cable; a mismatch is flagged as a conflict.
- The host observer now also reports NIC speed, MTU and bond/bridge membership, and the SNMP collector reports switch port speed (ifHighSpeed) and alias (ifAlias). Older observers leave these empty.
- Project users cannot read any of this (403). The number of Neutron reads per request is fixed regardless of the port count.

## [1.55.19] - 2026-12-20 (UTC)

### Fixed

- 도메인 매니저·소유자 등 역할 변경이 백그라운드 조정기와 겹치면 즉시 거부하지 않고 최대 15초 대기합니다. 시간 초과 시 매니저 화면에 재시도 안내를 표시합니다.
- 도메인 상세를 공유 가능한 여섯 개 탭으로 분리했습니다. 관측·컴퓨트 풀 등은 해당 탭을 열 때만 조회합니다.

### Fixed (English)

- Foreground role changes, including domain manager and owner edits, now queue behind reconciliation for up to 15 seconds. The manager panel offers a localized retry hint on timeout.
- Domain detail now has six linkable tabs and loads only the selected panel's data.

## [1.55.18] - 2026-12-20 (UTC)

### Fixed

- 관리자 › 컴퓨트 › 사용 기간 승인에서 이미 삭제된 인스턴스의 연장 요청을 승인하면 "내부 서버 오류"(503 저장소 장애)가 나던 문제를 고쳤습니다. 이제 요청을 새 종료 상태 "인스턴스 삭제됨 — 요청 종료"로 닫고 410을 반환하며, 화면은 안내 후 목록을 다시 불러옵니다. 거절은 그대로 가능합니다. 도메인·프로젝트 검토 화면도 같습니다.
- Afterglow에서 인스턴스를 삭제하면 그 인스턴스의 대기·예약 연장 요청을 함께 닫아 승인 대기열에 남지 않습니다.
- 사용 기간 승인 저장소 오류 처리가 Nova 오류 등 데이터베이스가 아닌 오류를 "저장소 사용 불가" 503으로 바꾸지 않습니다. 실제 DB 오류는 계속 재시도 금지 503으로 보고합니다.

### Fixed (English)

- Approving a usage extension request (Admin › Compute › Usage approvals) for an instance that was already deleted returned "internal server error" (a misleading 503 storage failure). The request is now closed with the new terminal status "Instance deleted — request closed" and the API returns 410; the page explains this and reloads the list. Rejecting still works, and the domain/project review panel behaves the same.
- Deleting an instance through Afterglow now closes its pending and deferred extension requests, so they no longer stay in the approval queue.
- Usage extension storage handling no longer reports non-database errors (for example Nova errors) as a 503 "storage unavailable"; real database failures are still reported as a do-not-retry 503.

## [1.55.17] - 2026-12-20 (UTC)

### Fixed

- 관리자 오브젝트 스토리지가 정확한 Swift 계정 URL에서 JSON으로 버킷을 읽습니다. 같은 조회에서 정상 계정이 확인되면 RGW 미생성 계정은 부분 조회 경고 대신 접힌 안내로 표시하고 전체 합계를 유지합니다. 전체 접근 실패는 계속 부분 조회로 표시합니다.

### Fixed (English)

- Admin Object Storage reads JSON from the exact Swift account URL. With a successful account read in the same inventory, unprovisioned RGW accounts appear in a collapsed note without suppressing totals. An all-account denial remains a partial result.

## [1.55.16] - 2026-12-20 (UTC)

### Fixed

- 시스템 관리자의 인스턴스 목록·대시보드·메트릭 요약·VM 생성이 느리던 문제를 고쳤습니다. 관리자 연결에서 flavor 목록 하나를 읽을 때마다 private flavor 수만큼 Nova `os-flavor-access`·`os-extra_specs`·`GET /flavors/{id}`를 호출하던 것(운영 224개 기준 요청당 약 800회)을, 한 번의 `GET /flavors/detail`(microversion 2.61, extra_specs 포함)로 바꿨습니다. 이미 보이는 서버의 flavor 이름·사양 해석은 접근 권한을 읽지 않고, VM 생성은 요청한 flavor 하나의 접근 권한만 매번 새로 확인합니다. 권한 판정은 여전히 캐시하지 않습니다.
- 백업 계정 조정기가 역할 부여·추가 역할 제거·유예 만료 회수를 주기 시작에 읽은 역할 목록이 아니라 쓰기 직전에 새로 읽은 Keystone 할당으로 결정합니다. 변경 없는 주기의 Keystone 조회 횟수(주기당 그룹·역할 각 1회)는 그대로입니다.

### Fixed (English)

- Faster instance lists, dashboard, metrics summaries and VM creation for system administrators. An administrator connection no longer calls Nova `os-flavor-access`, `os-extra_specs` and `GET /flavors/{id}` per private flavor on every flavor listing (about 800 calls per request with 224 private flavors); it reads one `GET /flavors/detail` (microversion 2.61, extra_specs included). Naming the flavors of already-visible servers reads no access lists, and VM creation reads only the requested flavor's access list, fresh. Authorization decisions are still never cached.
- The backup account reconciler now decides member grants, extra-role removals and grace-expired revokes on a Keystone assignment read taken immediately before the write instead of the sweep-start census. A no-change sweep still reads the user's groups and role assignments once.

## [1.55.15] - 2026-12-19 (UTC)

### Fixed

- 백업 계정 조정기가 변경 없는 프로젝트마다 Keystone 역할·그룹 전체 목록을 다시 읽지 않습니다. 역할 쓰기 후 검증은 유지하고, 유휴 시 전체 Cinder 쿼터 검사 간격은 기본 300초로 늘렸습니다. 리스 확인은 기존대로 15초마다 수행합니다.

## [1.55.14] - 2026-12-19 (UTC)

### Added

- 시스템 관리자는 **관리자 → Identity → 도메인 → 도메인 상세**에서 매니저 목록과 소유자 배지를 확인하고, 도메인 사용자를 검색해 매니저로 추가할 수 있습니다. 소유자가 없는 도메인의 첫 소유자 지정, 소유권 이전 및 직접 부여한 매니저 역할 회수도 지원합니다. 현재 소유자의 역할은 이전 전에 회수할 수 없습니다.

## [1.55.13] - 2026-12-19 (UTC)

### Changed

- 관리자 모델 목록·검색·등록 검토에서 Lumen 카탈로그의 지원 중단 상태를 표시합니다. 튜토리얼 카탈로그는 Gemini Helium, Carbon과 지원 중단된 Argon을 예시로 보여 줍니다.
- 오디오 스튜디오가 기존 24 kHz 외에도 Lumen이 광고하는 8/16 kHz 실시간 전사 입력을 지원합니다. Gemini Helium의 `minimal`과 `xhigh`는 독립된 선택지로 유지되며 `자동`은 공급자 기본값입니다.

### Changed (English)

- The admin model inventory, discovery and registration review show the deprecated status from Lumen. The tutorial catalog now illustrates Gemini Helium, Carbon and deprecated Argon.
- Audio Studio accepts advertised 8/16 kHz realtime transcription input alongside 24 kHz. Gemini Helium's `minimal` and `xhigh` remain distinct choices, and `Auto` leaves the default to the provider.

## [1.55.12] - 2026-12-19 (UTC)

### Fixed

- GPU 예약 화면이 설정 응답을 받기 전에 일반 예약 모드의 머리말·안내문과 "도메인 예약 일정" 목록을 잠깐 보여 주던 문제를 수정했습니다. 이제 응답이 올 때까지 로딩 표시만 보이고, 응답 후 실제 예약 방식(상주·일반)에 맞는 화면만 그립니다.

### Fixed (English)

- The GPU reservation page no longer flashes the on-demand header, introduction and domain reservation schedule before its settings response arrives. It shows only a loading state until settings load, then renders the view for the configured reservation mode.

## [1.55.11] - 2026-12-19 (UTC)

### Changed

- 도메인 관리자 권한을 OpenStack 표준대로 도메인 scope `manager` grant로 판정합니다. 기존 Default 프로젝트 `manager` grant는 다음 로그인·권한 변경 시 같은 사용자(또는 그룹)의 도메인 grant로 자동 이전되며, 이전 전에도 관리자로 인정됩니다. 도메인 관리자는 이제 모든 프로젝트를 읽기 전용으로만 보고(이전에는 모든 프로젝트의 manager), 리소스를 다룰 프로젝트에는 자신이나 다른 사용자에게 프로젝트 `manager` 이하 역할을 직접 부여합니다. 프로젝트 `manager`는 그 프로젝트 안의 관리 권한이며 도메인 관리자 권한이 아닙니다. 프로젝트 owner·도메인 관리자·시스템 관리자만 이를 부여·회수하고, Default 프로젝트에는 부여할 수 없습니다(422 `manager_requires_domain_scope`).
- 시스템 관리자는 관리자 사용자 화면에서 도메인 소유자를 지정하고, 프로젝트 접근 권한 화면(`PUT /api/v1/admin/projects/{project_id}/owner`)에서 어떤 도메인의 프로젝트든 소유자를 지정할 수 있습니다. 소유자가 없는 프로젝트에도 지정할 수 있습니다.

### Changed (English)

- Domain manager authority now comes from a domain-scope `manager` grant, as in standard OpenStack. Existing `manager` grants on the Default project move to the same user's (or group's) domain grant at the next login or role change and keep counting until then. Domain managers now see every project read-only (previously manager on every project) and grant themselves or others project `manager` and below on the projects they work in. A project `manager` manages that project only and is not domain authority. Only the project owner, a domain manager or a system administrator grants or revokes it, and never on the Default project (422 `manager_requires_domain_scope`).
- System administrators can designate the domain owner from the admin user screen and the owner of any project in any domain from the project access screen (`PUT /api/v1/admin/projects/{project_id}/owner`), including projects that have no owner.

### Fixed

- 프로젝트 역할을 부여·회수할 때 백그라운드 역할 그래프 reconcile이 lease를 잡고 있으면 즉시 409로 실패하던 문제를 수정했습니다. 이제 공유 lease를 최대 15초 기다립니다. GPU 예약 화면도 설정 응답이 도착하기 전에는 기본 모드 화면을 표시하지 않습니다.

### Fixed (English)

- Project role grants and revocations no longer fail immediately with 409 when background role-graph reconciliation holds the lease. They now wait up to 15 seconds for the shared lease. The GPU reservation page also avoids rendering a default mode before its settings response arrives.

## [1.55.10] - 2026-12-19 (UTC)

### Fixed

- 일반 사용자에게는 파일 스토리지(NFS·CephFS)의 마운트 경로가 어디에도 나오지 않았습니다(생성 완료 화면, 상세 화면, 관리 도구 모두). Manila가 일반 사용자 응답에는 `is_admin_only` 필드를 아예 싣지 않는데, Afterglow는 그 값이 정확히 `False`인 항목만 남겨서 모든 항목을 버렸습니다. 이제 `True`인 항목(관리자 전용)만 제외합니다. 1.55.9의 생성 응답 병합은 올바른 변경이었지만 이 필터 때문에 효과가 없었습니다. / Members never saw a file storage mount path (create wizard, detail page, tools): Manila omits `is_admin_only` from member responses entirely, and Afterglow kept only entries where it was exactly `False`, discarding all of them. Only entries marked `True` (admin-only) are dropped now. The 1.55.9 create-response merge was right but had no effect because of this filter.

## [1.55.9] - 2026-12-19 (UTC)

### Fixed

- 파일 스토리지 생성 마법사의 완료 화면에 마운트 경로(export 위치)가 나오지 않았습니다. Manila가 생성 응답의 share 본문에 export 위치를 싣지 않는데, 상세 조회와 달리 생성 응답은 하위 리소스를 병합하지 않았기 때문입니다. 이제 생성 응답에도 `export_locations`와 `nfs_export_location`이 들어갑니다. / The file storage create wizard's completion step showed no mount path: Manila omits export locations from the share body and, unlike the detail endpoint, the create response did not merge the export-location sub-resource. It now returns `export_locations` and `nfs_export_location`.

## [1.55.8] - 2026-12-18 (UTC)

### Fixed

- 관리자 인스턴스 목록의 일괄 시작·정지·삭제가 프로젝트 소유권을 검사하는 사용자 경로를 호출해 다른 프로젝트의 인스턴스에서 실패하던 문제를 고쳤습니다. 이제 관리자 전용 인스턴스 경로를 최대 4개씩 호출하고, 일부가 실패해도 나머지를 처리합니다.
- 일괄 작업에서 실패한 인스턴스마다 이름과 HTTP 상태를 목록에 표시합니다. Nova가 4xx로 거부하면 같은 상태와 일반 문구(`Nova start 거부 (HTTP 409)` 등)를 돌려주며 Nova 응답 본문은 노출하지 않습니다.

### Fixed (English)

- Bulk start, stop and delete in the administrator instance list called the project-scoped user endpoints and failed for instances owned by other projects. They now call the administrator per-instance endpoints, at most four at a time, and continue past individual failures.
- Bulk actions list each failed instance with its HTTP status. A Nova 4xx rejection returns that status with a generic message (for example `Nova start 거부 (HTTP 409)`); Nova response bodies are not shown.

## [1.55.7] - 2026-12-18 (UTC)

### Fixed

- 호스트 비우기·대피 진행 표시가 Nova가 실패한 마이그레이션을 원본 호스트의 ACTIVE로 되돌린 경우를 계속 "이동 진행 중"으로 보여 주던 문제를 고쳤습니다. 이동 요청 시각(`requested_at`) 이후 생긴 가장 최근 마이그레이션 기록이 `error`·`failed`·`cancelled`이면 "이동 실패"로 표시합니다.
- 호스트 비우기 안내 문구가 CPU 모델이 다른 대상만 있는 VM도 콜드 마이그레이션한다는 점을 설명합니다.

### Fixed (English)

- Host drain and evacuation progress kept showing "moving" when Nova rolled a failed migration back to ACTIVE on the source host. The newest migration record created after the request time (`requested_at`) now marks the instance failed when its status is `error`, `failed` or `cancelled`.
- The host drain help text now says VMs whose only targets have a different CPU model are cold-migrated.

## [1.55.6] - 2026-12-18 (UTC)

### Changed

- 관리자 라이브 마이그레이션이 원본과 대상 호스트의 CPU 모델을 비교합니다. 모델이 다르거나 확인되지 않으면 같은 대상으로 콜드 마이그레이션을 요청하고 화면에 알립니다. 대상을 비워 두면 Nova 스케줄러에 맡기지 않고 용량·GPU·CPU 모델을 보고 Afterglow가 대상을 고르며, 놓을 곳이 없으면 요청하지 않습니다. 호스트 비우기도 같은 CPU 모델 대상을 먼저 고르고, 다른 모델로만 갈 수 있으면 콜드 마이그레이션으로 바꿉니다. CPU 세대가 다른 호스트(예: Xeon E5 v4 ↔ 12·13세대 Core)로 라이브 이동하면 `guest CPU doesn't match specification`으로 실패해 인스턴스가 ERROR가 되던 문제를 막습니다.

### Changed (English)

- Admin live migration now compares the CPU models of the source and target hosts. When they differ or are unknown, it requests cold migration to the same target and tells the administrator. Without a target, Afterglow chooses one by capacity, GPU and CPU model instead of leaving it to the Nova scheduler, and sends nothing when no host fits. Host drain also prefers targets with the source CPU model and switches to cold migration when only another model fits. This prevents live moves across CPU generations (for example Xeon E5 v4 to 12th/13th gen Core) from failing with `guest CPU doesn't match specification` and leaving the instance in ERROR.

### Fixed

- ERROR 인스턴스 복구의 GPU 검사가 GPU 할당이 하나라도 있으면 통과하던 것을, flavor가 요구하는 GPU 종류·개수가 모두 현재 호스트에 할당되어 있을 때만 통과하도록 고쳤습니다. 2개 중 1개만 남은 경우, 다른 종류, 다른 호스트에 남은 할당, 조회 불가는 모두 재시작하지 않습니다.
- 호스트 이동 계획이 카탈로그 flavor를 가져올 때 로컬 `ephemeral` 디스크를 빠뜨려, 볼륨 부팅 VM의 임시 디스크를 대상 용량 계산에서 놓치던 문제를 고쳤습니다.

### Fixed (English)

- The ERROR recovery GPU check passed when any GPU allocation existed; it now passes only when every GPU kind and count the flavor requests is allocated on the instance's current host. One of two left, another kind, an allocation left on another host, and unreadable data all keep the instance from restarting.
- Host relocation planning dropped the flavor's local `ephemeral` disk when reading catalog flavors, so a volume-backed VM's ephemeral disk was missed in target capacity.

### Added

- 호스트 비우기·대피 결과에서 요청 접수와 실제 이동을 구분합니다. 요청된 인스턴스마다 Nova 상태를 다시 읽어 "이동 진행 중", "이동 완료(호스트)", "이동됨 · 크기 조정 확정 필요", "이동 실패"를 표시합니다(`GET /api/v1/admin/relocation-progress`).

### Added (English)

- Host drain and evacuation results now separate acceptance from the actual move: each requested instance is re-read from Nova and shown as moving, moved (host), moved with resize confirmation needed, or failed (`GET /api/v1/admin/relocation-progress`).

## [1.55.5] - 2026-12-18 (UTC)

### Added

- 관리자 하이퍼바이저의 호스트 대피·비우기가 요청 전에 정상·활성 대상 호스트의 최신 vCPU·RAM·디스크·호환 GPU 여유량을 인스턴스별로 예약해 계획합니다. GPU VM은 같은 종류의 빈 GPU가 있을 때만 옮기고, 자원이 모자라면 GPU → 실행 중 → 작은 요구량 순으로 배치하며 남는 VM은 Nova 요청 없이 사유와 함께 건너뜁니다. 정상 호스트 비우기는 일반 실행 VM을 라이브 마이그레이션, GPU·정지 VM을 콜드 마이그레이션으로 계획된 대상에 요청합니다. `DISK_GB` 인벤토리가 없는 공유 스토리지 호스트는 디스크로 제한하지 않고, 볼륨 부팅 VM은 루트 디스크 수요를 0으로 계산합니다.
- 관리자 인스턴스 화면에 **ERROR 인스턴스 복구** 패널을 추가했습니다. 모든 프로젝트의 ERROR 인스턴스를 진단해 계획과 최근 복구 시도를 보여 주고, 확인 후 자동 복구 가능한 항목만 기존 복구 경로(서버 재진단·잠금·감사)로 하나씩 실행하며 항목별 결과와 기록(`GET /api/v1/admin/instances/{id}/recovery-history`)을 제공합니다. 복구 분석은 호스트 미배정, 소스 `nova-compute` down, GPU 할당 소실을 확인하면 재시작 대신 수동 시나리오(`scheduling_failed`·`host_down`·`gpu_unavailable`)로 분류합니다.

### Added (English)

- Admin hypervisor evacuation and host drain now plan every instance against fresh vCPU, RAM, disk and compatible GPU capacity of healthy enabled targets, reserving each placement before dispatch. GPU VMs move only when a free GPU of the same type exists; when capacity runs short, placement goes GPU, then running, then smaller footprint, and the rest are skipped with a reason and no Nova request. Draining a healthy host requests live migration for regular running VMs and cold migration for GPU or stopped VMs to the planned target. Shared-storage hosts without `DISK_GB` inventory are not disk-constrained and volume-backed VMs have no root-disk demand.
- The admin instances page adds an **ERROR instance recovery** panel: it diagnoses ERROR instances in every project with their plan and latest recovery attempt, runs only automatically recoverable items one by one through the existing recovery path (server re-analysis, lock, audit) after confirmation, and shows per-item results and history (`GET /api/v1/admin/instances/{id}/recovery-history`). Recovery analysis now classifies an unassigned host, a down source `nova-compute` or a lost GPU allocation as manual scenarios (`scheduling_failed`, `host_down`, `gpu_unavailable`) instead of restarting.

### Changed

- API 워커가 시작할 때 Keystone 디렉터리를 한 번 읽어 두어, 배포 직후 각 워커의 첫 요청(첫 composer 옵션 등)이 겪던 약 0.9초의 콜드 스타트를 없앱니다(콜드 871~1,032 ms → 미리 읽은 뒤 95~169 ms). 읽기 전용이고 결과를 저장하지 않으며, 준비 상태를 기다리게 하거나 실패하면 시작을 막지 않습니다.

### Changed (English)

- API workers now read the Keystone directory once at start, removing the cold start of about 0.9 s that the first request on each worker after a deploy (the first composer options, for one) paid (cold 871-1,032 ms, 95-169 ms after the warm-up). The read is read-only, nothing is stored, and it neither delays readiness nor blocks startup when it fails.

### Fixed

- 이미 켜지는 중이거나 켜져 있는 VM에 시작·정지·재부팅 등을 다시 요청하면 Nova의 상태 충돌(409)이 500 "작업 실패"로 보여, VM이 시작되지 않는 것처럼 보였습니다. 이제 409와 함께 "다른 작업 진행 중이거나 현재 상태에서 실행할 수 없음" 안내를 반환하며 내부 주소는 노출하지 않습니다.

### Fixed (English)

- Repeating start, stop, reboot and similar actions on a VM that was already powering on or running turned Nova's state conflict (409) into a 500 "operation failed", so the VM looked like it would not start. The API now returns 409 with a "busy or not allowed in the current state" message and does not expose internal endpoints.

## [1.55.4] - 2026-12-18 (UTC)

### Fixed

- 정지(`SHUTOFF`)·보관(`SHELVED_OFFLOADED`) 상태 VM이 Prometheus 수집 대상에 계속 올라 항상 실패(down)로 보였습니다. Afterglow 서비스 디스커버리(`GET /api/v1/sd/prometheus/targets`)는 이제 Nova 상태가 `ACTIVE`인 VM만 내보냅니다. 그 VM의 GPU 설치기 등록은 Nova에 남아 있는 동안 유지되어, 다시 켜면 바로 수집됩니다. / Shut-off and shelved VMs stayed in Prometheus discovery and always showed as down. Afterglow discovery now lists only Nova `ACTIVE` servers; their GPU installer registration is kept while Nova still lists them, so scraping resumes once they are active again.

### Changed

- 요청마다 수행하던 도메인 매니저 증명을 매니저 값이 필요한 곳(`/auth/me`, GPU 상주 설정)으로 옮겼습니다. 이 증명은 인증 Keystone 읽기의 큰 몫인데 대부분의 화면·API는 값을 쓰지 않았습니다(운영 컨테이너에서 `default` 도메인의 도메인 컨텍스트 357 → 64 ms). 요청 principal에는 `is_domain_manager`가 아예 없고(`False`가 아닙니다), 값이 필요한 곳이 그때의 검증된 사용자·도메인으로 같은 증명을 하므로 인증 뒤에 매니저 권한이 회수되면 그 자리에서 반영되고, 증명이 실패하면 일반 멤버가 아니라 오류가 됩니다. 매니저 증명 불일치는 이제 그 도메인의 모든 API가 아니라 매니저 값을 쓰는 API만 막습니다. API 응답과 DB는 변하지 않습니다.

### Changed (English)

- The per-request domain manager proof moved to the places that need the value (`/auth/me`, GPU resident settings). The proof is a large part of an authentication's Keystone reads and most screens and APIs never use the value (in a production container the `default` domain's domain context went 357 -> 64 ms). The request principal no longer has `is_domain_manager` at all (not `False`); the consumer proves it for its verified user and domain at that moment, so a manager revoked after authentication is seen there, and a failed proof is an error, never a plain member. A manager-proof mismatch now blocks only the APIs that use the manager value, not every API of that domain. API responses and the database are unchanged.

## [1.55.3] - 2026-12-18 (UTC)

### Fixed

- 새 GPU VM에 설치기를 처음 실행하면 Ubuntu 기본 저장소 기준의 오래된 드라이버(예: 470)가 설치되고, 곧바로 `update`를 하면 더 새로운 추천(예: 555)이 나오던 문제를 고쳤습니다. 설치기가 `ubuntu-drivers`로 드라이버를 고르기 전에 NVIDIA CUDA 저장소(`cuda-keyring`)를 먼저 켜므로, 첫 설치부터 `ubuntu-drivers devices`가 추천하는 가장 좋은 드라이버가 설치됩니다. `--check`는 시스템을 바꾸지 않으므로 이 저장소를 켜지 않습니다.

### Fixed (English)

- The first GPU installer run on a new VM chose the older driver from Ubuntu's own archive (for example 470) while `update` recommended a newer one (for example 555) right after. The installer now enables the NVIDIA CUDA repository (`cuda-keyring`) before `ubuntu-drivers` picks the driver, so the first install already gets the best driver `ubuntu-drivers devices` recommends. `--check` changes nothing and does not enable the repository.

### Changed

- 생성·리사이즈 마법사의 flavor 평가에서 컴퓨트 할당량(Nova) 읽기를 풀 스냅샷 읽기와 동시에 시작합니다. 둘은 서로 입력이 없는데 직렬로 읽어 평가 시간이 `ms_pool + ms_quota`였습니다(관측 95~232 ms 절감). 할당량 조회가 실패하면 이전처럼 모든 flavor가 `compute_quota_unavailable`로 막히고 판정은 같습니다. 요청 로그에 `ms_quota_read`가 추가됩니다.

### Changed (English)

- The create and resize wizards' flavor evaluation now reads the compute quota (Nova) while the pool snapshot is read. They are independent, but were read in series, so an evaluation took `ms_pool + ms_quota` (95-232 ms saved in the logged requests). A failed quota lookup still blocks every flavor with `compute_quota_unavailable`; verdicts are unchanged. The request log gains `ms_quota_read`.

## [1.55.2] - 2026-12-17 (UTC)

### Fixed

- 상주 GPU 인스턴스가 `starting` 상태로 계속 남던 문제를 고쳤습니다. API 배포나 Redis 순간 장애로 GPU 예약 작업의 백그라운드 권한(lease)이 회수될 때, 작업 종료 신호를 OpenStack 연결 정리 단계의 오류가 덮어써 작업이 멈추지 않고 회수된 권한으로 30초마다 실패만 반복했습니다. 그래서 상태 확인(SSH probe)이 다시 돌지 않아 한 번 `starting`이 된 상주 인스턴스가 프로세스를 재시작할 때까지 그대로였습니다. 이제 연결 정리는 권한과 무관하게 수행하고, 권한을 잃으면 작업을 끝내 다른 컨트롤러가 즉시 이어받습니다.
- GitLab 등 조직 SSO 로그인이 가끔 `/auth/callback`에서 '로그인 화면으로 돌아가기'만 보이고 멈췄습니다. 코드 교환이 진행되는 몇 초 사이에 이 브라우저의 이전 세션이 복구되거나 다른 탭의 세션(다른 탭에서 동시에 끝난 로그인 포함)이 전달되면, 콜백 화면이 방금 발급된 세션을 버리고 로그아웃까지 호출해 refresh cookie를 지웠기 때문입니다. 이제 콜백 화면에서는 이전 세션 복구를 시작하지 않고, 교환 중 도착한 세션은 새 로그인으로 대체합니다. 명시 로그아웃이나 다른 곳에서 세션이 지워진 경우에만 교환 결과를 폐기합니다. / Organization SSO sign-in sometimes stopped at `/auth/callback` showing only "Back to sign-in": a session restored or adopted from another tab during the multi-second code exchange made the page discard the issued session and log it out, clearing the refresh cookie. The callback no longer restores the previous session, and a session arriving mid-exchange is superseded by the new login; only logout or a session cleared elsewhere discards it.

### Fixed (English)

- A resident GPU instance no longer stays `starting`. When the GPU reservation role's background lease was revoked (an API rollout or a Redis blip), the fenced OpenStack connection close raised over the role's cancellation; the tick swallowed it and the loop kept failing every 30 s on the revoked lease, so the SSH probe never ran again and a resident that had once become `starting` stayed there until the process restarted. Connections now close unfenced, and a lost lease ends the role so another controller takes over.

## [1.55.1] - 2026-12-17 (UTC)

### Fixed

- GPU 설치기가 이미지에 들어 있는 자체 DCGM exporter 설정(`FB_RESERVED` 없음)을 미설치로 판단해 DCGM을 다시 설치하고, dpkg 설정 파일 질문에서 멈춰 exporter 패키지를 반쯤 설치된 상태로 남기던 문제를 고쳤습니다. 이제 `FB_USED`·`FB_FREE`만 있어도 정상으로 보고, 설치·업데이트 중 dpkg가 로컬 설정 파일을 유지하며 묻지 않습니다. 실제 GPU VM에서 한 줄 설치를 시험하다 발견했습니다.

### Fixed (English)

- The GPU installer treated an image's own DCGM exporter counters (without `FB_RESERVED`) as missing monitoring, reinstalled DCGM and stopped at a dpkg conffile prompt, leaving the exporter package half-configured. `FB_USED`/`FB_FREE` now count as ready, and every install keeps locally changed conffiles without prompting. Found while testing the one-line install on a real GPU VM.

## [1.55.0] - 2026-12-17 (UTC)

### Added

- GPU 드라이버와 DCGM exporter를 k3s처럼 한 줄로 설치·관리합니다: `curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install`. 끝의 `install` 대신 `update`, `reinstall`, `reinstall-monitoring`, `register`, `status`와 옵션을 넣을 수 있습니다. 파이프로 실행해도 설치기가 자신을 제공한 Afterglow에서 파일 사본을 받아 실행하므로, 드라이버 설치 후 재부팅하고 이어서 설치하며 `afterglow-gpu` 명령도 남깁니다. `install`은 cloud-init과 같은 무인 설치(`--unattended --reboot --migrate-dcgm`)입니다.

### Added (English)

- Install and manage the GPU driver and DCGM exporter in one line, k3s style: `curl -sfL https://<afterglow>/install-gpu-monitoring.sh | sudo sh -s - install`. Replace `install` with `update`, `reinstall`, `reinstall-monitoring`, `register` or `status` plus options. A piped run fetches a file copy from the Afterglow that served it, so it can reboot and resume after a driver install and keeps the `afterglow-gpu` command. `install` is the cloud-init unattended install (`--unattended --reboot --migrate-dcgm`).

## [1.54.7] - 2026-12-17 (UTC)

### Fixed

- Kolla 배포에서 `afterglow_database_password`를 바꾸고 `reconfigure`(또는 `deploy`·`upgrade`)를 실행하면 이제 MariaDB 계정과 모든 ProxySQL에 새 비밀번호가 반영됩니다. 이전에는 `reconfigure`가 계정을 바꾸지 않았고, `deploy`는 ProxySQL VIP로 관리자 로그인을 시도하다 거부됐으며, ProxySQL은 재시작 전까지 새 비밀번호를 몰랐습니다. 로그인이 이미 맞으면 아무것도 바꾸지 않고, 비밀번호가 바뀌었는데 일부 controller만 실행하거나 관리자 로그인이 안 되면 변경 전에 멈춥니다. 관리자가 VIP로 접속할 수 없는 환경은 `afterglow_database_admin_address`에 MariaDB 노드를 지정합니다. / Changing `afterglow_database_password` and running `reconfigure`, `deploy` or `upgrade` now applies it to MariaDB and every running ProxySQL (no restart) before bootstrap; a working login is left alone, and a partial `--limit` run or an unusable administrative login stops before any change. Set `afterglow_database_admin_address` to a MariaDB node when the ProxySQL VIP does not route the administrative account.
- Router 뒤 tenant 네트워크(예: `192.168.0.0/24`)에 있고 floating IP로만 접근되는 GPU VM은 DCGM 등록이 HTTP 502로 실패했고 Prometheus도 수집하지 못했습니다. Afterglow가 도달할 수 없는 tenant 주소로 exporter를 확인했기 때문입니다. 수집 주소는 이제 floating IP가 없는 네트워크의 사설 fixed IPv4, 없으면 floating IPv4, 없으면 fixed 주소 순으로 고릅니다. 등록 502 응답은 `내부 서버 오류` 대신 원인(보안 그룹·exporter 상태)을 보여 줍니다.
- 1.54.6 이후에도 일반 사용자는 NFS 파일 스토리지를 만들 수 없었습니다. Manila는 share type의 `storage_protocol`을 관리자에게만 보여 주므로 일반 사용자 조회에서는 이름으로 프로토콜을 추정하는데, `cephfsnfstype`처럼 이름에 `ceph`와 `nfs`가 모두 있으면 CephFS로 분류했습니다. 그래서 생성 화면은 이 type에 CephFS만 제시했고, NFS 요청은 정책 검사에서 422로 거부됐습니다. 이제 NFS 표지를 먼저 확인합니다. / Members still could not create NFS file storage after 1.54.6: Manila shows `storage_protocol` only to admins, and the name fallback classified `cephfsnfstype` (CephFS via NFS-Ganesha) as CephFS because it checked `ceph` before `nfs`; NFS markers now win.

### Changed

- `https://<afterglow>/install-gpu-monitoring.sh`로 받은 GPU 설치기는 `--afterglow-url` 없이 그 Afterglow에 등록합니다. backend가 설정된 공개 origin(`app.frontend_base_url`)을 기본값으로 넣어 렌더링하고(`GET /api/v1/install/install-gpu-monitoring.sh`) frontend가 같은 경로를 로그인 없이 전달합니다. 우선순위는 `--afterglow-url`, `AFTERGLOW_URL`, 이전 실행이 기억한 URL, 설치기를 제공한 origin입니다. 원본 파일은 `backend/app/data/install-gpu-monitoring.sh`로 옮겼고 cloud-init도 같은 렌더링 결과를 넣습니다.

## [1.54.6] - 2026-12-16 (UTC)

### Fixed

- NFS 파일 스토리지를 만들 수 없었습니다. 화면은 share network가 필요 없는 NFS type(`driver_handles_share_servers=False`, 예: NFS-Ganesha로 내보내는 CephFS)에서 network 없이 요청하는데, 서버는 모든 NFS 요청에 tenant share network를 요구해 422로 거부했습니다. 이제 share network는 `DHSS=True` NFS type에서만 요구합니다. / NFS file storage could not be created: the UI correctly omits a share network for `DHSS=False` NFS types (e.g. CephFS via NFS-Ganesha), but the server required one for every NFS request; it is now required only for `DHSS=True` types.
- 파일 스토리지 생성에서 share type 정책 오류가 500으로 끝났습니다. 프로토콜 정책 밖의 share type은 422, `share_type`을 생략했는데 기본 share type 정책이 설정되지 않은 경우는 503 `file_storage_share_type_policy_unconfigured`, 정책 저장소 장애는 503 `resource_policy_unavailable`로 응답합니다. / Share type policy failures on file storage create returned 500; they now return 422 (type outside the protocol policy) or 503 (`file_storage_share_type_policy_unconfigured`, `resource_policy_unavailable`).

## [1.54.5] - 2026-12-16 (UTC)

### Fixed

- 로그인한 상태에서 없는 주소를 직접 열거나 새로고침하면 오류 화면 대신 첫 화면이 보였습니다. 한 단계 주소(`/zz-missing`)는 랜딩 페이지가, 그보다 깊은 주소(`/dashboard/zz-missing`, `/dashboard/chat/projects/abc`)는 스타일과 동작이 빠진 깨진 화면이 보였습니다. 서버가 로그인 상태의 404를 첫 화면 HTML(200)로 바꿔 보내던 처리를 없애, 이제 HTTP 404와 함께 오류 화면이 보입니다. / Signed-in direct loads of a missing URL showed the landing page, or an unstyled page below the first path segment, because the server replaced authenticated 404s with the home page HTML; the 404 error page is now served as-is.

## [1.54.4] - 2026-12-16 (UTC)

### Changed

- Kolla 배포의 `afterglow-api` HAProxy backend가 `Authorization` 헤더로 컨트롤러를 고릅니다(`balance hdr(Authorization)`, `hash-type consistent`). 같은 로그인 세션의 요청은 같은 컨트롤러로 가서 1.54.0의 짧은 조회 인증 재사용이 더 자주 맞습니다. 헤더가 없는 요청은 이전처럼 고르게 나뉘고, 한 컨트롤러가 빠지면 그 컨트롤러의 세션만 다른 곳으로 옮겨집니다. / The Kolla `afterglow-api` HAProxy backend now hashes on the `Authorization` header with consistent hashing, keeping one login session on one controller; requests without the header stay round robin.

## [1.54.3] - 2026-12-16 (UTC)

### Fixed

- DNS 도구를 불러온 Lumen 채팅이 `provider_failed`로 끝났습니다. `afterglow_dns_zone_create`의 `type` 인자가 값 하나뿐인 `const` 스키마였기 때문입니다. 이 인자를 없애고 항상 primary zone을 만들며, 어떤 도구 스키마에도 `const`가 없는지 확인하는 테스트를 추가했습니다. / Lumen chats that loaded the DNS tools failed with `provider_failed` because `afterglow_dns_zone_create` exposed a single-value `const` schema; the argument is removed (zones are always primary) and a registry test bans `const`.

## [1.54.2] - 2026-12-16 (UTC)

### Fixed

- 1.54.0에서 추가한 MCP 도구 중 Heat 스택 생성(`parameters`가 열린 객체)과 Octavia 생성 5종(이름 패턴에 Python 정규식이 지원하지 않는 `\p{Cc}` 사용)의 입력 스키마를 Lumen이 거부해, Afterglow MCP를 켠 사용자의 채팅에서 `list_available_tools` 전체가 실패했습니다. Heat 파라미터는 `[{"name", "value"}]` 목록으로 바꾸고, 이름 패턴은 제어 문자 범위로 바꿨습니다. 모든 도구 스키마가 닫힌 객체이고 Draft 2020-12로 유효한지 확인하는 테스트를 추가했습니다. / Heat `stack_create` (open `parameters` map) and five Octavia create schemas (`\p{Cc}` patterns) were rejected by Lumen, failing the whole tool catalogue for users with Afterglow MCP enabled; parameters are now a closed `[{name, value}]` list, patterns use explicit control ranges, and a registry test checks every schema is closed and valid Draft 2020-12.

## [1.54.1] - 2026-12-16 (UTC)

### Fixed

- 1.54.0의 조회 인증 재사용이 도메인 로그인 정책을 다시 확인할 때 작업 도메인(`domain_id`)을 넘기지 않아, 재사용된 조회 요청이 503으로 실패했습니다(2026-12-16 18:48–19:10 UTC, 1.53.1로 되돌려 복구). 이제 첫 인증이 정책에 넘긴 값 전체(네이티브 토큰 제외)를 그대로 다시 사용하고, 실제 정책 함수로 이를 확인하는 테스트를 추가했습니다. / 1.54.0's read authentication reuse rechecked the domain login policy without the working domain, so reused reads failed with 503; the reuse now passes the full identity the fresh check used (minus native tokens), verified against the real policy function.

## [1.54.0] - 2026-12-16 (UTC)

### Changed

- 일반 프로젝트 화면의 조회(GET/HEAD) 요청은 같은 로그인 세션·선택 프로젝트·접속 위치의 직전 인증 결과를 같은 API 프로세스에서 3초 동안 다시 씁니다. 페이지가 처음 열릴 때 같은 세션으로 몰리는 조회마다 Keystone 권한을 처음부터 다시 읽던 비용이 줄어듭니다. 변경 요청, 로그인·세션·관리자 경로, 시스템 관리자는 항상 새로 인증합니다. 재사용할 때도 로그아웃·세션 차단·도메인 로그인 정책은 매번 확인하므로 즉시 적용되며, Keystone 역할·프로젝트 멤버십 회수만 조회에 최대 3초 늦게 반영됩니다. / Read requests on ordinary project routes reuse the same session's authentication from the last 3 seconds within one API worker; mutations, auth/admin routes and system administrators always authenticate fresh, and logout, session blocking and domain login policy are rechecked on every reuse.
- MCP(개인 MCP·Lumen 클라우드 도구)에 Keystone(내 계정·프로젝트 문맥, 프로젝트 구성원, 애플리케이션 자격 증명 조회·삭제), Swift(컨테이너·객체), Manila(공유·접근 규칙), Heat(스택·리소스·이벤트), Octavia(로드밸런서·리스너·풀·멤버·헬스 모니터), Designate(zone·레코드) 도구와 Neutron 라우터·플로팅 IP·보안 그룹 생성/삭제·규칙, Nova 크기 변경·콘솔 로그, Glance 이미지 생성·수정·삭제, Cinder 스냅샷·백업 생성 도구를 추가했습니다(68개 → 143개). 모든 도구는 현재 프로젝트 소유 자원만 다루며 비밀값(콘솔 URL, 자격 증명 secret, CephX 키 등)은 반환하지 않습니다. 목록은 [MCP OpenStack 서비스 확장](docs/api/auth.md)을 보세요. / MCP gains Keystone, Swift, Manila, Heat, Octavia and Designate tools plus Neutron routing, Nova resize/console log, Glance image lifecycle and Cinder snapshot/backup creation (68 → 143 tools), owner-checked and secret-free.
- Lumen 채팅에서 클라우드 도구가 요청을 거절하면(예: 서브넷이 연결된 라우터 삭제) 일반 오류 대신 그 이유가 전달됩니다(Lumen 0.6.47 필요). / Lumen now receives a tool's own refusal reason as `400 mcp_tool_refused`.

### Security

- MCP 변경 도구를 브라우저와 같은 검사로 맞췄습니다. `afterglow_vm_interface_attach`로 Waygate 게이트웨이의 provider port를 다른 VM에 붙일 수 있던 문제를 막았고, `afterglow_port_create`/`update`도 Waygate 보안 그룹을 거부합니다. `afterglow_vm_delete`는 브라우저와 같은 정리 순서를 사용해 관리형 파일 스토리지 접근 권한 회수가 확인된 뒤에만 VM을 삭제합니다(이전에는 남은 접근 규칙으로 같은 고정 IP를 받은 다른 VM이 공유를 마운트할 수 있었습니다). `afterglow_vm_create`는 프로젝트에 부여되지 않은 private flavor를 거부하고, 볼륨 연결·해제는 사용 일정 만료 작업 중 거부하며, flavor 조회는 브라우저에서 숨긴 flavor를 보이지 않습니다. / MCP write tools now match browser guards: Waygate provider ports and groups are refused, VM deletion revokes managed storage access first (fail-closed), private flavors require project access, volume attach/detach honour the expiry lease, and hidden flavors stay hidden.

## [1.53.1] - 2026-12-16 (UTC)

### Added

- 오류 화면: 400·401·403·404·408·429·500·502·503·504 등 상태 코드마다 원인과 다음 동작(로그인, 다시 시도, 홈·이전 페이지)을 9개 언어로 안내합니다. 대시보드·관리자·Palimpsest 안에서 난 오류는 메뉴를 유지한 채 표시하고, 예기치 않은 서버·브라우저 오류에는 로그와 대조할 수 있는 참조 코드를 함께 보여 줍니다. 오류 화면 자체를 그릴 수 없을 때 나오던 SvelteKit 기본 “500 Internal Error” 화면도 Afterglow 디자인의 정적 화면으로 바꿨습니다.

SQL migration과 설정 변경은 없습니다.

### Added (English)

- Error pages: each status (400, 401, 403, 404, 408, 429, 500, 502, 503, 504 and the 4xx/5xx defaults) now explains the cause and offers the next step (sign in, try again, home or back) in all nine languages. Errors inside the dashboard, admin and Palimpsest consoles keep the navigation, and unexpected server or browser faults show a reference code that matches the logged error. The bare SvelteKit “500 Internal Error” fallback shown when the error page itself cannot render is replaced by a static Afterglow page.

No SQL migration or configuration change.

## [1.53.0] - 2026-12-16 (UTC)

### Changed

- 채팅 화면은 권한 확인에서 Lumen 정책만 먼저 읽고 입력창을 엽니다. 나머지 서비스(Drover·Waygate·Palimpsest) 정책은 바로 이어서 읽으며, 그동안 해당 서비스 기능은 "확인 중"으로 비활성화될 뿐 거부로 표시되지 않습니다. 권한 API는 `first=<서비스>` 조회를 지원하고 미룬 서비스를 `policy_deferred`로 표시합니다.

### Changed (English)

- The chat page reads only the Lumen policy before enabling the composer; Drover, Waygate and Palimpsest policies are read right after, and their actions stay disabled (never denied) meanwhile. The permissions API accepts `first=<service>` and reports skipped services as `policy_deferred`.

## [1.52.1] - 2026-12-16 (UTC)

### Fixed

- 1.52.0에서 채팅 화면을 연 뒤 30초 안에 메시지를 보내면 진행 중 실행·사용량·대화 목록이 첫 화면 시점 값으로 보일 수 있던 문제를 고쳤습니다. 묶음으로 받은 값 중 실행할 때마다 바뀌는 항목은 더 이상 보관하지 않고, 에이전트와 프로젝트만 잠시 보관합니다. 채팅 실행 시작·취소는 이제 다른 변경 요청처럼 보관된 조회 결과를 모두 지웁니다.

### Fixed (English)

- In 1.52.0, sending a message within 30 s of opening chat could show the first-paint active runs, usage and conversation list. Only agents and workspaces from the bundle stay cached now, and starting or cancelling a chat run clears the scope's cached reads like other mutations.

## [1.52.0] - 2026-12-15 (UTC)

### Changed

- 채팅 화면을 열 때 모델·대화 목록·진행 중 실행·사용량·에이전트·프로젝트 6개 조회를 한 번의 요청(`GET /api/v1/chat/bootstrap`)으로 받습니다. 이전에는 6개 요청이 동시에 나가 각각 권한 확인을 하며 서로를 느리게 했습니다. 묶음 응답이 거부한 항목이나 묶음 요청 자체가 실패하면 그 항목만 기존 경로로 다시 읽습니다. Lumen 0.6.46 이상이 필요합니다.

### Changed (English)

- Opening chat reads models, conversations, active runs, usage, agents and workspaces in one request (`GET /api/v1/chat/bootstrap`) instead of six concurrent ones that each paid a permission check. A section the bundle refuses, or a failed bundle, is read on its own route. Requires Lumen 0.6.46 or later.

## [1.51.0] - 2026-12-16 (UTC)

### Added

- GPU VM 안에서 쓰는 `afterglow-gpu` 명령을 추가했습니다. 설치기를 root로 한 번 실행하면 `/opt/afterglow`에 보관되고 Afterglow 주소를 기억합니다. `afterglow-gpu status`(상태·업데이트 확인), `sudo afterglow-gpu update`(최신 설치기로 교체 후 더 새로운 권장 드라이버와 최신 DCGM으로 업데이트, 드라이버를 낮추지 않음), `reinstall`·`reinstall-monitoring`(재설치), `register`(재등록), `self-update`를 제공합니다.
- 문서의 **Nova → 8. GPU 드라이버·모니터링 설치와 업데이트**에 설치·업데이트·재설치 절차를 9개 언어로 추가했습니다.
- 보안 그룹이 빠진 GPU VM(생성 중 부착 실패, GPU 사양으로 리사이즈, 기능 이전 VM, 다른 클라이언트로 만든 VM)에 Afterglow가 10분마다 `node_exporter`·`dcgm_exporter` 보안 그룹을 다시 붙입니다.

### Fixed

- GPU 예약·상주 VM처럼 계정 cloud-config가 함께 들어가는 VM에서, 사용자 `runcmd`·`write_files`가 GPU 설치기를 덮어써 드라이버와 exporter가 설치되지 않을 수 있던 문제를 고쳤습니다. 관리 cloud-config를 마지막에 이어 붙입니다.
- 관리자 VM 생성이 exporter 보안 그룹을 붙이지 않던 문제와 MCP VM 생성이 GPU 설치기와 보안 그룹을 넣지 않던 문제를 고쳤습니다.
- 이름이 `gpu.`로 시작하지 않는 GPU 사양의 VM도 Prometheus DCGM 수집 대상에 포함합니다.

### Added (English)

- An in-guest `afterglow-gpu` command. One root run of the installer keeps it in `/opt/afterglow` and remembers the Afterglow URL. `afterglow-gpu status` checks state and updates; `sudo afterglow-gpu update` replaces the installer with the newest copy, installs a newer recommended driver (never downgrades) and the newest DCGM; `reinstall`/`reinstall-monitoring` reinstall; `register` re-registers; `self-update` only replaces the installer.
- Docs: **Nova → 8. Install and update the GPU driver and monitoring** in all nine languages.
- Every 10 minutes Afterglow re-attaches the `node_exporter`/`dcgm_exporter` security groups to GPU VMs that lack them (failed attach, resized onto a GPU flavor, pre-feature VMs, VMs created by other clients).

### Fixed (English)

- On VMs whose access cloud-config is merged with the managed one (GPU reservation and resident VMs), a custom `runcmd`/`write_files` could drop the GPU installer. The managed cloud-config is now appended last.
- Admin VM creation now attaches the exporter security groups, and MCP VM creation adds the GPU installer and the groups.
- GPU flavors whose names do not start with `gpu.` are now scraped for DCGM metrics.

## [1.50.0] - 2026-12-15 (UTC)

### Changed

- 대시보드 첫 화면(채팅 포함)에서 꼭 필요하지 않은 읽기를 프로젝트 권한 확인이 끝날 때까지(최대 4초) 미룹니다. 공지 배지·프로필 이미지·튜토리얼 상태·사용 예약 알림에 더해 프로젝트 목록 재검증·프로젝트 관리 권한 조회·사용 기록 전송도 대상입니다. 이전에는 세션 확인 직후 권한 조회와 같은 순간에 나가 서로를 느리게 했습니다.

### Fixed

- MariaDB 가상 IP가 다른 컨트롤러로 옮겨 간 뒤 끊긴 DB 연결이 응답 없이 계속 기다리던 문제를 고쳤습니다. 이런 요청이 계정 변경 잠금을 쥔 채 멈춰, 새 사용자의 첫 로그인이 16초 기다린 뒤 409로 실패했습니다. 이제 응답 없는 DB 연결은 30초 안에 끊깁니다.

### Changed (English)

- Dashboard pages, chat included, defer non-essential reads until the page's project permission read settles (at most 4 s): announcement badge, profile image, tour status, usage reminders, plus project-list revalidation, project-capability reads and interaction-telemetry flushes. They previously fired with the permission read right after the session check and slowed it down.

### Fixed (English)

- A database connection left on a dead peer after the MariaDB virtual IP moved no longer hangs forever. Such a request held the account-change lock, so a new user's first login waited 16 s and failed with 409. Unresponsive database connections now fail within 30 s.

### Fixed

- 플레이버 composer와 생성 가능 용량 평가의 운영자 세션이 새 Keystone 비밀번호 로그인(약 400 ms)을 하던 것을, 모든 인증이 이미 갱신하는 같은 서비스 토큰을 쓰도록 바꿨습니다. 서비스 자격과 admin 프로젝트 범위는 같고, 워커마다 첫 평가가 읽기 전에 직렬로 치르던 비용이 사라집니다(컨테이너 첫 평가 중앙값 817 → 414 ms, 판정 결과 동일). 거부된 토큰은 한 번 갱신해 다시 시도합니다. DB 영향 없음.
- 리사이즈 마법사의 플레이버 composer(`/api/v1/flavors/composer-options?instance_id=`)가 대상 인스턴스를 해석하는 데 약 0.9초를 직렬로 쓰던 것을 줄였습니다. 서버가 Nova의 flavor 스냅샷을 가지고 있으면(운영 서버 63대 모두) 프로젝트 플레이버 카탈로그를 읽지 않고, 이 해석을 정책·디렉터리·probe 계산과 겹쳐 평가 직전에만 기다립니다. 외래·없는·리사이즈 불가 인스턴스는 이전과 같은 오류(404/409)로 실패하고, 응답은 대상 확인이 끝난 뒤에만 나갑니다. 요청 로그에 `ms_resize_wait`가 추가됩니다. DB 영향 없음.

### Fixed (English)

- The operator session behind the flavor composer and the create-capacity evaluation did a new Keystone password login (about 400 ms); it now uses the same service token every authentication already renews. Same service credential and admin-project scope; the cost that the first evaluation on each worker paid serially before any read is gone (container first evaluation median 817 -> 414 ms, identical verdicts). A rejected token is renewed once and retried. No database impact.
- The resize wizard's flavor composer (`/api/v1/flavors/composer-options?instance_id=`) spent about 0.9 s resolving the target instance before any other work. When the server carries Nova's flavor snapshot (all 63 production servers do) the project flavor catalog is no longer read, and the resolution overlaps the policy, directory and probe work and is awaited only right before the evaluation. A foreign, missing or non-resizable instance still fails with the same error (404/409), and no response is sent before the target is confirmed. The request log gains `ms_resize_wait`. No database impact.

## [1.49.0] - 2026-12-15 (UTC)

### Changed

- 오디오 Studio에서 `텍스트 → 음성`, `음성 → 텍스트`, `실시간 음성` 탭을 없앴습니다. 음성 모델 선택 하나에 음성 합성·음성 인식·실시간 음성 모델이 모두 나오고(각 항목 뒤에 종류 표시), 고른 모델에 맞는 작업 화면이 바로 열립니다. 녹음 중이거나 실시간 세션이 진행 중이면 모델을 바꿀 수 없습니다. 기존 `/dashboard/chat/audio?mode=realtime` 주소는 실시간 모델을 미리 선택합니다.

### Changed (English)

- Audio Studio drops its `Text → Speech`, `Speech → Text` and `Realtime voice` tabs. One voice-model picker lists every speech, transcription and realtime model (each option names its kind), and choosing a model opens its workspace. The picker locks while recording or during a live realtime session. `/dashboard/chat/audio?mode=realtime` still preselects a realtime model.

## [1.48.0] - 2026-12-14 (UTC)

### Changed

- 채팅을 포함한 대시보드 첫 화면이 프로젝트 권한을 더 빨리 확인합니다. 권한 조회는 서비스(Lumen·Drover·Waygate·Palimpsest)마다 최대 2.5초만 기다리고, 늦은 서비스는 잠시 "확인 중"으로 두었다가 그 서비스만 다시 읽어 합칩니다. 그동안 운영에서 Waygate 정책 조회가 1.4초, 가끔 9.8초까지 걸려 채팅 입력이 그만큼 막혔습니다. 프로젝트 역할 조회와 서비스 정책 조회도 동시에 진행합니다.
- 공지 배지, 프로필 이미지, 튜토리얼 상태, 사용 예약 알림은 화면의 권한 조회가 끝난 뒤(최대 4초) 읽습니다. 첫 화면에서 동시에 나가는 인증 요청이 줄어 각 요청이 덜 느려집니다.

### Changed (English)

- Dashboard pages, chat included, confirm project permissions sooner. The permission snapshot waits at most 2.5 s per native service (Lumen, Drover, Waygate, Palimpsest); a late service shows as "checking" and is read again on its own. In production the Waygate policy read took 1.4 s and sometimes 9.8 s, holding the chat composer that long. The project role read and the service policy reads now run concurrently.
- Announcement badge, profile image, tour status and usage reminders load after the page's permission read (at most 4 s), so fewer authenticated requests compete during the first paint.

## [1.47.0] - 2026-12-14 (UTC)

### Changed

- 오디오 Studio가 GPT·Gemini 음성 모델을 한 화면에서 보여 줍니다. `텍스트 → 음성`, `음성 → 텍스트` 탭 옆에 `실시간 음성` 탭을 추가해 realtime API로 동작하는 모델(대화·실시간 전사·번역)을 따로 떨어진 "실시간 음성·전사" 화면 대신 같은 Studio에서 선택하고 사용합니다. 실시간 세션 연결 중과 마이크 녹음 중에는 탭이 고정됩니다. 예전 `/dashboard/chat/realtime` 주소는 `/dashboard/chat/audio?mode=realtime`으로 이동합니다.

### Changed (English)

- Audio Studio shows GPT and Gemini voice models on one page. A new `Realtime voice` tab next to `Text → Speech` and `Speech → Text` lists the realtime-API models (conversation, live transcription, translation), replacing the separate "Realtime voice & transcription" page. Tabs stay fixed while a realtime session or microphone recording is active. The old `/dashboard/chat/realtime` address redirects to `/dashboard/chat/audio?mode=realtime`.

## [1.46.2] - 2026-12-14 (UTC)

### Added

- Kolla 운영 도구 `haproxy_cert_sync.py`와 systemd timer·certbot deploy hook을 추가했다. certbot이 외부 인증서(`*.dmslab.re.kr`)를 갱신하면 세 컨트롤러 HAProxy를 컨테이너 재시작 없이 graceful reload해 적용하고, 각 노드와 VIP에서 serial을 확인한다. 만료 14일 안쪽 인증서는 실패로 표시한다.

### Added (English)

- Kolla operator tool `haproxy_cert_sync.py` with a systemd timer and certbot deploy hook. When certbot renews the external certificate (`*.dmslab.re.kr`), it applies it to every controller HAProxy with a graceful reload instead of a container restart and checks the serial on each node and through the VIP. A certificate within 14 days of expiry fails the run.

### Fixed

- 플레이버 composer(`/api/v1/flavors/composer-options`)와 인증의 직렬 읽기를 더 줄였습니다. (1) 풀 디렉터리(`ms_directory`, 약 250 ms)가 도메인별 project 목록을 하나씩 읽던 것을 최대 4개 동시에 읽습니다(검증·실패 보고 순서는 그대로). (2) 호스트 capacity의 shape 읽기가 14개를 8개씩 두 번에 읽던 것을 한 번에 읽습니다. (3) 인증 선읽기가 Default project의 manager 증명에 필요한 그룹·구성원·manager 사용자 읽기까지 미리 읽어, 선읽기 뒤 순차 판정이 하는 네이티브 호출이 6회에서 0회가 됩니다. 판정 순서·오류 우선순위·fail-closed는 같고 요청 간 공유 cache는 없습니다. 운영 c2 컨테이너에서 composer 옵션 중앙값 760 → 635 ms, 일반 member 인증 체인 312 → 220 ms입니다. DB 영향 없음.

### Fixed (English)

- Fewer serial reads in the flavor composer (`/api/v1/flavors/composer-options`) and in authentication. (1) The pool directory read (`ms_directory`, about 250 ms) listed the projects of each domain one after another; it now lists up to four at a time (validation and failure reporting keep their order). (2) The host-capacity shape reads (14 of them) ran eight at a time in two rounds; they now run in one. (3) The authentication prefetch now also reads the groups, their members and the manager users behind the Default project's manager proof, so the ordered pass makes no native call of its own after it (6 calls before). Judgement order, error precedence and fail-closed behaviour are unchanged and nothing is shared across requests. In a production c2 container the composer options median went 760 -> 635 ms and an ordinary member's authentication chain 312 -> 220 ms. No database impact.

## [1.46.1] - 2026-12-14 (UTC)

### Fixed

- `/api/v1/flavors/composer-options`·`/api/v1/flavors`의 호스트 capacity 평가가 Nova 사실(os-services, os-aggregates, hypervisors)을 하나씩 읽고 그다음 Placement를 읽던 것을 겹쳐 읽도록 줄였습니다. Nova 세 읽기를 동시에 실행하고, 이 Nova 읽기를 Placement provider roots·shape 읽기와 동시에 진행합니다. 판정 결과는 같고 실패·비정상 응답도 이전 직렬 순서의 첫 오류로 보고됩니다. 운영 컨테이너에서 전체 카탈로그(295 flavor) 평가가 중앙값 567 ms → 348 ms입니다. 요청 로그에 `ms_capacity_session`·`ms_capacity_roots`·`ms_capacity_shapes`·`ms_capacity_facts`·`ms_capacity_inventories`가 추가됩니다(로그 단계 상한 24 → 32). DB 영향 없음.

### Fixed (English)

- Host-capacity evaluation behind `/api/v1/flavors/composer-options` and `/api/v1/flavors` read the Nova facts (os-services, os-aggregates, hypervisors) one by one and only then Placement. The three Nova reads now run concurrently and overlap the Placement provider-roots and shape reads. Verdicts are unchanged, and a failed or malformed response is still reported as the first error in the old serial order. In a production container a full-catalog (295 flavors) evaluation went from a median of 567 ms to 348 ms. The request log gains `ms_capacity_session`, `ms_capacity_roots`, `ms_capacity_shapes`, `ms_capacity_facts` and `ms_capacity_inventories` (phase cap 24 -> 32). No database impact.

### Notes

- 이 릴리스에는 `1.45.0`(모델 이름 수정)과 `1.46.0`(컴팩트 키 풀) 프런트엔드 변경이 이미 `dev`에 포함되어 함께 배포됩니다. 백엔드 API·DB 변경은 없습니다.
- This release also carries the already released `1.45.0` (model rename) and `1.46.0` (compact key pool) frontend changes that were on `dev`; they have no backend API or database change.

## [1.46.0] - 2026-12-14 (UTC)

### Changed

- 관리자 **API 키 풀 관리**를 간결하게 바꿨습니다. 맨 위에서 선택 정책(우선순위·가중치·지정)을 고르고, 계정별 키 목록에서 키 앞부분(최대 10자, 나머지 마스킹), 상태, 이번 달 사용량, 최근 사용, 순서를 한 줄로 봅니다. 순서는 위·아래 버튼으로 바꾸고, 가중치 정책에서는 가중치를 바로 입력합니다. 허용 모델·작업, 만료, 대기, 엔드포인트, 중계 이력 같은 세부 항목은 "상세"와 편집 창으로 옮겼습니다. 키 앞부분 표시는 Lumen 0.6.41 이상이 필요합니다.

### Changed (English)

- The admin **API key pool** is compact: choose the selection policy (priority, weighted, explicit) at the top; each account lists its keys with a masked key prefix (up to 10 characters), status, this month's usage, last use and order on one row. Reorder with up/down buttons and edit weights inline under the weighted policy. Allowed models and tasks, expiry, cooldown, endpoint and relay history move to "Details" and the edit dialog. Key prefixes need Lumen 0.6.41 or newer.

## [1.45.0] - 2026-12-14 (UTC)

### Added

- 관리자 **모델 목록**의 각 모델에 **이름 수정**을 추가했습니다. 목록과 채팅 모델 선택에 보이는 표시 이름을 바꿀 수 있고, 비우면 API ID를 그대로 표시합니다. 최대 150자이며 Lumen 모델 설정의 `display_name`만 바꿉니다. DB 영향 없음.

### Added (English)

- Each model in the admin **model list** has **Edit name**. It changes the display name shown in the list and the chat model picker; leaving it empty shows the API ID. Up to 150 characters; only the Lumen model's `display_name` changes. No database impact.

## [1.44.4] - 2026-12-13 (UTC)

### Added

- Palimpsest **Build & Run**에서 완료되었거나 실패한 이미지 잡을 삭제할 수 있다. 작업 이름이 중복될 수 있으므로 작업 ID를 입력해 확인한다. Hub가 잡과 그 잡이 만든 게시 이미지 메타데이터를 지우고, 공유될 수 있는 레이어 바이트는 남긴다. VM 등에서 참조 중인 잡은 Hub가 `409`로 거부하며 행은 유지된다. Palimpsest Hub 0.3.47 이상이 필요하다.

### Added (English)

- Palimpsest **Build & Run** can delete completed or failed image jobs. Confirmation requires typing the job ID because names may repeat. Hub removes the job and the published image metadata it created and keeps layer bytes that other images may share. Hub refuses jobs still referenced by a VM or similar with `409`, and the row stays. Requires Palimpsest Hub 0.3.47 or newer.

### Changed

- 인증 체인의 독립적인 Keystone 읽기(사용자, 도메인, Default 프로젝트, 역할 카탈로그, 시스템 권한, 그룹, role assignments)를 같은 요청 안에서 동시에 선읽기합니다. 같은 워커에서 동시 인증이 2건 이하일 때만 동작하며 인증 체인이 약 30~45% 짧아집니다(컨테이너 645→441 ms, 동시 2건 775→418 ms). 순차 판정과 오류 우선순위, fail-closed 동작, 요청 간 cache 없음은 그대로이고 호출자가 고른 프로젝트는 선읽기하지 않습니다. 동시 인증이 많으면(Keystone이 초당 약 150회에서 포화) 자동으로 기존 경로를 씁니다.
- 요청 로그에 `ms_auth_warm`, `ms_native_wait`(worker thread 대기), `ms_native_exec`(SDK 호출 실행)를 추가했습니다. DB 영향 없음.

### Changed (English)

- Independent Keystone reads of the authentication chain (user, domain, Default project, role catalog, system grants, groups, role assignments) are now prefetched concurrently within the same request, only while the worker has at most two authentications in flight. The chain gets 30-45% shorter (645 -> 441 ms in a container, 775 -> 418 ms with two at once). The ordered checks, error precedence, fail-closed behaviour and the absence of cross-request caching are unchanged, and a project chosen by the caller is never prefetched. With more concurrent authentications (Keystone saturates near 150 reads per second) the previous path is used automatically.
- The request log line gains `ms_auth_warm`, `ms_native_wait` (waiting for a worker thread) and `ms_native_exec` (running the SDK call). No database impact.

## [1.44.3] - 2026-12-13 (UTC)

### Added

- 요청 완료 로그 줄에 단계별 소요 시간(`ms_auth`, `ms_conn`, composer-options의 `ms_resize`·`ms_options`·`ms_pool`·`ms_quota`·`ms_capacity_wait` 등)을 밀리초 숫자로 추가했습니다. 느린 요청에서 인증, 연결, 핸들러 단계, 큐잉·이벤트 루프 경합을 프로파일러 없이 나눠 볼 수 있습니다. 호출자·URL·payload는 기록하지 않습니다. 동작 변경과 DB 영향은 없습니다.

### Added (English)

- The request-completion log line now carries per-phase durations in milliseconds (`ms_auth`, `ms_conn`, and for composer-options `ms_resize`, `ms_options`, `ms_pool`, `ms_quota`, `ms_capacity_wait` and more), so one slow request can be split into authentication, connection, handler stages and queueing or event-loop contention without a profiler. Nothing about the caller, URL or payload is recorded. No behaviour or database change.

## [1.44.2] - 2026-12-13 (UTC)

### Fixed

- `/api/v1/flavors/composer-options`가 4.7~5.2초 걸리던 문제를 줄임: 호스트 capacity 평가가 flavor shape별 Placement `allocation_candidates`(14회)와 provider inventories를 순차로 읽던 것을 최대 8개 스레드로 동시에 읽고(14회 질의 1,060 ms → 162 ms), pool snapshot·quota 읽기와 겹쳐 실행합니다. 판정 로직과 결과는 같고, 실패한 shape는 첫 flavor에서 같은 원인으로 보고되며 단일 flavor 생성 검사는 기존 순차 경로를 유지합니다. 컨테이너 재현에서 평가 시간 약 3.0초 → 약 1.0초. DB 영향 없음.

### Fixed (English)

- `/api/v1/flavors/composer-options` took 4.7-5.2 s. Host-capacity evaluation read each flavor shape's Placement `allocation_candidates` (14 calls) and the provider inventories one after another; it now reads them with up to 8 threads (14 queries: 1,060 ms -> 162 ms) and overlaps that with the pool snapshot and quota reads. Verdicts and results are unchanged; a failed shape is still reported by its first flavor with the same cause, and a single-flavor create check keeps the serial path. About 3.0 s -> 1.0 s per evaluation in a container reproduction. No database impact.

### Changed

- Palimpsest는 별도 서비스 role 없이 프로젝트의 표준 role(`reader`·`member`·`manager`)만으로 사용합니다. 프로젝트 멤버로 추가하면 패키지·Hub·빌드 및 실행을 쓸 수 있고, 안내 문서의 옛 `palimpsest_*` role 설명을 정리했습니다.
- Palimpsest uses only standard project roles (`reader`, `member`, `manager`); no separate service role is needed. Adding someone as a project member gives access to packages, Hub and Build & Run, and the guide no longer describes the retired `palimpsest_*` roles.
- 대시보드에서 Palimpsest 연동이 꺼져 있으면 탭마다 "권한이 없습니다"를 보여 주던 대신 연동이 꺼져 있다는 안내 하나를 표시합니다. 권한 API는 꺼진 연동을 `service_permission_errors`의 `service_disabled`로 알립니다.
- When the Palimpsest integration is turned off on the dashboard, the workspace shows one "integration is off" notice instead of a "no permission" message on every tab. The permissions API reports disabled integrations as `service_disabled` in `service_permission_errors`.
- Kolla: `afterglow_service_palimpsest_enabled`의 기본값이 `enable_palimpsest`를 따릅니다. Palimpsest를 배포하면 대시보드 연동도 켜지며, 끄려면 `false`를 명시합니다. / Kolla: `afterglow_service_palimpsest_enabled` now defaults to `enable_palimpsest`; set `false` explicitly to keep the integration hidden.

## [1.44.1] - 2026-12-13 (UTC)

### Fixed

- `/api/v1/flavors`·`/flavors/composer-options`·`/flavors/compositions`가 3~9초 걸리고 워커를 붙잡던 문제를 줄임: flavor 목록·가시성 조회를 SDK Resource 대신 plain JSON으로 읽어 요청당 CPU ~450 ms를 ~10 ms로 낮추고(SDK 경로와 결과 동일, 응답이 비정상이거나 ACL 검사 연결이면 기존 SDK 경로), compute pool operator 읽기가 연결마다 Keystone password login(~340 ms)을 하지 않고 공유 service token을 쓰게 함(composer evaluation 5회 → 0회, 약 3.55초 → 2.97초). 거절된 공유 token(401)은 즉시 버림. Nova가 `max_limit`에서 목록을 잘라 `next` 링크를 주면 SDK 경로로 되돌아가 누락이 없음. DB 영향 없음. 검증: 백엔드 unit 전체, contract, functional, 실데이터 295개 flavor 결과 동일성, c2 컨테이너 전후 측정.

### Fixed (English)

- `/api/v1/flavors`, `/flavors/composer-options` and `/flavors/compositions` took 3–9 s and held a worker. Flavor listing and visibility now read plain JSON instead of building an SDK Resource per flavor (CPU per request ~450 ms → ~10 ms, identical results; an irregular response or an ACL-checked connection still uses the SDK path), and compute-pool operator reads reuse the shared service token instead of a ~340 ms Keystone password login per connection (composer evaluation 5 → 0 logins, about 3.55 s → 2.97 s). A rejected shared token (401) is dropped immediately. When Nova truncates the listing at `max_limit` and returns a `next` link, the SDK path takes over so no flavor is dropped. No database impact. Verified by the full backend unit run, contract and functional layers, result equality on 295 real flavors, and before/after measurements in the c2 container.

## [1.44.0] - 2026-12-13 (UTC)

### Changed

- 이미지 스튜디오를 대시보드로 개편: 상단 프롬프트 카드 오른쪽에 모델·크기·품질·개수·스타일·고급 설정을 작게 모으고, 생성 결과를 바로 아래에 모델·토큰·비용과 함께 표시합니다. 아래 갤러리에서 조직에 공유된 이미지와 내 이미지를 무한 스크롤로 보고, 각 이미지의 프롬프트·옵션·모델·토큰·비용을 확인할 수 있습니다. 내 이미지는 공유 여부를 직접 켜고 끕니다(기본 꺼짐).
- 모델 목록과 설정값을 사용자·프로젝트별로 캐시해 즉시 표시하고 백그라운드에서 병렬로 새로 고칩니다.
- AI 채팅에서 "그려줘" 같은 요청에 모델이 `generate_image` 도구로 이미지를 만들고 대화에 표시합니다.

Lumen 0.6.33(migration 047)이 필요합니다. / Requires Lumen 0.6.33.

## [1.43.3] - 2026-12-13 (UTC)

### Added

- Palimpsest의 **빌드 및 실행** 탭에서 Docker Hub 이미지 가져오기, Dockerfile/Git 빌드, 잡 상태 확인 및 Hub VM의 두 단계 시작·수명 주기 제어를 제공합니다. 기존 레이어 API와 패키지 키 권한은 유지합니다.
- Palimpsest **Build & Run** adds Docker Hub imports, Dockerfile and pinned Git builds, job status, and two-phase Hub VM start and lifecycle controls. Legacy layer APIs and package-key permissions are unchanged.
- 가져오는 이미지의 기본 공개 범위는 `internal`입니다. Hub 무료 등급은 사용자당 private 이미지를 2개까지만 허용해 초과 시 `image_count_limit`로 실패하기 때문입니다. 가져올 수 있는 저장소는 운영자의 Hub 이미지 정책(허용 저장소 목록)이 정합니다.
- Imported images default to the `internal` audience, because the Hub free tier allows only two private images per user and fails with `image_count_limit` beyond that. The operator's Hub image policy (repository allowlist) decides which repositories can be imported.

SQL migration과 설정 변경은 없습니다. / No SQL migration or configuration change.

## [1.43.2] - 2026-12-13 (UTC)

### Fixed

- 호스트 상태 수집: 수집 lease를 가진 백엔드 worker의 요청이 10초마다 100~200ms 느려지던 문제를 줄였습니다. 읽는 시계열은 직접 파싱하고(특이한 줄은 기존 파서로 처리), 일반 크기의 exporter 본문은 스레드 없이 하나씩 파싱하며, 직전에 게시한 상태를 다음 기준으로 재사용하고 게시용 JSON을 호스트별로 나눠 만듭니다. 실제 운영 exporter 본문 6개에서 결과가 이전과 같고, 수집 주기 중 요청 지연 p90이 약 130ms에서 50~66ms로 줄었습니다.
- Host health collector: cut the 100-200 ms slowdown that the lease-owning backend worker's requests saw every 10 s. Plain series lines are parsed directly (unusual lines still use the previous parser), typical exporter bodies are parsed one at a time without a thread, the last published state is reused as the next baseline, and the published JSON is built per host. Results are identical on six production exporter bodies, and request latency during a collection cycle dropped from about 130 ms to 50-66 ms at p90.

## [1.43.1] - 2026-12-13 (UTC)

### Added

- 채팅 설정 → 스킬: **스킬 디렉터리**에서 skills.sh를 검색하거나 `npx skills add owner/repo --skill name`·`owner/repo`·GitHub·skills.sh URL을 붙여 넣어 스킬을 찾고, `SKILL.md` 지침을 미리 본 뒤 확인해야 비공개 스킬로 가져옵니다(관리자는 전역 스킬로 가져오기 가능). 지침 텍스트만 가져오고 스크립트·리소스는 가져오지 않으며, 가져온 스킬에는 출처 배지가 붙고 기존 켜기/끄기·수정·삭제를 그대로 씁니다. 도구(MCP)는 기존 MCP 탭의 카탈로그를 씁니다.

1.43.0은 1.42.4보다 앞선 기준으로 만들어져 롤아웃하지 않고, 1.42.4를 포함한 이 릴리스로 배포합니다. Lumen 0.6.31(migration 046)이 필요합니다. 이전 Lumen이면 디렉터리 진입점이 숨겨지거나 오류를 표시합니다. / Requires Lumen 0.6.31 (migration 046); with older Lumen the directory entry is hidden or shows an error.

## [1.42.4] - 2026-12-13 (UTC)

### Fixed

- 호스트 상태 수집: 10초마다 모든 node exporter 본문을 동시에 순수 Python으로 파싱해 수집 lease를 가진 백엔드 worker의 이벤트 루프가 약 1초씩 멈추던 문제를 수정했습니다. 읽는 시계열만 파싱하고 파싱은 한 번에 하나씩 실행해 본문당 56ms→10ms, 32개 호스트 기준 루프 지연 2,355ms→10ms로 줄었습니다. 이 정지로 같은 worker의 `/api/v1/monitoring/traffic/events`가 503을 반환하던 문제도 함께 해소됩니다.
- Host health collector: stop parsing every node-exporter body concurrently in pure Python, which froze the lease-owning backend worker's event loop for ~1 s every 10 s. Only the series that are read are parsed and parses run one at a time (56 ms → 10 ms per body; event-loop lag 2,355 ms → 10 ms for 32 hosts), which also ends the resulting `/api/v1/monitoring/traffic/events` 503s on that worker.

## [1.42.3] - 2026-12-13 (UTC)

### Fixed

- 링크를 눌러 문서를 통째로 다시 받을 때 일부 페이지(`/dashboard/chat`, `/dashboard/compute/instances`, `/dashboard/network/topology`, `/admin/topology` 등 8개)가 "502 Bad Gateway — The server returned an invalid or incomplete response."로 열리지 않던 문제를 고쳤습니다. 페이지가 커지면서 응답 헤더(SvelteKit의 `Link` preload 목록, 최대 약 14.8KB)가 인그레스 HAProxy의 헤더 한도(약 15KB)를 넘었기 때문입니다. 같은 preload 힌트는 HTML `<head>`에 이미 있어 이 헤더를 제거했고, 페이지가 더 커져도 같은 문제가 생기지 않습니다.
- Some pages (`/dashboard/chat`, `/dashboard/compute/instances`, `/dashboard/network/topology`, `/admin/topology` and four more) failed to open on a full document load with "502 Bad Gateway — The server returned an invalid or incomplete response." As pages grew, their response header (SvelteKit's `Link` preload list, up to about 14.8 KB) exceeded the ingress HAProxy's header limit (about 15 KB). The same preload hints are already in the HTML `<head>`, so the header is removed, and larger pages can no longer hit this.

### Deprecated / Removed

- 없음.
- None.

## [1.42.2] - 2026-12-13 (UTC)

### Fixed

- GPU 모니터링: 공용(provider) 네트워크와 내부 네트워크에 함께 붙은 VM은 Prometheus가 공용 주소로 수집하려다 실패했습니다. 이제 내부(사설) IPv4를 우선 사용합니다. 설치기 자가 등록도 같은 주소로 확인합니다.
- GPU monitoring: VMs attached to both a public provider network and an internal network were scraped on the public address and failed; discovery now prefers the private IPv4, and installer self-registration probes the same address.

### Changed

- Prometheus service discovery 라벨 `gpu`를 `gpu_flavor`로 바꿨습니다. 이전 라벨이 DCGM의 GPU 번호 라벨(`gpu`)을 덮어써 GPU별 구분이 사라졌습니다.
- The service discovery label `gpu` is renamed to `gpu_flavor`; it overwrote DCGM's per-device `gpu` index label.

### Deprecated / Removed

- SD 라벨 `gpu`(→ `gpu_flavor`). 이 라벨로 필터링하던 외부 쿼리는 바꿔야 합니다.
- SD label `gpu` (now `gpu_flavor`); external queries filtering on it must be updated.

### DB

- Afterglow migration 없음. / No Afterglow migration.

## [1.42.1] - 2026-12-13 (UTC)

### Fixed

- GPU 모니터링: `DCGM_FI_DEV_FB_RESERVED`를 보고하지 않는 GPU·exporter(예: GTX 1080 Ti)에서 VRAM 사용률이 비어 있던 문제를 고쳤습니다. 이 값이 없으면 0으로 계산합니다(인스턴스 메트릭 API와 GPU Grafana 대시보드).
- GPU monitoring: VRAM usage was empty on GPUs/exporters that do not report `DCGM_FI_DEV_FB_RESERVED` (for example GTX 1080 Ti); it is now treated as zero in the instance metrics API and the GPU Grafana dashboard.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration 없음. / No Afterglow migration.

## [1.42.0] - 2026-12-13 (UTC)

### Added

- GPU 인스턴스: 생성할 때 Afterglow가 정식 GPU 설치기(`install-gpu-monitoring.sh`)를 함께 넣어 실행합니다. 동작하는 NVIDIA 드라이버가 없으면 Ubuntu 권장 드라이버를 설치하고(필요하면 재부팅 후 이어서 진행), DCGM 4 exporter를 설치한 뒤 Afterglow 모니터링에 인스턴스를 등록합니다. 설치 로그는 VM의 `/var/log/afterglow-gpu-install.log`입니다.
- GPU instances: new GPU VMs now run the canonical GPU installer (`install-gpu-monitoring.sh`) at creation. It installs the Ubuntu-recommended NVIDIA driver when no working driver exists (rebooting and resuming when needed), installs the DCGM 4 exporter and registers the instance with Afterglow monitoring. The log is `/var/log/afterglow-gpu-install.log` in the VM.
- GPU 예약: 예약 상세의 접속 정보에 인스턴스의 내부 IP(NIC 고정 IP)를 표시합니다.
- GPU reservations: the booking access details show the instance's internal (NIC fixed) IP.

### Fixed

- GPU 인스턴스: 이전 cloud-init이 DCGM 3 패키지를 설치하려다 DCGM 4가 들어 있는 이미지에서 실패하던 문제를 고쳤습니다.
- GPU instances: the previous cloud-init tried to install DCGM 3 packages and failed on images that already ship DCGM 4.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration `119_gpu_fixed_ip`(추가형: `gpu_reservations.fixed_ip`, `gpu_resident_instances.fixed_ip`). / Additive migration `119_gpu_fixed_ip`.

## [1.41.0] - 2026-12-12 (UTC)

### Added

- GPU 예약: 상주 인스턴스를 **새 인스턴스 만들기**(Afterglow가 생성·관리)와 **기존 인스턴스 연결**(같은 도메인의 기존 OpenStack GPU 인스턴스에 예약 일정만 적용) 두 방식으로 추가할 수 있습니다. 연결한 인스턴스는 제거해도 연결만 해제됩니다.
- GPU reservations: resident instances can be added as **Create new instance** (created and managed by Afterglow) or **Link existing instance** (an existing OpenStack GPU instance in the same domain; only the schedule is applied). Removing a linked instance only unlinks it.

- 도메인 IAM: 사용자 관리에서 manager가 사용자의 기본 등급(reader·member·manager)을 바꿀 수 있습니다. manager 등급의 부여·회수·변경은 도메인마다 한 명인 **owner**만 할 수 있고, owner는 현재 manager 중 한 명에게 소유권을 이전하면 owner 권한을 잃고 manager로 남습니다. owner는 이전 전에는 등급 변경·비활성화·삭제·도메인에서 내보내기가 차단됩니다. 새 도메인의 생성자는 owner가 되며, 기존 도메인은 시스템 관리자가 `PUT /api/v1/admin/domains/{domain_id}/owner`로 owner를 지정해야 manager 등급을 바꿀 수 있습니다(`118_domain_owners.sql`, 추가 전용).

### Changed

- GPU 예약: 예약 계정과 SSH 키를 인스턴스 메타데이터 대신 Afterglow가 SSH로 직접 등록·회수합니다. 메타데이터 서비스가 없는 네트워크에서도 동작합니다. 관리용 계정(`agm_…`)과 SSH 키는 도메인마다 따로 만들어지고, 공개 키와 계정 이름은 매니저 화면에 표시됩니다.
- GPU reservations: booking accounts and SSH keys are now installed and revoked by Afterglow over SSH instead of instance metadata, so they work on networks without a metadata service. The management account (`agm_…`) and SSH key are created separately for each domain; managers see the public key and account name.

- 로그인 세션: access 토큰은 1시간이고 refresh 토큰이 사용할 때마다 세션을 7일 연장합니다. 최초 로그인부터 최대 30일까지 유지됩니다(이전에는 최초 로그인부터 7일 고정). Refresh 토큰은 이제 JavaScript가 읽을 수 없는 HttpOnly cookie에만 저장되고 응답 본문의 `refresh_token`은 `null`입니다. 같은 브라우저의 탭은 하나의 세션을 공유하므로 새 탭이나 브라우저 재시작 뒤에도 다시 로그인하지 않으며, 한 탭의 프로젝트·도메인 전환이 다른 탭에도 반영됩니다. 배포 직후 기존 세션은 한 번 재로그인이 필요합니다. 30일 유지는 Keystone token 수명·Fernet key 보존(30일) 운영 반영이 함께 있어야 합니다. Refresh는 설정된 frontend 주소(`frontend_base_url`)와 같은 Origin에서 온 요청만 받습니다.
- Login session: access tokens last 1 hour and each refresh extends the session by 7 days, up to 30 days from the original login (previously a fixed 7 days). The refresh token now lives only in an HttpOnly cookie, and the response body's `refresh_token` is `null`. All tabs of a browser share one session, so new tabs and browser restarts stay signed in, and a project or domain switch in one tab applies to the others. Existing sessions need one re-login after deployment. Holding 30 days also requires rolling out a 30-day Keystone token lifetime and Fernet key retention. Refresh is accepted only from the configured frontend origin (`frontend_base_url`).
- 도메인 IAM 표: 로딩 중에도 표 헤더를 가장 위에 두고 로딩 표시를 헤더 바로 아래에 보여 줍니다(사용자·그룹·그룹 멤버·프로젝트·프로젝트 멤버·초대·복구 표). 로그인 방법 표와 관리자·대시보드의 다른 표는 이번에 바꾸지 않았습니다.

### Fixed

- GPU 예약: Keystone·Nova가 잠시 응답하지 않을 때 상주 인스턴스를 영구 **오류**(`gpu_resident_instance_missing`)로 바꾸던 문제를 수정했습니다. Nova가 VM이 없다고(404) 답할 때만 오류로 표시하고, 일시 장애는 다음 주기에 다시 확인합니다.
- GPU reservations: a brief Keystone or Nova outage no longer turns a resident instance into a permanent **Error** (`gpu_resident_instance_missing`). Only a Nova 404 marks it missing; transient failures are retried on the next cycle.

- 인스턴스 콘솔 로그: 전체 로그 요청의 `length=0`을 Nova의 전체 출력 요청으로 변환해 빈 로그가 표시되던 문제를 수정했습니다.
- Instance console logs: `length=0` now maps to Nova's unbounded output request instead of returning an empty log.

- 콘솔 로그 새 창: 쿠키 갱신이 거부되면 세션 표시 쿠키를 지우기 전에 탭 간 인증 공유를 다시 확인합니다. 유효한 peer 응답이 있으면 세션을 유지하고, 인증된 탭은 peer 요청 또는 다시 포커스를 받을 때 표시 쿠키를 복구합니다.
- Console log popup: after a rejected cookie refresh, the client rechecks peers before clearing the shared session marker. Authenticated tabs renew the marker when answering a peer request or regaining focus.

- Nova 메타데이터: `backend_expiration_time=86400`이 Nova의 1주 EC2-ID 캐시 만료 시간보다 짧아 메타데이터 요청이 500을 반환하던 설정을 604800초로 수정했습니다. 세 컨트롤러의 재구성과 Nova API·메타데이터 HAProxy 상태를 확인했습니다.
- Nova metadata: set `backend_expiration_time` to 604800 seconds to match Nova's one-week EC2-ID cache TTL; the previous 86400-second setting caused metadata HTTP 500 responses. Verified all three controller reconfigurations and Nova API/metadata HAProxy health.

### Deprecated / Removed

- 상주 인스턴스 안에서 메타데이터를 읽던 접근 에이전트를 없앴습니다. 1.41.0 이전에 만든 상주 인스턴스에는 관리 계정이 없으므로 제거 후 다시 추가해야 합니다.
- Removed the in-VM metadata access agent for resident instances. Residents created before 1.41.0 have no management account and must be removed and added again.

### DB

- Afterglow migration `117_gpu_resident_management`(추가형: `gpu_resident_instances.management`·`ssh_user`·`ssh_host_key`, 테이블 `gpu_resident_management_keys`). / Additive migration `117_gpu_resident_management`.
- Afterglow migration `118_domain_owners`(추가형: 테이블 `domain_owners`). 117 다음에 적용합니다. / Additive migration `118_domain_owners` (table `domain_owners`), applied after 117.

## [1.40.1] - 2026-12-11 (UTC)

### Changed

- 관리자 하이퍼바이저·GPU 호스트 목록이 캐시 TTL이 막 지난 시점의 폴링에서도 6~8초 걸리던 Nova/Placement 조회를 기다리지 않습니다. 만료 뒤 같은 길이의 유예 시간 동안 직전 snapshot을 즉시 응답하고 서비스 계정 연결로 백그라운드에서 한 번만 갱신합니다. 수동 새로고침과 호스트 변경 직후에는 오래된 값을 쓰지 않으며, 응답 데이터의 나이는 최대 캐시 TTL의 두 배입니다.
- 관리자 개요 화면은 주의 카드(개요·알림)를 먼저 요청하고 도메인 사용량·identity 요약·최근 이벤트는 그 요청이 끝난 뒤 요청합니다. 다섯 요청이 Keystone 권한 해석을 두고 서로 기다리던 것을 줄여 첫 화면이 더 빨리 나타납니다.
- Admin hypervisor and GPU host lists no longer wait for the 6-8 s Nova/Placement collection when a poll arrives just after the cache TTL. For as long again after expiry the previous snapshot is returned at once and renewed once in the background on the service account's connection. Manual refresh and host changes never use a stale value, and data is at most twice the cache TTL old.
- The admin overview requests its attention card (overview, notifications) first and the domain usage, identity summary and recent events after it has settled, instead of sending five requests that all wait on the same Keystone authority resolution.

### Deprecated / Removed

- 없음.
- None.

## [1.40.0] - 2026-12-11 (UTC)

### Changed

- 채팅 화면: 사용자 메시지만 오른쪽 말풍선으로 두고, AI 답변은 말풍선·테두리·배경 없이 입력창과 같은 가로 폭 전체에 표시합니다. 표와 코드 블록은 각자 안에서 가로 스크롤되며 페이지 폭을 넘기지 않습니다. 복사·재생성·도구 실행 기록 보기는 그대로 동작합니다.
- 1.39.0은 롤아웃하지 않고 이 릴리스에 포함해 배포합니다(API 키 관리 페이지, Lumen 0.6.30 필요). / 1.39.0 was not rolled out separately; this release contains it and requires Lumen 0.6.30.

## [1.39.0] - 2026-12-11 (UTC; tagged, superseded by 1.40.0 before rollout)

### Changed

- API 키 가시성: 채팅 설정의 API 키 탭은 로그인한 사용자 본인의 개인 키만 보여 줍니다. 서비스 키와 구성원의 개인 키는 도메인 관리자 전용 새 페이지 **사용자·접근 관리 → API 키 관리**(`/dashboard/iam/api-keys`)에서만 확인합니다. 서비스 키 발급·폐기도 이 페이지로 옮겼고, 구성원 개인 키는 소유자 이름·접두사·한도·사용량·상태만 읽기 전용으로 표시하며 시크릿은 어디에도 나오지 않습니다. 도메인 크레딧 풀 카드는 채팅 설정에 그대로 있습니다.

Lumen 0.6.29가 필요합니다. 이전 Lumen이면 구성원 개인 키 목록 로드가 실패 상태로 표시됩니다. / Requires Lumen 0.6.29; with older Lumen the member-key list shows a load error.

## [1.38.2] - 2026-12-11 (UTC)

### Fixed

- GPU 예약: 외부(provider) 네트워크에 만든 상주 인스턴스가 Floating IP를 붙일 수 없어 **준비 중**에 머물던 문제를 고쳤습니다. 이런 네트워크에서는 인스턴스의 고정 IP를 접속 주소로 씁니다.
- GPU reservations: a resident instance on an external (provider) network stayed **Starting** because no floating IP can be attached there; its fixed IP is now used as the SSH address.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration 없음. / No Afterglow migration.

## [1.38.0] - 2026-12-11 (UTC)

Lumen 0.6.28(migration 044)이 필요합니다. 이전 Lumen이면 생성 도메인은 "정보 없음"으로 표시됩니다. / Requires Lumen 0.6.28 (migration 044); with older Lumen the creation domain shows as unknown.

### Added

- 채팅 설정의 개인 API 키와 서비스 키에 생성 도메인이 표시됩니다. 개인 키 목록은 현재 선택한 도메인으로 제한되지 않습니다.
- Chat settings show where each personal API key or service key was created. The current domain does not filter personal keys.

## [1.37.6] - 2026-12-11 (UTC)

### Fixed

- GPU 예약: 예약·상주 GPU 인스턴스를 만들 때 생성 직전 사용 기간 확인이 `gpu-reservation` 출처를 거부해(422) VM이 롤백되던 문제를 고쳤습니다. 대기 중인 상주 인스턴스는 worker가 다시 시도해 만들어집니다.
- GPU reservations: the pre-create usage-schedule check rejected the worker's `gpu-reservation` source (422), so reserved and resident GPU VMs were rolled back. Waiting residents are retried and created.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration 없음. / No Afterglow migration.

## [1.37.5] - 2026-12-11 (UTC)

### Fixed

- GPU 예약: 상주 인스턴스를 만들 때 사용 기간 메타데이터의 사유 값이 비어(None) 있어 인스턴스 생성이 롤백되고 상태가 **확인 중**에 머물던 문제를 고쳤습니다. 이미 추가한 상주 인스턴스는 worker가 다시 시도해 만들어집니다.
- GPU reservations: creating a resident instance wrote an empty (None) usage-schedule reason, so instance creation rolled the VM back and the resident stayed **Checking**. Already added residents are retried by the worker and created.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration 없음. / No Afterglow migration.

## [1.37.4] - 2026-12-11 (UTC)

### Fixed
- 도메인 통계: 도메인이 없는 **개인 API 키 사용량** 카드가 그 키를 쓴 사용자(이름·이메일·키 이름·요청 수)를 직접 보여 줍니다. 개인 키 사용은 소유자 개인 지갑에서 차감되므로 도메인 풀이 아니라 개인으로 분류되며, 어느 사용자의 사용량인지 사용자 통계로 넘어가지 않고도 확인할 수 있습니다.
- 1.37.3은 태그만 발행하고 운영에 배포하지 않았으며 이 릴리스에 포함됩니다. Lumen 0.6.26이 필요합니다. DB 변경은 없습니다.
- Domain statistics: the no-domain **personal API key usage** card now names the users of those keys (name, email, key name, request count). Personal key usage is charged to the owner's personal wallet, so it is classified as personal rather than a domain pool, and the owner is visible without leaving the page.
- 1.37.3 was tagged but never deployed to production; it is included in this release. Requires Lumen 0.6.26. No database change.

## [1.37.3] - 2026-12-11 (UTC)

### Fixed
- 도메인 통계: 도메인이 없는 사용량을 "Lumen이 도메인을 기록하기 전" 하나로 묶던 것을 **개인 API 키 사용량**(소유자 지갑 부담, 도메인 풀 아님)과 **도메인 미기록**으로 나눕니다. 사용자 통계는 사용한 개인 API 키 이름과 웹/API 요청 수를 보여 줍니다.
- 채팅 통계: 모델별 사용량은 상위 10개를 먼저 보여 주고 **전체 보기**에서 모두 엽니다(검색은 전체 모델에 적용). 사용자별 표를 없앴습니다. 지표 카드의 큰 숫자가 잘리던 것, 모델 표가 오른쪽으로 넘치던 것(열을 5개로 합침), 시간 축 라벨이 겹치던 것을 고쳤습니다.
- Lumen 0.6.26(관리자 통계 이름·Keystone 클라이언트 재사용)이 필요합니다. DB 변경은 없습니다.
- Domain statistics: usage with no domain was lumped into "before Lumen recorded domains"; it is now **personal API key usage** (charged to the owner's wallet, not a pool) and **no recorded domain**. User statistics show the personal API key names and the web/API request split.
- Chat statistics: model usage shows the top 10 first and everything under **Show all** (search covers all models); the per-user table is gone. Clipped numbers in the metric tiles, the model table overflowing to the right (five columns now) and colliding time-axis labels are fixed.
- Requires Lumen 0.6.26 (administrator statistics names, shared Keystone client). No database change.

## [1.37.2] - 2026-12-11 (UTC)

### Added

- GPU 예약: OpenStack에 등록한 키페어가 **내 SSH 키**에 자동으로 연결되고, 추가 공개 키와 함께 한 목록에서 고릅니다.
- GPU reservations: your OpenStack key pairs are linked into **My SSH keys** automatically and are picked from one list together with extra public keys.
- GPU 예약: 상주 인스턴스마다 상세 페이지(상태, 사양, Floating IP, 예약 현황, 같은 프로젝트일 때 인스턴스 상세로 이동)가 생겼습니다.
- GPU reservations: each resident instance has a detail page (status, spec, floating IP, bookings, and a link to the instance detail when it is in the current project).

### Fixed

- GPU 예약: 상주 인스턴스가 테넌트 프로젝트에서 만들어지지 않던 문제를 고쳤습니다. 매니저가 추가할 때 Keystone trust로 권한을 위임하고, 이전에 추가한 상주 인스턴스는 제거한 뒤 다시 추가해야 합니다.
- GPU reservations: resident instances were never created in tenant projects (Keystone 401). Adding one now delegates the manager's role through a Keystone trust; resident instances added before this release must be removed and added again.
- GPU 예약: 공백이 있는 키페어 이름(예: `termius by jung`)으로 사용 등록이 422로 실패하던 문제를 고쳤습니다.
- GPU reservations: booking with a key pair whose name contains spaces (e.g. `termius by jung`) no longer fails with 422.
- GPU 예약: 상주 인스턴스를 추가한 뒤 사양 선택이 최소 사양으로 돌아가고 플레이버 목록과 할당량을 다시 불러옵니다.
- GPU reservations: after adding a resident instance the spec picker resets to the minimum and the flavor list and quotas are reloaded.

### Deprecated / Removed

- 예약 창의 별도 **등록한 키페어** 선택지를 없애고 **내 SSH 키** 목록에 합쳤습니다.
- The separate **Registered key pair** option in the booking dialog is merged into the **My SSH keys** list.

### DB

- Afterglow migration `116_gpu_resident_trust`(`gpu_resident_instances.trust_id`, 추가형). / Afterglow migration `116_gpu_resident_trust` (`gpu_resident_instances.trust_id`, additive).

## [1.37.1] - 2026-12-10 (UTC)

### Fixed
- 사용자 통계: 사용자가 ID 앞 8자리로만 표시되던 문제를 고쳤습니다. 이제 이름, 이메일, 소속 도메인을 함께 보여 주고 이름이 없으면 이메일로 표시합니다. Keystone에 없는 사용자와 조회하지 못한 사용자, 비활성 계정을 구분해 표시하며 도메인 통계의 사용자 목록에도 이메일이 나옵니다. Lumen 0.6.25(`user-usage`의 `user_email` 등)가 필요하며 DB 변경은 없습니다.
- User statistics: users were shown only by the first eight characters of their id. Each row now shows the name, email and home domain (the email stands in when there is no name), tells a user missing from Keystone from a lookup that failed and from a disabled account, and the domain statistics user list shows emails too. Requires Lumen 0.6.25 (`user_email` and related fields of `user-usage`); no database change.

## [1.37.0] - 2026-12-10 (UTC)

### Changed
- **사용자 통계·도메인 통계:** 관리자 Lumen 메뉴를 프로바이더·모델·도구·채팅·사용자·도메인 통계 순서로 바꿨다. `사용자 쿼터`는 `사용자 통계`(`/admin/chat/users`)가 되어 도메인을 고르지 않아도 이번 달(7·30·90일 선택) 사용량이 많은 사용자와 서비스 키를 입력·출력 토큰, 요청·대화, 크레딧·USD, 도메인 풀 부담분과 함께 보여 주고 같은 행에서 월·주간 한도를 조정한다. 서비스 키는 하나의 사용자 행으로 나오며 개인 한도가 없다. `도메인 크레딧 풀`은 `도메인 통계`(`/admin/chat/domains`)가 되어 도메인별 사용량·활성 사용자와 풀을 함께 보여 주고 도메인별 사용자 내역을 연다. 서비스 키 인벤토리 화면은 제거했다. Lumen 0.6.24(`GET /v1/admin/stats/user-usage`·`domain-usage`)가 필요하며 DB 변경은 없다.
- **User and domain statistics:** the administrator Lumen menu is now provider, model, tool, chat, user and domain statistics. User quotas became **User statistics** (`/admin/chat/users`): without choosing a domain it lists this month's (or 7, 30, 90 days) heaviest users and service keys with input/output tokens, requests, conversations, credits and USD, the domain-pool share, and adjusts monthly/weekly limits in the same row. A service key appears as one user row without a personal limit. Domain credit pools became **Domain statistics** (`/admin/chat/domains`) with per-domain usage, active users and service keys next to the pool, and who used how much. The service-key inventory screen was removed. Requires Lumen 0.6.24 (`user-usage`, `domain-usage`); no database change.

### Fixed
- 워크스페이스 선택기: 도메인 매니저의 프로젝트 표시 이름을 동시에 미리 읽어 디렉터리 지연을 줄입니다.
- Workspace picker: a domain manager's project display names are prefetched concurrently to cut directory latency.

## [1.36.2] - 2026-12-09 (UTC)

### Added

- GPU 예약: 예약 방식 선택과 상주 인스턴스 관리는 도메인 매니저에게만 보입니다. 상주 인스턴스를 만들 때 실행할 프로젝트를 고르고, VM 생성과 같은 방식으로 GPU·vCPU·RAM·디스크·이미지를 정하며, 목록에서 프로젝트·사양·상태·IP를 확인하고 제거합니다.
- GPU 예약: 타임라인에서 빈 시간을 누르거나 끌어 **사용 등록** 창을 열고, 창에서 빠른 길이·수정 잠금(시작 전/사용 중 `지금 끝내기`/종료)·접속 정보를 다룹니다. 새 **내 SSH 키**(최대 20개)에 공개 키를 등록해 예약마다 고를 수 있습니다. 비밀번호 로그인·예약 뒤 보관·계정 삭제는 포함하지 않습니다.
- GPU reservations: the reservation mode and resident-instance management are visible only to domain managers. A resident instance is created in a chosen project with the same GPU, vCPU, RAM, disk and image choices as VM creation, and the list shows project, spec, status and IP.
- GPU reservations: click or drag an empty slot on the timeline to open a **Register usage** dialog with quick durations, edit locks (before start / **Finish now** while running / read-only after) and access details. A new **My SSH keys** list (up to 20 public keys) can be picked per reservation. Password login, post-reservation retention and account deletion are not included.
- GPU 예약: 예약에 짧은 **메모**(최대 120자)를 적으면 타임라인 막대에 함께 표시됩니다. 메모는 같은 도메인의 모든 사용자에게 보입니다.
- GPU reservations: a reservation can carry a short **note** (up to 120 characters) that the timeline shows next to the booking; every user in the domain can see it.
- GPU 예약: 상주 예약 막대와 예약 창에 **예약자 이름**(Linux 계정 이름)이 표시됩니다. 같은 도메인의 모든 사용자에게 보이며, SSH 키·IP·접속 명령은 계속 예약한 본인에게만 보입니다.
- GPU reservations: resident reservations now show **who booked them** (the Linux account name) on timeline blocks and in the dialog. Every user in the domain sees it; SSH keys, IPs and connection commands stay visible to the booker only.

### Changed

- VM 생성 실패 시 시스템 관리자에게 보이는 원인이 `Server:… transitioned to failure state ERROR` 대신 Nova `fault` 메시지로 표시됩니다. ERROR 직후 fault가 늦게 기록되는 경우를 위해 서버를 최대 3회 다시 읽고, 502 같은 HTML 오류 페이지는 평문 한 줄로 정리합니다. Nova가 fault를 남기지 않으면 그 사실과 서버 ID를 표시합니다. 비관리자 메시지는 바뀌지 않습니다.
- For system administrators, a failed VM create now shows the Nova `fault` message instead of `Server:… transitioned to failure state ERROR`. The server is re-read up to three times because Nova can record the fault just after the ERROR state, and HTML error pages such as a 502 are reduced to one plain line. When Nova recorded no fault, the message says so and includes the server ID. The non-administrator message is unchanged.
- VM 생성 마법사에서 `생성`을 누른 뒤 요청이 시작되기까지의 대기를 줄였습니다. 검토 단계에 들어갈 때와 그 단계에 머무는 동안 약 12초마다 flavor 용량을 백그라운드로 읽어 두고, 마지막 성공 조회가 20초 이내면 제출 때 다시 읽지 않습니다(운영 측정: 이 조회가 4.5–5.3초, 클릭마다 직렬). 이전 갱신이 실패했거나 사용자가 다른 단계에서 돌아와 조회가 오래됐다면 제출 때 예전처럼 다시 읽습니다. 서버의 최종 용량 확인은 그대로입니다. 생성 요청 처리에서는 이름·GitHub 확인과 flavor 목록 조회를 동시에 실행합니다.
- Starting a VM from the wizard now waits less before the request begins. On entering the review step, and about every 12 seconds while the user stays on it, flavor capacity is read in the background; submit skips the re-read when the last successful read is under 20 seconds old (measured in production: that read takes 4.5–5.3 s and ran serially on every click). After a failed refresh, or when the last read is older than that, submit re-reads as before. The server's final capacity admission is unchanged. The create request now runs the name/GitHub check and the flavor list read at the same time.

### Deprecated / Removed

- 없음.
- None.

### DB

- Afterglow migration `114_gpu_user_ssh_keys`(새 테이블 `gpu_user_ssh_keys`)와 `115_gpu_reservation_note`(`gpu_reservations.note` 컬럼)가 추가되었습니다. 둘 다 추가형이며 새 API보다 먼저 적용해야 합니다. / Afterglow migrations `114_gpu_user_ssh_keys` (new table `gpu_user_ssh_keys`) and `115_gpu_reservation_note` (column `gpu_reservations.note`) are added. Both are additive and must be applied before the new API.

## [1.36.1] - 2026-12-10 (UTC)

### Changed

- 채팅 모델 추천(순위·기본 모델·fallback group)을 모델 등급으로 대체했다. 관리자가 `exp`(전문)·`slow`(고급)·`default`(기본)·`smol`(소형) 등급마다 순서 있는 fallback 체인을 정하고, 검색·이미지·TTS·STT·실시간·임베딩·결정 역할마다 해당 종류에서 기본 모델을 고른다. 작성창 메뉴에서 등급을 고를 수 있고 등급의 나머지 모델이 출력 시작 전 실행 오류의 fallback이 된다. Lumen의 모델 등급 API(migration 043)가 필요하며, 1.36.0과 함께 배포된 Lumen 0.6.22의 추천 API와는 호환되지 않으므로 두 서비스를 함께 배포해야 한다.
- Replaced chat model recommendations (rank, default model, fallback group) with model tiers. Administrators set an ordered fallback chain for each of `exp` (specialist), `slow` (advanced), `default` and `smol` (small) and pick one default model per search, image, TTS, STT, realtime, embedding and decision role from models of that kind. The composer menu offers the tiers, and the rest of a tier's chain is the pre-output execution fallback. This requires Lumen's model tier API (migration 043) and is not compatible with the Lumen 0.6.22 recommendation API, so both services must ship together.

### Added

- 작성창 모델 메뉴에서 전문·고급·기본·소형 등급을 고를 수 있습니다. 등급을 고르면 그 등급의 주 모델이 선택되고 나머지 모델이 출력 시작 전 실행 오류의 fallback이 됩니다. 관리자 모델 설정에서 등급별 모델 순서와 검색·이미지·TTS·STT·실시간·임베딩·결정 역할별 기본 모델을 정합니다. Lumen 0.6.23 이상이 필요합니다.
- The composer model menu offers the Specialist, Advanced, Default and Small tiers. Choosing a tier selects its primary model and makes the rest of the chain the pre-output execution fallback. Administrators set each tier's model order and one default model per search, image, TTS, STT, realtime, embedding and decision role in the model settings. Requires Lumen 0.6.23 or later.

### Deprecated / Removed

- 0.6.22 모델 추천 설정(순위·기본 모델·fallback group)과 추천 순서를 쓰는 모델 선택기를 제거했습니다. Lumen 0.6.23과 함께 배포해야 합니다. / Removed the 1.36.0 model recommendation settings (rank, default model, fallback group) and the recommendation-ordered picker; deploy together with Lumen 0.6.23.

### DB

- Afterglow migration 없음. Lumen migration 042·043은 Lumen 0.6.23에 포함됩니다. / No Afterglow migration. Lumen migrations 042 and 043 ship with Lumen 0.6.23.

## [1.36.0] - 2026-12-09 (UTC)

### Added
- 관리자 모델 설정에서 채팅 모델 추천 순서, 기본 모델, 같은 그룹 fallback을 지정할 수 있습니다. 채팅 모델 선택기는 이 순서와 기본 모델을 사용하며, 실행 기록에 fallback 이벤트가 표시되고 펼친 실행 기록은 약 10행까지 보이고 내부 스크롤됩니다. Lumen 0.6.22 이상이 필요합니다.
- Administrators can set the chat model recommendation order, the default model and same-group fallback in the model settings. The model picker uses that order and default, fallback events appear in the execution history, and the expanded history shows about ten rows with internal scrolling. Requires Lumen 0.6.22 or later.
- 사용자 쿼터 화면에 월·주 사용량의 한도 대비 사용률과 개인 지갑·도메인 풀 결제 분할을 표시합니다(주간 한도는 개인 지갑 결제분만 집계). 분할 값은 Lumen 0.6.22부터 제공되며 이전 Lumen에서는 사용률만 표시됩니다.
- The user quota page shows monthly and weekly usage against the provided limit and the split between personal wallet and domain pool payers (the weekly limit counts wallet-paid usage only). The split comes from Lumen 0.6.22; older Lumen shows the usage meter only.

### Changed
- 모델 순서 변경은 진행 중인 채팅 run이 있어도 저장됩니다(Lumen 0.6.22). 다른 변경으로 목록이 달라진 경우에만 충돌 안내가 표시됩니다.
- Reordering models now saves even while a chat run is active (Lumen 0.6.22); the conflict notice appears only when the list changed underneath.

### Deprecated / Removed
- 없음 / None.

### DB
- Afterglow migration 없음. Lumen migration 041은 Lumen 0.6.22에 포함됩니다. / No Afterglow migration. Lumen migration 041 ships with Lumen 0.6.22.

## [1.35.4] - 2026-12-09 (UTC)

### Changed

- 관리자 페이지의 읽기 요청(GET/HEAD)이 인증 단계에서 이미 읽은 계정·도메인·프로젝트 권한 정보를 관리자 guard에서 다시 읽지 않습니다. Native token 교환과 system:all 관리자 권한은 여전히 매번 새로 읽어, 철회된 token이나 관리자 권한은 같은 요청 안에서도 거부됩니다. 변경 요청(POST/PUT/PATCH/DELETE)은 기존과 같이 모든 권한을 새로 읽습니다. 관리자 요청의 Keystone 조회가 대략 절반으로 줄어 관리자 화면 로딩이 빨라집니다.
- 관리자 요청이 admin 프로젝트 연결을 만들 때 요청마다 서비스 계정 password 로그인을 하지 않고, 이미 공유 중인 서비스 계정 token을 재사용합니다(사용자 token이 아니며 만료 전 갱신, 거부 시 한 번만 교체).
- Admin read requests (GET/HEAD) no longer re-read the account, domain and project authority that authentication already read in the same request. The native token exchange and the system:all administrator grant are still read fresh every time, so a revoked token or administrator grant is refused even within the same request. Mutating requests (POST/PUT/PATCH/DELETE) still re-read all authority. Roughly half of the Keystone reads of an admin request disappear, which speeds up admin pages.
- Admin requests no longer perform a service-account password login for their admin-project connection; they reuse the service token that is already shared (never a user's token; renewed before expiry and replaced once when rejected).

### Deprecated / Removed

- 없음.
- None.

## [1.35.3] - 2026-12-09 (UTC)

### Fixed

- 관리자 쿼터 저장이 백그라운드 flavor 자동 reconcile의 role-graph lease 점유 때문에 `409 Another role change is in progress`로 자주 거부되던 문제를 고쳤습니다. 이제 쿼터 저장은 최대 15초 lease를 기다립니다. 화면은 예산 초과·검증 불가·미정산 작업·lease 점유 409의 원인을 지원 언어별 메시지로 표시하며, 더 이상 일반 "저장에 실패했습니다"로 가리지 않습니다.
- Admin quota saves are no longer frequently rejected with `409 Another role change is in progress` while the background flavor reconciler holds the role-graph lease; they now wait up to 15 seconds for it. The screen shows the real cause of budget-exceeded, unverifiable, unresolved-operation and lease-busy 409s in every supported language instead of the generic "Failed to save".
- OIDC 설정 provider의 issuer discovery가 모든 인증 요청마다 실행되어, IdP 또는 DNS가 잠깐 느려지면 무관한 API 전체가 "인증 서비스를 사용할 수 없습니다" 503으로 11~46초 지연 후 실패하던 문제를 고쳤습니다. session 검사용 discovery를 300초 캐시하고, 갱신 중이거나 갱신이 실패하면 최대 1시간 된 metadata를 즉시 사용하며, DNS 확인 timeout은 일반 인증 503이 아니라 provider 오류로 처리합니다. 로그인·callback 흐름은 계속 최신 discovery를 읽습니다.
- OIDC discovery for operator-configured providers ran on every authenticated request, so a brief IdP or DNS stall made unrelated API calls fail with "The authentication service is unavailable" 503s after 11–46 seconds. Session checks now cache discovery for 300 seconds, serve metadata up to one hour old immediately while a refresh is running or failing, and handle a DNS-resolution timeout as a provider error instead of a generic authentication 503. Login and callback flows still read fresh discovery.

### Deprecated / Removed

- 없음.
- None.

## [1.35.2] - 2026-12-09 (UTC)

### Added

- 도메인 매니저가 GPU 예약 방식을 **비상주형**(예약마다 인스턴스 생성)과 **상주형**(GPU 인스턴스를 항상 켜 두고 시간대별로 공유) 중에서 고를 수 있습니다. 상주형은 인스턴스별 예약 타임라인에 GPU 사용률·VRAM·CPU·메모리 변화를 함께 보여 주고, 예약 시각에 로그인한 OpenStack 사용자 이름의 계정과 SSH 키를 인스턴스에 등록해 floating IP로 접속하는 `ssh` 명령을 소유자에게만 제공합니다. 비상주형 예약 인스턴스에도 floating IP와 같은 계정이 생깁니다. 새 SQL migration은 113입니다.
- Domain managers can choose between **on-demand** GPU reservations (an instance per reservation) and **resident** mode (always-on GPU instances shared by time slot). Resident mode shows each instance's reservations with GPU utilization, VRAM, CPU and memory over time, publishes an account named after the logged-in OpenStack user and the requester's SSH key when the reservation starts, and gives only the owner a ready `ssh` command for the floating IP. On-demand reservation instances also get a floating IP and the same account. The new SQL migration is 113.
- Kolla 호스트 플레이에 읽기 전용 `gpu_group_preflight`(`afterglow_gpu_group_preflight`)를 추가했습니다. Nova가 승인한 GPU마다 IOMMU 그룹의 endpoint(PCI bridge 제외)가 `vfio-pci`에 묶여 있고 실행 중인 커널 command line의 `vfio-pci.ids`로 재부팅 후에도 유지되는지 판정하며, 런타임 `driver_override`만 있는 호스트는 준비되지 않은 것으로 보고합니다. 판정은 호스트와 GPU 모델별 JSON으로 저장할 수 있습니다.
- Added a read-only `gpu_group_preflight` (`afterglow_gpu_group_preflight`) to the Kolla host play. For every Nova-approved GPU it checks that each endpoint in the IOMMU group (PCI bridges ignored) is on `vfio-pci` and survives a reboot through the `vfio-pci.ids` of the running kernel command line; a host that only has a runtime `driver_override` is reported as not ready. Verdicts are saved as JSON per host and per GPU model.
- `gpu_flavor_audio_alias.py`가 GPU flavor의 오디오 PCI alias 제거를 계획·적용·복원합니다. 모든 compute 호스트의 최신 preflight 보고서가 없으면 실행하지 않고, 해당 모델을 가진 모든 호스트가 준비된 모델만 대상으로 하며, 수동 flavor만 백업·읽기 확인과 함께 수정합니다. Afterglow 관리형 flavor는 관리자가 프로필을 저장하도록 안내합니다. `--models`로 생성 검증을 마친 모델만 대상으로 제한할 수 있습니다.
- `gpu_flavor_audio_alias.py` plans, applies and restores the removal of audio PCI aliases from GPU flavors. It refuses to run without a fresh preflight report for every compute host, only targets models that are ready on every host carrying them, edits manual flavors only (with a backup file and read-back) and tells administrators to save the profile for Afterglow-managed flavors. `--models` restricts it to models whose guest creation has been verified.
- 프로젝트 멤버 선택기에서 사용자 이름·이메일·ID를 검색할 수 있습니다. 후보는 해당 도메인의 Default 프로젝트에 가입한 활성 사용자로 제한합니다. 사용자 IAM 초대 탭에는 프로젝트 역할 없이 도메인 Default에 초대하는 직접 작업을 추가했습니다.
- Project member selectors now search user name, email and ID, restricted to active members of the domain's Default project. Domain IAM invitations gain a direct domain-only action that grants Default reader access after acceptance.

### Fixed

- 시스템 관리자 권한만 가진 사용자에게 프로젝트 멤버 역할을 추가할 때 "Privileged accounts are read-only in domain IAM"으로 거부되던 문제를 고쳤습니다. 기존 역할을 제거하는 편집과 native admin/service 역할 보유 계정의 보호는 유지됩니다.
- Domain managers can again add project member roles to users whose only privilege is system administrator authority instead of being rejected with "Privileged accounts are read-only in domain IAM". Edits that remove grants and accounts holding native admin/service roles stay protected.

### Deprecated / Removed

- 없음.
- None.

## [1.35.1] - 2026-12-08 (UTC)

### Fixed

- Kolla `bootstrap-servers`의 IOMMU/VFIO 설정이 `GRUB_CMDLINE_LINUX_DEFAULT`에 이미 있는 `vfio-pci.ids`를 교체하지 않고 `GRUB_CMDLINE_LINUX`에 중복으로 덧붙이던 문제를 고쳤습니다. 이제 두 변수의 기존 `vfio-pci.ids`를 하나의 현재 값으로 교체하고, 다른 `/etc/modprobe.d` 파일에 남은 `vfio-pci` `ids=`는 백업 후 무력화합니다.
- Fixed Kolla `bootstrap-servers` IOMMU/VFIO setup appending a duplicate `vfio-pci.ids` to `GRUB_CMDLINE_LINUX` instead of replacing the one already in `GRUB_CMDLINE_LINUX_DEFAULT`. Existing values in both variables are now replaced by one current value, and stale `vfio-pci` `ids=` options in other `/etc/modprobe.d` files are disabled with a backup.
- `vfio-pci.ids`를 `vendor:device:subvendor:subdevice`로 기록해, 같은 vendor/device ID를 가진 카드 중 Nova가 승인한 카드만 묶을 수 있습니다. 같은 subsystem의 미승인 장치가 남으면 호스트를 바꾸기 전에 거부합니다.
- `vfio-pci.ids` is now written as `vendor:device:subvendor:subdevice`, so only the Nova-approved card is bound when another card shares the vendor/device ID. A remaining unapproved device with the same subsystem still stops the play before any host change.
- 읽기 전용 probe가 `--check`에서도 실행되어 `kolla-ansible bootstrap-servers --check --diff`가 호스트를 바꾸지 않고 GRUB·modprobe·initramfs 변경을 미리 보여 줍니다.
- Read-only probes now run under `--check`, so `kolla-ansible bootstrap-servers --check --diff` previews GRUB, modprobe and initramfs changes without modifying the host.

## [1.35.0] - 2026-12-08 (UTC)

### Added

- 만료되어 보관(offload)된 인스턴스도 사용 기간을 연장할 수 있습니다. Nova가 보관 상태에서 metadata 쓰기를 거부하므로 연장은 예약으로 저장되고, 인스턴스를 복원(unshelve)하면 복원이 ACTIVE로 확인된 뒤 적용됩니다. 복원이 실패하면 연장은 예약으로 남고 일정은 바뀌지 않습니다.
- Archived (offloaded) instances can be extended: because Nova rejects metadata writes while offloaded, the extension is saved as scheduled and applied only after a restore is confirmed ACTIVE; a failed restore leaves the extension scheduled and the schedule unchanged.
- GPU 설치 스크립트에 `--afterglow-url`(또는 `AFTERGLOW_URL`)을 추가했습니다. exporter가 준비되면 인스턴스 ID를 Afterglow 서비스 디스커버리에 스스로 등록하며, 서버가 Nova의 IP와 9400 포트의 GPU 메트릭을 직접 확인한 경우에만 등록합니다. 실패해도 설치는 실패하지 않습니다.
- The GPU installer accepts `--afterglow-url` (or `AFTERGLOW_URL`) and registers the instance with Afterglow service discovery once the exporter is ready; the server registers it only after reading the IP from Nova and probing port 9400 itself. A failed registration never fails the install.
- GPU 설치 스크립트에 `--check`(최신 드라이버 확인, 종료 코드 0/10/11), `--reinstall-driver`, `--yes`, `--skip-monitoring`, 대화형 `--tui`(whiptail/dialog/번호 입력), cloud-init용 `--unattended` 및 재부팅 후 자동 이어하기 `--reboot`를 추가했습니다.
- The GPU installer gains `--check` (latest-driver check, exit codes 0/10/11), `--reinstall-driver`, `--yes`, `--skip-monitoring`, an interactive `--tui` (whiptail/dialog/plain prompts), and `--unattended` for cloud-init with `--reboot` to resume automatically after the required reboot.
- GPU 설치 스크립트의 드라이버 패키지 표시 순서를 `-open` → `-server-open` → plain → `-server`로 정했고, `--check`의 최신 패키지 선택이 ubuntu-drivers 출력 순서에 좌우되지 않게 했습니다.
- The GPU installer lists driver packages as `-open`, `-server-open`, plain, `-server` within a branch, and `--check` picks the newest package independent of ubuntu-drivers output order.
- Kolla Prometheus용 운영 override `dcgm-afterglow-sd.yml`(Afterglow 서비스 디스커버리를 `http_sd_configs`로 읽는 DCGM job)와 적용·검증·롤백 절차를 추가했습니다. 운영 적용은 별도 승인된 변경 창에서 합니다.
- Added the Kolla Prometheus override `dcgm-afterglow-sd.yml` (a DCGM job reading Afterglow service discovery through `http_sd_configs`) with apply, verify and rollback steps; production application needs a separately approved change window.
- 도메인 GPU 예약에서 승인 GPU flavor와 부팅 옵션을 선택해 예약 시각에 Afterglow VM을 생성합니다. 용량이 있으면 최대 10분 먼저 시작하고, 없으면 예약 시각까지 대기합니다. 후속 예약이 필요로 할 때만 이전 예약 소유 VM을 shelve-offload하며, 예약 종료 후에는 VM·디스크를 보존하고 경고합니다.
- Added domain-scoped GPU reservations that create an Afterglow VM from an approved GPU flavor and boot options. Capacity permits launch up to 10 minutes early; otherwise launch waits for the booking time. A later booking may shelve-offload only an earlier reservation-owned VM; expiry leaves the VM and disks intact and warns the user.
- 인스턴스 메트릭에 게스트 root filesystem 사용률과 DCGM 평균 GPU 온도를 추가했습니다. GPU 사용률·GPU 메모리·디스크/네트워크 I/O와 함께 상세 화면에서 확인합니다.
- Added guest root filesystem usage and average DCGM GPU temperature to instance metrics alongside GPU utilization, GPU memory, and disk/network I/O.
- 채팅 사용량 화면에 기간(1일–1년)·버킷·그룹을 고르는 모델별·API 키별 시간순 차트와 모델 합계, API 키 표를 추가했습니다. 집계는 Lumen 사용량 API가 제공하며 도메인 보기에서는 다른 구성원의 키 이름과 접두사를 계속 가립니다.
- The chat usage panel gains time-series charts by model and API key with selectable period (1 day to 1 year), bucket and grouping, plus model totals and an API-key table. Aggregation comes from the Lumen usage API; the domain view still masks other members' key names and prefixes.
- Kolla `bootstrap-servers`는 CPU vendor와 Nova GPU allow-list를 자동 확인해 GPU 카드의 PCI function ID를 `vfio-pci`에 설정하고 GRUB·initramfs를 갱신합니다. compute host는 재부팅하지 않으며, allow-list 밖에 동일 PCI ID가 있으면 자동 바인딩을 거부합니다.
- Kolla `bootstrap-servers` detects the CPU vendor and Nova GPU allow-list, binds all same-slot GPU function IDs to `vfio-pci`, and updates GRUB and initramfs without rebooting compute hosts. It fails closed when the selected PCI IDs also occur outside the approved GPU slots.

### Changed

- 관리형 GPU flavor는 GPU PCI alias만 요청합니다. Nova는 오디오 companion alias를 별도 카드에서 선택할 수 있으므로 새 정책 저장은 오디오 companion을 거부하며, 기존 프로필은 관리자가 오디오 항목을 해제해 저장해야 합니다.
- Managed GPU flavors now request only the GPU PCI alias. Because Nova may select an audio companion alias from a different card, new policy saves reject audio companions; administrators must remove audio entries from existing profiles.

### Changed

- VM 생성 실패 시 시스템 관리자에게 보이는 원인이 `Server:… transitioned to failure state ERROR` 대신 Nova `fault` 메시지로 표시됩니다. ERROR 직후 fault가 늦게 기록되는 경우를 위해 서버를 최대 3회 다시 읽고, 502 같은 HTML 오류 페이지는 평문 한 줄로 정리합니다. Nova가 fault를 남기지 않으면 그 사실과 서버 ID를 표시합니다. 비관리자 메시지는 바뀌지 않습니다.
- For system administrators, a failed VM create now shows the Nova `fault` message instead of `Server:… transitioned to failure state ERROR`. The server is re-read up to three times because Nova can record the fault just after the ERROR state, and HTML error pages such as a 502 are reduced to one plain line. When Nova recorded no fault, the message says so and includes the server ID. The non-administrator message is unchanged.
- VM 생성 마법사에서 `생성`을 누른 뒤 요청이 시작되기까지의 대기를 줄였습니다. 검토 단계에 들어갈 때와 그 단계에 머무는 동안 약 12초마다 flavor 용량을 백그라운드로 읽어 두고, 마지막 성공 조회가 20초 이내면 제출 때 다시 읽지 않습니다(운영 측정: 이 조회가 4.5–5.3초, 클릭마다 직렬). 이전 갱신이 실패했거나 사용자가 다른 단계에서 돌아와 조회가 오래됐다면 제출 때 예전처럼 다시 읽습니다. 서버의 최종 용량 확인은 그대로입니다. 생성 요청 처리에서는 이름·GitHub 확인과 flavor 목록 조회를 동시에 실행합니다.
- Starting a VM from the wizard now waits less before the request begins. On entering the review step, and about every 12 seconds while the user stays on it, flavor capacity is read in the background; submit skips the re-read when the last successful read is under 20 seconds old (measured in production: that read takes 4.5–5.3 s and ran serially on every click). After a failed refresh, or when the last read is older than that, submit re-reads as before. The server's final capacity admission is unchanged. The create request now runs the name/GitHub check and the flavor list read at the same time.

## [1.34.0] - 2026-12-05 (UTC)

### Added

- GPU 게스트용 DCGM 설치 스크립트를 Afterglow와 같은 주소의 `/install-gpu-monitoring.sh`로 내려받을 수 있습니다. Ubuntu 22.04/24.04에서 GPU 모델·드라이버 상태를 확인하고 DCGM 4와 exporter를 설치하며, 기존 DCGM 3 패키지는 `--migrate-dcgm`을 지정해야 교체합니다.
- Added the GPU guest DCGM installer, downloadable from the same origin at `/install-gpu-monitoring.sh`. On Ubuntu 22.04/24.04 it checks the GPU model and driver health, installs DCGM 4 and the exporter, and replaces legacy DCGM 3 packages only when `--migrate-dcgm` is given.
- GPU 인스턴스 Grafana 대시보드를 Helm과 Kubernetes `grafana-dashboards` ConfigMap에 함께 제공합니다.
- The GPU instance Grafana dashboard is now packaged in both the Helm chart and the Kubernetes `grafana-dashboards` ConfigMap.
- Lumen PostgreSQL 운영자용 도구를 추가했습니다. 기존 primary에 TLS와 복제 전용 계정을 준비하고, 서로 다른 두 컨트롤러에 비동기 standby를 만듭니다. 운영자가 직접 실행하는 도구이며 Kolla `reconfigure`가 적용하지 않고, 자동 승격과 애플리케이션 경로 전환은 포함하지 않습니다.
- Added operator tooling for Lumen PostgreSQL: it prepares TLS and a dedicated replication role on the existing primary and creates asynchronous standbys on two different controllers. It is run by an operator, is not applied by Kolla `reconfigure`, and includes no automatic promotion or application routing change.

### Changed

- Prometheus 서비스 디스커버리가 Nova UUID를 `instance_id` 라벨로 전달하고, Helm의 수집 주소는 `/api/v1/sd/prometheus/targets`를 사용합니다. 인스턴스 지표 API는 기존 DCGM 카운터와 비율·바이트 카운터를 모두 인식합니다.
- Prometheus service discovery now passes the Nova UUID as the `instance_id` label, and Helm scrapes `/api/v1/sd/prometheus/targets`. The instance metrics API accepts both legacy and ratio/byte DCGM counters.
- 모바일(768px 미만)에서는 우측 상단 색상 테마 버튼과 프로필 메뉴의 다크 모드 스위치를 표시하지 않고, 항상 기기의 라이트·다크 설정(시스템 테마)을 따릅니다. 넓은 화면에서 고른 테마는 그대로 저장되어 넓은 화면에서 다시 적용됩니다.
- On phones (below 768px) the top-right color theme button and the profile menu's dark mode switch are hidden, and the page always follows the device's light/dark setting (system theme). A theme chosen on a wider screen stays saved and applies again there.
- 메인·로그인·콘솔 진입 화면의 원과 문자 크기가 화면 크기에 맞춰 자연스럽게 커지고 작아지며, 화면 비율이 달라도 세 화면에서 같은 크기·같은 순간으로 그려집니다. 넓은 화면은 같은 그림의 양옆을 더 보여 줄 뿐입니다.
- The ring and glyphs on the landing, login and console entry screens now grow and shrink smoothly with the viewport and are drawn at the same size and moment on all three at any aspect ratio; a wider screen only shows more of the same picture at the sides.

## [1.33.0] - 2026-12-04 (UTC)

### Added

- 관리자 **컴퓨트 → 사용 기간 승인**(`/admin/usage-requests`)에서 한 달을 넘는 사용 기간 요청을 대기 중/전체로 보고 승인하거나 거절할 수 있습니다.
- Added admin **Compute → Usage period approvals** (`/admin/usage-requests`) to review, approve or reject usage-period requests longer than one month, filtered by pending or all.
- 인스턴스 상세에 게스트의 마지막 부팅 시각을 추가했습니다. 만료가 7일 이내인 일정은 대시보드, 목록과 상세에 경고로 표시합니다.
- Instance details show the last observed guest boot. Usage schedules expiring within seven days appear on the dashboard, in lists, and in details.

### Changed

- 사용 기간 종료일은 직접 입력하지 않고 항상 펼쳐진 달력과 시·분 목록에서 고릅니다. 지금 이후 날짜를 제한 없이 고를 수 있고 선택 가능 범위와 한 달 기준을 함께 표시합니다.
- The usage-period end is picked from an always-visible calendar with hour and minute lists instead of being typed. Any time after now can be chosen, and the picker shows the allowed range and the one-month threshold.
- 만료 시 동작은 **보관 / 삭제** 두 블록 스위치로 고릅니다. 삭제를 고르면 옆에 경고 아이콘이 나타나며, 마우스를 올리거나 누르면 되돌릴 수 없는 삭제와 저장소 범위 안내를 보여 줍니다.
- The expiry action is chosen with an **Archive / Delete** two-block switch. Choosing Delete shows a warning icon beside it; hovering or clicking it reveals the irreversible-deletion and storage-scope notes.
- 토폴로지 그리드의 네트워크마다 스위치가 있고 인스턴스·로드밸런서·라우터·Floating IP는 스위치에 연결됩니다. 오른쪽 위를 북쪽으로 인터넷 → 외부망 스위치 → 라우터 → 내부망 스위치 순서로 배치하며, 두 네트워크에 연결된 인스턴스는 두 네트워크 영역이 겹친 곳에 놓입니다.
- Each network in the topology grid now has a switch, and instances, load balancers, routers and floating IPs connect to it. With the upper right as north the grid reads Internet → external switch → router → internal switch, and an instance on two networks sits where the two network areas overlap.
- 한 달을 넘는 사용 기간은 시스템 관리자 승인 요청으로 보내집니다. 연장은 현재 만료일의 한 달 뒤를 넘기면 승인 전까지 기존 일정이 유지되고, 생성은 사유와 함께 고르면 VM을 기본 한 달 일정으로 만든 뒤 요청한 기간을 승인 요청으로 보냅니다. 관리자 페이지에서 만들거나 수정할 때는 한 달을 넘는 기간도 바로 적용됩니다.
- Usage periods longer than one month become a system-administrator approval request. An extension past one month from the current expiry keeps the current schedule until approved; on creation, a longer period chosen with a reason starts the VM with the default month and requests the rest. Creating or editing from the admin pages applies longer periods directly.
- 생성할 때 한 달을 넘는 기간의 승인 요청을 보내지 못하면 VM 생성 화면과 카탈로그 작업 카드에 경고가 나타나고, 인스턴스의 기간 연장 창으로 바로 가서 다시 요청할 수 있습니다. 요청을 보냈을 때도 승인 대기 안내가 표시됩니다.
- If the approval request for a period beyond one month cannot be sent at creation, the VM create flow and the catalog operation card now show a warning with a link to the instance's Extend period dialog to request again. A successful submission shows an approval-pending notice.
- 전환 중인 인스턴스·볼륨·컨테이너·데이터베이스·로드밸런서는 해당 항목만 약 4초 간격으로 갱신합니다. 디스크 할당량은 차트 대신 자동 단위가 적용된 최신 수치로 표시합니다.
- Refresh individual transitioning instances, volumes, containers, databases, and load balancers about every four seconds. Display the latest disk allocation as a scaled number rather than a chart.
- 사용 기간 승인 저장소는 SQL 111의 `approval` 열을 필요로 합니다. 기존 승인 행에는 `domain` 기본값이 적용됩니다.
- Usage approvals require the `approval` column from SQL 111. Existing approval rows default to `domain`.

## [1.32.34] - 2026-11-30

### Added

- 관리자 **모니터링 → Valkey**(`/admin/monitoring/valkey`)를 추가했습니다. 운영 Grafana의 `kolla-valkey`(Valkey / Overview · 성능 · 복제) 대시보드를 임베드하며 서버·DB는 전체로 시작합니다. 대시보드 UID는 `GRAFANA_DASHBOARD_VALKEY_UID` → `[monitoring.dashboards].valkey_uid` → `kolla-valkey` 순으로 정하고 Kubernetes 생성기·Helm(`monitoring.dashboards.valkeyUid`)에도 같은 설정을 추가했습니다. DB 마이그레이션은 없습니다.
- Added admin **Monitoring → Valkey** (`/admin/monitoring/valkey`). It embeds the existing Grafana `kolla-valkey` dashboard (Valkey / Overview · performance · replication) with every server and DB selected. The dashboard UID resolves from `GRAFANA_DASHBOARD_VALKEY_UID`, then `[monitoring.dashboards].valkey_uid`, then `kolla-valkey`, and the Kubernetes generator and Helm (`monitoring.dashboards.valkeyUid`) carry the same setting. No database migration.
- 메인·로그인·콘솔 진입 화면이 같은 상단 바와 같은 그림 화면(서명, 워드마크, 한 줄 소개, 하단 문구)을 씁니다. 메인에서 콘솔 접속을 누르면 로그인 화면은 제자리에 있고, 같은 그림 화면이 폭만 줄며 왼쪽 영역으로 걷혀 로그인 창을 드러냅니다. 메인으로 돌아갈 때는 다시 화면 폭으로 넓어집니다.
- 비밀번호나 SSO로 로그인하면 로그인 화면의 그림이 같은 상단 바 아래에서 전체 폭으로 넓어지며 로그인 확인·작업 공간 열기 상태를 보여 주고, 콘솔이 실제로 열린 뒤 사라집니다. 가짜 진행률이나 추가 대기는 없으며, 동작 줄이기 설정에서는 효과 없이 이동합니다.
- 1024px보다 좁은 화면에서는 로그인·회원가입·계정 찾기·로그아웃 화면의 배경이 메인 화면과 같은 그림 화면이고, 입력 영역은 위아래 여백이 있는 가운데 카드로 표시됩니다. 인증 화면 하단 바는 없어지고 그 문구는 입력 영역 아래로 옮겼으며, 메인 화면 상단 바에도 테마 선택이 생겼습니다.
- The landing, login and console entry screens share the same top bar and the same artwork stage (signature, wordmark, one-line lead, footer line). Selecting Open console keeps the login page still while that stage only narrows into the left panel like a curtain, uncovering the sign-in form; going back widens it to the full screen again.
- After a password or SSO sign-in, the login stage widens to the full width under the same top bar, shows the sign-in verified and opening workspace states, and fades out once the console has actually opened. There is no fake progress or extra wait; with reduced motion the page changes without the effect.
- Below 1024px the sign-in, sign-up, account recovery and sign-out screens use the landing stage as their background with the form in a centered card that leaves space above and below. The auth footer bar is gone (its text moved below the form), and the landing top bar gained the theme selector.

### Changed

- 컨트롤러 호스트 사이의 시계 차이로 로그인이 풀리던 문제를 줄이기 위해 access·refresh JWT의 `iat`가 미래여도 30초까지는 허용합니다. `exp`는 그대로 엄격하게 검증하며, 거부된 토큰은 토큰 값 없이 예외 종류만 로그에 남깁니다(만료는 기록하지 않음). 설정·DB 변경은 없습니다.
- Access and refresh JWTs whose `iat` is in the future are now accepted within 30 seconds, so clock skew between controller hosts no longer drops sessions. `exp` stays strictly verified, and a rejected token is logged by exception class only, never the token itself (expiry is not logged). No configuration or database change.

## [1.32.33] - 2026-11-23

### Changed

- 1.32.32 CHANGELOG의 카드 높이 문구를 바로잡았습니다. 사용 추세 카드만 로딩·빈 상태에서 높이가 같고, VM 모니터링 카드는 최소·평균·최대 줄과 범례가 도착하면 높이가 늘어납니다.
- 문서 안내(가이드 제목 위 중복 문구, 문서 홈 영문 문구), 이미지 저장소 상세·오브젝트 스토리지 브라우저·Notion 전체 동기화 카드의 제목 위 장식 문구를 제거했습니다. 문서 본문·스크린샷 설명의 한 줄 길이는 72자 이내로 제한했습니다.
- 11px 미만 글자(명령 팔레트, 네트워크 지도, 쿼터 폼 배지, 이미지 저장소 상세 표 머리글, 랜딩 하단 문구, VM 생성 마법사의 10.5px 도움말·프리셋 선택)를 11px 이상으로 올렸습니다.
- 토폴로지 인터페이스 행의 3px 색 띠는 색 점으로, 모니터링 목록·폴더 선택의 선택 띠는 배경색으로, 채팅 인용문의 3px 띠는 1px 중립 선으로 바꾸고 사용하지 않는 `GradientText` 컴포넌트를 삭제했습니다. 모니터링 목록은 선택 행의 상태 점과 호버 색이 겹치지 않게 했습니다.
- 채팅 통계·서브넷 사용량·활동·버킷 요약 타일의 장식용 색상을 중립 색으로 통일했습니다. 실패·미과금·풀 밖 IP 같은 의미 있는 색은 유지합니다.
- Corrected the card-height wording in the 1.32.32 CHANGELOG: only usage-trend cards keep the same height while loading or empty; VM monitoring cards grow when the min/avg/max row and legend arrive.
- Removed the duplicate label above guide titles, the English label on the docs home, and the decorative labels above the headings in image repository detail, the object-storage browser and the Notion global sync card. Docs body text and screenshot captions are capped at 72 characters per line.
- Text under 11px (command palette, network map, quota form badges, image repository detail table headers, landing footer, and the 10.5px help and preset select in the VM creation wizard) is raised to at least 11px.
- The 3px color stripe on topology interface rows becomes a color dot, the selection stripes in the monitoring list and folder picker become a background, and the 3px chat blockquote stripe becomes a 1px neutral line; the unused `GradientText` component is removed. The monitoring list keeps the status dot and hover tint distinct from the selected row.
- Decorative colors on the chat statistics, subnet usage, activity and bucket summary tiles are now neutral. Colors that carry meaning (failed, unpriced, outside-pool IPs) stay.

## [1.32.32] - 2026-11-22

### Changed

- 관리자 모델 설정에서 탭을 AI 프로바이더별로 바꾸고, 모델 종류를 다중 선택 칩으로 필터링합니다. 상단 전체 네이티브 모델 카탈로그는 제거했습니다.
- Admin model settings now use AI-provider tabs and multi-select model-kind chips. The full native model catalog is removed from the top of the page.
- 랜딩 페이지에서 히어로 위 영문 문구, 안내 문장의 넓은 자간, 연결선 펄스의 발광 효과, 화살표를 만드는 테두리를 제거하고 가운데 정렬 설명 문단의 줄 길이를 줄였습니다.
- The landing page drops the tracked eyebrow above the hero, wide tracking on the footer tagline, the glow on link pulses and the border-built arrowheads, and narrows the centered description measure.
- 로그인·로그아웃 화면의 영문 장식 문구와 `: : CLOUD WORKSPACE : :`, 대시보드 요약 타일의 청록·보라 아이콘 색, Lumen 빈 채팅 화면의 아이콘 타일을 제거했습니다. 좁은 자간 제목과 11px 미만 글자(채팅·프로젝트 라벨)를 정리했습니다.
- SSO 콜백의 "로그인 처리 중…" 안내가 제목과 진행 표시에 두 번 보이던 것을 한 번만 보이게 하고(접근성 상태 알림은 유지), 진행 표시를 제목과 같은 왼쪽에 맞췄습니다.
- Login/logout drop the tracked English eyebrows and the decorative `: : CLOUD WORKSPACE : :` index, dashboard stat tiles drop their cyan/violet icon colors, and the empty Lumen chat drops its icon tile. Crushed heading tracking and text under 11px (chat and project label) are corrected.
- The SSO callback shows "로그인 처리 중…" once instead of twice (the accessible status is kept) and aligns the progress bar with the title.
- 대시보드 사용 추세 카드와 VM 모니터링 차트 카드가 제거된 지표 줄 때문에 남기던 빈 공간을 없앴습니다. 같은 조건에서 측정한 높이는 사용 추세 카드 278px → 182px, VM 모니터링 차트 영역 최소 256px → 120px입니다. 사용 추세 카드는 로딩·빈 상태에서도 높이가 같고, VM 모니터링 카드는 최소·평균·최대 줄과 읽기/쓰기 범례가 도착하면 그만큼 높이가 늘어납니다.
- The dashboard usage-trend cards and the VM monitoring chart cards no longer reserve blank space for the removed metric lines. Measured under identical conditions, a usage-trend card goes from 278px to 182px and the VM monitoring chart area from a 256px minimum to 120px. Usage-trend cards keep the same height while loading or empty; VM monitoring cards grow when the min/avg/max row and the read/write legend arrive.

## [1.32.31] - 2026-11-22

### Changed

- Kolla 이미지 선택 readiness 오류에 첫 targeted controller를 표시하고, 이미 play에서 빠졌다면 앞선 `fatal`을 확인하도록 안내합니다.
- Kolla image-selection readiness errors now name the first targeted controller and direct operators to its earlier `fatal` if it has left the play.
- Afterglow 사전검사는 유효한 Keystone v3 version document의 HTTP 200과 v3 version discovery의 HTTP 300을 허용합니다. 그 밖의 300, 5xx, 잘못된 응답, TLS·연결 오류는 계속 차단합니다.
- The Afterglow precheck accepts HTTP 200 with a Keystone v3 version document or HTTP 300 with v3 version discovery. Other 300 responses, 5xx, malformed documents, TLS and connection errors still fail closed.
- 모든 차트에서 "차트 데이터 보기" 표를 없앴고, VM 모니터링 카드에서 차트 아래 `소스 · 상태 · 단위 · Gnocchi 상태` 문구와 최소·평균·최대 행의 수집 상태를 제거했습니다. 범위 일부만 수집된 측정에는 짧은 경고가 남습니다.
- Every chart drops its "View chart data" table. VM monitoring cards also remove the `source · status · unit · Gnocchi status` text and collection states beside min/avg/max; partial-coverage measurements retain a short warning.

## [1.32.30] - 2026-11-20

### Added

- 관리자 모델 설정을 모델 종류별 탭(텍스트·음성·이미지 등, 모델이 있는 종류만)으로 나누고, 탭 안에서는 프로바이더 순서로 묶어 보여 줍니다. 마지막 탭을 브라우저에 기억합니다.
- Admin model settings are split into per-kind tabs (text, audio, image and so on, only kinds that have models), with models grouped by provider inside a tab. The last tab is remembered in the browser.
- API 키 풀 관리의 계정·키 설정(우선순위, 가중치, 할당량 그룹, 허용 모델 ID·작업, 만료·대기 종료 시각, 세대, 현재 엔드포인트, 키 상태)을 항목명과 설명으로 표시하고, 계정과 키를 우선순위 순으로 정렬해 `선택 순서`를 표시합니다.
- The API key pool shows each account and key setting (priority, weight, quota group, allowed model IDs and operations, expiry, cooldown end, generation, current endpoint, key state) with a name and explanation, sorts accounts and keys by priority, and shows `선택 순서` (selection order) under the priority policy.
- Drover 클러스터 상세에 격자/목록 보기를 추가했습니다. 컨트롤 플레인·워커 VM이 같은 네트워크 슬래브에 놓이고, 포트별 보안 그룹, Kubernetes Service 포트, 연결된 Cinder 볼륨(부트/CSI는 이름 기반 추정), Manila 연결, 최근 측정 RX/TX를 보여 줍니다. PVC/PV 바인딩은 Drover가 제공하지 않아 알 수 없음으로 표시합니다.
- Drover cluster detail adds a grid/list view. Control-plane and worker VMs share network slabs and show per-port security groups, Kubernetes Service ports, attached Cinder volumes (boot/CSI inferred from names), Manila associations and the latest measured RX/TX. PVC/PV bindings are shown as unknown because Drover does not report them.
- 인스턴스 네트워크 격자에 연결된 볼륨과 파일 공유(Manila) 노드를 추가했습니다. 기록된 연결이며 게스트 마운트나 트래픽을 보장하지 않습니다.
- The instance network grid adds attached volume and file share (Manila) nodes. They are recorded attachments, not guest mounts or traffic.
- 공급자 API 키 풀에 계정과 API 키를 구분하는 라벨, 등록일, 키별 이번 달(UTC) 원장 사용량과 마지막 사용 시각, 계정·공급자 월 합계를 추가했습니다. 해당 필드가 없는 이전 Lumen에서는 `알 수 없음`으로 표시합니다.
- The provider key pool adds labels that tell accounts from API keys, registration dates, per-key UTC month ledger usage and last use, and account and provider month totals. Lumen versions without these fields show `알 수 없음` (unknown).

### Changed

- 인스턴스 격자의 보안 그룹을 인스턴스 전체 영역이 아니라 각 포트의 네트워크 슬래브 위 포트 옆에 그립니다. 외부 소스·egress 노드는 선택한 그룹에서만 펼칩니다. 인스턴스 상세는 파일 공유 연결 조회를 폴링마다 한 번 더 호출합니다.
- The instance grid draws security groups beside each port on its network slab instead of one instance-wide zone, and expands external sources and egress only for the selected group. Instance detail makes one more file share association read per poll.

### Removed

- 대시보드 사용 추세 카드의 “차트 데이터 보기”와 “텔레메트리 수집 상태” 펼침을 제거했습니다. 오류·부분 수집·갱신 실패 상태는 짧은 문구로 유지합니다.
- The dashboard usage trend cards no longer show the chart data and telemetry collection disclosures. Error, partial and refresh-failure states stay as short text.
- `/dashboard/usage` 추세 카드와 인스턴스별 행에서 텔레메트리 소스·네이티브 상태·네이티브 범위 안내 줄을 제거했습니다. 수집 안 됨·부분 수집·실패 상태 문구는 유지합니다.
- The `/dashboard/usage` trend cards and per-instance rows drop the telemetry source, native state and native scope lines. No-data, partial and failure text stays.

## [1.32.29] - 2026-11-19

### Added

- 채팅 설정 API 키에 SDK 예제 패널을 추가했다. OpenAI·Anthropic·Gemini SDK의 Python·JavaScript·curl 예제는 배포에 설정된 공개 Lumen 주소로 채워지며 주소가 없으면 표시하지 않는다. 문서에 [Lumen API를 SDK로 사용하기](docs/lumen-sdk.md) 튜토리얼과 실행 가능한 `docs/examples/lumen-sdk` 예제·smoke runner를 추가했다.
- Chat settings API keys add an SDK examples panel. Python, JavaScript and curl examples for the OpenAI, Anthropic and Gemini SDKs use the deployment's configured public Lumen URL and stay hidden when none is configured. The docs add the [Using the Lumen API with SDKs](docs/en/lumen-sdk.md) tutorial and runnable `docs/examples/lumen-sdk` examples with a smoke runner.
- API 키는 웹 검색 도구 권한을 가질 수 없으므로 Perplexity Sonar 등 웹 검색 모델은 대시보드 채팅에서만 사용할 수 있다. SDK 튜토리얼과 예제에서 제외했다.
- API keys cannot hold the web-search tool permission, so Perplexity Sonar and other web-search models are available only in dashboard chat. The SDK tutorial and examples exclude them.

### Changed

- 좁은 화면에서 안내문 본문을 유지하고 동작 버튼을 아래 줄로 배치한다. 서비스 키 발급 양식은 도메인 정책 기반 권한과 서비스 키 발급 버튼을 명확히 표시하며, 프로바이더 보조 텍스트의 대비를 높인다.
- Alerts keep readable body text and wrap actions below on narrow screens. The service-key form labels domain-policy permissions and service-key issuance explicitly, and provider secondary text uses readable contrast.
- 개인 프로젝트(Personal 도메인)에는 크레딧 풀이 없으므로 대시보드 채팅과 Studio는 조직(도메인) 생성 또는 조직 프로젝트 전환 안내를 미리 표시하고 전송·실행을 비활성화한다. 안내에서 리소스 선택 창을 열 수 있고, 도메인 만들기 정책이 허용하면 조직 만들기로 바로 이동한다. 대화 기록·에이전트·연결·Vault·API 키 관리는 그대로 사용할 수 있다. Lumen의 `domain_credit_insufficient`는 상태 코드와 관계없이 개인 프로젝트에서는 같은 안내로, 조직에서는 도메인 관리자·시스템 관리자에게 충전을 요청하라는 메시지로 표시한다.
- The Personal domain has no credit pool, so dashboard chat and Studios show up-front guidance to create an organization (domain) or switch to an organization project and disable send and run. The notice opens the resource chooser and, when the create-domain policy allows, goes straight to organization creation. History, agents, connections, Vault, and API key management stay usable. Lumen's `domain_credit_insufficient` maps, at any status, to the same guidance in personal projects and to a request for a domain manager or system administrator top-up in organizations.
- 개인 프로젝트에서도 대화의 버전 이동과 분기는 사용할 수 있으며, 과금되는 재시도·재생성만 비활성화한다. 실시간 relay는 Lumen의 애플리케이션 종료 코드(`4000`–`4999`)와 `1000`·`1001`·`1008`·`1011`을 123바이트 이내 사유와 함께 브라우저에 전달하고 그 밖의 종료는 `1011`로 바꾼다. 실시간 세션이 `4429 domain_credit_insufficient`로 끝나면 같은 개인·조직 안내를 표시한다.
- Version browsing and fork stay usable in personal projects; only billed retry and regenerate are disabled. The realtime relay passes Lumen's application close codes (`4000`–`4999`) and `1000`/`1001`/`1008`/`1011` with a reason of at most 123 bytes, and turns any other close into `1011`. A realtime session closed with `4429 domain_credit_insufficient` shows the same personal or organization guidance.
- Lumen CLI 설치기는 Afterglow 시작 시 배포의 공개 Lumen 주소를 포함한다. Codex·Claude Code 자동 설정 명령에는 URL 옵션이 없으며, 공개 주소가 없으면 명령을 표시하지 않는다.
- Lumen CLI installers embed the deployment's public Lumen URL at Afterglow startup. Codex and Claude Code setup commands take no URL options and stay hidden when no public URL is configured.
- Lumen 개인 키는 프로젝트에 묶이지 않는다. 도메인 매니저는 서비스 키와 선불 풀 한도를 관리하고, 시스템 관리자는 도메인 풀을 충전하고 서비스 키를 조회한다.
- Lumen personal keys are project-independent. Domain managers manage service keys and pool limits; system administrators top up domain pools and inspect service keys.
- 채팅 기록, 에이전트, 메모리 및 도구 연결은 같은 도메인의 프로젝트 전환 시 유지된다. 사용량 기록과 클라우드 도구는 선택한 프로젝트를 사용한다. 연결 관리에서 보관된 개인 연결과 도구를 복원할 수 있으며, 조직 항목은 권한을 확인한 관리자가 복원한다.
- Chat history, agents, memory and tool connections persist across project switches in a domain. Usage attribution and cloud tools follow the selected project. Manage connections can restore archived personal duplicates; authorized managers can restore organization duplicates.
- 채팅·에이전트·Studio에서 공급자를 먼저 선택하고 등록 모델을 고른다. 공급자가 다른 동명 모델은 별도 선택지로 표시하며 실행에서도 정확한 등록 모델을 사용한다.
- Chat, agents, and Studios select a provider before a registered model. Same-name models from different providers stay distinct during selection and execution.
- 같은 도메인에서 프로젝트를 전환해도 선택한 채팅 모델의 웹 검색과 추론 강도 설정을 유지한다. 새 카탈로그가 도착하면 모델이 지원하는지 다시 검사한다.
- Switching projects within a domain keeps the selected chat model's web search and reasoning effort settings. The new catalog revalidates both options once it loads.
- 대시보드 채팅·에이전트·재생성 모델 선택은 Lumen의 `domain_billing` 준비 상태를 따른다. 도메인 과금이 준비되지 않은 모델은 사유(가격 미설정·출력 한도 미적용·컨텍스트 한도 미설정)와 함께 비활성으로 표시하고 자동 선택하지 않는다. 저장된 모델이 준비되지 않으면 첫 준비 모델로 전환하고 안내하며, Lumen의 422 `domain_billing` 거부도 같은 사유로 표시한다. 관리자 모델 목록은 도메인 과금 준비 배지와 가격·기능 편집 바로가기를 보여 준다. `domain_billing`이 없는 이전 Lumen 모델은 준비된 것으로 취급한다.
- Dashboard chat, agent, and regenerate model pickers follow Lumen's `domain_billing` readiness. Models that are not ready for domain billing stay visible but disabled with their reason (pricing, output limit, or context limit) and are never auto-selected. A remembered model that becomes unready falls back to the first ready model with a notice, and Lumen's 422 `domain_billing` refusal shows the same reason. The admin model list shows a domain billing readiness badge with pricing and capability editor shortcuts. Models from older Lumen without `domain_billing` count as ready.
- 채팅 설정의 메모리를 Agent Vault로 교체했다. 도메인·전역 노트 검색, 버전 확인, 충돌을 보호하는 편집, 추가 전용 기록과 `memory.md` 내보내기를 지원한다. 대시보드 로그인 세션과 Vault를 지원하는 Lumen이 필요하다.
- Agent Vault replaces chat memory settings with scoped note search, revision history, conflict-safe editing, append-only records, and `memory.md` export. Requires a dashboard session and a Vault-capable Lumen deployment.
- Agent Vault에서 채팅 프로젝트를 선택해 해당 프로젝트의 메모리를 검색·조회·수정하거나 새 노트를 만들 수 있다.
- Agent Vault can search, read, edit, and create notes restricted to one chat project.
- Agent Vault는 Afterglow와 Lumen 사이의 서명된 인증 요청만 허용한다. 두 서비스에 같은 비공개 ingress 키를 설정해야 한다.
- Agent Vault requires signed Afterglow-to-Lumen requests. Configure the same private ingress key on both services.
- 이미지 모델 가격은 요금 적용 방식을 토큰 단위와 이미지 단위 중에서 고른다. 토큰 단위는 텍스트 토큰(입력·캐시 입력)과 이미지 토큰(입력·캐시 입력·출력)을 USD / 1M tokens로 표시하고, 검토 화면은 공식 가격을 출처와 함께 미리 채워 수정한 항목만 수동 가격으로 저장한다. OpenAI 이미지 토큰 방식은 예약 상한을 비워 둘 수 있다. Leaf 단위 가격 재정의를 지원하는 Lumen이 필요하다.
- Image model pricing chooses per-token or per-image billing. Per-token billing shows text tokens (input, cached input) and image tokens (input, cached input, output) in USD / 1M tokens; review prefills official prices with provenance and saves only edited fields as manual overrides. OpenAI image token billing can leave the reservation cap blank. Requires a Lumen release with per-field price overrides.
- 서비스 키 발급 화면은 Lumen의 도메인 관리자 전용 서비스 키 발급 정책(`allowed_scopes`, `default_scopes`)만 사용하고, 개인 키 화면은 개인 발급 정책을 유지한다.
- The service-key form uses only Lumen's manager-only service-key issuance policy (`allowed_scopes`, `default_scopes`); the personal-key form keeps the personal policy.
- 도메인 풀 충전은 보내기 전에 관리자·도메인별 복구 기록(일회용 키·금액·메모)을 브라우저에 저장하고, 저장하지 못하면 보내지 않는다. 응답을 잃은 충전은 Lumen 원장 조회로 재확인하며, 확인되지 않은 동안에는 같은 키 재시도만 허용한다. Web Locks를 지원하는 브라우저는 탭 사이에서 복구 기록의 확보와 해제를 직렬화한다. 다른 키의 기록을 발견하면 덮어쓰거나 지우지 않는다.
- Domain pool top-ups persist a per-admin, per-domain recovery record (idempotency key, amount, note) in the browser before sending and send nothing if it cannot be stored. A top-up whose reply was lost is rechecked against the Lumen ledger; until confirmed, only a same-key retry is offered. Browsers with Web Locks serialize recovery record claims and releases across tabs. A tab that finds another key's record does not overwrite or clear it.
- Lumen 설치기가 관리하는 Codex 프로필과 대시보드의 Codex 실행 명령은 `web_search = "disabled"`를 사용한다. Lumen API 키는 공급자가 실행하는 도구를 403 `server_tool_not_allowed_for_key`로 거절하며, SDK 튜토리얼에 클라이언트 도구 호출과 거절되는 서버 도구를 정리했다.
- Codex profiles managed by the Lumen installers and the dashboard Codex commands use `web_search = "disabled"`. Lumen API keys refuse provider-executed tools with 403 `server_tool_not_allowed_for_key`; the SDK tutorial documents client tool calling and the refused server tools.
- 채팅 설정 사용량은 행과 합계를 결제 주체(개인 지갑·도메인 풀)로 표시한다. 기본 보기는 모든 결제 주체에 걸친 내 사용량이며, 도메인 매니저는 "내 사용량 / 도메인 사용량"을 전환해 도메인 풀 사용량(`scope=domain`)을 볼 수 있다. Lumen이 권한을 거절(403 `domain_manager_required`)하면 안내와 함께 내 사용량으로 돌아간다. 사용량 BFF 응답은 모두 `no-store`다.
- Chat settings usage labels rows and totals by payer (personal wallet or domain pool). The default view is your own usage across every payer; domain managers can switch between "My usage" and "Domain usage" to see the domain pool (`scope=domain`). If Lumen refuses (403 `domain_manager_required`), the page returns to your own usage with a notice. All usage BFF responses are `no-store`.
- 채팅 헤더와 채팅 설정은 현재 도메인의 선불 풀(`domain_pool`)을 결제 주체와 관계없이 모든 구성원에게 보여 준다. 잔액이 남아 있지만 비활성인 풀은 월 한도가 없어도 경고한다. 헤더 막대는 풀 월 한도의 사용률을 우선하고, 풀이 무제한이면 내 월 한도의 사용률을 표시한다. 내 월 한도는 설정되어 있으면 별도 줄에도 표시한다. 풀이 없는 도메인(개인 도메인 포함)에는 풀 줄을 표시하지 않으며, `domain_pool`이 없는 이전 Lumen에서는 기존 표시를 유지한다.
- The chat header and chat settings show the current domain's prepaid pool (`domain_pool`) to every member regardless of who paid. An inactive pool that still holds credits is flagged even if it has no monthly limit. The header bar shows usage against the pool limit, or against your own monthly limit if the pool is unlimited. Your own monthly limit also appears separately when set. Domains without a pool (including the Personal domain) show no pool line, and older Lumen without `domain_pool` keeps the previous display.

### Deployment

- Lumen 0.6.21 이상이 필요하다(Vault, 도메인 크레딧 풀, 서비스 키 발급 정책, 충전 원장 조회, 모델 `domain_billing`). Lumen을 먼저 배포하며, 두 배포 사이에는 1.32.28의 메모리 설정 화면과 대시보드 메모리·Vault 도구가 동작하지 않는다.
- 새 설정: `[services] lumen_ingress_secret`(`SERVICE_LUMEN_INGRESS_SECRET`, 32바이트 이상)은 Lumen의 `LUMEN_AFTERGLOW_INGRESS_SECRET`과 같은 값이어야 한다. Kolla는 보호된 plugin secrets 파일의 `lumen_afterglow_ingress_secret` 하나에서 두 서비스에 전달하며, append-only 초기화 도구 `generate_ingress_secret`이 비어 있을 때만 채운다. `[services] lumen_external_url`(`SERVICE_LUMEN_EXTERNAL_URL`, Kolla `lumen_external_url`)은 CLI 설치기의 공개 Lumen 주소다. 비워 두면 자동 설정 명령을 표시하지 않는다.
- 새 DB migration은 없다. 공개 `/install/lumen.sh`·`/install/lumen.ps1`은 frontend가 backend `/api/v1/install/*`로 전달하므로 새 HAProxy 규칙이 필요 없다.
- Requires Lumen 0.6.21 or later (Vault, domain credit pools, service-key issuance policy, top-up ledger lookup, model `domain_billing`). Deploy Lumen first; between the two rollouts the 1.32.28 memory settings page and dashboard memory/Vault tools do not work.
- New settings: `[services] lumen_ingress_secret` (`SERVICE_LUMEN_INGRESS_SECRET`, at least 32 bytes) must equal Lumen's `LUMEN_AFTERGLOW_INGRESS_SECRET`. Kolla passes one `lumen_afterglow_ingress_secret` from the protected plugin secrets file to both services; the append-only initializer `generate_ingress_secret` fills it only when unset. `[services] lumen_external_url` (`SERVICE_LUMEN_EXTERNAL_URL`, Kolla `lumen_external_url`) is the public Lumen base for CLI installers; empty hides the automatic setup commands.
- No new DB migration. Public `/install/lumen.sh` and `/install/lumen.ps1` are served by the frontend through the backend's `/api/v1/install/*`, so no new HAProxy rule is needed.

## [1.32.28] - 2026-11-18

### Added

- 네트워크 토폴로지, 인스턴스 네트워크·보안 그룹, Waygate VPN 화면에 읽기 전용 등각 그리드 보기를 추가했다. 그리드가 기본 보기이며 기존 레인/캔버스/목록 보기와 편집 기능은 그대로 유지한다. 움직이는 점은 설정된 경로이며 실시간 트래픽이나 연결 가능 여부가 아님을 범례에 항상 표시한다.
- Network topology, instance networking and security groups, and Waygate VPN add a read-only isometric grid view. Grid is the default; existing lane, canvas and list views keep every editing action. The legend always states that moving dots show configured paths, not live traffic or reachability.

### Changed

- 채팅 설정의 MCP·도구 화면을 찾아보기 / 연결됨 / 관리 탭, 검색·유형 필터, 간결한 카탈로그 행과 별도의 연결 목록으로 단순화했다. 권한, 동의, 활성화 버전과 샌드박스 선택 동작은 바뀌지 않는다.
- Chat settings MCP and tools pages use Browse / Connected / Manage tabs, search and type filters, compact catalogue rows and a separate connected list. Permission, consent, activation-version and sandbox-selection behavior is unchanged.

### Fixed

- 관리자는 롤백이 확인된 라이브 마이그레이션의 ERROR 인스턴스를 안전 점검 뒤 복구할 수 있다. 정지된 게스트는 ERROR에서 HARD 재부팅 한 번만 수행하고, 실행 중인 게스트는 상태만 재설정한다. 확인 화면의 계획 지문이 바뀌거나 쓰기 직전 Nova 상태가 달라지면 아무것도 변경하지 않으며, 응답이 유실된 요청은 재시도하지 않고 Nova에서 관찰한 결과를 표시한다.
- Admins can recover ERROR instances after verified live migration rollback. Stopped guests get exactly one HARD reboot from ERROR; running guests get a state reset only. A changed plan fingerprint or Nova state before a write changes nothing, and a request whose response was lost is never retried; the result shows the observed Nova state.

### Deployment

- DMS Lab 컨트롤러 3대에 Afterglow 1.32.28을 15:29:16–15:31:14 UTC에 배포했다. Lumen은 0.6.20 그대로이며 새 DB migration, 설정 키, Lumen 요구 버전 변경은 없다. [릴리즈 노트](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.28) 및 [`docs/testing.md`](docs/testing.md)에 배포·복구 수신증과 운영 UI 검증 한계를 기록했다.
- Deployed Afterglow 1.32.28 to three DMS Lab controllers at 15:29:16–15:31:14 UTC. Lumen remains at 0.6.20. No new DB migration, configuration key or Lumen requirement. See the [release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.28) and [`docs/testing.md`](docs/testing.md) for rollout and recovery receipts and production UI verification limits.

## [1.32.27] - 2026-11-18

### Added

- Image Studio가 모델별 크기·품질·배경·압축, GIF/SVG, 여러 참조 이미지, 마스크/마크업 및 출력 비용 견적을 지원한다.
- Image Studio adds model-specific size, quality, background and compression, GIF/SVG, multiple reference images, masks or markup, and output cost estimates.
- Realtime Studio에 통역, GPT-Live 및 지원 모델의 대화 중 이미지 입력을 추가했다. 실시간 함수 호출은 Lumen native API에서만 지원한다.
- Realtime Studio adds translation, GPT-Live, and image input in supported conversations. Realtime function calling is available through the native Lumen API only.

### Security

- 브라우저 마이크 요청은 같은 출처에서만 허용하며 사용자 동의가 필요하다. 카메라와 위치 정보는 계속 차단한다.
- Browser microphone requests are same-origin only and still require user consent. Camera and geolocation remain denied.

### Changed

- OpenAI 이미지 모델은 Lumen 0.6.20 카탈로그의 공식 토큰 단가로 표시되어 관리자 수동 단가 없이 실행 준비 상태가 된다. GPT-6.2 Sol/Astra 추론 강도 선택지는 Lumen이 제공하는 값만 쓰며 `none`은 표시하지 않는다.
- OpenAI image models show official token prices from the Lumen 0.6.20 catalog and become ready without manual prices. GPT-6.2 Sol/Astra reasoning choices come from Lumen and never include `none`.

### Deployment

- DMS Lab 컨트롤러 3대에 Lumen 0.6.20을 먼저 배포한 뒤 Afterglow 1.32.27을 11:32:07–11:34:00 UTC에 반영했다. 새 DB migration은 없다. [한영 릴리즈 노트](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.27) 및 [`docs/testing.md`](docs/testing.md)에 수신증을 기록했다.
- Deployed Afterglow 1.32.27 to three DMS Lab controllers at 11:32:07–11:34:00 UTC after Lumen 0.6.20. No new DB migration. See the [bilingual release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.27) and [`docs/testing.md`](docs/testing.md) for receipts.

## [1.32.26] - 2026-11-18

### Added

- Decision Studio에서 Gemini Decision 1을 지원한다. 텍스트·JSON 텍스트·이미지로 예/아니요, 선택, 점수를 평가하고 신뢰도·확률·사용량·예상 비용을 표시한다. Gemini 요청은 인코딩 후 20 MiB까지 허용하며 모델 레지스트리는 입력 토큰 단가만 받는다. 기존 OpenAI 흐름은 유지한다.
- Decision Studio supports Gemini Decision 1 with text, JSON-as-text, and images. View typed answers, confidence, token usage, and estimated cost. Gemini requests allow up to 20 MiB after encoding; the model registry uses input-token pricing only. The OpenAI workflow is unchanged.

### Deployment

- DMS Lab 컨트롤러 3대에 Lumen 0.6.19를 먼저 배포한 뒤 Afterglow 1.32.26을 07:39:44–07:41:38 UTC에 반영했다. 새 DB migration은 없다. [한영 릴리즈 노트](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.26) 및 [`docs/testing.md`](docs/testing.md)에 수신증을 기록했다.
- Deployed Afterglow 1.32.26 to three DMS Lab controllers at 07:39:44–07:41:38 UTC after Lumen 0.6.19. No new DB migration. See the [bilingual release](https://github.com/openstack-afterglow/openstack-afterglow/releases/tag/1.32.26) and [`docs/testing.md`](docs/testing.md) for receipts.

## [1.32.25] - 2026-11-18

### Changed
- 시스템 관리자 부여 직후 Keystone의 computed-assignment 캐시에 가려진 사용자 grant를 직접 system-role 조회와 660초 Redis 후보 힌트로 확인한다. 부여·회수 결과를 표시하고 목록·배너를 같은 최신 snapshot에서 갱신한다. 힌트는 권한을 부여하지 않으며, Afterglow 외부 변경의 즉시 발견은 보장하지 않는다.
- 임베딩 등록·단가 수정에서 숨은 미디어·출력 가격을 제거하고 입력 토큰 단가만 전송한다. 모델 레지스트리와 이미지·오디오 Studio가 저장소·스캐너 미설정, 경로·과금 기준 미준비, 단가 누락을 같은 실행 준비 메시지로 표시한다.
- Lumen 채팅의 공개 작업 내역을 완료 후와 대화 재열기에도 보존한다. 답변 준비 중 표시, 실제 경과 시간의 실시간 작업 패널, 본문 안 권한 요청을 제공하고 완료하면 "N초 동안 작업함" 한 줄로 접으며 다시 열 수 있다. 위치가 확정되지 않은 임시 실행과 SSE 단절 후에도 정확한 대기 승인만 표시하고, 만료·결정 완료·종료된 요청은 조작할 수 없다. 손상된 기록은 가짜 빈 기록 대신 사용 불가로 표시한다.
- Audio Studio에서 지원되는 실시간 전사 모델을 마이크로 사용할 수 있도록 기존 실시간 화면과 native signed-ticket 경로를 확장했다. 입력 전용 단가·모드 검증, PCM tail flush, 구간별 미확정/확정/실패 구분과 종료 drain을 적용하며 기존 음성 대화·권한·정산·소유자 정리를 유지한다. 이미지 모델 단가 입력 회귀 테스트를 추가했다.
- 모델 설정에 Lumen 네이티브 카탈로그(공식 출처·확인일·카탈로그 버전)와 모델별 실제 가격 출처를 표시한다. 공급자 설정은 OpenAI·Anthropic·Gemini·Perplexity와 기존 구독 인증만 제공하고, 서드파티는 OpenAI/Anthropic 호환 API(사용자 지정 base)로만 등록하며 모델 가격을 직접 입력해야 한다. 네이티브 모델은 "공시 가격 따르기"로 저장 단가를 비울 수 있다. models.dev 가져오기 화면과 BFF 경로를 제거했다(이제 404).
- `/dashboard/chat/decisions` Decision Studio를 추가한다. Decisions 기능이 있는 접근 가능한 모델을 고르고 텍스트·JSON·이미지 입력과 predicate·choice·score 질문을 구성해 확률·선택·점수·거절과 실제 usage·비용을 확인한다. 요청은 로그인한 BFF `POST /api/v1/chat/decisions`를 거치며 입력과 답변은 저장하지 않는다.
- Lumen 도구 설정에 GitHub MCP Registry 기반 카탈로그(GitHub·Notion·Playwright·Markitdown 등)를 추가하고 개인·조직·전역 연결 상태를 나눠 보여 준다. 조직 연결은 해당 도메인 관리자(또는 human 시스템 관리자)만 설정하며 구성원에게 비밀값을 노출하지 않는다. 채팅 입력의 관리형 도구 선택기는 고른 sandbox 도구 이름만 `features.tool_policy.enabled_sandbox_tools`로 보내며, 선택하지 않으면 sandbox를 만들지 않는다.
- Lumen 모델 종류에 텍스트 임베딩을 추가하고 `/dashboard/chat/embeddings` Embedding Studio를 제공한다. 모델·차원·가격 권한을 다시 확인한 뒤 1–16개 입력을 취소 가능한 요청으로 처리하며, 벡터 미리보기·norm·cosine similarity·usage/cost와 JSON 복사·다운로드를 보여 준다. 브라우저 요청은 로그인한 Lumen BFF를 거치며 응답에 no-store를 적용한다. Live provider/production 검증은 포함하지 않는다.

- 프런트엔드 런타임 이미지를 `node:20-alpine`에서 `node:22-alpine`으로 올리고(Node 20은 2026년 4월 지원 종료), 태그 푸시 시 쓰는 `setup-node`도 22로 맞췄다. 운영 이미지는 다음 릴리스 빌드부터 바뀐다. 이에 맞춰 `Promise.withResolvers()`(4곳)와 `Map.groupBy()`(1곳)를 적용했다.
- 프런트엔드 30개 파일의 `[...x].sort()` 복사 정렬을 `toSorted()`로, `[...x].reverse().find()`를 `findLast()`로 바꿨다. 수신자가 배열로 선언된 곳만 바꿨고 동작은 같다. 지연 측정 스크립트(`scripts/latency/api-lane.mjs`)는 `AbortSignal.timeout()`을 쓰며 `deadline` 분류는 그대로다. `withCleanup`은 정리 실패를 다시 던질 때 `{ cause }`를 붙인다.

## [1.32.24] - 2026-11-17

### Fixed

- MCP 동의 화면에서 연결된 도메인이 기본으로 선택되도록 했다. 세션의 도메인 목록에 현재 도메인이 빠져 있어도 목록에 포함된다.
- MCP 동의 화면에서 도메인을 바꾸면 전체 화면이 다시 로딩되며 첫 단계로 돌아가던 문제를 고쳤다. 이제 「도메인 변경」 버튼 없이 선택하는 즉시 프로젝트 표 영역만 로딩 표시 뒤 새 도메인의 프로젝트로 바뀌고, 권한 단계·기간 선택은 유지된다. 실패하면 이전 도메인 선택으로 되돌린다.
- MCP 동의 화면에서 생성 또는 업데이트를 선택하면 같은 프로젝트의 읽기가 자동으로 선택되며, 쓰기 작업이 선택된 동안에는 읽기를 해제할 수 없다. 서버도 저장하는 프로젝트별 작업에 읽기를 항상 포함하고, 이전에 생성·업데이트만 저장된 선택도 읽기를 허용한다.
- 멤버·리더 권한의 MCP 키에서 볼륨 백업 조회·목록·삭제(미리보기 포함) 도구가 "MCP volume backup data is unavailable"로 실패하던 문제를 고쳤다. Cinder가 멤버·리더 세션에는 백업의 `project_id`를 숨기므로 소유권을 증명하지 못했다. 이제 소유자가 보이지 않을 때만 토큰이 정확히 그 프로젝트로 인증되었다는 증명과 부모 볼륨의 프로젝트 소유 확인을 함께 통과하면 허용한다. 보이는 다른 프로젝트 소유자와 증명 없는 연결은 이전처럼 거부한다.

## [1.32.23] - 2026-11-16

### Added

- 볼륨 목록 요약에 볼륨 백업 개수·용량과 스냅샷 용량을 추가했다. 백업·스냅샷 용량은 Cinder가 보고하는 원본 볼륨 크기의 합계이며 실제 저장 공간 사용량이 아니다. 목록을 읽지 못하면 0 대신 `—`로 표시한다.
- 키가 있는 표 행에 새로고침 모션을 추가했다(`$lib/utils/rowMotion`). 새 행은 나타나고, 사라진 행은 사라지며, 값이 바뀐 행만 한 번 강조된다. 변경 없는 행은 그대로 두고 한 번에 여섯 행을 넘는 교체(페이지 이동·필터)는 모션 없이 즉시 바뀐다. `<tr>` 표 행은 사라진 행이 표 레이아웃을 벗어나 셀 폭이 무너지지 않도록 이동 모션 없이 나타남·사라짐만 쓰고, 나머지 행이 제자리로 이동하는 모션은 grid 행(볼륨 목록 등)에만 적용한다. 모션 줄이기 설정을 따른다.

### Changed

- 볼륨 백업·볼륨 스냅샷 화면은 백업(스냅샷)이 있는 볼륨만 목록에 보인다. 저장된 자동 정책만 있는 볼륨은 목록에서 빠지며 볼륨 목록의 자동 백업 설정 링크나 `?volume=`로 계속 열 수 있다. 볼륨 목록에서 백업·스냅샷을 만들면 그때 나타난다. 빈 상태 문구도 이에 맞춰 바꿨다.

### Fixed

- 관리자가 아닌 멤버 세션에서 자동 백업·자동 스냅샷이 모두 `수동`으로 표시되던 문제를 고쳤다. Cinder가 멤버에게 숨기는 `project_id`를 토큰이 범위를 갖는 인증 프로젝트로 채워 분류하며, 다른 프로젝트 소유자·`all_projects` 읽기·증명 없는 읽기는 기존처럼 수동으로 남는다.
- 관리자 Floating IP 표가 자동·수동 새로고침마다 로딩 상태로 바뀌던 문제와, 사용자 관리의 최근 변경 목록이 새로고침마다 로더로 바뀌던 문제를 고쳤다. 같은 범위의 새로고침은 기존 행을 유지한다.
- 키 없이 그려지던 표 몇 곳(관리자 데이터베이스 인스턴스, Key Manager 할당량, 파일 스토리지 접근 규칙 등)에 안정적인 행 키를 지정했다.

## [1.32.22] - 2026-11-16

### Changed

- MCP OAuth 동의 화면에서 프로젝트마다 읽기·생성·업데이트(변경·삭제)를 따로 선택한다. 서비스별 native 권한 세부 목록은 접힌 영역으로 옮겼다.
- 동의 화면의 도메인 변경은 사용 가능한 다른 도메인 목록에서 고르고 같은 승인 요청을 다시 불러온다.
- 원격 호스트에서 실행되는 에이전트(Hermes, OpenClaw)의 승인 완료 방법을 loopback redirect 동의 화면에 안내한다.
- 인스턴스 상세에서 사용 기간 만료일을 생성일 아래에 표시하고, 상단 시작·정지 옆 「기간 연장」 버튼이 사용 기간 편집 창을 연다. 사용 기간 조회 실패는 패널에 재시도와 함께 표시한다. 파일 스토리지 접근 권한·Afterglow 정보 섹션은 제거했다.
- 로그인 시 마지막 작업 공간 재연결을 기본으로 켜고, 끄면 기본 도메인·프로젝트를 직접 지정하도록 했다.
- SSH 키 하나를 기본으로 지정하면 새 인스턴스 생성에서 미리 선택된다. 직접 바꿀 수 있고, 삭제되었거나 없는 키는 자동 선택하지 않는다.
- 계정 세션 목록에 브라우저·주버전, 지역화된 접속 국가와 현재 세션 표시를 추가했다.
- 계정 활동에서 요청·조회·단계별 관측과 OpenStack 알림 echo를 제외하고 리소스 변경·보안 활동만 보여준다.
- 도메인·프로젝트 선택 과정의 독립적인 Keystone 역할 catalog 조회를 병렬화했다. 권한 재검사·세션 발급·실패/취소 안전성은 그대로다.
- 볼륨 백업·스냅샷 화면을 원본 볼륨별 카드로 먼저 보여주고, 볼륨을 열면 포인트마다 생성 시각·자동/수동(주기)·전체/증분·생성자를 표시한다. 자동 정책은 해당 볼륨 상세로 옮겼다.
- 수동 백업 생성에서 전체/증분을 명시적으로 고르며, 전체 백업이 없으면 증분을 막는다. 스냅샷은 copy-on-write 증분 방식임을 안내하고 독립 사본은 전체 백업으로 연결한다.
- 자동 백업 정책이 일별은 증분, 주별·월별은 전체로 만들고, 체인 길이를 일별 보관 개수로 제한해 새 전체로 회전한다. 보관 정리는 의존 백업부터 지우고 수동 백업이 의존하는 부모는 보존 초과로 표시한다.

### Fixed

- Palimpsest 0.3.13 이후의 action 전용 정책 응답을 capability로 투영해 "네이티브 정책 응답이 올바르지 않습니다" 오류를 없앴다.

## [1.32.21] - 2026-11-16

### Changed
- 세 번째 시각 정리에서 인스턴스·네트워크·DB·Drover 상세, 계정·MCP, Lumen 설정·도구, 사용량 리포트와 관리자 표/쿼터의 실제 중첩 표·카드·알림을 기존 embedded/flat·구분선으로 정리했다. 제목 단계와 포트 생성창의 접근성 이름을 복원하고, 긴 상세 작업이 tablet 폭을 넘지 않게 했다. 중립 chip·legacy 상태 글자·warm 작업 글자·placeholder 대비를 기존 semantic token으로 바로잡았다. 인증 shell의 로고가 앱 테마를 따르게 하고 기능성 보조 글자를 기존 글자 크기 단계로 올렸다. 튜토리얼 가용성·권한·API·데이터 동작은 바꾸지 않았다. 검증은 로컬 튜토리얼 데이터 기준이다.

## [1.32.20] - 2026-11-16

### Changed
- 개요 후속 대시보드 경로의 중첩 표·카드·알림을 구분선으로 정리하고 프로젝트 설정의 h2/h3 위계를 복원했다. 프로젝트 선택의 중첩 warm 배경을 neutral selection으로 바꾸고 사용량·활동 정보의 다크 대비를 높였다. 튜토리얼 초대가 검색/새로고침을 덮지 않도록 header 흐름에 두며 banner의 warm glow를 제거했다. Drover 설명의 외톨이 줄과 tablet 카드의 긴 상태 overflow를 수정했다. 실제 인스턴스·네트워크·Drover·사용량·프로젝트 설정·볼륨·활동 경로는 로컬 튜토리얼 데이터의 두 테마·두 화면 크기에서 detector 0건이다. `/dashboard/networks`의 404 장식과 mock IAM 권한 redirect는 별도 한계로 남긴다.

### Fixed
- 튜토리얼 시작 버튼과 초대 말풍선이 실제 투어 가용성(`tourAvailability`)을 따르도록 했다. mock에서 실계정으로 전환한 비관리자나 인증·프로젝트 전환 중인 관리자에게 버튼이 보이거나 눌러도 동작하지 않던 문제를 줄이고, 인스턴스 상세 route도 같은 gate를 쓴다.
- 데이터 마운트 테스트의 reader token override3곳을 `try/finally`의 명시 복원으로 격리했다. `client` fixture가 global override를 지운 뒤 `monkeypatch` teardown이 오래된 인증 함수를 되살리던 순서 누수를 고쳤다. 동일 프로세스의 data-mount polluter→익명 인증 victim은 수정 전1passed/1failed, 수정 후2passed이며 제품 인증·API 동작은 바꾸지 않았다.

## [1.32.19] - 2026-11-15

### Fixed
- 자동 백업이 member 권한의 프로젝트 범위 세션에서 Cinder가 숨기는 백업 소유자 속성(`backup:backup_project_attribute` 기본값 `rule:admin_api`) 때문에 실제로 만든 백업을 `unknown`으로 기록하고 추적·정리하지 못하던 문제를 고쳤다. 정확한 프로젝트 범위 증명을 통과한 연결에서만, 소유자 속성이 비어 있는 백업에 증명된 프로젝트를 채워 사용한다. 보이는 다른 소유자는 덮어쓰지 않고 증명 없는 연결과 snapshot 경로는 기존 엄격 규칙을 유지한다.

## [1.32.18] - 2026-11-15

### Fixed
- 자동 백업 시스템 계정 reconciler가 실제 openstacksdk 식별 프록시에 없는 `user_groups`를 호출해 운영에서 `AttributeError`로 inventory가 중단되던 문제를 고쳤다. 사용자 그룹을 Keystone `GET /users/{id}/groups`로 읽고 응답 형식을 검증한다. 테스트 fake가 실제 SDK에 없는 메서드를 만들 수 없도록 실제 프록시 표면 검사 테스트를 추가했다. 실패는 fail-closed였으며 역할·쿼터 쓰기는 일어나지 않았다.

## [1.32.17] - 2026-11-15

### Added
- 자동 Cinder 백업·스냅샷 전용 `afterglow-auto-backup` 시스템 계정을 추가한다. 암호화된 Redis credential, leader/lease 기반 계정·역할 복구, 읽기 전용 변경 보고와 기본 비활성 activation 설정을 제공한다. 다른 operator 작업과 Trove는 기존 계정을 유지한다.
- 사용자·관리자 IAM에서 자동 백업용 시스템 계정을9개 언어로 표시하고 변경·제거·자격 증명 발급·로그인을 차단한다. Personal 프로젝트는 검증된 시스템 계정의 정확한 직접 `member` 할당만 예외로 허용한다.

### Changed
- 프로젝트 전역 볼륨 용량 쿼터의3배를 `backup_gigabytes` 한도로 적용한다(`-1`은 무제한). 새 프로젝트·기존 Afterglow quota writer와 opt-in reconciler가 같은 규칙을 사용하며 typed quota와 백업 개수 제한은 변경하지 않는다. 운영 적용·native 쓰기는 별도 승인이 필요하다.
- 프로젝트 개요의 시각 결함을 같은 로컬 환경(dev `bf81601f`, 튜토리얼 모드)의 전후 렌더링 스캔으로 줄였다(데스크톱 4→0, 모바일 11→0). 14d/7d/24h 선택 토글의 비선택 글자 대비를 라이트 4.1:1에서 5.92:1로 올리고(다크 5.58:1), 카드 안 표·압축 카드·알림이 두 번째 테두리 상자를 만들지 않도록 `ResponsiveTable embedded`와 `Alert flat`를 추가해 최근 인스턴스·차트 데이터 표·사용 기간 알림에 적용했다. 최근 인스턴스 표와 검색 안내 사이 여백을 넓혔다.
- 탄성(overshoot) 이징을 제거했다. `--motion-ease-overshoot`, `MOTION_CSS_VAR.easeOvershoot`, `MOTION_EASING.overshoot`를 삭제하고 `.motion-pop`과 `pop()`이 단일 감속 곡선 `--motion-ease-emphasized`를 쓴다. 제어점이 0..1을 벗어나는 `cubic-bezier`를 거부하는 디자인 규칙 테스트를 추가했다. 운영(1.32.15) 화면에는 별도 배포 전까지 반영되지 않는다.

## [1.32.16] - 2026-11-15

### Changed
- 관리자 전체 볼륨 상세에서 오래된 `creating`/`downloading` 볼륨의 진단, `error` 상태 복구와 명시 강제 제거를 분리한다. 생성30분·이미지 복사6시간 gate, RBD watcher 차단, 정확한 ID/관측 상태 확인과 native 쓰기 전 재검사를 적용한다. 소유 서비스 작업이나 Ceph 잔여 이미지를 직접 제거하지 않는다.
- 로그인·회원가입·계정 찾기 등 인증 화면, 로딩 대기 화면(`LoadingState` surface)과 VM 준비 화면(`VmResourcePreparation`)의 좌측·대기 아트가 마우스 위치에 반응한다. 랜딩 히어로와 같은 `AfterglowOrbit interactive`를 쓴다.
- 로컬 Compose 설정은 루트 `.env`(비밀)와 `afterglow.conf`(비밀이 아닌 설정, `[local]` 허용 키)를 직접 사용한다. `.local-services/` 복사본, 생성 키 파일(`secrets.json`), `lumen.env`, `compose.env`, 정책 디렉터리 mount를 제거했다. `services:config`는 값 대신 출처만 출력하며, 기존 생성 키는 `.env`의 `AFTERGLOW_LOCAL_*`로 옮겼다.
- 인스턴스 생성 사용 기간의 사유 입력란은 기간을 연장했을 때(또는 기존 사유가 있을 때)만 보인다. 백엔드가 사유를 요구하는 조건과 같다.

### Fixed
- 인증 요청의 native session 정리 실패가 이미 완료된 쓰기를 500으로 바꾸지 않도록 했다. 정리 오류는 credential·URL 없는 traceback으로 기록하고 요청 상태와 읽기 메모를 폐기한다.
- 인증 권위 해석의 적용 가능한 그룹·멤버 및 시스템 그룹 assignment 조회를 최대4개씩 선읽기하고, 프로젝트 capabilities·채팅 인가가 동일 요청의 전체 native operation을 재사용한다. 기존 판정·오류 순서와 다음 요청 철회 관측을 유지하며 요청 간 권위 cache/TTL은 추가하지 않는다. Client/catalog identity 메모의 소유 객체는 무효화·close까지 보존한다. 로컬 지연 fake의 세 경로 호출 수는 `/auth/me`41→41, capabilities79→41, conversations44→41이며 운영 개선은 아직 측정하지 않았다.
- 자동 Cinder backup/snapshot의 target 연결 인증 거부(Unauthorized/Forbidden)는 볼륨/lane별 공유 Redis300초 backoff·window당 한 번의 project 경고와 기존 정책의 error/last_error로 표시한다. 상태 기록·성공 후 해제는 lease/revision으로 fence하고 다른 볼륨·Cinder 조회/reconcile의 기존 주기는 유지한다. 실제 target-project token scope와 생성 응답 owner를 확인하며 admin-project 인증으로 대체하지 않는다. Live 프로젝트의 서비스 계정 role 누락은 자동 권한 부여로 우회하지 않으므로 별도 운영 승인이 필요하다.
  - 범위는 Cinder뿐이다. Trove `db_auto_backup._execute_tick`의 lazy target 인증에는 여전히15초401 반복·정책 오류 비표시의 잠재 위험이 있고 미구현이다.2026-11-15 운영 읽기 전용 관측은 DB 백업 정책0개(`cron_next`1/`dispatch`4), 최근30분 관련 로그0건이었다. 향후 필요하면 eager target-scoped 인증·공유300초 backoff·fenced `last_error`를 적용해야 한다.
- Lumen 내장 Afterglow MCP 실행 중 application credential 인증이 Keystone 401/404로 거절되면, 비밀 없는 구조화 경고와 최대 7일 Redis 관측을 남기고 연결 목록에 경고 및 비활성화 후 재활성화 안내를 표시합니다. 같은 grant의 실제 native 인증과 도구 실행이 성공하면 관측을 best effort 제거하며, flag가 없으면 Redis 삭제를 쓰지 않습니다. 기존 실행 HTTP 응답·승인 권위는 유지하며 자동 폐기·재발급은 하지 않습니다.
- When Keystone rejects application-credential authentication with 401/404 during built-in Lumen MCP execution, record a secret-free warning and Redis observation lasting up to seven days, and show connection recovery guidance. A successful native-authenticated tool dispatch clears the observation best effort, without a Redis delete when no flag exists. Execute responses and consent authority remain unchanged; credentials are never automatically revoked or reissued.
- 생성 유래 강제 제거 뒤 Cinder 조회 실패·상태 미확인·전체 목록 불일치를 실제 상태 변경으로 오인하지 않는다. 관측된 non-deleting 상태만 별도 실패 경고로 처리하고 미확인 검증은 기존 `delete_submitted` 경로를 유지한다.
- GitHub 최근 사용자 목록은 첫 조회가 실패해도 세션 내내 숨겨지지 않는다. 사용자 ID 입력란에 포커스하면 다시 조회한다.

## [1.32.15] - 2026-11-11

### Changed
- Kolla 배포의 native OIDC mapping pin(`[auth.providers.*.native_mapping].sha256`)은 운영자가 관리하는 Kolla `keystone_identity_mappings` 원본 파일에서 canonical digest(`schema_version` 2.0, `rules`)로 유도한다. 운영 TOML에 `sha256`을 두면 유도값과 같을 때만 허용하고 다르면 배포를 실패시킨다.
- 배포 precheck는 재기동 전에 live Keystone `mapping show` 결과의 digest를 유도 pin과 대조해, 원본과 Keystone이 다르면 reconfigure를 중단한다.

### Fixed
- 운영 `sso_oidc_mapping` pin이 Keystone 매핑과 어긋나 GitLab 콜백이 `native_mapping_unsafe` 503을 반환하던 문제를 해결한다. 로컬 설정만 갱신되고 배포 pin 정렬이 보류되어 생긴 드리프트를 재발하지 않도록 pin을 원본에서 유도한다.

## [1.32.14] - 2026-11-11

### Fixed
- Kolla Ansible 2026.1의 `openstack_auth` password-only 동작과 호환되도록 Kolla의 선택 cloud 프로필에서 인증 구성을 만들고 password를 병합한다. 모든 Afterglow controller의 toolbox에 CLI cloud를 준비하며, 직접 `openstack.cloud` 호출에도 `openstack_auth_cloud`를 지정한다.

## [1.32.12] - 2026-11-09

### Added
- Mobile (<768px) console UX: one filter button with a staged panel and 조회하기 in card-mode lists, icon-only auto refresh, name/status/flavor/IP-only instance cards, a compact instance detail header (Stop/Reboot or Start, rest in an overflow menu), a full-screen navigation drawer with one resources+services search and Hub/Services only, and a header with only language and a profile menu (account, my resources, notifications, light/dark, logout). Desktop header keeps Cloud Shell, the user/admin mode toggle, and language selection; the profile menu now also appears on desktop, and Docs is reachable from the profile menu on all widths.
- Step-by-step create and delete tutorials (tutorial mode, `?tutorial=on|admin`) for buckets, containers, keypairs, floating IPs, security groups, secrets, volume backups, volume snapshots, load balancers, routers, container clusters, IAM projects, database instances, database backups, networks, VM create and VM detail delete, and the admin announcements, application credentials, projects, flavors, networks and routers pages (23 tours, plus file storage, account MCP tokens, admin floating IPs, admin ports, admin object storage, admin groups, users, roles and domains; admin domains end with disabling the created domain because Afterglow has no domain delete). Three more tours act on real administrator authority only and never run in tutorial mode: user credentials create and delete, a read-only admin settings guide and a read-only system administrator list guide (no grant or revoke is offered, because the grant API cannot prove who created an assignment; clicks inside its highlighted areas are blocked). A central gate checks a live, verified system-administrator session for the button, `?tour=` links and saved-tour resume. Tutorials are offered only at tablet width and above (768px and up): the launcher and invite bubble do not render on mobile and `startTour` refuses to run there. Each tour follows the real page controls, anchors only the item it just created, and records its state in stateful synthetic stores under `frontend/src/lib/mockup/`. Tutorial mode fails closed in the central `fetchWithAuth`. A running tour hides the invite bubble, the invite bubble stays clear of the service sidebar, and after `driver.highlight` the engine scrolls a target below the fixed header and refreshes the overlay (driver.js re-scrolls inside highlight). IAM groups are not registered.
- Waygate 에이전트 연결 진단: 서버 상세에 verdict·최근 register/desired-state/status 시각·기대 client 대 보고 peer·localized hint와 gateway VM 콘솔 로그를 보여 주는 패널을 추가한다(Waygate 0.3.8 후보의 `GET /v1/servers/{id}/diagnostics` 필요, 구 Waygate는 중립 안내).
- 도메인별 VPN 예약 대역(기본 `10.8.0.0/24`): domain manager `GET/PUT /api/v1/iam/vpn-reserved-ranges`, 시스템 관리자 `GET/PUT /api/v1/admin/domains/{id}/vpn-reserved-ranges`(migration 109 `domain_network_policies`). tenant/provider network·subnet 생성과 subnet gateway 변경, MCP subnet 도구가 예약 대역과 겹치면 422 `vpn_reserved_cidr`로 거절한다.
- Waygate가 관리하는 gateway VM(`waygate_type=gateway`+`waygate_server_id`+`afterglow_managed`)과 `afterglow-waygate-*` 보안그룹은 Afterglow API·MCP에서 삭제·interface·보안그룹·floating IP·볼륨·resize/shelve 등 변경을 409 `waygate_managed_resource`로 거절하고(관리자 `/api/v1/admin/*`와 시작·중지·재부팅은 허용) 목록·상세에 `waygate_managed`를 노출한다.
- Waygate 서버 생성에 필수 예상 클라이언트 수(`expected_clients`, 50 이하 1 vCPU/1 GiB, 초과 2 vCPU/2 GiB tier)를, 네트워크 연결에 라우팅 `allowed_ips` 입력과 수정을 추가한다(Waygate 0.3.8 필요, 먼저 배포).

### Changed
- 네트워크 연결 모달은 provider/shared/external 네트워크도 표시한다. 연결은 물리 인터페이스만 의미하고 client `AllowedIPs`는 attachment별 라우팅 목록으로 따로 지정한다(Waygate 0.3.8).
- 클라이언트 발급의 소유자 사용자 ID는 비워 둔 채 시작하고, 소유자 미지정 client에는 '나를 owner로 등록'이 있으며 .conf·QR 다운로드는 client 편집 권한이 있는 구성원에게 먼저 등록한 뒤 내려받는다.

### Fixed
- Cloud Shell 사전 검사가 태그가 있는 native 보안 그룹 규칙을 거절하던 문제를 고쳤습니다. egress 전용 그룹의 `tags`를 메타데이터로 허용하며 방향·소유권·remote group 검사는 그대로 유지합니다.
- Waygate 서버 생성·네트워크 연결이 실제로는 성공했는데 실패로 표시되던 문제: 프로비저닝 쓰기(25~33초)가 30초 deadline을 넘었다. Waygate 쓰기에 55초 upstream/58초 client deadline을 주고, timeout·502/503/504는 실패 대신 '결과 미확인'으로 안내하며 목록을 새로 읽는다.

## [1.32.11] - 2026-11-08

- 발행 시각: 2026-11-08 (Asia/Seoul, UTC+09:00). 비교 기준: `1.32.10` → `1.32.11`.

### Added
- 도메인 IAM에 그룹 관리(`/dashboard/iam/groups`)를 추가하고 도메인 manager용 `GET/POST /api/v1/iam/groups`, `PATCH/DELETE /api/v1/iam/groups/{id}`, `GET /api/v1/iam/groups/{id}/members`, `PUT/DELETE /api/v1/iam/groups/{id}/members/{user_id}`를 제공한다. 시스템·관리·custom 권한을 가진 보호 그룹과 manager 투영 그룹은 읽기 전용이며 `GET /groups`는 투영 그룹을 더 이상 반환하지 않는다.
- 도메인 manager 프로젝트 수정 `PATCH /api/v1/iam/projects/{project_id}`(이름·설명만, Default 이름 변경 불가·description 변경은 시스템 관리자 경로와 동일하게 허용, 화면은 Default 수정을 노출하지 않음)와 공용 우측 슬라이드인 `SlideOver` 컴포넌트를 추가한다.

### Changed
- 프로젝트 관리 화면은 프로젝트 선택 드롭다운 대신 도메인 프로젝트 표(수정·멤버·제거)를 기본으로 보여 주고 수정과 멤버 편집을 오른쪽 슬라이드인에서 처리한다. 사용자 관리 화면은 working-domain 카드와 계정 신원 도메인 열을 표시하지 않는다.
- 프로젝트 생성은 도메인 manager만 할 수 있다. `project_creator` 위임(`GET /api/v1/projects/creators`, `PUT /api/v1/projects/creators/{user_id}`)과 해당 role preset을 폐기하며 남은 native 역할·grant는 비활성 데이터로 보존한다. 따라서 manager가 아닌 단독 owner는 조직 프로젝트를 스스로 삭제할 수 없다.
- 도메인 manager 투영 그룹이 도메인 상속 native `manager`를 부여한다(기존 v1 `reader` 투영은 lease 안에서 migration). 투영에서 파생된 effective row는 manager·last-manager 계산에서 제외된다.

### Fixed
- 사용자 페이지의 `/api/v1/{chat,k3s,waygate,palimpsest}/*` 요청은 시스템 관리자라도 system scope로 승격하지 않고 선택 프로젝트의 일반 role(manager/member/reader)로 처리한다. 시스템 관리자 승격은 `/api/v1/{chat,k3s,waygate,palimpsest}/admin/*`와 `/api/v1/admin/*` 관리자 경로에만 남긴다. 이전에는 교차 프로젝트 Waygate 생성이 execution 단계에서 `Waygate execution delegation is not authorized` 403으로 실패했다.

### Known issues
- 로컬 `npm run test:gate`의 프런트엔드 단위 단계는 82개 파일·1,123개 테스트가 실패한다(jsdom `localStorage` 문제). 1.32.10 직전 커밋에서도 같은 수치로 재현되었고 원인은 규명하지 못했다. 같은 SHA의 CI(Node 22, 2개 shard)를 프런트엔드 정본 증거로 삼는다.
- 새 도메인 IAM 그룹·프로젝트 화면은 실행 중인 스택의 브라우저에서 확인하지 않았다(합성 client mock 컴포넌트 테스트만 실행).
- 도메인 manager 투영의 reader→manager 전환(v1 reader 투영 migration)은 실제 Keystone에서 확인하지 않았다.

## [1.32.10] - 2026-11-07

### Added

- 웹 라우트 및 API 응답 지연·동시성 측정 하네스를 추가합니다 (`scripts/latency/`, `npm run latency`, `npm run test:latency`). SvelteKit `+page.svelte` 160개 라우트 정본 인벤토리 스캔, 동적 라우트 fixture 매핑, 비-사설 원격지 보호 allow-list, Node 24 내장 `WebSocket` 기반 Chrome DevTools Protocol(CDP) 브라우저 구동, 네트워크/DOM quiescence 기반 페이지 준비(ready) 감지, 엔드포인트별 순차·동시성 램프(1/5/10/20) 및 배치 벽시계 시간 집계, `POST /api/v1/auth/login` 레이트 리밋 인식 분리 인증 지연 측정, 시크릿 마스킹된 JSON/Markdown 리포트 생성을 지원합니다.
- 모든 인증 요청의 `Server-Timing`에 `auth;dur=`(= `get_token_info` 소요 시간)을 추가합니다. 인증이 거부된 응답에도 포함되며 숫자만 노출합니다. 느린 인증 라우트를 인증 구간과 핸들러 구간으로 라이브에서 분해할 수 있습니다.

### Changed

- `user-dashboard/summary`: 동일 토큰·프로젝트·역할 지문(`token_hash, user_id, project_id, roles`)에 대해 유효기간 내 발급된 Keystone 스코프 토큰을 프로세스 내 메모리에서 안전하게 재사용합니다. 실시간 역할 할당(`get_project_access`), 활성 멤버십(`assert_project_membership`), 도메인 바인딩 검증은 매 요청마다 그대로 실시간 실행되며, 인가 거부 시 즉시 캐시를 폐기하고 거부로 전파합니다. 또한 단일 요청 내에서 역할 카탈로그 조회를 공유합니다.
- `iam/users`: `directory_users`의 사용자별 Keystone 조회 루프를 `asyncio.gather`를 통해 병렬 비동기 조회로 전환하여 live directory 검증을 유지하면서 순차 네트워크 지연을 단축합니다.
- 모든 인증 요청: `domain_context`의 도메인 멤버십 판정(`domain_projects._accessible_domains`)이 사용자의 워크스페이스(프로젝트)마다 `projects.get`·`domains.get`을 한 번씩 직렬로 읽어 요청 지연이 워크스페이스 수에 비례하던 문제를, 같은 읽기를 동시에 선읽기(`_warm_exact`)하도록 바꿔 줄입니다. 읽는 객체 집합, 판정 순서, 오류 우선순위, fail-closed 동작은 그대로이며(선읽기 실패는 저장하지 않고 순차 판정이 같은 위치에서 다시 읽어 보고), 캐시는 추가하지 않습니다. 팬아웃은 요청당 4개로 제한하고(`run_parallel(max_workers=)`, 기존 사용처의 기본 상한 8은 불변), 프로세스 전역 공유 Keystone/SDK 소켓 풀의 호스트당 크기를 requests 기본 10에서 32로 명시했습니다. 루프백 실소켓 측정(동시 요청 12개)에서 새 TCP 연결은 직렬 기준 2개, 풀 10 + 상한 없는 팬아웃 79개, 상한 4 + 풀 32 16개였고 요청당 지연은 뒤의 설정이 더 낮았습니다. 실제 Keystone에서의 연결·핸드셰이크 영향은 측정하지 않았으며 운영에서 `auth;dur=`와 함께 확인해야 합니다(`docs/testing.md`).
- `Server-Timing`: 미들웨어가 핸들러에서 기 설정한 `Server-Timing` 서브 메트릭(예: `memberships;dur=..., inventories;dur=...`)을 덮어쓰지 않고 병합 보존하도록 개선했습니다.
- OAuth 연결의 origin을 발급 프로젝트 대신 승인 도메인 이름·ID로 표시합니다. 저장된 원래 프로젝트로 도메인을 확인하며, 삭제·조회 불가는 현재 도메인으로 대체하지 않습니다. 개인 키의 발급 프로젝트와 기존 실행·폐기 범위는 유지합니다.
- 프로젝트 리소스 제어는 reader와 member의 경계(`admin`·`member`)로 유지합니다. 웹의 프로젝트 쓰기 판정·Cloud Shell 쓰기 권한 재검증·프런트엔드 `canWrite` 폴백·MCP 관리 가능 판정은 `manager`를 쓰기 역할로 넓히지 않습니다. MCP는 이전에 `manager`도 관리 가능으로 해석했으나, `manager`는 Default에만 부여되고 Default는 MCP 대상에서 제외되므로 연결 가능한 프로젝트에는 영향이 없습니다. Drover·Waygate·Palimpsest·Lumen은 각자의 policy로 manager를 member 이상으로 취급하며 이 변경과 무관합니다.

### Removed

- 모든 도메인의 `Default` 프로젝트는 MCP로 연결할 수 없습니다. 새 개인 키·OAuth 승인·권한 미리보기·프로젝트 목록에서 제외하고, 이미 저장된 연결은 사용 시 승인 프로젝트 이름과 실제 token의 프로젝트 이름으로 거부합니다. 이름이 ID로만 저장된 구형 연결도 포함됩니다. 이전 방식으로 개인 도메인에 만든 `Default`도 같은 규칙이 적용되므로, 다른 프로젝트가 없는 그 사용자는 MCP를 쓸 수 없습니다. 기존 연결은 삭제하거나 자동 회수하지 않습니다.

### Fixed

- MCP member 권한 미리보기에서 검증된 현재 token을 불필요하게 재발급하거나 다른 프로젝트용 사람의 session root를 누락해 미확인으로 떨어지는 경로를 수정합니다. 프로젝트 인증 실패와 개별 서비스 정책 장애를 구분하며 읽기 키·reader·현재 역할/소유권 제한은 유지합니다. Preview만 독립40초 read budget을 사용해 API35초보다 먼저 중단하지 않고, OAuth 도메인 metadata 조회 전에 SQL read connection을 반환합니다.
- 명시 제한 시간을 사용하는 일반·강제 새로고침 GET도 기존401 세션 복구를 유지합니다. 소모성 no-store 읽기의 비재전송 기본값은 그대로 유지합니다.
- `Default` 프로젝트 이름 점유 검사가 앞뒤 공백이 붙은 이름(` Default`, `DEFAULT `)을 같은 이름으로 보지 못해 생성·개명 경로에서 통과하던 문제를 수정합니다. 사용자·도메인 manager·관리자의 프로젝트 생성과 다른 프로젝트의 개명이 같은 검사를 사용합니다. 기존 프로젝트 이름은 바꾸지 않습니다.
- `GET /api/v1/object-storage/{container}/objects`가 존재하지 않거나 접근할 수 없는 컨테이너(Swift 404/403/401)와 Swift 장애를 모두 로그 없는 `500`으로 돌려주던 문제를 수정합니다. 이제 형제 핸들러(`metadata`·`preview`·`download`)와 같은 규약으로 404/403/401은 불투명한 `404`, 그 외 장애는 고정 문구의 `503`이며 경고 로그를 남깁니다. 기존 테스트가 고정하던 `500`/"내부 서버 오류"는 이 계약으로 갱신했습니다(실패한 페이지를 부분 결과로 캐시하지 않는다는 단언은 유지).
- 지연 하네스 API 레인이 만료된 토큰의 `401` 응답을 지연 샘플로 기록하던 문제를 수정합니다. 측정 전 탐침, 거부 시 `refreshAuth` 1회 갱신(동시 `401`은 로그인 1회로 합류), 갱신 불가 시 즉시 중단과 `INVALID` 표시를 하며, API p95 예산이 있는 실행은 중단되면 통과하지 못합니다.

### Known issues

- 릴리스 워크스테이션(macOS arm64, 18코어, Node 24.14.1, vitest 4.1.11, jsdom 25.0.1)에서 프런트엔드 단위 테스트 전체 실행이 82개 파일·1,123개 테스트로 실패합니다(`localStorage`가 `undefined`인 jsdom 환경). 변경 없는 직전 커밋(`580f9c29`)에서도 같은 수치로 재현되며 이 릴리스의 변경과 무관합니다. 82개 파일은 단독 실행에서는 통과하고 원인은 규명하지 못했습니다. 이 릴리스의 프런트엔드 정본 증거는 해당 SHA의 CI(Node 22) 결과이며 `docs/testing.md`에 구분해 기록했습니다.

## [1.32.9] - 2026-11-07

### Changed

- 대시보드·관리자·상세·진단 표와 리소스 목록의 검색을 항상 정규식으로 통일하고, 잘못된 식은 입력 오류로 표시합니다. 열 제목의 오름차순·내림차순·기본 정렬과 인접 값 필터를 공통화하며 mobile/tablet 카드에서도 같은 조건을 사용할 수 있습니다.
- 검색 옆의 상태·유형·크기·정렬 위젯을 열 메뉴로 옮깁니다. 관리자 인스턴스·볼륨의 상단 검색은 현재 불러온 페이지 행의 정규식 검색이며, 서버 전체 이름 조회는 이름 열의 필터로 이동합니다. 지원하는 서버 조건·관리자 볼륨 크기 범위·marker 조회와 불러온 행의 열 필터를 구분합니다. 같은 작업 공간의 새로고침에서는 검색·열 조건을 보존합니다.
- 기존 튜토리얼 진입점을 페이지 최상단 생성·편집 작업 옆으로 통일하고 사용자·관리자 이미지 목록에 업로드를 실행하지 않는 이미지 탐색 튜토리얼을 추가합니다.
- 관리자 모델 등록·가격 수정에서 선택한 모델 종류의 가격만 기본 표시합니다. 텍스트 입력·출력과 캐시 읽기·5분/1시간 쓰기는 같은 그룹에 두고, 이미지·음성 모델의 예외적인 텍스트 단가는 선택해서 추가합니다. 기존 저장 단가와 미설정·명시0은 보존합니다.
- 이미지·음성의 토큰 가격 그룹은 토큰 과금 기준을 선택했을 때만 기본으로 엽니다. 이미지 단위·시간·문자·세션 과금의 기본 가격 입력을 우선하고, 다른 과금 기준에 보관된 단가는 삭제하거나 저장 불가로 만들지 않습니다.
- 자동 삭제 볼륨이 있는 인스턴스를 제거할 때 함께 삭제될 볼륨을 알리고, 현재 언어의 삭제 단어(한국어 `제거`)를 정확히 입력한 뒤 확인해야 진행하도록 합니다. 자동 삭제 대상이 없는 인스턴스는 기존 확인 흐름을 유지합니다.
- 인스턴스 연결 볼륨 조회의 `refresh=true`/`cache=false`가 서버 캐시를 실제 우회하도록 하여 오래된 자동 삭제 설정으로 확인 절차를 건너뛰지 않게 합니다. 소비자 목록의 Union Upper 경고와 보존 볼륨 안내도 유지합니다.

- 이미지 속성과 파일 스토리지 메타데이터를 편집하는 동안 필터·정렬 때문에 입력 행이 사라지거나 다른 속성에 재연결되지 않도록 고정합니다. 새 메타데이터 행도 기존 검색과 무관하게 즉시 편집할 수 있습니다.
- Kubernetes secret의 펼친 값은 정확한 프로젝트·클러스터·namespace·secret에만 유지하고, 다른 행으로 정렬하거나 YAML 값이 바뀌면 새 비밀값을 자동 노출하지 않습니다.
- 사용자별 사용량 창·모니터링·telemetry의 열 조건은 실제 사용자·프로젝트 경계에서 초기화합니다. 사용량 리포트도 논리 로그인/계정/작업 공간을 표시 소유권으로 확인하며 같은 소유자의 token 갱신·새로고침은 보존합니다.
- 새 고정 관리자 인증의 카탈로그 VM 정리에 원래 receipt 소유자와 대상 binding 검증을 적용하고, ID 미확정 조회에 대상 프로젝트와 all-tenant 인자를 함께 전달합니다. 기존 lease·native owner/marker·단일 일치 검증은 유지합니다.
- 공통 옵션 선택기 검색에도 정규식·잘못된 식 안내를 적용하고, 열 필터의 활성 선택 수와 한국어 튜토리얼 닫기 문구를 보조기술에 제공합니다. 관리자 이벤트 열 조건은 명시 적용 전의 기간·요청·상호작용 초안을 함께 전송하지 않습니다.

### Fixed

- 계정 MCP의 OAuth 연결·개인 API 키를 선택 프로젝트·도메인과 관계없이 본인 전체 목록으로 표시합니다. 프로젝트 미선택 상태의 조회·제거와 저장된 발급 프로젝트 표시를 지원하며, 제거는 원래 발급 프로젝트의 잠금·감사·정리 경계를 유지합니다. 단일 도메인 내 다중 프로젝트 승인과 기존 실행 권한은 확대하지 않습니다.
- 사용 기간 scheduler와 managed cleanup이 관리자 서비스 계정을 임의 tenant 프로젝트로 재인증하다 Keystone401로 기존 VM 등록에 실패하는 경로를 수정합니다. 기존 검증된 고정 admin-project 인증과 별도 target binding을 재사용하고, 실제 서버·공유의 소유권과 lease/revision·무재실행 검증을 유지합니다. 정책·기한·삭제 동의·schema·native 역할은 변경하지 않습니다. 사용 기간·quota 알림 메일의 별도 인증 경로는 바꾸지 않으며, 알림 메일 복구는 이 수정에 포함하지 않습니다.

### Removed

- 모델 설정의 models.dev 가격 선택·조회·가져오기 제어를 제거합니다. 모델 조회는 `모델 추가` 안에서 수행하고 가격은 관리자가 직접 입력하며, 기존 저장 가격·출처는 자동 변경하지 않습니다.
- 관리자 application credential 목록의 만료됨·활성·만료 없음 전용 프리셋을 제거합니다. 새 만료 열의 값 필터는 시간에 따라 계산되는 기존 활성/만료 프리셋과 동일하지 않습니다.
- 이미지 카탈로그의 관련도(`relevance`) 정렬 모드를 제거합니다.
- 사용자 볼륨 목록의 생성일·오래된 순 정렬 선택기를 제거합니다. 기본 최신 생성 순은 유지하며 snapshot의 생성일 열과는 구분합니다.
- 관리자 flavor의 RAM·disk ±10% 근사 일치와 GPU 있음/없음 전용 프리셋을 제거합니다. 새 열 메뉴의 실제 값·GPU count/alias 필터는 유지합니다.

## [1.32.8] - 2026-11-06

### Changed

- 1.32.7 발행 내역과 아키텍처 버전 표기를 정리합니다. 기능 변경은 없습니다.

## [1.32.7] - 2026-11-06

### Added

- 인스턴스 사용 종료일을 미래 날짜로 앞당기고, 사유를 남겨 기존 종료일에서 최대 한 달씩 연장할 수 있습니다. 기본 자동 승인과 도메인 manager가 설정하는 선택적 수동 승인, 도메인 manager·프로젝트 관리자의 검토 목록을 추가합니다. 승인 대기는 기존 만료를 미루지 않습니다. SQL108 및 일치하는 writer cohort 전환이 필요하며 아직 운영 활성화·배포 증거는 아닙니다.
- 기존 VM 최초 일정 등록에 선택적 공통 기준 시각 `instance_usage.adoption_reference_at`을 추가합니다. 미설정 시 VM별 등록부터 한 달을 유지하며, 설정 시 UTC 기준 시각에서 정확히 한 calendar month 뒤를 공통 종료일로 사용합니다. 잘못되거나 이미 끝난 유예는 새 metadata·만료 동작 없이 거부하고 기존 Nova 일정은 재설정하지 않습니다. TOML·환경 변수·Kubernetes·Helm·Kolla 예시를 동기화하며 scheduler는 기본 비활성을 유지합니다.
- `afterglow-kolla` Python 배포 패키지에 Kolla role·playbook과 설치 도구를 포함해, 최초 연결 이후 패키지 갱신으로 Kolla 자산을 갱신할 수 있게 합니다. Private `share/afterglow/kolla` 경로는 유지하고, 예전 `openstack-afterglow` distribution 설치 환경은 이전 이름 제거 후 새 artifact 설치·재설치가 필요합니다. Role/site의 서로 다른 옛 checkout 링크도 별도 exact target으로 이관하며 원본 source·설정은 보존합니다. 아직 미발행 source package로, 패키지 게시·운영 설치·배포를 수행했다는 뜻은 아닙니다.
- Kolla에서 `afterglow_backend_workers`로 backend 호스트당 Uvicorn 프로세스 수를 설정합니다. 기본값은 기존과 같은 1이며 잘못된 값은 구성 및 활성화 전에 거부합니다.
- 기본 꺼짐인 의미 기반 경험 관측 v2를 추가합니다. 입력값·DOM·원본 URL/query·채팅·터미널·credential 원문 없이 명시적 action/request/operation/worker 연결과 실제 화면 상태를 별도 SQL107 진단 저장소에 기록합니다. 브라우저 관측·서버 요청·업무 terminal·상태 적용·DOM commit·노출/미확인을 구분하며 기존 관리자 이벤트 화면의 한국어 해설·정확한 카탈로그 복원·읽기 전용 export와 연결합니다. 새 수집·운영 schema·보존 삭제는 자동 활성화하지 않습니다.
- 진단 보존 CLI에 기본 dry-run, exact-owner 구간 hold/release와 제한된 삭제·집계를 추가합니다. Hold와 삭제는 SQL maintenance row로 직렬화하고 원문 카탈로그는 FK/동시성 보호로 실제 참조가 남아 있는 동안 보존합니다. 업무 감사와 기존 키·unknown 원장은 별도 보존합니다.

### Fixed

- 인스턴스 연장 요청의 오래된 상태 변경이 더 최신 승인·처리 중·결과 불명 상태를 덮지 못하도록 SQL revision 충돌을 차단합니다.
- 신규 개인 프로젝트의 제공 기본 보안 그룹 quota를 10개, 규칙 quota를 200개로 늘립니다. 이는 시스템용 강제 예약이 아니며 기존 관리자 정책이나 기존 프로젝트는 변경하지 않습니다.
- 관리자 메인의 시스템 버전 정보를 시스템 > 시스템 정보로 옮깁니다.
- Drover 생성 단계의 추정 진행률과 native 보고 수치를 분리하고 초기 진행바 너비를 맞춥니다. 진행 중인 작업은 동일 사용자·프로젝트의 최소화 가능한 dock에서 추적하며, 미확인 결과를 성공으로 표시하거나 자동 재전송하지 않습니다.
- MCP VM 생성에서 이미지·flavor·네트워크·부팅 볼륨 크기·본인 SSH 키·대상 프로젝트 보안그룹을 명시하도록 요구합니다. 누락과 소유권 미확인은 생성 전에 거부하므로 기존 MCP 생성 클라이언트는 새 필수 입력을 제공해야 합니다.

- MCP 권한 표에서 member의 프로젝트 관리 가능 상태와 선택한 키·동의의 읽기/관리 제한을 구분합니다. 이미 검증한 native catalog를 재사용해 불필요한 토큰 재교환을 없애며 서비스 권한 조회 오류를 허용으로 바꾸지 않습니다.
- MCP 연결 카드에 정제된 클라이언트 이름·버전·신고/추정 출처를 펼치지 않아도 표시합니다. 원래 client ID·프로젝트 UUID masking과 정확한 자격 전체 철회는 유지합니다.
- Octavia pool 목록에서 설치된 SDK가 무시하던 `load_balancer_id` 대신 `loadbalancer_id`를 사용하고 provider 응답의 `loadbalancers` 관계를 읽습니다. LB마다 전체 pool을 반복 연결하던 오류와 중복 조회를 제거하고, topology child 조회는 bounded fan-out으로 정리합니다. Native 일부 조회 실패를 정상 빈 그래프로 숨기지 않으며 fixed-IP edge는 프로젝트·유일 후보를 확인합니다.
- 관리자 정책 카탈로그의 local key 조회는 한 요청 안에서 scope/kind별 native collection을 재사용합니다. Waygate·Drover의 원래 독립 요청·timeout·현재 권위 경계는 유지하며 remote URL에 aggregate query를 전달하지 않습니다.
- 관리자 정책·런타임 합성 조회는 native 서비스의 실패를 service/status로 분리하여 정상 local/다른 서비스 값을 보존합니다. 중앙 권한·local 저장소 오류는 그대로 실패하며 remote 원문 오류를 노출하지 않습니다. 실패/미수신 행의 catalog·선택·저장을 막고 Notion의 알려진 unset과 조회 불가를 구분합니다. 새 envelope와 frontend를 함께 전환하며 업무 쓰기를 자동 재실행하지 않습니다.
- 네트워크 상세의 관측용 `loading` 읽기가 초기 effect의 재조회 조건이 되어 응답 직후 화면을 지우고 GET을 반복하던 회귀를 제거합니다. 기존 network/API base/token/project 변경의 실제 reload는 유지합니다. 관리자 정책 카탈로그는 검증된 same-owner 갱신에서 목록·미저장 draft를 보존하고 권위·readiness·backend ABA 뒤의 오래된 read/save 결과는 표시하지 않습니다.
- DB 상세는 빈 flavor 응답 뒤 자동 새로고침 OFF 상태에서도 GET을 반복하던 reactive dependency를 제거합니다. Instance/token/project 변경의 재조회는 유지하며 Trove 장애·transport 실패를 정제된503과 실제 화면의 조회 실패로 구분합니다. 소유권 거부·존재하지 않음404는 유지하고 raw REST의 실패 응답을 정상 상세로 해석하지 않습니다.
- Shared GET의 실패 응답도 실제 physical request와 각 화면 owner에 연결합니다. 동일 예외와 기존 coalescing·cache·owner 경계를 유지하고 transport 오류를 수신 성공으로 합성하지 않습니다. Waygate 목록의 실제 상태·수동 갱신을 관측하고 조회 실패와 빈 목록 안내가 동시에 보이지 않게 합니다. File wizard의 관측 초기화를 실제 열림 lifecycle에 연결하고 닫힘·재열림·scope 전환 뒤의 오래된 metadata를 폐기합니다.
- Object Storage 조회 실패를 정상 빈 목록·검색 결과0으로 표시하지 않고 같은 owner의 마지막 유효 행과 정상 sibling cache를 보존합니다. 실제 read/cache/meta 결과와 cleanup을 logical owner·scope·API-base ABA로 제한하고, 검증된 갱신의 props 재발행이 filter·선택·pending 결과를 지우지 않게 합니다. 객체 조회에 맞는 다국어 오류와 당시 표시 locale의 카탈로그 관측을 사용합니다.
- Palimpsest와 Lumen의 목록·상세 읽기 오류에 상태 적용과 소유권을 재확인한 DOM 반영 관측을 연결합니다. 닫힌 모델 선택창·unmount·프로젝트 전환 뒤의 오류를 화면에 보였다고 기록하지 않으며 생성·추론·전송 작업의 성공이나 자동 재시도를 합성하지 않습니다.
- Audio Studio의 모델 선택 A→B→A 뒤 첫 A의 늦은 capability 응답이 최신 결과·오류·loading을 덮지 않도록 kind별 요청 세대 경계를 적용합니다. TTS/STT의 실패 재현 회귀를 유지하고 음성 생성·전사를 재실행하지 않습니다.
- Trove 목록 계열의 upstream 실패를 빈 목록으로 숨기지 않고 500으로 전파하며 관련 캐시 키를 http-checked-v2로 격리합니다. Swift 목록/휴지통의 빈 목록 인정 범위를 부재 사유로 좁히고 계정 조회를 strict로 전환합니다. 단건 조회와 백업 owner 확인의 catch-all 404를 401/403/404만 opaque 404로 좁히고 나머지는 정제된 503으로 구분합니다.
- 관리자 컨테이너 단건 조회도 native 503·전송 장애를 거짓 404로 바꾸지 않고 정제된 503으로 구분합니다. 실제 부재·거부의 opaque 404와 관리자 권한·executor 경계는 유지합니다.
- Full dashboard quota에서 Trove·Swift 장애를 정상 0으로 숨기지 않습니다. 조회 불가와 비활성을 nullable 통계·명시 section 목록으로 구분하고 정상 core quota·기간 보고서를 보존합니다. 레거시 fake0 cache를 격리하며 실제 정상0과 Swift 계정 미초기화0은 유지합니다.
- 컨테이너·파일 스토리지 standalone 상세의 최초 읽기를 실제 owner·HTTP·상태 적용·guarded DOM에 연결합니다. 권위·자원·API-base ABA 뒤의 늦은 응답과 shared GET leader 재결합을 차단하고 정상 credential 갱신의 화면·pending 읽기·규칙 초안은 보존합니다. 느린 초기 로그 읽기 중 자동 polling을 겹치지 않게 하며 규칙 조회 실패를 빈 목록으로 숨기지 않습니다.
- 인스턴스 메트릭의 Nova 단건·summary flavor 조회가 API 이벤트 루프를 막지 않도록 기존 완료 drain 경계 아래 스레드에서 실행합니다. API/worker의 httpcore 실행 환경 탐지가 매번 누락된 선택 의존성을 파일시스템에서 찾지 않도록 sniffio를 명시합니다. 운영 traffic503 원인 확정·배포 완료를 뜻하지 않습니다.
- 경험 조회의 정적 카탈로그는 이미 허용된 bounded window에서 한 번에 읽어 반복 message마다 발생하던 SQL 조회를 없앱니다. 같은 catalog ID를 공유해도 각 사건의 revision/key/실제 locale을 개별 검증하여 다른 사건의 성공 때문에 잘못된 문구를 복원 완료로 표시하지 않습니다.
- 소비자·관리자 VM 생성의 소유 SDK 호출과 worker의 native 호출은 실제 종료까지 admission·연결·lease를 보존합니다. 동기/native child span의 시작·반환 관측·취소 요청·실제 drain을 구분하며, 진단 저장 중 취소가 이미 반환된 native ID를 잃게 하거나 새 후속 SDK 쓰기를 시작시키지 않게 합니다. SMTP transport와 terminal SQL을 함께 drain하고 다중 delivery의 마지막 actor가 role cleanup에 남지 않도록 합니다. SDK 종료를 provider 취소·guest 준비로 선언하거나 unknown 작업을 재전송하지 않습니다.
- SMTP가 결과를 반환하면 메일 업무 최종 상태(accepted/failed/cancelled/unknown)를 best-effort 완료 진단보다 먼저 durable하게 기록합니다. 진단 취소가 이미 accepted된 메일을 `unknown`으로 강등하지 않으며 알 수 없는 DATA는 계속 재전송하지 않습니다. 소유 anyio scope의 레벨 취소가 진단 shield에 가려져도 `checkpoint()`가 새 SDK 작업 전에 이를 드러내어, 취소된 scope에서 다음 native 변경이 시작되지 않습니다.
- Notion 연결 목록과 전역 설정의 성공·실패를 독립 적용하고 미설정·명시 OFF·조회 불가를 구분합니다. 미설정 값을 조회만으로 OFF로 저장하지 않으며, 같은 owner의 읽기 갱신이 pending-save lock을 풀거나 성공한 쓰기를 오래된 값으로 덮지 않습니다. 원 서비스의 조회 실패를 다른 OpenStack 장애로 표시하지 않습니다.
- VM 생성의 서버422 검증 거부를 원래 create action의 `validation.rejected`로 관측합니다. 원문 거부 입력·본문은 진단에 넣지 않고 요청을 재실행하거나 준비 완료로 표시하지 않습니다.
- 복구 화면의 실제 비활성 경고도 표시된 언어와 함께 관측하며 locale 변경으로 일회용/정책 요청을 재실행하지 않습니다. 한국어 replay는 browser batch 수신 영수증 ID가 아니라 scope 검증된 실제 업무 요청 참조를 표시합니다.
- 성공 probe의 요청 로그는 실제 ASGI final-send와 정상 반환 뒤에만 샘플링합니다. 불완전·실패·취소 응답은 숨기지 않고 metrics는 모든 요청을 유지합니다. Traffic 진단 self-report noise를 제한하고 사유·단계·보수적 유실 증거를 추가하되 Redis 쓰기 재실행이나250ms deadline 확대는 하지 않습니다.
- Instance-health의 coordination store 장애를 잘못된 credential401 또는 거짓204로 처리하지 않고503으로 구분합니다. 기존7일 절대 수명과 재발급/키 변경 경계를 유지합니다. MCP OAuth의 외부 오류는 동일한 generic 응답으로 유지하면서 고정 내부 사유만 secret-safe 구조화 로그에 기록합니다.
- API와 standalone worker의 JSON 로그를 공통 모듈로 통합하고 pytest 파일 로그를 PID별로 분리하며 dependency DEBUG 증폭을 제한합니다. Worker CLI에서만 초기화하여 API 안의 단순 worker import가 기존 handler·감사를 지우지 않습니다. 고정 진단 사유·driver numeric code와 source/process/runtime metadata는 보존하되 SQL·예외 원문·credential·임의 값은 추가하지 않습니다.
- 설치기 PTY 검증의 제어 JSON을 명시적인 개행 frame으로 읽어, 실제 PTY 생성 전 stdin EOF를 기다리며 멈추던 gate 경로를 교정합니다. 설치 script·deadline·안전성 assertion은 바꾸지 않습니다.

## [1.32.6] - 2026-11-04

### Fixed

- Kolla의 기존 테이블 생성 전용 bootstrap을 SQL106 전용 schema bootstrap으로 교체합니다. API 이미지에 포함한 manifest·SQL checksum을 확인하고 MariaDB schema lock 아래 기존 테이블의 MCP 지속 승인 column·nullable token 만료·CHECK 제약을 검증·보완하며, 불일치나 적용 실패는 배포를 중단합니다. 과거 migration 일괄 재실행과 무조건 baseline은 허용하지 않습니다.
- 운영1.32.5의 SQL106 누락은 별도 승인된 직접 SQL 적용으로 복구했습니다. 보호된 MCP 백업과 기존 grant/token 원본 column 보존·세 API의 schema readback을 확인했으며, 사용자 경로 검증과1.32.6 정식 발행·Kolla rollout 결과는 아직 대기 중입니다.

### Deprecated

- 없음.

### Removed

- 없음.

## [1.32.5] - 2026-11-04

### Added

- MCP에 flavor·active boot image·본인 SSH keypair의 목록/상세 조회 도구6개를 추가합니다. 승인 프로젝트의 restricted credential로 private flavor ACL·수락된 공유 이미지·provider key owner를 확인하고, bounded marker 조회와 CPU/RAM 선택·GPU/사용기간 표시·boot 요구량을 제공합니다. 공개/개인키 원문·제어 metadata는 반환하지 않습니다. 기존 네트워크 조회·VM 연결 도구와 쓰기 권한·idempotency·unknown 재전송 금지 경계는 재사용합니다. 새 DB/config/native 정책·운영 배포·게스트 SSH 실행 기능은 포함하지 않습니다.
- Flavor 목록은 설치된 SDK의 기본 global `None` query를 피하도록 native `is_public=True`를 명시해 public과 대상 프로젝트 private catalog만 요청합니다. CPU/RAM 필터를 ACL·extra-spec 조회 전에 적용하고 관리자 대상 ACL 방어·raw-page marker를 유지합니다. 실제 SDK HTTP 회귀로 불필요한 타 프로젝트/다른 사양 조회를 차단하며 운영 배포는 별도입니다.
- MCP에 네트워크·서브넷 생성/수정, 포트 CRUD, 소유 보안그룹 조회, VM 기존 인터페이스 추가/제거·인터페이스별 보안그룹 교체, 볼륨 이름/설명 수정·오프라인 확장·VM 데이터 볼륨 연결/분리를 추가합니다. 엄격한 프로젝트/parent/binding 검증, Neutron revision 조건, 생략/null 구분, 기존 write 동의·preview·idempotency·unknown 재전송 금지를 유지합니다. Provider/shared network 수정·인프라 port 직접 변경·root/강제 디스크 분리·port-security 비활성화·운영 배포는 포함하지 않습니다.

### Fixed

- VM 볼륨 연결의 Nova POST가 attachment ID를 생략해도 관측된 Nova GET ID를 Cinder binding ID와 직접 대조합니다. 프로젝트·VM·volume이 같아도 attachment ID가 다르면 성공으로 기록하지 않고 unknown·동일/새 key 재전송 금지를 유지합니다.
- 계정의 OAuth 연결 카드와 삭제 확인에서 client ID 기반 이름과 저장된 프로젝트 UUID를 표시하지 않습니다. 현재 목록 순번·프로젝트 이름·권한·만료와 정확한 grant 삭제는 유지합니다. 인증된 API 응답 자체의 식별자 계약은 변경하지 않습니다.
- 역할 preset의 서비스 implication 일괄 제거와 여러 관리자 포함 역할의 동시 해제 전에 결과 전체를 검증하여 도메인 마지막 관리자를 보호합니다. 추적 실패한 임시 채팅 이력은 실제 종료를 추정하지 않고 진행 표시만 멈춥니다.

### Changed

- MCP OAuth는 새 소유자 동의에서 취소 전까지 자동 갱신을 기본 제공하고, 기존 유한 승인은 한 번 재동의해야 합니다. 발급 당시 프로젝트·scope·role ID 상한과 현재 역할·회수 검사를 유지하며 SQL106 적용 및 실제 Keystone 비만료 restricted credential 정책 검증이 선행돼야 합니다. MCP 권한 미리보기에서 Lumen 서비스/API 키 제어를 제외하고 Lumen의 cloud MCP 소비는 유지합니다.
- 로그인 시안의 문자 artwork·브랜드·언어/테마·반응형 셸을 회원가입·이메일 인증/계정 생성·초대·비밀번호 재설정/최초 설정·이메일 변경·외부 로그인 연결·도메인/프로젝트 선택·MCP/Claude 연결 화면에 공통 적용합니다. MCP는 클라이언트/콜백/요청 권한 확인 뒤 실제 프로젝트와 접근 수준을 선택하며, 긴 보안 안내·오류·권한 목록은 자르지 않고 내부 스크롤로 보존합니다. 기존 인증·일회용 토큰·승인/거절·권한 및 비밀번호 제거 경계는 유지합니다.
- Lumen·Drover·Waygate·Palimpsest의 프로젝트 권한을 표준 `member` 이상 생성·관리·삭제, `reader` 조회/허용된 콘텐츠 읽기로 통합합니다. 별도 서비스 등급·세부 역할 배정/seed와 UI 영역 탭을 제거하고 native capability는 내부 action 계약으로 유지합니다. 전역 system-admin·owner/private/project·원래 credential/키 scope·MCP 동의·budget/unknown 경계는 유지하며 기존 IAM 데이터와 운영 정책을 자동 삭제/교체하지 않습니다. Retired 역할을 담은 pending 초대는 표준 역할로 재발급해야 합니다.
- 채팅은 스트림의 model/context/tool/승인/하위 작업 경과와 성공·실패·취소 결과를 완료/이력 재조회에도 같은 timeline으로 보존합니다. Draft→admission→authoritative readback의 node identity와 열린 상세를 유지하고, 저장/임시 대화의 같은 초 retry·turn 순서를 immutable admission/gap metadata로 판정합니다. 순서를 입증할 수 없는 이전 임시 실행은 별도로 조회하고 bounded paging/409의 명시 새 조회를 지원하며 추론은 재실행하지 않습니다. 실제 federation method `openid` 누락으로 Lumen 관리자가 provider/statistics403을 받던 원인도 수정하며 운영 반영은 별도입니다.

## [1.32.4] - 2026-11-03

### Fixed

- MCP native 정책 조회는 검증된 restricted credential의 service catalog를 재사용해 delegated token 재교환을 피합니다. 취소된 권한 미리보기는 role directory read 종료까지 해당 연결과 slot을 소유합니다.

### Changed

- MCP의 전체 프로젝트 관리 동의가 일부 reader-only 프로젝트 때문에 전체 실패하지 않도록 프로젝트별 읽기/쓰기 ceiling을 유지하는 혼합 위임으로 변경합니다. OAuth 승인 전에 각 프로젝트의 cloud 권한과 독립 Drover·Palimpsest·Waygate·Lumen native 서비스 권한/미확인 상태를 표시하며 일반 member/admin을 서비스 권한으로 간주하지 않습니다. Reader 대상 mutation·명시 read consent·restricted credential·현재 역할/서비스 정책의 실패 시 거부를 유지합니다. 기존 grant 자동 승격·신규 schema·서비스 기능 추가·운영 배포는 포함하지 않습니다.
- 위 권한 미리보기를 OAuth뿐 아니라 개인 API 키 발급에도 공통 적용합니다. 기본 프로젝트 목록은 서비스 정책과 무관한 저비용 조회로 복원하고 명시 preview만 독립 연결 최대3개·서비스별5초 제한으로 평가합니다. 한 프로젝트의 rescope 또는 한 서비스의 지연·오류는 해당 권한의 미확인 상태로 격리하며 읽기 전용 키 발급을 차단하지 않습니다. 미확인 cloud 권한으로 관리 발급을 허용하지 않습니다.

## [1.32.3] - 2026-11-03

현재 완료된 SSO 비밀번호 복구·관리자 웹 이메일·Pi 출처/진행 변경을 통합하는 patch release입니다. 정확한 SHA의 CI 성공 뒤 불변 numeric `1.32.3` tag·GitHub Release·GHCR images/latest·Helm을 발행·검증합니다. SQL105 schema-before-writer·원래 암호화 key·동일 API/worker cohort와 SSO native 확장 및 matching Lumen source/history 선행 조건을 유지하며 운영 Kolla/native/schema/메일 배포는 포함하지 않습니다.

### Fixed

- Native Lumen SSE의 optional null/빈 metadata(citation·image/audio·structured·tool progress)와 child/resource 대기 stage를 정식 계약대로 수용해 정상 스트림이 재접속 후 끊기던 경로를 수정합니다. 필수값·출처 안전성·배열 상한 검증은 유지합니다.
- 관리자 개별 이메일이 UUID가 아닌64자 federated Keystone 사용자 ID를422로 거부하던 문제를 수정합니다. Native ID 원문·현재 메일 유일성·권위/dispatch fence와 UUID 중복 제거를 유지합니다.

### Changed

- Lumen 대시보드는 실제 model/context 단계·도구 progress·하위 작업 요청/결과와 웹/자료원/도구 결과/입력/파일 출처를 표시합니다. Native paged history와 소유자 fork의 보이는 whole-run 마지막 응답에 이력을 복원하고, user turn으로 접은 중간 출처도 Markdown 복사에 보존합니다. URL prefix/code sample 대신 정확한 Markdown destination을 비교하고 같은 URL의 별도 datasource 관측을 지키며 OAuth/Swift/API-key 서명·bearer 링크를 출처에서 제외합니다. 업로드 파일만 등록된 `source://assets/ID` fallback을 쓰고, 다운로드는 현재 권한으로 임시 서명을 새로 발급합니다. 직접 링크의 로그인 복귀·scope/readiness ABA·만료/거부·no-store 보호를 유지합니다. Frontend asset builder는 architecture-neutral JS/SSR만 native BuildKit platform에서 만들어 ARM host의 x64 Bun emulation crash를 피하고, 실제 runtime/npm 의존성은 각 target architecture에 설치합니다. 로컬 검증이며 운영 배포·RGW 수용은 별도입니다.

- Lumen 출처의 손상된 AES-GCM 태그가 전체 만료 정리를 중단하지 않도록 소유자별 rollback을 유지하고, 명시 삭제는503으로 원자적 거부합니다. 파일 다운로드는 서버가 안전한 UTF-8 원래 이름의 attachment 응답을 서명해 교차 출처에서도 페이지 이탈 없이 저장하며 provider 입력 URL은 바꾸지 않습니다. 하위 작업은 ko/en/ja/zh-CN·390/1280px·두 테마를 추가 검증했고, Pi 데이터가 기록된 뒤 구형 history/SSE reader로 이미지 하향만 하는 rollback은 지원하지 않음을 명시합니다. 로컬 검증이며 운영 반영은 별도입니다.

- SSO 계정도 실제 native credential state/revision에 따라 로컬 비밀번호를 생성·초기화할 수 있습니다. 등록 이메일의 공개/프로필 복구는 기존 비밀번호를 일회용 링크로 초기화하고, 비밀번호가 없는 SSO는 메일 발급 뒤 같은 계정의 새 SSO 로그인을 거쳐 최초 생성합니다. 관리자 난수·등록 메일 action도 marker-only 금지 대신 native 조건부 create/reset을 사용하며 원 UUID/home/federation·권한·메일 유일성·감사·회수·unknown 재전송 금지를 유지합니다. Keystone `first-password-galera-v2` 확장/기존103·native schema가 준비되지 않았거나 미정산 최초 생성이 있으면 쓰기 전에 거부하고9개 언어로 전제를 안내합니다. 운영 배포·native/DB 변경은 포함하지 않습니다.

- 관리자 **설정 → 이메일**에서 SMTP/IMAP 설정 저장·파일 기본값 복원·연결 검사·테스트 발송·readonly 수신 확인을 제공합니다. Secret은 암호화·masked·revision CAS로 관리하고 기존 복구/가입/초대/password 메일에도 적용합니다. 사용자별 등록 주소 메일 작성, 명시적 공지 메일과 현재 audience/예약, global·본인 opt-in의 리소스 오류/quota/사용기간 알림 및 안전한 미래 event 메일을 추가합니다. SQL105 outbox·unique operation/event marker·dispatch fence와 API/worker email-delivery role이 accepted/failed/unknown/cancelled를 구분하며 SMTP 접수와 IMAP 수신 관측을 혼동하거나 불명 send를 자동 재전송하지 않습니다.9locale UI·private/no-store·authority/owner fence를 유지합니다. 기존 master key·105 schema-before-writer·동일 cohort가 필요하고 운영 DB/메일/서비스 반영은 별도입니다.
- 관리자 난수 비밀번호 확인문9locale와 발송 메일이 최초 생성/기존 교체를 정확히 구분하고 SSO local password의 IdP MFA·계정 비활성화 우회 및 메일함 노출 위험을 명시합니다. 수신 확인은 독립 GreenMail 서버의 검증된 SMTPS/IMAPS에서 exact Message-ID·substring 후보 거부·읽음 상태 보존까지 추가 검증하며 운영 메일 반영을 뜻하지 않습니다.

## [1.32.2] - 2026-11-02

현재 dev의 완료된 변경을 통합하는 patch release입니다. 정확한 SHA의 CI 성공 뒤 numeric `1.32.2` tag·GitHub Release·GHCR image/alias·Helm을 발행하고 검증합니다. 기존1.32.1 불변 tag와 artifact를 보존하며 운영 Kolla/native/schema 배포는 포함하지 않습니다.

### Changed
- 버전 상향 요청의 완료 조건을 metadata·commit뿐 아니라 dev push·exact-SHA CI·정식 tag·GitHub Release·image/alias·Helm 발행 검증까지로 명문화합니다. 명시적인 준비 전용 요청만 예외이며 운영 배포 승인은 별개입니다.
- 별도 worktree의 개발 완료 조건을 기본 공유 `dev` 정상 merge·통합 검증·작업 디렉터리 정리까지로 명문화합니다. 미반영 결과와 진행 중인 다른 작업·private 설정은 보존합니다.

### Fixed

- MCP 볼륨·스냅샷·백업 목록이 Cinder non-admin filter allowlist 밖의 `project_id` query를 보내 HTTP400으로 실패하던 로직을 수정합니다. 이미 승인된 프로젝트 자격의 native scope를 사용하고 record·parent 소유권, 제한·비밀 제거·실패 시 거부를 유지합니다. 기본 정책이 backup 소유자 attribute를 숨기는 경우는 계속 거부하며 native 정책을 넓히지 않습니다. 실제 운영 로그에서 별도 Waygate의 delegated-token 재발급403→401도 확인하고 기존 local WIP의 원본 token inspection을 격리 검증했습니다. 다섯 자원의 정확한 조회 필드·누락 CRUD·pagination 한계를 문서화하며 운영 배포는 포함하지 않습니다.
- 프로젝트 대시보드 CPU·메모리 쿼터 카드가 도메인 전체 사용량을 표시하던 문제를 수정했습니다. 선택 프로젝트 소비와 적용 가능한 native/domain/project 상한을 표시하며, 공유 잔여량은 보조 정보로 유지합니다. 사용량 미확인을 도메인 합계나 0으로 대체하지 않습니다. 운영 배포·실제 쿼터 변경은 포함하지 않습니다.
- VM 생성 마법사의 "현재 단계의 일부 데이터를 불러오지 못했습니다" 배너가 해당 단계의 실패한 조회 항목(이미지·볼륨·네트워크·키페어·보안 그룹·기본 네트워크)과 원인(HTTP 상태, 응답 시간 초과, 서버 응답 없는 네트워크 실패, 브라우저 처리 오류)을 9개 언어로 표시합니다. 플레이버 오류는 기존 composer 경로가 표시하며 파일 스토리지 오류는 이 배너의 대상이 아닙니다. 같은 프로젝트의 쓰기 요청(플레이버 구성 저장, GitHub 키 조회, cloud-init 저장 등)이 진행 중인 옵션 조회를 무효화하면 해당 조회가 `loading`에 영구히 머물던 문제를 고쳐, 현재 단계에 필요한 조회를 최대 2회 다시 요청하고, 계속 취소되면 "다른 요청과 겹쳐 조회가 반복 취소됨" 오류와 다시 시도 버튼을 표시합니다. 응답 처리 중 브라우저 오류는 네트워크 실패와 구분합니다. Timeout은 원인 경로마다 제한이 다를 수 있어 고정30초로 단정하지 않습니다. 당시 운영 v1.32.0 3개 controller backend 로그의 해당 경로는 모두200(최대 약11초)이었으므로 원래 배너 원인은 여전히 미확정이며 다음 발생 시 화면에서 구분합니다.
- 관리자 "난수 비밀번호 재설정 및 메일 전송"이 local password가 확인되지 않은 SSO(federated shadow) 계정에서 Keystone 500(`local_user.name` NULL IntegrityError, transaction rollback)을 받아 `outcome_unknown`으로 끝나고 대상 세션만 폐기하던 문제를 수정했습니다. 이제 `afterglow_local_password=true`가 없는 federated 계정은 감사 fence·native 쓰기·세션 폐기 전에 `409 admin_password_reset_external_account`로 거부하고 9개 언어 안내를 표시합니다. Marker 없는 legacy 연결 계정은 실제 local password가 있어도 stock Keystone으로 shadow 사용자와 구분할 수 없어 의도적으로 함께 거부합니다. Stock Keystone API로는 이런 계정에 최초 local password를 만들 수 없습니다.
- 관리자 모델 목록에서 저장 중에도 연속 드래그·위/아래 이동을 유지합니다. Provider별 최신 순서를 직렬 CAS로 저장하고 전체 reload로 카드·포커스를 끊지 않으며, 오래된 조회와 scope 변경을 차단하고 실패/409에서 확정 순서를 복구합니다.

## [1.32.1] - 2026-11-02

현재 완료 변경을 통합하는 patch release입니다. 새 정식 tag는 `1.32.1`이며 기존 `vX.Y.Z` 입력 호환은 유지합니다. GitHub 발행과 실제 운영 전환 수용은 OpenSpec release checklist에서 별도로 추적합니다.

### Changed
- 안정 release `X.Y.Z`를 version apply/check, Docker·Helm tag trigger와 operator Git tag promotion에서 지원합니다. 새 metadata bump는 commit/tag를 만들지 않으며 정확한 SHA의 CI 성공 뒤 정식 tag를 생성합니다. Image version tag는 실제 Git tag 이름을 보존하고 `latest`도 같은 release digest를 가리킵니다.
- 로그인·로그아웃 화면에 `output/afterglow-login` 테마 디자인을 적용합니다. 공통 `AuthStudioShell`이 상단 브랜드·언어·테마 선택, Afterglow 문자 그래픽(일시정지 가능)과 안내 문구, 오른쪽 폼 패널을 제공하고 화면 크기에 맞춰 그래픽부터 줄입니다. 기존 로그인/SSO/계정 찾기/가입 및 로그아웃 3단계·실패 안내·돌아가기 제한 동작은 그대로이며 비밀번호 표시 토글과 9개 언어 문구를 추가했습니다.

### Added
- 관리자 모니터링의 노드 다음에 **서버 온도** 대시보드를 추가합니다. 기존 Grafana의 CPU·메모리·전체 온도 센서를 최근6시간·전체 호스트 필터·자동 새로고침으로 표시하며, 관리자 인가·테마·모바일 탐색을 유지합니다. UID 설정과 Kubernetes/Helm 경로를 함께 제공합니다. 운영 배포는 포함하지 않습니다.

### Fixed
- 280px 폭의 일본어 로그인 제목이 `keep-all` 최소 폭을 늘려 폼 조작이 옆으로 잘리던 문제를 수정합니다. 평상시 단어 유지 정책은 보존하고 공간이 부족할 때만 제목을 추가 줄바꿈하며 body clipping으로 숨기지 않습니다.
- 관리자 API의 OpenStack 조회를 fresh system:all 관리자 인가 뒤 검증된 고정 admin-project executor로 통일합니다. Native telemetry·도메인 manager 목록·등록/quota 검토·자격 metadata·라이브러리 base image 조회가 개인 member/system token에 의존하지 않으며 전체 관리자 mount의 전이 인가와 human-token 예외를 회귀 테스트로 고정합니다. Application credential 생성의 owner scope, 도메인 관리자 IAM·compute-pool 경계와 별도 서비스의 human-token 인가는 유지하고 native 정책·운영 배포는 변경하지 않습니다.
- 관리자 개요의 오브젝트 스토리지 집계가 서비스 계정에 tenant 역할이 없으면 전체 확인 불가로 끝나던 문제를 수정합니다. 검증된 admin-project 자격으로 각 Swift 계정을 HEAD하고 읽을 수 있는 컨테이너 합계와 401/403 미확인 계정 수를 분리하며 9개 언어 카드 보조 문구로 표시합니다. 404만 빈 계정으로 보고 그 외 오류·시간 초과는 전체 확인 불가를 유지하며 native 정책·계정 생성·운영 배포는 변경하지 않습니다.
- 다른 Afterglow DB로 만들어져 현재 DB에 소유 claim이 없는 표준 managed flavor가 "native ID is not owned" 충돌로 남던 문제를 수정합니다. 현재 승인 정책의 표준·저장 구성(wanted)과 정확히 같은 결정적 ID, 비공개, 동일 형상 이름, `afterglow:domain-compute-v1:<48자리 hex>` 설명을 모두 만족할 때만 그 native token으로 claim을 다시 기록하고, 이후 기존 사양·ACL drift 검사를 그대로 적용합니다. wanted 밖의 marker flavor는 claim을 만들지 않아 retained로 남고 ACL·노출 상태를 바꾸지 않으며, 수동 CPU 소유 hash marker(amphora 등)는 원래 token을 복원할 수 없으므로 claim·변경 없이 `retained`(`control_state=foreign_marker`)로 무시하고 동기화 상태를 막지 않습니다.
- 대시보드 쿼터 카드의 "Afterglow 정책 확인 불가"가 실제 원인 코드(`compute_pool_native_deadline` 등)를 버리고 항상 `compute_pool_native_unavailable`로 보고되던 것을 수정합니다. 응답 `compute_pool.error`에 원래 fail-closed 코드를 유지하고 프로젝트·코드·원인 예외 형식을 경고 로그로 남깁니다.
- flavor 자동화 동기화가 자신의 graph lease 갱신(EXPIRE)과 대기열 확인 WATCH가 겹치면 503으로 중단되던 문제를 수정합니다. 소유가 유지되는 동안 최대 3회 다시 관찰합니다.

## [1.32.0] - 2026-11-02

현재 완료된 변경 전체를 통합한 GitHub minor release입니다. 정확한 commit의 CI 성공 뒤 불변 tag·앱 이미지·Helm chart와 release notes를 게시합니다. 기존 controller1 장애에 따른 운영 배포 보류는 유지하며, 이 발행을 운영 native/schema/service cutover 완료로 해석하지 않습니다.

### Changed
- 인스턴스 리사이즈를 사용자·관리자 상세에서 실행 중(ACTIVE)·정지(SHUTOFF) 상태 모두 제공합니다(이전에는 정지 상태에서만 버튼 노출). 리사이즈 대상은 VM 생성과 같은 직접 구성·저장 구성·카탈로그 선택을 사용하며, composer options/history/저장에 `instance_id`를 받아 현재 할당 대비 증분 쿼터로 평가하고 동일 사양·이미지 기반 디스크 축소를 차단합니다. 관리자 composer route는 서비스 계정이 멤버가 아닌 tenant 프로젝트에서도 동작하도록 admin-project executor로 조회합니다. 운영 배포·native 정책 변경은 포함하지 않습니다.

### Fixed
- 인증 서비스 장애 화면의 로그아웃 버튼이 장애 화면 아래에 열린 확인 창 때문에 동작하지 않던 문제를 수정합니다. 장애 화면에서는 확인 없이 바로 로그아웃합니다. 인증 서비스 시도가 연속 3회 실패하면(같은 재시도 대기 구간의 refresh·`/me` 실패는 한 번으로 계산, 429는 제외) 이 기기에서 자동 로그아웃해 무한 재시도로 다시 로그인하지 못하던 상황을 해소합니다. 자동 로그아웃은 다른 탭에 broadcast하지 않습니다.
- 도메인 관리자(Default 프로젝트 manager)가 도메인 IAM에서 자기 자신의 프로젝트 역할을 올리거나 내릴 수 있습니다. 시스템 관리자 계정이기도 한 관리자는 본인 편집도 "Privileged accounts are read-only"로 막혔습니다. 다른 특권 계정 편집 차단과 native admin 신규 부여 금지(삭제만 허용)는 유지합니다. 그룹·상속으로만 권한이 있는 멤버도 행의 "역할 편집"으로 직접 역할을 추가할 수 있으며, 그룹·상속 역할은 읽기 전용으로 남고 멤버 제거는 직접 역할이 있을 때만 가능합니다.
- 프로젝트 멤버 역할 저장·멤버 제거·프로젝트 생성·생성 권한 위임이 다른 작업이 역할 그래프 lease를 잡고 있으면 즉시 409 "Another role change is in progress"로 실패하던 문제를 수정합니다(로컬에서 활성화된 managed flavor 조정이 약 39초 pass마다 lease를 보유하는 것을 관측했습니다. lease만 잡는 대기 writer 3회는 보유 중 0.17~0.48초 안에 획득했고 조정 상태는 `foreground_iam_waiting`으로 양보 후 다음 pass에서 재검증합니다). 이 쓰기들은 이제 기존 foreground FIFO 대기열(최대 15초)에 들어가며, 대기자를 관찰하는 백그라운드 조정은 완료된 단위 사이에서 양보합니다. 15초 안에 lease를 얻지 못하면 여전히 409입니다. 전역 직렬화와 fail-fast 쓰기의 대기열 추월 금지는 유지합니다.
- 인스턴스 시작·중지·리사이즈 직후 자동 새로고침이 시간 초과(30초)나 권한 갱신으로 취소되면 상세 화면 전체가 "서버 오류"로 바뀌던 문제를 수정합니다. 이미 불러온 인스턴스는 그대로 두고 "최신 상태를 새로고침하지 못함" 경고만 표시하며, 시간 초과는 별도 문구로 구분합니다. 처음 불러오기 실패는 기존처럼 오류 화면입니다.
- 리사이즈 요청이 Nova에 접수된 뒤에도 상태 새로고침이 끝날 때까지 또는 요청 중 access token이 갱신되면 리사이즈 창이 "리사이즈 중…"으로 남아, 다시 확인을 누르면 중복 요청이 실패하던 문제를 수정합니다. 접수 즉시 성공으로 창을 닫고 상태는 백그라운드에서 갱신합니다.
- 인스턴스 콘솔 로그 조회가 Nova 404/409(로그 없음·중지 상태)와 403을 500으로 바꾸던 것을 원래 상태 코드와 `console_log_unavailable`로 그대로 전달합니다.
- 창 포커스·탭 복귀 때마다 프로젝트 관리 권한을 다시 확인하는 동안 사이드바·명령 팔레트의 "프로젝트 관리" 메뉴가 사라졌다 나타나던 문제를 수정합니다. 같은 로그인·도메인 범위의 재확인 중에는 마지막으로 확인된 권한을 유지하고, 재확인 실패·범위 변경·로그아웃 시에는 즉시 숨깁니다.

## [1.31.4] - 2026-11-01

현재 완료 source의 patch release다. 아래 source-only 검증 기록은 유지하며 exact-SHA CI·tag/image 발행·운영 Kolla 배포 수용 결과는 release checklist에 따로 기록한다.

### Added
- 기본 네트워크가 아직 지정되지 않은 정상 상태는 GET `/networks/default`에서404 대신200 `network_id:null`로 반환하여 반복되는 브라우저404 표시를 제거합니다. Wizard의 이전404 특례를 삭제하며 DB503·인증/실제404 오류, 기존 네트워크 fallback과 읽기 전용 계약을 유지합니다. 자동 생성/지정·schema 변경·운영 배포는 없습니다.
- 리소스 선택의 도메인·프로젝트 표시를 같은 검증 세션의 브라우저 sessionStorage에 제한적으로 보존하여 재열기·새로고침의 반복 조회를 줄입니다.30초 fresh 표시와120초 이내 재검증 중 비활성 표시를 구분하고 logout·범위·권한 변경 시 즉시 폐기합니다. Backend는 비관리자 workspace의 expensive project 후보 목록만30초 재사용하며 native 권한·멤버십·활성 상태는 계속 검증합니다. 관리자·도메인 directory의 live 권한 조회, 명시 새로고침과 실제 scope 전환/생성 검증은 유지합니다. 운영 배포는 포함하지 않습니다.
- 프로젝트 인스턴스 목록은 충분한 desktop 폭에서 가로 스크롤 없이 작업 메뉴까지 표시하고 긴 IPv6·라이브러리 이름을 셀 안에서 줄바꿈합니다. 별도 정렬 select 대신6개 열의 오름차순·내림차순·기본 최신순 정렬과 같은 mobile 버튼을 제공하며, tutorial은 VM 생성 옆에, 페이지당 행은 이전/다음 옆에 모았습니다.9개 언어·권한·원본 데이터와 실제 cloud 작업 계약은 유지하며 운영 배포는 포함하지 않습니다.
- 볼륨 백업의 읽기 전용 정책 목록을 POST에서 GET으로 전환해 모든 요청이200이어도 동시 원본 볼륨·백업 GET이 취소되어 서버 오류로 보이던 경합을 수정합니다. 실제 정책 저장·삭제의 cache invalidation과 프로젝트·소유권 경계는 유지하고, 조회 실패 뒤 성공-empty 그림을 표시하지 않습니다. Backend/frontend 동시 전환이 필요하며 운영 배포·native 백업 변경은 포함하지 않습니다.
- 과거 인스턴스의 검증 사양 표시가 없을 때 최근 인스턴스·목록·상세에서 원래 flavor 이름을 표시합니다. 사양과 이름 모두 없는 경우만 확인 불가를 유지하며 기존 VM/flavor·생성/resize admission은 변경하지 않습니다.
- 네트워크 canvas에서 모든 NIC의 실측 TX/RX를 독립 양방향으로 표시하고 저속 트래픽도 반영합니다. 미측정·0과 추정 trunk/FIP/Internet은 움직이지 않습니다. 스위치 아래 기본 여백은100px,추가연결당6px의공유band로배치하고실제NIC별방향에맞는lane순번으로왼쪽진행선교차와불필요한되꺾임을줄입니다. 개별 packet capture·운영 배포는 포함하지 않습니다.
- 인스턴스의 상위 케이블 길이·자동 여백 계산을 같은 네트워크 연결로 한정합니다. 스위치 하위 전체 연결 기준은 유지하며 다른 망의 NIC 개수 때문에 무관한 연결 높낮이가 바뀌는 현상을 수정합니다.
- 명시 로그아웃은 서버 응답을 기다리기 전에 전용 `/logout` 페이지로 이동합니다. 열린 연결·서버 세션·브라우저 인증정보 정리를 실제 상태로 표시하고 완료 뒤 `로그인으로 돌아가기`를 직접 선택합니다. 서버 폐기 실패와 브라우저 제거 실패를 구분하고 refresh 경합·새 로그인 보호·탭 broadcast를 유지하며 운영 배포는 포함하지 않습니다.
- 전용 로그아웃의 access 만료401에서는 같은 세션의 refresh로 새 자격을 얻어 서버 폐기를 완료합니다. 일반/전체 로그아웃 모두 적용하며 네트워크/503 결과 불명 요청은 자동 재전송하지 않습니다.
- 일반 로그아웃 버튼의 확인 창을 복원합니다. 취소하면 현재 화면과 세션을 유지하고 확인한 뒤에만 `/logout` 정리 화면으로 이동합니다.
- 검증된 동일 세션의 완전한 refresh 응답은 추가 `/auth/me` 없이 적용하고, 토큰 회전만으로 tutorial·프로젝트 표시 목록·미읽음 알림을 다시 읽지 않습니다. 연장되지 않는 만료 직전의 선제 lifecycle 회전도 억제하며 복원/부분/raw 상태 검증·실제401/만료·명시 복구는 유지합니다. Backend `/me`와 Personal 준비는 같은 요청/graph lease의 native 읽기를 재사용하고, 완전한 native 이름 목록이 있는 일반 username만 상세 조회를 정확한 후보로 좁힙니다. 이메일/SDK fallback의 계정 유일성, 공급자·조직·범위 검증과 쓰기 잠금·세션 회전/폐기는 유지하며 schema/config·운영 배포는 변경하지 않습니다.
- VM 생성에서 코어·메모리·승인 GPU 모델/장 수를 직접 구성하고 사양 flavor를 저장·재사용하는 경로를 추가합니다. 같은 컴퓨트의 현재 CPU/RAM/GPU 잔량·max_unit·native/domain/project quota에 따라 선택 범위를 제한하고 소진/미확인 옵션은 선택 불가로 표시합니다. 본인·프로젝트별 저장 구성과 브라우저의 계정/target별 비밀 없는 자원 초안 복원을 제공하며 기존 catalog·native ID/name/VM 참조와 실제 생성의 fresh admission을 유지합니다. 운영 배포·자동화 자동 활성화·quota 변경·자원 예약은 포함하지 않습니다.
- VM 직접 구성의 CPU·메모리·GPU 개수 드롭다운을 동기화된 숫자 입력과 슬라이더로 바꿉니다. 현재 최소/최대와 단위를 표시하고 GPU 모델 select·같은 호스트 잔량·정확한 이산 허용 값·저장/복원 경계는 유지합니다. 빈 값/소수/범위 밖 숫자로 이전 사양을 저장·진행하지 않습니다.
- VM 직접 구성 창에서 CPU/RAM-only와 승인 GPU 모델·장 수별 quota/실제 동일호스트 잔량을 한 번에 받아 선택을 client snapshot에서 즉시 계산합니다. 자원 변경마다 가용량 GET을 기다리지 않으며 manual/periodic 갱신과 저장·실제 생성의 fresh 검증은 유지합니다. 직접 구성 vCPU는2·4·6…128만 허용하고 최소 reset은2CPU이며 기존 native flavor·VM의1CPU 등 사양/ID는 바꾸지 않습니다. Composer 응답 계약이 바뀌므로 backend/frontend를 함께 전환해야 합니다. DB/schema·quota·자동화 활성화·운영 배포는 변경하지 않습니다.
- Flavor 자동 조정과 로그인 간 전역 IAM 잠금 경합으로 비밀번호·SSO callback이 즉시409로 실패하던 문제를 수정합니다. Foreground IAM은 최대15초 FIFO 대기하고 조정 작업은 native 쓰기/readback을 마친 경계에서 잠금을 양보하며 읽기 전용 host 관측은 잠금 밖에서 수행합니다. 인증·인가·개인 프로젝트 준비·unknown native 쓰기 재전송 금지는 유지하고 quota·자동화 활성화·DB schema는 바꾸지 않습니다.
- VM 직접 구성의 GPU는 새 창마다 없음으로 시작하고 검색 가능한 현재 도메인·프로젝트의 선택 가능 모델/장 수만 제공합니다. 같은 열린 창의 선택·단일 가용량 snapshot·fresh 저장 admission과 결과 불명 복구는 유지합니다.
- VM 사양 저장이52.2초 뒤200으로 끝나도 공통30초 브라우저 deadline 때문에 실패처럼 보이던 경로를 수정합니다. 저장 POST에만120초 deadline과 UUID `operation_id`를 사용하고, 응답 유실은 private24시간·최대4096개 receipt의 exact operation GET으로 현재 권한·정책·native 소유권/사양/ACL·가용량을 다시 확인합니다. 확인된 결과는 기존 사양 선택으로 이어가며 저장/native 이름을 찾아 수동 복구하거나 POST/native 쓰기를 replay하지 않습니다. 미확인·만료·부분 결과의 unknown 차단을 유지하며 새 DDL·quota 변경·운영 배포는 포함하지 않습니다.
- 소비자 VM 생성·저장 구성·검토·상세/resize의 사양 표시는 native flavor 이름/UUID 대신 실제 코어·RAM·확인된 GPU 모델/장 수를 사용합니다. 기존 VM의 미확인 사양은 이름으로 추정하지 않으며 내부 native ID/name·API 요청·관리자 native 관리 표시는 보존합니다.
- 전체 탐색 drawer는 기본 목적지를 항상 보이는 Hub로 모으고 즐겨찾기를 상단에 유지합니다. 관리자·사용자 모두 모든 서비스 카테고리는 메뉴 초기·재열기부터 보이며 하위 목적지만 명시적으로 펼칩니다. 기존 권한/service/beta 필터·계정별 즐겨찾기 설정과 문맥 sidebar는 보존합니다.
- VM 생성 첫 사양 화면은 리소스·GPU·저장 구성·사양 목록 준비 후 표시합니다. 사용자가 제공한 `output/afterglow-loading/index.html`의 문자 전용 canvas 링·문자 비·물결 반사를 준비 패널 전체에 edge-to-edge로 채우고 실제 pending 작업을 링의 계산된 정확한 중심에 표시합니다. 별도 제목·도움말 footer·회색 padding·artwork card는 제거하며 접근 가능한 닫기는 장면 우상단 overlay로 유지합니다. 기존 semantic surface/accent/ink를 사용해 현재 light/dark·palette 변경을 열린 장면과 정적 모션 감소 frame에도 즉시 반영하고 매 frame style 조회는 하지 않습니다. 준비 후 기존 wizard chrome·padding은 유지합니다. 렌더링은 최대24fps·DPR1.5·240만 backing pixels로 제한하고 hidden/offscreen/완료 상태에서는 반복을 멈추며 unmount에서 frame·observer·listener를 정리합니다. Canvas 실패에서도 실제 상태·오류·명시 재시도를 유지합니다. 가짜 진행률·시간·문구 timer·추가 요청·최소 대기는 만들지 않고 정상 background 갱신은 폼을 유지합니다. Source 변경이며 이 후속의 checks·운영 배포 완료를 의미하지 않습니다.
- VM 준비에 승인된 문자 링·비·수면 반사 장면을 모든 초기 조회·부분 대기·인증/AI·작업/새로고침 control로 통합합니다. 공통 LoadingState의 전체/부분 영역은 같은 live renderer와 실제 작업 문구를 쓰고 작은 inline/control은 같은 renderer의 정적 frame으로 반복 비용을 줄이며 현재 theme을 즉시 반영합니다. 이미 읽은 데이터·초안의 background 갱신, 실제 전송률·배포 단계와 기존 실패/불명/재시도 경계는 유지합니다. 옛 spinner/skeleton/activity 컴포넌트는 caller 전환 후 제거하며 가짜 percent·완료·추가 요청·최소 대기를 만들지 않습니다. Source 변경이며 integrated 검증·운영 배포 완료를 의미하지 않습니다.
- 운영 이벤트에 browser 버튼·링크·폼·탐색과 구조화된 client 오류 관측, 서버 로그인 성공/실패·중간 stage·요청 결과를 구분해 수집하고 상세·상관 식별자 필터를 제공합니다. Browser 관측을 업무 성공으로 세지 않으며 입력값·DOM 본문·URL query/hash·비밀번호/token·요청/응답 본문·원문 예외는 수집하지 않습니다. Bounded best-effort 수집이며 과거 이력 생성·무손실 감사·운영 rollout을 주장하지 않습니다.
- GPU 없는 메모리 특화 flavor를CPU당RAM4/8/16GiB의 동일 호스트 지원 조합으로 자동 생성합니다. 신규 이름과 검증된 표시명은 `mem.*`,2GiB는 `cpu.*`이며 기존4/8GiB의native ID·이름·VM 참조와 GPU 조합은 유지합니다. VM wizard의 메모리 분류도 이름 접두사 대신 실제RAM/vCPU 비율을 사용합니다. 운영 배포·기존 자동화 활성화·quota 변경은 포함하지 않습니다.
- 도메인 manager가 IAM에서 프로젝트별 GPU 추가량을 요청하고 처리 상태를 확인하며, 관리자는 할당량 화면에서 요청을 검토합니다. 관리자가 기존 도메인/프로젝트 한도를 수동 조정한 뒤 현재 목표 충족을 확인해야 완료되며 요청·결정 자체는 quota를 변경하거나 GPU를 예약하지 않습니다. 새 SQL104는 운영 적용 전 별도 승인과 schema 검증이 필요합니다.
- 관리자 Flavor에서 Nova PCI alias 설정과 Placement의 GPU·오디오·미분류 장치, 매핑 및 사용량을 구분해 보고 정확한 alias를 선택해 GPU 그룹을 만듭니다. 새 GPU flavor와 도메인 pool은 같은 그룹 이름을 쓰며 기존 flavor는 보존합니다. 별도 alias 요청의 같은 물리 카드 배정과 운영 배포는 보장하지 않습니다.
- 채팅 전송부터 첫 답변 텍스트 수신까지의 **TTFT**를 응답별로 표시합니다. 일반·임시 채팅·재생성·재시도에서 각각 측정하고 최초 값은 고정하며, 추론/상태/도구 이벤트와 관측하지 않은 과거 기록에는 가짜 측정값을 만들지 않습니다. 서버 저장·provider 실행 계약은 변경하지 않습니다.
- 사용자·관리자 인스턴스/네트워크/볼륨을 목록 우선으로 정리하고 접힌 추이·별도 용량 분석·하단 페이지 조작, 한 자동 새로고침 선택 메뉴, 짧은 UUID 복사와 공통 상태/행 작업을 제공합니다. 서비스 기능명·즐겨찾기/최근 탐색, VM 사양 실패/빈/필터 구분, 대시보드 빈 상태·관리자 우선순위, Palimpsest·설정 작업별 탭, 토폴로지 소유권 묶음/선택 상세와 기본 꺼진 연결 애니메이션을 함께 적용합니다. Native 권한·리소스 생성/삭제 계약과 운영 배포는 별도입니다.
- 라이트의 흰 카드·표·편집 입력과 회색 읽기 전용/비활성 표면을 구분하고 상태 글자 대비·공통 글자/조작 크기·선택/포커스·차트 면/선·토폴로지 배경을 두 테마에서 정리합니다. 순환 테마 버튼은 라이트·다크·시스템 직접 선택과 현재 적용 결과로 바꿉니다.
- 공개 `/docs/iam`에 조직 manager·프로젝트 역할과 Waygate·Drover·Lumen·Palimpsest의16개 등급·30개 세부 역할을 기능별로 설명합니다. 기본 클라우드 정책, 최소 권한 조합, 소유권·범위·API 키 제한과 오류 확인 절차를9개 언어로 제공하고 기존 가이드에서 연결합니다. 새 가이드에 전역 관리 역할 설명은 포함하지 않으며 실제 IAM 정책·할당·배포는 변경하지 않습니다.
- IAM 가이드의 프로젝트·Waygate·Drover·Lumen·Palimpsest 등급에 방향 그래프를 추가합니다. 실제 역할 연결과 서비스 기능 포함을 구분하며 native member/reader 가지, 모바일 세로 배치, 아홉 언어·화면낭독기·JavaScript 없는 렌더링을 지원합니다. 실제 역할 할당이나 인가 정책은 바꾸지 않습니다.
- GPU 전체·12 vCPU 또는64 GiB 이상·관리자 추가 지정 flavor에 Nova metadata 기반 사용 일정을 추가합니다. 새 인스턴스와 기존 대상의 한 달 유예, 사유 있는 연장,7/3/1일 알림·전역 bell, 기본 shelve/offload 및 선택 정지/삭제를 제공합니다. 자동 삭제는 볼륨 기본 보존·명시 동의 삭제와 관리형 Palimpsest 자원 기록의 보존 tombstone을 구분합니다. 일정 DB·새 migration은 없으며 실제 운영 적용과 native metadata 직접 수정 권한의 정책은 별도입니다.
- 외부 로그인 계정에 이메일 확인과 새 공급자 세션을 통한 최초 로컬 패스워드 생성을 추가합니다. Keystone 원자적 create-only 확장과 별도 Galera 검증이 필요하며 기존 패스워드는 덮어쓰지 않습니다. 결과 불명은 자동 재전송하지 않고 관리자 확인이 필요하며 IdP MFA·비활성화 우회 위험을 안내합니다. 운영 반영은 별도입니다.
- 관리자 사용자 화면에 **난수 비밀번호 재설정 및 메일 전송**을 추가합니다. Fresh system-admin이 exact 사용자·유일한 등록 메일·검증된 STARTTLS·회수 store를 확인한 뒤32자 난수를 native 관리자 setter에 한 번 적용하고 메일로 전송합니다. 비밀번호는 응답·로그·DB·감사에 남기지 않으며 메일 전달·세션 회수·감사 실패와 쓰기 불명 결과를 구분합니다. 공개 분실 요청은 기존 일회용 변경 폼 링크를 유지하고, 실제 비밀번호 메일의 mailbox 보관 위험과 사용자 즉시 변경을 안내합니다. 강제 첫 로그인 만료·운영 배포는 포함하지 않습니다.
- 사용자 계정 설정에 **프로필·SSH 키·Beta 기능·세션·MCP·활동** 순서의 왼쪽 사이드바를 추가합니다. 각 항목을 독립 주소로 열고 현재 선택·브라우저 뒤로/앞으로·새로고침을 유지하며 모바일 전체 메뉴·접힌 아이콘 메뉴·명령 팔레트에도 같은 목적지를 제공합니다. 기존 비밀번호·로그인 작업 공간과 계정 기능/권한을 유지하고 Beta/MCP 진입 링크를 새 화면으로 연결합니다. 운영 배포는 포함하지 않습니다.
- 도메인 CPU·RAM·승인 GPU 모델 정책과 선택적 프로젝트 상한, 표준 Nova/Placement API 기반 flavor 자동 관리를 제공합니다. Nova source patch·fleet qualification 의존성을 제거하고 호스트 단절/목록 누락/축소에도 마지막 지원 사양을 보존하며 관리자 명시 제거만 제외합니다. GPU는 관리자 승인 이름 단위·exact resources/extra specs/alias 연결로 생성하고 신규 장치를 자동 승인하지 않습니다. 도메인 모델 allocation이 허용하는 모든 enabled 프로젝트(후속 생성 포함)에 private flavor 접근을 동기화합니다. 기존 VM/manual flavor는 유지하고 native 프로젝트 quota도 검사합니다. 직접 CLI/API의 전역 domain quota 집행·운영 활성화는 포함하지 않습니다.
- 접속 트래픽 분석에서 국가 미확인 중 검증 가능한 사설·특수 목적 IP 대역을 별도 표/카드로 표시합니다. `172.30.0.0/16`, `172.31.0.0/16`, `10.8.0.0/16` 같은 고정 집계 대역과 출발지/연결 상대 근거를 구분하고, proxy 뒤 원본·관리망·VPN을 추정하지 않습니다. 국가/origin 합계·신뢰 정책·원문 IP 미저장을 유지하며 과거 집계를 소급 복원하지 않습니다. 운영 반영은 별도입니다.
- 관리자·프로젝트 인스턴스/볼륨 목록을 생성일 최신순으로 기본 표시하고 정렬 기준(최신순·오래된순·이름 오름차순·이름 내림차순)을 추가합니다. 관리자 목록은 전체 필터 결과를 정렬한 뒤 페이지를 나누며 정렬 변경 시 첫 페이지·선택·상세를 초기화합니다. 프로젝트 볼륨 응답에 native 생성 시각을 포함하고 기존 권한·검색·새로고침 동작은 유지합니다. 운영 배포는 포함하지 않습니다.
- 인스턴스/볼륨 tutorial 목록도 같은 정렬 기준과 marker 순서를 사용하도록 맞추고, 생성 시각이 없던 이전 볼륨 목록 캐시를 재사용하지 않도록 응답 cache namespace와 mutation 무효화를 함께 갱신합니다.
- 관리자 그룹 멤버 추가에서 검색 전 후보 전체를 보여주고 검색 결과 다중 선택·일괄 추가를 지원합니다. 각 사용자는 기존 권한 검증을 거치며 실패 시 남은 요청을 중단합니다.

### Fixed
- 네트워크 canvas의 이름·CIDR chip과 uplink badge를 실제 화면 크기로 측정해 서로 및 카드 이름/IP·소유 domain heading과 겹치지 않게 배치합니다. 이전 network box 폭 때문에 다른 이름이 바깥으로 밀리거나56px chip으로 축약되던 경로를 제거하고 긴 이름/주소를 감쌉니다. 이동한 이름은 원래 network anchor와 연결하며 선택·기존 저배율 요약·NIC/케이블/수동 배치 계약은 유지합니다. Source 변경이며 최종 browser/test 인수와 운영 배포는 별도입니다.
- VM 직접 구성의 본문 저장/계속과 footer 다음을 footer의 한 저장/계속 action으로 통합합니다. 미완성 숫자·slider·저장 중 중복 요청을 차단하고 실패 시 입력/단계를 유지합니다. 구성 저장은 기존15초 FIFO IAM lease 대기로 background 작업의 안전한 양보를 요청하며 fresh 권한·정책·용량 검증과 mutation non-replay를 보존합니다. 기본 네트워크 미설정404는 선택적 부재로 구분하고 navigation hidden backdrop의 pointer focus 경고를 제거합니다.
- 서비스 계정 Keystone 인증 토큰만 프로세스에서 재사용해 반복 password exchange를 줄이고 사용자 권한 확인은 매 요청 유지합니다. Dashboard 표시 inventory45초·mutation 무효화, 독립 connection의 bounded pool 조회, nonblocking metrics와 정상 token 갱신 중 화면 보존·usage schedule 중복 조회 병합을 적용합니다.
- Refresh 회전과 최대30초 복구 receipt를 원자적으로 기록해 응답 유실·동시 갱신을 복구하고 logout·native/provider 회수·scope·원래 수명을 재검증합니다. Valkey는 안전한 읽기만 제한 재시도하며 임의 쓰기/pipeline을 재실행하지 않습니다. Access 기본1시간·refresh/로그인 최대7일로 설정 생산 경로를 맞추고 기존 짧은 정책을 보존합니다. 운영7일 로그인에는 승인된 Keystone/Fernet 보존 정책 동시 배포와 새 로그인이 필요하며 이번 변경은 미배포입니다.
- VM 생성 flavor에서 GPU 타입을 상단 버튼으로 바로 고르고 생성 가능한 사양만 목록·분류 개수·검색·페이지 계산에 포함합니다. 부족 사유·GPU 잔여량 배지는 제거하고 새로 막힌 선택을 자동 대체하지 않습니다. 프로젝트 native CPU/RAM quota·사용량은 도메인 pool과 분리해 표시하며 무제한에서도 실제 사용량과 선택 후 값을 유지합니다. API eligibility와 실제 생성 admission·quota 정책은 바꾸지 않으며 운영 배포는 포함하지 않습니다.
- Kolla country-startup의 실제 Ansible 검증 fixture에 정제 PCI alias snapshot 설정층을 함께 제공하여 필수 path 누락으로 country pin/restart guard까지 도달하지 못하던 회귀를 수정합니다. 운영 startup guard·설정·서비스는 변경하지 않습니다.
- VM 생성 flavor 목록의 공통 Nova/Placement 관측을 read-only background role이 미리 수집하여 Redis에 보관합니다. 현재 프로젝트 가시성·quota는 요청마다 다시 확인하고 생성 직전 native admission은 fresh로 유지하며, 누락·만료 관측은 미확인으로 차단합니다. Private ACL 읽기는 최대8개로 제한 병렬화합니다. 운영 배포·quota/ACL 변경은 포함하지 않습니다.
- 관리자 수동 extra-spec 추가/삭제도 기존 flavor cache wildcard를 무효화하여 저장된 생성 카탈로그가 성공한 편집을 계속 보여주지 않도록 연결합니다. 수동 새로고침은 최신의 유효한 저장 관측을 읽는 advisory 경로이고 실제 생성 admission만 native fresh입니다.
- 인스턴스·볼륨·네트워크와 관련 관리자 목록의 검색/필터/정렬 label과 입력·새로고침 기준선을 공통 toolbar로 맞추고, VM wizard의 전체 페이지 버튼 나열을 범위·현재 쪽·이전/다음으로 바꿔 좁은 화면의 가로 넘침을 제거합니다. 용량 분석에서도 새로고침을 유지하고 탭 전환 중 대기 검색과 선택 상태를 보존합니다.
- 개발 Compose backend에 정제된 Nova PCI alias snapshot의 전용 read-only 디렉터리를 연결합니다. 로컬 GPU 그룹 작성 시 alias 목록이 unavailable이던 구성을 복구하며 원본 Nova 설정·비밀은 mount하지 않습니다. GPU 그룹 승인과 도메인 한도는 별도 관리자 결정이고 미승인 PCI 사용량의 차단은 유지합니다.
- GPU 증액 요청의 세션 검증이 정상적인 Keystone root token 갱신을 세션 철회로 오인하지 않도록 수정합니다. 세션 삭제·차단과 사용자/도메인/프로젝트·scope/provider 변경 검사는 유지합니다. 운영 배포는 별도입니다.
- CPU-only flavor의 신규 Nova 이름과 검증된 화면 표시는 실제RAM/vCPU4GiB 미만을 `cpu.{vCPU}c_{RAM GiB}g`, 이상을 `mem.{vCPU}c_{RAM GiB}g`로 구분합니다. 기존 ID·native 이름·VM·하드웨어는 유지하고 수동 CPU-only flavor도 확인 후 자동 관리합니다. Private 프로젝트 접근은 동기화될 수 있으며 Public Nova 직접 요청의 Afterglow 정책 우회는 유지됩니다.
- 도메인 GPU pool에서 허용한 VM 생성도 GPU guest 초기화와 GPU 모니터링 보안 그룹을 유지합니다. Pool 적용 중에는 기존 프로젝트 GPU reservation을 중복 생성하지 않습니다.
- GPU 관리·생성 화면의 개수와 필터는 승인된 주 alias만 사용해 이름에 audio가 없는 동반 장치를 중복 계수하지 않습니다. 승인·spec을 확인할 수 없는 managed flavor는 미확인으로 표시하고, 보이지 않는 퇴역 flavor의 기존 VM은 이름에 포함된 장 수를 대시보드 참고 수치로 보존합니다. Catalog 분류는 현재 DB snapshot을 사용하고 장애 시 미분류로 보류합니다.
- 도메인 GPU pool이 활성/중지된 경우에도 native CPU/RAM 프로젝트 quota·allocation ceiling·새 프로젝트 defaults를 편집/적용하도록 복원합니다. Pool cap은 stock Nova quota를 대체하지 않으며 기존 suppression·pool 조회 의존성을 제거합니다. 명시 quota 변경 후 GPU flavor 적격성을 새로 평가하고 native 예산/사용량·예약/권한·readback·unknown journal 검증은 유지합니다. 자동 증액·운영 quota 변경은 하지 않습니다.
- 빈 DB의 Compute/Cinder 기본 AZ를 검증된 유일 후보로 자동 초기화하고 lifecycle 주기로 기존 정책의 이름·삭제된 AZ를 재검증합니다. 유효 선택·일시 중단된AZ·명시NULL·동시 관리자 변경을 보존하고 다른 network/project/flavor ID를 추정하지 않습니다. 같은 DB의 policy writer를 모두 새 버전으로 전환한 뒤 실행해야 합니다. Kolla importer가 실행 중 갱신과 같은 key를 만들 때도 실패 대신 실제 승자를 보존합니다. VM 목록의 공통 기본AZ 오류를 구분하고 Nova 대역폭 사양은 KiB/s 원 단위로 표시합니다. 관리자 목록의 인증 준비·scope 경합을 고치고 자동 관리의 비활성·실행 이력 없음·native 준비 실패를 노출합니다. Nova 운영 배포·자동 flavor 활성화는 포함하지 않습니다.
- 공유 DB 개발 환경의 오래된 Lumen0.6.9 source 고정을 사용자 승인으로 현재 운영0.6.12 exact revision으로 갱신하고 양 architecture API/worker·converter 실행을 확인했습니다. 별도 승인된 MariaDB controller1 정상 재합류로 원래 DB read는 복구했으나 암호화 키 불일치·SQL103 미적용 때문에 전체 앱 기동은 보류했습니다. DB 주소·기존 키·운영 app과 schema는 변경하지 않았습니다.
- 대시보드 최초 로딩·미수집·일부 수집·성공·오류의 metric slot과 recent/aside 구조를 유지하고, background poll이 성공한 빈 상태를 skeleton으로 바꾸던 점프를 제거합니다. VM 메트릭은 현재 프로젝트 Nova UUID의 기존 native API로 전환하고 node-exporter host iframe과 일반 사용자 Grafana catalog 접근을 제거합니다. Sidebar/drawer의 전역 VM 생성 CTA를 없애 인스턴스 페이지·tutorial 진입으로 통일하고 모든 서비스 상위 탐색과 backup glyph를 정리합니다.
- 조직 공급자 인증의 read-only binding SQL connection을 native domain/membership 조회 전에 반환해 느린 native 응답이 다른 로그인 정책 조회의 풀을 점유하지 않게 합니다. Fresh 권한 검사와 fail-closed는 유지하며, 운영 Galera 연결 장애의 복구나 인증 cache 우회는 포함하지 않습니다.
- Cloud Shell의 서버 권위를 현재 로그인 family·사용자·도메인/프로젝트 revision에 묶고 원본과 별도인 셸 파생 token을 추적·명시 회수합니다. 준비 heartbeat·취소된 native 쓰기 drain·versioned cleanup으로 stale reconciliation과 singleton 누수를 막고, 같은 프로젝트의 다른 사용자/로그인 전환도 이전 terminal을 폐기합니다. Egress-only SG와 native runtime proof를 강제하며 stock Zun CPU shares 대신 CFS·memory/swap·PID512·RO rootfs·bounded tmpfs/log·사전 metadata/관리망 차단을 집행하는 pinned native extension/holder를 추가합니다. WS ticket access log 보호를 적용하며 운영 적용은 모든 eligible compute의 native/Kuryr/rootwrap qualification과 별도 승인 후 수행해야 합니다. 홈 삭제·운영 변경·Keystone chain 회수 보장은 포함하지 않습니다.
- Cloud Shell 파생 token 폐기 장애가 이미 commit된 scope 회전·blacklist·세션 회수를 실패로 덮어쓰지 않도록 하고 strict 폐기/로그아웃 pending 신호는 유지합니다. Family pointer 없는 기존 세션의 blacklist를 복원하고 승격 중 회수의401·credential cleanup을 보존합니다. 손상 receipt는 fail-closed로 격리하며 no-TTL resource-owner fence로 active/receipt TTL 뒤에도 unknown CREATE/home의 새 셸·홈 reset을 차단합니다. Exact cleanup만 소유권을 해제하고 구형 API와 mixed writer 운영은 금지합니다.
- 사용자·도메인 IAM·관리자 사용자/그룹의 일반 권한 선택과 검색에서 native `admin`을 비활성 표시 대신 완전히 제거합니다. 읽기 전용 direct metadata를 별도 제공해 기존 역할명·상속 표시는 보존하고 group/domain 외부 상속과 구분합니다. API 신규 grant 차단, 기존 할당, `project_admin`·서비스 관리자 역할과 별도 시스템 관리자 관리 경로는 유지합니다. 운영 권한 변경·배포는 포함하지 않습니다.
- 관리자 개요의 source별 조회 실패를 실제0과 구분하고 관측 시각/미확인·비활성 정보를 반환합니다. vCPU 할당·물리 대비·Placement 배수와 프로비저닝 저장공간을 실측 이용률과 구분하며100% 초과는 그래프 길이만 제한하고 수치/접근성 값은 유지합니다. Drover 오류 원문은 전체 상세에서 확인하고 Lumen native403은 플랫폼 관리자 회수로 표시하지 않습니다.
- 프로필 비밀번호 변경을 Keystone 본인 변경 API로 전환해 일반 member의 관리자 user PATCH 403을 피합니다. 기존 비밀번호·동일 user/home 검증, 단일 전송, 오류 후 재전송 방지와 재로그인 안내를 적용합니다. 운영 배포는 별도입니다.
- 로컬 password-login의 현재 비밀번호 변경 폼을 관리자 directory·SMTP·최초 생성 확장 가용성에서 분리합니다. 외부/매핑 계정은 actual native history로 변경/생성을 분기하며 상태 불명은 현재 비밀번호 증명만 허용합니다. 프로필 분실 메일 링크·관리자 문의를 추가하고 모든 password recovery는 metadata 유무와 무관한 native existing-only revision proof로 처리합니다. Unconditional PATCH fallback·NULL-revision proof를 거부해 공개 복구의 최초 생성 우회를 차단하고 exact native GET의 무효 subject404와 service401/일반404를 구분합니다. SMTP가 다른 mailbox로 해석하는 comment/display-name 주소도 거부합니다.
- 그룹 목록 새로고침과 멤버 변경이 겹쳐 정상 GET이 클라이언트 cache fence에서 무효화될 때 한 번 최신 목록을 다시 조회해 잘못된 조회 실패를 방지합니다. 실제 재조회 오류는 표시합니다.
- 기본 사용자 대시보드 추세에 공용 Bklit 툴팁과 접근 가능한 수치 펼치기를 제공하고, 중복된 사용자 사이드바 Docs를 제거합니다. 상단 Docs는 모바일에서도 유지하며 관측 시각 없는 데이터에 가짜 시각을 부여하지 않습니다.
- 표준 API-only cutover로 미배포 Nova pool hook/qualification 코드를 제거합니다. 과거 native ABA/pause 회귀는 해당 source의 역사적 검증이며 현재 Afterglow가 native allocation을 직접 변경하거나 외부 요청을 가로챈다는 의미가 아닙니다. Unknown managed create는 persisted dispatch claim과 fresh readback으로 조정하고 blind replay하지 않습니다.
## [1.31.3] - 2026-10-28

### Fixed
- Kolla의 일반 이미지와 Cloud Shell 이미지 선택이 기본 registry 자격증명의 null 값을 공개 레지스트리 익명 접근으로 처리합니다.

## [1.31.2] - 2026-10-28

### Fixed
- Kolla Cloud Shell 검사가 새 toolbox에서 Manila의 선행 실행에 의존하지 않도록 공통 CLI 인증을 먼저 준비합니다.

## [1.31.1] - 2026-10-27

### Fixed
- 1.31.0 frontend 이미지의 누락된 런타임 패키지로 인한 기동 실패를 재빌드로 복구합니다. 발행 이미지의 실제 기동과 운영 전환 검증은 별도로 확인합니다.

### Changed
- GitHub 이미지 빌드의 amd64 self-hosted runner를 `afterglow-arc`로 전환합니다. PR 검증은 기존 hosted runner를 유지합니다.

### Added
- 관리자 프로젝트 삭제 보고서의 유형별 **제거** 버튼으로 대상 프로젝트·리소스 종류가 고정된 모니터에 진입합니다. 기존 관리 화면이 없던 유형을 포함한28종과 하위 프로젝트를 조회하고, 전체ID 확인 뒤 개별 일반 삭제를 요청합니다. 버튼 자체는 삭제하지 않으며 일괄·cascade·force 우회·자동 재전송 없이 native 권한/소유권·관리 자원·최종 프로젝트 삭제 검사를 유지합니다. 운영 배포는 포함하지 않습니다.
- 네트워크 캔버스에서 인터넷 구름과 외부망 스위치를 별도 노드로 표시합니다. 네트워크 상자는 하위 리소스만 감싸며 연결선은 직각 선분과 인터페이스별 독립 연결점을 사용합니다. Internet 표시는 실제 접속 가능성 검증이 아닙니다.
- 조직 프로젝트 생성 권한을 같은 도메인의 Default 프로젝트에 있는 현재 manager 또는 project_creator로 통일합니다. 프로젝트 선택창과 IAM이 같은 생성 권위를 사용하며 IAM의 사용자 관리·프로젝트 관리를 별도 목적지로 나눕니다. Creator-only는 허용된 현재 프로젝트의 소유권·관리 경계를 유지하고 도메인 사용자/로그인 정책 관리 권한을 얻지 않습니다. 기존 domain-scope creator grant를 자동 이동하거나 운영 권한을 변경하지 않습니다.
- 리소스 선택 창의 기본 도메인 순서를 Personal 우선으로 바꾸고 명시 저장한 순서를 보존합니다. 하단 생성 작업을 도메인 만들기·프로젝트 만들기로 정리하고 도메인으로 계속·활성 프로젝트 설정을 제거합니다. 프로젝트 생성은 선택 도메인의 기존 capability, 도메인 생성은 별도 정책을 유지하며 정렬로 작업 scope를 바꾸지 않습니다.

## [1.30.27] - 2026-10-26

현재 완료된 dashboard/native integration 변경의 release 후보입니다. Exact-SHA CI·불변 tag/image 발행·보호된 backup/restore·필요한 Lumen/Palimpsest native release와 전체 inventory cutover가 완료되기 전까지 운영 반영을 뜻하지 않습니다. 과거 source-only 검증 경계는 유지합니다.

### Added
- 도메인 manager IAM에 계정·리소스·다른 도메인 권한을 보존하는 `도메인에서 내보내기`, `project_creator` 없이 가능한 직접 프로젝트 생성 진입점, 이메일 입력 뒤 다중 프로젝트·각 역할을 선택하는 단일 초대 흐름을 추가합니다. Native owner/manager·shared source·불명 변경은 보호하며 기존 초대 수락/부분 실패 journal을 유지합니다.
- 할당량·귀속을 `모니터링 및 배분`으로 통합하고 도메인 전체 관측·귀속·Nova 이력 기반 할당 추세·배분 편집을 독립 조회합니다. 미지원 서비스 예측은 명시 unavailable이며 권위 재검증 중 진입한 탭의 최초 조회가 빠져 계속 loading이던 경로를 수정합니다. 새 multi-project invitation kind는 구형 cohort와 혼용하지 않는 coordinated rollout이 필요하며 운영 변경은 포함하지 않습니다.
- 새 GitLab client로 ID-token `groups_direct`와 UserInfo `groups`·역할별 그룹을 비교하는 독립 loopback 콜백 진단 도구를 추가합니다. PKCE·서명·브라우저/subject를 검증하고 token/secret 없는 private 보고서와 명시 source의 offline mapping 후보만 생성하며 기존 로그인·Keystone mapping/IAM·운영 설정은 변경하지 않습니다.
- GitLab 연동 문서에 현재 환경의 `groups`·`groups_direct` 소문자 전달 확인과, 자동 매핑 대상 Afterglow 그룹도 소문자 전체 경로로 정확히 일치시켜야 한다는 운영 조건을 명시합니다. 기존 그룹·claim·매핑 동작은 변경하지 않습니다.
- 관리자 Lumen 기본 진입을 프로바이더 설정으로 명시하고 다중 account/key pool 관리·현재 연결/검사 상태·키별 정산 relay 기록을 분리합니다. 실제 dispatch receipt의 당시 endpoint/model/operation/time만 반환하며 과거 미기록 경로를 현재 설정으로 추정하거나 secret/prompt를 공개하지 않습니다. Native account/receipt API와 matching converter 및 별도 안전 cutover가 선행 조건이며 기존0.6.9에 기능이 있다고 주장하지 않습니다.
- 모델 설정의 긴 생성 form을 기본 화면에서 제거하고 `모델 추가` 뒤 단일 bounded dialog에서 provider 선택·provider 모델 발견/직접 입력·항목별 이름/종류/text/media/cache 가격 검토와 등록을 제공합니다. 기존 등록 목록 filter/order/edit와 models.dev import를 보존하고 결과 불명인 쓰기는 창을 다시 열어도 같은 actor/scope에서 자동 재전송하지 않습니다.
- 관리자 그룹에서 기본 home/joined 사용자 조회를 유지하면서 Accounts 등 특정 다른 계정 소속 도메인을 명시적으로 선택해 이름·이메일·전체 UUID로 조회하고 추가할 수 있습니다. Fresh system-admin과 graph lease 아래 정확한 사용자/home·group/domain을 검증하며 group 자체 domain에만 명시 admission을 허용합니다. 다른 domain grant·owner/projection·마지막 관리자 보호와 일반 IAM/credential 권한은 유지하고 계정 이동·별도 role grant·운영 변경은 하지 않습니다.
- 관리자 볼륨의 native 이전 ID/키 발급·선택한 도메인/프로젝트 수신·외부 키 수신과 대기 ID 복구/명시 취소를 제공합니다. 실제 human target scope·Cinder policy/quota·owner readback과 Palimpsest 원장을 검증하고 헤더 가장·자동 role grant·POST 재전송은 하지 않습니다.
- Palimpsest 관리자를 inventory-first 레이어 목록·기록된 빌드/출처 미확인 구분·실제 부모/자식 계보와 묶음 참조로 연결합니다. 사용자 에셋 검색은 공개·공유 Hub 묶음, 현재 프로젝트의 이름·태그 서버 검색, 공개 클라우드 환경을 독립적으로 조회하고 실제 로컬 transfer/run 또는 caller-project VM 생성·추적·명시적 자원 정리로 연결합니다. Native Hub read/search와 클라이언트 `bundle unpack` source를 함께 확장하며 기존 권한·비공개 범위·불변 digest/graph를 보존합니다. Matching Hub/client 배포·발행은 별도이며 Docker Hub 연합 검색은 포함하지 않습니다.
- 관리자 토폴로지에 native 소유 도메인 UUID별 상위 상자를 추가합니다. 동명·삭제/미확인 소유자와 shared/external 네트워크를 구분하며 도메인 그룹을 통신 허용으로 해석하지 않습니다.
- Lumen account별 다중 키 관리에 키별 명시적 연결 검사를 추가합니다. 지원 metadata에 따른 JSON ping/pong 또는 일반 ping, 안전한 결과·모델·검사 시각을 표시하고 자동 실행·키 fallback·원본 응답 공개는 하지 않습니다. Matching native Lumen/account027 cutover가 선행 조건입니다.
- Impeccable 초기 제품 맥락(`PRODUCT.md`)과 사용자 선택 image-first 랜딩·쇼케이스 제작 기본값을 기록합니다. 기존 `DESIGN.md`·UI는 유지하며 Live 편집기용 `localhost:8400` script/connect 허용은 승인된 개발 환경에만 한정합니다. Production CSP·기존 API/WebSocket origin과 nonce/hash 권한은 보존하며 Live injection이나 배포는 실행하지 않습니다.
- Cloud Shell workload에 빈 Cinder 홈에서도 동작하는 system Bash 자동완성(명령·하위 명령·옵션·파일 경로)과 오프라인 `cloud-shell-help`, 사용자 정의가 없을 때의 `ll` alias를 추가합니다. 완성 데이터는 build 시 설치된 CLI plugin에서 생성하며 클라우드 resource를 조회하지 않습니다. 사용자 dotfile·권한·bootstrap 경계는 바꾸지 않으며, 게시된 digest로 운영 image를 교체하기 전에는 기존 세션에 적용되지 않습니다.

### Fixed
- Notion worker 종료가 Redis의 내부 timeout 취소와 겹칠 때 scanner를 취소하지 않고 무한 drain하던 경로를 수정합니다. 종료 소유자의 취소를 항상 요청하고 lease cleanup 진입 직전의 pending 취소도 보존하며 실제 HTTP/SDK 완료 전 target/output lease를 해제하지 않습니다.
- 도메인 전체 예측이 Keystone HTTP200의 잘린 project 목록을 완전한 집합으로 오인하던 오류를 수정합니다. 원본 collection metadata·exact-domain unique ID를 확인한 뒤에만 quota/usage를 합산하고 truncation·continuation·불완전 응답은 unavailable로 반환합니다. 기존 manager 권위·비활성 project 포함·100project 한계와 전역 directory 동작은 유지합니다.
- 관리자 그룹의 Accounts 등 명시 source-home 후보를 조회할 때 사용자마다 순차 native GET을 반복하던 N+1 병목을 제거합니다. Native domain LIST의 scope·ID·활성/메타데이터를 엄격히 확인하며 실제 추가의 graph-locked fresh 사용자/권위 재검증과 기본 home/joined directory는 유지합니다.
- 관리자 볼륨 이전의 목적지 자동 인증·실제 owner readback을 native SDK/HTTP로 검증하고, Cinder401 재인증과307/308 redirect 뒤 create/accept POST를 재전송하던 경로를 각각 차단합니다. Redirect Location에 native token·transfer auth key를 전달하지 않으며 대상 역할 부재를 서비스 프로젝트 수신으로 대체하지 않습니다. 운영 반영과 기존 오이전 볼륨 복구는 별도입니다.
- Backend native Keystone·SDK·MCP와 background inventory가 요청별 인증·쿠키·헤더·권위 격리를 유지한 채 HTTP socket pool을 재사용합니다. TLS/CA/proxy·timeout/retry와 fresh native 권한 검사를 보존하며 작업 drain 뒤 pool을 정리합니다. 브라우저 세션 수명·운영 설정·배포는 변경하지 않습니다.
- 관리자 그룹 목록에서 도메인 관리자 reader 권한을 동기화하는 내부 `afterglow-default-managers-*` 그룹이 일반 삭제 대상으로 표시되던 오류를 수정합니다. 기존 캐시에도 즉시 목록 필터를 적용하며 실제 보호 그룹 삭제 금지와 일반 그룹 삭제·권한 검증은 유지합니다.
- 관리자 그룹의 membership 후보 조회에서 삭제 계정의 native user404 하나가 전체 목록을 막던 오류를 수정합니다. 권위·provider 오류는 숨기지 않고 실제 mutation guard를 유지합니다. 멤버/후보에 이름·이메일·전체 UUID·계정 소속 도메인 ID를 표시하고 해당 필드 검색·UUID 선택·조회 상태 구분·명시 재조회와 전체 일치 후보 접근을 제공합니다.
- Backend의 fresh 관리자 guard 안에서 중복 native directory/catalog/authentication을 재사용하고 같은 요청의 검증된 SDK AccessInfo를 사용해 불필요한 재교환을 제거합니다. 권한 proof를 요청 간 캐시하지 않으며 숫자 Server-Timing과 compact summary/quota snapshot으로 응답 경계를 구분합니다.
- Dashboard/admin 목록의 공통 polling을 완료 후 간격·숨김/offline pause·한 manual 후행 요청으로 바꾸고 AbortSignal별 대기를 분리해 중복 GET/force refresh를 합칩니다. 논리 scope/권한/ABA와 mutation은 이전 결과를 폐기하고 정상 bearer 갱신은 draft를 보존합니다. 표시용 SWR은 controller-local30초이며 provider 오류를 숨기지 않습니다.
- 세션 source 기본 절대 수명을 하루로 맞추고 JWT/Redis TTL을 원래 로그인 deadline·native root 만료로 제한합니다. Password/SSO Personal 선택의 불필요한 전체 membership 재열거와 resume/pageshow/online 갱신 누락을 수정하며 terminal-deadline 직전 매 API의 반복 갱신을 방지합니다. 기존 명시 timeout·실제 회수/만료·운영 설정은 보존하고 운영 반영은 별도입니다.
- Helm/Kolla 및 개발 values의 세션 기본값도 하루로 맞추고 backend consumer가 없는 별도 absolute timeout 필드를 제거합니다. 관리자 볼륨 수신은 현재 project-scoped token 대신 검증된 unscoped session root에서 대상 자격을 교환하여 scoped-token rescope 비활성 cloud에서도 동작하며, root 부재는 fallback 없이 거부합니다.
- 관리자 Object Storage를 fixed-executor 전용 API로 분리하고 실제 RGW의 일부 계정403이 전체 목록을 가리지 않도록 readable items와 per-project unavailable metadata를 분리합니다. 부분 조회에서는 전체 합계를 숨기고 미조회 프로젝트/사유를 표시하며403을 빈 계정으로 숨기지 않습니다. 동명 버킷·현재 프로젝트 mutation 경계를 유지하고 native 권한·RGW 설정을 확대하지 않습니다.
- 모델 생성·종류 필터의 binding과 명시적 `model_kind`를 일치시키고 등록 모델의 종류 수정 기능을 추가합니다. 같은 ID·텍스트/공유 token 가격을 보존하고 비활성화·종류 전용 가격 제거를 안내한 뒤 저장합니다. 기존 모델을 자동 재분류하지 않습니다.
- 관리자 Identity 목록·선택 도메인 검사와 인스턴스·이미지·파일 스토리지·로드밸런서·DB 상세의 native transport 불일치로 발생하던 403/404를 수정합니다. Fresh system-admin과 고정 executor에서 실제 부모/하위 자원 소유권을 검증하고 사용자 경로의 격리를 유지합니다. 기존 VM 상세 작업·콘솔·로그를 관리자 경로에 연결하고 telemetry/export의 caller credential 경계는 보존합니다. Trove 관리자 목록은 `/api/v1/admin/database-instances`로 이전하고 조회 실패를 빈 목록으로 숨기지 않습니다. Monitoring SG는 명시한 대상 프로젝트에 생성하고 관리자 이미지 삭제 후 프로젝트 이미지 캐시를 무효화합니다. Source 수정이며 운영 반영은 별도입니다.
- 사용자·관리자 프로젝트 역할 편집에서 native Keystone `admin` 신규 할당을 UI와 API 양쪽에서 차단하고 기존 직접 할당은 회수할 수 있게 합니다. 그룹·상속과 unrelated grant는 보존하고, 도메인 관리자의 privileged-account 예외는 다른 변경 없는 정확한 admin 회수로 한정합니다. `system:all` 전용 시스템 관리자 추가·해제와 마지막 관리자 보호, `project_admin`·서비스별 `*_admin` 정책은 유지하며 기존 운영 역할을 자동 변경하지 않습니다.
- 기존 Kolla native ephemeral OIDC 어댑터의 동작을 공급자별 TOML/Pydantic 설정 기반으로 소스에 통합합니다. Keystone mapping은 유지하며 complete schema/rules digest·native identity·Personal sole-member/primary를 검증합니다. 기존 Personal 재사용과 삭제된 receipt fence 정리·패스워드 shadow 구분을 보존하고 미설정 공급자나 tenant SQL provider로 native trust를 확대하지 않습니다.

## [1.30.26] - 2026-10-24

### Fixed
- 운영자 OIDC의 native mapping으로 Accounts `type: local` 이메일 매핑(`OIDC-preferred_username`/`OIDC-email`)과 로그인 조직의 기존 그룹을 서명된 group claim 조건으로만 선택하는 규칙을 허용합니다. 1.30.25까지 별도 stable-sub mapping만 요구해 의도한 이메일 기반 로그인을 `native_mapping_unsafe`로 막던 문제를 수정하며, 운영1.30.24에 임시 적용한 operator overlay를 대체합니다. Project/role·cross-domain·무조건 group 부여와 tenant SQL provider의 그룹 규칙은 계속 거부하고 canonical ID/home/email readback·issuer/sub 연결 보호는 유지합니다. 1.30.25의 관리자 사용자 삭제와 Accounts 연결 확인을 함께 포함합니다.

## [1.30.25] - 2026-10-24

이번 release 항목은 발행 대상 source를 설명합니다. Exact dev SHA CI·불변 tag/image 발행·cold restore와 SQL102 선행 조건·실제 Kolla 및 로컬 rollout 수용은 별도 checklist의 관측 결과로 기록하며 아직 완료를 주장하지 않습니다. Cloud Shell workload 발행·교체와 pending native amd64 수용은 이 release 범위가 아닙니다.

### Changed
- 운영 operator 설정에 남은 무효 `[gitlab_oidc]`를 보호된 백업 뒤 정리하고 기존 exact Keystone domain-ID 기반 auth registry만 사용하도록 안내합니다. 다른 TOML 값과 실제 image의225개 effective settings는 동일하며 새 image·서비스 재시작·권한 변경은 없습니다. GitLab의 redirect URI 등록은 generic `/auth/callback`으로 별도 확인해야 하며 최종 사용자 로그인을 검증했다고 주장하지 않습니다.

### Added
- 관리자 Identity 사용자 목록의 desktop·compact card에 native 계정 삭제와 전체 UUID 입력 확인을 추가합니다. Fresh system-admin·정확한 home domain·graph lease 아래 자기 계정, executor/설정 서비스·native admin/service/system 권위, 마지막 관리자, 프로젝트/Personal 소유와 미완료 journal을 보호합니다. 세션·권위·목록을 무효화하며 불확실한 삭제를 자동 재전송하거나 프로젝트·자원을 함께 지우지 않습니다. 운영 계정 삭제·배포는 별도입니다.

### Fixed
- 운영자 GitLab/OIDC 최초 로그인에서 verified 이메일과 같은 Accounts 사용자만 찾아 비밀번호 없는 연결 확인을 제공하고, 없으면 새 Accounts 생성 확인을 제공합니다. 기존 Default stable/native 연결 충돌을 모두 “로그인 방법 설정 변경”으로 표시하던 오류를 구분합니다. 같은 이메일의 정확한 Default 연결은 명시 확인 뒤 SQL102의 암호화 journal/readback으로 로그인 연결만 이전하며 원래 계정·home·password·grant/resource와 다른 연결은 보존합니다. Native mapping은 immutable subject를 유지하고 tenant SQL provider의 이메일 trust를 확대하지 않습니다. 운영 schema·이미지·계정에 아직 적용하지 않은 source 변경입니다.
- 설치된 Keystone이 `federated:[]` PATCH를 연결 삭제로 처리하지 않는 의미 차이를 반영합니다. 마지막 native 연결을 제거해야 하는 Default 이전은 journal/native 쓰기 전에 차단하고 operator unlink를 요구합니다. 보상에서도 native 연결을 남긴 채 stable metadata만 지우는 부분 적용을 방지하며, 합성 native update를 실제 falsy-array 동작과 일치시킨 회귀를 추가합니다. 운영 연결은 변경하지 않았습니다.

## [1.30.24] - 2026-10-23

### Fixed
- Notion worker의 공유 Trove backup scheduler가 Keystone factory를 import할 때 `ModuleNotFoundError: fastapi`를 반복하던 worker image 의존성 누락을 수정합니다. API와 같은 FastAPI0.136.3을 worker group에 직접 선언하며 Uvicorn이나 API listener를 추가하지 않습니다. 실제19:03UTC 이후 worker별68회 traceback이 Docker stderr에서 확인되어 running 상태만으로 성공 처리하지 않고 수정합니다.

## [1.30.23] - 2026-10-23

### Fixed
- 실제 Keystone이 생략하는 legacy admin-project marker를 필수로 요구해 관리자 개요·도메인 집계·알림을503으로 차단하던 회귀를 수정합니다. Native SDK 기본 의미와 project scope/admin role을 유지하고 explicit false/null/non-boolean 및 권한 회수는 계속 거부합니다. 사람의 Personal 역할·executor 계정·scope를 바꾸지 않습니다.
- 운영 SMTP 실제 TLS/auth는 정상인데 공개 가입 opt-in이 닫혀 있었고 DMSLab provider registry가 이관되지 않았던 운영 연결 공백을 분리해 복구합니다. 사용자가 변경한 외부 DNS 경로에서 기존 SSRF/TLS를 유지하며 실제 DMSLab authorize200·production callback/PKCE를 확인했습니다. 다른 provider/default-domain 설정이나 사설 주소 우회는 추가하지 않습니다.

### Added
- 관리자 가입 정책에 독립된 회원가입 링크 표시 설정을 추가합니다. 이메일 검증/직접 가입·OIDC enrollment를 유지하면서 로그인 화면 링크만 숨길 수 있으며 아홉 언어와 public options를 동기화합니다. SQL101은 기존 정책 값·quota·revision을 보존하는 additive boolean column입니다.
- Domain manager가 저장한 신규 참여 opt-in/이메일 host 제한을 OIDC 조직 auto-join의 추가 경계로 적용합니다. 기존 멤버 로그인, 운영자 provider trust ceiling, Accounts/Personal topology 및 전역 표시 정책 소유권을 유지합니다.

## [1.30.22] - 2026-10-23

### Fixed
- Cloud Shell native precheck의 Python 인자 배열을 `docker_container_exec.argv`로 전달합니다. 이 모듈의 `command`는 문자열만 받으므로1.30.21의 호출이 readiness를 통과하지 못했습니다. 실제 Ansible 모듈→기존 toolbox→전용 프로젝트 native Zun 조회와 assertion2개가 changed0/failed0으로 통과했습니다. 공유 toolbox image·서비스 API·schema 변경은 없습니다.
- 배포서버172.30.0.50에서 호스트 제한 없는 표준 Kolla `reconfigure`를 전체 Afterglow 대상에 실행해 controller3대의 API/frontend/worker9개를 같은1.30.22 revision/digest로 반영했습니다. 기존 서명키·DB/Redis/Keystone 연결·형제 서비스와 Lumen legacy provider key5건을 보존했습니다. Cloud Shell은 승인한 기존 전용 자원과 역할1건을 사용하며 실제 사용자 로그인·live terminal·provider inference는 별도 미검증입니다.

## [1.30.21] - 2026-10-23

### Fixed
- Cloud Shell Kolla precheck가 stock toolbox에 없는 `appcontainer` CLI 때문에 실패하던 문제를 수정합니다. 기존 toolbox SDK와 Keystone session으로 전용 project scope·native Zun1.36 list를 확인하며 stock image나 패키지를 임의 변경하지 않습니다. Native 거부·scope 치환·응답 오류는 계속 배포를 차단합니다.
- 기존 Cloud Shell 전용 프로젝트·network/router/default 보안 그룹을 재사용하고 검증된 공개 multiarchitecture image를 digest로 선택하는 운영 준비를 추적합니다. 이전1.30.20 tag/image는 보존하며 actual rollout 성공은 별도 운영 receipt로 기록합니다.

## [1.30.20] - 2026-10-22

### Changed
- 사용자·관리자 작업공간 분리, Personal 표시 이름과 개인 기본 로그인, 검증된 이메일 가입·운영자 OIDC 계정 연결 및 도메인별 리소스·Flavor 화면의 완료 source를 함께 발행합니다. 상세 구현·로컬 검증·운영 선행 조건은 아래 작업별 기록을 유지합니다.
- 기존 Kolla Lumen0.6.9 연결을 유지하는 공급자 단위 인증 UI와 로컬 source 고정·서비스 전용 암호화 키 전달을 포함합니다. Native 계정 런타임 승격·027 재적용은 포함하지 않습니다.
- 이번 항목은 release 대상 source를 설명하며, CI·artifact 발행 및 실제 운영 rollout 성공은 release checklist의 관측 결과로 별도 기록합니다.
- Linux CI worker에서 실행 중 timezone 변경이 반영된다고 가정하던 Hub 날짜 표시 회귀를 실제 worker timezone 기준으로 교정했습니다. UTC·Asia/Seoul 프로세스 모두 검증하며 제품의 날짜 처리 동작은 변경하지 않습니다.

### Lumen 공유 DB 하위호환 단계와 로컬 배포 (2026-10-22)
- 로컬 `docker compose up --build`가 개발 checkout의 Lumen migration `027_provider_account_credentials`를 운영 Kolla와 공유하는 `lumen_kolla`에 적용했습니다. 운영 Kolla Lumen `0.6.9`(`6ca10eed`)는 provider 행의 credential 컬럼을 읽으므로 027이 그 컬럼을 비운 뒤에는 기존 연결을 읽지 못했고 auth-attempt 기본키 변경은 옛 writer와 호환되지 않았습니다. 같은 시각 `lumen-api`는 PID 1에서 private child의 인증 readiness를 통과하지 못해 반복 재시작했습니다. 운영 Kolla Lumen에는 2026-10-14 이후 chat run이 없어 사용자 요청 실패는 관찰되지 않았습니다.
- 승인된 호환 단계로 Kolla Lumen 6개와 로컬 2개 writer만 정지하고 drain 이후 backup을 일치하는 MariaDB에 복원해 검증한 뒤, 가드된 3개 statement만 적용했습니다. provider 행의 기존 API key ciphertext 5건을 새 credential 표의 정확한 값에서 복원하고 auth-attempt 기본키를 `provider_id`로 되돌려 `credential_id`를 nullable로 두었습니다. 새 account/credential 표·migration ledger 28행·다른 모든 표는 보존했고 Kolla 6개는 동일 컨테이너 ID/image로 재시작해 `healthy`입니다. 이는 일시적 compatibility이며 account 승격은 별도의 정지·재조정 전환입니다.
- 로컬 Compose는 `LUMEN_BUILD_CONTEXT`로 정확한 Kolla 호환 source를 canonical Dockerfile로 빌드하고 기존 Lumen 암호화 키를 Lumen 세 서비스에만 전달합니다(`.local-services/lumen.env`, 0600). 다른 서비스의 키는 바꾸지 않으며 migration job은 다시 실행하지 않았습니다. 관리자 UI는 provider DTO의 `selection_policy`가 있을 때만 account 관리를 표시하고 옛 DTO에는 기존 provider 단위 API key·구독 인증을 사용합니다.
- 실제 로컬 Lumen·Afterglow backend/frontend는 healthy이고 기존 provider API key 5건이 로컬과 운영 컨테이너에서 모두 복호화됩니다. 실제 provider 호출·OAuth·로그인한 관리자 화면은 시험하지 않았습니다.

### Lumen endpoint account/credential 관리자 UI (unpublished local source)
- 기존 provider 관리자 화면에 endpoint-owned account/credential CRUD, explicit/priority/weighted policy, model-ID/operation eligibility(null 무제한/[] 모두 거부), priority/weight·quota group·expiry/cooldown, encrypted API/env source, credential별 subscription token/device auth/disconnect와 local usage panel을 연결합니다. 아홉 locale에서 같은 UI를 사용하고 submit/close/auth/project/provider lifecycle에 transient secret·device polling을 지우며 stale 응답 게시를 차단합니다.
- 인증 BFF가 account/credential/usage/auth를 Lumen native admin API로 전달하고 provider subtree 성공·처리된 오류를 no-store로 보호하며 private URL/예외 본문을 로그에 남기지 않습니다. 선택·generation/current-authority·same-grant refresh·가격·durable unknown hold·단일 customer debit는 Lumen이 소유합니다. Lumen의 private converter-only Bifrost cutover는 stock gateway retry/rotation이나 Afterglow inference engine이 아닙니다.
- Local BFF56pass, account component11pass, Svelte0errors/16unrelatedwarnings와 i18n0errors/37unrelatedwarnings까지 관측했습니다. 전체 Go/source/container/system/browser acceptance는 진행 중이며 live provider/OAuth·subscription pooling permission·cloud/production 수용이나 배포는 주장하지 않습니다. Lumen matching binary와 drain·backup·migration027 coordinated cutover가 선행하며 상세 receipt/pending gates는 `docs/testing.md`에 보존합니다.

### 사용자 작업공간·관리자 화면 분리와 개인 프로젝트 표시 이름 (local source)
- 관리자도 사용자 콘솔에서는 실제 소속·권한 domain/project만 조회·선택하며 계정 home 정보와 관리자 전용 project-management/공유 자원 action을 노출하지 않습니다. 관리자 상단·모바일 drawer의 global workspace chooser는 제거하고 각 관리 화면의 독립 필터는 유지합니다.
- Personal owner가 일반 native member 권한으로도 프로젝트 표시 이름을 저장할 수 있습니다. Native `afterglow_display_name`만 exact owner·membership·graph lease·readback 아래 바꾸며 generated native name/UUID/marker·grant/quota/resource는 보존합니다. 사용자 설정·header/chooser·fresh login label, 아홉 언어와 session/readiness/ABA 경계를 함께 갱신합니다. 운영 IAM/설정/DB·이미지는 이 source 작업에서 바꾸지 않습니다.

### 로그인 enrollment 스키마 운영 복구 (2026-10-22)
- Password 검증 뒤 Personal 준비의 SQL1054를 유발한 공유 DB enrollment 누락10컬럼(093/098/099)과096 nullable-domain 선행 조건을 승인된 maintenance window에서 복구했습니다. 보호된 backup·동일 MariaDB 격리 restore·기존102tables/4697rows 보존 검증 후 누락7statement만 적용했습니다.
- Local API와 운영3controller의 API/Notion worker만 drain·동일 container/image/env/key/config로 재기동했습니다. 실제29column ORM query·운영VIP readback·복원본 canonical bootstrap과 native identity/grant 보존을 확인했으며, 신규 image 배포·사용자 비밀번호 재전송·계정/권한/리소스 이전은 하지 않았습니다.

### 검증된 이메일 가입·OIDC 계정 자동 연결 (local source, not deployed)
- 로그인 폼의 내부 Accounts 안내를 아홉 언어에서 제거합니다. 가입은 전달된 one-use 이메일 검증 링크 후에만 생성하며 기존 이름/이메일·case/IDNA/cross-alias·동시 가입과 미확정 생성의 식별자 중복을 차단합니다. 사용 중인 이름은 새 비밀번호 입력과 다른 이름으로 재시도할 수 있고 기존 계정 비밀번호를 덮어쓰지 않습니다.
- 허용된 OIDC의 signed issuer/sub·boolean verified email이 유일한 enabled Accounts 계정과 맞으면 추가 로컬 비밀번호 없이 기존 native 계정에 연결합니다. UUID/home/password·다른 federation tuple·권한/자원은 보존하고 native canonical 발급을 검증합니다. 다른 UUID의 기존 stable/native 연결이나 Accounts 중복은 자동 이전/병합하지 않습니다.
- 자동 연결은 운영자 registry의 OIDC에 한정합니다. 조직 관리자가 만든 SQL provider는 기존 조직 멤버의 이메일을 주장해도 first-link에 canonical account proof가 필요하며, provider 노출·조직 관리권을 전역 계정 소유권으로 승격하지 않습니다.
- 이 경계는 배포용 backend의 기본 동작이며 local-only flag가 아닙니다. SMTP·기존 migration·정책과 native stable-sub mapping 선행 조건은 유지하고 운영 배포나 기존 native 계정 이관은 수행하지 않습니다.

### 도메인 리소스·Native Flavor·개인 기본 작업공간 (local source, not deployed)
- 관리자 개요를 native domain별 실제 VM/vCPU/RAM/GPU·볼륨/GiB 집계와 도메인 drill-down으로 전환합니다. 전체 인스턴스·볼륨은 complete inventory에 필터·UUID 정렬·marker를 적용하고 URL의 domain/project 관측 조건을 header workspace와 독립적으로 유지합니다. 볼륨은 도메인별 연결/available·전체/검색 합계와 type·용량 필터를 추가하고 하이퍼바이저 VM은 domain/project/flavor 이름·UUID를 표시합니다.
- Public/Private·CPU/GPU Flavor에 동일 compute/GPU 잔여 quota·예약량과 생성용 fresh same-host capacity를 적용합니다. 생성 화면에는 사용 가능한 선택지만 남기고 private만 native target-project access를 추가 검사합니다. Quota가 access를 합성하던 mode/reconcile은 퇴역하고 기존 grant는 보존합니다. 도메인 선택은 명시 project 후보 필터이며 domain grant가 아닙니다.
- 관리자 포함 interactive human은 verified personal primary에 기본 연결합니다. 계정 설정의 명시 opt-in만 마지막 authorized workspace를 새로 검증해 복원하며 철회/삭제와 directory 장애를 구분합니다. 기존 identity/home/password/grant·unknown journal과 초대/MCP continuation은 보존합니다.
- 개인 프로젝트 source default를2 vCPU·4096MiB RAM·1024GiB Cinder로 제공합니다. 기존 저장 policy/동결 intent는 덮어쓰지 않고 제공값 draft→정책 저장→기존 프로젝트별 usage+reservation preview/확인/apply를 추가합니다. 새1TiB 볼륨을 자동 생성하지 않으며 운영 quota·schema·container는 이 변경에서 적용하지 않았습니다.
- Personal/member 관리자의 `/admin/*` token을 일괄 system scope으로 바꾸던 검증 공백을 정정합니다. Nova2025.2 project-only 정책에 맞게 fresh caller system-admin guard 뒤 기존 configured 고정 admin-project executor를 명시 사용하며 consumer/credential/telemetry는 caller scope을 유지합니다. 실제 upstream oslo.policy scope enforcement가 system token을 거부하는 재현과 로그인→Nova inventory/hypervisor·private Flavor ACL 수용을 검증하고 기존 사람의 grant·workspace는 변경하지 않습니다.
- Manila REST URL에 logical Personal project를 덧붙이던 경계를 수정합니다. 실제 인증 executor project 또는 SDK native scope로 URL을 만들고 quota target은 별도로 유지하며, 실제 SDK catalog→HTTP 및 관리자 route에서 project가 중복되지 않음을 검증합니다.

### 로그인 Enter·자동완성 (local source, not deployed)
- Input event 없이 채워진 아이디/비밀번호를 reactive state 공란으로 판단해 Enter 제출을 막던 경계를 수정합니다. Native submit에서 실제 입력값을 읽고 일반 로그인 버튼을 공란 state만으로 비활성화하지 않습니다. Pending 중복 요청·IME 조합·명시 개인 프로젝트 복구의 새 비밀번호 요구는 유지합니다.

### 프로젝트 없는 관리자 로그인 (local source, not deployed)
- Accounts 시스템 관리자의 프로젝트 미선택·서버 목록에 있는 작업 도메인 응답을 frontend가 잘못 거부하고 즉시 로그아웃하던 문제를 수정합니다. 일반 사용자의 personal landing 및 foreign/invisible/project-scoped 응답 거부는 유지합니다. 운영 IAM·DB·실행 이미지는 변경하지 않았습니다.

### 첫 로그인 개인 프로젝트·프로필 사진 (local source, not deployed)
- 관리자 생성은 Accounts identity만 활성화하고 개인 프로젝트는 첫 성공한 로그인에서 준비합니다. 같은 durable intent/name·동결 quota로 안전한 단계를 재개하며 비밀번호를 새로 증명하는 복구 경로를 제공합니다. 불명 create/grant/quota/activation은 자동 재전송하지 않고 기존 system-admin settlement 뒤에만 재시작합니다. 기존 계정/home/비밀번호/리소스를 초기화하지 않습니다.
- Personal의 native `member`만 유지하고 primary/추가 프로젝트의 다른 역할 추가·필수 member 회수를 막습니다. 네 native 서비스가 fresh personal-owner provenance를 자기 oslo.policy에서 평가해 프로젝트 작업을 허용하며 operator deny·원본 scope·key/reduced/provider ceiling·시스템 권한은 유지합니다. Hub의 소유 프로젝트 package metadata 삭제와 global CAS/GC/build는 구분합니다.
- 사용자 페이지에 이메일 기반 Gravatar 기본값·생성형 아바타·정지 이미지 업로드를 추가하고 우측 상단 ID 표시를 같은 프로필 사진으로 바꿉니다. Native image-key-only bounded writer·정규화 raster·metadata/용량 제한과 session/ABA fence를 적용하며 아홉 locale과 CSP를 동기화합니다.
- Accounts 로그인401은 native password-exchange 단계의 거절입니다. Read-only 운영 계정/비밀번호 존재·만료/잠금 metadata 및 실제 SDK Accounts UUID 요청을 확인했으나 당시 비밀번호의 유효성은 확인할 수 없어 임의 비밀번호 변경·외부 home fallback을 하지 않았습니다. 로컬 검증과 운영 미수용 범위는 `docs/testing.md`에 기록합니다.

### 운영자 생성 Accounts·Personal 사용 및 Accounts 로그인 (local source, not deployed)
- 기본 identity/project domain은 CLI로 준비한 native `Accounts`/`Personal`을 정확한 이름으로 조회해 사용하며 shared domain을 자동 생성하지 않습니다. 관리 속성이 없는 운영자 domain도 허용하되 disabled·모호함·명시적 kind 충돌은 차단합니다. 환경별 UUID를 코드에 고정하지 않습니다.
- 비밀번호 로그인은 Accounts 안에서만 계정을 선택하고 해당 UUID로 native 인증합니다. 다른 home의 기존 계정은 자동 이동하거나 fallback하지 않습니다. 웹 조직의 opaque native 이름·중복 가능한 표시 이름·UUID 격리는 유지합니다.

### 신규 계정 accounts 전용·personal member 권한 (local source, not deployed)
- 공개 가입·관리자 생성·OIDC/GitHub·새 초대 계정은 `accounts`에 identity만 생성하고 `personal`에 정규화 이름+하이픈+임의 소문자8자+숫자8자리 프로젝트를 만듭니다. 새 개인 프로젝트의 직접 native role은 `member` 하나이며 owner/reader·Default·domain manager는 자동 부여하지 않습니다.
- 관리자 생성의 선택 도메인은 관측 context일 뿐 조직 가입 대상이 아닙니다. 안내·결과에서 선택 도메인 Default 읽기 참여를 제거하고 아홉 locale에 실제 생성 계약을 표시합니다. 명시 초대와 신뢰된 OIDC의 조직 Default reader는 별도 admission으로 유지합니다.
- Primary 조회·workspace·scope·quota 활성화·불명 write recovery를 member provenance에 맞추고 필수 primary member 회수를 차단합니다. 기존 identity/password/federation tuple·owner 기반 personal grant와 singular account journal은 자동 이관하지 않습니다. 운영 Keystone/DB/배포는 변경하지 않았으며 검증 증거는 `docs/testing.md`에 기록합니다.

### 태블릿·모바일 테이블의 간결한 카드 전환 (local source, not deployed)
- 사용자·관리자 데이터 테이블과 모달/상세·wizard·chart 원본 표를 공용 `ResponsiveTable`로 viewport1024px 미만에서 compact 카드로 전환한다. Desktop은 기존 table을 유지하며 narrow sidebar/modal 자체의 폭으로 전환하지 않는다.
- `CompactResourceCard`는 이름·상태·주요2–3정보를 우선하고 UUID·시각·추가 사양은 native 상세 disclosure/기존 상세 화면에 보존한다. 전체 선택·행 선택·작업·정렬·필터·페이지·inline 편집을 유지하며 카드 중복 mount나 breakpoint 전환 요청은 추가하지 않는다. 새 disclosure label은9locale에 제공하며 source 검증과 배포 여부는 `docs/testing.md`에 구분한다.

### 서비스별 OpenStack policy.yaml 인가 (local source, not deployed)
- Lumen·Drover·Waygate·Palimpsest의 실제 `oslo.policy.Enforcer` 등록 action과 운영자 `policy.yaml`/`policy.d`가 서비스 권한을 평가한다. 기존 grade·세부 role 이름과 ID는 유지하며 서비스 grade를 token·위임 자격 증명의 세부 role 목록으로 합성하지 않는다. 표준 sample generator와 서비스 TOML/environment·API/worker read-only policy directory 경로를 제공한다.
- Afterglow는 원래 native credential을 전달하고 native capability를 UI·MCP·inventory에 사용한다. 정책 조회 장애와 정상 빈 권한을 구분하며 서비스 policy 변경을 role-only inventory cache가 가리지 않는다. Project/user ownership·원본 scope·key ceiling·machine/system-only·provider 실행 경계는 YAML 허용과 별개로 유지한다.
- 관리자 preset의 명시적 미리보기·적용은 이전 preset이 만든 정확한 서비스 inference edge만 제거한다. 기존 role ID·직접 grant·프로젝트/custom edge·로그인을 보존하며 로그인/조회/startup에서 운영 IAM을 자동 변경하지 않는다. Native 정책 지원을 먼저 배포하는 cutover 순서와 기존 운영자 파일·비밀 권한 보존을 문서화한다.
- Drover는 provider 위임에 필요한 최소 native role을 서비스 role과 분리한다. 실제 template의 Ubuntu/FCOS user-data 크기 증거와 운영 Nova/guest 수용은 구분하며, 이번 source 변경만으로 사용자 보고 VM 크기 오류의 운영 해결을 주장하지 않는다. 검증 결과와 한계는 `docs/testing.md`를 따른다.

### 인스턴스 리사이즈 창 가로 넘침 수정 (local source, not deployed)
- 공용 사용자·관리자 리사이즈 패널의 중복 좌우 margin을 제거하고 viewport 안의28rem 제한으로 맞춘다. 긴 플레이버 선택지와 오류 문구가 창 폭을 늘리지 않으며 기존 SHUTOFF UI·quota·확인/되돌리기 동작은 유지한다.
- Nova2.47+ 내장 플레이버의 이름을 SDK 가상ID로 오인해 현재 플레이버 확인409가 발생하던 경로를 수정한다. 인스턴스에 보존된 CPU/RAM/disk/extra_specs로 resize 증분을 계산하며 삭제·비공개·이름 변경·catalog 사양 변경에도 기존 할당을 보존한다. 동일 플레이버·디스크 축소·quota 검증과 관리자 native 동작은 유지한다.

### 인스턴스 이름·관리자 도메인 필터·빠른 리소스 선택 (local source, not deployed)
- 관리자·사용자 공용 상세에서 인스턴스 표시 이름을 변경한다. 전원 상태와 무관하며 native name-only update 뒤 실제 ID/이름/소유 프로젝트를 확인하고 목록·상세 cache를 무효화한다. 사용자 경로의 실제 project ownership/write와 관리자 경로의 fresh admin을 분리하며 guest hostname은 바꾸지 않는다. 기존 SHUTOFF 전용 리사이즈는 변경하지 않는다.
- 관리자 인스턴스·볼륨·네트워크/서브넷·DB·컨테이너·파일/오브젝트 스토리지·이미지·LB·secret quota·이벤트/통계 등에 독립적인 도메인·프로젝트 AND 조건을 적용한다. Fresh native project UUID로 pagination/aggregate 전에 제한하고 active workspace는 유지한다. Quota·flavor 접근·공지 recipients·port/volume 대상 picker도 일관되게 제한하며 기존 필수 identity-domain 경계를 보존한다.
- 프로젝트 귀속 없는 cluster history와 topology traffic은 scoped UI에서 불가 안내로 구분한다. Lumen 통계는 별도 dev native source에서 SQL domain union을 적용해 distinct 사용자/대화 수와 paging을 보존한다. Canonical Lumen release checkout은 변경하지 않는다.
- Workspace chooser와 관리자 project metadata의 성공 읽기를30초 메모리 cache/single-flight로 재사용한다. Explicit refresh·생성 후 갱신은 우회하며 logout/login·scope·authority ABA는 무효화한다. Display cache로 native 권한을 대체하거나 불명확한 mutation을 재전송하지 않는다. 검증 범위와 운영 미반영 경계는 `docs/testing.md`를 따른다.

### Account·personal·organization 분리 (local source, not deployed)
- 신규 이메일·초대·system-admin·외부 공급자 human을 공유 accounts identity domain에 만들고 공유 personal의 username+암호학적 임의 문자·숫자 프로젝트를 제공합니다. 기존 계정 ID/home·비밀번호·federation·조직 grant·리소스는 이동하거나 복제하지 않습니다. 기존 일반 human은 검증된 로그인에서 personal primary만 지연 준비하며 service/bootstrap은 자동 provisioning하지 않습니다.
- Personal은 본인 직접 member·전체 native provenance·동결 project quota readback 뒤 활성화합니다. Domain manager/Default/상속 projection/aggregate budget 없이 본인 프로젝트만 열거하고 primary rename/disable/delete·foreign membership을 차단합니다. 새 프로젝트 이름은 서버가 native64자 이내로 생성합니다. 기존 owner/reader 기반 personal grant는 보존합니다.
- 새 로그인은 원래 identity home과 별개로 personal primary에 진입하고 기존 shared chooser로 접근 가능한 조직을 명시 선택합니다. 가입의 personal_domain_name 입력과 manager 직접 계정 생성 UI/API를 제거하고 아홉 locale의 실제 개인 프로젝트 결과·자동 이름 안내를 동기화합니다.
- 조직 생성 정책을 공개 signup과 분리하고 trusted OIDC issuer+stable organization ID binding·명시 manager-subject bootstrap·additive reader admission을 추가합니다. Provider origin만으로 조직에 참여시키지 않으며 generic role/group/membership 우회를 닫고 callback/refresh/scope에서 현재 binding·조직 membership을 재검사합니다.
- Migration099/100과 shared/personal/org durable intent를 추가합니다. Unknown native 결과는 재전송하지 않고 exact system-admin settlement와 owned-empty 개인 project의 제한적 복구만 허용합니다. 구형 enrollment writer drain·선행 schema·기존 설정/key/native 정책 보존이 cutover 전제조건이며 운영 migration·배포·실제 mailbox/IdP/Keystone 수용을 수행하지 않았습니다.
- Native SDK domain object의 external-account ID readback을 바로잡고, 본인 비밀번호 재인증은 identity-only account에서 unscoped 증명을 사용하도록 전환했습니다. 계정 소속·개인 프로젝트를 유지하면서 이전 비밀번호 거부와 새 비밀번호 재로그인을 검증합니다. 시작 가이드의 실제 personal-first 절차도 아홉 언어에 반영했습니다.

### 상단 바 반응형 겹침 수정 (local source)
- 검색창의 absolute 중앙 배치를 제거하고 좌측 컨텍스트·우측 컨트롤 사이의 남는 공간에서 최대24rem까지 유동 배치한다. Cloud Shell·모드·언어 버튼 너비가 검색창에 반영된다.
- 모바일 프로젝트 선택은 전역 메뉴에서 제공하고640px 미만에서는 Docs도 메뉴로 이동한다. 상단 간격을 줄여320px에서도 유틸리티 버튼이 화면 밖으로 밀리지 않는다.
- 실제 Chromium의15개 너비와9언어×2테마×7너비126조건에서 상단 컨트롤 겹침·화면 이탈0을 확인했다. 운영 서비스 배포는 하지 않았다.

### 언어 변경 버튼 지구본 통일 (local source)
- 공통 LocaleSelect의 compact·labelled 형식에 같은 지구본 아이콘을 표시한다. 로그인·SSO·회원가입·계정 찾기·문서·랜딩·사용자/관리자 콘솔 전체에 적용하며 언어 전환·키보드·접근성 이름은 유지한다.
- 실제 Chromium에서7개 화면의3개 viewport·2개 theme42조건과320px의9개 언어 표시, 앱·문서 언어 전환을 확인했다. 사용자 실행 서비스·인증·운영 배포는 변경하지 않았다.

### 실제 로컬 dev 언어 지원 동기화 (2026-10-19, local only)
- 원격 dev의 아홉 언어 병합과 별개로 남아 있던 실제 로컬 dev·불변 frontend image 차이를 해소한다. `aac6b9c5`의 미커밋 공개 작업을 보존한 격리 snapshot과 `3c9af255` 사이124개 충돌을 의미 단위로 통합하며 사용자 작업은 새 commit/push에 포함하지 않는다.
- 새 다섯 언어에 빠진 기존 WIP namespace·문구와 엄격한 문서 dictionary를 동기화한다. 문서의 missing translation500과 incidental chart CSS selector 회귀, config-owned Kolla proxy trust 통합 오류를 실제 검증에서 찾아 수정했다. Native-speaker reviewed 상태로 승격하지 않는다.
- arm64·amd64 frontend build와 두 architecture의 아홉 언어 docs200·SSR/cookie, 실제 compiled docs→login 언어 유지와 짧은 화면의 아홉 항목/스크롤을 검증했다. 정본 로컬 frontend만 교체하며 backend·datastore·private 설정은 보존한다. 최종 gate·실제3080 화면·복구 증거와 운영 미검증 경계는 `docs/testing.md`에 기록한다.

### 전체 공개 source dev 통합 (local source, not deployed)
- 오래된 공유 dev의 누적 source를 최신 `origin/dev`와 격리 병합하고, upstream 아홉 언어·socket-peer/MMDB/origin·flow/fabric·route 중복 제거·frozen npm runtime 설치와 local 개인 가입/승인/quota·home-first/SSO·IAM·native telemetry·backup/snapshot·effective 배포 설정을 함께 보존한다.
- Domain-bound credential과 working/home identity 검증, scoped native role-ID와 현재 할당 교집합, stale-token closed-subset 위임, durable rollback·lease/journal·non-replay 및 frontend owner/ABA fence를 유지한다. Retired Afterglow Cloud Shell package/build는 복구하지 않으며 image 기본값은 독립 `openstack-client:slim`, 빈 pull policy·registry를 유지한다.
- 새 local UI 문구를 추가 다섯 언어에도 machine-draft로 연결하며 원어민 검수 상태를 올리지 않는다. 기존 release/운영 기록은 원래 시점의 근거이고 이번 병합의 수용 증거는 `docs/testing.md`에 별도로 기록한다. 버전 bump·tag·main merge·서비스 배포·운영 migration은 하지 않는다.
- 통합 결함인 K8s traffic TOML table 중복과 Kolla launcher proxy trust 누락을 수정했다. 다른 working domain의 프로젝트 권한 상실 뒤 반복 projectless refresh/조회는 native subject·home을 먼저 검증하며 frontend의 명시적 project 제거도 반영한다. 실제 membership/native proof 회수·scoped mismatch·old-owner/ABA 차단은 유지한다.
- 아홉 언어의 시작 문서를 domain-free login·별도 SSO·home-first 선택 흐름에 맞추고 Nova guide 누락 번역을 보완했다. 전체 `test:gate`, Svelte/i18n 검사와 정본9image build·비특권 실행 및 격리 HTTP/compiled 로그인 화면 검증을 통과했다. 원어민 승인·실제 사용자 GitLab/Keystone 로그인·운영 migration/배포의 새 수용 증거는 아니다.

### 남은 실제 local dev source 통합 (2026-10-19, not deployed)
- 게시된 `c893591d`와 실제 공유 checkout의 누적 변경을 파일별로 대조하고 원래 public tree·index를 외부 복구 snapshot에 보존했다. 단순히 오래된 전체 tree를 덮어쓰지 않고 현재 번역 초안·local-sync 기록과 더 강한 게시본의 home-first/projectless·owner/ABA·socket-peer 보안 경계를 함께 유지한다.
- Frontend ingest URL·socket-peer attestation은 protected effective TOML의 명시적 빈 값/false까지 보존하고 backend Settings에서는 정확한 frontend 전용 두 key만 분리한다. Helm public fabric 설정은 지원 key allowlist로 제한하고 stable ifindex·nonzero unicast MAC 없는 flow handoff는 거부하되 다른 host 관측은 보존한다.
- 인스턴스 metric의 clock-only override를 제거해 같은 시각·다른 날짜의 표와 tooltip을 구분한다. LLDP 물리 케이블 증거는 `physical===true`인 NIC에서만 인정하고 raw neighbor·실패한 directed TCP probe는 별도 관측으로 보존한다. 아홉 언어의 문구·회귀도 통합하며 새 번역은 원어민 검수 전 초안이다.
- 최종 source의 전체 `test:gate`, Svelte/i18n, 정본9image build·비특권 실행과 격리 HTTP/compiled metric·아홉 언어 docs/login을 검증했다. 근거·경고·미검증 경계는 `docs/testing.md`를 따른다. 이번 작업은 source commit/push이며 사용자 실행 서비스·native IAM·private 설정·SQL·release/tag/main은 변경하지 않는다.

### 조직 SSO 로그인 진입 분리 (local source)
- 메인 로그인은 사용자 이름/이메일·비밀번호와 단일 `SSO로 로그인` 버튼만 표시한다. 조직별 GitLab/OIDC 공급자 목록은 명시적으로 연 SSO 선택 화면에서 제공하며 같은 이름은 등록 도메인으로 구분한다.
- SSO loading·빈 목록·조회 오류와 비밀번호 복귀를 분리하고 방법 전환 시 비밀번호를 지운다. 키보드 focus·최소44px action·네 언어·반응형 화면을 기존 primitive로 유지한다.
- 인증 요청 중 방법 변경과 중복 요청을 막고 기존 mounted catalog·owner/ABA·exact origin·home-first workspace 선택 경계는 보존한다. Backend API·권한·schema·가입/quota 정책은 변경하지 않았고 사용자 서비스 배포도 하지 않았다. 검증 증거와 기존 정적 검사 한계는 `docs/testing.md`에 기록한다.

### 도메인 입력 없는 로그인·원 도메인 우선 진입 (local source)
- 비밀번호 로그인은 사용자 이름 또는 고유 이메일과 비밀번호만 받는다. 전역 native 계정의 원래 home을 서버가 결정하며 중복 계정은 비밀번호 인증 전에409로 거부하고 도메인별 비밀번호 재시도를 하지 않는다.
- 공개 공급자 목록은 서버에 등록된 정확한 origin 도메인의 안전한 표시 metadata만 제공한다. 새 password·외부 공급자 로그인은 기존 계정의 home에서 시작하고 조직 origin·정책·원래 계정 ID와 세션 수명은 별도로 보존한다.
- 모든 새 로그인 뒤 공유 리소스 선택 화면을 연다. 도메인을 둘러보는 것만으로 세션을 바꾸지 않으며 원 도메인에서 계속하거나 접근 가능한 조직·프로젝트를 명시적으로 선택한 뒤 기존 초대·MCP 진행을 이어간다. 일반 세션 복원에는 이 단계를 다시 강제하지 않는다.
- 구형 domain/project 입력을 보내는 login client와 새 API는 혼용하지 않는다. 새 계정의 필수 개인 도메인·승인·기본 quota 정책은 유지하고 기존 Default 계정을 자동 이전·삭제하거나 실행 중 사용자 서비스를 교체하지 않았다. 격리 검증과 미수용 경계는 `docs/testing.md`에 기록한다.

### 개인 도메인 가입·관리자 승인·미래 quota 정책 (local source)
- 새 이메일·OIDC/GitHub human 계정을 공통 enrollment journal로 개인 신원 도메인과 Default 프로젝트에 생성한다. 기존 계정 ID/home·비밀번호·조직 권한은 이동하지 않으며 조직 참여는 별도 초대·검증된 provider admission을 따른다.
- 시스템 관리자 → 설정에 공개 이메일 가입, 자동/관리자 승인, 향후 개인 도메인 quota 편집과 승인·거절 대기열을 추가했다. 정책은 revision CAS로 SQL에 저장하며 기존 도메인 quota에 소급하지 않는다.
- 승인 전 native 생성은 없고 password/OAuth code/session을 승인 대기열에 저장하지 않는다. 사용자와 개인 Default를 비활성으로 준비해 동결된 quota의 native 적용·readback 뒤 활성화하며 불명확한 결과는 recovery로 차단한다.
- 승인 이메일은 새 검증 링크 또는 invitation-only 환경의 기존 초대 재조회 안내를 사용하고, provider는 승인 뒤 새 로그인을 시작한다. Callback의 복원 세션은 root-owned readiness를 기다리되 한 번만 code를 교환한다.
- Migration098을 새 writer보다 먼저 적용하고 구형 가입 writer를 drain해야 한다. 실제 HTTP·MariaDB·최종 compiled 화면과 두 architecture 이미지의 격리 검증·전체 gate 실패 경계는 `docs/testing.md`에 기록한다. 기존 서비스 교체·운영 IAM/SMTP/IdP 수용·commit/push/deploy는 수행하지 않았다.

### 관리자 권한 확인 중복·화면 재생성 제거 (local source)
- Root와 관리자 layout에서 중복되던 `/auth/me`를 root 한 곳으로 통합했다. 전체 페이지 새로고침은 저장된 관리자 flag만 믿지 않고 서버 확인 한 번 뒤에 화면을 연다.
- 서버가 검증한 정상 token 갱신에서는 이미 열린 관리자 화면·입력을 유지하고 background 재검증을 계속한다. 목록 새로고침·내부 탐색은 별도 관리자 확인을 추가하지 않는다.
- Scope 전환·관리자 권한 철회·401·검증 장애의 차단과 서버 관리자 API의 live native 검증·기존 세션 수명은 유지한다. 실행 중인 사용자 서비스·운영 배포에는 반영하지 않았으며 검증 증거와 경계는 `docs/testing.md`에 기록한다.

### GitLab shared mapped 재발 방지와 callback 대기
- Native 배포 입력과 관리 reconciler를 `gitlab/mapped → afterglow_gitlab_stable_sub`의 정확한 user-only `OIDC-sub` 규칙으로 통일했다. 도메인 접두사·email·group을 다시 쓰던 진입점은 fail-closed로 퇴역시키고 legacy `openid`와 기존 권한은 보존했다. Horizon의 Default/dmslab 선택도 같은 builtin `mapped` 경로를 사용한다.
- 별도 승인된 재생성 `jung-geun` ID만 fresh subject·zero-grant/인증 객체 검증과 graph lease 아래 삭제했다. Canonical `pieroot`의 필드·인증 객체·역할·그룹과 cloud resource 변경 금지를 유지했다.
- Provider callback에만120초 client 대기를 사용하고 OAuth code 재전송은 금지한다. Backend source는 한 요청의 native 연결을 공유하되 정책 I/O 뒤·세션 publication 전에 권위 관측을 버린다. 사용자가 로컬 반영을 이번 장애 범위로 제한하여 frontend만 교체했고 기존 role/session 변경과 backend image는 반영하지 않았다. 실제 native·Horizon·35초 격리 callback 및 남은 real-user 수용 경계는 `docs/testing.md`에 기록한다.

### 본인 프로젝트 역할 변경 시 로그인 유지
- 프로젝트 role 추가·교체·회수와 그룹·상속·역할 추론 변경의 completion에서 로그인 family 일괄 삭제를 제거했다. 현재 권위·기존 검증 cache와 native 읽기 projection은 계속 무효화하며 새 요청에 변경된 권한을 즉시 적용한다.
- Password/provider 로그인·access·refresh·scope 전환에서 unscoped native 로그인 증명과 요청용 project token을 분리했다. 프로젝트 접근을 잃으면 일반 작업은403으로 거부하되 유효한 로그인·도메인 정책 아래 projectless 갱신과 다른 프로젝트 선택을 허용한다. 현재 system authority가 남은 논리 관리자 workspace도 원래 connection project 상실로 로그인을 끊지 않는다.
- 명시적 로그아웃·보안 회수·계정/정책 차단·실제 native 로그인 무효·원래 절대 수명은 완화하지 않는다. Keystone 자체가 사용자 전체 token을 회수한 경우는 재로그인 경계이며 운영 배포 없이 격리 HTTP와 회귀 테스트로 확인한 범위를 `docs/testing.md`에 기록한다.

### 기존 계정 연결 완료와 재로그인 분리
- Password·현재 세션 proof를 사용하는 두 provider 연결 API는 native attachment의 저장·readback을 확인한 연결 결과만 반환한다. 연결 요청에서 native federation·프로젝트 scope·새 JWT/세션 발급을 이어서 실행하지 않는다.
- 연결 완료 화면에 선택한 도메인과 명시적 재로그인 버튼을 표시한다. 기존 세션과 초대·MCP 진행 의도는 보존하고, 새 authorize/callback에서만 canonical identity·provider 정책을 다시 검증해 로그인한다. 도메인·공급자 이름을 하드코딩하지 않으며 네 언어에 적용했다.
- Native 저장 확인 실패는 성공 안내로 바꾸지 않는다. 실제 API·compiled 브라우저의 연결→별도 로그인 및 실패 경계, 반응형·테마, 양 아키텍처 이미지 검증 증거와 전체 gate 한계는 `docs/testing.md`에 기록한다.

### GitLab 콜백 native 매핑 정합성 복구 (실제 native·로컬 설정)
- Canonical 보호 코드와 legacy mutable-username/group mapper의 불일치로 발생한 callback503을 진단하고, 기존 Afterglow용 `gitlab/mapped`를 user-only stable-sub mapping으로 이관했다. 기존 shared `openid`는 보존하며 exact mapped route에 검증된 issuer/audience AND 조건을 적용했다. 설치되지 않은 custom auth namespace는 activation 전 load 검사에서 거부하여 원복했고 runtime shim을 추가하지 않았다.
- 사용자 명시 승인대로 `jung-geun` duplicate만 폐기하고 확인된 dmslab Default owner/reader를 `pieroot`로 journaled 이전했다. Canonical ID·home·비밀번호·기본 프로젝트·리소스는 보존한다. 두 작업 domain의 공급자 연결과 dmslab Gmail/건국대 verified host admission은 보호된 TOML로 선택하며 source 분기를 추가하지 않는다.
- 실제 세-controller Apache graceful reload·local backend 설정 restart, native invalid/forged proof401과 live GitLab의 기존 계정 연결 화면까지 확인했다. 기존 계정 본인 확인 뒤의 positive native token·최종 로그인은 별도 수용 단계이며 상세 증거·이전 전체 gate 한계는 `docs/testing.md`에 기록한다.

### Docker 빌드 캐시·소스 레이어 최적화 (local build/runtime)
- Backend의 ffmpeg/QEMU/Ceph 설치와 native VM의 MariaDB/Redis·amd64 kernel/initramfs 설치를 앱 소스와 독립된 runtime base로 분리했다. 앱 변경마다 실행되던 운영 이미지의 재귀 chown은 `COPY --chown`으로 대체하고 개발 venv 동기화·소유권 설정도 앱 복사 앞으로 옮겼다.
- Backend/worker의 외부 의존성과 로컬 crypto 소스 설치를 분리하고 uv BuildKit cache를 사용한다. Frontend의 npm 운영 의존성을 compiled build/scripts 복사 전에 설치하여 소스 변경만으로 의존성을 재설치하지 않는다.
- `.dockerignore`에서 local datastore·agent/browser 상태·graphify 산출물·frontend 로그를 제외한다. 기존 target·지원 architecture·런타임 명령·버전·인증/DB 계약은 유지하며 실측과 검증 한계는 `docs/testing.md`에 기록한다.

### 초대 기반 조직 참여·단일 이메일 계정·계정 복구 (local source)
- 기존 도메인의 public self-registration을 닫고 초대 또는 설정의 선택된 공급자+검증된 exact 이메일 host 예외로 참여를 제한한다. DMSLab GitLab의 gmail.com/konkuk.ac.kr 정책은 TOML과 K8s/Helm 생성 경로에서 설정하며 source에 도메인/issuer 예외를 고정하지 않는다. Autojoin은 준비된 Default의 reader만 부여한다.
- 공개 가입을 이메일 인증 → 원래 사용자 이름/비밀번호·필수 개인 도메인 설정 → 개인 Default의 manager/단일 owner/reader 준비로 분리했다. 기존 이메일은 새 계정을 생성하지 않고 원래 home 계정의 인증을 거친 초대·외부 공급자 연결을 사용한다. 모든 first-party 이메일 writer가 complete native inventory와 exact user metadata로 전역 소유권을 검사하고 모호한 기존 중복을 자동 병합하지 않는다.
- Native federation은 immutable issuer/subject와 browser-bound 단일 사용 link proof를 연결하며 전체 native tuple·원래 비밀번호·사용자 ID·home·기본 프로젝트를 보존한다. User-only stable-sub native mapping만 허용하고 mapper의 group/project/role 우회 부여를 거부한다. Home/working/provider origin은 별도로 검증한다.
- 이메일 기반 사용자 이름 찾기·1시간 일회용 비밀번호 재설정·검증된 프로필 이메일 변경을 추가했다. 비밀 proof는 digest로만 저장하고 dispatch 이후 replay·미확정 native 변경 재실행을 금지한다. Captured Afterglow 세션과 native 토큰을 회수하며 native의 exact invalid-token404만 이미 무효화된 것으로 취급한다. 복구와 link 증명·attachment를 같은 graph lease로 직렬화하고 취소된 application session을 재사용하지 않는다.
- `/signup`·`/recover`와 연결/검증 화면, 한국어·영어·일본어·중국어 UI를 동기화했다. Browser smoke에서 발견한 root client guard의 공개 경로 누락을 수정했다. Schema096/097, old-writer drain·native mapping 분리·검토된 기존 중복 전환이 배포 선행 조건이다. 실제 검증과 미수용 운영 경계는 `docs/testing.md`와 active OpenSpec에 기록한다.
- 프로젝트별 대시보드 child principal에 native 검증된 계정 home을 보존해 관리자 패키지 재검증 실패를 수정했다. 실제 cross-home HTTP에서 member 목록·nonmember/회수 거부를 확인했으며 broad admin inventory나 인증 우회는 추가하지 않았다.

### 로그인 기본 프로젝트 우선순위 복구 (local source/runtime)
- 프로필에서 지정한 기본 프로젝트를 무시하고 도메인의 `Default`로 진입하던 회귀를 수정했다. 비밀번호·설정 기반 공급자 로그인은 명시 선택 → 현재 도메인의 활성·접근 가능한 사용자 기본 프로젝트 → 도메인 `Default` → 다른 접근 가능한 프로젝트 순서를 따른다.
- 타 도메인·비활성·삭제·권한 회수된 기본 프로젝트는 자동 진입에서 제외하지만 저장된 선호는 보존한다. Default 준비·owner/reader/manager 정책과 최종 native scope/JWT/session 검증은 유지한다.

### 도메인 로그인 자동 진입·Default 소유권 (local source/runtime)
- 검증된 비밀번호·설정 기반 공급자 로그인에서 선택 도메인의 Default를 준비하고 실제 native 프로젝트 세션으로 바로 진입한다. 다른 접근 도메인이 있어도 선택 화면을 강제하지 않으며 Default 힌트만으로 활성 scope를 만들지 않는다.
- Default가 없을 때 첫 authorized 사용자가 새 프로젝트의 단일 project_owner와 직접 project_reader를 받는다. 이후 참여자는 reader baseline을 받고, 기존 Default·소유권·grant는 채택하거나 변경하지 않는다. 새 도메인과 enrollment 개인 도메인의 실제 creator만 manager도 받는다.
- Initial owner는 기존 durable ownership/enrollment journal과 disabled staging·단일 소유권·quota readback을 재사용한다. 결과가 불명확하면 native create/grant를 재전송하거나 이름으로 정리하지 않으며 실패를 projectless 로그인 성공으로 숨기지 않는다. 새 schema·공급자별 분기·자동 role seeding은 없다.
- 실제 role editor에서 ownership-transfer flag를 일반 admin 역할 위임에 잘못 적용하던 UI를 수정했다. 서버-filtered 할당 가능 목록과 실제 is_owner를 사용하고 owner 자체는 전용 이전 경계를 유지한다. 한국어·영어·일본어·중국어 시작 가이드와 API/operator 계약을 함께 갱신했다.
- 격리 HTTP의 첫 로그인·동시 로그인·도메인 생성/전환·owner 위임과 reader/foreign 거부, 양 architecture API/worker/frontend build·실행 및 로컬 정본 Compose API/UI 갱신을 확인했다. 실제 사용자 GitLab 인증·운영 rollout과 전체 gate 수용 여부는 `docs/testing.md`의 정확한 증거·검증 한계를 따른다.

### System 관리자의 프로젝트 서비스 작업 (local source)
- Lumen·Drover·Waygate·Palimpsest 관리 작업에 기존 project service capability 또는 현재 human `system:all` admin을 사용한다. 대상 프로젝트의 멤버십·세부 leaf가 없어도 원본 caller scope를 유지하고, 선택 도메인과 활성 target을 별도로 검증한다. Project/domain의 `admin` 이름이나 오래된 JWT flag로 승격하지 않는다.
- Projectless/system 원본 세션의 BFF·refresh 경계와 Drover 리소스별 상세·kubeconfig target을 수정했다. 서버-derived permissions와 token/user/project/권한 회수 뒤 응답·파일 공개 fence를 유지하며 미확정 credential-cleanup intent의 nullable remote ID를 모델에 반영한다.
- Native requester·executor·현재 role-ID graph와 reduced credential/key scope 검증은 각 서비스가 독립적으로 수행한다. Drover·Waygate의 provider 변경에는 명시적 non-admin executor와 새 native schema가 필요하며 자동 role grant·운영자 fallback은 없다. Palimpsest admin-issued key와 Lumen durable authority의 별도 제한·운영 drain 조건, 실제 검증 범위와 미검증 항목은 `docs/deployment.md`·`docs/testing.md`에 기록한다. 운영 IAM·DB·배포는 변경하지 않았다.

### Flavor 우선 VM 생성·GPU 이미지 안내·부팅 볼륨 자동 보호 (local source)
- 사용자·관리자 VM 생성을 플레이버 → 이미지/기존 부팅 볼륨 → 설정 → 검토 순서로 통일했다. 명시적 GPU 제조사·드라이버 metadata와 현재 이미지 검증 상태를 바탕으로 후보를 안내하며 CPU VM의 GPU 이미지 선택에는 불필요한 디스크·유지보수 부담을 경고한다. 수동 선택 UUID는 유지하고 GPU/호스트·드라이버 버전 호환성을 보장하지 않는다.
- 신규 부팅 볼륨 용량 옆에 기본 off인 자동 스냅샷·자동 백업과 실행 중 볼륨의 crash-consistent 보호 동의를 추가했다. 두 정책은 독립적으로 등록하며 재사용 볼륨의 기존 정책은 바꾸지 않는다. 실제 생성 볼륨의 정책 저장이 끝나기 전에 생성 성공을 발행하지 않고 관측 가능한 실패는 요청 소유 정책·신규 자원을 보상 정리한다.
- 기존 durable calendar engine을 별도 native snapshot namespace·journal로 확장하고 같은 볼륨의 백업/스냅샷 제출을 조율한다. 수동 사본은 보존하며 불확실한 native 변경은 재전송하지 않는다. Redis 장애·process crash와 native 자원 사이의 원자적 복구 및 실제 guest 복구·운영 배포는 별도 검증 경계다.

### 도메인별 로그인 공급자 allowlist (local runtime verified; deployment qualification blocked)
- `[auth.providers.<key>]`의 독립 인스턴스를 exact Keystone domain-ID의 `allow_providers`로 선택한다. 도메인 목록은 default를 대체하고 생략하면 상속하며, 둘 다 생략하면 활성 파일·도메인 소유 SQL 공급자를 허용한다. `[]`는 외부 공급자0개이며 명시 목록 뒤에 공통·SQL 공급자를 붙이지 않는다. 같은 kind도 별도 ID와 목록 순서를 유지하며 DMSLab GitLab OIDC 예제를 제공한다.
- **Breaking 설정 이관:** `auth.default.providers`·`auth.domain.<ID>.providers`는 시작/생성 시 거부한다. 기존 additive selector를 단순 이름 변경하지 말고 필요한 전체 파일 registry key·SQL provider UUID 목록을 `allow_providers`로 이관해야 한다. 생략은 전체 허용, 빈 배열은 전체 거부이므로 의도한 도메인 격리를 명시한다. 새 DB schema/migration·자동 federation 설정은 없다.
- 공개 목록·authorize·callback·refresh·verification에 같은 allowlist·도메인·활성 상태·보안 revision을 적용하고 제외된 SQL 공급자가 password 제거를 정당화하지 못하게 한다. Password/email/signup SQL 정책·native federation 경계와 K8s/Helm의 API·worker nested Secret env 분리, 모바일44px provider action은 유지한다. OIDC pin은 cache에서 관측한 binding이며 유실 뒤 재관측 위험과 Redis 내구성 한계는 그대로다.
- 실제 로컬 HTTP·Source Chromium96조건과 양 architecture backend/worker build·module smoke를 확인했다. 추가로 정본 격리 Compose의 실제 backend·worker·MariaDB/Redis 및 installed SDK→합성 native HTTP에서 재시작 후2default mode의 목록·직접 거부를 확인했다. 필수 gate는 backend18실패로 중단돼 배포 qualification은 blocked이며 OpenSpec archive를 되돌렸다. 증거·합성/native 경계·미실행 downstream gate는 `docs/testing.md`에 기록한다. 실제 GitLab/Keystone federation·운영 rollout 수용은 아니다.
- 현재 로컬의 구형 `[gitlab_oidc]` 설정을 기존 자격증명을 보존한 두 auth registry 인스턴스로 이관했다. Default는 기존 `openid`, dmslab은 이미 준비된 `mapped` native protocol/mapping을 선택한다. 승인된 GitLab application에 로컬 `/auth/callback`만 추가하고 기존 callback·계정·권한은 보존했다. 두 도메인의 실제 버튼→GitLab 로그인 화면을 확인했으며 사용자 인증·callback·Keystone session 완료는 미검증이다.
- 연결 확장 계약과 예시를 보완했다. 도메인/issuer/native IdP·protocol은 기존 설정 레지스트리에서 선택하며 새 OIDC/GitHub 옵션에는 앱 source·image 변경이 필요 없다. 같은 issuer의 도메인별 독립 protocol, 설정만 추가한 세 번째 옵션, 기존 pending login/세션 revision 보존과 native mismatch 거부를 소비자 회귀·격리 HTTP/compiled UI로 확인했다. 지원하지 않는 새 wire protocol은 별도 verifier가 필요하며 실제 사용자 인증·기존 gate 차단을 해결한 것으로 처리하지 않는다.

### 작업 영역 조회·전환 지연과 세션 경합 (local source, verification incomplete)
- Domain/workspace·refresh·명시 scope 전환의 요청 소유 native 연결·권위 읽기를 재사용하고 publication 전에 fresh 권한을 다시 확인한다. Chooser의 같은 대상 중복 조회와 domain→workspace 순차 대기를 제거하며 다른 도메인 탐색은 활성 세션을 바꾸지 않는다.
- Scope 전환 중 보조 refresh와 첫/재시도 요청의 늦은401 처리를 대기시켜 이미 교체된 토큰·세션이 지워지는 경합을 수정했다. Non-replay 변경은 재전송하지 않고 절대 세션 만료·정책 회수·기존 토큰 재사용 거부는 유지한다.
- 고정 소스에서 정본9개 build 조건, arm64/amd64 SDK·SQL·Redis의 directory22/lifecycle38operations 및 compiled Chromium의 선택→개요·foreground/pending-scope refresh를 확인했다. 실제 공유 debug 로그의 선택 API는8.63초로 여전히 지연이 있으며 controlled 전후 측정이나 사용자 화면 timing으로 해석하지 않는다. Access15분·refresh7일과 별개의 최초 로그인1시간 절대 제한을 실측·격리 만료 시나리오로 확인했다. Native-cloud VM boot·현재 브라우저 relay·동시 WIP 통합과 전체 gate는 미수용이며 이전 실패를 보존한다. 운영 배포·세션 수명 설정 변경은 하지 않았다.

### 관리자 Aodh 경보·Gnocchi 서비스 점검 (local source)
- 관리자 모니터링에 Aodh 경보 대시보드·설정과 독립 Gnocchi 점검을 추가한다. 경보 상태·이력·페이지 조회, 생성/수정/삭제·활성화·심각도·반복·time constraints·표준 rule과 세 상태 알림 액션을 관리한다.
- HTTP(S)/trust webhook·log·Zaqar/trust Zaqar·trust Heat의 native 방법과 운영 전제를 안내한다. Afterglow가 URL을 호출하거나 메일을 대신 발송하지 않으며 capabilities·설정 저장을 설치 plugin/실제 전달 성공으로 표시하지 않는다. Trust ID는 private 응답에서도 제거하고 불확실한 변경은 재조회 전 자동 재시도하지 않는다.
- Gnocchi backlog/capabilities·archive 정책/rule·resource type·paged resource/metric과 실제 단위·grain의 bounded measures를 읽기 전용으로 제공한다. 서비스 없음·부분 실패·권한 거부·미측정과 실측0을 구분하고 caller/system-admin/no-store 경계를 유지한다. 운영 native 서비스·알림 전달·배포는 변경하거나 수용 검증하지 않았다.

### Ceilometer·Gnocchi native 모니터링 (local source)
- Caller-scoped Keystone catalog/session으로 Gnocchi를 자동 발견하고 instance CPU·guest RAM·disk/NIC rate·IOPS/packet·상주 RAM·disk allocation·swap 및 허용된 host/storage 실측을 기존 모니터링에 통합했다. Native 서비스가 없거나 일부 meter가 실패하면 기존 exporter를 지표별로 유지한다.
- Source/unit/availability·실제 관측 시각·기록 이력을 표시하며 빈 값·실측 0·partial·권한 거절을 구분한다. Historical vCPU/RAM 분모, counter reset/gap, bounded archive mean resampling과 단일 최선 tier를 사용하고 partial 통계로 축소를 권하지 않는다.
- Nova 소유권·실제 인증 프로젝트·system-admin/native policy, no-store와 private UI context fence를 적용했다. 서비스 계정 우회·raw metadata/exception 공개·전역 native cache·OpenStack 서비스 설치나 운영 배포는 추가하지 않았다. 검증 범위와 운영 미검증 사항은 `docs/testing.md`에 분리한다.

### Kolla 자동 설정·K8s/Helm 단일 생성 workflow
- Kolla globals/passwords를 매번 재생성한 native defaults로 사용하고 operator TOML에 명시한 key만 최종 override한다. False·0·빈 문자열/배열을 보존하며 API·Notion worker·bootstrap·policy seed가 같은 effective private 설정을 읽는다. Final-wins layer와 config-owned environment veto를 제거하고 upgrade도 config 재생성 뒤 초기화·seed·start하도록 통합했다.
- 기존 setup을 정본 K8s/Helm renderer와 공통 private loader로 통합했다. Caller 디렉터리의 base 초기화·hidden 편집·확인/취소·자동 생성·override 순서·키/주석 보존과 private artifact/backup을 제공한다. GitHub SHA-pinned source bundle의 curl entrypoint는 terminal reconnect와 source cleanup을 처리하며 설치나 apply를 실행하지 않는다.
- Namespace의 암묵적 DMSLab URL profile 적용과 존재하지 않는 `app.worker`를 실행하던 오래된 K8s/Helm Drover Deployment를 제거했다. Helm multiline private 값은 trailing newline까지 보존하고 credential-bearing DB/Redis URL은 private 입력으로 분류한다. Cloud Shell 기본 `slim`/빈 pull policy/빈 registry와 production digest·native 권한 검증은 유지한다.
- 원격 publication·실제 cluster/운영 수용과 격리 CLI/PTY/native/image 검증의 경계는 `docs/testing.md`와 OpenSpec evidence를 따른다.

### 독립 OpenStack client 이미지·Cloud Shell pull 설정
- 최신 GitLab `openstack-client` 이력을 보존한 GitHub 조직 저장소로 이미지·CLI·PTY bootstrap 정본을 이전한다. Debian/Alpine amd64/arm64의 실제 build·비특권 CLI·token 비노출·영구 홈 검증 후 GHCR에 게시하도록 구성하고 Afterglow의 중복 image stage/package/version-sync/발행 경로를 제거했다.
- 기본 image를 `ghcr.io/openstack-afterglow/openstack-client:slim`으로 바꾸고 호환 registry/image reference, optional pull policy와 native Zun registry UUID를 TOML/env·K8s·Helm·Kolla에서 선택한다. Registry 비밀번호/PAT는 Zun에서 관리하며 운영 manifest digest 고정과 기존 policy 권한 경계를 유지한다.
- Image가 아직 없거나 pull이 거부되면 provisioning 오류와 exact-owner container 정리를 수행하고 영구 홈은 보존한다. 다른 image나 가짜 ready로 대체하지 않는다. GitHub 게시·로컬 smoke 증거와 실제 Zun/운영 미검증 경계는 OpenSpec 검증 기록과 배포 가이드를 따른다.

### 로그인 중복 인증·조회 제거 (local source)
- Password 로그인 요청 안에서 native client·권위 읽기를 재사용하고 임시 프로젝트 교환을 제거했다. 최종 프로젝트·subject·home-domain 검증을 유지하며 요청 사이 권위 cache는 추가하지 않는다.
- Default reader와 전체 manager projection이 이미 정확하면 변경 없이 통과한다. 가입·외부 철회·누락 복구는 fresh graph lease와 기존 no-replay 경계를 유지하고 native 작업 취소 뒤 transport를 안전하게 정리한다.
- 새 로그인 응답의 일회성 메모리 proof로 즉시 반복하던 `/auth/me` 대기를 없앴다. Reload와 unverified 상태는 검증하며 stale/ABA 응답을 차단한다. 정상 refresh/rescope는 기존 작업·미전송 draft를 유지하되 현재 token의 검증 proof를 추측하지 않는다.
- 동일 합성 native 지연·실제 SQL/Redis와 compiled browser의 전후 비교, 정본 image/격리 배포 및 남은 검사 한계는 `docs/testing.md`에 기록한다. 운영 인증·데이터·배포는 변경하지 않았다.

### 도메인·프로젝트 통합 작업 영역 (local source)
- 좌상단 리소스 선택 창에서 접근 가능한 도메인을 고른 뒤 해당 도메인의 프로젝트를 선택한다. 도메인 탐색은 세션을 바꾸지 않고 실제 선택은 두 범위를 함께 전환한다. 도메인 생성 진입점을 이 창으로 옮기고 계정·home-domain UUID별 고정·순서·숨김·복구 설정을 추가했다.
- 정확한 도메인의 `project_creator` 위임과 생성자 단일 `project_owner`, 명시적 소유권 이전을 구현했다. Manager는 하위 프로젝트 전체에 접근하지만 owner를 여러 명으로 만들지 않는다. 생성자 삭제는 본인이 유일한 owner인 경우에 한하며 Default·미확인/남은 자원·미종결 작업은 삭제를 막는다.
- 신규 사용자에게 지정한 표시 이름의 개인 identity 도메인을 만들고 중복 표시 이름을 UUID와 구분한다. 가입·초대 수락은 대상 도메인의 Default reader를 즉시 부여하며 기존 사용자의 home identity를 이동하지 않는다. 같은 도메인에 참여한 외부-home 사용자도 프로젝트에 추가할 수 있지만 비밀번호·자격증명 관리는 원래 identity 경계에 남는다.
- System admin의 도메인 배분 예산, manager의 미래 프로젝트 기본값·프로젝트 quota 편집과 IAM 도메인/프로젝트/사용자별 자원·실측·귀속 관측을 추가했다. 배분 합계와 실제 사용량,0·무제한·미지원·미확인·부분 결과를 구분하고 native 결과가 불명확한 변경은 영구 journal로 재실행을 차단한다.
- 브라우저에서 발견한 미설정 quota 입력 바인딩 오류를 수정했다. 빈 정책에 첫 한도를 저장하고0·무제한·명시적 제거를 보존하며 변경 뒤 fresh readback 전 재편집을 막는다. Migration092–094와 mixed-version/cutover 제약은 `docs/deployment.md`, 실제 검증·남은 gate 한계는 `docs/testing.md`를 따른다.

### 페이지·로그인 전후 언어 설정 통일 (local, not deployed)
- 문서·메인·로그인·콘솔이 공통 `afterglow_locale` 쿠키를 사용하도록 수정했다. 언어 지정 없는 문서와404도 저장된 언어를 따르고 문서에서 선택한 언어가 로그인·콘솔·새로고침에 유지된다.
- 공유 문서의 유효한 `?lang=ko|en|ja|zh-CN`은 공통 선호를 갱신한다. 한국어도 명시적으로 선택하며 기사·query·fragment·JS 없는 링크는 유지한다. 데이터 미리 읽기는 선택을 바꾸지 않고 앱 언어 변경 시 오래된 preload를 무효화한다.
- 실제 Chromium·SSR·관련 frontend 검사와 범위 밖 type-check 한계는 `docs/testing.md`에 기록한다. 인증·API·DB·운영 배포는 변경하지 않았다.

### 로컬 로그인 지연·안전한 인증 진단
- Keystone client가 설정된 interface/region을 무시하고 public endpoint로 조회하던 경로를 수정했다. 동일 권한 확인 안에서 project/group/member/ancestor 조회를 재사용하고 home-domain membership은 관련된 enabled user/domain만 확인한다. 다음 호출의 native revoke·상속·projection 검증은 유지한다.
- 인증 route가 직접 처리한 오류도 서버 correlation·단계·함수/줄·duration과 함께 기록한다. DEBUG 시작/완료와 WARNING 실패를 구분하며 bounded structural cause/status/errno로 실제 원인을 추적한다. 비밀번호·토큰·예외 문자열·소스·locals·HTTP wire dump는 기록하지 않는다.
- Dev debug는 실제 `.local-services/afterglow.conf` mount와 환경 override를 확인하도록 안내한다. 루트 파일 변경만으로 기존 private snapshot을 덮어쓰거나 실행 중 설정을 자동 갱신하지 않는다. 검증 범위와 실측은 `docs/testing.md`에 기록한다.

### Default 프로젝트 기반 도메인 권한·키보드 로그인 (local source)
- 정확한 system:all 직접·그룹·실제 역할 추론 admin을 인식해 관리자 모드 진입을 복구했다. 도메인 입력과 사용자명/비밀번호 입력은 native Enter 제출을 지원하며 pending 중복·IME 조합 제출을 막는다.
- 새 도메인은 Default를 자동 생성하고 실제 생성자에게 manager를 부여한다. 검증된 도메인 로그인 사용자는 Default project_reader 기본 접근을 받는다. Default의 유효 manager가 모든 같은-domain 프로젝트의 공통 관리 주체이며 native reader 접근을 갖고, 일반 프로젝트의 manager/manager-implying 할당과 마지막 manager 제거·Default anchor 변경을 차단한다.
- 사용자 IAM과 왼쪽 진입점은 선택 프로젝트와 무관한 현재 Default manager 전용이다. Systemadmin-only bypass는 없고 기존 project_owner/admin/member/reader 위임 및 직접·그룹·상속·역할 추론은 유지한다.
- 불변 계정 소속과 작업 도메인을 분리해 로그인 후 도메인 선택·명시 전환·정책 허용 생성과 외부 identity 생성자를 지원한다. 세션 원래 수명·출처·provider를 보존하고 uncertain create·이전 토큰·늦은 응답 재사용을 막는다. 기존 도메인은 creator를 추정하지 않고 명시적 관리자 bootstrap을 사용한다.
- Manager 회수 또는 home-domain 비활성화가 native에 반영된 뒤 응답만 실패하더라도 파생 읽기 권한·세션을 정리하도록 수정했다. 실제 SDK/HTTP/Redis127조건과 compiled browser795assertions 및 qualification 경계는 `docs/testing.md`에 구분한다. 운영 IAM·데이터·배포는 변경하지 않았다.
- 정본9개 target/architecture image build와 격리 Compose2조건·native supervisor3조건을 검증했다. 변경된 native identity 계약의 소비자 fixture를 교정해 관련342개·contract177개가 통과했지만 전체 gate는 기존 storage11실패와 별도 format/type-check 한계 때문에 green으로 보고하지 않는다.

### Palimpsest Hub 조회·모니터링·로컬 사용 (local, not deployed)
- `/palimpsest/packages`를 Hub 이미지/레이어·네이티브 패키지·로컬 사용 가이드로 분리했다. Native 보호 identity403은 해당 탭에만 표시하고 기존 owner/namespace/key/secret 정책은 유지한다. Native 검색은 로드된 항목만 대상으로 하며 공개 key UUID를 별도로 복사할 수 있다.
- 현재 service/system 권한으로 제한한 no-store Hub `/me`를 추가했다. Exact-name/digest-prefix 검색·50+1 페이지·상세 JSON/부모 체인,64MiB stream/길이/SHA-256 검증 다운로드와 최대20개 최근 build/export 관측을 제공한다. 누락·실패·거부를0/정상으로 표시하거나 orphan layer를 VM으로 실행하지 않는다.
- 원본 SDK/clouds.yaml의 HTTPS·프로젝트/default-user 확인,0.3.5 CLI/Python3.11 설치, foreground read-only/control web 및 별도 native UUID/prompt/helper를 네 언어로 안내한다. API base는 검증된 HTTPS authority에 명시적으로 입력하고 alias-add 실패 뒤 login하지 않는다. Browser JWT/token/key는 snippet에 넣지 않는다.
- Hub의 offset 없는 UTC artifact/build/export 시각을 브라우저 로컬 시간으로 올바르게 변환한다. 기존 `Z`·명시적 offset·숫자형 관측 epoch는 보존하며 서울 브라우저의9시간 오차를 회귀·실제 compiled image에서 확인했다.
- Focused/compiled Chromium·실제 SDK/Hub 조회, 정본 다중 architecture 이미지·격리 Compose와 실계정 로그인 IAM의 잔여 차단을 `docs/testing.md`에 구분했다. 발행·운영 배포·IAM/클라우드 네트워크 변경은 이 source 변경의 승인 범위가 아니다.

### 도메인 격리·관리자 경계·사용자 IAM (local source)
- 관리자 UI/API는 현재 Keystone `system:all admin`만 허용하며 project-admin 호환 설정·자동 승격 경로를 제거했다. Domain-selected 사용자/그룹/프로젝트/자격 증명과 domain inventory·자원/요청/로그인/세션 모니터링을 추가했다. 최근 session을 온라인으로 표시하지 않고 미측정·부분·실패·실측0을 구분한다.
- 사용자 영역 IAM에서 own-domain manager/admin이 비밀번호 계정·이메일 초대·프로젝트 인원/역할·미완료 enrollment 복구를 관리한다. 기존 ID/DAG·권한 ceiling·마지막 owner/admin 보호를 유지하며 기존 계정 수락은 additive다. 불명확한 native effect는 SQL journal과 recovery 상태로 남긴다.
- 로그인은 domain을 먼저 확인하고 해당 password/OIDC/GitHub·허용 email domain·opt-in 검증 가입 정책을 사용한다. Provider secret은 encrypted/write-only이며 실제 native login에 성공한 revision만 password 제거의 근거가 된다. Domain-bound session family·refresh/rescope·MCP/native inventory와 frontend logical-session fence를 적용했다.
- Migration090/091은 policy/provider/enrollment 테이블을 추가한다. 기존 Default identity/data/grant는 자동 이동·승격하지 않는다. Global GitLab/old invitation API는 제거하되 과거 invitation records는 보존한다. 네 locale·API/배포 예시를 갱신했으며 실제 검증·gate 잔여 실패와 외부 IdP/SMTP/Keystone·운영 미검증 경계는 `docs/testing.md`에 기록한다.
- 로컬 검증은 frontend3,751·contract174·실제 datastore functional159와 HTTP/SQL/Redis 복구·4locale UI, 영향받는 canonical 이미지의 선언 architecture build/run 및 격리 Compose 배포를 통과했다. 전체 gate는 기존 storage11실패(backend6,868passed), Svelte check는 범위 밖1error가 남아 release/운영 검증 성공으로 표시하지 않는다.

### 운영 인프라 호스트 관측·접속 트래픽 수집 활성화 (2026-10-14 UTC, deployed settings)
- 기존 `v1.30.16` 이미지·datastore·key·inventory를 유지한 Afterglow-only Kolla 설정 배포로 토폴로지와 backend/frontend traffic 수집을 활성화했다. 컴퓨트12·컨트롤러3·스토리지3의 전용 비특권 observer, 10초 NIC/route/neighbor 보고와 명시 directed TCP34개를 구성했다.
- Ubuntu22.04 storage의 Python3.12 격리 runtime에서 executable stack metadata로 thread가 차단되는 문제를 실제 재현했다. 공식 CPython main을 nonexec-stack으로 빌드해 실행 파일만 교체했고 memory/namespace/seccomp/capability 제한과 시스템 Python은 보존했다.
- 운영18fresh·NIC rate·34TCP up, 실제 HTTPS 두 source의 집계 증가, 관리자 desktop/mobile 화면과401/403 인가를 확인했다. GeoIP·frontend visitor identity·LLDP/traceroute는 미설정이며 누락은 partial로 유지한다. 별도 logout의 Keystone 회수503 때문에 combined smoke 전체 성공을 주장하지 않는다. 복구 지점·exact proof·한계는 `docs/deployment.md`를 따른다.

### 추가 언어 dev 통합 (not deployed)
- `i18n` worktree에 미커밋 상태로 남아 있던 스와힐리어·노르웨이어 보크몰·말레이어·베트남어·벵골어의 UI/공개 가이드와 공용 언어 선호 변경을 dev에 통합한다. 기존 네 언어를 포함한 총 아홉 언어의 실제 compiled 화면·메뉴·SSR·언어 유지 검증은 `docs/testing.md`에 기록한다. 원어민 검수 전 초안 상태와 운영 배포 경계는 유지한다.
- 병합 후 CI에서 발견한 frontend runtime npm10 `edgesOut` 설치 실패는 기존 npm lock 복사와 `npm ci --omit=dev --ignore-scripts`로 수정한다. 의존성 graph는 유지하고 lock의 두 version metadata만1.30.19로 맞춘다. 실제 amd64/arm64 image build·runtime HTTP와 전체 gate를 검증했다.

### 벵골어 추가 (local, not deployed)
- 방글라데시용 벵골어 `bn`(বাংলা, Intl `bn-BD`)를 추가해 총 아홉 언어를 지원한다. 전체40 UI namespace·10,022문구,15개 공개 가이드·1,152번역 항목과118개 용어를 기존 번역·검색·CSV 경로에 연결한다.
- 문서·메인·로그인·콘솔의 공용 `afterglow_locale` 쿠키·SSR·원어 메뉴를 재사용한다. 추가 번역은 원어민 검수 전 초안이며 권한·API·schema·의존성·운영 배포는 바꾸지 않는다. 실제 검증과 합성 identity/API의 한계는 `docs/testing.md`에 기록한다.

### 여덟 언어 UI·공개 문서와 공용 언어 선호 (local, not deployed)
- 탄자니아용 스와힐리어 `sw`(Kiswahili), 노르웨이어 보크몰 `nb`(Norsk bokmål), 말레이시아용 말레이어 `ms`(Bahasa Melayu), 베트남어 `vi`(Tiếng Việt)를 기존 네 언어에 추가했다. 새 언어마다 전체40 UI namespace·10,022문구와15개 공개 가이드의1,152개 번역 항목을 제공하고 언어 메뉴·지역별 숫자/날짜 서식·fallback·CSV/검사를 연결했다.
- 문서·메인·로그인·콘솔이 같은1년간의 `afterglow_locale` 쿠키를 사용한다. 명시적 docs `?lang=`은 쿠키보다 우선해 공용 선호를 갱신하며, 언어 없는 경로·새로고침·로그인/로그아웃에서도 선택을 유지한다. 문서 preload는 선호를 바꾸지 않는다.
- 새 번역은 기계 작성 초안으로 원어민 검수 전이며 reviewed로 표시하지 않는다. 검증 증거·초기 stale dependency 복구·합성 identity/API와 실제 화면의 경계는 `docs/testing.md`에 기록한다. API·인증 권위·schema·의존성 manifest·운영 상태는 바꾸지 않았다.

## [1.30.19] - 2026-10-15

- **Infrastructure topology:** production observers report routes from every kernel table, so the same interface/destination/gateway/metric can repeat. Each repeat produced the same route evidence ID, and the radial workspace and host inspector failed with a Svelte duplicate keyed-list error and never rendered. Identical route evidence now collapses per host. No API, schema or collector change. The 1.30.18 production rollout and this defect are recorded in `docs/testing.md`.

## [1.30.18] - 2026-10-15

Patch release on `v1.30.17`: offline IPv4/IPv6 country lookup, cluster-internal/external/unknown request origin, the controller-centred radial network workspace, and the separately installed passive Linux flow collector. No SQL migration. Remove obsolete `geoip_csv`/client-address trust keys before starting 1.30.18, and roll out backend before frontend and collectors as described in `docs/deployment.md`. Local qualification is recorded in `docs/testing.md`; production rollout and physical-switch acceptance are recorded separately.

### 국가·요청 origin·controller 중심 radial mesh 관측
- Complete offline DB-IP IPv4/IPv6 MMDB를 provider/revision/SHA pin·read-only mount·CC BY4.0 attribution과 함께 사용한다. Runtime 외부 IP lookup은 없으며 국가 미확인 사유를 구분한다. Backend/frontend source별 internal/external/unknown 및 legacy-unclassified를 표시하고 과거 bucket을 소급 분류하지 않는다.
- Factory launcher가 outer rewrite 전에 원래 socket peer를 보존하고 안쪽 proxy middleware는 기존 `FORWARDED_ALLOW_IPS` 인증/scheme 계약을 유지한다. 독립 analytics proxy/cluster CIDR로 bounded chain과 source evidence를 검증하며 old client-address trust alias·`geoip_csv` 설정은 제거한다.
- 하나의 controller-center radial workspace에서 방향별 pps/B/s·고정 로그 척도·freshness/window와 LLDP/physical·NIC·route·TCP·trace evidence를 분리한다. Controller 중심은 배치 anchor이지 transit 추정이 아니다. 첫 표본/reset/stale/overflow/error는0이 아니며 endpoint/NIC/switch counters를 합산하거나 peer traffic을 만들어내지 않는다.
- 승인된 별도 BPF socket-filter collector는 등록 주소/검토 NIC의 헤더와 skb 길이만 계수하고 CAP_BPF+CAP_NET_RAW 및 protected read-only snapshot으로 zero-capability observer에 전달한다. NIC/TC/XDP/qdisc/route/firewall/offload 변경·payload 수집은 없다. Typed monotonic revision과 protected SNMPv3 authPriv targets로 actual switch-port/LLDP 관측을 지원하되 management 경로·read-only view·credential-file 위치가 확보되지 않아 운영 물리-switch 수용은 미검증이다.
- Direct-Nova `native-cloud-vm` 디스크에는 국가 DB 전달 경로를 추가하지 않는다. Root 전용 `/etc/afterglow` 아래 MMDB는 `appuser`가 읽지 못하므로 지정하지 않으며, 별도 검토한 read-only 경로를 제공하기 전에는 unconfigured로 표시한다.
- SQL migration은 없으며 기존 HMAC/writer/observer/auth key·Redis/HLL/history를 보존한다. `extra="forbid"` old TOML 제거, exact Kolla MMDB source/pin/mount·existing PVC, backend-first rolling 순서와 config+image rollback을 `docs/deployment.md`·`deploy/kolla/README.md`에 명시했다. 실제 native BPF/socket·Redis/MMDB, built-image adapter runtime·synthetic Chromium 및 full-gate 증거와 physical-switch/production 미검증 경계는 `docs/testing.md`의 dated 절로 분리한다. 과거 deployed1.30.x receipts는 변경하지 않는다.

## [1.30.17] - 2026-10-15

- **Light chat project context:** strengthen the neutral-gray project selector strip beneath the new-chat composer using existing semantic colors. Dark appearance, project-selection behavior and responsive dimensions remain unchanged.
- **External MCP OAuth approval:** verify authenticated project role IDs against current effective assignments. If every token role remains valid, retain the full snapshot and omit `roles`, including when the current role graph gained descendants. Only stale token roles trigger narrowing to a verified current-assignment/token intersection closed under the current graph. Issuance still uses the user's exact-project connection; trusted operator authority supplies read-only role metadata only. Preserve durable rollback and return safe upstream rejection errors.
- **Scope:** no schema/API migration, provider selection or automatic MCP delegation change. Browser, SDK/SQL, release and operational acceptance are tracked separately in `docs/testing.md` and `chat-footer-and-mcp-live-proof`.

## [1.30.16] - 2026-10-14

Patch release integrating all preserved public WIP onto the latest fetched `dev`: Bklit dashboard charts, distributed background ownership, administrator credentials/telemetry, storage and backup workflows, MCP/chat repairs, and Palimpsest Cinder/RBD block transport with isolated sibling execution credentials. It pairs with Lumen `0.6.8`, Drover `0.4.15`, Waygate `0.3.4` and Palimpsest `0.3.5`. Apply SQL **088 then 089** after a protected backup and before starting any 1.30.16 writer; replace all API/Notion worker replicas together, with no mixed old/new cohort. Local/disposable qualification is recorded in [docs/testing.md](docs/testing.md#13016-release-qualification-2026-10-14). Exact-SHA CI passed on `eaa5772a6ebcab75dc3748add134b92d9f33f4e3`; `v1.30.16` Helm Chart Release and Docker publication succeeded. Operator promotion and production rollout completed after cold restore verification and SQL 088→089: all 9 Afterglow containers use pinned digests/revision, are healthy and have 0 restarts; authenticated GET-only browser and Bklit checks passed within the [production receipt's coverage limits](docs/testing.md#production-rollout-2026-10-14). The four paired sibling releases are deployed too; their outcomes and residual risks are recorded in the same receipt.

### 대시보드 수치 시각화 Bklit UI 통합
- 사용자·관리자 dashboard의 자체 시계열·분포/누적 막대·사용량/쿼터/용량 gauge·ring·국가별 지도를 실제 Bklit UI 원본 registry component로 전환했다. SvelteKit은 유지하고 client-only React host 하나로 theme/locale·tooltip·수치 table·수명 관리를 통일했다.
- 결측값을 0으로 만들지 않고 독립 계측 시각·명시 domain·단위·무제한·초과 표시·기존 임계값/필터/갱신을 유지한다. 작은18px ring·5px stack, 정확한 누적 구간, native reduced-motion 및 지도 키보드 focus를 보완했다. 실제 Chromium에서 드러난 시간/범주 축 라벨 잘림을 수정했다.
- LayerChart 실험 경로/불필요한 직접 의존성을 제거하고 Bklit commit·MIT·원본 hash와 최소 확장 ledger, 향후 공통 component 사용 및 upstream 갱신 기준을 문서화했다. 편집 토폴로지·외부 Grafana는 유지하며 내부 수치 그래프만 전환했다. 실제 검증·잔여 gate 한계는 `docs/testing.md`에 기록한다.

### 프로젝트·도메인 간 볼륨 이전
- 볼륨 목록에 기존 볼륨이 없어도 사용할 수 있는 `볼륨 수신`과 `대기 중인 이전`을 추가했다. 전체 transfer UUID로 모든 도메인·프로젝트의 대기 전송 하나를 조회하고 볼륨 정보와 출발 도메인·프로젝트 이름/ID를 확인한 뒤 auth key로 현재 프로젝트에 수신한다. 같은 도메인과 다른 도메인이 같은 흐름을 사용한다.
- 단건 조회만 configured operator 읽기를 사용하며 전체 목록·키·metadata를 공개하지 않는다. 생성·수락·취소는 실제 사용자/선택 프로젝트 credential, native owner/state/key 검사와 POST no-retry를 사용한다. 연결 볼륨 자동 분리를 제거하고 source/destination cache와 발급 키 폐기·no-store를 적용했다.
- Native SDK loopback·compiled Chromium 결과와 synthetic/운영 미검증 경계는 `docs/testing.md`에 기록한다. 배포·운영 IAM/Cinder 변경은 하지 않았다.

### 공유 background process 역할·대상 분배
- Cinder 전용 coordinator를 `WorkDispatcher`로 일반화했다(alias 없음). API의 snapshot·block-consumer·host-health·Swift trash·MCP·Cloud Shell 정리는 설정된 역할을 살아 있는 API process에 나누고 합류·이탈 때 재분배한다. Cinder/Trove 백업·Notion 대상·library/layer/Dockerfile build·worker-runtime은 leader가 발행한 대상을 각 process가 원자적으로 claim한다. 모든 launched background task를 추적하고 shutdown에서 SDK·HTTP drain 뒤 lease·DB를 닫는다.
- 실행 lease는 90초 token을 독립 갱신하고 SDK thread 시작 시점마다 fence한다. 소유권 상실·취소는 새 mutation을 막되 이미 시작한 요청을 drain한 뒤 token을 해제한다. Leader crash 동안 정상 실행자의 배정이 후계 leader 스캔 전에 만료되던 결함(assignment TTL=membership)을 failed-before/passed-after로 재현·수정했다.
- Library·layer·Dockerfile build는 불변 SQL admission과 service-project 잠금을 사용하고 process-local queue를 제거했다. CREATE intent를 journal하며 접수/불명확 결과는 재발행하지 않고 관측한다. Ephemeral build는 `run_ephemeral_build(build_db_id)`로 실행·인계하고 `manila.submit_file_storage`는 readiness 전 raw share를 반환한다. Layer 취소와 호출자 없는 `library_builder.cancel_build`는 요청에서 provider를 변경하지 않고 `cancel_cleanup=pending`을 남기며, 배정된 owner가 늦게 접수된 CREATE까지 정리한 뒤 닫는다.
- 봉인된 Dockerfile import의 선택 consumer가 확정 실패하면 다시 읽은 SQL row로 판단한다. 정리가 끝난 terminal row만 import를 `complete`로 닫고, 정리 실패로 nonterminal인 row는 import를 실행 가능하게 남겨 다음 owner가 이어받는다(failed-before/passed-after).
- Worker runtime은 Docker Engine ID/Kubernetes Deployment UID 단위로 조정하고 scale PATCH에 UID·resourceVersion precondition을 넣는다. Notion은 출력 DB lease와 성공 section timestamp만 기록하며 Trove는 cron slot journal·FAILED/ERROR slot 종결을 사용한다.
- Manila 2.45+ `share-access-rules`의 실제 `access_list` envelope를 읽도록 수정했다(native HTTP failed-before/passed-after). 잘못된 키를 보완하던 empty-result legacy fallback을 제거했다.
- Drover·Lumen·Waygate·Palimpsest Hub는 각 저장소 change로 역할·대상·SQL claim 소유권을 구현했다. 실행한 consumer·실제 Redis/SQL/process 증거와 합성 provider·미검증 운영 경계는 `docs/testing.md`에 기록한다. 운영 배포·IAM·실제 provider mutation은 수행하지 않았다.

### 관리자 자격 증명·인프라·접속 모니터링
- Identity에 애플리케이션 자격 증명 조회/생성/삭제와 사용자 자격 증명 조회/생성/수정/삭제를 추가했다. 실제 token scope·역할 ceiling, native policy, 1회 secret·명시적 blob 공개·no-store·인증 문맥 폐기를 적용한다.
- 하이퍼바이저에 10초 backend probe와 node exporter CPU/메모리/파일시스템/RX/TX 소형 그래프를 추가했다. 별도 Linux 관측기가 NIC별 bytes/s·packets/s, route/neighbor/LLDP와 허용된 호스트 간 TCP 연결을 보고한다.
- 컴퓨트·컨트롤러·스토리지 지도에 실제 연결 근거와 허용된 목적지의 traceroute router/hop/RTT·미응답 구간을 통합했다. 광역 자동 스캔이나 역방향·실패 위치 추정은 하지 않는다.
- 국가별 요청·응답·성공·오류, 고유 방문자 추정·페이지뷰·전송량·기간별 추이와 논리 접속 흐름 세계지도를 추가했다. Backend/frontend 수집을 분리하며 offline GeoIP·독립 writer/HMAC secret·opt-in 설정을 사용한다.
- 사용자별 성공 로그인 시각·활동 분포·유효 세션을 기존 SQL/Redis에서 읽는다. 미수집 실패 로그인·미측정 리소스·stale 관측을 정상/0으로 위장하지 않는다. 실제 로컬 실행과 운영 미검증 경계는 `docs/testing.md`에 기록한다.

### 보안 그룹 규칙 저장·인라인 편집
- 규칙 `수정`은 선택한 행 바로 아래에 열리고 `저장`/`취소`만 제공한다. 수동 `기존 규칙 제거`/`새 규칙 추가` 단계를 제거했으며 새 규칙 폼이 열린 동안 상단 `+ 규칙 추가`를 숨긴다.
- 저장 전 포트·CIDR 형식/IP 버전·원격 대상을 검증하고 변경 없는 저장은 요청하지 않는다. 쿼터 여유가 있으면 새 규칙 생성 후 기존 규칙을 제거하고, 쿼터가 가득 찬 경우에만 먼저 제거한 뒤 생성 실패 시 원래 규칙 복원을 시도한다. 복원·기존 규칙 제거 실패는 별도 오류로 보고하며 생성 실패 시 초안을 보존한다.
- 실행한 page 회귀·design·i18n 검사와 현재 Vite 화면의 합성 identity/API Chromium 흐름·48 locale/theme/width 조건은 `docs/testing.md`에 기록한다. 기존 API/schema/권한은 변경하지 않았고 실제 Neutron·배포는 검증하지 않았다.

### 볼륨 자동 백업의 HA 스케줄·실행 분배
- 모든 replica의 정책 전체 스캔을 Redis server-time leader 하나로 모으고, 새/장애 작업을 살아 있는 API process에 균등 배정한다. 정상 pending/active 소유권은 유지하여 빠른 peer의 완료가 다른 worker의 제출을 가져가는 경합을 막는다.
- 독립 heartbeat·scheduling·execution loop와45초 member/leader, 기존90초 volume lease/durable slot을 유지한다. SDK 작업 중에도 새 예약을 배정하고 정상 drain/종료 및 crash·lost incarnation 후 인계한다. Unknown 결과는 기존 ID/정확한 이름으로 관측하며 재발행하지 않는다.
- Provider 접수 후 응답 유실을 installed SDK가 자동 retry하여 두 POST를 보내는 결함을 native HTTP로 재현·수정했다. 생성 POST에만 scoped transport/status retries0을 적용하며 공유 caller session·조회 retry와 API/UI/policy schema는 유지한다.
- 실제 Redis/SDK/process와 합성 provider·identity 경계, failed-before/passed-after 회귀 및 검사 결과는 `docs/testing.md`에 기록한다. 운영 배포·Redis/Cinder·IAM·실제 data copy/restore는 수행하지 않았다.

### MCP OAuth 역할 snapshot·채팅 도구 실행 복구
- 외부 OAuth의 read/manage·current/selected/all credential 준비에서 실제 scoped token 역할을 사용한다. 생성 payload의 역할 이름을 제거하여 Keystone의 role-inference 재확장 거부를 피하고 반환 project/role ID를 정확히 검증한다. Remote ID 선저장·실패 cleanup, restricted flag·expiry·owner/project·승인 ceiling을 유지한다.
- 명시적으로 승인된 Afterglow read 도구를 Lumen on-demand catalogue에 포함하고 한국어 클라우드·가상머신·스토리지 검색으로 적재·호출한다. 최초 컨텍스트의 내장3개 schema와 legacy mutation 비노출, frozen authority·disabled/foreign/stale/revoked 거부를 유지한다.
- Native worker 실행에서 발견한 queued tool-result 턴 소유권 경합을 originating turn ordinal로 수정했다. 실제 compiled UI→native API/worker→fake provider→installed SDK 조회→SSE 완료와 컨텍스트6조건을 확인했다. 정확한 suite·architecture·합성 경계는 `docs/testing.md`에 기록하며 운영 배포·IAM/cloud 쓰기·유료 호출은 수행하지 않았다.

### 볼륨 자동 백업의 예약·정책 관리
- 백업 페이지의 보이는 자동 백업 설정·정책 카드와 목록/공용 상세의 동일한 진입점으로 기존 숨겨진 즉시 토글을 교체했다. 네 언어에서 calendar 시각·시간대·일/주/월 보존·활성·별도 반복 force 동의와 편집·일시 중지·재개·정책 제거, 다음/최근/결과/백업ID/오류를 관리한다.
- 실제 startup timer를15초 due dispatcher로 연결했다. 저장 즉시 생성·0tier 생성·경과시간 기반 일정을 제거하고 충돌 단일 full, missed-run coalescing, renewable HA lease/durable slot/revision fence와 unknown 결과 보존을 구현했다. SDK 접수와 완료를 구분하고 완료본에만 정확한 소유권/원본/관리 이름/의존성·revision을 재검증하여 보존 삭제한다.
- 원본이 사라진 정책은 오류와 함께 보존·표시하고 검증된 정책만 제거한다. 공급자 권한·일시 장애를 부재로 취급하지 않으며 malformed 저장 bytes, read-only·project/ABA 경계와 shutdown connection close를 보존한다. 자동 생성/상태/삭제도 기존 백업 cache 무효화를 재사용한다.
- Actual Redis/native SDK15scenarios·실제 분 경계 두 실행·compiled Chromium56locale/theme/width조건과 storage709backend/142frontend를 확인했다. 상세 evidence/검사 한계는 `docs/testing.md`; 운영 IAM·Cinder 저장소·게스트/DB 복원·배포는 수행하지 않았다.

### Lumen 밝은 테마·새 채팅·기록 전환 수정
- 밝은 채팅 canvas와 메시지·도구·프로젝트·선택 기록의 표면/경계를 기존 semantic tokens로 구분했다. Dark palette와 전체 작업 영역은 유지한다.
- 새 채팅의 짧은 작성창은48rem으로 줄이고160자 이상 또는 명시적3줄 초안과 기존 대화만80rem 본문 폭을 사용한다. 짧게 줄이면 compact로 돌아온다.
- 상단 처음/이전/다음/최신 막대와 obsolete first callback/locale keys를 제거했다. Scroll edge에서 opaque cursor를 읽고 최대120messages·visible anchor·latest-response action을 유지한다.
- 프로젝트·기록 전환을 typed shallow history로 바꿔 같은 panel/sidebar/editor/transcript·초안·스크롤·실행 연결을 보존한다. 선택된 대화 복귀의 중복 조회를 없애고 direct URL/back-forward를 유지했다.
- Compiled Chromium64locale/theme/width조건과5draft/history상태,4회 프로젝트·기록 왕복의 재조회0·동일 DOM/초안/scroll 및 양방향120-message paging을 확인했다. 정확한 검사 결과와 private TOML로 차단된 backend/full-gate 경계는 `docs/testing.md`에 기록한다.

### Palimpsest Cinder/RBD block transport
- Add exact sealed-byte protected Glance source publication, readonly per-VM Cinder lowers and a separate writable upper with durable source/consumer identity in additive migrations088/089. Preserve explicit NFS defaults and reject unsupported providers without fallback or scope substitution.
- Commit CREATE intents before provider calls, suppress transport/status retries, retain unknown outcomes for fenced discovery, and merge concurrent rejection/deletion progress under a row lock. Keep artifact locks through cancelled destructive threads and SQL disposition.
- Route ordinary single/bulk and dedicated consume deletion through exact managed Manila denial and owned FIP deletion before removing Nova/port tracking; retain failed/pending evidence for retry and never delete unrelated/shared sources.
- Enforce real whole-device virtio/RO/sealed-prefix checks, safe zero-only dedicated upper formatting and Cinder/ext4/duplicate-FSUUID reboot identities. Package actual initramfs utilities/helpers/filesystem modules, not build-host transient configuration.
- Reject immediate block imports after admin authorization but before planning; retain sealed completed output when optional consumer launch fails/cancels and use exact persisted import IDs. Executed local verification and the unresolved original-authentication/live-cloud limits are recorded separately in `docs/testing.md`.

### Fixed
- **Integration fixture repair** — Ordinary Manila-grant deletion tests now mock `layer_consume_resources.lookup_for_server` with an `AsyncMock` returning `[]`, matching lifecycle fixtures. Authoritative production lookup, revoke-before-delete and fail-closed behavior are unchanged.
- **Database instance navigation** — Use `pushState('/dashboard/database/instances/${id}', {})` instead of the undeclared `PageState.instanceId`.
- **Vendored Bklit review repairs** — Dismiss bar tooltips on data revision and clear time-series tooltips before re-anchoring; clear saved touch positions on touch end so refresh cannot resurrect dismissed tooltips. Tooltip-free plots remain pointer-inert with vertical touch scrolling, and the zoom-disabled map preserves scrolling without a nonfunctional grab cursor. Correct LTTB first-interior/unique-endpoint buckets (720→450 rows retain the early spike and 450 unique timestamps, previously 449); instance metric details use full default timestamps. Update the vendor provenance ledger with these changes.
- **Native metadata and style** — Regenerate `services/afterglow-crypto/uv.lock` offline to match its `0.1.1` manifest; synchronize 1.30.16 across root/frontend/backend, Cloud Shell, Helm/Kolla metadata and native locks with `node scripts/sync-version.js`. Repair `backend/app/main.py` import order and format `app/api/compute/instances.py`, `app/api/identity/admin.py`, `tests/test_palimpsest_dockerfile.py` and `tests/test_resource_policies.py` without behavior changes.
- **Qualification receipts** — Final local `test:gate` exited 0: backend 6,610 passed/91 skipped, frontend 368 files/3,621 tests plus runner 9, contract 174, disposable functional 154/27 deselected and Ruff 632 files. Compiled native chart smoke and sibling totals/limitations are recorded separately in `docs/testing.md`; these are not publication or production acceptance.

## [1.30.15] - 2026-10-13

### Changed
- Drover 클러스터 생성 화면의 Stampede 스위치와 노드그룹 생성 화면의 오토스케일 스위치를 기본으로 켠다. 생략 시 Stampede를 켜는 Drover `v0.4.13`에 맞춰 클러스터 생성 요청은 사용자의 선택을 항상 `stampede_enabled` boolean으로 보내므로 끈 선택은 명시적 opt-out으로 유지된다. 기본 노출되는 안내 문구를 네 언어에서 실제 동작(노드그룹 min/max 범위, 초기 기본 워커 비축소)에 맞게 고쳤다.
- GPU Pod의 `accelerator` nodeSelector와 `nvidia.com/gpu` resources 사용법을 K3s API 문서에 추가했다. Stampede 동작·GPU label 정본은 독립 Drover가 소유한다.
- 불변 `v1.30.15` image를 발행하고 canonical multinode Kolla로 세 controller의 API/frontend/worker9개를 같은 revision·digest로 교체했다(migration 없음, 기존 비대상 container 보존). 실제 운영 생성 화면에서 두 스위치가 기본으로 켜지고 끈 선택은 `false` 본문으로 전송됨을 확인했으며, 증거는 `docs/testing.md`와 archive된 OpenSpec에 남긴다.

## [1.30.14] - 2026-10-13

### Changed
- 실제 운영 backend `v1.30.13`의 K3s GPU admission service/target-project 분리를 승인된 Afterglow 통합 결과와 정상 merge한다. Frontend/worker의 기존 `v1.30.12` 기준도 함께 보존하며 미완료 Palimpsest/block source·SQL088/089·sibling/operator dependency 변경은 포함하지 않는다.
- Windows native Nova adminPass/ConfigDrive, 이미지 서비스 설정·최소 부트 디스크, 인스턴스/Manila lifecycle·offline extension·명시적 force backup, MCP 권한/명시 동의/클라이언트 관측, 전체 채팅 작업 영역·랜딩·언어 메뉴 등 아래 구현 기록을 이 patch의 source에 통합한다.
- 불변 `v1.30.14` image를 발행하고 old API·Notion worker6개를 멈춘 cold backup/실제 격리 restore 뒤 SQL084–087만 적용했다. Canonical multinode Kolla로 세 controller의 API/frontend/worker9개를 같은 revision·digest로 재구성했으며 원래 key/config/volume과 기존 비대상 container624개를 보존했다. 최종 운영 auth/UI·관측 증거와 guest/RDP·유료 inference 미검증 경계는 `docs/testing.md`와 release OpenSpec receipt에 별도로 남긴다.

아래 `local, not deployed` 항목은 각 구현 당시 검증 범위를 보존한 기록이며 새 릴리스의 운영 검증으로 소급 해석하지 않는다.

### Afterglow 부분 변경 통합 (local, not deployed)
- Palimpsest·블록 레이어의 진행 중인 변경을 작업 트리에 남기고 Windows native password/이미지 설정, 인스턴스·스토리지 lifecycle, 명시적 강제 백업, MCP client 관측, 랜딩·언어 메뉴의 완료된 Afterglow 변경만 통합했다. 버전·release tag·main·운영 상태는 변경하지 않는다.
- 이미 삭제된 share의 잔여 VM grant 기록이 단건·bulk 삭제와 detach를 막지 않도록 exact-rule 부재를 먼저 확인한다. 남은 규칙의 share 관리 권한·identity와 불확실한 provider 실패의 fail-closed 보존은 유지한다. 수정 전3실패/수정 후 회귀와 실제 native HTTP5조건을 확인했다.
- 승인된 부분 snapshot의 전체 test:gate, 최신 production build·16조건 compiled menu smoke, native password 전달·실제 rollback7조건을 통과했다. 정확한 suite/skip·합성/운영 경계와 excluded source는 `docs/testing.md`에 분리 기록한다.

### 사용 중 볼륨의 명시적 강제 백업 (local, not deployed)
- 볼륨 목록/상세와 백업 목록의 생성창에 네 언어의 일관성 경고와 기본 미선택 강제 백업 체크박스를 추가했다. 사용 중 볼륨은 확인해야 제출할 수 있고 원본 변경/재열기에서 동의를 초기화하며 available 볼륨은 강제하지 않는다.
- 기존 수동 API에 `force=false`를 추가하고 소유 볼륨의 현재 상태가 in-use일 때 명시적 선택이 없으면 Cinder mutation 전에400으로 거부한다. 실제 SDK에는 선택값을 전달하고 기존 활동 metadata에 기록한다. 자동 백업 force 정책·DB/schema·운영 설정은 바꾸지 않았다.
- Force는 원본 분리/덮어쓰기가 아니라 연결 중 백업 허용이며 DB·애플리케이션 일관성은 보장하지 않는다. Native loopback HTTP와 실제 Chromium·회귀 검증 및 복원/운영 미검증 경계는 `docs/testing.md`에 기록한다.

### 공용 언어 메뉴 테마 통일 (local, not deployed)
- 메인·로그인·사용자/관리자 콘솔의 투명 native select/OS popup을 문서와 같은 테마형 disclosure로 교체하고 문서도 공용 LocaleSelect를 사용한다. 네 원어 항목·선택 상태·배경/글자/테두리/focus tokens를 통일하고320px header에서 메뉴가 화면 밖으로 나가지 않도록 했다.
- 기존 앱 locale 쿠키·SSR·remount/focus와 문서 URL/query/hash·no-JS 링크 동선을 유지했다. 즉시 Escape, 밖 클릭/Tab 종료와 방향키/Home/End 이동을 검증했다. API·auth·schema·운영 상태는 변경하지 않았다.
- 관련5files/35tests·Svelte0errors·production build·i18n 검사 통과. 실제 Chromium의5surfaces×4locales×2themes×7widths280조건에서 overflow0/메뉴 잘림 없음/44px 항목. 공유 source의 범위 밖 경고6개, 전체 gate 미실행과 미배포 경계는 docs/testing.md에 기록한다.

### Windows 이미지 서비스 일괄 설정 (local, not deployed)
- 사용자/관리자 이미지 상세에 실제 게스트 준비 확인·계정·Win11/QGA 선택·현재→변경 preview가 있는 Windows 메타데이터 일괄 설정을 추가했다. 기존 owner/admin properties API 한 번을 재사용하고 선택하지 않은 속성·공개 범위·소유자·해시·검증은 보존한다. 실패 초안과 scope/ABA/destroy fencing, 네 언어 및 공개 Glance 가이드를 제공한다.
- 실제 SDK/HTTP가 기존 Glance PATCH의 중복 `/v2`404/거짓 성공과 SDK-normalized ConfigDrive·SecureBoot·machine type·QGA 누락을 발견해 수정했다. 사용자/admin 저장은 warm shared/owner 목록 캐시도 무효화한다.
- VM wizard는 선택 이미지의 최소 부트 디스크를 반영하고 부족한 정수 용량을 다음/제출 및 async 재검사 뒤에 차단한다.80GB 이미지의20GB 초기 초안만 올리며500GB 같은 더 큰 초안과 기존 볼륨 재사용은 유지한다. 실제 저장/재조회·엄격한 Cinder/Nova 요청과 UI 검증 경계는 `docs/testing.md`에 기록한다. 게스트 구성·실제 RDP 로그인·운영 이미지 변경·배포는 하지 않았다.

### 연구 클라우드 키네틱 아트 (local, not deployed)
- Hero와 서버·GPU·Kubernetes·기관 구축을 불투명 판·핀·블록의 조립 조형으로 통일했다. 기존 사진 hero와 opacity-only 설명을 유한 이동·회전·정렬 choreography로 바꾸고, 도형이 정지한 뒤에만 연결선과 외부 label을 나타낸다.
- Lumen의 작성된 네 메시지 예시와 공용 ChatBubble은 유지하며 작은 응답 조형을 추가했다. 기존 브랜드·네 언어·가이드·console/mailto·정지/재생/접근성 계약을 보존한다. 공유 motion keyframe만 추가하고 새 dependency·API·운영 변경은 없다.
- 실제 최종 빌드의4locale×2theme×8width64조건·21연결 접점·숨김/화면 밖 정지·reduced/no-JS 및 전후 녹화를 확인했다. 관련37tests·Svelte0errors·i18n 검사 통과. 기존3warnings, 전체 gate 미실행, 미배포 범위는 `docs/testing.md`에 분리했다.

### 랜딩 연결선·입체 면·채팅 시연 수정 (local, not deployed)
- 서버·GPU·Kubernetes·기관 구축의 연결선을 실제 도형 접점에 맞추고, 겹친 합류선·부유한 장식선을 제거했다. 입체 면은 불투명한 기존 theme token으로 칠하고 공유면/paint 순서를 정리해 뒤쪽 edge가 비치지 않게 했다. 재생 중에도 접점이 떨어지지 않는 finite phase를 사용한다.
- 잘린 빈 Lumen 스크린샷을 공용 ChatBubble 기반의 네 언어 대화 예시로 교체했다. 질문·답변 chunk가 순차 표시되고 다시 보기는 대화 전체를 재생한다. 좁은 화면에서도 내용을 자르지 않으며 reduced motion·no-JS에서는 전체 대화를 바로 보여준다. 예시는 작성된 시연으로 표시하고 비공개 기록 조회·실제 provider 실행으로 오인시키지 않는다.
- 기존 콘솔·가이드·문의 동선과 API/인증/DB/운영 상태는 유지한다. 시각·검사 증거와 운영 미검증 경계는 `repair-landing-visual-continuity` 완료 기록과 `docs/testing.md`에 보존한다.

### 그림·모션 중심 연구 클라우드 소개 (local, not deployed)
- 장문 기능 카드·운영 체험·workflow 목록 대신 큰 연구 인프라 개념 이미지와 서버·GPU AI 학습·Lumen 채팅·Kubernetes·기관 구축의 개별 장면을 둔다. 각 기능의 설명은 한 문장으로 줄이고 기존 console/mailto·공개 가이드 목적지를 보존한다.
- 자원이 연구용 VM으로, 데이터가 GPU와 모델로, container가 cluster로, 보유 장비가 기관 cloud로 연결되는 유한 모션을 공유 토큰과 native SVG로 표현한다. 화면 진입 시 한 번 재생하고 offscreen/hidden에서는 pause, reduced motion·API 부재·no-JS에서는 완성된 static 장면을 제공하며 명시적 replay는 focus를 유지한다.
- 미지원 Palimpsest 레이어 홍보는 복원하지 않는다. Obsolete 운영 fixture·filter·plate component/test/catalog/static asset과 주입 SVG 전용 palette를 제거한다. 기존 brand·theme·공용 control·네 언어·auth 목적지는 유지하며 API/DB/운영 설정·새 animation dependency·실제 cloud mutation·배포는 없다.
- 관련 4개 파일·18개 테스트, Svelte check 0 errors/기존 warnings 3개, i18n check·scan·production build 통과. 최종 compiled UI의 네 언어·두 테마·여덟 폭 64조건과 다섯 장면 replay·focus·유한 완료·정적 fallback을 확인했다. 실제 baseline·Apple reference·screenshots·녹화·scoped architecture 증거와 운영 미검증 경계는 `docs/testing.md`와 `visual-cloud-product-story` OpenSpec 완료 기록에 보존한다.

### MCP 클라이언트 관측·연결 제거 (local, not deployed)
- 인증된 MCP initialize의 신고 이름·버전과 브라우저/에이전트/봇/SDK 추정, 근거·OS·첫/마지막 확인 시각을 grant별로 최근10개 정제 서명만 저장한다. Migration087은 nullable JSON을 추가하며 raw UA·IP·Authorization·비밀·capabilities를 저장하지 않는다. 기존 연결에는 관측 전 identity를 만들지 않는다.
- 계정 OAuth/API 키의 클라이언트 상세에 추정·위조 가능·실시간 접속 상태 아님을 안내하고 네 언어의 `연결 제거`가 해당 credential 전체와 공유 클라이언트를 차단함을 명시한다. 기존 소유권·epoch·token/family 폐기·cleanup·감사와 confirmation scope fence를 유지한다.
- 방식별 목록 조회를 독립 처리해 다른 방식의 장애가 검증된 행을 숨기지 않고 조회 실패를0개로 표시하지 않는다. 기존 로컬 실패는084 이전 DB의 project_scope 누락으로 확인됐으며 공유 DB·운영 상태는 변경하지 않았다. 격리 SDK/SQL/Redis 및 compiled UI 검증의 실제/합성 경계는 테스트 기록에 분리한다.
- Canonical arm64·amd64 backend/frontend와 실제 MCP SDK/SQL/Redis, compiled224locale/theme/method/width조건 및 두 architecture의 browser 철회→기존 bearer401·refresh invalid_grant를 검증했다. Mobile 제거/disclosure는44px target을 사용하고 action은 credential 상단에 둔다. 최종 isolated source 전체 test:gate가 통과했으며 운영 migration/배포·실제 제3자 신원/online/device inventory는 미검증이다.

### 지원 서비스 중심 연구 클라우드 랜딩 (local, not deployed)
- 연구자·교수에게 서버, GPU 기반 AI 학습, Lumen AI 채팅, Kubernetes를 네 가지 서비스로 소개하고 제목·meta·ko/en/ja/zh-CN 문구와 서비스 가이드 링크를 정리했다.
- 미지원 레이어 기록·저장·포크·재사용 story와 hero 결과 단계, library 카드·전용 illustration을 제거했다. 환경 체험은 요청→정책 확인→자원 구성의 설명용 예시로 끝나며 실제 자원을 만들지 않는다.
- 제공 클라우드 이용과 기관 보유 서버·GPU·스토리지·네트워크를 묶는 온프레미스 구축을 별도 선택·구성도로 설명하고 기존 콘솔/문의 목적지를 연결했다. 기존 테마·공용 primitive·reduced motion을 재사용하며 새로운 animation 의존성·API·DB·운영 설정·배포는 없다.
- 지정 클라우드 사이트9개를 실제 Chromium1440×900으로 조사했다. Compiled UI64 locale/theme/width조건과 keyboard·reduced motion·전후 녹화의 증거 및 preview CORS·전체 gate 미검증 경계는 `docs/testing.md`와 OpenSpec에 기록한다.

### 인스턴스 생명주기·스토리지 연결 명확화 (local, not deployed)
- 비밀번호·인접 액션을 shared Button 규격으로 통일하고 보관·삭제·리사이즈를 사용자/관리자 exact SHUTOFF에서만 묶어 표시한다. Confirmation 이후 scope/state/permission을 재검사하고 자기 resize busy/error와 동일 scope volume draft를 유지한다.
- 정지 시 compute allocation/quota 유지, offload 완료/삭제의 host compute 반환, 보존 instance/volume과 집계 방식에 따른 CPU/RAM quota를 구분한다. Actual boot metadata로 Windows SSH/keypair를 감추고 최초 초기화 약20–30분과 ACTIVE/login readiness 차이를 네 locale·공개 가이드에 안내한다.
- 파일 스토리지는 exact NFS fixed IP 또는 UUID-bound CephX 접근 권한과 실제 state/export/share network를 제공한다. 자동 guest mount/명령을 제거하고 explicit secret만 transient/no-store로 표시한다. Exact Manila404로만 revoke 완료를 인정하며 pending/error이면 tracking과 VM 삭제를 보존한다.
- Root/data 볼륨 행에서 offline/grow-only 확장을 제공한다. 실제 SDK HTTP가 Nova metadata kwargs 오류를 발견해 수정했고, same-context polling이 열린 expansion draft를 닫던 오류를 failing-before/passing-after 회귀로 수정했다. Production·guest mount/filesystem growth·Windows login/RDP는 검증 범위 밖이다.

### Project volume extension safety (local, not deployed)
- Enforce effective-project volume ownership, including system admins, and strict positive integer capacity growth within signed 32-bit bounds without changing shared models.
- Allow detached available volumes or in-use volumes only when every attachment resolves to an owned, positively powered-off SHUTOFF Nova server with an idle task and matching volume attachment. Recheck authoritative Cinder ownership/status/size/attachments immediately before extension; no cached instance projection or guest operations.
- Return the actual provider reread, including old capacity during asynchronous `extending`. Preserve provider rejection versus lookup/uncertain-result errors and the separate global admin endpoint's existing SDK response contract. Focused regressions and actual installed-SDK loopback HTTP exercise offline/strict-size/async-result boundaries; production and actual guest growth remain unverified.

### Windows 생성 비밀번호의 native Nova 전달 수정 (local, not deployed)
- 실제 CLI `--password`로 검증한 `nova-adminpass-configdrive` 이미지와 Afterglow의 이전 `cloudbase-user-data` admission 불일치를 수정했다. 사용자 sync/SSE·관리자 SSE가 입력값을 그대로 Nova `adminPass`와 강제 ConfigDrive로 전달하며 비밀번호용 PowerShell/user-data 생성을 제거했다. 로그인 계정은 authoritative image/volume metadata를 따른다.
- 비밀번호는 secret으로 취급하고 검토·브라우저 저장소·오류·진행·로그·활동/cloud-init 이력에 노출하지 않는다. 부팅 소스·actor/project/target 변경, 닫기·초기화·해제 및 제출 시 메모리 초안을 지운다. 기존 Linux SSH/GitHub와 명시적 비-Windows Nova 암호 전달은 유지한다.
- 미지원 Windows는 네 언어로 안내하고 모든 단계의 Next/직접 deploy를 차단해 SSH/keypair fallback을 막는다. 사용자 cloud-init·GitHub SSH·Manila data mount 충돌은 mutation 전에 거부하고 Windows에서는 Linux GPU 초기화를 생략하되 GPU quota/capacity admission과 Linux GPU/SSH를 유지한다. Native metadata/config drive의 평문 보호, 약20–30분 최초 초기화와 ACTIVE/RDP readiness 구분을 문서화했다. 운영3대의 미적용 상태를 읽기 전용으로 확인했으며 기존 이미지·VM·RDP 보안그룹·운영 배포는 변경하지 않았다.

### Lumen 채팅 작업 영역 폭 복원 (local, not deployed)
- 채팅·채팅 프로젝트의 외부 PageShell 제한을 제거해 기록 sidebar·toolbar·canvas가 가용 작업 영역 전체를 채운다. 대화 기록 본문과 입력창만 공통80rem 최대 폭을 사용하고 긴 기록의 스크롤바가 두 영역의 중심축을 어긋나게 하지 않는다.
- 낮은 화면에서 새 대화의 welcome·입력·프로젝트 선택이 잘리지 않도록 workspace 내부 스크롤을 유지한다. 일반 페이지·Studio·설정·API·권한·provider 호출·배포는 변경하지 않는다.

### 완료 세션 dev 통합과 MCP 경계 수정 (not deployed)
- 로컬 checkpoint와 upstream `dev`의 HTTPS proxy trust 수정을 정상 merge로 보존한다. 추가 version bump·tag·main PR/merge·운영 배포는 포함하지 않는다.
- 선택 개인 MCP grant의 기본 실행 target을 cloud catalogue에 그대로 표시한다. Lumen preview/read/mutation은 기존 공용 Redis grant budget과 concurrency admission을 적용하고 SDK worker drain 뒤에만 slot을 회수한다. 한도429와 coordination 장애503은 provider/원장 진입 전에 거부한다.
- MCP 승인·비활성화·OAuth 시작을 원래 인증 scope에 묶고 계정/프로젝트 전환·설정 종료 때 취소한다. 늦은401의 새 계정 승인 replay와 unmount 뒤 OAuth 이동을 막으며 네 언어의 기본 위임 설명을 실제 access chip과 모순되지 않게 중립화했다.
- 과거 세션별 gate 실패와 local/synthetic/native/운영 증거는 `docs/testing.md`에서 최종 통합 검증과 분리한다. 형제 Lumen·Drover source는 이 Afterglow commit에 포함하지 않는다.
- 사용자 보고의 dev 실패는 image build가 아니라 외부 DB 연결 timeout이었다. 승인된 QA bridge subnet 충돌을 기존 세 datastore container/data를 보존해 해소하고 TCP·SELECT-only 인증을 확인했다. 운영 migration/bootstrap 재실행·배포는 하지 않았으며 pending schema와 snapshot/양방향 호환성 한계는 배포·테스트 가이드에 남긴다.
- Unix installer의 PTY 테스트 드라이버가 세션 종료 뒤 EOF를 반복 drain하던 무한루프를 수정했다. EOF를 종료 경계로 처리하고 이미 종료한 keeper에는 release를 쓰지 않는다. 실제 piped installer의 invalid-arity·파일 보존·echo 복원 회귀를 유지하며 제품 installer와 timeout·suite 선택은 바꾸지 않았다.

### 계정 MCP·전체 리소스·콘솔 폭 정리 (local, not deployed)
- 계정의 OAuth/API 키를 좌우 선택으로 분리하고 선택한 방식의 설정·목록만 표시한다. 키 이름·권한 폼을 간결하게 묶고1일/1주/1달/3달/6달/1년/만료 없음/직접 선택, 각 전체 `mcp.json` 복사와10/15/20개 최근 활동 paging을 제공한다.
- 개인 키의 실제 무기한 lifetime을 migration085의 nullable expiry로 구현한다. 유한 만료는 MariaDB microsecond와 UTC timezone을 보존하고 OAuth/내부 위임·역할·owner/project·폐기 경계는 유지한다. 평문 키/실제 JSON은 발급 직후 한 번만 표시한다.
- 내 리소스를25종으로 확대해 DB·Drover·Waygate·파일/객체 스토리지·패키지·비밀 metadata를 포함한다. 전체 pagination, 현재 권한-before-cache, package namespace, 사용자 범위 keypair 중복 제거와 미확인null/부분 합계를 적용한다. Native Drover SQL outage가 Redis 빈 목록으로 숨지 않도록 형제 source도503/cooldown 복구로 수정했다.
- 일반 VM의 공개 squashfs/library consume와 비동작 HA 옵션·호출 경로를 제거한다. 일반 이미지/볼륨·SSH·GPU·data mount와 독립 관리자 Palimpsest·파일 스토리지 카탈로그는 보존한다. 모든 콘솔 외부 콘텐츠를 단일80rem centered PageShell로 통일하고 내부 모달·본문 폭은 유지한다.
- 실제 Chromium·loopback SDK/native HTTP·격리 MariaDB/Redis 검증과 전체 gate의 동시 작업 blocker는 `docs/testing.md`에 분리 기록한다. 운영 DB/IAM·실제 자원 생성·배포는 수행하지 않았다.

### Lumen MCP 명시적 승인·API 키 발급 모달 (local, not deployed)
- Afterglow MCP를 항상 표시하되 기본 비활성으로 두고 현재 프로젝트의 read/manage 동의 후에만 내부 위임을 만든다. 조회·채팅·취소는 발급하지 않으며 실제 provider 쓰기 역할, legacy consent 거부와 disable/clear/PAT 선택의 늦은 approval fence를 유지한다. 관리자 승인 remote MCP는 owner/config opt-in과 기존 별도 OAuth를 사용하며 직접 등록을 보존한다.
- 폐기 키는 기본 숨김이고 전체/활성 목록을 전환한다. 새 키 모달에서 대상 프로젝트·이름·만료·허용 전체/선택/읽기 권한·월 한도를 한 번에 지정한다. 현재 target permissions/issuance-policy와 quota를 확인하고 한 POST로 발급하며 비검증·거부·actor/project/ABA 전환에 평문 secret을 표시하지 않는다. 기존 이름/한도/폐기·연결 안내를 유지한다.
- Afterglow086은 nullable consent, native026은 owner activation이며 consent backfill은 없다. Key expiry는 native013을 재사용한다. Canonical arm64/amd64 local build, 실제 Chromium과 로컬 HTTP/SQL/Redis 검증 및 동시 작업의 gate·production snapshot/양방향 writer-schema·mixed-version 미검증은 `docs/testing.md`에 분리 기록한다. 운영 DB/IAM·paid provider·publish·deploy는 수행하지 않았다.

### 사용자 가이드 실제 화면 추가 (local docs, not deployed)
- 15개 공개 가이드의 세부 절차에 실제 인증된 콘솔의 WebP 42장을 추가했다. 공통 figure의 네 언어 alt·caption·한국어 화면/개인정보 가림 안내, 원본 새 탭 링크와 반응형·lazy 이미지 표시를 제공하며 그림 설명도 기존 검색에 포함한다.
- 공개 이미지 자체에서 계정·프로젝트·자원 ID/IP·대화 제목·키 이름을 제거했다. 접근 거부·베타 제한·빈 목록과 기존 TCP 구성은 실제 상태대로 설명한다. 자원 생성/삭제·키 발급·비밀 조회·유료 호출·운영 배포는 하지 않았다.
- 로컬 Chromium 60개 가이드/언어 경로의 168개 figure, 네 언어·두 테마·6개 폭의 48개 반응형 조건과 실제 원본 링크 클릭을 확인했다. 발견한 시각 문제와 전체 frontend check·gate의 검증 경계는 `docs/user-guide-visual-review.md`와 OpenSpec 완료 기록에 남긴다.

### 프로젝트 멤버 권한 영역별 편집 (local, not deployed)
- 모든 서비스 권한을 세로로 나열하던 창을 영역 우선 탐색으로 바꿨다. Tablet/desktop은 좌측 영역·우측 권한, mobile은 영역 선택 상자·권한 목록을 사용하며 제목·검색·취소·저장은 고정하고 본문만 스크롤한다. 유효 역할 snapshot은 개수 요약 뒤 접어 표시한다.
- 이름·ID·설명의 전체 검색, 영역별 직접 선택/상속 개수, 검색 결과 영역 fallback과 검색 해제 시 원래 영역 복원을 제공한다. 다른 영역·검색에 숨긴 direct/legacy ID, 현재 서버 transitive closure·외부 상속과 owner/admin·group/inherited-only·busy 제한을 유지한다.
- 네 locale과 기존 역할/계정 회귀를 이관했다. Current-source Chromium56조건, canonical arm64/amd64 compiled Chromium112조건과 direct-only PUT200→목록 refresh→편집 재진입, 전체 gate를 검증했다. 합성 identity/API·격리 source 및 PowerShell36개 skip·기존 DocCodeBlock warning의 경계는 `docs/testing.md`에 기록하며 운영 IAM·DB·배포는 변경하지 않았다.

### 인스턴스 비밀번호 미지원 안내 구분 (local, not deployed)
- 일반 사용자 인스턴스 상세에서는 QEMU Guest Agent·이미지 메타데이터 등 상세 사유 대신 “지원되지 않는 인스턴스입니다.”를 표시한다. 버튼 툴팁과 이미 열린 비밀번호 창에도 같은 안내를 적용하며 관리자 상세의 정확한 사유는 유지한다.
- 사용자/관리자 화면 모드로 표시만 구분한다. 원래 사전점검 응답·지원 판정·변경 권한·비활성화 조건·요청은 유지하며 조회 중/오류를 미지원으로 오인하지 않는다. 네 locale을 동기화했고 검증과 동시 작업의 전체 gate 한계는 `docs/testing.md`에 기록한다.

### MCP 개인 토큰·OAuth 폐기 목록 갱신 (local, not deployed)
- 계정 화면에서 폐기 성공 뒤에도 남던 개인 토큰·OAuth 연결을 목록 API에서 제외한다. 아직 폐기하지 않은 만료 항목은 유지하고 명시적으로 폐기하면 `revoked`로 전환한다. 기존 화면의 목록 재조회로 항목·개수·빈 상태가 갱신되며 tutorial도 같은 계약을 따른다.
- Tombstone·감사 기록·upstream cleanup 재시도와 사용자/프로젝트 격리를 보존한다. 반복 폐기, Lumen 기본 선택 해제, 접근·OAuth refresh 거부를 실제 SQL 회귀로 검증했다. 신규 schema/migration·router·응답 field·설정·의존성은 없다.
- 로컬 검증과 합성 identity/Keystone·운영 미검증 경계는 `docs/testing.md`에 기록한다. 운영 credential/DB 변경·이미지 발행·운영 배포는 수행하지 않았다.

### MCP 인스턴스·볼륨 생성과 VM 네트워크 연결 (local, not deployed)
- Canonical MCP/Lumen registry에 `afterglow_vm_create`, `afterglow_volume_create`, `afterglow_vm_network_attach`를 추가했다. 명시적 manage/write·승인 target-project restricted credential, strict 입력, non-mutating preview, 현재 권한·리소스·deadline 재검증과 기존 durable replay/unknown 원장을 사용한다. Lumen 기본 read-only 권한은 확대하지 않는다.
- VM은 기존 이름·flavor quota/host/GPU admission과 image/network/본인 keypair 검증을 재사용하고 image→volume boot로 disk=0 flavor를 지원한다. Boot volume은 기본 보존·삭제 연동은 opt-in이다. 빈 볼륨은1–16384GiB, network attach는 owned ACTIVE/SHUTOFF VM에 owned/shared network의 새 port만 연결한다. 응답은 안전한 ID/status/MAC만 반환하고 ready/data-plane 성공을 주장하지 않는다.
- 설치된 openstacksdk가 caller keypair owner를 응답 resource에 보충해 누락된 owner를 증명처럼 만드는 경계를 실제 Nova HTTP로 재현·수정했다. Exact309·MCP target428개와 실제 TCP/MCP/Lumen/SDK/MariaDB/Redis14개 scenario가 통과했다. 새 schema·설정·의존성·UI·실제 OpenStack provisioning·운영 배포는 없으며 전체 gate 결과와 합성 한계는 `docs/testing.md`에 기록한다.

### Lumen 상단 Studio·실시간 음성 바로가기 제거 (local, not deployed)
- 텍스트 채팅 상단의 이미지 Studio·오디오 Studio·실시간 음성 버튼을 markup에서 제거했다. 모델·에이전트·기록·출처·임시 채팅과 기존 Studio 사이드바/전체 메뉴/command palette 목적지·직접 route는 유지한다.
- 사용되지 않는 버튼 전용 번역 키 여섯 개를 ko/en/ja/zh-CN에서 삭제했다. 새 설정·의존성·backend·DB·인가 변경은 없다.
- 실제 current-source Chromium에서 네 locale × light/dark × 390/767/768/1023/1024/1440/1568px 56조건의 버튼 부재·상단 컨트롤 경계·수평 넘침0을 확인했다. 모델·에이전트·출처·임시 채팅, mobile 기록 Escape·Studio drawer 탐색 및 Studio/sidebar·realtime 직접 route를 확인했다. Identity/API는 합성이며 provider 실행·운영 배포는 하지 않았다. i18n check·scan 통과, Svelte check0errors/기존 DocCodeBlock 접근성 warning1; 전체 test:gate와 commit/push는 실행하지 않았다.

### 인스턴스 생성자·시스템 관리자 게스트 비밀번호 변경 (local, not deployed)
- 기존 Nova `changePassword` 경로를 검증된 시스템 관리자 또는 프로젝트 쓰기 권한이 있는 인스턴스 생성자에게 허용한다. 생성자는 수정 가능한 metadata가 아닌 Nova `user_id`와 현재 프로젝트로 검증한다. 동일 프로젝트의 타인·일반 프로젝트 admin은 거부하며 일반 사용자 상세에는 본인 생성 인스턴스만, 관리자 상세에는 검증된 시스템 관리자만 버튼을 표시한다.
- ACTIVE/QGA 사전점검과 별도 제출 busy·비밀번호 확인·8–128자 제한·창 종료 시 입력 제거를 제공한다. Nova 정책/드라이버 실패를 성공으로 처리하지 않고 비밀번호·upstream 원문을 응답/감사 기록에 남기지 않는다. 요청 접수는 게스트 적용이 아니며 콘솔·RDP·SSH와 별도 Linux SSH 정책 확인을 안내한다. 네 locale을 동기화했다.
- Windows SCSI 볼륨 부팅에서 `/dev/vda` 데이터 디스크의 잘못된 QGA/계정 정보를 사용하던 문제를 실제 SDK HTTP와 네 실패 회귀로 재현했다. Nova 루트 장치가 있으면 해당 볼륨, 숨겨진 응답이면 유일한 Cinder bootable 볼륨을 사용하고 모호하면 미지원으로 처리한다.
- 검증은 `docs/testing.md`의 별도 receipt에 기록한다. 신규 DB schema·설정·의존성·운영 VM 비밀번호 변경·이미지 발행·운영 배포는 없다.

### 관리자 네트워크·서브넷 IP 조사 (local, not deployed)
- 네트워크 목록에 외부·공유·내부 AND 필터, 이름/전체 ID/소유 프로젝트/현재 언어 유형의 정규화 검색, 초기화와 필터 결과 수를 추가했다. 프로젝트 이름과 전체 ID를 함께 표시하고 이름 조회 실패는 경고와 ID로 구분한다. 첫 inventory 장애를 0개로 표시하지 않으며 후속 장애는 기존 목록을 유지한다.
- 네트워크 상세의 각 서브넷에서 IP 조사를 독립적으로 펼칠 수 있고 독립 서브넷 상세도 같은 UI를 사용한다. 실제 IP 버전, 인스턴스·라우터·DHCP 연결과 원래 ID·프로젝트·binding host, 20행 독립 IP/포트 pagination을 제공한다. 인증/대상 전환 뒤 늦은 응답과 부분 metadata 실패를 구분한다.
- 풀 범위의 합집합·고유 할당·미할당 gateway 예약·잔여·풀 밖 할당을 정확한 10진 문자열/BigInt로 전달·표시한다. Off-subnet/link-local gateway를 허용하고 IPv6 자동 주소 방식의 잔여는 해당 없음으로 표시한다. 실제 native 관리자 문맥 또는 필수 Neutron 데이터가 없으면 실패하며 용량을 추정하거나 서비스 계정으로 승격하지 않는다.
- 로컬 canonical arm64/amd64 API·frontend와 worker crypto smoke, 실제 SDK→합성 cloud HTTP 및 Chromium 검증 범위·실패 후 환경 수정·최종 gate는 `docs/testing.md`에 기록한다. 신규 DB schema·설정·의존성·운영 IAM/리소스 변경과 운영 배포는 없다.

### 누적 dev checkpoint 검증 (local, not deployed)
- 사용자 요청 시점에 확정한147개 경로의 누적 source를 private 설정 없이 독립 snapshot에서 qualification했다. 기존1.30.11을 유지하며 서비스별 Compose DB 선택·custom 역할 경계·사용자 권한 조회·auth/MCP 변경과 OpenSpec를 함께 기록한다. 검증 중 추가된 별도의 진행 중 네트워크 작업은 보존하고 이번 checkpoint에서 제외한다. 버전 bump·push·tag·배포·운영 IAM/DB 변경은 없다.
- 제거된 private ledger-helper 구현 테스트를 삭제하고 기존 consumer generation fence 회귀를 유지했다. OAuth DB fixture를 현재 caller-token `/auth/projects`와 native credential 정리 계약에 맞췄으며, helper 호출 횟수 대신 credential 생성 중 만료를 유발하여 revocation·키/암호문 폐기와 remote cleanup을 검증한다. Included Python의 gate-rejected imports/format만 정상화했다.
- 최종 `npm run test:gate` exit0: backend4,595/frontend2,709+runner9/contract154/disposable functional73, Ruff573files. Frontend check0errors/기존 warning1, i18n check·scan 및 production build도 통과했다. PowerShell36skip과 실제 production writer/schema 양방향 호환성·운영 rollout의 미검증 경계는 `docs/testing.md`에 기록했다.

### Custom 역할 연결과 프로젝트 관리 (local, not deployed)
- `project_reader → audit`을 시스템 관리자가 연결할 때 custom 이름이 프리셋 목록 밖이라는 이유로 상위 `project_owner → audit`을 위험 승격으로 오인하던 검증을 수정했다. 프리셋 재적용은 custom 연결을 보존하고 기존 프로젝트 관리·멤버 할당도 계속 동작한다. `audit`만 예외 처리하지 않으며 현재 native DAG가 권위다.
- 알려진 core/project/service ceiling과 transitive alias 검사, canonical ID·domain·cycle·owner workflow·시스템 관리자 경계를 유지한다. 일반 reader의 전역 역할 편집과 custom 역할의 독립 프로젝트 위임은 여전히 거부하며 native policy의 의미는 운영자가 검토한다.
- 검증: 수정 전 endpoint 두 회귀에서 같은409와 후속 관리503을 재현했다. 수정 후 공유 source와 격리 clone의 역할·멤버110개, access target backend285/frontend15, 실제 Uvicorn HTTP/설치된 SDK→loopback Keystone209요청의 연결·상속·프리셋·멤버 변경·거부·제거 경로를 통과했다. Identity/auth/session은 synthetic이며 운영 역할 쓰기·배포는 하지 않았다. 상세 경계는 `docs/testing.md`에 기록했다.
- 역할 fix와 DB 선택을 합친 격리 dev snapshot의 전체 `test:gate` 및 working/staged architecture guard 통과. Backend4411/frontend2569/contract174/functional35, PowerShell36skip이며 공유 전체 WIP·운영 IAM/DB·배포 acceptance와 구분한다.

### Compose 서비스별 DB 선택 (local, not deployed)
- `.env` 또는 shell의 `AFTERGLOW_DATABASE_URL`, `DROVER_DATABASE_URL`, `LUMEN_DATABASE_URL`, `WAYGATE_DATABASE_URL`, `PALIMPSEST_DATABASE_URL`을 각 API·worker·migration/bootstrap의 내부 `DATABASE_URL`에 전달한다. Dev의 unset/empty는 기존 local fallback이고 shell이 env-file보다 우선한다. 최소/prod Afterglow는 nonempty `AFTERGLOW_DATABASE_URL`이 필수이며 generic alias는 제거했다.
- `services:config/up`은 외부 DB를 허용하고 resolved 목적지를 0600 private `compose.env`와 실제 시작에 동일하게 보존한다. Compose JSON의 dollar 재-escape를 해제하고 dotenv용으로 다시 escape하여 비밀번호를 변형하지 않으며 기존 키·cache/checkpointer·volume·port 경계는 유지한다.
- DB 영향 변경은 현재 배포·schema·manifest/ledger/checksum, 복원 snapshot의 양방향 writer/schema·mixed API/worker, 원본 키·companion state, backup/restore·rollback 제한을 평가하도록 개발 규칙과 배포 가이드를 갱신했다. 같은 URL은 공유 DB 직접 접근이지 복제/자동 동기화가 아니다. 이 변경의 새 빈 DB smoke를 운영 데이터 호환성으로 승격하지 않으며 운영 DB 쓰기·migration·배포는 수행하지 않는다.
- 검증: 14개 소비자의 두 architecture × explicit/fallback DB engine write/read 56회 및 격리 1.30.12 기반 전체 `test:gate` 통과. 공유 작업 트리 orchestration 175개 통과. 전체 공유 미완료 변경과 운영 snapshot은 미검증이며 자세한 범위·실패/수정·skip은 `docs/testing.md`에 기록했다.

### MCP 다중 프로젝트 위임 및 Lumen 기본 클라우드 도구 (local, not deployed)
- 개인 MCP 토큰과 OAuth 연결에 `read`·`manage` 권한 수준과 `current`·`selected`·`all` 프로젝트 범위를 구현했다. 마이그레이션 084는 기존 단일 프로젝트 레코드를 `project_scope='current'`로 보존하며 신규 자식 테이블 `mcp_project_credentials`를 통해 대상 프로젝트별 독립 Keystone application credential을 AEAD 암호화하여 격리 저장한다.
- 인가 권위 검증(`GET /api/v1/auth/mcp-projects`)으로 현재 멤버십 목록을 가져오며 빈 선택을 400으로 차단한다. OAuth 동의 화면(`/oauth/mcp/authorize`)은 클라이언트의 `mcp:write` 요청을 안전한 읽기 전용으로 축소(attenuation)하여 제안하고 `mcp:write`가 없으면 관리 권한을 비활성화한다. 승인된 제한은 토큰 교환 및 refresh 회전 전반에서 불변으로 유지된다.
- Lumen 채팅의 기존 Tools 메뉴에 기본 클라우드 도구(VM/네트워크/볼륨/스토리지/K3s 등 안전한 조회)를 내장 항목으로 제공한다. 모델의 `tool_call` 지원과 `lumen-tools_user` 권한으로 실행을 인가하며 사용자 명시 `lumen-default` 토큰 설정을 보존한다. 이 단계의 lazy 내부 위임 생성은 위 **Lumen MCP 명시적 승인·API 키 발급 모달** 변경으로 대체했다. 현재 조회·채팅 접수는 발급하지 않고 current-project read/manage 명시 승인만 발급한다. 아래 lazy smoke는 당시 source의 역사적 receipt다.
- 대상 실행 및 변경 원장(ledger)은 요청 리소스의 소유 프로젝트를 위임 허용 목록과 대조하여 대상 프로젝트 전용 자격 증명으로만 dispatch한다. 변경 작업은 실행 전 non-mutating preview로 영향도를 검증하고 변경 원장에 상태를 기록한다. 프론트엔드는 토큰·사용자·프로젝트·ABA 경계에서 이전 응답 게시를 차단하며 목록 새로고침 실패 시 기존 선택을 폐기하고 안전한 재선택을 강제한다. 한국어·영어·일본어·중국어 카탈로그를 동기화했다.
- 검증: 프론트엔드 계정/OAuth/채팅 114개 테스트, 백엔드 권한/런타임/OAuth/컨슈머 98개 테스트 통과. Svelte check 0 errors (기존 warning 1), i18n check 0 errors / 0 warnings (37개 네임스페이스 / 9,489개 메시지), i18n scan 0개 라인 통과. 실제 Uvicorn·Lumen 어댑터·SDK HTTP smoke에서 8개 시나리오(기본 카탈로그, lazy 내부 위임 및 실제 SDK 조회, 다중 선택 프로젝트 격리, 홈 프로젝트 제외 서브셋의 기본 실행, 명시적 관리 권한 보존, 가입 전/탈퇴 프로젝트 거부, OAuth 코드 교환 및 refresh 권한 축소 불변성, 전체 타깃 토큰 일괄 폐기) 전원 성공. 실제 Docker 빌드(canonical Dockerfile)로 arm64/amd64 백엔드·프론트엔드·워커 이미지 빌드 및 `x86_64`/`aarch64` 실행 검증. 실제 Chromium 헤드리스 브라우저에서 계정 화면의 권한/프로젝트 범위 선택, Alpha/Beta 선택 토큰 발급 및 저장된 제한 표시 확인, OAuth 동의 화면에서 권한 축소 제안, 빈 프로젝트 선택 차단 경고 및 승인 리다이렉트 흐름 확인. Architecture guard stamp 검증 완료.

### 사용자별 프로젝트 권한 조회 (local, not deployed)
- 관리자 사용자 수정 창에서 프로젝트 이름·전체 ID·유효 역할을 활성 세션과 함께 표시한다. 그룹/범위 상속과 실제 역할 ID DAG를 반영하고 도메인·시스템 범위는 프로젝트와 구분한다. 새 administrator-only `GET /api/v1/admin/users/{user_id}/permissions`는 표시 전용이며 할당·세션·인가 정책을 바꾸지 않는다.
- 권한/세션 조회의 loading·실패·재조회·성공한 빈 목록을 독립적으로 표시하며 사용자·토큰·인증 프로젝트 전환/닫기 뒤 늦은 응답을 버린다. Desktop 두 열, mobile/tablet 단일 열과 viewport-bounded 스크롤을 사용하고 긴 이름·ID·역할을 줄바꿈한다. 한국어·영어·일본어·중국어 카탈로그를 동기화했다.
- 검증: 권한/identity backend 선택 161, canonical access backend selector 276, 사용자 modal 22와 인접 역할 UI 15 통과. Backend 선택 Ruff 통과, Svelte check 0 errors/기존 DocCodeBlock warning 1, i18n check·scan 오류/누락 0, production build 통과. 실제 FastAPI·설치된 OpenStack SDK·loopback Keystone HTTP fixture에서 2페이지 범위·DAG 확장/403/404를 검증했다. 실제 Chromium에서 조회 장애→재조회·사용자 변경·빈 목록과 네 언어 × light/dark × 390/768/1440px 24조건의 수평 넘침 0·스크롤·작업 버튼 접근을 확인했다. 인증·Keystone·브라우저 API는 합성 경계이며 운영 조회/변경·배포·commit/push는 수행하지 않았다. Canonical backend runner는 기존 로컬 TOML의 line10,column9 파싱 실패로 시작하지 못하여 동일 source/selector를 `/tmp` config-discovery 문맥에서 실행했다. 로컬 설정은 변경하지 않았으며 전체 test:gate 통과로 보고하지 않는다.
- 후속 확인: compiled production preview에서도 권한과 세션 동시 표시 및 JavaScript 오류 없음 확인. HEAD+해당 source/test/locale 9파일의 격리 index에서 architecture guard staged digest/review를 통과했다(`b497410c191653a04e0e559a3494ca67d1b5005d2063ad5dba5865d8c4460b61`, 2,531 files). 실제 index·공유 architecture review block을 보존했다.
- **상속 응답 최종 수정/정정** — 최초 검증은 provenance link만 포함해 실제 effective scope의 `OS-INHERIT:inherited_to="projects"`를 누락했다. 이 marker와 대상 project가 함께 있는 정상 응답을 거부하던 길이 검사를 범위 키 1개 및 marker의 별도 검증으로 교체했다. 실제 SDK·Keystone loopback HTTP 회귀는 수정 전 503을 재현했고 수정 후 200·대상 프로젝트·암시 역할을 확인했다. 잘못된 marker/범위/unknown metadata는 계속 503으로 거부한다. 최종 권한/identity 167, access 276, scoped Ruff와 실제 Uvicorn HTTP smoke 통과. 최종 격리 architecture digest/review 통과(`943f2b28c4eb3e4cf984e02b219200f2f0a22dce9e7ba386fa2c9e76aa0f3c55`, 2,531 files). 앞의 161 및 `b497…`은 이 후속 수정 전 기록이며, 전체 gate·운영 acceptance·배포를 주장하지 않는다.

## [1.30.13] - 2026-10-12

### Fixed
- **K3s GPU admission의 인증·대상 project 분리** — 서비스 인증은 기존 DB policy `openstack.service_project`로 고정하고 요청 project를 flavor public/private access 확인과 GPU quota/usage에 명시 전달한다. 비공유 flavor는400, metadata/access/authority 조회 불가는503으로 거부하며 empty extra specs를 명시 조회한다. 서비스 password의 tenant scope·membership 추가·admin fallback은 없다.
- 기존 GPU/PCI alias·Afterglow DB default/project quota·미설정/0 거부·-1 무제한·부족409/fail-closed503과 native Drover provisioning을 유지한다. Quota·reservation·schema·capacity를 변경하지 않는다.
- **검증 경계** — Focused64·K3s16/9·instances548/209 및 최종 `test:gate`(backend4431/frontend2569/contract174/functional35, Ruff check·format), working/staged architecture check가 통과했다. Immutable tag `25f3557f`의 amd64 backend를 qualify하고 운영 controller3대에 순차 배포했으며 모든 nonbackend 컨테이너 ID·image를 보존했다. 실제 DB-policy service/target 분리·native private ACL/독립 tenant visibility·quota-1/usage0와 공개 HTTPS admission200/`gpu_required=true`, 운영 Drover client 승인 및 auth401·invalid-ID400·schema422·기존 비공유 flavor400을 확인했다. GPU VM/Pod·Stampede 성공으로 대체하지 않는다. 정확한 digest/rollout/native receipt와 남은 Cloud Shell probe 범위는 [검증 기록](docs/testing.md#tagged-artifact-backend-only-rollout-and-deployed-http)에 분리한다.

## [1.30.12] - 2026-10-11

### Fixed
- **HTTPS 요청의 HTTP 리다이렉트 방지** — Kolla Uvicorn이 controller-origin `X-Forwarded-Proto: https`를 무시해 `/api/v1/admin/version/` 등 slash 정규화307의 Location을 HTTP로 만들던 원인을 수정했다. Loopback과 실제 loadbalancer API IP만 신뢰하고 기존307·method/body/query·인증 경계를 유지한다.
- Kubernetes 두 생성기(`generate_k8s.py`, `setup.py`)와 Helm backend도 기존 `trusted_proxies`/`trustedProxies`를 Uvicorn `FORWARDED_ALLOW_IPS`에 전달한다. Ingress peer 범위는 운영자가 명시하며 기본 신뢰를 전체 네트워크로 확대하지 않는다.
- 초기 세 배포 경로의 소비자 계약12개는 수정 전 HTTPS6개 실패·HTTP/위조6개 통과했다. 최종 네 경로의 redirect16개와 인증 전환4개가 통과했다. 실제 backend arm64·amd64 이미지의 Uvicorn HTTP에서 trusted HTTPS·direct HTTP·untrusted 위조와 query 보존을 확인했다. 로컬 probe는 lifespan을 끈 transport 검증이며 운영 startup·인증 acceptance와 구분한다.
- Uvicorn이 실제 client IP를 반영한 뒤 기존 proxy IP로 발급된 session은 subnet 바인딩에 따라 재로그인이 필요할 수 있다. 새로 바인딩된 session의 정상 인증과 비신뢰 peer의 헤더 위조 거부를 검증했으며 token IP binding을 완화하지 않았다.

## [1.30.11] - 2026-10-10

### Fixed
- **공개 문서 세션 폴링 및 리다이렉트 방지** — 공개 `/docs` 경로에서 만료 세션으로 미인증 공지 폴링 요청을 보내거나 이전 요청의 늦은 401로 로그인 페이지로 리다이렉트되던 문제를 수정했다. 보호된 엔드포인트 세션 가드는 유지한다.
- **관리자 프로젝트 삭제 안전 가드** — 관리자 프로젝트 삭제 시 28개 OpenStack 리소스 유형의 실제 할당을 사전 점검하여 확인 불가는 503, 잔여 할당은 409로 안전하게 차단한다.
- **검증 기록** — clean architecture stamp (`d010dc225c1a1d3e7e515875257d1b4be893ce7ef6a1cd733f2d514bf79f8da1`), 전체 `npm run test:gate` 통과(111 오케스트레이션, 27 Kolla 계약, 19 CLI 설치 / 36 PWSH skip, 백엔드 단위 4,401, 프론트엔드 단위 2,569 + 러너 9, 소비자 계약 154, 격리 DB 기능 35, Ruff 검사/포맷팅 560개 파일). 프론트엔드 check 0 errors / 1 기존 warning, i18n check 0 errors / 0 warnings (37개 네임스페이스 / 9,440개 메시지), i18n scan 0개 라인, SvelteKit 프로덕션 빌드 성공. 실제 Chromium 스모크 통과.
### Local accumulated-source commit integration (2026-10-10, not deployed)
- 공유 checkout의 이미 조합된 i18n·motion·기능 변경과 의도적인 `ProgressBar` 제거를 보존한다. `.omp/mcp.json`의 private 임시 credential-reader 설정은 로컬에 남기고 commit에서 제외한다. 버전·운영 설정·credential·datastore는 바꾸지 않으며 push·tag·배포를 수행하지 않는다.
- 공개 `/docs`에서 공지 polling이 만료 세션을 갱신하다 `/login`으로 이동하던 오류를 실제 compiled Chromium의 synthetic session으로 재현했다. 문서의 polling을 차단하고 이전 요청의 늦은 401도 현재 문서를 redirect하지 않게 한다. 보호된 유사 접두 경로의 인증은 유지한다. `ProgressTrack`은 실제 in-flight `active` 상태를 `aria-busy`로 제공한다.
- 역할·호스트 제거 검토의 안전 경고와 남은 loading/count/status 문구를 기존 네 언어 catalog로 옮겼다. 문서 원문·번역 lookup dictionary에만 이유가 있는 예외를 적용하며 실제 UI를 allowlist에 추가하거나 scanner를 완화하지 않는다. 낡은 번역 문구/DOM 고정 테스트는 요청 대상·동시 busy·실패 단계·settlement 경계를 검증하는 형태로 정리했고, gate가 거부한 Python import/format만 정상화했다.
- 검증: 정확한 격리 source의 전체 `npm run test:gate` exit0(backend 4,280, frontend 332 files/2,521 + runner 9, contract 154, 격리 DB functional 28, Ruff 556 files), Svelte check 2,338 files/0 errors/기존 warning 1과 build, i18n check 0 errors/0 warnings·scan 0 lines를 확인했다. 실제 compiled Chromium에서 만료 세션의 공개 docs가 실제 60초 callback 실행 후에도 유지되고, 390px dark 문서의 수평 넘침이 없으며, 영어 제거 검토의 차단된 승인·입력·삭제 버튼과 비결정 creating share의 `aria-busy=true`/비측정 progress를 확인했다. 인증·provider DTO는 합성이며 실제 cloud mutation·운영/native VM acceptance를 증명하지 않는다. CLI gate의 환경별 skip 15와 기존 Svelte 접근성 경고는 남긴다.

### Development Compose database isolation (local, not deployed)
- 개발 Compose가 `.env`/shell의 `*_DATABASE_URL`로 로컬 API·worker·migration/bootstrap을 운영 DB에 연결하던 오류를 수정했다. 다섯 shared environment anchor의 DB URL을 local MariaDB literal로 복구하며 기본/운영 Compose와 원본 `.env`, 설정·키·볼륨은 바꾸지 않는다.
- 실제 Compose config 회귀는 plain `.env`/private env-file × shell override 네 조합과 14개 DB 소비자에서 수정 전 실패·수정 후 통과했다. 로컬 DB를 백업한 뒤 migration/bootstrap 네 개 exit0, 기존 migration ledger 불변 및 Drover/Lumen readiness200을 확인했다. 인증 dashboard summary/quotas는200이지만 native 서비스 권한403·Hub validator 미설정503으로 full smoke는 실패한 상태다. 과거 원격 Palimpsest bootstrap의 exit0을 운영 무변경 증거로 취급하지 않는다.

### Personal MCP connection setup and check (local, not deployed)
- 계정 **외부 AI 접근**은 현재 사용자·프로젝트의 개인 MCP 키 발급 창에서 실제 Bearer를 포함한 HTTP `mcpServers` JSON 복사와 접속 확인을 제공하고, 저장한 키를 비밀번호 입력란으로 다시 확인할 수 있다. 평문 키·설정·결과는 창 종료나 로그인·프로젝트 변경 때 화면에서 지운다. 확인 실패의 `code`(잘못된 키, 미설정, 거부, redirect, protocol, 연결 불가)와 요청 제한은 네 언어 메시지로 표시한다.
- `POST /api/v1/auth/mcp-tokens/verify`는 동일 사이트 browser 요청의 `{token}`만 받는다. 키가 현재 사용자·프로젝트 소유인지 먼저 확인한 후 운영자가 설정한 공개 MCP URL에 실제 `initialize`·전체 `tools/list`만 수행한다. 도구 실행, 임의 URL, redirect, proxy, 원문 오류 노출은 없으며 `no-store`·분당 6회·감사 기록을 적용한다.
- 명시한 `mcp.public_url`을 정확한 리소스로 사용한다. `https://mcp.cloud.dmslab.re.kr`처럼 origin만 지정하면 `/api/v1/mcp`를 붙이지 않고 root `/`와 root OAuth metadata/alias를 제공한다. 미설정 기본값은 기존 `/api/v1/mcp`다. Helm은 전용 MCP host에서 exact `/`, `/oauth`, `/.well-known`만 backend로 보내고 나머지 API는 공개하지 않으며, 공유 host root 설정은 거부한다. 실제 DNS·TLS·Kolla/HAProxy host routing은 운영자 준비 사항이다.
- 공개 `/docs/mcp`를 네 언어로 추가했다. 개인 키 수명·회수, Claude Code/Cursor/VS Code/Codex 형식, OAuth-only client, 접속 확인과 실제 조회의 차이, Lumen 내장 위임과 Lumen→외부 MCP 등록의 구분, 오류 해결을 다룬다.
- 검증: 최초 backend focused 90, frontend 4 files/40; 보완 후 backend MCP/config/ingress 46, frontend 6 files/45(전체 hard-coded guard 1개 제외) 통과. Svelte check 0 errors(기존 warning 1), i18n check 0 errors. 네 MCP 가이드의 한국어 원문·번역 lookup key는 이유를 명시한 정확한 줄 allowlist로 이 변경이 책임지며 해당 파일 finding은 0이다. 전체 scan의 나머지 3,619 finding은 미해결이다. Canonical backend/frontend arm64·amd64 초기 빌드와 보완 frontend 양 아키텍처 빌드·실행을 확인했다. 초기 격리 Compose에서 실제 HTTP·MCP SDK·MariaDB로 사용자/프로젝트 격리, 회수, root discovery, 감사·429를 확인했고 Chromium으로 계정 UI와 네 언어 문서를 확인했다. 보완 빌드 Compose를 healthy까지 기동하고 Chromium에서 네 언어의 32개 code/429 오류 표시·입력값 제거와 추가 troubleshooting을 확인했다. Identity·application credential provider 및 보완 오류 응답은 합성이며 실제 OpenStack 도구 실행·외부 AI client·운영 DNS/TLS·배포는 검증하지 않았다.

### Project deletion resource guard (local, not deployed)
- 관리자 프로젝트 목록의 기존 삭제 확인 창이 열릴 때 대상 프로젝트의 실제 OpenStack 할당을 새로 검사한다. VM·서버 그룹, 볼륨·스냅샷·백업, 네트워크·서브넷·라우터·포트·Floating IP·보안 그룹, 이미지와 catalog에 있는 Octavia·Manila·Swift/RGW·Barbican·Trove·Zun·Magnum·Heat의 28개 유형을 포함한다. 중지·오류 VM과 분리 볼륨도 차단한다. 쿼터·dashboard cache를 근거로 쓰지 않고 다른 프로젝트 소유의 공유·외부 자원은 제외하며, 대상의 자동 `default` 보안 그룹 한 개만 예외다.
- 검사 결과의 수·최대 5개 이름/ID, 확인 불가 원인과 재검사를 제공한다. 확인 불가는 0개로 표시하지 않는다. Afterglow 관리자 판정은 별도 Keystone 할당이므로 요청 토큰에 OpenStack `admin` 역할·관리자 프로젝트 문맥이 없으면 공급자를 조회하지 않고 28개 유형 모두 확인 불가로 차단하며 관리자 프로젝트 전환을 안내한다. 관리자 home scope로 확인할 수 없는 Swift/Barbican에는 대상 프로젝트 admin 역할 계정의 전환 후 재확인을 안내한다. Trove 백업·Magnum은 관리자 전체/대상 필터와 실제 owner, Heat는 기본 거부되는 `global_tenant` 대신 관리자 일반 목록의 tenant filter·project를 검사한다. Owner를 반환하지 않는 Trove 구성은 소유권 확인 불가로 차단하므로 구성 그룹이 남은 Trove 환경에서는 삭제가 막힐 수 있다.
- 기존 `DELETE /api/v1/admin/projects/{id}`는 직전 화면 결과와 관계없이 다시 검사한다. 확인 불가는 503, 잔여 할당은 409이며 Keystone 프로젝트를 삭제하지 않는다. 완전히 비어 있음을 확인한 프로젝트만 기존처럼 삭제하고 inventory/name cache를 무효화한다. 자동 자원 정리·force 우회는 없고 최종 재검사는 독립 OpenStack 서비스 전체를 원자적으로 고정하지 않는다.
- 검증: 삭제/identity 선택 189개, canonical backend unit 4,226개, 삭제 modal 묶음 47개, i18n check 0 errors, Svelte check 2,334 files/0 errors(기존 warning 1)를 통과했다. 실제 FastAPI·openstacksdk·loopback 공급자 HTTP에서 core 409/race/503/204, home-scope 관리자 Trove·Magnum·Heat의 2페이지 대상 할당 409, owner 없는 Trove 구성/후속 페이지 실패 503, Swift/Barbican scope 차단, member-only 토큰의 무조회 503을 확인했다. Synthetic Chromium에서 남은 자원·확인 불가·빈 결과·최종 race·네 언어의 scope 조치·28개 권한 부족 행과 390/1440px 레이아웃을 확인했다. 인증·클라우드 공급자는 합성이며 실제 OpenStack 삭제·운영 배포는 하지 않았다.

### Isolated sibling execution credentials (local, not deployed)
- **BREAKING (operations):** Afterglow의 K3s provisioning-intent API(`/api/v1/internal/k3s/provisioning-intents*`), `K3sProvisioningIntent` model, `k3s_provisioning_token`/`K3S_PROVISIONING_TOKEN`과 Kolla `afterglow_k3s_provisioning_token`을 제거한다. Drover는 요청자 Trust 또는 현재 사용자의 제한된 application credential로 직접 프로비저닝하고 매 GPU 생성 전에 기존 `/gpu-admission`을 다시 호출한다. Drover를 먼저 올린 뒤 Afterglow를 올린다. `k3s_provisioning_intents` 테이블(migration 077)은 비활성 legacy data로 남으며 삭제는 별도 승인 대상이다.
- Drover BFF 허용 목록에 `GET/POST /v1/clusters/{id}/authorization`(inventory / clusters-admin)과 owner-scoped `POST .../authorization/retire`를 추가했다. 클러스터 메인 화면은 현재 자원 권한이 없는 legacy 클러스터에 재인가를 안내하고, 진행 중인 세대를 5초마다 최대 150회 polling하며, 본인 소유 교체 credential만 회수하게 한다. Stampede 활성화/비활성화 실패(예: 재인가 필요 409)를 더 이상 숨기지 않는다. 튜토리얼 mockup은 정상 권한 상태를 반환한다.
- 형제 서비스는 서비스 password를 tenant project로 scope하지 않는다(Waygate·Drover Trust, Drover 지속 작업용 제한된 app credential, Palimpsest export Trust, Lumen credential domain 분리). 시스템 관리자 home-token override는 tenant 실행 권한이 아니므로 역할이 없는 프로젝트의 형제 서비스 변경은 fail closed다. 검증: backend unit 4111, Drover gate/proxy 132, intent 제거 선택 84, Kolla contract 27 + image-ref 11, 새 notice component 7, 합성 Chromium QA(1440/390px)를 통과했다. 관련 frontend 묶음은 315 통과·기존 rotation-modal 접근성 4 실패이며 전체 i18n guard의 기존 실패도 남아 있다. 각 형제 저장소의 로컬 suite·native SDK loopback·MariaDB ledger 결과는 해당 저장소의 CHANGELOG(Drover는 ARCHITECTURE와 OpenSpec tasks)에 있다. 운영 Keystone 정책·배포는 검증하지 않았다.

## [1.30.10] - 2026-10-10

### Fixed
- **서비스 403 피드백** — exact `/api/v1/admin` 거부에만 platform-admin UI demotion을 적용한다. Lumen chat/admin 등 downstream 403은 유효한 플랫폼 인증·draft를 보존하고 해당 서비스 권한 거부로 표시한다. Grouped Lumen required leaves는 loading/error notice를 한 번만 표시하고 확인된 개별 leaf 거부는 유지하며 기존401 recovery·project generation fence는 변경하지 않는다.
- **프로젝트 역할 편집** — 현재 server-validated role-ID transitive closure로 선택 부모의 descendant를 자동 체크·비활성화한다. 기존 멤버 응답의 `external_role_ids`는 group/domain inherited assignment만 독립적으로 확장하므로 direct-parent closure와 겹쳐도 부모 제거 뒤 checked/read-only로 보존한다. 공유 부모·명시적 direct child를 보존하고 direct IDs만 저장한다. 네 언어의 이름·ID·설명 검색과 accessible empty-result를 추가하고 숨긴 선택·owner/admin·group-only·busy 제한을 유지한다. 새 grant·endpoint·DB schema·name/grade 추론은 없다.

### Added
- **안전한 DEFAULT debug** — 유효한 lowercase TOML `[DEFAULT] debug = true`와 우선하는 `DEBUG` 환경 override(false 포함)로 application-only DEBUG를 켠다. Registered route·고정 outcome·method/status/duration·source와 최대12개 exception function/line frame을 기록하며 message/locals/source/chain·opaque object·raw header/body·credential은 공개하지 않는다. Stream/file 모두 recursive filtering, secret assignment remainder redaction 및 explicitly DEBUG인 SDK/HTTP/SQL/access descendant의 WARNING clamp를 적용한다. FastAPI debug response는 활성화하지 않는다.
- Example/setup/Kubernetes/Helm/Kolla debug boolean 계약을 동기화하고 Helm이 변환된 `[logging]` directory/level/max_bytes를 누락하지 않도록 한다. Logging destination/rotation과 Notion worker의 별도 초기화는 보존한다. 예외 문자열을 재고정하던 incidental assertion은 제거하고 실제 cache/availability 경계는 유지한다.

**Qualification boundary:** Owner-approved release scope is this Afterglow patch and companion Lumen0.6.7 direct-system repair; unrelated shared merge/UI/IAM/migration changes remain untouched. Canonical Kolla inventory is `/etc/kolla/multinode`. The existing1.30.9 immutable images and real production personal/OAuth SDK Nova/Cinder reads, wrong-client/no-side-effect and compromised refresh-family401 receipts are historical MCP proof, not publication or rollout proof of1.30.10/0.6.7. Final gate/artifact/deployed acceptance receipts are recorded separately in the changes' checklists.

## [1.30.9] - 2026-10-09

### Fixed
- **MCP provider 인증** — 이미 사용자·프로젝트에 묶인 Keystone application credential로 인증할 때 명시적 project scope를 다시 요청하지 않는다. 운영의 같은 credential이 기존 SDK 경로에서는 실패하고 implicit scope에서는 원래 owner/project로 인증되는 것을 확인했다. 발급된 token의 owner/project가 grant와 다르거나 unscoped이면 cloud dispatch 전에 거부하고 credential·권한·TLS·read/write 경계는 그대로 유지한다. Installed SDK와 실제 HTTP의 네 owner/project 조건은 수정 전 실패했으며 constructor-kwargs echo 대신 실제 인증 동작을 회귀로 검증한다.

## [1.30.8] - 2026-10-09

### Fixed
- **MCP cold tool 호출** — MCP SDK1.28.1의 `call_tool` schema cache miss가 paginated `ListToolsRequest` handler에 `None`을 넘기는 경로를 처리한다. 내부 refresh에는 현재 principal의 전체 허용 schema를 반환하고 실제 client discovery는 기존 bounded page와 grant-bound cursor를 유지한다. SDK가 callback을 판별하는 정확한 type annotation과 input/output validation, 현재 principal 권한·strict parsing·mutation ledger는 변경하지 않는다. 실제 SDK HTTP cold-call/첫 page 밖 호출 회귀2개는 수정 전 `NoneType.params`로 실패했으며 manage-schema cache 뒤 read grant의 valid mutation 거부도 검증한다. OAuth·기존 개인 API 키 모두 같은 consumer path를 사용한다.
- macOS installer PTY regression harness가 큰 script를 stdin pipe에 전부 쓰는 동안 `sh -v` output이 PTY를 채워 교착되는 문제를 고친다. 기존 `sh -s`·real tty·trace·deadline·secret/기존 설치 보존 assertions를 유지하고 select loop에서 stdin feed와 output drain을 동시에 처리한다. 운영 installer 내용은 변경하지 않는다.

### Changed
- **Kolla inventory 정규화** — 사용자 지시대로 이후 배포·검증은 `/etc/kolla/multinode`를 직접 사용한다. Native parse·실제 control/plugin 대상 확인 뒤 승인된 tag로 genconfig/pull/prechecks/reconfigure를 실행하며 `multimode` alias를 생성·복구하지 않는다. 기존 inventory와 과거 명령 receipt를 덮어쓰지 않고 현재 개발 가이드와 미완료 OpenSpec deployment 명령을 동기화한다.

## [1.30.7] - 2026-10-09

### Added
- **개인 MCP OAuth 연결** — 계정 화면과 `/docs/mcp`에 개인 키가 필요 없는 HTTP MCP 설정·`https://cloud.dmslab.re.kr/mcp/oauth/authorize` 연결 방법을 한국어·영어·일본어·중국어로 제공한다. Authorization header·client secret 없이 discovery/DCR·PKCE S256·사용자 동의·refresh rotation을 사용하며 기존 API 키 발급·복사·검증·폐기는 유지한다. 현재 public-client 등록·grant·loopback callback 제약을 명시하며 모든 MCP 제품과의 호환을 주장하지 않는다.

### Fixed
- MCP 동의 화면의 exact route만 SSR/client 공개 shell로 허용하고 no-store/no-referrer를 유지한다. 미로그인 deep link의 ticket 유실과 로그인 이후 미선택 프로젝트를 건너뛰는 문제를 고친다. 선택 전에는 consent API를 호출하지 않고 현재 scoped user/project로만 동의한다.
- Refresh의 optional `client_id`를 최초 발급 클라이언트와 대조한다. 빈 값·불일치·불명확한 DB binding은 rotation/replay side effect 전에 `invalid_grant`로 거부하고, 생략과 올바른 client의 정상 회전·replay 폐기는 유지한다. Consumed code row를 사용해 code expiry/ticket cleanup과 binding을 분리하며 DB migration은 없다.

**Local qualification:** 전체 `npm run test:gate` 통과: backend4,188, frontend332files/2,510 + runner9, contract154, 실제 DB functional35, Ruff554files. Focused OAuth UI72조건·real MariaDB refresh7조건, version1.30.7·Svelte2,338files/0errors·i18n9,377messages/0errors/0warnings·hardcoded Korean0과 production build를 확인했다. 기존 DocCodeBlock tabindex경고1개는 유지한다. 실제 built Chromium의 합성 identity/API에서 로그인→프로젝트 선택→scoped 승인/거절·ticket 정리, 계정4언어48responsive/theme조건과 guide8조건을 관찰했다. 선택 전 consent GET0·credential-free JSON·가로 넘침0이며 운영 인증/provider acceptance와 구분한다.

## [1.30.6] - 2026-10-09

### Fixed
- **개인 MCP 키 발급 500** — 운영 로그의 Keystone400 `Timestamp not in expected format`은 numeric offset ISO expiry에서 발생했다. 기존 UTC normalization과 installed `keystoneclient.utils.isotime(subsecond=True)`으로 `Z` timestamp를 보내고 microsecond·실제 만료 순간을 보존한다. Restricted credential·owner user/project·role snapshot·내구성 cleanup은 유지한다.
- **동일 host MCP routing** — 요청 공개 resource는 `https://cloud.dmslab.re.kr/mcp`다. Compose/Kolla HAProxy는 exact `/mcp`와 `/mcp/`·`/.well-known/` 경계를 backend로 전달하고 `/mcpevil`·frontend consent를 건드리지 않는다. Kolla의 nonempty `afterglow_mcp_public_url`만 operator URL을 override한다. Helm과 생성 Kubernetes는 별도 prioritized MCP Ingress의 Exact resource·slash-prefix descendants/discovery로 기본 Traefik에서도 경계를 보존한다. Dedicated root resource는 shared web/API host에서 거부한다.

### Added
- 계정에서 한 번 표시되는 개인 키의 실제 Bearer HTTP JSON을 복사하고, 저장한 본인 user/project key로 고정 public endpoint의 initialize·전체 tools/list를 확인한다. TLS·20초·size/page/tool limit·no redirect/proxy/retry·분당6회·no-store와 안전한 audit를 적용하며 tools/call·cloud 성공을 주장하지 않는다.
- `/docs/mcp`의 한국어·영어·일본어·중국어 guide와 stable API error-code 현지화. 외부 AI inbound, Lumen built-in delegation, Lumen outbound MCP를 구분하고 정확한 shared-host 예제를 제공한다.
- 현재 integration 검증: installed SDK expiry8조건과 real HAProxy38 HTTP routing조건을 포함한 backend targeted174passed. 이는 local/synthetic upstream proof이며 운영 키 발급·guest rollout·provider acceptance가 아니다. 전체 gate·CI·발행·운영 receipt는 완료 후 별도로 기록한다.
- 운영 권한 검토의 명시 선택: 기존 서비스 등급만 유지하고 일반 사용자 자동 승격을 하지 않는다. Waygate `pieroot-macbook`의 pieroot owner 지정과 Drover `test-cluster`의 pieroot 재인가를 승인했다. 실제 사용자 authority·복구·native rollout 선행 조건이 충족되기 전 이 승인을 배포 완료로 표시하지 않는다.

## [1.30.5] - 2026-10-08

### Fixed
- **Image Studio 권한 거부 상태** — `lumen-images_user`가 없거나 권한을 아직 확인할 수 없을 때 모델/옵션을 계속 확인한다는 잘못된 문구를 제거한다. 기존 권한 대기·조회 실패·필요 leaf 안내와 disabled controls를 유지하고, 실제 권한이 있는 사용자의 모델 loading·오류·빈 목록·준비 상태는 그대로 표시한다. 모델 요청이나 permission/draft/media fence는 바꾸지 않는다.
- 검증: 재빌드한 production frontend를 실제 Chromium에서 31조건으로 실행했다. Light/dark 390/767/768/1023/1024/1440px의 거부·정상 준비 상태, 권한 pending/error, 실제 모델 pending/error/empty, capability error와 독립 assets 거부를 확인했다. 거부 시 모델 HTTP 요청0, 페이지 가로 넘침0, 실행 JS 오류0이며 외부 font 요청은 QA 범위 밖으로 차단했다. Source·served Studio node SHA-256 일치. Identity/API는 합성이며 provider inference·운영 배포 증거가 아니다. 기존 1.30.4 tag는 이동하지 않는다.
- 필수 `npm run test:gate` 통과: backend unit4,126, frontend331files/2,459와 runner9, 소비자contract154, disposable DB functional28, backend Ruff/check·format550files. `version:check`1.30.5 일치, Svelte check2,333files/0errors·기존 DocCodeBlock 경고1개와 production build 통과. PowerShell이 없는 호스트의 Windows 실행 skip을 acceptance로 승격하지 않는다.

**불변 발행:** `v1.30.5`는 `3941490d42503876153a43925e2781ec68505519`를 가리킨다. Exact dev [37746138117](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37746138117), tag Docker [37746747991](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37746747991), Helm [37746747697](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37746747697) 모두 성공했다. API/frontend/worker digest `0f4d6311…e59a`/`58d5361d…648a`/`9e27fdf8…6ddb`(amd64), Cloud Shell `3317c6bd…4780`(amd64+arm64)의 revision과 version/latest 일치를 확인했다. 다운로드한 Helm1.30.5의 version/appVersion은1.30.5, OCI digest는 `048b7fef…e5a30a`다.

**발행 이미지 실행:** digest 고정 frontend의 실제 Chromium31조건에서도 거부modelHTTP0·overflow0·JSerror0·mutation0이며, 권한 pending/error와 independent assets leaf를 확인했다. Served Studio node는 `72.DQVyHosE.js`/SHA256 `5ca75c92a1558c308432e3283a22207567df84d321e5ed51f45b895e3121d64e`다. API/worker와 Cloud Shell 두 architecture의 실제 runtime은 version1.30.5·uid1000이고, disposable MariaDB/Redis를 쓰는 API는 health200·권한/역할 읽기3경계401을 반환했다. Initial API harness가 존재하지 않는 internal path에401을 기대해404로 중단된 원문은 보존한다; 해당 machine endpoint acceptance로 세지 않는다. Identity/API fixture·local process proof이지 운영 인증/provider/KVM acceptance가 아니다. Receipt는 `evidence/afterglow-1305-publication.json`과 `evidence/image-status-1305-published/`이며 원본1.30.4와 운영 버전·operator·사용자 할당은 보존했다.

**Palimpsest 발행 보완:**0.3.1 원래 tag-run 배포 파일의 PyPI SHA256과 같은 bytes로 [정식 GitHub Release](https://github.com/openstack-afterglow/palimpsest/releases/tag/v0.3.1)를 완성했다. Native opt-out의 skip이 publisher-success 뒤 final job으로 전파되는 조건은 protected dev [PR18](https://github.com/openstack-afterglow/palimpsest/pull/18)로 수정하고 [PR19](https://github.com/openstack-afterglow/palimpsest/pull/19)로 archive했다. 정상 merge75593f31의 Development package/Hub/Test37746548432/37746548449/37746548469 모두 성공했다. Portable gate6,436passed/261opt-in skipped와24조건 expression smoke이며 향후 tag final-job의 hosted 실행이나 native KVM qualification을 주장하지 않는다.

## [1.30.4] - 2026-10-08

Patch release (the deployment contract's default bump): project/service role grades with explicitly applied presets, isolated sibling execution credentials, CLI role-based model selection and the inline VM image tag chooser. It pairs with Lumen `0.6.6`, Drover `0.4.4`, Waygate `0.3.2` and Palimpsest `0.3.1`; deploy Lumen and Drover before Afterglow. Plain `member`/`reader` no longer grant sibling-service actions, so apply the reviewed role presets and assign service grades before cutting over Afterglow or a sibling service.

**Local qualification (2026-10-08, this tree):** `npm run test:gate` passed — architecture freshness, JS orchestration 106, Kolla contract 27, CLI installers 19 (36 PowerShell cases skipped because this host has no `pwsh`), backend unit 4,126, frontend 331 files/2,459 tests plus runner 9, consumer contract 154, disposable MariaDB/PostgreSQL/Redis functional 28 and backend Ruff check/format after formatting three merge-resolved files. Svelte check covered 2,333 files with 0 errors and the existing `DocCodeBlock` tabindex warning, i18n check reported 0 errors/0 warnings over 9,348 source messages, and the production build succeeded. Identity, OpenStack and sibling services were synthetic; Windows installer execution and deployment are not claimed.

**Tagged publication:** Immutable `v1.30.4` targets `09a451996687f03ae776af4dcc88c2783051ad9d`. Exact dev Docker [37725322925](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37725322925), tag Docker [37725861313](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37725861313) and Helm [37725861163](https://github.com/openstack-afterglow/openstack-afterglow/actions/runs/37725861163) succeeded. Published API/frontend/worker digests are `3f767349…76bd`, `2168f543…a760`, `b5401a37…dc3` (amd64); Cloud Shell `dc5c40d6…cfdd` declares amd64+arm64. All image revisions match `09a45199` and `latest` equals the version digest. Image tags retain the `v` prefix. The OCI chart `ghcr.io/openstack-afterglow/charts/afterglow:1.30.4` has digest `sha256:b37e1d4d9e972d8f45759162eedbfd0420b4040ffefb5dd45c58b0065c92d32c` and version/appVersion 1.30.4. The canonical publishers do not create an application GitHub Release object.

**Post-tag isolated smoke:** The digest-pinned API/frontend ran against disposable MariaDB/Redis, not the shared local-services stack or production. Process health, unauthenticated access rejection, frontend pages and exact served installer bytes were observed. An empty-database first start also logged orphan-build reconciliation before `library_builds` existed; health alone is not DB readiness. The compared startup/reconciliation source is unchanged, and production schema/bootstrapping is a separate prerequisite. Synthetic Chromium verified the 56-role list, preset preview and inference tree without applying roles. Initial grant-dependent page fixtures had CORS/coverage failures and are not positive acceptance evidence.

**Production IAM and rollout hold (2026-10-08):** On the user's explicit preset-only approval, the reviewed global catalog gained 46 missing service roles and 67 implication edges; the final graph has no reported missing role/edge or unsafe boundary. The reconciliation script creates only roles/edges and never writes assignments or deletes roles. The read-only inventory has 45 projects, 64 users, 7 groups, 158 direct assignments, 519 effective assignments and 13 project-group assignments. All 106 ordinary user/project memberships (43 distinct users, 104 enabled memberships, 41 projects) lack service grades. These counts are directory observations, not proof of 106 failed requests. Project/user grade decisions remain separately approved; no automatic member promotion was performed. Afterglow 1.30.3, Lumen 0.6.4, Drover 0.4.3, Waygate 0.3.1 and the old Hub revision remain running. No new operator pins/locks, writer stop, migration, genconfig/pull/reconfigure or service cutover was performed for this release set. Preserve the new tags and current runtime; do not archive the pending ecosystem rollout or waive recovery/auth/storage gates.

### Added
- **프로젝트별 서비스 등급·세부 역할** — 기존 `project_owner → project_admin → project_member → project_reader`와 native `member/reader` ID·할당을 재사용한다. 사용자 정의 역할은 `area_grade`로 정규화하고 각 영역·등급의 공백을 `-`로 바꾼다. 시스템 관리자가 네 서비스의 `admin/editor/user/reader` 부모·세부 leaf 프리셋을 미리보고 명시적으로 멱등 적용하며 조회·로그인은 역할을 생성하지 않는다. Owner만 owner/admin을 위임하고 마지막 유효 owner를 보호한다. DB manager 기록은 권한이 아니며 검토된 명시적 이전만 제공한다.
  - Afterglow BFF·UI와 네 native 서비스는 현재 Keystone의 실제 전역 role-ID DAG·유효 프로젝트 할당으로 액션을 검사한다. `member`, 프로젝트 관리자, 서비스 부모 표시 이름이나 오래된 JWT로 권한을 복원하지 않는다. 서비스 역할을 OpenStack `admin/manager`로 승격하지 않으며 editor의 생성·편집과 admin의 삭제·보안 작업을 분리한다. Lumen은 chat/image/audio/tool leaf와 API key scope를 독립 확인하고, Waygate는 본인에게 할당된 enabled profile만 다운로드하며 legacy owner는 한 번 명시 지정한다. Palimpsest publish-only와 byte download를 분리하고 발급 scope는 현재 소유자 권한 이하다.
  - Drover routine kubeconfig는 명시적 `user/editor` 등급을 사용하고 full administrator certificate는 별도 확인한다. 실제 Chromium에서 권한 회수 뒤 늦은 kubeconfig가 다운로드되던 race를 재현·수정했다. 응답 공개 시 요청 등급·사용자·프로젝트를 다시 검사한다. 이미 발급된 Kubernetes bearer와 과거 administrator certificate의 회수 한계는 그대로 문서화하며 운영 credential을 회전하지 않았다.
  - 실제 HTTP BFF·installed Keystone SDK의 합성 현재 directory 경계 24개와 Chromium의 정규화·멤버 위임·Waygate 소유 profile byte 다운로드/editor 생성/legacy owner 지정·Drover `user/editor` 다운로드를 확인했다. 이미지 Blob·실제 WAV 재생·Palimpsest 일회성 secret은 같은 actor의 권한 확인 장애 동안 숨긴 채 보존하고 확인 복구 시 동일 값으로 돌아오며, 확정 회수 후 재부여로 되살아나지 않는다. UI 통합 회귀 9 files/252 tests 통과. Native DB/Kubernetes/image 증거와 한계는 각 sibling 문서에 따로 기록한다. UI identity/service 응답·credential은 합성이며 운영 역할 변경·배포·유료 provider 호출은 하지 않았다.
  - 최종 root backend unit4,112·consumer contract154 및 영향 frontend selector5files/71tests 통과(위 UI selector와 중복 집계하지 않음), Svelte check0errors/기존 warning1·i18n check0errors 통과. HEAD+명시한 role consumer120파일의 임시 index architecture guard를 통과하고 실제 index·공유 review block을 보존했다. 전체 release gate는 공유 index merge, 별도 전체 UI/JS 실패와 범위 밖 VM-history import lint 때문에 통과로 보고하지 않는다. 정확한 native runtime 증거·canonical image 한계는 [`docs/testing.md`](docs/testing.md#프로젝트-서비스-등급-검증-기록-2026-10-07-local-only)에 기록했다.

### Changed
- **Lumen CLI 역할별 모델 선택** — POSIX/PowerShell 설치기가 숨김 키 입력 뒤 Lumen `GET /v1/cli/models`(models:read, 검증된 TLS, redirect 거부)를 읽어 provider별 실제 모델·route ID·알려진 context/단가·프로토콜을 보여 주고, Codex Sol·Luna와 Claude Fable·Opus·Sonnet·Haiku를 각각 선택하게 한다. 같은 공개 ID도 `lumen/<provider>/<model>` route ID로 선택한 provider에서 실행·정산된다. Codex는 `lumen-cli`·`lumen-sol`·`lumen-luna` native profile과 선택 모델 catalog(Codex 0.160.0+)를, Claude Code는 역할별 alias pin과 정직한 `/model` label(2.1.257+)을 사용한다. 수동 모델 ID 입력과 단일 공유 Claude 모델 설정은 제거됐다. Route ID가 provider를 정하므로 CLI profile은 설치기 소유 `model_providers.lumen-cli` table을 써서 데스크톱 `X-Lumen-Provider` header를 상속하지 않고, 셸이나 Claude 사용자 설정의 `ANTHROPIC_CUSTOM_HEADERS` selector는 키 입력 전에 설치를 중단한다. Lumen 0.6.6 catalog는 custom OpenAI 호환 base를 `messages`로만 광고하므로 그 행은 Codex 역할 후보에서 빠진다. **배포 순서:** Lumen을 먼저 배포해야 하며 `/cli/models`가 없는 Lumen에서는 설치기가 업그레이드 안내와 함께 아무 파일도 바꾸지 않고 중단한다.
- **VM 이미지 태그 이름 공간 확보** — 해시는 알고리즘·suffix 없이 앞 8자리만 보이고 전체 알고리즘·값은 title·aria-label로 유지한다. 해시·시각·용량 열을 72/144/64px, 열 간격을 8px로 좁혀 태그 이름이 남은 폭을 사용한다. 이름 셀 전체에 전체 태그의 native title을 제공하고 비활성 행의 선택 불가 사유도 유지한다. 기존 catalog의 SHA·UUID와 실제 UUID 선택은 바꾸지 않는다.
  - 검증: 관련 회귀 23+1개, 실제 Chromium의 네 언어 × light/dark appearance × 390/768/1440px 24조건에서 44px 행·열 정렬·메타데이터/페이지 넘침 없음, 동일 8자리 해시 prefix의 UUID 구분·선택/이전 이동과 native 지역 wheel 스크롤을 확인했다. 초기 불완전 quota fixture는 완성한 뒤 새 direct-route 네 언어 smoke에서 page error 없이 확인했다. Native title·접근성 설명·실제 hover를 검증했으며 OS tooltip 픽셀은 페이지 screenshot에 포함되지 않는다. 두 exercised component의 SHA-256은 현재 작업 트리와 일치한다. 전체 typecheck/gate·운영 배포·OpenStack VM 생성은 수행하지 않았다.
- **VM 이미지별 inline 태그 검색·행 목록** — 이미지 이름 카드를 그 자리에서 펼쳐 바로 아래의 태그 이름 검색과 `태그 이름 / 해시값 / 업로드 시각 / 용량` 단일 행 목록을 제공한다. 공백·대소문자를 무시한 검색, 빈 결과와 선택한 태그 요약을 표시하고 다른 카드를 열면 검색을 초기화한다. 좁은 화면도 두 열 카드 대신 목록 안 가로 스크롤을 사용한다. 전체 SHA는 title·접근성 이름으로 유지하고 초 단위 업로드 시각을 표시하며 UUID는 생성 선택 행에서만 숨긴다. Current 업로드·inactive 차단·선택 보존·기존 catalog의 SHA/UUID·자동 다음 단계는 유지한다.
  - 검증: 관련 chooser/card 23개와 이전 업로드 SHA-512·UUID 1개 회귀, i18n 검사 0 errors/0 warnings 통과. 실제 `VmCreatePanel`·native HTTP 합성 fixture의 Chromium에서 검색·빈 결과·전환/접기·선택/이전 복귀와 네 언어 × light/dark × 390/768/1440px의 24개 조건을 확인했다. 태그 13개 행의 열 정렬·페이지 가로 넘침은 0px이며 좁은 목록의 키보드 가로 스크롤도 확인했다. 기존 trust-count 테스트의 SPAN 구현 predicate 중복 매칭 실패는 변경하지 않았고 전체 typecheck/gate·운영 배포·OpenStack VM 생성은 수행하지 않았다.
  - Scoped staged architecture guard도 통과했고 실제 index·공유 review block은 보존했다. 전체 `i18n:scan`은 983파일/3,619줄의 hard-coded Korean으로 실패했다(이번 두 runtime component의 지적은 없음). 전역 localization debt는 이 변경에서 수정하지 않았다.

### Isolated sibling execution credentials
- **BREAKING (operations):** Afterglow의 K3s provisioning-intent API(`/api/v1/internal/k3s/provisioning-intents*`), `K3sProvisioningIntent` model, `k3s_provisioning_token`/`K3S_PROVISIONING_TOKEN`과 Kolla `afterglow_k3s_provisioning_token`을 제거한다. Drover는 요청자 Trust 또는 현재 사용자의 제한된 application credential로 직접 프로비저닝하고 매 GPU 생성 전에 기존 `/gpu-admission`을 다시 호출한다. Drover를 먼저 올린 뒤 Afterglow를 올린다. `k3s_provisioning_intents` 테이블(migration 077)은 비활성 legacy data로 남으며 삭제는 별도 승인 대상이다.
- Drover BFF 허용 목록에 `GET/POST /v1/clusters/{id}/authorization`(inventory / clusters-admin)과 owner-scoped `POST .../authorization/retire`를 추가했다. 클러스터 메인 화면은 현재 자원 권한이 없는 legacy 클러스터에 재인가를 안내하고, 진행 중인 세대를 5초마다 최대 150회 polling하며, 본인 소유 교체 credential만 회수하게 한다. Stampede 활성화/비활성화 실패(예: 재인가 필요 409)를 더 이상 숨기지 않는다. 튜토리얼 mockup은 정상 권한 상태를 반환한다.
- 형제 서비스는 서비스 password를 tenant project로 scope하지 않는다(Waygate·Drover Trust, Drover 지속 작업용 제한된 app credential, Palimpsest export Trust, Lumen credential domain 분리). 시스템 관리자 home-token override는 tenant 실행 권한이 아니므로 역할이 없는 프로젝트의 형제 서비스 변경은 fail closed다. 기존 credential-isolation snapshot의 검증은 backend unit4111·Drover132·intent-removal84·Kolla27+11·notice7 및 합성 Chromium이다. 관련 frontend315통과/기존 rotation-modal4실패와 전역 i18n 실패가 기록되어 있으며, 현재 통합 tree의 전체 gate·운영 Keystone·배포 증거로 확대하지 않는다.

### Fixed
- **Codex 관리 명령 보존** — 1.30.3의 terminal `codex` 함수(POSIX·PowerShell)는 모든 호출에 `--strict-config --profile lumen-cli`를 붙여 `codex login status`가 "`--strict-config` is not supported for `codex login`"로 실패하는 등 `login`·`mcp`·`features`·`completion`·`debug`·`doctor` 관리 명령을 막았다. 이제 Codex 0.160 root parser를 따라 세션 명령에만 두 기본값을, `debug prompt-input`에는 profile만 붙이고 관리 명령은 그대로 전달한다. 기존 설치는 설치기를 다시 실행하면 갱신되며, 그 전에는 `command codex …`로 우회할 수 있다.

## [1.30.3] - 2026-10-07

Patch release for Lumen CLI automatic connection. Published `v1.30.3` (`9aa01e6`) and rolled out to DMS Lab Kolla with Lumen `v0.6.4` (`b586e6f`) on 2026-10-07.

**Publication:** GHCR index digests — `afterglow-api` `sha256:af04fa7b…ebceec0`, `afterglow` `sha256:0ff78cb6…bb82a00`, `afterglow-worker` `sha256:4e115c20…a977c4b` (amd64, the workflow's declared platform), `afterglow-cloud-shell` `sha256:30d85188…628640c` (amd64+arm64). Each platform ran natively and reported version 1.30.3 and revision `9aa01e6`; `latest` matches the release index.

**Production rollout:** After a stopped-writer backup, operator `globals.yml` pinned only Afterglow/Lumen digests, and the operator lock changed only `lumen` (0.6.4). Canonical `kolla-ansible pull` → `prechecks` → per-host `reconfigure` (Lumen then Afterglow, controller1→3) passed six digest/revision/version/health and direct/public readiness gates; none of the other containers on the three controllers changed. No Lumen API/worker error or traceback since the cutover. The deployed `/install/lumen.sh` and `/install/lumen.ps1` are byte-identical to the release.

**Production acceptance:** The published installer, run in a clean HOME, wrote a 0600 key file and generated settings. Real Claude Code 2.1.292 in auto mode completed a Bash tool run and continuation (exit 0), and Codex 0.160.0 completed through the `lumen` provider (exit 0). A Messages/count_tokens request with `safeguards` now returns a named Anthropic 400. The disposable, capped smoke key was revoked (401 afterwards). Windows DPAPI/ACL installation was not exercised.

### Fixed
- **Lumen CLI 자동 연결** — POSIX/PowerShell 설치기가 terminal-only `codex` 함수와 native `lumen-cli.config.toml` profile(Codex 0.134.0+)을 설정해 plain `codex` 실행에서 Lumen provider와 선택 모델을 자동 지정한다. 기존 Codex TOML/데스크톱 기본값, 키 보관과 marker 재실행 계약은 보존하며 subcommand `-c`와 `-m` override를 허용한다. Claude Code auto mode의 `safeguards` 422는 Lumen 0.6.4의 명명된 Anthropic 400 fallback으로 해결하므로 수동 우회 환경변수를 강제하지 않는다.

## [1.30.2] - 2026-10-07

### Release integration
- 네 언어 i18n과 기존 console motion·관리자/사용자 기능을 함께 통합한다. 실제 numeric ICU 값을 유지하면서 숫자 부분만 애니메이션하고, 이미지 내보내기는 대기·원본 다운로드·포맷 변환·마무리 상태를 구분한다. 더 이상 사용하지 않는 `ProgressBar`를 제거했다.
- Share 상세·프로젝트 멤버/초대·MCP 목록의 이전 scope 데이터와 액션이 새 대상에 남는 오류를 수정한다. 요청·확인·mutation은 캡처한 auth/project/resource 소유권을 따르며 같은 scope refresh의 행 유지는 계속 제공한다. Secret A를 표시한 상태에서 B 값을 조회해도 A 숨기기는 즉시 가능하다.
- HTTP 200의 `removal_unverified` 응답 뒤 자동 감사가 성공 이력을 추가하던 오류를 수정한다. 실제 HTTP 회귀의 수정 전 `failed, success`를 수정 후 `failed` 한 건으로 확인했으며, 미기록 거부·started 뒤 실패도 계속 기록한다.
- Palimpsest 공개 endpoint sample은 정확한 HTTPS origin·일치하는 FQDN만 HAProxy에 활성화하여 published client0.2.3 역할의 검증 공백에서도 잘못된 origin/빈 host를 노출하지 않는다. 운영 설정·역할·컨테이너는 이 통합으로 변경하지 않았다.
- 통합 뒤 한국어로만 남아 있던 신규 화면 문구를 네 언어 카탈로그로 옮긴다. 대상은 호스트 등록 제거 검토(점검·승인·결과 및 상태 label), 역할 상속 그래프·상세·편집기와 상속/삭제 차단 사유, 그리고 15개 화면의 로딩·진행·업로드 접근성 label이다. 한국어 문구와 안전 판정(정확한 호스트명, 5분 1회용 token, `removed`+`verified=true` 검증)은 그대로다. `/docs` 정본 가이드·번역 사전·언어별 docs UI 사전만 전체 파일 허용으로 한글 잔존 검사에서 제외한다.
- 통합 과정에서 빠진 `ProgressTrack`의 `aria-busy={active}`를 복원한다. 생성·확장 중인 파일 공유처럼 진행 중인 작업을 보조기술에도 알린다.
- **배포 증거 정정 (2026-10-07)** — 정식 Afterglow1.30.2/Lumen0.6.3 발행과 Kolla 실행은 확인했지만 C2/C3 precheck 생략, API/worker 외 writer census·사전 실제 restore·독립 key/role escrow 누락 때문에 안전한 전체 rollout 완료로 보고하지 않는다. 현재 별도 배포된 Afterglow1.30.3/Lumen0.6.4의 실제 인증·버전 UI·readiness·읽기 API는 통과했고 Hub503·C2 traceback11건·C3 OpenSearch 비정상은 남아 있다. Palimpsest native job은 kernel/config HTTPS 확보 단계에서 실패하여 VM proof가 실행되지 않았으며 정식 승격은 보류한다. 상세 한계는 release-ecosystem OpenSpec checklist와 operator README에 기록한다.
  - 사후 historical stopped dump의 network-none/tmpfs-only 실제 복원은 MariaDB58 tables·5,101 rows/ledger21개와 PostgreSQL4 tables·1,938 rows가 일치하고 cleanup exit0이다. 당시 전체 writer 중지·사전 gate·독립 key/config 복구 proof로 승격하지 않는다. C2 traceback은 Keystone connect/read timeout chain이며 backend 원인은 미확인이다.

### Added
- **프로젝트별 서비스 등급·세부 역할** — 기존 `project_owner → project_admin → project_member → project_reader`와 native `member/reader` ID·할당을 재사용한다. 사용자 정의 역할은 `area_grade`로 정규화하고 각 영역·등급의 공백을 `-`로 바꾼다. 시스템 관리자가 네 서비스의 `admin/editor/user/reader` 부모·세부 leaf 프리셋을 미리보고 명시적으로 멱등 적용하며 조회·로그인은 역할을 생성하지 않는다. Owner만 owner/admin을 위임하고 마지막 유효 owner를 보호한다. DB manager 기록은 권한이 아니며 검토된 명시적 이전만 제공한다.
  - Afterglow BFF·UI와 네 native 서비스는 현재 Keystone의 실제 전역 role-ID DAG·유효 프로젝트 할당으로 액션을 검사한다. `member`, 프로젝트 관리자, 서비스 부모 표시 이름이나 오래된 JWT로 권한을 복원하지 않는다. 서비스 역할을 OpenStack `admin/manager`로 승격하지 않으며 editor의 생성·편집과 admin의 삭제·보안 작업을 분리한다. Lumen은 chat/image/audio/tool leaf와 API key scope를 독립 확인하고, Waygate는 본인에게 할당된 enabled profile만 다운로드하며 legacy owner는 한 번 명시 지정한다. Palimpsest publish-only와 byte download를 분리하고 발급 scope는 현재 소유자 권한 이하다.
  - Drover routine kubeconfig는 명시적 `user/editor` 등급을 사용하고 full administrator certificate는 별도 확인한다. 실제 Chromium에서 권한 회수 뒤 늦은 kubeconfig가 다운로드되던 race를 재현·수정했다. 응답 공개 시 요청 등급·사용자·프로젝트를 다시 검사한다. 이미 발급된 Kubernetes bearer와 과거 administrator certificate의 회수 한계는 그대로 문서화하며 운영 credential을 회전하지 않았다.
  - 실제 HTTP BFF·installed Keystone SDK의 합성 현재 directory 경계 24개와 Chromium의 정규화·멤버 위임·Waygate 소유 profile byte 다운로드/editor 생성/legacy owner 지정·Drover `user/editor` 다운로드를 확인했다. 이미지 Blob·실제 WAV 재생·Palimpsest 일회성 secret은 같은 actor의 권한 확인 장애 동안 숨긴 채 보존하고 확인 복구 시 동일 값으로 돌아오며, 확정 회수 후 재부여로 되살아나지 않는다. UI 통합 회귀 9 files/252 tests 통과. Native DB/Kubernetes/image 증거와 한계는 각 sibling 문서에 따로 기록한다. UI identity/service 응답·credential은 합성이며 운영 역할 변경·배포·유료 provider 호출은 하지 않았다.
  - 최종 root backend unit4,112·consumer contract154 및 영향 frontend selector5files/71tests 통과(위 UI selector와 중복 집계하지 않음), Svelte check0errors/기존 warning1·i18n check0errors 통과. HEAD+명시한 role consumer120파일의 임시 index architecture guard를 통과하고 실제 index·공유 review block을 보존했다. 전체 release gate는 공유 index merge, 별도 전체 UI/JS 실패와 범위 밖 VM-history import lint 때문에 통과로 보고하지 않는다. 정확한 native runtime 증거·canonical image 한계는 [`docs/testing.md`](docs/testing.md#프로젝트-서비스-등급-검증-기록-2026-10-07-local-only)에 기록했다.
- **프론트엔드 4개 언어·번역 참여** — 한국어를 기본·원문으로 영어, 일본어, 중국어 간체를 동일 키의 기능별 JSON 카탈로그에 대응한다. 공개·로그인·콘솔 언어 선택은 쿠키·SSR HTML lang에 반영하며 날짜·숫자와 CJK 글꼴도 선택 언어를 따른다. 원어민은 UI 코드 변경 없이 CSV/JSON으로 번역·검수할 수 있고 키·변수·태그 중첩·한글 잔존 검사 및 한국어 원문 해시의 검수 상태를 제공한다. 잘못된 CSV나 읽을 수 없는 카탈로그·검수 JSON은 쓰기 전에 거부한다. 좁은 화면의 번역문·표 스크롤과 xterm 접근성 이름·알림을 처리하며 전역 터미널 버퍼는 유지한다. 초기 번역은 초안이며 backend 오류·사용자 데이터·운영자 작성 문구는 번역하지 않는다. 언어 전환은 페이지를 다시 mount하므로 저장하지 않은 폼은 초기화될 수 있다.
- **Docs 영어·일본어·중국어 간체 지원** — 전체 14개 가이드의 준비 사항·본문·단계·주의·링크 설명과 검색·탐색·목차·복사·404 안내를 한국어 외 English·日本語·简体中文으로 제공한다. 기존 한국어 `/docs` 경로를 유지하고 `?lang=en|ja|zh-CN`과 native 언어 메뉴로 선택한다. 언어 전환은 현재 article/query/fragment, 문서 내부 링크는 언어·튜토리얼 context를 보존하며 SSR/client HTML 언어도 갱신한다. 정본의 실행 예시 네 곳에 있던 한국어 placeholder/필수 변수 진단은 공통 영어로 바꾸고 모든 언어의 최종 code bytes를 공유한다.
  - 기억된 튜토리얼 탭에서 언어 URL을 직접 열 때 기존 bootstrap/복구가 query와 fragment를 지우던 문제를 함께 수정한다. 같은 허용 경로에서는 원래 URL에 tutorial만 추가하고, 허용되지 않은 경로는 기존 home redirect를 유지한다. CJK 줄바꿈과 모바일 icon-only 콘솔 action으로 언어 메뉴·44px target을 유지한다. 계정 언어 저장·자동 언어 redirect·번역 API·새 runtime 의존성은 추가하지 않는다.
  - 검증: 세 번역 dictionary 각각 source inventory 962/962 항목(중복 제외 957개), Chromium 56개 가이드·언어별 99개 섹션·공통 명령·문서 링크, 네 언어 검색/빈 결과/초기화·native clipboard byte 일치·실제 복사 권한 거부, 언어 전환의 query/fragment/tutorial·genuine SSR 200/404/lang, 320–1440px light/dark index/article 112개 조건에서 제목·페이지 가로 넘침/헤더 겹침 없음. Production build의 네 언어 hub/article·cold tutorial bootstrap·번역된 404 링크와 SPA 문서 종료의 한국어 복구도 확인했다. 합성 tutorial/API 경계의 로컬 검증이며 운영 배포·OpenStack 자원 실행·외부 AI 호출은 하지 않았다.
  - Frontend focused 회귀 4 files/54 tests, tutorial 경계 회귀 3 files/31 tests와 production build 통과. Svelte check 2,222 files/0 errors이며 기존 키보드 스크롤 code region의 `tabindex="0"` warning 1건을 숨기지 않는다. 전체 `npm run test:gate`와 gbrain 동기화(CLI 미설치)는 미실행이다.
  - 기존 `openspec/specs/public-service-docs/spec.md`의 한국어-only 목적·가이드 요구를 네 언어로 갱신하고 archive의 세 다국어 요구사항을 상위 명세에 동기화했다. `openspec validate --specs --strict`는 8 specs passed/0 failed다.
- **공개 서비스 사용 문서 `/docs`** — 시작하기, Nova·Neutron·Octavia·Cinder·Manila·Glance·Object Storage·Trove·Barbican, Drover·Waygate·Lumen·Palimpsest의 한국어 가이드 14개를 typed static content로 제공한다. 준비 사항·실제 콘솔 작업·확인·정리·장애 대응, 관련 문서와 서비스 설정을 따르는 콘솔 링크를 연결하고 본문·명령·링크 설명 검색, 목차, 명령 복사와 공개 404 안내를 제공한다.
  - 메인 페이지 navigation·hero·footer와 공통 콘솔 header·전체 메뉴·커맨드 팔레트에 Docs 진입점을 추가한다. 정확한 `/docs` 및 하위 경로만 로그인·프로젝트 선택·인증 복구와 독립적으로 읽으며 보호 콘솔과 유사 접두 경로는 기존 인증을 유지한다. 추가 header utility의 충돌을 막기 위해 1024–1279px에서는 compact 검색, 1280px부터 중앙 검색창을 사용한다.
  - 검증: 실제 Chromium에서 14개 본문과 모든 목차 목적지, normalized 본문/명령/링크 검색·빈 결과·초기화, native clipboard의 정확한 복사·권한 거부 안내, 모바일 메뉴·목차·keyboard skip/code scroll, 익명/만료 세션/프로젝트 미선택·404·tutorial 왕복, 메인 및 콘솔 진입을 확인했다. Light/dark 320–1440px 문서와 fully-enabled 합성 콘솔의 320–1440px header에서 가로 넘침·검색/utility 겹침이 없었다. JSON/shell 예시 9개는 파싱만 검사했다. 운영 배포·OpenStack 자원 작업·외부 AI provider 호출은 수행하지 않았다.
  - Frontend production build와 focused 회귀 4 files/93 tests 통과. Svelte check는 2,198 files/0 errors이며 키보드로 가로 스크롤하는 code region의 `tabindex="0"`에 대한 접근성 warning 1건을 유지한다. 실제 keyboard focus·ArrowRight 스크롤을 확인했고 warning을 숨기지 않는다. 전체 `npm run test:gate`와 gbrain 동기화(CLI 미설치)는 미실행이다.
- **시스템 관리자 역할 CRUD·상속 트리** — 역할 생성, 이름·설명 편집, 안전한 삭제와 직접 하위 역할 선택/해제를 추가한다. 실제 Keystone 그래프를 이름·ID·상속 수로 정렬하고 다중 부모·직접/간접 상속 트리로 확인하며 기본 계층을 자동 설치하지 않는다. 순환·상위 권한 승격·기본 역할 이름 변경/삭제·할당/연결이 남은 역할 삭제를 차단하고, endpoint별 lease와 변경 후 세션 회수·cache 무효화·감사를 적용한다. 요청이 취소돼도 이미 진행된 권한 변경과 필수 회수를 끝낸다.
  - 일반 사용자의 identity/permissions에서 `admin`·`manager` 및 privileged custom aliases를 숨기되 원래 쓰기 권한은 별도 `can_write`로 보존한다. 프로젝트 매니저는 Keystone 역할 관리 권한이 아니며 셀프서비스 초대는 `member`/`reader`로 제한하고 과거 privileged 초대의 수락도 거부한다. 조회 실패는 빈 목록으로 감추지 않으며 UI는 이전 행을 남기고 최신 조회까지 변경을 비활성화한다.
  - 검증: role/security focused 74, access backend 234/frontend 14, auth backend 168/frontend 57 및 Svelte 2,182 files 0 errors/warnings 통과. 실제 FastAPI·native SDK HTTP 28개 lifecycle/security 시나리오와 safe/privileged alias projection, Chromium 생성·편집·상속 연결/해제·확인 삭제·정렬·390/1440px 트리·장애/복구·일반 사용자 접근 거부를 확인했다. Identity·Keystone provider·Redis는 격리 합성 fixture이며 실제 OpenStack 인증·운영 권한 변경·배포는 수행하지 않았다.
  - 현재 source의 격리 snapshot에서 최종 `npm run test:gate` 통과: backend unit 3,716, frontend 2,117(+log runner 9), contract 141, MariaDB/PostgreSQL/Redis functional 28 및 Ruff check/format 540 files. Architecture working/staged digest는 `ac75570e…901f4`/2,237 files이며 실제 index와 공유 review block은 보존했다.
- **콘솔 motion graphic** — 진행·대기·전송 상태를 실제 상태 값에 묶어 움직임으로 보여준다. 공유 motion token·keyframe·utility class와 `ProgressTrack`·`StepProgress`·`ProvisionPipeline`·`ActivityIndicator`·`AnimatedNumber` primitive를 추가하고, 지역 spin/blink/indeterminate keyframe과 layout 폭 애니메이션을 정리했다. 애니메이션 런타임 의존성은 없으며 reduced-motion에서는 모든 반복·진입이 정적 frame으로 수렴한다.
  - VM 생성: wizard 단계가 진행 방향에 따라 전환되고, 배포 화면은 단계 아이콘 파이프라인·진행 막대·비율·단계 목록이 실제 SSE 단계와 진행률을 따른다. 진행 중 목록에 보이던 `실패` 가짜 단계를 없앴다. Drover 클러스터 생성/삭제, 클러스터 자원 비율, 레이어 빌드/가져오기, 볼륨·스냅샷·백업·DB·파일 공유 생성도 같은 표현을 쓴다. Drover 실패는 마지막으로 보고된 단계에 표시한다.
  - Lumen: 첫 응답 대기·추론·도구 실행·스트리밍 caret이 하나의 indicator로 표시되고(이중 대기 점 제거), 이번 세션에서 보낸 메시지만 진입 motion을 받는다. 이미지 생성 대기 placeholder, 음성 생성·전사·업로드·실시간 연결 indicator를 추가했다.
  - 토폴로지: lane/canvas가 첫 도착 시 카드·레일·연결선을 순서대로 그리고 refresh·검색·필터에서는 다시 재생하지 않는다. 계측 traffic이 있는 연결만 흐르며, canvas 맞춤·확대 camera가 부드럽게 이동하고 직접 조작으로 즉시 멈춘다. 네트워크 상세·대시보드 미니 토폴로지도 진입한다.
  - 전송: 업로드 dock이 해시 준비와 byte 전송을 구분하고 성공·실패·취소를 tone과 문구로 표시한다. 객체 다운로드 준비 중인 항목만 busy가 되고, drop overlay와 업로드 dialog의 drop 영역이 drop 가능 상태를 보여준다. 업로드 dialog가 열려 있을 때 page drop이 중복 업로드하던 문제를 막았다. 이미지 내보내기·Palimpsest 다운로드도 진행/busy를 표시한다.
  - 모든 페이지: route 진입 fade, skeleton shimmer, modal pop, toast 진입·정렬, table·empty state·alert 진입, tab 선택 indicator, 통계 count-up과 사용량 막대·차트 draw-in을 공용 primitive에서 적용했다. 관리자·대시보드의 loading 문구와 spinner를 공용 indicator로 바꾸고, K3s 인증서 회전 stream이 결과 없이 끝나면 진행 표시를 멈추고 결과 미보고를 알린다.
  - 검증: Svelte check 2,174 files 0 errors/0 warnings, 전체 frontend unit 306 files/2,101 tests 통과. HEAD worktree와 현재 source를 같은 격리 Vite·tutorial mockup·throttled upload mock의 실제 Chromium에서 녹화 비교했고, reduced-motion·390–1440px·light/dark를 확인했다. 합성 fixture 기반 UI 검증이며 실제 OpenStack 배포·Lumen provider streaming·RGW 전송·운영 배포는 검증하지 않았다.
- **Kolla 2025.2 애플리케이션 이미지 채널 자동 해석** — Afterglow, Drover, Waygate, Lumen, Palimpsest의 application image가 `*_image_tag: "latest"`(또는 `stable`) 채널을 따르고, `precheck`·`pull`·`deploy`·`reconfigure`·`upgrade` 실행 시 첫 번째 대상 컨트롤러에서 Docker descriptor API를 통해 레지스트리 manifest/index sha256 다이제스트를 1회 해석해 모든 serial batch에 동일하게 공유한다. 레이어 다운로드는 `pull` 단계로 분리하며, 특정 릴리즈 고정 또는 롤백은 명시적인 `*_image_ref`(예: `afterglow_backend_image_ref: "ghcr.io/openstack-afterglow/afterglow-api@sha256:<digest>"`)로 동적 해석을 건너뛴다. stock Kolla 및 datastore 버전 고정은 유지된다.
  - 검증: Kolla contract 26개·Python resolver 11개·native runtime 25개 통과. 서비스 owner를 readiness와 함께 검증하며, 앞 서비스의 selection을 다음 서비스가 재사용하던 비활성/source-mode 첫 대상 회귀 2개는 수정 전 실패·수정 후 통과했다. 실제 DMSLab의 11개 GHCR read-only descriptor와, canonical frontend arm64·emulated amd64 build 및 최종 task의 격리 native Kolla deploy/pull/reconfigure를 검증했다. Serial 중 채널 이동에도 digest를 고정하고 다음 invocation에서 갱신하며 pull은 컨테이너를 유지하고 reconfigure는 두 컨테이너를 교체해 `/health` 200을 확인했다. Mutable extra-var와 controller enable flag 불일치는 역할 실행 전에 차단한다. 운영에서는 기존 digest pin을 보존한 5서비스 표준 pull만 성공(17host changed0/failed0/unreachable0)했고 앱30개·LB9개 컨테이너 snapshot은 유지됐다. 새 resolver 설치·운영 재시작·인증 acceptance는 미실행.
  - 동시 native VM 작업을 제외한 최종 owned-source snapshot에서 전체 `npm run test:gate` 통과: backend3,523·frontend1,896(+runner9)·contract141·DBfunctional28 및 Ruff/format530. Scoped architecture digest는 `f022cc9f…55a6dc`/2,167files이며 실제 index와 공유 review block은 보존한다.
- **Docker 없는 OCI-root VM 후보** — 별도 `native-vm` image target에 API·Notion worker·Node frontend와 MariaDB/Redis를 미리 설치하고 UID 1000 entrypoint가 직접 실행한다. private SQL socket·인증 loopback Redis, 키·데이터 보존, partial initialization 거부와 child failure/graceful shutdown을 구현했다. arm64·emulated amd64 실제 image lifecycle smoke와 15 focused/3,538 backend unit tests를 통과했고 amd64 OCI archive는 22 layers다. 기존 Compose/Kolla·운영 서비스는 변경하지 않으며 실제 Palimpsest/KVM `/` 부팅·OpenStack 인증·retained-root persistence는 CI credential/자원 승인과 qualified host 확보 전까지 미검증이다.
- **Direct-Nova `native-cloud-vm` 디스크** — `native-vm`을 기반으로 kernel·BIOS GRUB·systemd·cloud-init·sshd와 `afterglow-native.service`를 더한 target, 그리고 BuildKit tar를 checksum·provenance metadata를 갖춘 BIOS raw 디스크로 만드는 root exporter(`scripts/export_native_cloud.py`)를 추가한다. 2026-10-06 승인된 SYSTEM 프로젝트 Nova 실기에서 부팅, supervisor, HTTP/schema, Cinder·CephFS·RGW, 재부팅 지속성, member 로그인과 소유 자원 정리를 확인했다. 이는 일반 cloud 디스크이며 protected OCI-root·untouched OCI·보안 동등성 증명이 아니다.
- **독립 서비스 실제 로직 검증** — dev Compose의 `services:config/up -- --only lumen,waygate,palimpsest`와 수동 URL·API key/Keystone token의 `services:verify`를 추가한다. BFF mock·datastore-only·synthetic UI와 실제 API/worker 실행을 분리한다. 기본은 인증 조회이며 `--exercise`에서 Lumen native journal/history/usage, Waygate 소유 disposable server의 client 설정·encrypted migration·정리, Palimpsest 실제 SquashFS upload/download·선택 OCI bundle·정리를 검사한다. 선택하지 않은 callback/readiness는 요구하지 않으며 Waygate 자체 startup callback·권한·실패 정책은 보존한다.
  - 검증: Lumen 실제 Docker API/worker·MariaDB/Redis에서 fake provider의 11개 journal event·history·15-token ledger 대조, Hub native source·격리 MariaDB·genuine Keystone에서 실제 SquashFS 두 chunk·OCI bundle·등록 정리, Waygate native source·genuine Keystone에서 인증 조회와 ID 미설정 mutation 차단, orchestration 106개 통과. Waygate 전체 client 시나리오는 전용 ACTIVE source/target 부재로 미검증이며 Docker Hub→Keystone TCP timeout·외부 provider·VM/data plane·운영 배포·전체 gate도 통과로 기록하지 않는다.
- **인스턴스 인터페이스 보안 그룹 합집합** — 보안 그룹 바로 아래에서 인바운드·아웃바운드의 IP 버전, 프로토콜, 포트/ICMP 유형·코드와 출발지/대상을 확인한다. 적용 그룹의 중복 및 같은 대상의 겹치거나 연속된 TCP/UDP/SCTP 포트를 합치고, 다른 인터페이스·CIDR·원격 그룹은 섞지 않는다. 조회 오류/누락 시 불완전한 정책을 숨기며 SG 응답의 포트별 적용 ID를 우선한다. 일반 silent polling은 표·오류 상태를 보존하며 저장 후 브라우저에서 독립 조회한다. 합성 identity/API의 실제 Chromium에서 저장 전후·지연된 이전 응답·오류·누락·dark/light 390–1440px 내부 표 스크롤을 확인했다. 보안 그룹 허용 정책이며 실제 접속이나 운영 배포·Neutron 변경을 검증한 것은 아니다.
  - 최초 frontend 변경은 브라우저 broker만 수정했다. 후속 공통 cache 무효화는 같은 프로세스·event loop의 이전 flight 분리·재저장을 차단하지만 다른 worker와 규칙 CRUD의 인스턴스별 SG cache는 별도 한계다. 실제 Neutron snapshot의 즉시 최신성을 보장하지 않는다. 당시 관련 frontend 95 tests는 통과했으나 전체 check는 Sidebar/AdminSidebar 테스트의 `exact` 옵션 오류 40건으로 실패했다.
- **ProxySQL 모니터링** — 관리자 모니터링 메뉴와 명령 팔레트에 ProxySQL을 추가하고 기존 `ProxySQL — MariaDB 접속 경로` Grafana 대시보드(`afterglow-proxysql`)를 연결한다. MySQL은 유지하며 TOML·환경 변수·Kubernetes/Helm에서 ProxySQL UID를 지정할 수 있다. 새 exporter나 대시보드를 생성하지 않는다.
  - 검증: 격리된 canonical Compose 설정과 실제 Chromium에서 운영 Grafana의 실제 패널·그래프, MySQL 보존, 공유 메뉴·명령 팔레트 및 390–1440px breakpoint 화면을 확인했다. arm64/amd64 빌드·실행 및 관련 API/config·디자인 검사는 통과했다. 필수 gate의 docs·unit·contract·functional 단계는 통과했으며 마지막 backend format 검사에서 변경 범위 밖의 3개 파일이 실패해 전체 gate는 통과하지 못했다. Afterglow identity만 합성이며 운영 배포는 하지 않았다.
- **프로젝트·그룹 검색·필터 및 최신 생성순** — 두 관리자 목록에서 이름·전체 ID·설명을 검색하고 도메인으로 필터링한다. 프로젝트는 활성/비활성 조건을 함께 적용하며 전체 inventory를 검색·정렬한 뒤 페이지를 나누고, 검색·필터 변경 시 첫 페이지로 돌아간다. 결과 수·초기화·조건에 맞는 결과가 없는 상태를 제공하며 refresh/prefetch에 조건을 유지한다. Keystone 생성일 또는 정확한 성공 생성 이벤트로 최신순을 정하고, 기록이 없는 기존 항목은 생성일을 추정하지 않고 마지막에 표시한다. 관리자 생성 이벤트와 목록 cache 무효화를 추가했다. 실제 Chromium→격리 API/SQLite에서 검색·필터·페이지 이동·신규 최상단 표시와 dark/light 반응형 화면을 확인했으며 운영 배포·실제 Keystone 변경은 포함하지 않는다.
- **Lumen 모델 카드 드래그 앤 드롭 순서 변경** — 관리자 모델 카드의 개별 숫자 입력 modal을 제거하고 카드 전체를 위·아래로 끌어 놓아 동일 프로바이더 안에서 순서를 조정한다. 좌측 grip에 44px 터치/포커스 영역의 위/아래 이동 버튼을 두어 키보드·터치 사용자에게 동등한 조작을 제공하고, 카드 내부의 버튼·체크박스·입력 필드는 드래그를 시작하지 않는다. `POST /api/v1/chat/admin/models/reorder`로 이전 순서와 대조(CAS) 후 단일 트랜잭션으로 rank만 0..n-1로 원자 저장하며, 가격·기능·활성·제목 요약 설정과 frozen route snapshot을 보존한다. 합성 identity 및 격리 Lumen HTTP/SQLite를 사용한 실제 Chromium에서 카드 이동, 위/아래 버튼 조작, 재조회 후 영속성, 390–1440px 가로 넘침 없는 반응형 화면을 확인했다. 운영 배포·실제 OpenStack 인증은 포함하지 않는다.
- **Lumen 모달리티 모델·가격 편집** — 이미지 출력 모델과 종류별 후보/등록 필터, 전용 가격 modal, text/image/audio 입력·캐시 입력·출력 독립 단가와 초·분·시간 단위를 제공한다. Unit/duration/characters/session/tokens 기준과 요청 전체 token 예약액을 구분하고 기존 JSON·단가·metadata를 보존한다. Save/reopen 및 mobile modal을 실제 component→격리 Lumen HTTP/SQLite로 확인했으며 대응 Lumen 정산 구현이 필요하다. 운영 배포·유료 provider 가격 검증은 포함하지 않는다.
- **Lumen 프로바이더 표시 설정·모델 카탈로그 순서** — 표시 이름, 외부 요청의 API provider 선택자, 실제 연결 방식을 분리하고 이름·선택자·프로바이더/모델 표시 순서를 편집한다. 등록 모델을 프로바이더별로 필터링하며 bulk 선택·삭제는 보이는 행만 대상으로 한다. 사용자 모델 선택창은 Lumen에 저장한 순서를 유지한다. Migration 021을 적용한 Lumen이 필요하며 선택자 변경 후 외부 클라이언트도 새 값을 사용해야 한다. 격리 MariaDB·실제 BFF/Lumen HTTP 및 synthetic provider 연결로 검증하며 운영 배포·실제 NVIDIA 계정 추론은 포함하지 않는다.
- **Lumen 로컬 CLI bootstrap** — API 키 연결 가이드에서 필수 전체 키·활성 공개 모델·TLS CA 설정을 구분하고 대시보드의 `/install/lumen.sh`·`/install/lumen.ps1` 다운로드 명령을 제공한다. 설치기는 private prompt, POSIX 0600 키 파일 또는 Windows CurrentUser DPAPI/private ACL, backup·marker 기반 profile 갱신을 사용한다. 기본 provider/model은 보존하며 명시적 model-only opt-in과 effective model 조건이 충족될 때만 짧은 Codex 명령을 안내한다. macOS 실제 다운로드·Linux 격리 실행과 portable PowerShell 동작을 검증했지만 Windows DPAPI/ACL 실동작, 운영 배포와 authenticated provider 호출은 검증하지 않았다.
- **Lumen image/audio/realtime Studio** — 관리자 media kind·정확 단가 편집, 프로젝트 소유 이미지 생성·편집과 canonical asset, TTS/STT 생성·전사·채팅 재생을 연결했다. 실시간 음성은 명시적 microphone 승인 뒤 Keystone-scoped admission, one-use Redis browser ticket, Origin-checked internal Lumen WS relay, PCM16 capture/재생·barge interruption·화면 자막을 사용한다. Provider key와 Lumen connect token은 browser에 노출하지 않고 scope 전환/로그아웃에서 microphone/socket/audio buffer를 정리한다. Synthetic WS, MariaDB/Redis, BFF/UI tests는 수행했지만 live provider inference와 브라우저 visual acceptance는 미검증이다.
- **관리자 하이퍼바이저 호스트 운영** — 호스트의 생존 상태와 Nova `nova-compute` 스케줄링 상태를 분리 표시하고 사유를 입력한 enable/disable을 제공한다. `up/disabled` 호스트의 전체 인스턴스 live/cold migration과 `down` 호스트의 펜싱 확인 후 evacuation은 각각 별도 확인 작업으로 제공한다. 모든 프로젝트의 VM을 페이지 끝까지 조회하고 요청·실패·건너뜀을 VM별로 표시하며, 비동기 요청을 완료로 표시하거나 `forced_down`을 자동 설정하지 않는다. 실제 운영 호스트 상태 변경·이주 성공은 아직 검증하지 않았다.
- **관리자 메타데이터 검토 후 개별 컴퓨트 등록 제거** — 호스트별 서비스 갱신 시각·현재/마지막 관측 uptime·현재/보존 인스턴스·이주·Placement root/child 할당을 점검하고, 실제 nova-compute 중지 확인·정확한 호스트명·사유를 입력한 5분·1회용 승인만 허용한다. 공유 host lease 아래 fresh 재점검과 metadata fingerprint 일치 후 Nova compute service 등록만 삭제하며, VM·스토리지·물리 장비·다른 서비스는 삭제하지 않는다. 현재/soft-deleted 서버·미완료 이주·할당·불확실한 조회는 차단하고 204 접수와 잔여 등록 검증 완료를 구분한다. Synthetic auth/Nova/Placement/Redis의 실제 로컬 HTTP와 Chromium에서 차단·메타데이터 변경·미검증/완료·390–1440px 화면을 검증했다. 실제 운영 프로세스 중지·cloud 삭제·배포는 수행하지 않았다.
- **오디오 Studio 구간 타임스탬프 전사** — 실행 가능한 direct OpenAI `whisper-1` 모델이 capability로 광고할 때만 Lumen native STT에 `timestamp_granularities: ["segment"]`를 요청하고, provider가 반환한 시작·종료 시각만 구간 표와 TXT·SRT 다운로드로 제공한다. 지원하지 않는 모델은 사유를 표시하고 TXT만 내보내며, 요청한 구간이 빠진 응답은 추정하지 않고 실패로 처리한다. 대응 Lumen native timing 구현이 필요하다. 합성 API fixture를 쓴 실제 브라우저 검증이며 실제 provider 전사는 검증하지 않았다.

### Changed
- **VM 이미지 태그 이름 공간 확보** — 해시는 알고리즘·suffix 없이 앞 8자리만 보이고 전체 알고리즘·값은 title·aria-label로 유지한다. 해시·시각·용량 열을 72/144/64px, 열 간격을 8px로 좁혀 태그 이름이 남은 폭을 사용한다. 이름 셀 전체에 전체 태그의 native title을 제공하고 비활성 행의 선택 불가 사유도 유지한다. 기존 catalog의 SHA·UUID와 실제 UUID 선택은 바꾸지 않는다.
  - 검증: 관련 회귀 23+1개, 실제 Chromium의 네 언어 × light/dark appearance × 390/768/1440px 24조건에서 44px 행·열 정렬·메타데이터/페이지 넘침 없음, 동일 8자리 해시 prefix의 UUID 구분·선택/이전 이동과 native 지역 wheel 스크롤을 확인했다. 초기 불완전 quota fixture는 완성한 뒤 새 direct-route 네 언어 smoke에서 page error 없이 확인했다. Native title·접근성 설명·실제 hover를 검증했으며 OS tooltip 픽셀은 페이지 screenshot에 포함되지 않는다. 두 exercised component의 SHA-256은 현재 작업 트리와 일치한다. 전체 typecheck/gate·운영 배포·OpenStack VM 생성은 수행하지 않았다.
- **VM 이미지별 inline 태그 검색·행 목록** — 이미지 이름 카드를 그 자리에서 펼쳐 바로 아래의 태그 이름 검색과 `태그 이름 / 해시값 / 업로드 시각 / 용량` 단일 행 목록을 제공한다. 공백·대소문자를 무시한 검색, 빈 결과와 선택한 태그 요약을 표시하고 다른 카드를 열면 검색을 초기화한다. 좁은 화면도 두 열 카드 대신 목록 안 가로 스크롤을 사용한다. 전체 SHA는 title·접근성 이름으로 유지하고 초 단위 업로드 시각을 표시하며 UUID는 생성 선택 행에서만 숨긴다. Current 업로드·inactive 차단·선택 보존·기존 catalog의 SHA/UUID·자동 다음 단계는 유지한다.
  - 검증: 관련 chooser/card 23개와 이전 업로드 SHA-512·UUID 1개 회귀, i18n 검사 0 errors/0 warnings 통과. 실제 `VmCreatePanel`·native HTTP 합성 fixture의 Chromium에서 검색·빈 결과·전환/접기·선택/이전 복귀와 네 언어 × light/dark × 390/768/1440px의 24개 조건을 확인했다. 태그 13개 행의 열 정렬·페이지 가로 넘침은 0px이며 좁은 목록의 키보드 가로 스크롤도 확인했다. 기존 trust-count 테스트의 SPAN 구현 predicate 중복 매칭 실패는 변경하지 않았고 전체 typecheck/gate·운영 배포·OpenStack VM 생성은 수행하지 않았다.
  - Scoped staged architecture guard도 통과했고 실제 index·공유 review block은 보존했다. 전체 `i18n:scan`은 983파일/3,619줄의 hard-coded Korean으로 실패했다(이번 두 runtime component의 지적은 없음). 전역 localization debt는 이 변경에서 수정하지 않았다.
- **네 서비스 운영 배포 (2026-10-05)** — 사용자 선택에 따라 Palimpsest를 제외하고 Afterglow1.30.1·Lumen0.6.2·Drover0.3.1·Waygate0.3.1의 정식 release digest를 DMSLab에 배포했다. 서비스별 MariaDB와 Lumen PostgreSQL을 백업한 뒤 격리 restore로 검증했다. 표준 `genconfig`·`pull`·`reconfigure -i multimode --tags afterglow,lumen,drover,waygate`와 Waygate migration용 `upgrade --tags waygate`가 모두 성공했다. 이 과정에서 Lumen021·Waygate004 migration이 적용됐다. 세 controller의 새 container, readiness, admin 로그인·로그아웃 경계와 실제 UI의 1.30.1 버전 표시를 확인했다. 공유 HAProxy·ProxySQL·Keepalived와 Palimpsest container는 재시작되지 않았다. 1.30.1에서 제거된 PNG branding 경로는 사용자 승인에 따라 SVG 경로로 바꿨다. 기존 Ceph backfill 경고와 C3 OpenSearch 장애는 이 범위 밖의 선행 문제로 남아 있다.
- **1.30.1 patch 게시와 배포 순서** — 완료된 현지화 branch를 최신 dev에 일반 통합하고 root/backend/frontend·Cloud Shell·Helm/Kolla의 버전을 일치시켰다. Exact dev `251052702e0dea454efdef4cf4562652cc563e9b`의 필수 CI 성공 뒤 불변 `v1.30.1` tag, 네 image의 actual version/latest digest·revision 및 Helm1.30.1 package bytes·version/appVersion을 검증했다. Hosted API/frontend/worker는 amd64, Cloud Shell은 amd64·arm64다. 필요한 operator package 준비 이후 요청한 `genconfig → pull → reconfigure -i multimode`를 실행하는 계약과 구분하며, Palimpsest 정식 발행·모든 운영 rollout은 명시적 보류다. 상세 게시 증거는 `openspec/changes/release-ecosystem-20261002/tasks.md`에 기록한다.
- **최신 dev 현지화 갱신** — `ff007edb6e4bf75f0c0a05107ca6340b593675ff`를 `i18n`에 일반 병합하여 공용 콘솔 탐색·랜딩 미리보기, VM 용량·보안 그룹 합집합, 채팅 모델·미디어 가격·SDK 안내·Studio, 관리자 프로젝트·그룹·ProxySQL 및 Palimpsest 패키지를 네 언어에 맞춘다. 용량 fail-closed·요청 fence·안정 ID·provider prompt·API 경계는 유지하고 날짜·숫자와 접근성 이름을 현재 언어에서 계산한다. Palimpsest 페이지 언어 전환은 페이지의 일회성 secret·초안을 폐기하며 전역 chrome은 유지한다. 초기 외국어 문구는 검수 전 초안이다.
- **Palimpsest Kolla endpoint 연결** — 명시적인 Hub public endpoint URL을 Afterglow의 생성된 `services.palimpsest_internal_url`에 반영하고, 형제 Hub 역할의 HAProxy hostname도 같은 URL에서 유도한다. 별도 BFF URL override와 URL 미지정 시 기존 운영자 TOML을 보존하며, 공개 노출 opt-in·HTTPS origin 검사·catalog fallback 금지를 유지한다. 실제 Ansible 렌더링 11개 조건과 amd64/arm64 HAProxy 컨테이너의 검증된 HTTPS host routing을 확인했다. 운영 배포나 구형 Hub의 package API 404 해결을 의미하지 않는다.
- **소비자 서비스 메뉴 순서** — Compute → 볼륨 → 네트워크 → File Storage → Palimpsest 순서로 배치하고 나머지 서비스의 상대 순서는 유지한다. 개요·사용량·활동·토폴로지, 관리자 메뉴, URL과 서비스/beta/mockup 노출 조건은 변경하지 않는다. 로컬 소스와 합성 identity/API fixture의 실제 Chromium에서 522×732 및 390·767·768·1023·1024·1440px 메뉴 순서·가로 넘침 없음과 네트워크·Palimpsest 이동 후 drawer 닫힘·현재 페이지 선택을 확인했다. 운영 배포·실제 OpenStack 인증·전체 gate는 수행하지 않았다.
- **Grafana 임베드 footer 스크롤 겹침 수정** — 공유 dashboard·solo panel URL에 공식 `hideLogo=1` kiosk 옵션을 추가해 `Powered by Grafana` footer가 넓은 화면·태블릿·가로모드에서 차트 위로 올라오는 문제를 제거한다. iframe 높이·시간 범위·필터·인증·CSP·Grafana 운영 설정은 유지한다. 실제 Afterglow Vite 화면과 live Grafana의 7개 반응형 크기·스크롤 0/150/300px 및 실제 solo panel에서 확인했으며 identity/context만 합성이다. 운영 배포는 하지 않았다.
- **현재 운영 버전 Kolla 재배포 준비** — wireguardserver의 floating operator 입력을 이미 실행 중인 게시 버전(Drover0.2.25/Lumen0.5.0/Waygate0.2.0/Palimpsest client0.2.3)에 고정하고 기존 Kolla21.0.1.dev53·일반 의존성은 유지했다. 공식 installer로 누락된 stock-site import를 복원해 표준 reconfigure가 다섯 역할을 포함하게 했으며, sync 이후 연결 검증·native loadbalancer 영향·genconfig mutation·복구와 인증/데이터 선행 조건을 문서화했다. 새 dev 후보 승격이나 실제 서비스 재시작은 아니다.
  - 검증: before/after 실제 canonical CLI dispatch,110installed package compatibility, 네 sibling prechecks17host changed0/unreachable0/failed0, READ ONLY current-image ledger3/3·3/3·20/20 및 drift0. Image/start/health/restart가 동일한 ecosystem container30개와 보호 operator config67파일·inventory를 보존했다. Afterglow Manila/operator 인증·full-stock storage 복구와 실제 genconfig/reconfigure acceptance는 미완료다.
- **Palimpsest 프로젝트 패키지 경계 문서화** — `/palimpsest/packages`의 프로젝트 비공개 inventory, `xl` 이상 short-digest 표/그 아래 카드, 상세·이력·인증 다운로드와 Hub `package_authority` 기반 불변 참조 복사를 명시한다. 명시적 namespace 등록은 `packages_write`, 키 발급·목록·폐기는 본인 소유에 한정하며 일회성 secret 폐기와 프로젝트 전환/늦은 응답 fence를 설명한다. Browser package BFF의 원본 JWT/session project·user 정확 일치와 Keystone token 보존(교환·rescope·세션 scope 재작성 없음), native `ppk_v1_` gateway의 경로 allowlist·자격 혼용 거부·streaming·no redirects·no-store를 분리한다. 두 package transport는 설정된 trusted internal Hub URL만 사용하고 누락은 503이며 catalog/admin discovery fallback이 없다. 읽기 쉬운 namespace의 Hub 운영자 UUID 바인딩과 public origin authority를 내부 URL과 구분한다.
- **공개 소개 페이지 기능 설명 모션** — 첫 화면은 짧은 두 줄 메시지와 직접 실행하는 `연구 환경 구성 미리보기`다. 미리보기는 콘솔 창 형태로 요청·정책 확인·자원 배정·재사용 패널이 단계마다 하나씩 바뀐다.
  - 요청 항목 확인 → 쿼터 막대가 요청량만큼 참 → 시나리오별 자원 생성(GPU VM과 네트워크·공유 데이터 연결, 클러스터 노드와 Pod 배치, 공유 공간과 mount 3개) → 레이어·템플릿·스냅샷 저장 순서다.
  - 대기 패널은 만들어질 객체를 점선으로 미리 보여준다. 이전의 흐린 등각 그림, 겹치던 클러스터 서버, `√`로 보이던 완료 표시를 없앴다.
  - 하나의 버튼으로 시작·일시정지·계속·다시 체험한다. 시나리오가 바뀌어도 높이가 같고, 실제 자원·API를 호출하지 않는 예시임을 표시한다.
  - 신청→배정→관측→재사용 스토리는 구성원·VM·네트워크·공유 데이터가 계속 유지되는 하나의 장면에서 단계별 상세(요청 항목, 쿼터, 지표·활동 기록, 불변 레이어 분기)만 겹침 없이 바뀐다. Desktop에서는 읽는 위치가 단계를 고르고, mobile/tablet/짧은 화면/모션 감소에서는 단계 버튼과 전체 설명을 제공한다.
  - 스크롤에 따른 이동·확대와 `gsap` 의존성은 제거했다.
  - 제품 화면 미리보기는 아이콘 확대 그림 대신 프로젝트 개요·클러스터·네트워크 토폴로지 콘솔 축약 화면을 보여준다. 기능 그림의 글자는 디자인 글꼴로 렌더링한다.
  - 기능 카드에서 해당 워크플로우 필터로 이동하며, touch 기기에는 밀어 올림 안내를 표시한다.
  - 검증
    - 전체 frontend 276 files/1,892 tests+실행 로그 9, Svelte check 2,130 files 0 errors/0 warnings, production build를 통과했다. `bun install --frozen-lockfile`을 포함한 arm64·amd64 frontend 이미지를 격리 Compose project(`127.0.0.1:3089`)에서 healthy로 실행해 같은 브라우저 smoke를 확인한 뒤 제거했다.
    - 삭제했던 공개 페이지 행동 테스트(건너뛰기 포커스, 모든 콘솔 목적지, brand·footer, raster 부재)와 landing AA 가드를 복원했다.
    - 실제 Chromium에서 전후를 같은 조건으로 녹화해 비교했다(`~/.gstack/projects/afterglow/designs/landing-motion-audit-20261002/compare-*.png`). 확인한 항목: 세 시나리오 단계 전이, 키보드 시작·정지·재개와 focus 유지, 양방향 scroll 단계, dark/light, reduced-motion, 320–1920px와 200% zoom 등가 화면의 가로 넘침 0·12px·44px.
    - 운영 배포·Firefox/Safari·backend gate는 수행하지 않았다.
- **플레이버 호스트 용량 세부 정보 관리자 전용** — 호스트별 VM 최대 CPU·RAM, 후보 호스트 수, NUMA·GPU 근접성 및 Nova snapshot 설명을 관리자 VM wizard에서만 표시한다. 소비자 화면은 관리자 계정으로 사용해도 세부 정보를 렌더링하지 않으며, 플레이버 규격·프로젝트 쿼터·생성 가능/불가·차단 사유와 갱신 기능을 유지한다. 기존 서버 용량 검증과 미확인 차단 계약은 바뀌지 않는다.
  - 검증: selector 14·instances target backend 377/frontend 100·전체 frontend 1,862 tests+로그 runner 9·Svelte check 0 errors/0 warnings 통과. 로컬 arm64 frontend 반영 후 합성 identity/API의 Chromium에서 소비자·관리자 및 관리자 계정의 소비자 모드, 선택·생성 불가 항목, 390–1440px 카드/행과 가로 넘침 0을 확인했다. amd64 이미지 빌드·실행도 확인했다. 실제 VM 생성·운영 배포는 하지 않았다.
- **인스턴스 적용된 허용 규칙 접기/펼치기** — `허용 규칙 (합집합)` 표시명을 `적용된 허용 규칙`으로 바꾸고 인바운드·아웃바운드 표를 기본 접힘으로 제공한다. 방향·인터페이스별로 독립 조작하며 포트 순서 변경에도 펼침 상태를 보존한다. 로딩·오류·누락 안내는 접혀 있어도 숨기지 않는다. 기존 규칙 계산·저장·polling·API 계약은 유지한다.
  - 검증: 관련 frontend 13 files/97 tests와 전체 Svelte check 2127 files/0 errors/0 warnings 통과. 합성 identity/API의 실제 Chromium에서 마우스·Enter/Space, 390·768·1440px 버튼·표와 dark/light·오류 표시를 확인했다. 운영 배포·실제 Neutron 검증은 하지 않았다.
- **콘솔 서비스 메뉴 아이콘 rail** — 세부 사이드바는 사라지거나 프로젝트 오른쪽에 복원 버튼을 만들지 않고 56px 아이콘 rail로 접힌다. 최상단의 같은 버튼으로 펼치며 목적지별 SVG·tooltip·현재 선택·keyboard focus·프로젝트·모드를 유지한다. Workspace·panel·dock은 240px/56px/0 경계를 공유한다. Header 열기/drawer 닫기와 로고를 정렬하고, 중복 현재 페이지/전체 메뉴 항목을 제거했다. 토폴로지는 활동 바로 아래로, 프로젝트 설정은 기존 프로젝트 popup으로 한정한다.
  - 검증: 최종 arm64 canonical frontend(`sha256:bac03fad…`, env/mount/group 보존)와 amd64 build의 container 안 `linux/x64` `/health` 200을 확인했다. Backend의 Keystone `172.30.0.253:5000` 연결 timeout으로 재로그인이 불가해, 최종 build는 내장 튜토리얼·관리자 미리보기의 Chromium에서 검증했다. User/admin 14개 폭에서 56px rail·44px 목적지·focus·Enter/Space를 확인했다. 800×300에서는 전역 scrollbar 세로 스크롤과 가로 넘침 0, rail 이동 시 상태 유지, 240/56/0 panel 경계와 저장 폭 보존을 확인했다. 실제 인증 admin 확인은 scrollbar 수정 전 build의 1440px 기본 동작까지다. Navigation 66 tests, Svelte check 0 errors, backend 3453·contract 133·functional 28은 통과했다. 동시 작업의 landing typography 2 tests와 Palimpsest packages backend Ruff check 실패로 gate는 실패다. 운영 배포는 하지 않았다.
- **콘솔 전역 메뉴·서비스 사이드바 분리** — 전체 폭 header에서 로고 옆 세로선·Admin badge·페이지 경로를 제거한다. 모든 화면의 햄버거는 전체 메뉴 drawer를 열고, 세부 페이지는 소속 서비스 항목과 페이지 이름을 왼쪽 상단에 표시한다. Sidebar 숨김·복원이 workspace와 panel/dock 경계를 함께 바꾸며 모바일은 drawer 상단에 페이지 문맥을 표시한다. 기존 목적지·서비스/beta/권한·프로젝트·모드·중앙 검색·Cloud Shell 승인 조건을 보존한다. 숨겨진 responsive footer의 Tab 대상과 tablet panel 경계 회귀도 수정했다.
  - 검증: 실제 인증된 user/admin의 320–1920px·dark/light, direct/nested route, modal focus·dismissal, sidebar 숨김·복원, 실제 volume 검색·프로젝트 popup을 확인했다. 800px panel 경계와 저장 선호 폭 보존, non-session dock CSS geometry, 승인 취소 ticket POST 0, arm64/amd64 build·runtime와 Compose env/mount 보존을 확인했다. 전체 unit/contract/functional tests와 타입검사는 통과했지만, 수정하지 않은 backend 3개 파일의 Ruff format check로 `test:gate`는 실패했다. Cloud Shell 생성·운영 배포는 하지 않았다.
- **콘솔 헤더 배치** — Cloud Shell을 우측 기존 프로젝트 선택 자리로, 프로젝트 선택을 좌상단 로고 오른쪽으로 옮겼다. 리소스 검색은 사이드바를 포함한 전체 화면 중앙에 고정하며 좁은 desktop에서 폭을 줄인다. 프로젝트 이름은 아이콘을 유지한 채 말줄임하고 기존 서비스 capability·desktop-only·승인 조건과 mobile/tablet 진입점은 유지한다.
  - 검증: 실제 인증된 user/admin Chromium의 320–1920px 범위와 breakpoint 경계에서 중앙 정렬·비중첩·48px header를 확인했다. 프로젝트 dropdown·실제 볼륨 검색·Cloud Shell 승인 취소(ticket POST 0), dark/light와 arm64/amd64 이미지 빌드·runtime 실행, 로컬 Compose healthy·env/mount 보존을 확인했다. Cloud Shell 생성 재시도·운영 배포는 하지 않았다.
- **관리자 메뉴 기능별 재분류** — 별도 서비스 그룹을 제거한다. Drover·클러스터 템플릿은 컨테이너, Lumen·채팅 통계·사용자 쿼터·모델 설정·도구 설정은 Lumen, Waygate는 네트워크에 배치하고 Palimpsest는 독립 최상위 링크로 제공한다. 모바일 드로어와 명령 팔레트도 같은 분류를 쓰며 기존 URL·서비스 표시 조건·권한·사용자 메뉴는 유지한다. 탐색 회귀 38개와 Svelte 검사가 통과했고 실제 컴포넌트의 합성 인증/route store Chromium에서 390–1440px 화면과 이동을 확인했다. 운영 배포는 하지 않았다.
- **VM 생성용 동일 호스트 용량 선택** — 고정 flavor 규격은 유지하고, VM 생성 wizard에서만(`capacity=create`) 프로젝트 쿼터와 같은 eligible compute의 CPU·RAM·GPU 교집합으로 선택을 제한한다. 표시값은 한 호스트에서 VM 하나가 받을 수 있는 최대치(`min(잔여, max_unit)`)다. 예를 들어 VCPU 24×ratio 2.0 호스트는 36이 남아도 VM 하나는 24까지다. 물리 코어를 임의로 절반 계산하지 않는다. 사용자·관리자 목록과 sync/SSE 제출은 같은 판정을 쓰며, 확인된 부족은 409, 용량을 확인하지 못하면 flavor 종류와 무관하게 503으로 mutation 전에 차단한다.
  - 미확인 용량은 GPU 여부와 무관하게 `호스트 용량 확인 불가`로 생성할 수 없다. 운영자 인증·Placement 장애나 기본 compute AZ 정책(`nova.default_compute_availability_zone`) 누락 동안에는 wizard·API로 VM을 생성할 수 없다. 로컬 DMSLAB은 이 정책이 비어 있어 CPU flavor 21개가 모두 `호스트 용량 미확인`으로 선택 가능했다. 그중 어떤 호스트에도 들어가지 않는 `cpu.16c_128g`도 있었다. 기본 `/api/v1/flavors`는 쿼터만 판정하므로 K3s·Drover 선택지는 바뀌지 않는다.
  - 단일 NUMA 셀 flavor(`hw:numa_nodes=1`, `hw:mem_page_size=small|any`)는 호스트 합계로 판정한다. 합계 부족은 차단하고 합계 적합은 허용한다. `NUMA 셀·GPU 근접성 미확인 · Nova 최종 확인` 진단은 관리자 VM wizard에서만 표시하고, 소비자 화면은 선택 가능 여부만 반영한다. 다중 셀·hugepage pool 정책은 `확인 불가`다.
  - `capabilities:cpu_info:*`를 hypervisor 정보로 판정한다. alias 없이 이름만 등록된 GPU HDMI audio function을 `<chip>-audio` flavor alias에 매핑하고, GA104/GA106 audio 기본 항목을 추가해 GPU inventory에서 GPU로 세지 않는다.
  - 운영자 세션을 재사용한다. 명시적 요청은 5초 timeout·재시도 없이 내부 15초 deadline을 사용하고 caller 대기는 20초로 제한한다. Placement는 flavor shape마다 한 번 조회하고 목록은 10초 single-flight snapshot을 공유한다. 실패 shape를 캐시해 조회와 traceback 반복을 막는다.
  - 운영 읽기 전용 전체 79 flavor 측정: 27.0초 → cold 4.4초. 일반 프로젝트의 가시 catalog 재구성 후 fresh 6회 중앙값은 private-heavy 목록 2.90초·단일 GPU admission 0.45초, public-only 목록 0.77초다. TTL 내 warm은 HTTP 0회이며 15초 폴링의 steady 지연은 아니다. 목록·쿼터 endpoint 전체 지연이나 p95 검증으로 확대하지 않는다. 미확인 flavor는 76개에서 6개(Placement에 없는 GTX TITAN X)로 줄었다.
  - Wizard는 자동 갱신 중에도 선택과 Next를 잠그지 않는다. 테스트는 선택 후 실제 2단계로 돌아가 Next 가능 상태를 확인한다. 수동·제출 직전 확인과 늦은 응답 fence는 유지한다. CPU-only 부족 문구는 GPU를 포함하지 않으며 카드/행·선택 경고·상세에 같은 구분을 적용한다.
  - 운영 flavor/설정 변경, GPU VM 생성, 배포는 하지 않았다.
- **Lumen 외부 CLI 연결 안내** — API 키 설정에서 Lumen compat discovery의 공개 주소로 Codex Responses와 Claude Code Anthropic API 설정을 생성한다. 일반 Lumen API 키 전체 값은 셸의 숨김 입력으로 받고 복사되는 설정·명령에 포함하지 않으며, 활성 공개 모델 ID와 중복 ID의 provider 선택만 별도로 안내한다. 원격 Claude Code의 실제 text/Bash tool 연속 실행은 확인했지만 이 UI의 운영 배포·사용자 브라우저 연결 성공으로 대체하지 않는다.
- **볼륨·DB 백업 사용자 동선 상시 노출** — 기존 Cinder 볼륨 백업과 Trove DB 백업의 목록·생성·복원·자동 백업을 브라우저별 베타 설정에서 분리했다. 예전 `false` 값이 남아도 탐색 메뉴와 직접 경로에서 사용할 수 있으며 볼륨 백업 목록은 프로젝트 전환 시 늦은 응답을 폐기한다. File Storage는 별개다. 운영 Manila의 실험적 share-backup API는 확인했으나 독립 백업 저장소·데이터 노드 mount 설정이 없어 실제 복원이 가능한 백업 기능은 아직 제공하지 않는다. 스냅샷은 백업으로 표시하지 않는다.
- **볼륨 상세 작업 메뉴 일치** — 목록 패널과 단독 볼륨 상세에서 목록과 같은 상태·관리자 조건으로 VM 부팅, 확장, 스냅샷, 백업, 이전 및 강제 삭제를 연다. 기존 모달과 VM 마법사를 사용하며 성공한 변경 뒤 열린 상세·목록을 갱신한다. 연결된 볼륨의 일반 삭제는 차단한다.
- **이미지·오디오 Studio 화면 재구성** — 이미지 Studio는 중앙 프롬프트 입력창, capability 기반 옵션 행, 첨부·단일 제출 작업 행과 로컬 원본 스타일 썸네일을 제공한다. 스타일은 제출 프롬프트 끝의 보이는 지시문으로만 전달한다. 오디오 Studio는 `텍스트 → 음성`/`음성 → 텍스트` 탭, 모델 capability의 목소리·형식 선택, 생성 음성 재생·다운로드, 업로드 원본 미리듣기를 제공하고 상단 경로를 `LUMEN / 오디오`로 표시한다. 모델 준비·가격 확인, 프로젝트 범위, idempotency, 취소·기록과 검사된 asset 경로는 유지하며 비디오 생성은 추가하지 않았다.
- **이미지 Studio 자동 요청** — 수동 생성/수정 선택을 제거하고 `이미지 만들기`로 통합했다. 첨부가 없으면 생성 API, 첨부가 있으면 이미지와 프롬프트를 입력 이미지 API로 보내 참고 생성/수정을 모델이 처리한다. 업로드 실패·모델 입력 거부 후 첨부를 보존하고 이미지 없는 생성으로 자동 재시도하지 않으며, 명시적 제거만 text-to-image로 전환한다. 직접 API의 명시적인 생성/편집·인가·과금 계약은 변경하지 않았다. 로컬 Compose frontend 및 합성 Chromium 요청·결과·오류·dark/light 반응형을 검증했지만 실제 provider 추론·품질과 운영 배포는 포함하지 않는다.
- **기본 브랜딩 SVG 전환·여백 보정** — 로그인·랜딩·사용자/관리자 sidebar·favicon과 frontend/backend/setup/Kubernetes/Helm/Kolla 기본값을 supplied SVG로 교체했다. Wordmark는 bundled Pretendard Latin outline으로 고정하고 실제 도형의 좌우·상하 여백을 36으로 맞췄다. 로그인은 비율·중앙 정렬을 유지하고 앱 테마에 맞는 글자 색을 표시한다. 업로드된 raster 로고와 custom 설정·reset 우선순위, third-party 로고는 유지하며 구형 bundled PNG/ICO·RingMark·전용 gradient는 제거했다. 구형 경로를 명시한 외부 설정은 새 이미지와 함께 이관해야 한다.
  - 검증: Chromium 반응형·앱/OS 반대 dark/light scheme·관리자 합성 upload/reset 확인, 현행 로컬 Compose backend/frontend healthy와 실제 public config·로그인·랜딩·favicon decode 확인, SVG source/image SHA 일치, arm64·amd64 빌드/실행 및 `test:all` 통과. 운영 배포, live 관리자 인증/업로드 브라우저 검증, Firefox/Safari는 포함하지 않는다.
- **Cloud Shell 전용 프로젝트 기본 네트워크·보안 그룹·public endpoint** — `interface` 기본값을 `public`으로 바꿨다. `network_id`를 비우면 전용 Cloud Shell 프로젝트의 DB default → 관리자 지정 외부망을 쓰는 자동 생성 → 자동 생성 비활성 시 shared 정책 순서로 외부 연결 가능한 네트워크를 선택한다. `security_group` 기본값은 전용 프로젝트의 `default` 그룹이며 ID 우선·이름 차선으로 하나의 exact ID를 확정하고 기존 규칙을 유지한다(egress-only 아님). 다른 프로젝트 소유·모호한 그룹·외부 연결 없는 네트워크는 홈 생성 전에 거부한다. Backend·예시·K8s generator/Helm·Kolla precheck가 같은 계약을 렌더하며, Kolla precheck는 그룹을 전용 프로젝트 안에서만 찾고 ingress-free 검사를 제거했다.
  - 검증: 실제 DMSLab cloud_shell 프로젝트에서 `Default` 네트워크·라우터 자동 생성과 default SG 확정을 확인했다. 로컬 Compose backend/frontend/notion-worker 재생성 뒤 실제 public capability와 desktop trigger·승인·취소·1023px 숨김을 Chromium으로 확인했다(인증 API만 합성). amd64 빌드를 확인했고 운영 배포는 하지 않았다.

### Fixed
- **VM 생성 선택·쿼터·진행 시간·SSH 정보** — 이미지를 이름별로 묶고 태그를 고르게 하며 최신 업로드를 먼저 표시한다. 일반 선택 카드의 active·raw·SHA 부가 정보는 없애고 과거/누락 선택 경고는 유지한다. VM·vCPU·RAM·DISK의 기존 할당량과 이번 VM 추가량을 별도 색·범례로 구분하며 DISK는 선택한 새 부트 볼륨 크기(기존 볼륨 재사용은 0GB)를 반영한다. 동일 최근 GitHub ID를 다시 눌러도 검증 상태를 보존한다. 배포 전체·활성 단계 시간은 SSE가 멈춰도 증가하고 완료 단계의 소요 시간은 고정한다. 성공은 사용자/관리자 인스턴스 목록으로 이동한다. 사용자 sync/SSE·관리자 SSE·squashfs 생성의 canonical GitHub SSH login을 Nova metadata에 남기고 기본 정보에 `@login`을 표시하며 기존 키페어와 미기록 VM은 추정하지 않는다. 좁은 쿼터 수치·긴 SSH ID는 셀 안에서 줄바꿈한다.
  - 검증: backend focused23·instances domain549, frontend focused6파일71개 및 i18n0 errors/warnings. 실제 FastAPI HTTP 생성/projection과 native HTTP fixture의 Chromium에서 반복 GitHub 선택·무이벤트 clock·단계 시간 고정·사용자 목록 navigation·GitHub/keypair 표시·80GB disk 추가량·390–1440px × light/dark를 확인했다. identity/GitHub/OpenStack persistence는 합성이고 실제 VM 생성·운영 배포는 하지 않았다. 별도 motion 문구 검사2개와 무관한 Svelte check29개 오류는 그대로 남아 있으며 전체 gate 통과로 기록하지 않는다.
- **Notion worker 정상 종료** — Docker PID 1에서 SIGTERM을 무시해 stop timeout 뒤 강제 종료(exit137)되던 오류를 수정했다. 기존 Waygate의 signal runner 패턴으로 SIGTERM/SIGINT를 task cancellation에 연결하고 스케줄러·DB engine을 정리한다. 초기 대기·동기화 주기와 fail-closed 정책은 유지한다. Canonical arm64·amd64 이미지의 기본 CMD에서 첫 fail-closed 사이클 뒤 SIGTERM과 초기 대기 중 SIGTERM/SIGINT가 모두 exit0·0.4초 미만으로 종료했다. 외부 Notion/OpenStack 동기화나 운영 rollout 성공으로 해석하지 않는다.
- **언어 변경 중 live 터미널 보존** — dashboard/admin 페이지의 locale key가 열린 컨테이너 터미널·k3s 셸을 파괴해 socket과 scrollback을 잃던 회귀를 수정했다. 터미널 host 네 경로는 route key로 수명을 유지하며 일반 페이지의 locale remount와 auth/project 경계는 바꾸지 않는다. 실제 Chromium·xterm·격리 loopback WebSocket에서 네 언어의 접근성 이름 갱신, 같은 세션·버퍼·입출력 유지와 정상 navigation cleanup을 확인했다. 합성 identity/transport 검증이며 live Keystone·Zun·Kubernetes acceptance는 아니다.
- **Kolla 비대칭 controller 이미지 선택** — 세 Palimpsest API와 한 worker처럼 controller별 활성 component가 다른 구성을 동일 flag 검사로 거부하던 오류를 수정했다. 활성 published-mode 서비스 consumer만 합집합에 참여하며 각 host의 effective image/ref·namespace/tag와 later-only rollback pin을 보존한다. 상충 입력은 registry·credential 접근 전에 거부하고 locally enabled consumer에만 frozen digest를 전달한다. 실제 Kolla CLI에서 수정 전 12개 새 소비자 회귀가 실패했고 최종 contract26·resolver11·native runtime41이 통과했다. Serial·`--limit`·channel 이동·extra-var·source/disabled 경계는 유지하며 운영 genconfig/pull/reconfigure 증거는 아니다.
- **프로젝트 리소스 표의 텍스트 겹침 수정** — 공용 `UsageBar`의 기본 폭을 CSS `components` layer에 두어 호출자의 `w-14`가 적용되도록 복구했다. 관리자 표의 VM·CPU 등 열 간격을 확보하고 큰 수치는 셀 안에서 줄바꿈한다. 실제 Chromium의 390–1440px·light/dark·reduced-motion, 큰 수치·무제한 쿼터, 모바일 가로 스크롤·프로젝트 선택 및 공용 쿼터/용량 막대·클러스터 미리보기에서 겹침 없음을 확인했다. 합성 API fixture의 UI 검증이며 운영 배포는 하지 않았다.
- **모델 텍스트 단가의 단방향 저장 복구** — 이미지·TTS·STT·실시간 음성 및 기존 text-kind 모델에서 텍스트 입력·출력 가격을 각각 등록·수정·해제한다. 변경된 항목만 PATCH하고 빈 값·명시적 0을 구분하며 다른 방향·캐시·미디어 단가와 미변경 models.dev metadata를 보존한다. 대응 Lumen 관리자 schema·repository 수정이 필요하고 실제 실행에 필요한 가격·capability 검증은 유지한다. 실제 Chromium UI→격리 Lumen HTTP→SQLite에서 종류별 저장/재열기, null 해제·0·단방향 신규 등록·no-op 및 390px modal을 확인했다. 인증은 합성이고 유료 provider 호출·운영 배포는 수행하지 않았다.
- **Native Kolla tagged reconfigure 누락 복구** — Kolla 재설치로 stock `site.yml`의 custom import가 사라져 exit0·72stock plays만 반환하던 운영 경로를 공식 installer로 복구했다. 정확한 `--tag afterglow,lumen,drover,palimpsest,waygat` 입력이 다섯 서비스와 Waygate의 image preparation·role·HAProxy 경로를 선택하도록 explicit tag를 추가한다. Wrapper와 입력 수정은 필요 없고 기존 `waygate` 선택·서비스 격리는 유지한다.
  - 검증: exact-tag 두 native CLI/Ansible consumer 회귀가 수정 전 실패·수정 후 통과했고 관련 contract/runtime53개가 통과했다. 실제 operator의 정확한 명령에 `--list-tasks`를 추가해 다섯 custom 역할·Waygate HAProxy 선택을 확인했고 보호 설정7파일의 hash가 동일했다. 패키지·image pin·lock·credential·서비스 상태를 승격하거나 실제 production reconfigure를 실행한 결과는 아니다.
- **Mermaid SVG label 보존** — Mermaid의 root `htmlLabels: false`로 native SVG text를 사용해 기존 SVG-only sanitizer가 HTML label을 제거하던 결함을 수정한다. `securityLevel: strict`, `foreignObject`·event-handler 차단을 완화하지 않는다. Baseline와 dependency-patched compiled frontend의 Chromium에서 빈 label을 재현했으며 provider/API 계약은 바꾸지 않는다.
- **Inherited dependency 보안 갱신** — Backend에 PyJWT2.15.0·AnyIO4.14.2·urllib32.8.0·AsyncSSH2.24.0·pypdf6.19.0의 patched floor/lock을 요구한다. Frontend는 devalue5.9.3·DOMPurify3.4.16·smol-toml1.7.1·Vitest/coverage4.1.11부터 사용하며 Bun·npm graph와 root version을 일치시킨다. OpenStack CLI와 Kolla operator urllib3도2.8.0 floor를 적용하되 기존 service/Kolla source pin·운영 환경을 바꾸지 않는다. 단일HS256·TLS verify/CA·project/endpoint·markdown sanitizer 경계는 유지하고 unrelated dependency를 일괄 upgrade하지 않는다.
- **Palimpsest native 인증 경계** — 일반 JWT Hub catch-all의 native project/key/cache 진입을 token exchange·rescope 전에 차단하고 기존 legacy family·export ticket은 유지한다. Package key의 단일 project assertion을 Hub로 그대로 전달하고 중복은 거부한다. Native TLS는 설정된 CA로 검증하며 OpenStack insecure 설정으로 끄지 않고 초기화·transport 오류를 안전한 503으로 처리한다.
- **Mutation 이후 cache freshness** — 같은 프로세스·event loop의 invalidate는 이전 single-flight chain의 합류·재저장·삭제 권한을 fence하여 관리자 project CRUD 뒤 이전 inventory가 다시 cache되는 경합을 막는다. 기존 origin 호출자는 취소하지 않으며 분산 worker/direct writer의 일관성까지 보장하지 않는다.
- **프로젝트 전환 수명** — 공유 전환 상태로 drawer remount 후 동시 rescope를 막고, 로그아웃·identity 전환을 거친 이전 응답이 새 로그인에 적용되지 않게 한다. 동일 identity JWT refresh는 허용한다. 사용자 tutorial에는 fixture가 없는 native Palimpsest 메뉴를 노출하지 않는다.
- **Nova 용량 투영 경계** — PCI count를 numbered-group 한도 16과 list 할당 전에 비교하여 과도한 메모리 할당을 막고 aggregate의 쉼표 구분 metadata를 Nova와 같은 후보 값으로 비교한다.
- **Lumen 채팅 실패 진단** — 대시보드 모델 목록 실패에 HTTP 상태를, 채팅 접수 실패에 HTTP 상태와 제한된 안전 detail을, 접수 후 durable 실행 실패에 오류 코드·안전 메시지·run ID를 표시한다. API-key 기반 Codex Responses 성공과 Keystone native run 성공은 별개로 취급하며 운영 OpenAI provider 추론은 독립 검증한다.
- **볼륨 상세 일관성 및 이름 변경** — 볼륨 목록 작업 메뉴와 상세 화면에서 소유 볼륨의 이름을 변경한다(`in-use` 포함). 목록 패널과 전체화면 상세가 동일한 컴포넌트·데이터·작업을 사용하고, 연결된 인스턴스의 프로젝트별 실제 이름과 UUID를 표시한다. 이름 조회 실패는 명시적 UUID 대체로 남기고 폴링 오류에는 이미 표시한 볼륨 정보를 유지한다. 실제 운영 Cinder 이름 변경은 수행하지 않았다.
- **Waygate 목록 폴링 및 클라이언트 발급** — 서버·클라이언트·연결/프로젝트 네트워크 조회가 반복될 때 이미 표시한 목록을 지우지 않고 ID별 실제 변경분만 반영한다. 빈 목록·오류 후 재시도·수동 갱신에서도 초기 skeleton으로 되돌아가지 않으며 트래픽의 보고 지연 판정과 프로젝트/서버 격리는 유지한다. 클라이언트 발급 POST에서 상속 플래그를 생략해 이를 거부하는 기존 배포 API의 `422`를 방지하고, DNS·keepalive 명시 override는 보존한다. 기존 서비스의 동적 상속 및 PATCH 호환은 배포 버전 확인이 필요하다.
- **Studio 오디오 재생 차단** — 프런트엔드 CSP에 `media-src`가 없어 `default-src 'self'`가 생성 음성과 선택한 원본의 object URL 재생을 막던 문제를 `media-src 'self' blob:`으로 수정했다. 원격 미디어 origin은 허용하지 않는다.
- **Cloud Shell Zun 세션 생성·정리 호환** — Cloud Shell Zun 호출이 microversion header 없이 1.1로 처리되어 list command·typed mounts·`tty`·`auto_remove`가 거부되고, 명시적 `privileged: false`가 Zun 기본 policy(전원 거부)에 걸려 세션 생성이 항상 실패했다. `OpenStack-API-Version: container 1.36` 고정과 `privileged` 필드 생략으로 수정했다. 정리는 admin 전용 force delete 대신 owner 권한의 `stop=true` 삭제를 사용한다. keystoneauth가 404/409를 먼저 예외로 바꿔 삭제 확인이 항상 실패하고 lease가 남던 문제도 `raise_exc=False` 상태 매핑으로 고쳤다. 일반 Containers UI의 Zun 호출은 기존 1.1 계약을 유지한다.
  - 검증: 실제 Zun에서 member 권한의 container create 수락과 `stop=true` 삭제, 없는 UUID의 GET→`None`·DELETE→`ZunResourceNotFound` 매핑을 확인했다. 새 stock-Zun 계약 테스트는 수정 전 코드에서 406, `raise_exc` 수정 전 코드에서 404로 실패한다. 검증 컨테이너는 zun-compute의 Cinder RBD `mkfs -t ext4` 실패로 Error가 되어 shell attach·bootstrap은 검증하지 못했다.

## [1.29.0] - 2026-09-28

### Added
- **보안 그룹 쿼터·사용 현황·규칙 편집 동선** — 사용자 화면에서 현재 프로젝트의 그룹 및 규칙 허용량·사용량과 보안 그룹을 사용하는 인스턴스를 표시한다. 각 규칙의 IPv4/IPv6을 별도 열로 확인하고, 규칙은 표 안에서 CIDR 또는 같은 프로젝트의 보안 그룹을 대상으로 추가한다. 비워 둔 원격 IP에는 IP 버전별 전체 대역, 끝 포트에는 시작 포트를 적용한다. 직접 수정할 수 없는 Neutron 규칙은 기존 설정을 복사해 명시적으로 제거·재생성하며 그 사이 정책 변경을 안내한다.
- **관리자 프로젝트별 전체 리소스 쿼터** — 기존 인스턴스·vCPU·RAM·볼륨·용량 및 GPU 정책을 유지하면서 Cinder 스냅샷, Neutron 네트워크·서브넷·포트·라우터·Floating IP·보안 그룹/규칙, 활성화된 Manila 공유·용량·스냅샷·공유 네트워크·그룹/그룹 스냅샷 한도를 조회·조정한다. Nova 추가 쿼터도 제공되는 경우 표시한다. 서비스별로 변경 항목만 저장하고 누락된 사용량·미지원 필드를 0 한도로 오인하지 않는다. 멀티서비스 API 일부 실패는 부분 성공으로 표시한다.
- **관리자 이벤트 뷰어** — 기존 활동 이력을 시스템 관리자 전용 전역 타임라인·상세·필터 및 서비스·프로젝트·페이지·액션별 실패 집계로 조회한다. 인증된 변경 요청의 성공/실패와 Keystone/GitLab 로그인 성공을 기록하고, 선택적 RabbitMQ oslo.messaging 알림을 별도 출처로 영속 수집한다. 리소스 ID·요청 ID·사용자·프로젝트·에러를 함께 조사할 수 있지만 알림 발행이 꺼진 OpenStack 작업이나 수집 이전 기록까지 보장하지는 않는다.
- **관리자 서비스 탐색과 Waygate 작업 공간** — Drover·Lumen·Palimpsest·Waygate를 관리자 `서비스` 그룹과 검색 팔레트에 모으고 템플릿·채팅 설정 하위 경로를 유지한다. `/admin/waygate`는 사용자 Network의 `/dashboard/network/waygate`와 UI 기능을 공유하지만 관리자 문맥으로 표시한다. 두 화면 모두 프로젝트 미선택 시 요청하지 않으며 프로젝트 전환 후 이전 서버·클라이언트·첨부 네트워크·트래픽·다운로드 응답을 폐기한다.
- **Waygate 실시간 피어와 상속 설정** — 프로젝트 네트워크 이름과 UUID를 함께 표시하고, 피어 전용 끔/1/2/5/10/15/30/60초 자동 갱신을 기존 서버·네트워크 갱신과 분리한다. 수신 보고의 실제 간격·시각으로 지연과 미확인 상태를 구별하고 이전 프로젝트·서버의 늦은 응답을 버린다. 서버 DNS·PersistentKeepalive 기본값을 상속하는 클라이언트는 다운로드·QR·목록에서 변경을 동적으로 반영하며 DNS 생략과 keepalive 0을 명시 override로 유지한다. 기존 클라이언트의 키/PSK는 변경하지 않고 MTU는 클라이언트별로만 관리한다. 다운로드·QR·설정 아이콘과 활성화·삭제 동작은 좁은 화면에서도 같은 순서로 제공한다.
- **Palimpsest Dockerfile 전체 루트 빌드·SSH VM** — FROM만으로도 Glance의 부팅하지 않은 volume clone에서 전체 루트 squashfs를 생성한다. 후속 Dockerfile 명령은 child-first OverlayFS 변경분으로 봉인하고 실제 blob SHA-256 기반 계보만 재사용한다. 기존 `/usr` 부분 계보는 거부한다. GitHub commit context의 COPY/ADD를 지원하며 inline은 context 없이 빌드한다. URL 가져오기는 공인 DNS 응답에 연결을 고정하고 redirect마다 다시 검증한다. Builder가 Manila share에 원자적으로 남긴 token-bound manifest는 Nova console 유무와 무관하게 일회용 read-only SSH 검증 VM에서 모든 blob의 실제 바이트와 대조한 뒤에만 봉인한다. 소비 VM은 전용 Cinder upper의 initramfs root overlay로 재부팅한다. Nova console이 없어도 guest가 post-reboot overlay/SSH 상태를 확인한 뒤 `/run`에 기록한 token을 backend의 임시 Ed25519 SSH 키로 검사한다. SSH 검증 경로는 guest 키를 제거해야만 활성화되며 console 검증 경로는 키 제거를 시도한다. local private key는 성공/실패 모두 삭제한다. DMSLab OpenStack에서 실제 루트·명령 레이어 빌드, 캐시 재사용, SSH 소비 VM 생성과 재부팅 후 upper 영속성을 검증했으며 운영 배포는 별도다.

### Fixed
- **로컬 Lumen media migration 이력 복구** — 동일 SQL을 예전 `019-media-model-registry`로 적용한 DB는 정확한 파일명·SHA-256과 실제 media 열/JSON 제약을 검증한 뒤 canonical `020-media-model-registry` 이력만 추가한다. 기존 이력·모델·대화·볼륨은 유지하고, 미확인 duplicate column이나 이력/스키마 불일치는 계속 실패시킨다. 개발 Compose가 빌드하는 형제 Lumen 소스의 수정된 migration runner가 필요하다.
- **이미지·오디오 Studio 메뉴 노출** — 실제 사이드바의 AI 채팅 그룹에 기존 이미지 생성·편집과 TTS/STT 화면을 연결하고, 부모 Lumen 메뉴가 동시에 선택되는 표시를 제거했다. Chat 서비스 비활성화 시 세 항목 모두 숨긴다.
- **Palimpsest 재사용 루트 빌드·소비 복구** — cached SquashFS를 byte SHA-256 검증하며 builder 로컬 디스크에 복사하고 input NFS를 loop mount 전에 해제해 Manila share가 `device is busy`로 종료를 막지 않도록 했다. Import의 root→delta artifact ID 순서를 소비 계보 검사까지 유지하고 guest mount에서만 delta→root로 뒤집어 `FROM`+`RUN` 소비 VM이 거부되지 않게 했다.
- **Palimpsest SSH 소비 VM 부트 장치·루트 전환** — Glance 부트 이미지를 Nova BDM의 `image→local, boot_index=0`으로 명시하고, 별도 Cinder upper는 `volume→volume, boot_index=-1`로 유지해 Nova 400 부트 순서 거부를 수정했다. 첫 부팅 staging에서 `layer-identity-merge.py`에 소비자 루트 `/`를 전달해 cloud-init 생성 SSH 계정과 `/home/<user>` 소유권을 보존하고, initramfs `local-bottom`의 `prereqs` 인자 처리, `multi-user.target.wants/layer-{activate,health}.service` 링크 복사, `/boot`·`/boot/efi`만 남긴 overlay `/etc/fstab`으로 재부팅 후 루트 overlay 활성화를 완결했다.
- **Palimpsest 부모 Dockerfile 환경 상속·NFS 검증** — sealed 부모의 전체 root→delta 계보와 누적 ENV/WORKDIR를 자식 build 계획·RUN 실행으로 복원한다. 환경은 일반 SSH 비로그인 명령·대화형 로그인과 systemd 서비스에 전파하고, WORKDIR는 대화형 로그인 시작 위치로 사용한다. Manila가 반환한 첫 NFS export가 열리지 않아도 builder·read-only 검증 VM·전체 루트 소비 VM은 다른 export 위치를 유한한 제한 내에서 시도한다. 검증 VM은 console 결과와 무관하게 실제 blob 바이트를 대조한 뒤에만 봉인하며, 소비 VM은 digest 확인 후 NFS를 해제해 재부팅 시 Cinder blob만 사용한다.
- **Palimpsest 완료 작업의 VM 재실행** — 관리자 작업 기록에서 봉인된 Dockerfile job의 `import_id`로 새 VM을 만들 수 있다. 작업 당시의 root→delta artifact ID와 봉인·계보를 재검증하며 변경된 프로필 이름에서 최신 artifact를 다시 선택하지 않는다. 구형 임포트 작업은 계속 표시하지만 Dockerfile digest가 없어 지원하지 않는 VM 실행 버튼을 보여주지 않는다. 프로필 기반 기존 API는 유지한다.
- **Lumen 밝은 테마 작성창 대비** — 입력창·placeholder·포커스 경계·도구/첨부·비활성 전송 상태를 기존 surface/ink/line 토큰에 맞춰 밝은 테마에서 읽을 수 있게 조정한다. 어두운 테마의 색상 계약은 유지한다.
- **Drover 외부 provider 직접 연결** — 클러스터 생성의 내부 `Default` 자동 선택과 Tenant 네트워크 선택을 제거했다. 외부 provider만 명시 선택할 수 있으며 선택을 생략하면 Drover 관리자 기본 정책을 사용한다. 내부 NIC는 생성 후 추가하고 K3s 기본 네트워크와 분리한다.

## [1.28.0] - 2026-09-27

### Added
- **기간 사용량·다중 리소스 쿼터 예측** — vCPU·RAM·타입별 GPU의 최근 7일 할당 추세로 30일 예상 사용률과 한도 도달일을 표시한다. 블록 스토리지는 Cinder의 현재 사용량을 제공하고, 인스턴스별 사용 시간과 네트워크·스토리지·컴퓨트·선택적 Manila/Swift/Trove 현황을 추가했다.
- **관리자 이미지 repository 카탈로그와 검증** — 전체 marker 페이지를 모아 repository/tag 카드로 탐색하고 최신 업로드 기준으로 정렬한다. 기존 관리 작업은 desktop 표와 mobile/tablet 카드에 유지한다. DB 소유 승인 기록과 Glance 정체성·해시를 대조해 tag별 검증/미검증/조회 불가를 구분하며, 관리자 새 업로드 자동 승인과 명시적 승인·해제를 제공한다. 기존 public 이미지에는 검증을 소급 부여하지 않는다.
- **중복 이미지 tag의 현재·이전 업로드 구분** — 동일 repository/tag의 최신 생성 UUID를 현재로 표시하고 이전 업로드를 Glance SHA-512/256과 UUID로 조회·검색한다. 같은 해시도 별도 업로드로 보존하며, 필터나 업로드 진행 상태로 과거 이미지를 현재로 대체하지 않는다. VM 선택기는 현재 tag만 제시하고 비활성 대상 선택을 막는다. Glance 삭제 보호 상태를 목록에서 유지해 보호된 UUID에는 관리자 삭제 동작을 제공하지 않는다.
- **Palimpsest Dockerfile Glance FROM·실시간 검사** — `FROM`만으로 활성 Ubuntu Glance 이미지 이름/UUID 또는 버전별 유일한 이미지를 선택하고, 중복 버전 tag에는 복사 가능한 후보를 제시한다. 동일 이름은 최신 생성 이미지를 고르며 독립 `base_image_id` 입력은 제거했다. 이미지별 캐시를 분리하고 관리자 전용 lint가 문법 오류·해석된 이미지·새/상속/전체 레이어 예상치를 행별로 표시한다. 스튜디오는 600ms 지연 검사하며 실제 빌드에서 재검증한다.

### Fixed
- **Nova 사용량 리포트 정상화** — SDK의 플레이버·시작/종료 시각과 `total_vcpus_usage`를 보존해 `unknown` 플레이버 및 0 vCPU 시간 문제를 수정하고, 90일 조회가 30일로 축소되던 오류를 수정했다.
- **불완전한 quota 응답 구분** — 사용량 리포트의 Nova·Cinder 원본 quota를 strict 모드로 검사하고 캐시를 분리해, 빈 응답이나 사용량 누락을 정상 0 사용량·무제한으로 오인하지 않는다.
- **Object Storage 암묵적 폴더 탐색** — 폴더 marker 없이 `path/sub/file`로만 저장된 객체도 Horizon처럼 폴더→하위 폴더→파일 순서로 탐색한다. openstacksdk가 버리던 Swift `delimiter`/`subdir`를 원본 JSON 목록에서 끝까지 페이지 조회해 보존하고, 중간 페이지 오류를 빈 목록으로 캐시하지 않는다. 이런 폴더의 이름 변경·이동·휴지통/영구 삭제는 실제 저장된 키만 처리해 없는 marker 때문에 실패하지 않으며 새 marker를 만들지 않는다.
- **Object Storage 이동 중 원본 유실 방지** — SDK raw 요청은 오류 응답에도 예외를 내지 않아, 실패한 Swift COPY를 성공으로 보고 원본을 삭제할 수 있었다. 복사·marker 생성·raw 삭제는 2xx 응답만 성공으로 처리하고, 복사가 실패하면 파일·폴더 이동/이름 변경/휴지통 이동은 원본을 지우지 않는다. 같은 이름으로 이름 변경하면 아무 것도 바꾸지 않고, 폴더를 자기 하위로 옮기거나 대상이 원본과 겹치는 이동은 변경 전에 `400`으로 거부한다.
- **프로젝트 전환 중 이미지 목록 혼동 방지** — 대시보드 이미지 요청을 프로젝트·인증 토큰·요청 순서에 묶어, 이전 요청이 늦게 성공하거나 실패해도 새 프로젝트의 카탈로그·로딩·오류 상태를 덮어쓰지 않는다.
- **이미지 보호 상태·Dockerfile 검사 일치** — Glance 메타데이터 수정 응답에도 보호 상태를 유지하고, SDK가 보호 값을 비워 보낸 이미지의 목록 조회가 실패하지 않는다. 잘못된 `FROM` 이후의 유효 지시어도 lint 예상치에 남기고 부모의 base image ID 누락을 plan/build와 동일하게 거부한다. 인라인 Glance 조회가 이벤트 루프를 막거나 장애 내부정보를 노출하지 않도록 했다.
- **사용량 화면의 현황·RAM 비율** — 부가 quota 요청이 지연되어도 사용량 보고서를 먼저 표시하고, strict Nova/Cinder 쿼터가 실패하면 정규화된 현황 0/무제한을 숨긴다. 1GB 미만 RAM도 반올림 전에 사용률을 계산한다.

### Changed

- **Lumen 0.3.1 operator pin 준비** — Kolla operator root role tag/lock 및 API·worker sample image를 새 릴리스에 맞춘다. Palimpsest root 0.2.4와 수정된 Hub image 승격은 Astra 승인·KVM runner 격리 결정까지 보류하며, 이 변경만으로 운영 배포나 실제 provider 추론을 주장하지 않는다.

## [1.27.0] - 2026-09-27

### Added

- **Waygate 클라이언트 설정·실측 트래픽** — 인증된 VPN 화면에서 클라이언트별 DNS, 선택적 MTU, PersistentKeepalive(0 비활성화)를 발급·수정하고 PSK 사용 여부와 재import 필요성을 표시한다. 클라이언트 RX/TX 누적량·속도는 실제 agent 보고의 gateway 카운터를 반대로 매핑한 값이며, 최대 60개 보고로 구성한 낮은 대비의 카드 배경 wave는 누락·지연·카운터 초기화 시 가짜 속도를 만들지 않는다. `.conf` 다운로드·QR은 계속 제공한다. Waygate 0.2.0의 migration 003 및 API가 선행되어야 하며, 이 기능 코드는 이 release preparation 시점에 운영에 배포하지 않았다.

### Changed

- **Waygate 0.2.0 pin** — Kolla operator root role은 공개된 `v0.2.0` tag/lock을, backend·worker SDK dependency는 그 release merge commit `572393905d50ef4cd7c90232bba43bb0cf40efbd`를 사용한다. SDK 자체 버전은 `0.1.2`로 유지한다.

## [1.26.1] - 2026-09-27

K3s 클러스터 삭제의 floating IP 보존 수정은 Drover `v0.2.25`에 있으며, Afterglow는 운영자 lock과 Drover SDK commit을 그 릴리즈로 올리는 PATCH 릴리즈다.

### Fixed

- **보존 요청한 OCCM floating IP 유지** — Kolla operator lock과 backend `drover-sdk` 고정 commit을 Drover `v0.2.25`(merge `a18f207a`)로 올렸다. SDK 코드는 바뀌지 않았다(`0.2.21`). Drover `v0.2.24`는 클러스터 삭제 때 OCCM이 만든 LoadBalancer floating IP를 모두 삭제했다. 이제 `loadbalancer.openstack.org/keep-floatingip: "true"` Service의 IP는 OCCM처럼 남기고, Kubernetes를 읽지 못해 보존 의사를 알 수 없을 때도 남긴다. 검증 범위는 Drover `docs/release-0.2.25.md`에 있다.

## [1.26.0] - 2026-09-26

VM 플레이버 리사이즈 엔드포인트가 추가되어 MINOR 릴리즈다. K3s 라우팅·OCCM 수정은 Drover `v0.2.24`에 있으며, Afterglow는 운영자 lock과 Drover SDK commit을 그 릴리즈로 올린다.

### Added

- **소유 VM 플레이버 리사이즈** — 프로젝트 쓰기 권한 사용자는 본인 VM의 플레이버를 현재 자원 대비 증분 쿼터로 평가한 뒤 리사이즈하고, `VERIFY_RESIZE` 상태에서 확인하거나 되돌릴 수 있다. 이미지 기반 VM은 디스크 축소를 거부하며 관리자 경로는 유지한다.

### Changed

- **Palimpsest root 배포판 이름 전환** — Kolla operator가 Palimpsest role을 `palimpsest-client` `v0.2.3`에서 설치한다. 이전 `palimpsest-local`은 같은 role 파일을 소유하므로 설치기가 남은 배포판을 거부하고, operator 안내에 제거 후 재설치 절차를 추가했다.
- **Drover 생성 네트워크 선택 UI** — Afterglow 생성 대화상자는 내부 `Default` 자동 선택과 Tenant 네트워크 선택을 제거했다. 외부 Provider 네트워크만 명시적으로 고를 수 있고, 선택을 비우면 Drover의 관리자 기본 정책에 맡긴다. 내부 NIC는 클러스터 생성 후 추가하도록 안내한다. Provider NIC 고정·Pod 라우팅 구현은 별도의 Drover 변경이다.
- **Drover v0.2.24 운영자 승격** — Kolla operator lock과 backend `drover-sdk` 고정 commit을 Drover `v0.2.24`(merge `cacc2573`)로 올렸다. SDK 코드는 바뀌지 않았다(`0.2.21`). 이 릴리즈에서 K3s Pod 응답 라우팅 규칙이 네트워크 재구성·재부팅 뒤에도 유지되고, 게스트 플러그인이 public Keystone endpoint로 인증하며, OCCM이 노드 초기화와 LoadBalancer Service를 단독으로 맡고 클러스터 삭제 시 함께 정리된다. 검증 범위는 Drover `docs/release-0.2.24.md`에 있다.

### Fixed

- **지원하지 않는 추론 끄기 숨김** — 채팅 추론 강도 선택기는 Lumen `/v1/chat/models`의 `reasoning_none_supported`가 true인 모델에만 "없음"을 노출한다. gpt-5·o3·gemini-2.5-pro처럼 Lumen이 `none`을 422로 거부하는 모델에서 전송 실패를 막는다. 현재 선택과 다른 모델로 재생성할 때도 실행 모델 기준으로 정규화한다. Lumen의 422 변경보다 먼저 또는 함께 배포한다.
- **운영 GitHub SSH 확인 이력 503 복구** — 운영 MariaDB에 누락된 `vm_github_ssh_users`를 검토된 migration 080으로 생성해 GitHub 프로필·공개키 확인 뒤 이력 기록이 503으로 실패하던 경로를 복구했다. Kolla `reconfigure`·`upgrade`도 새 backend를 시작하기 전에 일회성 DB bootstrap을 실행해 신규 테이블을 누락하지 않는다. 기존 테이블 변경은 여전히 별도의 SQL migration을 먼저 적용한다.

## [1.25.0] - 2026-09-25

### Added

- **VM 생성 전 GitHub SSH 사용자 확인** — GitHub 프로필과 공개 SSH 키 유무를 자원 생성 전에 확인하고 canonical login을 사용한다. 사용자별 최근 확인 이력은 최대 20건을 유지하며 공개키 본문은 저장하지 않는다.
- **모델별 프롬프트 캐시 가격 관리** — 관리자가 캐시 읽기·5분 쓰기·1시간 쓰기 단가를 독립적으로 설정·해제할 수 있다. 사용량 화면은 캐시 종류를 구분하고, 가격 변경은 수정한 항목만 전송한다.

### Changed

- **CI 검증·이미지 발행 경계 정리** — 독립 테스트 계층을 병렬 실행하고, dev 이미지 변경 감지에 아직 발행되지 않은 source 변경도 반영한다. 동일 입력의 dev→main PR 검증은 기존 push 실행을 참조하며, 이미지 발행은 전체 검증 결과와 source revision 일치를 확인한다.

- **신규 모델 조회·검토 등록** — Lumen의 bounded live 모델 후보를 출처·완전성·오류와 함께 표시하고 표시명·입력/출력 단가를 검토한 뒤 등록·활성화하거나 비활성 저장한다. 별도 기능 편집에서만 명시 override를 적용하며, 조회 실패는 정적 fallback으로 숨기지 않는다. 열린 채팅 선택기는 목록 새로고침과 변경 신호로 새 모델을 반영하되 기존 유효 선택을 유지한다.
- **Lumen 클라이언트별 연결 안내** — 채팅 API 키 설정에서 Codex, Claude Code, OpenAI, Claude 문서를 한꺼번에 펼치지 않고 네 개의 선택 버튼으로 분리했다. 기본 Codex 문서만 표시하고 선택한 클라이언트의 설치·환경 변수·설정 예제와 복사 동작만 교체하므로 긴 연결 안내를 훑지 않아도 된다.
- **오브젝트 업로드 무결성·형식 검사** — 백엔드 프록시 업로드가 no-op 스캔 대신 실제 바이트를 본다. 업로드 스트림을 한 번 훑어 SHA-256을 계산해 브라우저 값과 비교하고, 저장된 객체는 ETag·part 수로 검증한 뒤에만 공개한다. 형식 정책은 좁게 유지해 인라인 렌더링 확장자(`.png`/`.pdf` 등)의 내용 위장과 확장자를 속인 실행 파일만 거부하고, 나머지 파일은 탐지한 형식을 기록만 한다. 검증된 digest와 탐지 형식은 객체 메타데이터와 업로드 dock의 `SHA-256 확인` 표시로 노출된다.

### Fixed
- **인증 장애의 숨은 재시도 제거** — Keystone token 검증의 `404 Failed to validate token`을 실제 세션 무효(401)로 처리하고 background refresh만 만료되어도 로그인 화면으로 전환한다. 실제 503·네트워크 장애에는 작성 중인 화면을 보존한 인증 복구 dialog에서 재시도·로그아웃을 제공하며, 진행 중 refresh가 실패해도 로컬 로그아웃은 완료한다. 서버 세션 폐기를 확인하지 못하면 이를 별도로 알린다.
- **로컬 Lumen migration 이미지 누락 복구** — sibling plugin workspace의 현재 lock·설치·runtime source를 반영해 SQL 실행 전 `lumen_plugin_api` import 실패를 복구했다. Lumen 이미지 빌드가 stale lock을 거부하고 최종 non-root runtime에서 migration CLI import를 검사하도록 강화했으며, API/worker/controller의 amd64·arm64 실행과 로컬 migration 재실행을 확인했다.
- **모델 조회·등록 경합 격리** — provider 전환, 화면 닫기, 재조회와 인증 scope 변경 뒤 도착한 응답을 버리고 bulk 등록의 provider·선택 snapshot을 고정한다. 등록 실패 항목만 남겨 재시도할 수 있다.
- **채팅 클라이언트 탭 스크롤바 제거** — 공유 Tabs의 가로 스크롤 설정과 탭 테두리 때문에 연결 방법 선택줄에 1px 세로 스크롤바가 나타나던 문제를 해당 화면에서만 수정했다. 좁은 화면에는 네 탭을 두 열로 모두 노출하고, 긴 설정 코드 블록의 가로 스크롤은 유지한다.
- **오브젝트 브라우저 폴더 진입 복구** — 컨테이너 탐색 상태 초기화 effect가 `prefix`를 의존성으로 추적해, 폴더를 열면 즉시 루트로 되돌아가던 문제를 고쳤다. 초기화는 이제 컨테이너·프로젝트가 바뀔 때만 실행된다.

- **토폴로지 캔버스 휠 확대·축소 복구** — 휠 이벤트의 입력 장치를 추정해 마우스 휠은 확대, 트랙패드 두 손가락 스크롤은 화면 이동으로 가르던 휴리스틱을 없앴다. 브라우저가 장치를 알려주지 않아 근본적으로 맞출 수 없었고, 두 차례 완화(`wheelDeltaY` 120 배수 → 크기 임계)에도 실제 마우스에서 휠이 계속 이동으로 분류돼 확대가 되지 않았다 — macOS 는 마우스 휠에도 부드러운 스크롤을 적용해 소수점 `deltaY` 를 보내므로 "소수점 = 트랙패드" 규칙에서 이미 걸린다. 이제 **휠은 장치를 가리지 않고 항상 커서 기준 확대·축소**다. 배율이 델타에 비례해 트랙패드의 작은 델타는 작은 확대로 부드럽게 누적되며, 화면 이동은 배경 드래그·휠 버튼 드래그·화살표 키가 맡는다.
- **로컬 Palimpsest Hub source build 복구** — dev Compose와 local-services preflight를 실제 sibling layout인 repository-root context + `docker/hub/Dockerfile`에 맞춰, backend/frontend 재생성 시 dependency build가 존재하지 않는 `hub/Dockerfile`에서 중단되던 회귀를 수정했다.
- **Apple Silicon backend source build 복구** — Backend image가 OpenTofu `linux_amd64` archive를 고정하고 GitHub release를 한 번만 내려받던 계약을 `TARGETARCH` 기반 `amd64`/`arm64` 선택, 공식 SHA-256 pin 검증, bounded retry로 교체했다. OpenTofu acquisition을 별도 stage로 격리해 일시적 download 실패가 대용량 runtime package layer를 무효화하지 않는다.
- **Kolla Notion worker 암호화 의존성 복구** — worker-only uv group에서 누락된 `afterglow-crypto`를 저장소의 `services/afterglow-crypto` 정본으로 backend/worker 모두에 regular-install하고, 최종 worker image 안의 Notion config 암복호화 smoke와 immutable-digest Kolla 검증 절차를 추가했다.

## [1.24.0] - 2026-09-21

### Added
- **오브젝트 브라우저 그리드 보기** — 사용자 버킷 탐색기가 기본적으로 파일 카드 그리드를 보여준다. 폴더는 한 줄짜리 카드로 구분해 더블클릭·Enter로 진입하고, 이미지·PDF는 백엔드가 만든 320px WebP 축소본을 viewport 진입 시점에 가져와 표시하며, 나머지는 큰 형식 아이콘으로 대체한다. 미리보기는 모달로 열려 이미지·PDF·텍스트를 넓게 보여주고, 기존 트리 목록은 툴바 토글로 유지되며 선택은 브라우저에 저장된다.

- **Lumen active-path history와 Claude Gateway 연결** — 채팅은 Lumen의 revision-fenced opaque cursor를 사용해 40개씩 최대 3페이지를 유지하고 처음/이전/다음/최신 탐색, prepend viewport 보존, stale-cursor 단일 복구, old-window 새 응답/전송 처리를 제공한다. Claude Code는 public device issue/poll을 Lumen과 직접 수행하고 Afterglow의 `/oauth/claude/authorize` shell 및 authenticated BFF로 현재 사용자·프로젝트 승인/거부를 완료하며, 설정 화면은 discovery가 광고한 Gateway 주소만 안내한다.
- **전역 Cloud Shell** — Root header에서 현재 프로젝트 권한을 승인한 뒤 전용 service project의 ephemeral Zun 세션과 사용자×프로젝트별 5GiB Cinder 홈을 사용하는 binary xterm을 연다. 사용자 전역 single-session ticket/lease, project switch·logout cleanup, idle/max expiry와 orphan reconciliation, HMAC-managed reset, Origin·frame 검증, tmpfs Keystone credential, non-root/capability-free multi-architecture image를 포함한다. Mobile bottom sheet와 tablet/desktop resize dock, token-based 공통 terminal theme, Kubernetes/Helm/Kolla config·precheck, API/security/deployment 문서와 opt-in live scenario를 함께 제공한다.
- **Waygate 명시적 테넌트 서브넷 연결** — VPN 상세 화면에서 프로젝트 내부 네트워크와 IPv4 서브넷을 검색·선택해 정확한 `{network_id, subnet_id, nat_mode}` 계약으로 연결하고, client 설정 다운로드·QR·연결 상태를 panel-safe 반응형 카드로 제공한다. Waygate는 선택된 서브넷의 Neutron port를 생성·추적하고 attach/detach 실패를 rollback하며, gateway VM callback은 operator가 지정한 직접 public HTTP(S) origin만 허용한다.

### Fixed

- **VM cloud-init bootstrap 경계와 GPU monitoring 설치 복구** — library가 없는 plain/GPU/data-mount VM에서 legacy OverlayFS artifact, layer health token/report, `union_*` Nova metadata를 제거하고 typed empty cloud-config list를 보장했다. GPU/data mount bootstrap은 독립 유지하며 DCGM GitHub tarball/custom unit을 NVIDIA repository의 `datacenter-gpu-manager`·`datacenter-gpu-manager-exporter`와 vendor units로 교체하고 repository architecture를 fail-closed 매핑한다.

- **Cloud Shell terminal·live smoke 안전성** — 비동기 xterm mount 뒤 `ready` 전이가 stdin을 실제로 활성화하고, dock 최소화 중에도 같은 terminal instance와 scrollback을 유지한다. Destructive live smoke는 명시적 disposable username·확인 문구를 요구하고 기존 session/home이 있으면 mutation 전에 거부한다.
- **선택적 Compose 재빌드의 Waygate callback parse 실패** — shared Compose anchor의 필수 변수 보간이 모든 service 선택 전에 실행되던 문제를 제거했다. 이미 실행 중인 dependency를 유지하는 `--no-deps` frontend/backend 재생성은 Waygate public URL 없이 parse할 수 있고, full local stack과 Waygate API/worker는 실제 VM-reachable callback URL을 계속 fail-closed로 요구한다.
- **토폴로지 캔버스에서 마우스 휠로 확대가 되지 않던 문제** — 입력 장치 추정이 `wheelDeltaY` 가 120 의 배수가 아니면 전부 트랙패드로 떨어뜨려, 노치를 잘게 쪼개 보고하는 고해상도 휠(자유 회전 마우스 등)에서는 휠을 굴려도 화면만 움직였다. 이제 120 배수는 확정 증거로만 쓰고, 트랙패드 표식(가로 성분·소수점 델타·한 자릿수 픽셀 델타)이 하나도 없으면 마우스 휠로 본다. 트랙패드 두 손가락 스크롤의 화면 이동은 그대로다. 아울러 **마우스 휠 버튼(가운데) 드래그로 화면 이동**을 추가했다 — 노드 위에서 눌러도 노드를 잡지 않고 이동만 하며, 움직이지 않고 떼도 선택이 바뀌지 않고, 브라우저 기본 자동 스크롤과 가운데 클릭 동작은 막는다.
- **토폴로지 트렁크 배지가 스위치 카드와 같은 숫자를 반복하던 문제** — 1.23.0 에서 provider uplink 배지만 접었으나, tenant 트렁크 배지는 `trunkNetIds` 가 항상 네트워크 하나라 `traffic.networks[netId]` 그대로였고 이는 바로 옆 가상 스위치 카드가 이미 찍는 값과 같았다. 이제 배지는 **네트워크를 2개 이상 합칠 때만** 그려 스위치 카드가 못 보여주는 것만 맡는다. 값은 사라지지 않고 스위치 카드에 그대로 있으며, 트렁크 선의 굵기(`switchThroughput` 추정)와 hover 설명도 유지된다. 배지 표시 임계도 카드가 보조 행을 숨기는 LOD 경계(`k < 0.5`)에 맞춰, 카드는 비었는데 배지만 떠 있던 구간을 없앴다.

## [1.23.0] - 2026-09-18

### Changed

- **Kolla 형제 서비스 root 패키지 전환 완료** — Drover 0.2.22·Lumen 0.2.2·Waygate 0.1.3·Palimpsest(local) 0.1.4 root distribution이 Kolla role을 shared-data로 제공한다. Afterglow in-tree role은 `afterglow` 하나뿐이며, operator는 형제 dev 커밋 SHA(drover 3d21f785, lumen 3ab1f2ff, waygate 9933deb9, palimpsest c82bc0f)와 이를 재생성한 `operator/uv.lock`으로 고정한다.
- **계약 테스트 소유권 정리** — 외부화된 역할에 대한 Afterglow 측 소스 역할 참조와 validator 회귀 테스트를 형제 저장소 소유로 이관하고, Afterglow 계약 스위트는 자체 역할·aggregate dispatch·installer 소유권 경계(root distribution metadata lookup, 설치/재설치/제거 후 파일 보존)를 검증한다.
- **Kolla 테스트 환경 고정** — `deploy/kolla/README.md`가 legacy tag가 아닌 commit SHA pin을 동기화 계약으로 명시한다.

### Fixed

- Waygate 아키텍처 가드가 시스템 Python 3.9에서 stamp에 실패하던 `datetime.UTC` 참조를 수정하고, Lumen/Palimpsest의 ruff 0.16 포맷 드리프트를 정규화했다.

### Fixed

- Kolla 계약 테스트에서 외부화된 Waygate·Palimpsest 소스 역할 참조를 제거하고, root distribution 메타데이터로 설치·재설치·제거 후 형제 역할과 운영자 파일의 보존을 검증한다. 테스트에 형제 checkout이나 임시 worktree 경로가 필요하지 않다.

## [1.22.0] - 2026-09-17

### Added

- **Kolla 독립 서비스 명시적 릴리즈 버전 태그 지원** — Waygate, Palimpsest 등 독립 배포 서비스의 Kolla 이미지 사전 검증기(`validate_image_ref.py`)에서 `@sha256:...` 다이제스트뿐만 아니라 `:v0.1.0`, `:v0.2.20` 등 `latest`를 제외한 명시적 릴리즈 버전 태그 입력을 공식 허용하고, bare reference 및 가변 `:latest` 태그는 차단 유지.
- **독립 형제 서비스 공식 릴리즈 연동** — Waygate `v0.1.0`, Drover `v0.2.20`, Lumen `v0.2.1`, Palimpsest Hub `v0.1.0`의 공식 릴리즈 버전을 확정하고 Kolla 기본 이미지 참조에 반영.

### Changed

- **디자인 시스템 및 HIG 검토 반영** — Apple HIG 상호작용 규칙, 반투명 플로팅 레이어 소재, 액션 컬러 복원, 라이트/다크 테마 명도/채도 보정.
- **볼륨 백업 기본 활성화** — VM 및 볼륨 생성 시 백업 기본 활성화 정책 적용.
- **상세 아키텍처 및 대화형 API 플로우 다이어그램 추가** — 인터랙티브 아키텍처 및 API 흐름도 문서화.

## [1.21.0] - 2026-09-16

### Added

- **토폴로지 리소스 생성·케이블 연결** — 사용자 캔버스에서 네트워크·라우터·인스턴스·로드밸런서·DB 생성 진입점을 제공하고, VM NIC·라우터 외부 게이트웨이·내부 서브넷 인터페이스 연결을 드래그 후 확인 모달로 실행한다. 서브넷이 없는 네트워크는 CIDR/DHCP를 지정해 생성한 뒤 라우터에 연결하며, 라우터 연결만 실패하면 생성된 서브넷을 보존해 중복 생성 없이 재시도한다.
- **네트워크 리소스 소유권 강제** — 네트워크·서브넷·라우터와 연결 mutation은 현재 프로젝트의 소유 metadata가 없거나 다른 프로젝트이면 404로 fail-closed 한다. 외부·공유 네트워크는 계속 표시하지만 사용자 생성·삭제·연결 affordance와 API mutation 대상에서는 제외한다.

### Changed

- **관리자 Flavor 접근 정책·GPU 쿼터 카탈로그** — Private GPU Flavor 목록에 `Quota 연동`/`수동` 정책 배지를 표시한다. 프로젝트 GPU 쿼터 표는 저장된 row에 한정하지 않고 Flavor·Placement에서 발견한 전체 alias, 전체 기본값, 프로젝트 effective 상태를 합쳐 RTX3060·RTX3090·RTX3090TI 등 모든 클러스터 GPU 타입을 즉시 설정할 수 있다. 권한 변경 영역은 dry-run 미리보기와 통합 Compute 정책이 실제 Nova Flavor Access를 반영하는 경계를 명시한다.
- **공지 대상 검색·미읽음 표시** — 관리자 공지 작성에서 사용자와 프로젝트를 이름 또는 ID로 검색해 선택하도록 바꾸고 키보드 탐색·빈 결과·반응형 팝오버를 제공한다. 사용자 알림함은 발송자에 `(관리자)`를 표시하며, 로그인·프로젝트 전환 직후 미읽음 수를 조회해 header 알림 옆에 reduced-motion-safe danger 점멸 점을 표시한다.
- **관리자 사용자 쿼터 페이지네이션** — 사용자 쿼터 화면이 Keystone 사용자 전체를 순차 수집하지 않고 한 번에 20명만 marker 기반으로 불러온다. 공통 이전/다음 탐색과 현재 페이지 표시 건수를 제공하고, 검색과 Lumen quota 결합도 현재 사용자 페이지로 한정해 아직 불러오지 않은 사용자를 미확인 계정으로 잘못 표시하지 않는다. 쿼터 변경 뒤에도 현재 페이지를 유지한다.
- **인증 갱신 중 관리자 화면 보존** — 서비스 목록은 user/project 변경 시 이전 행을 지우고 늦은 응답을 차단한다. 같은 사용자의 token 갱신은 기존 행을 유지하며, 쿼터 화면의 현재 페이지와 진행 중 페이지 이동도 보존한다.
- **관리자 전체 볼륨 일괄 삭제·상태 필터 정리** — `/admin/volumes`에서 현재 marker 페이지의 볼륨을 개별/전체 선택하고 확인 후 최대 50개를 한 요청으로 삭제할 수 있다. Cinder 처리 결과를 ID별로 분리해 일부 실패에도 나머지를 계속 처리하며 성공 선택만 제거하고 실패 선택은 유지한다. 필터·페이지·page size·관리자 project scope 변경 시 선택을 비우고, 상태 카드와 선택지는 실제 count가 1개 이상인 상태만 표시하며 활성 상태가 0이 되면 전체 필터로 복귀한다.

- **관리자 서비스 필터·정렬** — 서비스 상태의 9개 탭에 검색과 조합형 필터를 추가했다. Host·서비스 유형·Zone·Status/State, Network의 Alive/Admin State를 독립적으로 선택하고 각 표 열을 정렬할 수 있다. API Endpoints는 이름·유형·리전 정렬과 URL 검색, Storage Pools는 backend·protocol·vendor·숫자 용량을 지원한다. 탭 전환과 새로고침에도 선택을 유지하며 기존 행을 계속 조작할 수 있다. 미확인과 down, 원본 0건과 검색 결과 0건을 구분하고 초기화·표시 건수를 제공한다.

- **컨텍스트 구성 검사** — 작성창에서 실제 포함된 메시지·지침·메모리·스킬·에이전트·요약·도구/MCP·첨부 metadata를 펼쳐 보고 전체 모델 한도 대비 비중, 응답 예약, 안전 버퍼와 남은 입력을 구분한다. 미계수 재료와 미로딩 재료를 분리하고, 한도 미확인이나 부분 계수에서는 정확한 여유 용량을 표시하지 않는다. 과거 기록의 구성을 임의로 만들어 내지 않는다.

- **Compose 실행 모드 분리** — `docker-compose.yml`은 frontend/backend 최소 실행, `docker-compose.dev.yml`은 현재 Afterglow·Lumen·Waygate·Drover·Palimpsest 소스 빌드와 로컬 통신, `docker-compose.prod.yml`은 GHCR 이미지 pull과 운영 인증서 HAProxy TLS/LB 및 catalog 연결을 담당한다. 기존 overlay와 installed-image 개발 fallback을 제거하고 규정·명령을 통일했다. `services:config`는 private Compose 입력을 준비하며 `services:up/smoke/down`은 기존 `afterglow-local-services` project·DB/cache/checkpointer·키·volume을 보존한다. 실제 대시보드 조회 실패와 상류 Nova 503은 container health로 숨기지 않는다.
- **개발 설정·cache 격리** — private config snapshot에 한정한 0640/supplemental-GID 접근으로 Linux non-root 컨테이너를 지원하고 암호화 키는 0600으로 유지한다. 로컬 Drover의 Sentinel 상속을 차단하며 기존 키와 volume은 보존한다.

- **개발 Compose 기능테스트 통합** — 별도 `docker-compose.test.yml`을 제거하고 dev manifest의 `test` profile로 MariaDB/PostgreSQL/Redis 실행을 통일했다. 전용 loopback 3307/5434/6380과 tmpfs로 앱 데이터와 분리하며, 테스트 실행기는 세 서비스만 기동·종료한다. Cloud 자격 증명 없는 테스트와 `--no-start`/`--keep`을 지원하고 named volume·orphan을 삭제하지 않는다.

- **독립 서비스 endpoint 선택** — Waygate·Drover·Lumen·Palimpsest를 `SERVICE_*_INTERNAL_URL` 또는 `[services] *_internal_url`로 지정할 수 있다. BFF와 대시보드·관리자·MCP의 scoped SDK 호출을 통일했으며 root/`/v1` 주소를 지원한다. Dev는 shell/`.env` → private TOML → local DNS, 기본·운영은 미설정 시 catalog를 사용한다. 명시적 빈 환경 변수는 catalog를 선택하며 운영 HTTPS·인증·project scope와 원격 OpenStack 연결은 유지한다.

- **API Search 선택과 답변 상단 출처** — Lumen이 native 검색을 지원하는 모델에 Search 선택을 연결하고 기본 검색 모델은 `Search · 기본`으로 표시한다. 검색 변경은 context preview와 completion 요청에 반영하며 managed 검색과 분리한다. 출처 번호·제목·도메인을 답변 위에 가로 목록으로 표시하고 작은 화면에서는 목록 안에서만 스크롤한다.

- **관리자 AI 공급자 계정 크레딧·사용량 분리** — `/admin/chat`의 모든 configured provider에 Lumen 귀속 일·주·월·누적 요청·토큰·raw USD cost를 유지하면서 별도 `계정 크레딧` 영역을 추가했다. DeepSeek는 공식 API의 통화별 총 잔액·구매 충전액·지급 credit을 표시하고, OpenRouter는 inference key의 limit/remaining을 account-wide balance와 구분한다. Direct OpenAI/Anthropic은 별도 암호화 관리자 키로 공식 조직 비용·사용량 report를 표시하되 공식 API가 현재 선불 잔액·충전액을 반환하지 않음을 명시하고 결제 console로 연결한다. Gemini console-only와 Perplexity 제품 범위 제한, HTTPS-only 외부 action, bulk refresh fence와 provider CRUD 실패 격리를 유지한다.
- **볼륨 백업 기본 활성화** — 저장된 브라우저 선호가 없으면 Cinder 볼륨 백업 메뉴와 흐름을 기본 노출한다. SSR과 브라우저 초기화가 선언된 beta 기본값을 동일하게 사용하며, 사용자가 현재 브라우저에서 명시적으로 끈 `false` 선호와 다른 beta 기능의 비활성 기본값은 유지한다. UI 노출과 실제 Cinder backup service 가용성은 별도로 검증한다.

- **토폴로지 패킷 흐름 기본 표시** — 캔버스의 패킷 흐름 시뮬레이션을 기본 on으로 바꿨다. 툴바 체크박스로 끌 수 있고, `prefers-reduced-motion` 환경에서는 종전대로 토글과 무관하게 완전히 비활성이다.

### Fixed

- **관리자 기본 설정 리소스 검색 목록 위치** — `/admin/settings`의 리소스 정책 선택이 공통 `SearchSelect`를 사용하도록 바꿨다. 이전에는 결과 목록이 항상 입력 아래에 고정되어 페이지 하단 정책(Waygate floating network 등)에서 검색 결과가 화면 밖으로 잘려 보이지 않았다. 이제 trigger 위·아래 중 넓은 쪽에 목록을 열어 하단 정책은 위로 펼치며, 목록 높이는 viewport 안으로 제한된다. 선택은 목록 항목으로만 확정되고 `선택 안 함`이 해제를 담당하며, 초기 catalog 조회가 실패한 정책은 목록을 열 때 다시 조회한다. API·권한·draft 보관 범위는 그대로다.

- **로컬 Ceph placeholder 검증 격리** — 생성된 개발 설정에서 비활성 Ceph mount의 placeholder 경로로 `/dev/null`을 허용하되, 운영자가 직접 입력한 파일·디렉터리는 기존 타입 검증을 계속 적용한다.
- **관리자 RBD 볼륨 삭제 복구 fail-closed 전환** — 오류 볼륨 진단이 system-admin Cinder/Nova dependency를 독립 tri-state로 확인하고, 선택적 restricted CephX adapter로 RBD directory·image/header/data/trash를 교차 검증한다. 안전한 경우에만 `rbd_id` mapping을 복원/정리하고 force-delete 뒤 Cinder·backend·quota를 다시 확인한다. Per-volume Redis lock과 residue/unverified 결과를 추가해 404 또는 조회 실패를 삭제 성공으로 오판하지 않으며 관리자 패널은 검증된 terminal success에서만 닫힌다.

- **관리자 DB 인스턴스 소스 정정** — `/admin/database-instances`가 OpenStack control-plane `mysqld_exporter` dashboard를 tenant DB처럼 함께 표시하던 문제를 제거했다. 관리자 목록은 인증된 Trove `/mgmt/instances`에서 사용자 생성 DB와 owning project를 읽으며, management 조회 실패를 빈 목록으로 숨기지 않고 명시적인 오류로 표시한다.

- **토폴로지 메뉴 독립 동작** — 사이드바 그룹의 자동 확장·강조를 URL 상위 접두사가 아닌 실제 하위 메뉴 경로로 판정한다. 토폴로지를 눌러도 네트워크 그룹이 자동으로 펼쳐지거나 활성화되지 않으며, 기존 URL·네트워크 상세 경로의 자동 확장·사용자가 선택한 접기/펼치기 상태는 유지한다.

- **반응형 현재 모드 표시 통일** — 관리자 계정의 사용자·관리자 sidebar가 전환 목적지가 아니라 현재 화면의 `사용자 모드`·`관리자 모드`를 icon과 함께 표시하도록 desktop header와 맞췄다. 링크·title·접근성 이름은 기존처럼 반대 모드로 전환하는 동작을 명시하며 1024px 경계의 표시 위치만 sidebar에서 header로 바뀐다.

- **프론트엔드 health 검증** — `/health`를 인증 없이 JSON으로 반환하여 로그인 redirect를 제거했다. Compose healthcheck도 redirect를 따라가지 않고 실제 JSON 상태를 확인한다.

- **로컬 Drover 대시보드 인증** — SDK가 전달한 기존 Keystone token을 Drover에서 무범위 재인증해 원래 프로젝트를 잃던 문제를 수정했다. 프로젝트 헤더가 없는 호출은 토큰 자체를 검증하며 명시적 rescope와 fail-closed 권한 검사는 유지한다. 로컬 smoke는 `k3s-stats`의 `available: true`와 count 범위까지 확인해 HTTP 200인 실패 응답을 통과시키지 않는다. Nova 503은 별도 upstream 장애로 계속 실패 처리한다.

- **서비스 discovery redirect** — Waygate/Drover의 BFF root를 upstream `/v1/`로 전달하여 내부 container hostname으로 향하던 307 대신 version JSON을 반환한다.

- **Lumen 인증 요청 지연 격리** — async 인증 dependency의 동기 Keystone 호출을 제한된 threadpool에서 기다리도록 수정했다. 느린 인증이 전체 API event loop를 막던 문제를 제거하며 token/project/admin 검증과 실패 응답은 유지한다.

- **Perplexity 실행 상태 정합성** — 실제 provider 검색 이벤트에서만 출처와 성공을 생성하고, 실패한 tool call은 durable 기록까지 실패로 유지한다. 함수 schema의 strict 지원 여부와 optional 인자를 보존하여 provider가 지원하지 않는 strict 선언을 강제하지 않는다.

- **큰 화면의 채팅 설정 높이** — 복귀 동작과 설정 본문이 같은 parent 높이를 나눠 쓰도록 바꿔 viewport 최소 높이가 중복되던 문제를 제거했다. Tablet/desktop의 내용 스크롤과 mobile의 자연스러운 main 스크롤을 유지한다.

- **토폴로지 트래픽 강도 스케일과 중복 트렁크 배지** — 선 굵기·흐름 점의 하한을 100 kbps 에서 1 kbps 로 낮추고 포화 지점을 1 Gbps 로 넓혔다. 실측에서 NIC 43개 중 39개가 옛 하한 아래라 `계측 없음` 과 똑같은 스타일로 그려져 어떤 네트워크가 바쁜지 읽을 수 없었다. 이제 계측값이 있으면 항상 `계측 없음` 보다 굵고, 모든 트렁크를 2.5px 로 같게 만들던 굵기 하한을 없앴다. 트렁크 강도는 같은 바이트가 보내는 쪽·받는 쪽에서 두 번 잡히던 최대 2배 과대 표시를 없앴다 — 실제 통과량은 `max(rx,tx)` 와 `rx+tx` 사이로만 계측되므로 그 중점을 쓰고, 하위망이 여럿인 uplink 는 망별로 추정한 뒤 더한다. 흐름 점은 예산이 모자랄 때 개수를 잘라 그리지 않고 건너뛴다(잘린 개수는 흐름 빈도를 거짓으로 낮춘다). provider uplink 배지는 그 라우터의 하위 tenant 망이 2개 이상일 때 라우터당 하나만 그려, 같은 숫자를 배지 2개와 스위치 카드로 세 번 찍고 남의 존 카드를 덮던 문제를 없앴다.

- **대화 제목·Perplexity 출처·컨텍스트 표시** — 서버가 아직 처리 중인 제목을 30초 뒤 클라이언트에서 실패로 바꾸던 처리를 제거했다. Lumen의 미예약 첫 제목 복구와 수동 제목 revision 보호를 연결하고, Agent 검색 이벤트/output item의 출처를 LiteLLM 변환 뒤에도 보존한다. 모든 화면 폭에 상단 기록·출처 목록을 제공하며 답변 카드와 출처 패널에 반환된 snippet을 표시한다. 컨텍스트는 Sonar의 정규 catalog 한도와 남은 token을 사용하고, 미확인 한도·계수 불가·잘못된 예산·요청 실패를 구분하여 키보드/터치로 설명한다.

- **그룹 멤버 검색 테마 대비** — 관리자 그룹의 검색 결과와 빈 결과 패널에 남아 있던 하드코딩 다크 배경을 공통 raised surface로 전환했다. 활성 그룹 설명·ID·멤버 이메일·로딩/빈 상태는 disabled 전용 색상 대신 읽을 수 있는 보조 ink를 사용하고, 삭제·제거·오류는 semantic danger tone, 추가 동작은 공통 primary Button을 사용한다. 라이트·다크 모드에서 각 표면·텍스트·동작 대비를 실제 Chromium으로 확인했다.

- **작은 화면의 채팅 기록·설정 접근** — 전역 헤더 아래에 가려졌던 채팅 메뉴 열기 버튼을 workspace header로 이동했다. 1024px 미만에서 기록·사용자 설정 드로어를 열고 Escape/바깥쪽 클릭으로 닫을 수 있으며 설정 화면에 채팅 복귀 버튼을 추가했다. 출처와 긴 코드가 메시지 grid를 넓히던 문제도 공통 ChatBubble에서 수정했다.

- **Perplexity Sonar·GLM-5.3 가격 거부 수정 연동** — Lumen은 내부 transport key와 공개 모델 ID의 가격 조회 차이를 처리하고 공식 Agent API 가격을 적용한다. Sonar는 API base에 따라 Agent/legacy 가격을 구분하며 수동 가격과 알 수 없는 모델의 `pricing_unavailable` 거부는 유지한다.

- **provider 트렁크 트래픽 중복 표시** — 캔버스가 provider 네트워크 전체 NIC 합산값을 그 provider에 붙은 모든 라우터 트렁크에 복제해, 서로 다른 하위망을 가진 링크들이 모두 같은 트래픽처럼 보였다. 이제 하위 스위치 쪽 트렁크는 해당 네트워크 합산을 유지하고, external·shared provider-tier 스위치 쪽 트렁크는 그 라우터가 직접 연결한 tenant 네트워크들만 합산한다. shared provider가 일반 router interface로 연결되는 경우도 대상 네트워크 tier로 uplink를 판정하며, provider 네트워크 자체는 합산에서 제외한다. 배지도 `네트워크 합산`과 `하위망 합산`으로 범위를 구분한다. 라우터 exporter가 없어 실제 L3 링크 자체의 내부/외부 비중은 여전히 계측하지 않는다.

- **토폴로지 응답 8~10초 지연** — 사용자·관리자 토폴로지 핸들러가 서로 의존하지 않는 OpenStack 조회를 직렬로 수행해 각 응답 시간이 그대로 합산되고 있었다(운영 request 로그 `duration_ms` 8286~9939). 이제 네트워크·서브넷·라우터·Floating IP·라우터 인터페이스 포트, 그리고 topology·compute 포트 인덱스·Trove IP·Nova 서버를 각각 동시에 가져온다. 함께 과다 조회도 줄였다 — compute 포트 인덱스는 실제로 읽는 속성만 요청하고, `list_floating_ips`는 전체 포트·전체 서버 detail 목록을 받아 거르는 대신 FIP가 붙은 포트만 id로 조회하고 인스턴스 이름은 detail 없는 목록에서 읽는다. 운영 컨테이너 실측에서 동일한 payload를 유지하며 fan-out이 8938 ms → 2208 ms, `get_topology` 4267 ms → 781 ms, `list_floating_ips` 3167 ms → 349 ms 로 줄었다.

## [1.20.0] - 2026-09-12

### Added

- **캔버스형 네트워크 토폴로지 뷰** — 사용자·관리자 토폴로지 페이지에 "레인 | 캔버스" 토글(기본 캔버스)을 추가했다. 캔버스는 네트워크마다 가상 L2 스위치를 두고, 네트워크를 **provider 로부터의 라우터 홉 깊이**대로 위에서 아래로 계층 배치한다(provider 가 깊이 0, 한 홉마다 한 행씩 내려가며, 라우터로 provider 에 닿지 않는 독립 망은 맨 아래 한 행). 각 행은 자기 라우터 레인을 위에 둔다. 라우터는 자신이 게이트웨이인 네트워크 존에 소속되고, 존 내부는 라우터 → 스위치 → 로드밸런서 → 인스턴스 → 데이터베이스 순으로 위에서 아래로 쌓인다. 로드밸런서는 자기 뒤에 물린 멤버 인스턴스 위에 정렬되며 멤버가 여럿이면 가장 왼쪽 멤버를 기준으로 한다. 멀티 NIC 인스턴스는 소속 네트워크 존의 교차 영역에 놓고 NIC별 케이블과 트래픽 굵기를 그린다. 합성 L3 코어 노드는 두지 않고 외부(프로바이더) 네트워크의 가상 스위치 자체를 구름 모양 인터넷 경계로 표시하며, Floating IP 점선은 해당 외부망 스위치로 직접 잇는다. 연결선 굵기와 흐르는 점의 빈도는 최근 30초 사용량을 연속으로 반영하고(예전 4단계 계단 제거), 점 개수는 경로 길이에 맞춰 정해 긴 케이블이 같은 트래픽에서 더 한가해 보이지 않게 한다. 라우터가 전혀 없는 격리 네트워크는 나갈 경로가 없어 트래픽이 정의상 전부 내부 통신이므로 케이블을 양방향으로 흘려 인스턴스↔스위치↔인스턴스를 보여주고, 라우터가 있는 네트워크는 내부/외부 비중을 계측으로 가를 수 없어 게이트웨이 방향만 표시한다. 토폴로지 트래픽은 Prometheus `rate(...[30s])` 로 바뀌었고, 이를 뒷받침하기 위해 `instances-node`·`instances-libvirt` scrape interval 을 10초로 낮췄다. 팬/줌, 블럭이 서로 겹치지 않는 배치(수동으로 겹쳐 놓으면 가장 가까운 빈 자리로 밀어낸다), 드래그 시 실시간 존 재계산과 localStorage 배치 저장, 이름·IP·CIDR·MAC 검색 하이라이트, 옵트인 패킷 흐름 시뮬레이션, 읽기 전용 네트워크 패널을 제공하고 라우터 트렁크 배지는 네트워크 합산 트래픽임을 명시한다. 토폴로지 API는 추가 OpenStack 호출 없이 인스턴스 NIC `port_id`/`mac_addr`, flavor/image id, 네트워크 MTU, 라우터 SNAT·정적 경로를 더 반환하고, provider 세그먼트 정보는 관리자 응답에만 포함한다.
- **네트워크 사용량 추이 통계** — 토폴로지 네트워크 패널에 최근 15분(15초 간격) rx/tx 스파크라인과 평균·최대·최근 값을 추가했다. 순간값만으로는 "지금 조용한 망"과 "원래 조용한 망"을 구분할 수 없었다. 새 엔드포인트 `GET /api/v1/networks/topology/traffic/history`는 instant 경로와 포트 인덱스·PromQL·귀속 규칙을 공유하므로 패널의 순간값과 그래프가 어긋나지 않고, 평균·최대는 별도 `avg_over_time` 쿼리가 아니라 반환한 표본에서 계산해 그래프 최고점과 라벨 숫자가 항상 일치한다. 통계는 rx+tx 합계가 아니라 **방향별**이라 바로 위 `합산 트래픽` 행(`▼ 수신 ▲ 송신`)과 눈으로 대조된다. 구간은 15분·30분·1시간 토글로 고르며 구간에 따라 표본 간격이 15초 또는 30초가 된다. `step` 은 range 별 고정값(15·30초)으로 rate 윈도우를 넘지 않게 고정했고 표본이 없으면 0 이 아니라 `—` 로 구분한다. 패널을 열 때만 1회 조회한다 — 폴링에 얹으면 Prometheus 부하가 네트워크 수만큼 곱해진다. 이 값은 예전과 같이 해당 네트워크 NIC 들의 합이며 라우터↔스위치 트래픽이 아님을 패널 캡션에 명시한다.
- **Lumen 대화 컨텍스트 수명주기** — 이미 생성된 token을 100ms 안에 화면으로 따라잡는 bounded reveal, 신규 대화의 즉시 history 반영, 첫 정상 응답과 성공한 compaction에서만 갱신하는 의미 기반 제목, 실제 provider 입력 예산의 70% 권고·80% 자동 압축 및 작성창의 수동 압축/중단을 연결했다. 원본 메시지는 보존하고 Lumen의 암호화 checkpoint와 durable compaction run만 모델 입력 prefix를 대체한다.
- **채팅 설정 팝업과 사용량·API 키 쿼터 관리** — 사용량·API 키·메모리·MCP·도구·스킬 설정을 채팅 화면 위의 큰 팝업에 모으고, MCP OAuth 복귀용 `/dashboard/chat/settings?section=…` deep link도 같은 채팅 화면과 지정 탭 팝업을 연다. API 키 화면에서 키 이름을 바꾸고 월·주간 크레딧 한도를 본인 쿼터 범위 안에서 설정하며(빈 값은 해제) 키별 당월·당주 사용량을 함께 본다. 관리자에게는 `/admin/chat/quotas`를 추가해 Keystone 사용자 목록과 Lumen 지갑 쿼터를 `user_id`로 병합하고 월·주간 한도를 편집한다(지갑이 없는 사용자는 Lumen이 보고한 기본 월 한도와 `기본값` 표시). 월간과 주간 한도는 독립적으로 공존하며 주간 경계는 ISO 주(월요일 `00:00` UTC)다. Lumen 쪽 admission·원장 합계·상한 판정은 Lumen이 소유하고 Afterglow는 범용 `/api/v1/chat/{path}` BFF로 PATCH/PUT을 전달한다.

### Changed

- **상세 패널 닫기 버튼 중복 제거** — `SlidePanel`이 이미 닫기 버튼을 그리는데 자식 패널이 또 그려 헤더에 × 가 두 개 보였다. 인스턴스·라우터·네트워크·이미지·컨테이너·볼륨·파일 스토리지·로드밸런서·DB 인스턴스·Drover 클러스터·Flavor 관리·Waygate·VM 생성 위저드 등 21곳에서 자식 쪽 버튼을 제거하고, 그 버튼을 클릭하던 튜토리얼 투어 4개 스텝의 셀렉터를 `[data-slide-panel-close]`로 재배선했다. SlidePanel 아래 컴포넌트 트리를 정적으로 스캔하는 규칙을 추가해 재발을 막는다.
- **토폴로지 캔버스 휠 동작 분리** — 마우스 휠은 확대·축소, 트랙패드 두 손가락 스크롤은 위치 이동으로 나눴다. 브라우저가 입력 장치를 알려주지 않아 델타 단위·`wheelDeltaY` 노치·가로 성분·소수점 여부로 추정하며, 근거가 없으면 이동으로 본다. `ctrl`/`⌘`+휠과 핀치는 종전대로 항상 확대·축소다.

- **프론트엔드 운영 화면 재설계** — 사용자·관리자·채팅·인증·공개 화면을 중립적인 dark/light 토큰과 일관된 240px 반응형 셸, 밀도 높은 리소스 표·도구 모음·작업 영역으로 통합했다. 공통 모달·탭·메뉴의 키보드 및 focus 격리를 강화하고 VM 생성기의 프로젝트 전환 요청을 취소·세대 격리해 오래된 응답이 새 범위를 덮어쓰지 못하게 한다.
- **Lumen 공개 모델 ID와 provider 선택 정합화** — 관리자 모델 화면과 메시지 모델 선택기가 `api_model_name`/`api_provider`를 내부 LiteLLM route와 분리해 표시·검색·복사한다. Perplexity Agent API·Router·기존 Sonar URL 안내를 구분하고 OpenAI/Anthropic SDK 예제가 선택적 `LUMEN_PROVIDER`를 `extra_body`로 보내도록 갱신했으며 모바일·태블릿·데스크톱 배치를 검증했다.
- **관리자 모델명 축약 및 Gemini/Perplexity 접두사 정규화·공급자 무관 라우팅** — 관리자 모델 목록에서 반복되는 provider 접두사(예: `perplexity/perplexity/`, `gemini/gemini-`)를 제거하고 간결한 모델명과 기능 배지를 표출하도록 개선했다. Gemini 모델의 LiteLLM 경로 접두사를 공용 API ID와 분리하여 카드 제목과 API ID가 일관되게 표출된다. 다른 공급자와 겹치지 않는 고유 모델은 `provider` 인자 없이도 자동으로 라우팅된다.
- **대화 삭제 시 확인(Confirm) 절차 추가** — 대화 기록에서 삭제 버튼 클릭 시 대화 제목을 포함한 확인 대화상자(confirmDialog)를 거치도록 개선하여 오삭제를 방지했다. 확인 시에만 삭제 API를 호출하고 성공 피드백을 표시하며, 백그라운드 완료 대화가 삭제 불능 상태로 남지 않도록 스트리밍 상태 경계를 정합화했다.

### Fixed
- **토폴로지 트래픽이 전혀 표시되지 않던 회귀** — 토폴로지 rate 윈도우를 `2m`에서 `30s`로 좁힌 것이 원인이었다. `rate()`는 윈도우 안에 최소 2 샘플이 필요한데 **이 저장소는 운영 Prometheus의 scrape_interval을 제어하지 않는다**(운영은 Kolla 배포본이고 설정은 저장소 밖이다). 근거로 삼았던 `deploy/k8s*/monitoring/prometheus/configmap.yaml`은 운영이 쓰지 않는 다른 배포 경로였고 job 이름조차 다르다. 운영(scrape 1분)에서 libvirt NIC 쿼리가 0 시계열을 반환해 선 굵기·흐르는 점·트래픽 숫자가 모두 사라졌다. 윈도우를 저장소 공통값 `2m`으로 되돌리고, 히스토리 step도 공용 `calc_step()` 관례로 맞췄으며, 윈도우 확보용으로 낮췄던 `deploy/k8s*` scrape 10초도 30초로 되돌렸다. 같은 조사에서 잠복 결함 둘도 함께 고쳤다 — node 쿼리의 `sum by (instance_id, device)` 가 같은 NIC 을 여러 job 이 중복 scrape 할 때 트래픽을 2배로 보고하던 것을 `max by` 로 dedup 했고(운영 실측 1.9~2.0배), 히스토리 `step` 이 scrape 보다 촘촘해 같은 값이 반복되는 계단을 만들던 것을 `scrape ≤ step ≤ window` 계약으로 고정했다(실측 인접 동일값 75% → 0%). 재발 방지로 "토폴로지 윈도우는 같은 메트릭을 읽는 다른 코드보다 좁을 수 없다"를 단정하는 테스트를 추가했다 — 배포 파일을 읽어 scrape를 검사하던 기존 테스트는 운영이 쓰지 않는 파일을 보고 있어 이 회귀를 통과시켰다.
- **장시간 열린 화면의 access token 즉시 갱신** — JSON·채팅/SSE·첨부·업로드/다운로드의 인증 복구를 공통화했다. 요청 전 만료 임박/진행 중 refresh를 기다리고, 첫 401은 새 토큰으로 한 번 재시도한 뒤 결과를 전달한다. 탭 복귀 시 즉시 만료를 확인해 60초 timer 지연 의존을 없앴으며, refresh 503/429/network는 세션을 보존한다. 업로드 취소·진행률, SSE 재생 위치, 기존 logout/토큰 회전 경합 보호와 외부 presigned 요청의 자격 격리를 유지한다.
- **Kolla Valkey failover 뒤 refresh 503 반복** — Afterglow가 `groups['valkey'][0]`을 master로 고정해 두어 Sentinel promotion 뒤 replica에 session timeout key를 쓰면서 `ReadOnlyError`를 내던 문제를 수정했다. Kolla의 모든 Sentinel과 monitor 이름으로 현재 master를 찾고, 기존 `redis_url`의 사용자명·비밀번호·DB index를 발견된 master 연결에 그대로 적용한다. Redis 쓰기 실패 시 refresh를 503으로 거부하는 fail-closed 정책은 유지한다.
- **node_exporter 폴백 트래픽 과소보고** — 토폴로지 트래픽의 node_exporter 경로가 `sum by (instance_id, device)` 결과를 누산하지 않고 대입해, 게스트 안 네트워크 device 가 여러 개인 인스턴스(k3s `flannel.1`, Waygate `wg0`, `bond0`, 두 번째 NIC 등)에서 **마지막 device 하나만** 세고 있었다. 제외 정규식(`lo|veth|docker|cni|tap|qbr`)이 이런 인터페이스를 걸러내지 못하므로 흔한 경우다. 이제 device 전체를 더하며, 순간값 엔드포인트와 새 히스토리 엔드포인트가 같은 입력에서 같은 네트워크 합산값을 내는지 교차 검증하는 테스트로 고정했다(수정 전 3.5배 차이).

- **상단 현재 모드 표시** — 관리자 계정의 desktop header가 이동 목적지가 아니라 현재 route 상태를 표시한다. 일반 화면은 사용자 아이콘과 `사용자 모드`, `/admin` 화면은 shield와 `관리자 모드`를 보여주며 링크와 접근성 이름은 반대 surface 전환 동작을 명시한다.

- **토폴로지 Floating IP 프로젝트 범위 보정** — 사용자 토폴로지 응답의 `floating_ips`가 다른 리소스와 달리 프로젝트로 필터링되지 않아, 관리자가 프로젝트를 전환해 조회하면 전체 Floating IP 목록이 해당 프로젝트 캐시에 남을 수 있었다. 이제 조회 단계와 응답 단계 모두 현재 프로젝트 소유분만 남기고, 조회 중 발생한 인증·의존 서비스 오류(HTTPException)는 500으로 뭉개지 않고 원래 상태 코드로 전달한다.
- **프론트엔드 재설계 마감 품질 복구** — 네트워크 토폴로지의 그래프·범례·요약을 겹치지 않는 문서 흐름으로 복원하고 light 테마 대비를 재조정했다. TypeScript/Svelte 오류와 접근성·반응성 경고를 0건으로 정리했으며, route/on-demand로 지연 로드되는 채팅·Mermaid·Shiki 청크의 빌드 경고 기준을 실제 산출물에 맞게 명시했다.
- **Backend API 지연 증폭 및 cache refresh 경쟁 제거** — 한 요청에서 관리자 권한과 OpenStack 연결이 같은 인증 결과를 재사용하고, 동일 cache key의 동시 miss를 single-flight로 합쳐 Keystone/OpenStack 원본 조회 폭증을 막는다. 명시적 refresh는 선행 동일-key 작업 뒤에 자체 loader를 실행하고 마지막에 저장해 오래된 작업이 새 snapshot을 덮어쓰지 못한다. 최신 세션의 `last_seen` Redis 쓰기도 요청 경로에서 사전 생략하며 background 갱신 실패는 관측 가능한 warning으로 처리한다.

## [1.19.1] - 2026-09-07

### Fixed

- **프론트엔드 CI Blob 계약 안정화** — 생성 파일 다운로드 테스트가 런타임별 `Blob` constructor identity 대신 실제 크기와 MIME type을 검증하여 브라우저·Node 실행 환경 모두에서 동일한 사용자 계약을 확인한다.

## [1.19.0] - 2026-09-07

### Added

- **Lumen 구독 프로바이더 관리** — 관리자가 실험적 ChatGPT device authorization과 Claude subscription token 연결을 설정·해제하고 재인증 상태를 확인할 수 있다. 브라우저에는 provider credential을 반환하지 않으며 공유 계정 사용 경고와 반응형 인증 흐름을 제공한다.

### Fixed

- **Lumen 로컬 Compose Keystone 인증 전달** — 명시적 Lumen Keystone 환경변수와 공통 OpenStack fallback을 migrate/API/worker에 일관되게 전달하고 문서화된 dual env-file 실행 계약을 검증한다.

## [1.18.1] - 2026-09-04

### Added

- **채팅 API 모델 ID 복사** — 메시지 작성창의 모델 선택 목록에서 API `model` 인자용 `model_name`을 확인·복사할 수 있다. 복사 액션은 모델 선택과 분리되며 성공·실패 알림과 모바일 배치를 지원한다.
- **채팅 작성창 명령 팔레트** — `/` 명령을 입력하면서 필터링하고 방향키로 선택한 뒤 Tab으로 자동완성할 수 있다. 새 프로젝트·모델 선택 명령과 `@` 빠른 추가 액션을 제공하며, 여러 모델 프로바이더는 데스크톱·태블릿 왼쪽 탐색과 모바일 가로 탐색으로 전환된다.

### Changed

- **분리 서비스 Kolla 역할 소유권 전환** — Drover와 Lumen 역할을 각 서비스 릴리즈의 SHA256 고정 wheel로 설치하고 Afterglow에 중복된 역할 트리와 내장 AI 런타임 의존성을 제거했다.
- **실제 OpenStack 테스트 수동 실행 전환** — 안정적인 전용 클라우드가 준비될 때까지 push·PR·main CI의 live lifecycle 시나리오를 명시적 workflow dispatch로만 실행한다.

### Fixed

- **외부 채팅 SDK 연결 안내 교정** — 대시보드 호스트에 `api.`를 붙이던 추론을 제거하고 Lumen discovery의 SDK별 공개 URL을 사용한다. 완전한 Python 예제와 실패/재시도 처리를 제공하며 모바일 설정은 가로 탭으로 배치한다. 실제 API 키와 모델로 양 SDK의 일반·스트리밍 응답 및 화면에서 추출한 예제 실행을 검증했다.
- **Lumen 채팅 세션 인증 복구** — BFF가 Keystone 토큰의 실제 연결 프로젝트와 시스템 관리자가 선택한 논리 프로젝트를 분리해 전달하고, 브라우저가 대상 프로젝트 헤더를 위조하지 못하게 하며, 로컬 Compose도 실제 Keystone 설정을 Lumen에 주입한다.
- **분리 서비스 배포 안정성 복구** — Lumen PostgreSQL 네트워크·trusted-origin 수정 릴리즈와 credential 비노출 Kolla 환경을 소비하고 Drover 서비스 프로젝트 범위를 올바르게 해석한다.
- **Kolla mutable image 갱신 복구** — pull·reconfigure가 mutable image tag의 새 manifest를 확인해 캐시된 컨테이너를 재생성하면서 명시적 digest override는 보존한다.

## [1.18.0] - 2026-08-29

### Changed

- **분리 서비스 API 버전 상속 일반화** — Keystone catalog endpoint가 `/v1`, `/v2`, `/v2.1` 중 하나를 포함할 때 SDK와 Afterglow 프록시가 중복 버전 경로를 만들지 않고 endpoint의 실제 버전을 권위 있게 사용한다.
- **GPU 쿼터 판정 Drover 통합** — PCI alias와 flavor extra spec을 Drover의 쿼터 응답으로 일관되게 판정하고, CPU flavor는 우회하면서 GPU 생성은 모든 인프라 변경 전에 쿼터를 확인한다.

### Fixed

- **선택 조회 장애 격리와 필수 GPU 검증 fail-closed** — 선택적인 Drover 읽기 실패는 명시적인 unavailable/필터링 응답으로 제한하고, GPU 생성의 거부·전송 오류·비정상 응답은 각각 409/503으로 중단해 무관한 화면과 실제 생성 안전성을 함께 보존한다.
- **Drover GPU alias 수량 계산 복구** — `alias`, `alias:count`, 여러 PCI alias가 섞인 flavor를 모두 계산하고 잘못된 0·음수 수량은 최소 1로 보정하며 오디오 등 비GPU PCI alias를 제외한다.
- **Kolla 서비스 이미지 갱신 안전성 강화** — digest 기반 서비스 이미지 갱신 시 보안 런타임 설정과 자격 증명을 노출하지 않고 유지하도록 upgrade/reconfigure 계약을 보강한다.

## [1.17.1] - 2026-08-28

### Added

- **관리자 서브넷 운영 상세** — allocation pool, 할당 IP·포트, Neutron binding host와 DHCP agent 배치를 확인하는 관리자 API·화면을 추가하고 네트워크 목록에 실제 CIDR을 표시한다.

### Changed

- **시스템 관리자 외부 프로젝트 조회** — 홈 프로젝트에서 검증한 시스템 관리자 토큰을 유지하면서 명시한 대상 프로젝트를 논리적 리소스 범위로 사용해 별도 tenant role 없이 관리자 상세 조회를 수행한다.
- **Kolla 캐시를 stock Valkey로 통일** — Afterglow, Drover, Lumen, Palimpsest, Waygate가 Kolla Valkey를 공용 Redis 호환 캐시로 사용하고, 누락된 서비스·inventory·비밀번호를 배포 전 검사한다.
- **관리자 Swift 집계에 시간 예산 적용** — 프로젝트별 account metadata를 제한된 동시성과 deadline으로 집계해 Swift 장애가 관리자 overview 전체를 30초 이상 지연하지 않게 한다.
- **Kolla 생명주기 및 기본 설정 동기화** — Kolla Ansible 플러그인 생명주기 및 기본 런타임 변수 동기화를 정비하고 인벤토리 프리플라이트, 풀 의미론, 업그레이드 순서를 검증한다.
- **자동 런타임 배치 정책 동기화** — 배포·재구성·업그레이드 생명주기 과정에서 런타임 배치 정책(`import_runtime_infrastructure_settings.py`)을 동기화하도록 계약을 확장한다.

### Fixed

- **동시 401 세션 소실 방지** — 이미 교체된 access token의 늦은 401은 최신 토큰으로 재시도하고, 동일 토큰 세대의 refresh 실패를 합쳐 401 fan-out이 유효한 세션을 반복 회전·삭제하지 않게 한다.
- **관리자 버전 API 500 제거** — Drover 분리 뒤 삭제된 전역 `k3s_version` 설정을 응답·타입·화면에서 제거해 관리자 overview가 현재 런타임 계약으로 응답한다.
- **Dependabot 보안 취약점 패키지 조치** — 프론트엔드/백엔드 의존성 및 잠금 파일의 보안 취약점을 조치하고 호환성을 확보한다.
- **백엔드 프로덕션 이미지 패키징 수정** — 백엔드 프로덕션 Docker 이미지에 runtime placement policy 스크립트(`scripts/import_runtime_infrastructure_settings.py`)가 포함되도록 `/app/scripts/` 경로 복사 단계를 추가한다.

## [1.17.0] - 2026-07-31

### Added

- **사용자 리소스 목록 일괄 선택** — Compute, Storage, File Storage, 컨테이너, Database, Object Storage, Key Manager, Network 관리 목록에 공통 선택·전체 선택·상태별 일괄 작업 오버레이를 추가했다.
- **관리자 가이드 투어** — Compute·Storage·Library·Network·Containers·Key Manager·Monitoring·System·Identity의 주요 화면에 읽기 전용 단계별 튜토리얼과 관리자 전용 mockup fixture·경로·상태 저장을 추가했다.

### Changed

- **채팅·MCP 제어 플레인 통합** — 내장 AI 채팅, 멀티모달 입력·대화 버전 트리·사용자 메모리, 사용자/관리자 MCP·커스텀 HTTP 도구와 OAuth 위임 흐름을 일관된 제어 플레인으로 통합.
- **Palimpsest 런타임과 이미지 카탈로그 확장** — 콘텐츠 주소화 레이어·OCI 번들 허브·로컬 KVM 런타임 및 Glance 이미지 태그 관리 흐름을 추가.
- **Waygate 네트워크·복구 흐름 완성** — 기존 VPN 흐름을 Waygate 연결·백업·마이그레이션 지원으로 전환.

### Fixed

- **Notion GPU map relation 복구** — Nova server의 embedded flavor metadata를 우선하고 UUID/이름 기반 상세 조회로 보충하며, exact GPU Spec title이 없으면 시스템 canonical GPU 이름을 등록해 alias·개수·relation을 연결하도록 수정.
- **대시보드 화면 높이별 정보 밀도 조정** — overview API가 최근 인스턴스를 최대 12개까지 안전하게 제공하고, dashboard는 화면 높이에 따라 5·8·10·12개 행을 표시한다. 데스크톱 시스템 알림은 사용 가능한 높이에 맞춰 확장·스크롤된다.
- **운영 DB 스키마 조정 복구** — 기존 테이블에 누락된 채팅·MCP 열/인덱스/외래 키를 멱등 마이그레이션으로 보정해 관리 API 503을 방지.
- **로컬 DB 테스트 대상 격리** — 개발 스키마를 대상으로 한 파괴적 DB 테스트를 거부하고, 전용 pytest 스키마만 사용하도록 고정.

## [1.16.2] - 2026-07-14

### Added

- **공개 랜딩 페이지** — 테마 대응 에디토리얼 연구 클라우드 소개, 고정 섹션 내비게이션, VM/GPU·Kubernetes 워크플로우 안내, 실제 대상 사용자·조직 표기, 데이터·관측·레이어·라우터 워크플로우 비주얼, 합성 제품 proof 화면, 테마 불변 SVG media canvas, 테마별 헤더·favicon 아이콘, 인터랙티브 워크플로우, 인증 상태별 콘솔 접속 및 직접 문의 CTA를 루트 경로에 추가하고 로그인 화면을 `/login`으로 분리.

### Changed

- **랜딩 플레이트 아트워크 테마 대응** — 홈 랜딩의 plate 이미지(15종)를 `<img>`에서 인라인 SVG로 전환해 다크/화이트 모드에 동적으로 대응. `<img>`로 로드된 SVG는 격리 문서라 페이지 CSS 변수가 적용되지 않아 라이트 모드에서도 어둡게 남던 문제를 해결하고, 하드코딩 색상을 테마 전환 토큰(`pf-*`/`ps-*` 클래스)에 매핑.

### Fixed
- **대시보드 모니터링 로딩 최적화** — 리소스별 로딩·오류·취소를 독립 처리하고 최근 인스턴스·쿼터·메트릭·K3s 조회의 중복 및 블로킹 작업을 줄여 첫 카드와 전체 대시보드 응답을 단축.
- **대시보드 Floating IP 쿼터 갱신 복구** — openstacksdk Neutron quota alias 직렬화로 인해 발생하던 overview 503을 수정해 실제 floating-IP limit/usage를 유지한다.

- **로그아웃 로그인 이동 통일** — 헤더·프로젝트 선택·세션 보안 화면의 명시적 로그아웃과 세션 폐기 뒤 로그인 페이지로 history replacement 이동하도록 맞추고, 동일 탭의 동시 토큰 갱신과 localStorage로 확인되는 cross-tab winner 뒤에는 최신 토큰을 먼저 폐기하며, mock 세션도 재진입하지 않게 종료.

## [1.16.1] - 2026-07-08

### Added

- **관리자 기본 설정/브랜딩 관리 페이지** — 관리자가 기본 설정과 로그인 브랜딩을 한 곳에서 조정할 수 있는 전용 설정 화면과 관련 테스트를 추가.
- **Notion 관리자 동기화 및 인벤토리 확장** — 관리자 Notion 설정/동기화 흐름과 OpenStack/GPU 인벤토리 연계를 확장.
- **타깃형 로컬 테스트 워크플로우** — `scripts/test-target.js` 기반의 선택 실행 흐름과 문서를 추가해 영역별 검증을 빠르게 반복할 수 있도록 정리.

### Changed

- **로그인/로그아웃/프로젝트 선택 흐름 정리** — 기본 프로젝트 선택, GitLab callback, 로그아웃 경로, 인증 상태 전파를 묶어 브라우저 전환·재진입 시 흐름을 더 일관되게 정리.
- **관리자 개요/인스턴스 UX 개선** — 관리자 개요 타일 표시를 다듬고 인스턴스 리사이즈 모달 상호작용을 보강.
- **의존성 및 테스트 도구 정비** — Dependabot 업데이트와 lockfile 동기화를 반영하고 테스트 문서를 최신 워크플로우에 맞게 정리.

### Fixed

- **로그인 페이지 테마 로고 이중 요청 제거** — 초기 SSR/hydration 구간에서 light/dark 로고가 함께 요청되던 문제를 제거하고 기본 로고 슬롯 매핑을 바로잡음.

## [1.16.0] - 2026-07-07

### Added

- **브라우저 로컬 베타 기능 관리 확장** — 계정 설정의 베타 토글을 Key Manager, 볼륨 백업/스냅샷, 파일 스토리지 스냅샷·Share Network·Security Service, DB 백업까지 확장하고 `localStorage` 기반 브라우저별 선호를 유지.
- **베타 기능 게이트 컴포넌트** — 비활성화된 베타 화면에서 계정 설정으로 이동하는 공통 안내 UI를 추가해 아직 검증 중인 기능의 진입점을 일관되게 차단.
- **베타 게이트 회귀 테스트** — 베타 store, 계정 토글, 공통 게이트, 내비게이션 소스 계약, 볼륨 요약 카드 조건부 렌더링을 테스트로 고정.

### Changed

- **내비게이션 베타 필터링** — Sidebar, AdminSidebar, Command Palette가 비활성 베타 항목을 숨기도록 통합 필터를 적용.
- **고위험 기능 기본 비활성화** — Key Manager, 볼륨 백업/스냅샷, 파일 스토리지 스냅샷·Share Network·Security Service, DB 백업의 목록·상세·생성 흐름을 명시적으로 켠 브라우저에서만 노출.

## [1.15.2] - 2026-06-15

### Security

- **cloud-init export 값 인젝션 방어** — `union_ro_share_export`/`union_manifest_share_export`를 화이트리스트 정규식으로 검증해 cloud-init YAML 구조 주입(임의 write_files/runcmd)을 차단. 형식 검증 정규식의 종단 앵커를 `$` → `\Z`로 교정해 trailing-newline 우회까지 차단.
- **union `get_dependents` IDOR 방어** — 부모 레이어 소유권을 진입부에서 우선 검증하고, 공유 부모의 자식 중 타 프로젝트 소유 레이어를 응답에서 필터링.
- **`secret_key` 엔트로피 게이트** — 비기본이어도 32자 미만이면 `AFTERGLOW_ENV=production` 부팅을 거부(dev는 경고).
- **에러 응답 내부정보 노출 차단** — `openstack_error_to_http`가 5xx에서 OpenStack 내부 URL/메시지를 일반 메시지로 치환(관리자에게만 원문). 깨진 `http_status`→`status_code` 속성 버그도 교정.
- 라이브러리 카탈로그 `is_admin` 키 오타 수정(`is_system_admin`).

### Added

- **GPU 진단 엔드포인트** `GET /api/admin/gpu-hosts/raw` — 오디오 필터 미적용 실 device_id/vendor_id 노출.
- **인스턴스 일괄 선택/액션** — `POST /api/instances/bulk-action`(화이트리스트·max 50·per-id IDOR·부분성공) + 관리자 목록 일괄 액션, 상태 전이 시 autoRefresh 가속.
- **ERROR 인스턴스 복구** — 자동 진단(안전 검사 5종) + 시나리오별 복구 추천 + 관리자 확인 후 원클릭 실행.
- **인스턴스 리소스 사용량 통계**(min/avg/max) + 7일 저사용 리사이즈 권장.
- **GPU 카탈로그 DB화** + 엑셀/CSV 템플릿 다운로드·업로드, flavor 속성 템플릿, 하이퍼바이저-GPU 페이지 통합(+ GPU 모델 컬럼).
- **인스턴스 마이그레이션** — CPU 호환 호스트 필터링 + 마이그레이션 추적 + 라이브 제어.
- **라이브러리 레시피 모듈화** — 범용 빌딩 블록 + apt 스택 레이어, NFS/CephFS 파일 스토리지 직접 마운트.
- **Helm GPU 디바이스 맵 오버라이드**(`gpu.configToml`) + `config2helm.py` 동기화.
- **작업 기록 체계 OpenSpec 도입** — 단일 `milestone.md`를 `openspec/changes/`(진행)·`changes/archive/`(완료)로 분할·이관.

### Changed

- **쿼터 데이터 소스 통합** — 쿼터 카드/타일을 `/api/dashboard/summary` → `/api/dashboard/quotas`로 전환(중복 OpenStack API 호출 제거).
- **문서 정비** — README 간결화 + 문서 사이트 안내, `milestone.md` → OpenSpec 이관(redirect stub).

### Fixed

- **인스턴스 페이지 SSR 500** 3가지 원인 수정.
- **스토리지** — 접근 규칙 생성 실패 3종, NFS share type proto별 fallback + 409 노출, DHSS=False share network 처리, 생성 마법사 단계 스킵.
- **인증** — 탭 간 세션 동기화 + 깨진 401 refresh 복구 경로, `/api/libraries/file-storages` 인증 추가(비인증 export_locations 노출 차단).
- **UX** — GPU quota 카드 깜빡임 제거, 개요 카드 호버 통일, openpyxl 미설치 시 xlsx 다운로드 안내.
- **배포** — backend startupProbe 한도 5분 → 20분 확대, 마이그레이션 `ValidationError` 수정.

## [1.15.1] - 2026-06-11

### Security

- **cloud-init/SSH 보간 값 쉘·YAML 인젝션 방어 강화** — Manila/Keystone 등 외부 API 반환값(export_path, cephx_user 등)도 신뢰하지 않고 `shlex_quote` 쿼팅. cloud-init YAML 개행 주입 차단 검증 추가.

### Added

- **Helm 차트 (`helm/afterglow`)** — 기존 Kustomize + `generate_k8s.py` 2단계 배포를 values 기반 단일 차트로 통합. 18개 리소스(backend/frontend/worker/redis HA/ingress/middleware) + 선택적 모니터링 스택(grafana/prometheus/opensearch, 기본 비활성).
- **ArgoCD Helm 추적 전환** — `argocd/generate_helm_application.py`로 git 미추적 values 파일을 Application `valuesObject`로 인라인. Image Updater는 helm parameter(digest 전략)로 전환, worker 이미지도 자동 추적 추가.
- **config2helm.py** — 기존 `config.toml`을 Helm values 파일로 변환하는 마이그레이션 스크립트.
- **Redis Sentinel HA** — 캐시 백엔드 Sentinel 모드 지원 (`sentinel_enabled`/`sentinel_hosts`). K8s에서 redis StatefulSet + sentinel 3노드 구성.
- **라이브러리 빌더 사전 생성 share 경로** — `existing_share_id`로 기존 Manila share 재사용 빌드 지원 + python311 E2E 테스트.
- **버전 관리 정책 문서(VERSIONING.md)** 및 보안 개발 가이드라인(CLAUDE.md) 추가.

### Fixed

- **빌더 안정화** — python311 빌드 타임아웃 + NFS 병렬 복사, SHUTOFF 후 console 미지원 환경 early sentinel fallback, poweroff 전 60초 대기로 sentinel 조기 감지 윈도우 확보, DB 비가용 시 ephemeral 빌드 진행 및 빌트인 레시피 fallback, build_id 직접 반환.
- **Manila** — `update_share_metadata` body 키 수정(`set_metadata` → `metadata`), prebuilt share 조회 시 public share(타 프로젝트 소유) 포함, 중복 시 최신(`union_built_at`) 우선 선택.
- **프론트엔드 로그인 안정화** — 로그인 직후 취소 요청 폭증·컴포넌트 이중 마운트 수정, 로그인창⇄대시보드 무한 진동 수정.
- **K8s Redis 네임스페이스 버그** — redis ClusterIP 서비스가 master(redis-0)만 타겟하도록 수정, replica/sentinel 설정의 네임스페이스 하드코딩을 상대 이름으로 변경(dev 네임스페이스 sentinel이 prod 호스트를 바라보던 문제 해소).
- **E2E 테스트** — JWT 만료 시 자동 재로그인, SSH 타임아웃 600초 확대, consumer VM keypair 지정, `AFTERGLOW_SKIP_SSH=1` 조건부 건너뜀.

---

## [1.15.0] - 2026-06-09

### Security — 전수 보안 감사 (milestone #69)

- **[CRITICAL] k3s nodegroup 명령 주입 차단** — `labels`/`taints`에 K8s 문법 Pydantic validator 추가. stampede reconciler 경유 root cloud-init RCE 차단. shlex_quote 전면 적용.
- **[CRITICAL] 계정 잠금 서브시스템 신규** — Redis 기반 `(username, domain)` 실패 카운트·지수 백오프·일시 잠금. 관리자 해제 엔드포인트(`POST /admin/users/unlock-account`) 추가.
- **[HIGH] JWT 경로 idle 세션 타임아웃 적용** — `_resolve_jwt_token_info` + `/refresh` 엔드포인트에 세션 타임아웃 검증 연결.
- **[HIGH] GitLab OIDC nonce 검증 추가** — authorize URL에 nonce 포함, callback에서 id_token 클레임 검증. 토큰 재생 공격 차단.
- **[HIGH] X-Auth-Token 레거시 인증 경로 제거** — 바인딩·블랙리스트를 우회하는 X-Auth-Token 경로 전면 제거. Bearer JWT 단일 인증으로 통일.
- **[MEDIUM] token-binding fail-closed 전환** — 바인딩 검사 예외 시 401 반환. 알 수 없는 binding mode 설정 시 시작 거부.
- **[MEDIUM] 기타** — SD 토큰 `hmac.compare_digest` 적용, 세션 소유권 이중 검증, 이메일 HTML 인젝션 방어, Trove 로그 비밀번호 redact.
- **admin_legacy_project_policy 기본값 False** — system:all 스코프만 시스템 관리자 인정. `backend/scripts/bootstrap_system_admin.py` 마이그레이션 CLI 신규.

### Added

- **세션 기기정보 표시** — 로그인 기기 타입·OS 세션 목록 표시. 개별 세션 삭제 지원.
- **관리자 사용자 목록 강화** — 검색·정렬·필터·통계 카드(전체/활성/비활성)·최근 변경 로그 추가.
- **토큰 출처 바인딩** — IP + 기기 지문 기반 토큰 바인딩. 블랙리스트·전체 로그아웃·Keystone 직접 폐기 지원.
- **활동 로그 미들웨어** — CRUD 자동 로깅 미들웨어 도입. 프로젝트 상세 GET 엔드포인트 추가.
- **DB 백업 관리 페이지** — APScheduler cron 스케줄링 + 복원 모달 UI.
- **federated 사용자 패스워드 변경 카드 숨기기** — OIDC/외부 로그인 사용자에게 비밀번호 변경 UI 미노출.

### Fixed

- **trusted_proxies 기본값 복원** — loopback 전용(`127.0.0.1/32,::1/128`)으로 복원. Docker 프록시 설정 가이드 추가.
- **DB 백업 타임아웃 false-negative 교정** — 백업 생성 타임아웃 오감지 수정 + 에러 노출 개선.
- **프론트엔드 이름 버튼 hover 색상 복구**.
- **모바일 헤더 정리** — 스탯 타일 3개·breadcrumb 단축·페이지 크기 고정.
- **모바일 목록 이름 컬럼** — 화면 폭 2/3 제한·말줄임 처리.
- **쿼터 한도 안내** — 쿼터 초과 메시지를 관리자 문의로 변경.

### Changed

- **캐시 기본값 OFF** — 캐시 opt-in(`?cache=true`) 방식 전환. write-through/patch_list 헬퍼 추가.
- **프론트엔드 포트 3080** — Docker/Kubernetes/Kolla 전반 프론트엔드 포트 3000 → 3080 통일. K8s deployment(containerPort, PORT env, 3개 probe), Service, Ingress, ConfigMap, docker-compose.prod, kolla defaults, generate_k8s.py, config.py 기본값 모두 갱신.
- **이름 셀 클릭 영역 확장** — 아이콘+텍스트+빈공간 전체로 확장.

---

## [1.14.7] - 2026-06-04

### Added

- **Notion 자동 동기화 워커** — 주기적 Notion 동기화를 담당하는 경량 독립 워커 컨테이너 추가. 기본 간격 30분, `afterglow-worker` 이미지로 분리 배포.

### Fixed

- **Notion 워커 timezone 버그** — MySQL naive datetime 비교 시 TypeError 묵살로 매 60초마다 재동기화되는 문제 수정.
- **Notion 워커 DB 연결** — `settings.database` → `settings.database_url` (flat 키), `await init_db` → `init_db` (동기) 수정.
- **Notion 동기화 시각 표시** — 프론트엔드에서 UTC 문자열 대신 현지 시각으로 표시.
- **빌드 현황 테이블** — sticky 헤더의 `border-collapse` 충돌로 스크롤 시 구분선이 사라지는 문제 및 긴 `library_id`로 인한 수평 스크롤바 유발 수정.

### Changed

- **빌드 현황 UI** — 테이블 높이를 `max-h-80`으로 제한하고 내부 스크롤 추가. 목록이 많아도 페이지가 길어지지 않음.
- **목록 행 클릭 UX** — 행 전체 클릭 → 이름 영역(링크)만 상세 이동으로 통일. 체크박스·액션 버튼과의 클릭 충돌 제거.

### Dependencies

- `vitest` 3 → 4, `@vitest/coverage-v8` 3 → 4 (메이저 업그레이드, 237 테스트 통과).

---

## [1.14.1] - 2026-05-09

### CI / 인프라

`v1.14.0` release pipeline 이 두 단계에서 fail 하여, 동일 보안 패치 + workflow
fix 를 묶은 정식 release 로 1.14.1 발행.

- **`Apply tag version` 스텝의 npm not found** (PR #18) — `docker-build.yml` 에
  tag push 일 때만 `actions/setup-node@v4` 추가
- **arm64 self-hosted macos runner 의 uv cache lock race** (PR #19) —
  backend/frontend 두 잡이 동일 `~/.cache/uv/.lock` 동시 접근 → 300s timeout.
  `astral-sh/setup-uv` 의 `enable-cache` 를 `${{ matrix.arch == 'amd64' }}` 로
  분기 (linux runner 별도 인스턴스만 캐시).

`v1.14.0` 의 ghcr 이미지 (`-amd64`/`-arm64` single-platform 만 푸시되고
멀티아치 manifest 미생성) 는 broken release 로 두고 1.14.1 을 정식 사용.

보안 패치 내용은 1.14.0 과 동일 (PR #17). 상세는 아래 참조.

---

## [1.14.0] - 2026-05-09 (broken release)

> ⚠️ 이 release 는 CI pipeline fail 로 ghcr 의 멀티아치 `:v1.14.0` manifest 가
> 만들어지지 않은 broken release 입니다. 동일 변경사항을 1.14.1 로 재발행했으니
> [1.14.1](#1141---2026-05-09) 을 사용하세요.

### 보안 (Security) — PR-A + PR-B (2차 보안 패치)

1차 PR (Critical 5 + High 13) 후 잔존 취약점 전수 조사로 식별된
신규 Critical 5 + High 7 + Medium 11 + Low 9 중 최우선 카테고리 처리.

#### Defense-in-depth IDOR 가드

OpenStack RBAC (project-scoped Keystone token) 이 1차 방어선이지만, policy 가
광범위하거나 admin 토큰 누설 시 백엔드에서 한번 더 차단하도록 `assert_resource_owner`
헬퍼를 mutation/detail 엔드포인트에 일관 적용.

- **Network/Router/SG/FIP/Subnet** — `GET`/`DELETE`/`UPDATE` (외부·공유 네트워크 면제)
- **Loadbalancer** — LB/listener/pool/member/health-monitor (lb_id sub-path 모두)
- **Database (Trove)** — instance/databases/users/backups + restore from backup;
  특히 `enable_root_user` (root password 발급) cross-project 차단
- **Storage (Cinder)** — volume/snapshot/backup + transfer endpoint
- **Object Storage** — 신규 컨테이너 생성 시 `X-Container-Meta-Owner-Project-Id`
  자동 부착 (Swift account 모델이 1차 방어, metadata 는 운영 도구 토대)
- **File Storage (Manila)** — share access-rule (list/grant/revoke) 의 owner 검증
  비대칭 해소 — 다른 프로젝트 share 에 IP rule 추가로 cross-tenant CephFS mount
  가능했던 케이스 차단

#### K3s 보안 강화

- **Kubeconfig 다운로드 audit log** — 매 GET 마다 `audit_log.rec(action="kubeconfig_download")`
  + source IP 기록. 토큰 탈취 시 forensic 추적 가능.
- **Callback source IP 로깅** — `_get_real_ip` (1차 PR 의 `trusted_proxies` 검증)
  으로 추출한 source IP 를 callback 로그에 기록. body.server_ip 와 불일치 시 warning.
- **HKDF v3 sub-key 도메인 분리** — 단일 마스터키로 4종 데이터
  (kubeconfig / node_token / notion / manager_password) 를 암호화하지만,
  HKDF-SHA256 으로 도메인별 sub-key 파생 → cross-domain decrypt 불가 (key separation).
- **v2/legacy ciphertext fallback 유지 + deprecation warning** — 다음 PR 에서
  마이그레이션 스크립트와 함께 제거 예정.

#### Health Bearer 토큰 lifetime

- `_TOKEN_TTL`: **30일 sliding → 7일 절대 만료**. 이전엔 매 호출마다 TTL 갱신되어
  사실상 영구 토큰이었음 — VM userdata 노출 시 무기한 cephx rotate 권한.
- 7일 이상 살아있는 인스턴스는 health_check.sh 가 자동 재발급.

### 변경 (Changed)

- `backend/tests/conftest.py` — `mock_conn` fixture 가 SDK `get_*` 응답을
  caller-owned 자원으로 default stub. cross-project 거부 테스트는 `.return_value`
  override 로 작성.

### 검증

- 단위 테스트: **1247 passed, 20 skipped**
- ruff lint + format check: 모두 통과
- advisor 검토 반영: object-storage 검증은 metadata 부착만 (회귀 회피),
  kubeconfig redemption URL 신설 제외 (URL artifact leak 회피),
  v2/legacy crypto 즉시 제거 회피 (배포 사고 방지)

### 마이그레이션 가이드

이 릴리스는 backward-compatible 입니다. 기존 v1/v2 ciphertext 는 자동으로
복호화되며 deprecation warning 만 로그에 1회 (도메인 단위) 기록됩니다.
신규 암호화는 모두 v3 prefix.

다음 릴리스에서 v2/legacy fallback 이 제거되므로 그 전에 마이그레이션 스크립트
(별도 PR 제공 예정) 로 batch re-encrypt 권장.

### 범위 외 (후속 PR 예정)

- PR-C: background task token lifetime + cephx rotate race lock
- PR-D: Frontend localStorage 토큰 → HttpOnly cookie + CSP nonce
- PR-E: K8s securityContext + NetworkPolicy + digest pin + HAProxy non-root
- PR-F: CI scanning (bun audit / pip-audit / trivy) + dependabot
- PR-G: Manila CSI application credential + extend-session CSRF + WebSocket subprotocol
- PR-H: Low 항목 일괄 (SECRET_KEY 엔트로피, Grafana JWT TTL, SecretStr 등)
- v2/legacy crypto fallback 제거 + 마이그레이션 스크립트

상세: [docs/releases/v1.14.0.md](docs/releases/v1.14.0.md), [docs/security.md](docs/security.md)

---

## [1.13.9] - 2026-05-07 이전

이 릴리스 이전 변경사항은 [git tag history](https://github.com/openstack-afterglow/openstack-afterglow/tags)
와 commit log 를 참고하세요. CHANGELOG 정식 운영은 1.14.0 부터 시작합니다.
