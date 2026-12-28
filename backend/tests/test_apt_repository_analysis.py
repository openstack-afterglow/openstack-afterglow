"""Repositories by address: where a fetch may go, what a repository must prove, and which facts are shown.

Nothing here leaves the machine. Signatures are made with ``gpg`` and checked with ``gpgv``, as in production.
"""

import gzip
import hashlib
import json
import shutil
import socket
import subprocess
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from app.services import apt_formats, gpu_external_policy
from app.services import apt_repository_analysis as analysis
from app.services.mcp_control_plane import ssrf

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
JAMMY = analysis.Target("ubuntu", "22.04", "jammy", "amd64")
HOST = "repo.example.org"
URI = f"https://{HOST}/apt"
KEY_URL = f"{URI}/key.gpg"
signing = pytest.mark.skipif(
    not (shutil.which("gpg") and shutil.which("gpgv")), reason="gpg and gpgv are required for signatures"
)

# --- addresses ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ppa:git-core/ppa", ("ppa", "git-core/ppa")),
        ("  PPA:Deadsnakes ", ("ppa", "deadsnakes/ppa")),
        ("https://launchpad.net/~git-core/+archive/ubuntu/ppa", ("ppa", "git-core/ppa")),
        ("https://ppa.launchpadcontent.net/git-core/ppa/ubuntu/", ("ppa", "git-core/ppa")),
        ("docker", ("known", "docker")),
        ("https://Repo.Example.org:443/apt/", ("https", URI)),
        (
            f"deb [arch=amd64 signed-by=/x.gpg] {URI} stable main extra",
            ("https", URI, "stable", ("main", "extra")),
        ),
        (f"deb {URI} ./", ("https", URI, "./")),
    ],
)
def test_understands_what_people_write(text, expected):
    if expected[-1] == "./":
        with pytest.raises(analysis.Refused, match="suite_invalid"):
            analysis.parse_address(text)
        return
    assert analysis.parse_address(text) == analysis.Address(*expected)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (f"http://{HOST}/apt", "address_plain_http"),
        (f"deb http://{HOST}/apt stable main", "address_plain_http"),
        (f"deb [trusted=yes] {URI} stable main", "address_trusted"),
        (f"https://user:password@{HOST}/apt", "address_login"),
        (f"https://user@{HOST}/apt", "address_login"),
        ("https://example.org\\@127.0.0.1/", "address_login"),
        *(
            (text, "address_invalid")
            for text in (
                "",
                "ftp://example.org/x",
                "file:///etc",
                f"deb-src {URI} stable main",
                f"https://{HOST}:8443/apt",
                f"https://{HOST}/apt?x=1",
                f"https://{HOST}/apt#x",
                f"https://{HOST}/a/../../etc",
                f"https://{HOST}/$(id)",
                f"https://{HOST}/a b",
                "https://localhost/apt",
                "https://127.0.0.1/apt",
                "https://2130706433/apt",
                "https://0x7f.1/apt",
                "https://[::1]/apt",
                "https://169.254.169.254/latest",
                "https://mirror/apt",
                "https://exämple.org/apt",
                "https://example.org\n.evil.example/",
                "ppa:a/b/c",
                "ppa:../x",
            )
        ),
    ],
)
def test_refuses_other_addresses_before_any_connection(text, code):
    with pytest.raises(analysis.Refused, match=f"^{code}$"):
        analysis.parse_address(text)


@pytest.mark.parametrize(
    ("suite", "parts"), [("../x", ()), ("a b", ()), ("$(id)", ()), ("stable", ("a b",)), ("stable", ("m",) * 7)]
)
def test_refuses_suites_that_are_no_names(suite, parts):
    with pytest.raises(analysis.Refused, match="suite_invalid"):
        analysis.parse_address(URI, suite, parts)


def test_file_names_do_not_collide():
    names = [
        analysis.file_name("ppa", "a", "b-c"),
        analysis.file_name("ppa", "a-b", "c"),
        analysis.file_name("example.org/a", "stable"),
        analysis.file_name("example.org-a", "stable"),
        analysis.file_name("x" * 300, "stable"),
    ]
    assert len(set(names)) == 5
    assert all(analysis.re.fullmatch(analysis.gpu_resident_package_guest.SOURCE_NAME, name) for name in names)


def test_the_list_of_known_sources_is_complete():
    for item in analysis.KNOWN["sources"]:
        for target in (JAMMY, analysis.Target("ubuntu", "24.04", "noble", "arm64")):
            (known,) = [row for row in analysis.known_sources(target) if row["id"] == item["id"]]
            assert analysis.https_url(known["uri"]) == known["uri"]
            assert analysis.https_url(known["key_url"]) == known["key_url"]
            assert known["docs"].startswith("https://") and "{" not in str(known["uri"] + known["suite"])
            assert known["fingerprints"] and all(
                analysis.re.fullmatch("[0-9A-F]{40}", value) for value in known["fingerprints"]
            )
            assert known["fingerprint_source"] in {"official_key", "documented"}


# --- where a connection goes ---------------------------------------------------------


@pytest.fixture
def network(monkeypatch):
    """Names that resolve as a test says, and every connection that was tried."""
    names: dict[str, list[str]] = {}
    tried: list[str] = []

    def lookup(host, port, **options):
        if host not in names:
            raise socket.gaierror("unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in names[host]]

    async def connect(self, host, port, **options):
        tried.append(host)
        raise ssrf.httpcore.ConnectError("not in a test")

    async def ours(address):
        if address == "203.0.113.7" or address == "8.8.4.4":
            raise gpu_external_policy.Refused(gpu_external_policy.REFUSED)

    monkeypatch.setattr(ssrf.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(ssrf.AutoBackend, "connect_tcp", connect)
    monkeypatch.setattr(gpu_external_policy, "refuse_own", ours)
    return names, tried


@pytest.mark.parametrize(
    "addresses",
    [
        ["127.0.0.1"],
        ["10.0.0.5"],
        ["172.30.0.11"],
        ["192.168.1.1"],
        ["169.254.169.254"],
        ["100.64.0.1"],
        ["0.0.0.0"],
        ["::1"],
        ["::ffff:10.0.0.1"],
        ["fd00::1"],
        ["224.0.0.1"],
        ["8.8.8.8", "10.0.0.5"],  # One public answer does not help.
        ["8.8.4.4"],  # A public address of our own servers.
        [],
    ],
)
async def test_never_connects_to_an_address_that_is_not_public(network, addresses):
    names, tried = network
    names[HOST] = addresses
    with pytest.raises(analysis.Refused, match="^address_refused$"):
        await analysis.Fetcher().get(f"{URI}/x", 100)
    assert tried == []


async def test_connects_to_the_address_that_was_checked(network):
    names, tried = network
    names[HOST] = ["8.8.8.8"]
    with pytest.raises(analysis.Refused, match="^unreachable$"):
        await analysis.Fetcher().get(f"{URI}/x", 100)
    assert set(tried) == {"8.8.8.8"}


async def test_an_unknown_name_and_a_private_one_look_the_same(network):
    names, _ = network
    names["internal.example.org"] = ["10.0.0.1"]
    answers = []
    for host in ("internal.example.org", "nothing.example.org"):
        with pytest.raises(analysis.Refused) as raised:
            await analysis.Fetcher().get(f"https://{host}/x", 100)
        answers.append(str(raised.value))
    assert answers == ["address_refused"] * 2


def served(pages: dict[str, httpx.Response | bytes], seen: list | None = None) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        page = pages.get(str(request.url))
        if page is None:
            return httpx.Response(404)
        return page if isinstance(page, httpx.Response) else httpx.Response(200, stream=httpx.ByteStream(page))

    return httpx.MockTransport(answer)


def moved(place):
    return httpx.Response(302, headers={"location": place})


async def test_a_redirect_is_a_new_address_with_the_same_checks(network):
    names, tried = network
    real = ssrf.SafeAsyncTransport(resolver=analysis._public_addresses)

    class Both(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.host == HOST:
                return moved(place)
            return await real.handle_async_request(request)

    names["inside.example.org"] = ["10.0.0.1"]
    for place in (
        "https://inside.example.org/x",
        "https://127.0.0.1/x",
        "https://[::1]/x",
        "https://inside.example.org:8443/x",
        "https://user:pw@inside.example.org/x",
    ):
        with pytest.raises(analysis.Refused, match="^address_refused$"):
            await analysis.Fetcher(Both()).get(f"{URI}/x", 100)
    for place in (f"http://{HOST}/x", "file:///etc/password", "gopher://x/"):
        with pytest.raises(analysis.Refused, match="^redirect_refused$"):
            await analysis.Fetcher(Both()).get(f"{URI}/x", 100)
    assert tried == []


async def test_limits_of_one_fetch():
    seen: list = []
    fetcher = analysis.Fetcher(
        served(
            {
                f"{URI}/big": b"x" * 101,
                f"{URI}/ok": b"x" * 100,
                f"{URI}/loop": moved(f"{URI}/loop"),
                f"{URI}/away": moved("https://files.example.net/ok"),
                "https://files.example.net/ok": b"there",
                f"{URI}/broken": httpx.Response(500),
            },
            seen,
        )
    )
    assert await fetcher.get(f"{URI}/ok", 100) == b"x" * 100
    assert await fetcher.get(f"{URI}/none", 100, missing=True) is None
    assert await fetcher.get(f"{URI}/away", 100) == b"there" and fetcher.hosts == {"files.example.net"}
    for page, code in (
        ("big", "too_large"),
        ("loop", "redirect_refused"),
        ("none", "not_found"),
        ("broken", "unreachable"),
    ):
        with pytest.raises(analysis.Refused, match=f"^{code}$"):
            await fetcher.get(f"{URI}/{page}", 100)
    for request in seen:
        assert not {"authorization", "cookie", "x-auth-token"} & set(request.headers)
        assert request.headers["accept-encoding"] == "identity"
    with pytest.raises(analysis.Refused, match="^too_many_files$"):
        for _ in range(analysis.MAX_FETCHES):
            await fetcher.get(f"{URI}/ok", 100)


# --- a signed repository ------------------------------------------------------------------


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    """name -> (home, binary keyring, fingerprint)"""
    made = {}
    for name, extra in (("good", []), ("other", []), ("weak", ["rsa1024"])):
        home = tmp_path_factory.mktemp("gpg", numbered=True)
        home.chmod(0o700)
        base = ["gpg", "--homedir", str(home), "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", ""]
        subprocess.run(
            [*base, "--quick-gen-key", f"tarsus {name} <t@example.org>", *(extra or ["rsa2048"]), "sign", "never"],
            check=True,
            capture_output=True,
        )
        ring = subprocess.run([*base, "--export"], check=True, capture_output=True).stdout
        made[name] = (base, ring, apt_formats.keys(ring)[0]["fingerprint"])
    yield made
    for base, _, _ in made.values():
        subprocess.run(["gpgconf", "--homedir", base[2], "--kill", "all"], capture_output=True)


PACKAGES = b"""Package: tool
Version: 2.0
Architecture: amd64
Depends: libc6 (>= 2.35), helper
Size: 1024
Installed-Size: 4096
Description: A tool

Package: tool
Version: 1.0
Architecture: amd64

Package: git
Version: 1:2.43.0-0ppa1
Architecture: amd64

Package: openssl
Version: 9.0
Architecture: amd64

Package: nvidia-driver-550
Version: 999
Architecture: amd64

Package: other
Version: 1
Architecture: arm64
"""


def publish(keys, *, signer="good", suite="jammy", key="good", index=PACKAGES, detached=False, base=None, **fields):
    """The pages of a repository, and the way to sign it."""
    place = base or f"{URI}/dists/{suite}"
    packed = gzip.compress(index)
    release = {
        "Origin": "Tarsus",
        "Label": "Tarsus",
        "Suite": suite,
        "Codename": suite,
        "Date": format_datetime(NOW - timedelta(days=2)),
        "Architectures": "amd64 arm64",
        "Components": "main",
        **fields,
    }
    folder = "" if base else "main/binary-amd64/"
    text = "".join(f"{name}: {value}\n" for name, value in release.items() if value) + (
        f"SHA256:\n {hashlib.sha256(packed).hexdigest()} {len(packed)} {folder}Packages.gz\n"
    )
    pages = {f"{place}/{folder}Packages.gz": packed}
    if signer:
        command, ring, _ = keys[signer]
        action = ["--detach-sign", "--armor"] if detached else ["--clearsign"]
        signed = subprocess.run([*command, *action], input=text.encode(), check=True, capture_output=True).stdout
        pages |= {f"{place}/Release": text.encode(), f"{place}/Release.gpg": signed} if detached else {}
        if not detached:
            pages[f"{place}/InRelease"] = signed
    else:
        pages[f"{place}/Release"] = text.encode()
    if key:
        pages[KEY_URL] = keys[key][1]
    return pages


async def look(pages, wanted=("tool",), installed=None, *, address=None, key_url=KEY_URL, target=JAMMY, now=NOW):
    return await analysis.analyse(
        address or analysis.Address("https", URI, "jammy", ("main",)),
        target,
        list(wanted),
        installed or {},
        key_url=key_url,
        transport=served(pages),
        now=now,
    )


def warnings(data):
    return {item["code"]: item["names"] for item in data["warnings"]}


@signing
@pytest.mark.parametrize("detached", [False, True])
async def test_the_facts_of_a_good_repository(keys, detached):
    installed = {"git": "1:2.34.1-1ubuntu1", "openssl": "3.0.2", "nvidia-driver-550": "550.1", "libc6": "2.35"}
    data, ring = await look(publish(keys, detached=detached), ["tool", "missing"], installed)
    assert (data["usable"], data["signature"], data["signer"]) == (True, "valid", keys["good"][2])
    assert ring == keys["good"][1] and data["keys"][0]["user_ids"] == ["tarsus good <t@example.org>"]
    assert data["release"]["date"] == "2026-12-18T12:00:00+00:00"
    assert data["release"]["architectures"] == ["amd64", "arm64"]
    tool, missing = data["packages"]
    assert [row["version"] for row in tool["versions"]] == ["2.0", "1.0"] and missing["versions"] == []
    assert tool["versions"][0]["depends"] == ["libc6 (>= 2.35)", "helper"]
    assert (tool["versions"][0]["size"], tool["versions"][0]["installed_kib"]) == (1024, 4096)
    assert [row["name"] for row in data["replaces"]] == ["git", "nvidia-driver-550", "openssl"]
    assert data["package_count"] == 4
    assert warnings(data) == {
        "package_missing": ["missing"],
        "replaces_system": ["openssl"],
        "replaces_gpu": ["nvidia-driver-550"],
    }
    assert "safe" not in json.dumps(data)


@signing
@pytest.mark.parametrize(
    ("change", "code", "state"),
    [
        ({"signer": None}, "signature_unsigned", "unsigned"),
        ({"signer": "other"}, "signature_unknown_key", "unknown_key"),
        ({"key": None}, "signature_no_key", "no_key"),
        ({"Valid-Until": format_datetime(NOW - timedelta(days=1))}, "release_expired", "valid"),
        ({"index": b""}, "no_packages", "valid"),
        ({"suite": "noble"}, "suite_missing", None),
    ],
)
async def test_what_makes_a_repository_unusable(keys, change, code, state):
    data, _ = await look(publish(keys, **change), key_url="" if change.get("key", 1) is None else KEY_URL)
    assert data["usable"] is False and data["signature"] == state
    assert [item["code"] for item in data["warnings"] if item["blocking"]] == [code]


@signing
async def test_a_changed_file_has_no_valid_signature(keys):
    pages = publish(keys)
    place = f"{URI}/dists/jammy/InRelease"
    pages[place] = pages[place].replace(b"Origin: Tarsus", b"Origin: Ubuntu")
    data, _ = await look(pages)
    assert (data["usable"], data["signature"]) == (False, "invalid")


@signing
async def test_only_what_was_signed_is_read(keys):
    """Text before and after the signed part of InRelease must not become part of the Release file."""
    pages = publish(keys)
    place = f"{URI}/dists/jammy/InRelease"
    pages[place] = b"Origin: Ubuntu\n\n" + pages[place] + b"\nOrigin: Ubuntu\n"
    data, _ = await look(pages)
    assert not data["usable"] or data["release"]["origin"] == "Tarsus"


@signing
async def test_an_index_that_is_not_the_signed_one_is_refused(keys):
    pages = publish(keys)
    pages[f"{URI}/dists/jammy/main/binary-amd64/Packages.gz"] = gzip.compress(PACKAGES + b"\nPackage: x\nVersion: 1\n")
    with pytest.raises(analysis.Refused, match="^index_differs$"):
        await look(pages)


@signing
async def test_a_bomb_in_the_index_is_refused(keys, monkeypatch):
    monkeypatch.setattr(analysis, "MAX_EXPANDED", 1 << 20)
    with pytest.raises(analysis.Refused, match="^too_large$"):
        await look(publish(keys, index=b"\n" * (8 << 20)))


@signing
async def test_warnings_that_do_not_block(keys):
    pages = publish(keys, Date=format_datetime(NOW - timedelta(days=500)))
    data, _ = await look(pages)
    assert data["usable"] and warnings(data) == {"old": ["2025-08-07"]}
    data, _ = await look(publish(keys, suite="focal"), address=analysis.Address("https", URI, "focal", ("main",)))
    assert data["usable"] and warnings(data) == {"other_system": ["focal"]}
    data, _ = await look(publish(keys, signer="weak", key="weak"))
    assert "key_short" in warnings(data)


@signing
async def test_finds_the_suite_and_repositories_without_one(keys):
    data, _ = await look(publish(keys), address=analysis.Address("https", URI))
    assert (data["suite"], data["parts"], data["usable"]) == ("jammy", ["main"], True)
    data, _ = await look(publish(keys, base=URI), address=analysis.Address("https", URI))
    assert (data["suite"], data["parts"], data["usable"]) == ("/", [], True)


@signing
async def test_a_known_source_needs_the_known_key(keys, monkeypatch):
    known = {
        **analysis.KNOWN["sources"][0],
        "id": "tarsus",
        "uri": URI,
        "suite": "{codename}",
        "components": ["main"],
        "key_url": KEY_URL,
        "fingerprints": [keys["good"][2]],
    }
    monkeypatch.setitem(analysis.KNOWN, "sources", [known])
    for address in (analysis.Address("known", "tarsus"), analysis.Address("https", URI)):
        data, _ = await look(publish(keys), address=address, key_url="")
        assert data["usable"] and data["known"] == "tarsus" and warnings(data) == {}
    data, _ = await look(publish(keys, signer="other", key="other"), address=analysis.Address("known", "tarsus"))
    assert not data["usable"] and warnings(data)["key_unexpected"] == [keys["other"][2]]


@signing
async def test_a_ppa_is_described_by_launchpad(keys):
    page = f"{analysis.LAUNCHPAD}~tarsus/+archive/ubuntu/tools"
    _, ring, fingerprint = keys["good"]
    armored = subprocess.run([*keys["good"][0], "--export", "--armor"], check=True, capture_output=True).stdout
    base = f"https://{analysis.PPA_HOST}/tarsus/tools/ubuntu/dists/jammy"
    pages = {
        place.replace(f"{URI}/dists/jammy", base): body
        for place, body in publish(keys, Origin="LP-PPA-tarsus-tools").items()
    }
    pages[page] = json.dumps({"displayname": "Tools", "signing_key_fingerprint": fingerprint}).encode()
    pages[f"{page}?ws.op=getSigningKeyData"] = json.dumps(armored.decode()).encode()
    address = analysis.parse_address("ppa:tarsus/tools")
    data, found = await look(pages, address=address, key_url="")
    assert data["usable"] and found == ring and data["pin"] == "release:LP-PPA-tarsus-tools"
    assert (data["owner"], data["title"], data["address"]) == ("tarsus", "Tools", "ppa:tarsus/tools")
    # Another key than Launchpad names.
    pages[page] = json.dumps({"displayname": "Tools", "signing_key_fingerprint": "A" * 40}).encode()
    data, _ = await look(pages, address=address, key_url="")
    assert not data["usable"] and "key_unexpected" in warnings(data)
    del pages[page]
    with pytest.raises(analysis.Refused, match="^ppa_not_found$"):
        await look(pages, address=address, key_url="")


@pytest.mark.parametrize(
    "body", [b"[]", b"<html>", b'{"signing_key_fingerprint": 5}', b"null", b"[" * 100_000], ids=range(5)
)
async def test_nonsense_from_the_ppa_page(body):
    page = f"{analysis.LAUNCHPAD}~tarsus/+archive/ubuntu/tools"
    pages = {page: body, f"{page}?ws.op=getSigningKeyData": b'"no key"'}
    with pytest.raises(analysis.Refused):
        await look(pages, address=analysis.Address("ppa", "tarsus/tools"), key_url="")


async def test_a_key_page_without_a_key(monkeypatch):
    with pytest.raises(analysis.Refused, match="^content_invalid$"):
        await look({KEY_URL: b"<html>Please log in</html>"})


async def test_without_gpgv_nothing_is_valid(monkeypatch):
    monkeypatch.setattr(analysis.shutil, "which", lambda *args, **options: None)
    assert analysis.verify(b"x", b"y")["state"] == "unavailable"


@pytest.mark.parametrize(
    ("name", "known", "expected"),
    [
        ("git-cor/ppa", ["git-core/ppa"], "git-core/ppa"),
        ("deadsnkaes/ppa", ["deadsnakes/ppa"], "deadsnakes/ppa"),
        ("download.dokcer.com", ["download.docker.com"], "download.docker.com"),
        ("git-core/ppa", ["git-core/ppa"], None),
        ("vlc", ["vim"], None),
        ("nodejs", ["nginx"], None),
        ("pythno3", ["python3"], "python3"),
    ],
)
def test_names_close_to_known_ones(name, known, expected):
    assert analysis.similar(name, known) == expected


async def test_similar_names_are_a_warning():
    target = JAMMY
    pages = {KEY_URL: b""}
    described = {"known": None, "uri": "https://download.dokcer.com/linux/ubuntu"}
    found = dict(analysis._lookalikes(analysis.Address("https", ""), described, ["ngnix", "nginx"], {}))
    assert found == {"download.dokcer.com": "download.docker.com", "ngnix": "nginx"}
    assert pages and target


async def test_a_slow_repository_ends(monkeypatch):
    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await analysis.asyncio.sleep(30)

    monkeypatch.setattr(analysis, "TOTAL_SECONDS", 0.1)
    with pytest.raises(analysis.Refused, match="^unreachable$"):
        await analysis.analyse(analysis.Address("https", URI), JAMMY, [], {}, transport=Slow())
