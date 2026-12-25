# 예약 VPN

사설 IP만 있는 상주 GPU 인스턴스에 예약자가 접속하도록 Waygate 게이트웨이와 WireGuard 설정을 자동으로 준비하는 기능입니다. 사용 방법은 [사용자 가이드](user-guide.md), 요청 형식은 [인스턴스 API](api/instances.md#예약-vpn)에 있습니다.

## 필요한 조건

- **Waygate:** 목적지 제한(`allowed_destinations`, `supports_destination_policy`)을 지원하는 버전과 에이전트가 필요합니다. 없으면 기능이 숨겨집니다.
- **프로젝트 멤버십:** Waygate는 설정 파일의 소유자가 게이트웨이 프로젝트의 활성 멤버여야 발급합니다. 멤버가 아닌 예약자에게는 권한 안내가 표시되고 아무 접속도 열리지 않습니다.
- **관리 네트워크:** Afterglow가 계정과 키를 넣을 때 쓰는 경로입니다. 아래 [관리 경로 설정](#관리-경로-설정)이 없으면 사설 IP 전용(`vpn_only`) 등록을 거부합니다. 컨트롤러에서 테넌트 네트워크로 가는 경로는 필요 없습니다.
- **프로젝트 자원:** 사설 IP 전용 인스턴스마다 관리 네트워크의 floating IP 하나와 보안 그룹 하나를 프로젝트 할당량에서 씁니다.

기존 인스턴스를 연결(`linked`)한 경우에는 Neutron을 바꾸지 않습니다. 연결한 인스턴스에 공인 IP가 없으면 이전과 같이 Afterglow 서버가 사설 IP에 직접 접속할 수 있어야 하고, 게이트웨이 주소에서 오는 TCP 22와 추가 포트를 매니저가 직접 허용해야 합니다.

## 관리 경로 설정

`afterglow.conf`의 `[reservation_vpn]`에 두 값을 모두 넣습니다.

| 키 | 값 |
|---|---|
| `management_network_id` | 컨트롤러가 접속할 수 있는 외부 네트워크의 UUID. 외부 네트워크가 여러 개여도 자동으로 고르지 않습니다. |
| `management_source_cidrs` | 관리 SSH를 보내는 컨트롤러의 IPv4 주소 또는 CIDR(쉼표 구분). 위 네트워크에 **도착할 때**의 출발지 주소이며 `0.0.0.0/0`은 거부합니다. |

- **Kolla:** `afterglow_reservation_vpn_management_network_id`, `afterglow_reservation_vpn_management_source_cidrs`
- **Helm:** `reservationVpn.managementNetworkId`, `reservationVpn.managementSourceCidrs`. Pod의 접속은 보통 노드 주소로 바뀌므로 SSH를 보내는 worker가 실행될 수 있는 모든 노드의 주소를 넣습니다.
- **환경 변수:** `RESERVATION_VPN_MANAGEMENT_NETWORK_ID`, `RESERVATION_VPN_MANAGEMENT_SOURCE_CIDRS`

테넌트 네트워크의 라우터는 외부 게이트웨이가 같은 관리 네트워크여야 합니다. 다르면 floating IP를 붙일 수 없어 등록할 때 거부합니다.

출발지 주소는 각 컨트롤러에서 `ip route get <관리 네트워크의 주소>`의 `src`로 찾습니다. 중간에 NAT가 있으면 NAT 뒤의 주소를 넣습니다. Neutron의 L3 에이전트와 OVN은 라우터의 외부 게이트웨이로 들어온 floating IP 트래픽의 목적지만 바꾸므로, 보안 그룹에는 원래 출발지가 보입니다. 이 동작은 Neutron 소스로 확인했고 각 배포에서 측정한 것은 아닙니다. 설정한 뒤 첫 인스턴스가 `gpu_resident_management_address_unreachable`에 머물면 이 주소부터 확인하세요.

## 인스턴스에 만드는 것

Afterglow는 사설 IP 전용 인스턴스마다 다음을 만들고 30초마다 맞춥니다.

- **보안 그룹** `afterglow-gpu-resident-<UUID>`: 관리 출발지에서 오는 TCP 22, 인스턴스 서브넷에서 오는 TCP 22와 매니저가 추가한 포트만 엽니다. 인스턴스는 이 그룹을 붙인 채로 생성됩니다. 게이트웨이가 출발지 주소를 바꾸므로(SNAT) 사용자별 VPN 주소는 보이지 않습니다.
- **관리용 floating IP:** 설명이 `Afterglow management SSH only`로 시작합니다. 보안 그룹을 확인한 뒤에 만들며 Afterglow의 SSH에만 씁니다. 예약자와 매니저에게는 사설 IP만 안내하고, Floating IP 목록에는 관리 전용으로 표시합니다.

매니저가 고른 다른 보안 그룹은 유지합니다. 다만 관리 출발지와 인스턴스 서브넷 밖의 주소에 SSH나 추가 포트를 여는 그룹은 등록할 때 거부합니다. 나중에 열리면 그룹을 바꾸지 않고 준비 상태를 멈춘 뒤 원인을 표시합니다. 포트 보안을 끈 포트도 같습니다. 모니터링 설정으로 자동 추가되는 `default` 그룹이 SSH를 열고 있으면 붙이지 않습니다.

DB에는 새 열이 없습니다. 두 자원의 이름과 설명에 상주 인스턴스 ID가 들어 있어, 중단이나 응답 유실 뒤에는 그것을 찾아 이어 갑니다. CPU·메모리 변경은 포트를 그대로 옮기므로 주소와 그룹이 유지됩니다. 인스턴스를 제거하면 서버가 사라진 뒤 이 두 자원만 삭제합니다.

### 1.58.8에서 준비되지 않던 인스턴스

1.58.8은 사설 IP 전용 인스턴스에도 기록하지 않은 floating IP를 붙였습니다. 설정을 넣고 업그레이드하면 관리 네트워크에 있는 주소는 관리용으로 이어 쓰고, 다른 외부 네트워크에 있는 주소는 삭제합니다. 설명이 비어 있고 서버가 시작된 뒤 5분 안에 만들어진 주소만 대상입니다. 사람이 나중에 붙인 주소는 관리 네트워크에 있으면 쓰기만 하고 삭제하지 않습니다. 다시 만들지 않고 그대로 제거해도 됩니다.

## 동작 순서

1. 예약하면 예약자의 토큰으로 네트워크별 게이트웨이를 만들거나 기존 것을 씁니다. Afterglow가 만든 게이트웨이만 재사용하고, 사용자가 Waygate에서 직접 만든 것은 건드리지 않습니다.
2. worker가 예약자마다 client를 하나 만듭니다. 처음에는 아무 목적지도 열지 않습니다.
3. 예약이 시작되면 선택한 인스턴스만 게이트웨이에서 엽니다. 끝나거나 취소되면 닫고, 남은 예약이 없으면 client를 끕니다.
4. 게이트웨이가 변경을 적용했다고 보고할 때까지 닫힘을 다시 확인합니다.

worker는 30초마다, Waygate 에이전트는 약 15초마다 동작하므로 변경은 보통 1분 안에 적용됩니다. 예약 종료 시점에도 이 지연만큼 접속이 남을 수 있습니다. 게스트의 SSH 계정 회수는 VPN과 별개로 진행됩니다.

## 문제가 생겼을 때

| 화면 또는 코드 | 의미와 조치 |
|---|---|
| `gateway.unsupported`, `enforcement_unconfirmed` | 게이트웨이가 제한을 적용한다고 확인하지 못했습니다. 에이전트가 회복되면 자동으로 풀립니다. 계속되면 매니저가 게이트웨이를 삭제하고 다시 준비합니다. |
| `withdrawal_unconfirmed` | Waygate에는 닫힘이 저장됐지만 게이트웨이 VM이 적용을 확인하지 않았습니다. 자동으로 다시 확인합니다. VM이 멈췄다면 게이트웨이를 삭제합니다. |
| `destination_refused` | Waygate가 인스턴스 주소를 거부했습니다. Waygate의 터널 대역(`default_tunnel_cidr`, 기본 `10.8.0.0/24`)이 테넌트 네트워크와 겹치는지 확인합니다. |
| `delegation_unavailable` | 그 프로젝트의 상주 인스턴스 위임(trust)을 쓸 수 없어 접속을 바꾸거나 닫지 못합니다. 이 게이트웨이를 쓰는 인스턴스를 제거하고 게이트웨이를 삭제한 뒤 인스턴스를 다시 등록합니다. 급하면 Waygate에서 게이트웨이를 바로 삭제해 접속을 끊습니다. |
| `gpu_vpn_management_unconfigured` | 관리 네트워크나 출발지 주소가 설정되지 않았습니다. [관리 경로 설정](#관리-경로-설정)을 넣습니다. |
| `gpu_vpn_management_network_unrouted` | 인스턴스 네트워크의 라우터가 관리 네트워크에 연결되지 않았습니다. 라우터의 외부 게이트웨이를 바꾸거나 다른 네트워크를 고릅니다. |
| `gpu_vpn_security_group_open` | 보안 그룹이나 꺼진 포트 보안 때문에 VPN을 거치지 않는 접속이 열려 있습니다. 규칙을 지우면 자동으로 이어집니다. |
| `gpu_vpn_private_network_required` | 외부 네트워크를 골랐거나 네트워크를 찾을 수 없습니다. |
| `gpu_resident_management_address_unreachable` | 관리용 주소로 SSH에 접속하지 못했습니다. 부팅 중이면 기다립니다. 계속되면 출발지 주소, 컨트롤러에서 관리 네트워크까지의 경로, 게스트의 sshd를 확인합니다. |
| `gpu_resident_floating_ip_unavailable` | floating IP나 보안 그룹을 준비하지 못했습니다. 할당량을 확인합니다. 자동으로 다시 시도합니다. |
| `gpu_resident_security_group_in_use` | 제거하는 인스턴스의 보안 그룹을 다른 포트가 씁니다. 그 포트에서 떼면 제거가 끝납니다. |
| `gpu_resident_ssh_port_closed` | VPN을 쓰지 않는 일반 상주 인스턴스의 보안 그룹에 주소에서 오는 TCP 22를 허용하는 규칙이 없습니다. Afterglow는 열지 않습니다. 매니저가 열면 자동으로 이어집니다. |
| `gpu_resident_vpn_release_pending` | 제거하려는 인스턴스의 접속이 닫힌 것을 확인하는 중입니다. |

기능을 끄려면 먼저 게이트웨이를 삭제하세요. Waygate를 설정에서 끄면 worker가 열린 접속을 닫지만 게이트웨이 VM은 남습니다. SQL129를 모르는 이전 Afterglow로 되돌리면 접속을 닫을 worker가 없습니다.

## 한계

- **같은 서브넷:** 보안 그룹은 게이트웨이 주소 하나가 아니라 인스턴스 서브넷에서 오는 접속을 허용합니다. 같은 테넌트 네트워크의 다른 VM은 게이트웨이를 거치지 않고 SSH 포트에 닿을 수 있지만, 예약 계정의 키가 있어야 로그인할 수 있습니다.
- **프로젝트 권한:** 프로젝트 멤버는 OpenStack에서 이 보안 그룹과 floating IP를 볼 수 있고 바꿀 수도 있습니다. Afterglow는 다음 주기에 되돌리지만 그 사이의 변경은 막지 못합니다. Horizon과 OpenStack CLI에는 관리용 주소가 보통의 floating IP로 보입니다.
- **Waygate 권한:** 게이트웨이 프로젝트의 멤버는 Waygate API로 client의 목적지 제한을 직접 풀거나 제한 없는 client를 만들 수 있습니다. Afterglow는 자신이 만든 client를 다음 주기에 되돌리지만, 그 사이의 접속과 별도 client는 막지 못합니다. 같은 프로젝트 멤버 사이의 강한 격리가 필요하면 Waygate 정책에서 `waygate:client:create`, `waygate:client:update`, `waygate:client:set-enabled`를 제한해야 하지만, 상주 인스턴스 위임도 같은 권한을 쓰므로 함께 검토해야 합니다.
- **한 번만 받기:** Afterglow 화면과 API의 제한입니다. 소유자는 Waygate에서 자신의 활성 설정을 다시 받을 수 있습니다. 다른 사용자의 설정은 Waygate도 내주지 않습니다.
- **네트워크:** 인스턴스의 첫 고정 IPv4만 지원하며 IPv6는 지원하지 않습니다.
