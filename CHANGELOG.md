# Changelog

이 프로젝트의 모든 주요 변경사항은 이 파일에 기록됩니다.

형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 1.1.0 을 따르며,
프로젝트는 [SemVer](https://semver.org/lang/ko/) 2.0.0 을 따릅니다.

## [Unreleased]

### Changed

- 관리자 하이퍼바이저 상세의 VM 목록을 하나로 합쳤습니다. 위쪽 칩 목록을 없애고, 한 목록에서 도메인·프로젝트는 이름으로, 서버는 짧은 ID로 보여줍니다(전체 ID는 마우스를 올리거나 눌러 복사). 열마다 있던 정렬·필터 버튼 대신 설정 아이콘 하나와, 이름·ID·도메인·프로젝트·상태·Flavor를 함께 찾는 검색창 하나를 둡니다.
- The VM list in the administrator hypervisor detail is now a single list. The chip list above it is gone; domains and projects show by name and servers by short ID, with full IDs on hover and copy. One settings icon replaces the per-column sort and filter buttons, and one search box matches name, ID, domain, project, status and flavor.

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
- The ring and glyphs 