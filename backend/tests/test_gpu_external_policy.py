"""Which addresses Afterglow contacts for a server outside of OpenStack, and every way around that rule we know of."""

import ipaddress
import socket
from types import SimpleNamespace

import pytest

from app.config import Settings, get_settings
from app.services import gpu_external_policy as policy

MANAGEMENT = "172.30.0.0/16"
CONTROLLERS = ("172.30.0.11", "172.30.0.12", "172.30.0.13")
NAMES = {
    "controller1": "172.30.0.11",
    "controller2": "172.30.0.12",
    "compute1": "172.30.0.101",
    "db.example": "172.30.0.254",
    "keystone.example": "172.30.0.253",
}


class Cloud:
    def __init__(self):
        self.endpoints = ["https://keystone.example:5000/v3", "http://172.30.0.253:8774/v2.1"]
        self.services = ["controller1", "controller2", "compute1"]
        self.hypervisors = [
            SimpleNamespace(name="compute1", host_ip="172.30.0.101", service_details={"host": "compute1"})
        ]
        self.floating = ["172.30.100.20"]
        self.ports = [
            ("172.30.100.30", "compute:nova", "server"),
            ("172.30.100.31", "network:router_gateway", "router"),
            ("172.30.100.32", "", ""),
        ]
        self.calls = 0
        self.fail = False
        self.identity = SimpleNamespace(endpoints=lambda: [SimpleNamespace(url=url) for url in self.endpoints])
        self.compute = SimpleNamespace(
            services=lambda: [SimpleNamespace(host=host) for host in self.services],
            hypervisors=lambda details: self.hypervisors,
        )
        self.network = SimpleNamespace(
            networks=lambda is_router_external: [SimpleNamespace(id="public")],
            subnets=lambda network_id: [SimpleNamespace(gateway_ip="172.30.0.1")],
            ips=lambda floating_ip_address: [item for item in self.floating if item == floating_ip_address],
            ports=self._ports,
        )

    def _ports(self, fixed_ips):
        wanted = fixed_ips.removeprefix("ip_address=")
        return [
            SimpleNamespace(fixed_ips=[{"ip_address": address}], device_owner=owner, device_id=device)
            for address, owner, device in self.ports
            if address.startswith(wanted)  # Some Neutron plugins match loosely.
        ]

    def close(self):
        pass


@pytest.fixture
def cloud(monkeypatch):
    policy.forget()
    values = {
        "gpu_resident_external_networks": f"{MANAGEMENT},10.100.100.0/24,2001:db8::/32",
        "gpu_resident_external_denied_networks": "172.30.2.0/24,172.30.0.50/32",
        "os_auth_url": "https://keystone.example:5000/v3",
        "database_url": "mysql+aiomysql://user@db.example:3306/afterglow",
        "redis_url": "redis://172.30.0.13:6379/0",
        "reservation_vpn_management_network_id": "",
    }
    for key, value in values.items():
        monkeypatch.setitem(get_settings().__dict__, key, value)
    found = Cloud()

    def with_cloud(function, *arguments):
        found.calls += 1
        if found.fail:
            raise ConnectionError("Nova is down")
        return function(found, *arguments)

    def getaddrinfo(host, _port):
        try:
            return [(None, None, None, None, (str(ipaddress.ip_address(host)), 0))]
        except ValueError:
            pass
        if host not in NAMES:
            raise socket.gaierror
        return [(None, None, None, None, (NAMES[host], 0))]

    async def run_native(function, *arguments):
        return function(*arguments)

    monkeypatch.setattr(policy, "_with_cloud", with_cloud)
    monkeypatch.setattr(policy, "run_native", run_native)
    monkeypatch.setattr(policy, "_local_addresses", lambda: {ipaddress.ip_address("172.30.0.12")})
    monkeypatch.setattr(policy.socket, "getaddrinfo", getaddrinfo)
    yield found
    policy.forget()


async def refused(address, *, registering=True) -> str:
    with pytest.raises(policy.Refused) as caught:
        await policy.require(address, registering=registering)
    return str(caught.value)


async def test_an_address_in_an_allowed_network_is_accepted(cloud):
    assert await policy.require(" 172.30.7.8 ", registering=True) == "172.30.7.8"
    assert await policy.require("2001:DB8::0:5", registering=True) == "2001:db8::5"
    # A port that only reserves the address belongs to no server of this cloud.
    assert await policy.require("172.30.100.32", registering=True) == "172.30.100.32"


async def test_without_a_setting_the_feature_is_off_and_nothing_is_looked_up(cloud, monkeypatch):
    assert Settings.model_fields["gpu_resident_external_networks"].default == ""
    assert Settings.model_fields["gpu_resident_external_denied_networks"].default == ""
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "")
    assert not policy.enabled()
    assert await refused("172.30.7.8") == policy.DISABLED
    assert cloud.calls == 0


@pytest.mark.parametrize("value", ["10.0.0.0/33", "example.org", "10.0.0.1/8"])
@pytest.mark.parametrize("key", ["gpu_resident_external_networks", "gpu_resident_external_denied_networks"])
def test_the_settings_accept_networks_only(key, value):
    with pytest.raises(ValueError, match="must be comma-separated IP addresses or CIDRs"):
        Settings(**{key: value})
    assert getattr(Settings(**{key: "10.0.0.0/8, 10.0.0.1"}), key) == "10.0.0.0/8,10.0.0.1/32"


@pytest.mark.parametrize(
    "address",
    [
        *CONTROLLERS,
        "172.30.0.253",  # service endpoint
        "172.30.0.254",  # database
        "172.30.0.101",  # compute node
        "172.30.0.1",  # gateway
        "172.30.2.9",  # denied network
        "172.30.0.50",  # denied host
        "172.30.100.31",  # router
        "172.31.0.5",  # not allowed
    ],
)
async def test_an_allowed_wide_network_does_not_open_the_infrastructure_in_it(cloud, address):
    assert await refused(address) == policy.REFUSED
    assert await refused(f"::ffff:{address}") == policy.REFUSED


@pytest.mark.parametrize("address", ["172.30.100.20", "172.30.100.30", "::ffff:172.30.100.30"])
async def test_a_server_or_floating_ip_of_this_cloud_is_to_be_linked(cloud, address):
    assert await refused(address) == policy.OPENSTACK


async def test_a_loose_answer_of_neutron_does_not_refuse_a_neighbour(cloud):
    assert await policy.require("172.30.100.3", registering=True) == "172.30.100.3"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "::127.0.0.1",
        "0.0.0.0",
        "::",
        "0.1.2.3",
        "169.254.169.254",
        "::ffff:169.254.169.254",
        "::ffff:a9fe:a9fe",
        "64:ff9b::a9fe:a9fe",
        "2002:a9fe:a9fe::1",
        "fd00:ec2::254",
        "fe80::1",
        "fe80::1%eth0",
        "2001:db8::1%eth0",
        "224.0.0.1",
        "ff02::1",
        "255.255.255.255",
        "240.0.0.1",
        "100.100.100.200",
    ],
)
async def test_these_are_refused_even_when_everything_is_allowed(cloud, monkeypatch, address):
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "0.0.0.0/0,::/0")
    assert await refused(address) == policy.REFUSED
    assert cloud.calls == 0


@pytest.mark.parametrize(
    "name",
    ["localhost", "controller1", "db.example", "172.30.0.11.nip.io", "2130706433", "0x7f.1", "127.1", "0177.0.0.1", ""],
)
async def test_names_and_odd_notations_are_refused_without_resolving_them(cloud, monkeypatch, name):
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_networks", "0.0.0.0/0,::/0")
    monkeypatch.setattr(policy.socket, "getaddrinfo", lambda *_: pytest.fail("a name was resolved"))
    assert await refused(name) == policy.REFUSED


async def test_deny_wins_over_allow_for_the_same_network(cloud, monkeypatch):
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_denied_networks", MANAGEMENT)
    assert await refused("172.30.7.8") == policy.REFUSED


async def test_a_failed_lookup_refuses_a_registration(cloud, monkeypatch):
    cloud.fail = True
    assert await refused("172.30.7.8") == policy.UNVERIFIED
    assert await refused("172.30.7.8", registering=False) == policy.UNVERIFIED


@pytest.mark.parametrize(
    "broken",
    [
        lambda cloud: cloud.services.append("controller-nobody-knows"),
        lambda cloud: cloud.endpoints.append("http://unknown.example:80"),
        lambda cloud: cloud.services.clear(),
        lambda cloud: cloud.endpoints.clear(),
    ],
)
async def test_an_incomplete_lookup_refuses_too(cloud, broken):
    broken(cloud)
    assert await refused("172.30.7.8") == policy.UNVERIFIED


async def test_a_controller_known_only_as_loopback_is_not_taken_for_known(cloud, monkeypatch):
    monkeypatch.setitem(NAMES, "controller2", "127.0.1.1")
    assert await refused("172.30.7.8") == policy.UNVERIFIED


async def test_a_registered_server_survives_a_short_outage_but_not_a_long_one(cloud, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(policy.time, "monotonic", lambda: clock[0])
    await policy.require("172.30.7.8")
    calls = cloud.calls
    await policy.require("172.30.7.8")
    assert cloud.calls == calls
    cloud.fail = True
    clock[0] += policy.FRESH_SECONDS + 1
    assert await policy.require("172.30.7.8") == "172.30.7.8"
    assert await refused("172.30.7.8") == policy.UNVERIFIED  # A registration needs a fresh answer.
    clock[0] += policy.STALE_SECONDS
    assert await refused("172.30.7.8", registering=False) == policy.UNVERIFIED


async def test_changed_settings_apply_to_the_next_connection(cloud, monkeypatch):
    await policy.require("172.30.7.8")
    monkeypatch.setitem(get_settings().__dict__, "gpu_resident_external_denied_networks", "172.30.7.0/24")
    assert await refused("172.30.7.8", registering=False) == policy.REFUSED


def test_the_addresses_of_this_machine_are_read_from_the_kernel(monkeypatch, tmp_path):
    (tmp_path / "fib_trie").write_text(
        "Local:\n  +-- 0.0.0.0/0 3 0 5\n     |-- 127.0.0.1\n        /32 host LOCAL\n"
        "     |-- 172.30.0.12\n        /32 host LOCAL\n     |-- 172.30.255.255\n        /32 link BROADCAST\n"
    )
    (tmp_path / "route").write_text(
        "Iface Destination Gateway\neth0 00000000 01001EAC 0003\neth0 00001EAC 00000000 0001\n"
    )
    (tmp_path / "if_inet6").write_text("fd000000000000000000000000000012 02 40 00 80 eth0\n")
    real = policy.Path
    monkeypatch.setattr(policy, "Path", lambda value: tmp_path if value == "/proc/net" else real(value))
    assert set(map(str, policy._local_addresses())) == {"127.0.0.1", "172.30.0.12", "172.30.0.1", "fd00::12"}
    (tmp_path / "fib_trie").write_text("     |-- 127.0.0.1\n        /32 host LOCAL\n")
    (tmp_path / "route").write_text("Iface\n")
    (tmp_path / "if_inet6").unlink()
    with pytest.raises(policy._Unknown):
        policy._local_addresses()
