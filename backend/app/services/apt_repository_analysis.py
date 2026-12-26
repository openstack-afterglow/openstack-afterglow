"""Look at an apt repository by its address, without touching any instance.

Somebody types the address, and the controllers have a route to networks that this person has not. So only HTTPS on the
usual port is used, every connection goes to a public address that was resolved and checked for that connection, none of
our own servers is contacted, and every redirect is a new address with the same checks. Sizes, times and the number of
fetches are limited, and what comes back is read by ``apt_formats``.

The result states facts. Nothing here says that a repository or a package is safe.
"""

import asyncio
import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from app.services import apt_formats, gpu_external_policy, gpu_resident_package_guest
from app.services.mcp_control_plane import ssrf

LOG = logging.getLogger(__name__)
KNOWN = json.loads((Path(__file__).parent / "apt_known_sources.json").read_text())
LAUNCHPAD = "https://api.launchpad.net/devel/"
PPA_HOST = "ppa.launchpadcontent.net"

TOTAL_SECONDS = 60
FETCH_SECONDS = 30
MAX_REDIRECTS = 3
MAX_FETCHES = 24
MAX_META = 4 * 1024 * 1024
MAX_INDEX = 24 * 1024 * 1024
MAX_EXPANDED = 96 * 1024 * 1024
MAX_COMPONENTS = 6
MAX_ROWS = 300
STALE = timedelta(days=365)
PARALLEL = 2

CODENAMES = {
    ("ubuntu", "18.04"): "bionic",
    ("ubuntu", "20.04"): "focal",
    ("ubuntu", "22.04"): "jammy",
    ("ubuntu", "24.04"): "noble",
    ("ubuntu", "26.04"): "resolute",
    ("debian", "11"): "bullseye",
    ("debian", "12"): "bookworm",
    ("debian", "13"): "trixie",
}
MACHINES = {"amd64": "x86_64", "arm64": "sbsa"}
# Replacing one of these can lock people out or keep the machine from starting.
_SYSTEM = re.compile(
    r"(libc6|libc-bin|libssl[0-9.t]+(t64)?|openssl|systemd.*|libsystemd0|udev|libudev1|init|init-system-helpers|dpkg|apt"
    r"|libapt-pkg.*|bash|dash|coreutils|util-linux|mount|login|passwd|sudo|openssh-.*|grub.*|shim.*|initramfs-tools.*"
    r"|base-files|base-passwd|perl-base|python3|python3-minimal|libpam.*|netplan\.io|network-manager|cloud-init|kmod"
    r"|libgcc-s1|libstdc\+\+6|gcc-[0-9]+-base|firmware.*|linux-firmware|ubuntu-keyring|ubuntu-advantage-tools)"
)


class Refused(Exception):
    """The address cannot be looked at. The message is a stable code."""


def system_package(name: str) -> bool:
    return _SYSTEM.fullmatch(name.partition(":")[0]) is not None


# --- addresses ------------------------------------------------------------------

_OWNER = r"[a-z0-9][a-z0-9.+-]{0,99}"
_PPA = re.compile(rf"ppa:({_OWNER})(?:/({_OWNER}))?")
_PPA_PATHS = {
    "launchpad.net": re.compile(rf"/~({_OWNER})/\+archive/ubuntu/({_OWNER})"),
    PPA_HOST: re.compile(rf"/({_OWNER})/({_OWNER})/ubuntu"),
}
_HOST = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}")


@dataclass(frozen=True)
class Target:
    """The system that the repository is meant for."""

    os: str
    version: str
    codename: str
    architecture: str


@dataclass(frozen=True)
class Address:
    kind: str  # ppa, known or https
    value: str
    suite: str = ""
    parts: tuple[str, ...] = ()


def https_url(value: str) -> str:
    """The canonical form of an HTTPS address with a public-looking host name, or ``Refused``."""
    if not re.fullmatch(r"[!-~]+", value):  # ``urlsplit`` drops line feeds and tabs without a word.
        raise Refused("address_invalid")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise Refused("address_invalid") from None
    if url.scheme == "http":
        raise Refused("address_plain_http")
    host = (url.hostname or "").rstrip(".")
    if url.username is not None or url.password is not None:
        raise Refused("address_login")
    if url.scheme != "https" or port not in (None, 443) or url.query or url.fragment or not _HOST.fullmatch(host):
        raise Refused("address_invalid")
    path = url.path.rstrip("/")
    if not re.fullmatch(gpu_resident_package_guest.REPOSITORY_URI, f"https://{host}{path}") or "/../" in f"{path}/":
        raise Refused("address_invalid")
    return f"https://{host}{path}"


def parse_address(text: str, suite: str = "", parts: tuple[str, ...] = ()) -> Address:
    """What people write: ``ppa:owner/name``, a known name, an https address, or a whole ``deb`` line."""
    text = text.strip()
    if text.startswith(("deb ", "deb\t", "deb-src ")):
        line = apt_formats.one_line_source(text)
        if line is None or line["types"] != ["deb"]:
            raise Refused("address_invalid")
        if line["trusted"]:
            raise Refused("address_trusted")
        text = line["uris"][0]
        suite, parts = suite or line["suites"][0], parts or tuple(line["components"])
    if match := _PPA.fullmatch(text.lower()):
        return Address("ppa", f"{match[1]}/{match[2] or 'ppa'}")
    if any(text.lower() == item["id"] for item in KNOWN["sources"]):
        return Address("known", text.lower())
    url = https_url(text)
    host, _, path = url.removeprefix("https://").partition("/")
    if (pattern := _PPA_PATHS.get(host)) and (match := pattern.fullmatch(f"/{path}")):
        return Address("ppa", f"{match[1]}/{match[2]}")
    if suite and not re.fullmatch(gpu_resident_package_guest.SUITE, suite) or ".." in suite:
        raise Refused("suite_invalid")
    if len(parts) > MAX_COMPONENTS or not all(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,49}", item) for item in parts
    ):
        raise Refused("suite_invalid")
    return Address("https", url, suite, tuple(parts))


def _fill(template: str, target: Target) -> str:
    return template.format(
        os=target.os,
        codename=target.codename,
        arch=target.architecture,
        machine=MACHINES.get(target.architecture, target.architecture),
        version_id=target.version,
        version=target.version.replace(".", ""),
    )


def known_sources(target: Target) -> list[dict]:
    """The official repositories that exist for this system."""
    return [
        {
            "id": item["id"],
            "title": item["title"],
            "owner": item["owner"],
            "uri": _fill(item["uri"], target),
            "suite": _fill(item["suite"], target),
            "parts": item["components"],
            "key_url": _fill(item["key_url"], target),
            "fingerprints": item["fingerprints"],
            "fingerprint_source": item["fingerprint_source"],
            "docs": item["docs"],
        }
        for item in KNOWN["sources"]
        if target.os in item.get("os", ("ubuntu", "debian"))
    ]


def file_name(*words: str) -> str:
    """The name of the files in the guest. It is unique for the address and the suite."""
    text = "-".join(words)
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    short = slug[:48].strip("-")
    if short == text and not any("-" in word for word in words):
        return short
    digest = hashlib.sha256("\n".join(words).encode()).hexdigest()
    return f"{short}-{digest[:8]}"


# --- fetching ---------------------------------------------------------------------


async def _public_addresses(host: str, port: int) -> list[str]:
    found = await ssrf.resolve_public_addresses(host, port)
    for item in found:
        await gpu_external_policy.refuse_own(item)
    return found


@dataclass
class Fetcher:
    """All connections of one analysis."""

    transport: httpx.AsyncBaseTransport | None = None
    hosts: set[str] = field(default_factory=set)
    count: int = 0

    async def get(self, url: str, limit: int, *, missing: bool = False) -> bytes | None:
        """The body, or ``None`` for a page that does not exist if ``missing`` allows it."""
        first = urlsplit(url).hostname
        try:
            async with (
                asyncio.timeout(FETCH_SECONDS),
                httpx.AsyncClient(
                    transport=self.transport or ssrf.SafeAsyncTransport(resolver=_public_addresses),
                    follow_redirects=False,
                    trust_env=False,
                    timeout=10,
                    # The files are read as they are sent, so nothing may be compressed on the way.
                    headers={"User-Agent": "Afterglow repository check", "Accept-Encoding": "identity"},
                ) as client,
            ):
                for _ in range(MAX_REDIRECTS + 1):
                    self.count += 1
                    if self.count > MAX_FETCHES:
                        raise Refused("too_many_files")
                    if urlsplit(url).scheme != "https":
                        raise Refused("redirect_refused")
                    async with client.stream("GET", url) as answer:
                        if answer.status_code in {301, 302, 303, 307, 308}:
                            url = urljoin(url, answer.headers.get("location", ""))
                            continue
                        if answer.status_code in {403, 404, 410} and missing:
                            return None
                        if answer.status_code != 200:
                            raise Refused("not_found" if answer.status_code in {403, 404, 410} else "unreachable")
                        body = bytearray()
                        async for chunk in answer.aiter_raw():
                            body += chunk
                            if len(body) > limit:
                                raise Refused("too_large")
                        if (host := urlsplit(url).hostname) != first and host:
                            self.hosts.add(host)
                        return bytes(body)
                raise Refused("redirect_refused")
        except (ssrf.SsrfBlocked, gpu_external_policy.Refused):
            # One answer for "no such name" and "a private address", so that this is no way to ask our name servers.
            raise Refused("address_refused") from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError, ValueError):
            raise Refused("unreachable") from None


# --- signatures -------------------------------------------------------------------


def verify(signed: bytes, keyring: bytes, signature: bytes | None = None) -> dict:
    """Ask ``gpgv``, the program that apt uses. Only the text that it returns was signed."""
    program = shutil.which("gpgv", path="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
    if program is None:
        return {"state": "unavailable", "signer": None, "content": None}
    with tempfile.TemporaryDirectory(prefix="afterglow-gpgv-") as folder:
        place = Path(folder)
        (place / "keys.gpg").write_bytes(keyring)
        (place / "signed").write_bytes(signed)
        command = [program, "--homedir", folder, "--status-fd", "1", "--keyring", str(place / "keys.gpg")]
        if signature is None:
            command += ["--output", str(place / "content"), str(place / "signed")]
        else:
            (place / "signature").write_bytes(signature)
            command += [str(place / "signature"), str(place / "signed")]
        try:
            done = subprocess.run(  # noqa: S603 — fixed program and arguments, only the files are foreign
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=20,
                env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
            )
        except (subprocess.TimeoutExpired, OSError):
            return {"state": "invalid", "signer": None, "content": None}
        states: list[tuple[str, str | None]] = []
        last = ""
        for line in done.stdout.decode("ascii", "replace").splitlines():
            words = line.split()
            if len(words) < 2 or words[0] != "[GNUPG:]":
                continue
            if words[1] in {"GOODSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "BADSIG", "ERRSIG"}:
                last = words[1]
                if last in {"BADSIG", "ERRSIG"}:
                    states.append(("unknown_key" if last == "ERRSIG" else "invalid", None))
            elif words[1] == "VALIDSIG" and len(words) > 11:
                weak = words[9] in {"1", "2", "3"}  # MD5, SHA-1 and RIPEMD-160
                state = {"GOODSIG": "weak" if weak else "valid", "REVKEYSIG": "revoked"}.get(last, "expired")
                states.append((state, words[11]))
        order = ("valid", "expired", "revoked", "weak", "invalid", "unknown_key")
        state, signer = min(states, key=lambda item: order.index(item[0]), default=("invalid", None))
        content = signed if signature is not None else None
        if signature is None and (place / "content").exists():
            content = (place / "content").read_bytes()
        return {"state": state, "signer": signer, "content": content if state != "invalid" else None}


def _unsigned_text(data: bytes) -> bytes:
    """The text of a clear-signed file, only to show facts about something that will not be used."""
    match = re.search(
        rb"-----BEGIN PGP SIGNED MESSAGE-----.*?\n\r?\n(.*?)\n-----BEGIN PGP SIGNATURE-----", data, re.DOTALL
    )
    return re.sub(rb"(?m)^- ", b"", match[1]) if match else data


# --- names --------------------------------------------------------------------------


def distance(a: str, b: str) -> int:
    """Insertions, deletions, substitutions and swaps of neighbours."""
    if abs(len(a) - len(b)) > 2:
        return 3
    before, row = [], list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, right in enumerate(b, 1):
            value = min(before[j] + 1, row[-1] + 1, before[j - 1] + (left != right))
            if i > 1 and j > 1 and left == b[j - 2] and a[i - 2] == right:
                value = min(value, older[j - 2] + 1)
            row.append(value)
    return row[-1]


def similar(name: str, known: list[str]) -> str | None:
    """The well-known name that this one could be mistaken for."""
    if name in known:
        return None
    return next((item for item in known if len(item) > 3 and distance(name, item) <= (1 if len(item) < 9 else 2)), None)


# --- the analysis -------------------------------------------------------------------


async def _describe(address: Address, target: Target, key_url: str, fetcher: Fetcher) -> dict:
    """Names, places and the key of the repository."""
    if address.kind == "ppa":
        owner, _, name = address.value.partition("/")
        page = f"{LAUNCHPAD}~{owner}/+archive/ubuntu/{name}"
        raw = await fetcher.get(page, 1 << 20, missing=True)
        if raw is None:
            raise Refused("ppa_not_found")
        try:
            facts = json.loads(raw)
            fingerprint = str(facts.get("signing_key_fingerprint") or "").upper()
            key = json.loads(await fetcher.get(f"{page}?ws.op=getSigningKeyData", 1 << 20) or b'""').encode()
        except (ValueError, AttributeError, RecursionError):
            raise Refused("ppa_not_found") from None
        return {
            "name": file_name("ppa", owner, name),
            "title": apt_formats.plain(str(facts.get("displayname") or address.value)),
            "owner": owner,
            "docs": f"https://launchpad.net/~{owner}/+archive/ubuntu/{name}",
            "uri": f"https://{PPA_HOST}/{owner}/{name}/ubuntu",
            "suite": target.codename,
            "parts": ["main"],
            "key_url": page,
            "key": key,
            "expected": [fingerprint] if fingerprint else [],
            "expected_source": "launchpad",
            "pin": f"release:LP-PPA-{owner}" + ("" if name == "ppa" else f"-{name}"),
            "known": None,
        }
    official = known_sources(target)
    known = next(
        (
            item
            for item in official
            if (address.kind == "known" and item["id"] == address.value)
            or (address.kind == "https" and item["uri"] == address.value)
        ),
        None,
    )
    if address.kind == "known" and known is None:
        raise Refused("not_for_system")
    if known:
        return {
            "name": known["id"],
            **{name: known[name] for name in ("title", "owner", "docs", "uri", "key_url")},
            "suite": address.suite or known["suite"],
            "parts": list(address.parts) or known["parts"],
            "key": await fetcher.get(known["key_url"], gpu_resident_package_guest.MAX_KEY),
            "expected": known["fingerprints"],
            "expected_source": known["fingerprint_source"],
            "pin": "host",
            "known": known["id"],
        }
    host = urlsplit(address.value).hostname or ""
    key_url = https_url(key_url) if key_url else ""
    return {
        "name": file_name(address.value.removeprefix("https://"), address.suite or target.codename),
        "title": host,
        "owner": host,
        "docs": None,
        "uri": address.value,
        "suite": address.suite,
        "parts": list(address.parts),
        "key_url": key_url or None,
        "key": await fetcher.get(key_url, gpu_resident_package_guest.MAX_KEY) if key_url else None,
        "expected": [],
        "expected_source": None,
        "pin": "host",
        "known": None,
    }


def _base(uri: str, suite: str) -> str:
    return f"{uri}/{suite.strip('/')}".rstrip("/") if suite.endswith("/") else f"{uri}/dists/{suite}"


async def _release(uri: str, suite: str, keyring: bytes | None, fetcher: Fetcher) -> dict | None:
    """The Release file and what its signature is worth, or ``None`` when the suite does not exist."""
    base = _base(uri, suite)
    signature = None
    data = await fetcher.get(f"{base}/InRelease", MAX_META, missing=True)
    if data is None:
        data = await fetcher.get(f"{base}/Release", MAX_META, missing=True)
        if data is None:
            return None
        signature = await fetcher.get(f"{base}/Release.gpg", 1 << 20, missing=True)
        if signature is None:
            return {"state": "unsigned", "signer": None, "text": data}
        if signature.lstrip().startswith(b"-----BEGIN"):
            signature = apt_formats.dearmor(signature)
    elif b"-----BEGIN PGP SIGNATURE-----" not in data:
        return {"state": "unsigned", "signer": None, "text": data}
    if not keyring:
        return {"state": "no_key", "signer": None, "text": data if signature else _unsigned_text(data)}
    result = await asyncio.to_thread(verify, data, keyring, signature)
    text = result["content"] if result["content"] is not None else data if signature else _unsigned_text(data)
    return {"state": result["state"], "signer": result["signer"], "text": text}


def _indexes(release: dict, parts: list[str], suite: str, architecture: str) -> list[str]:
    """The smallest listed package file of every component, for this architecture."""
    folders = (
        [""]
        if suite.endswith("/")
        else [
            f"{part}/binary-{arch}/"
            for part in parts
            for arch in (architecture, *(["all"] if "all" in release["architectures"] else []))
        ]
    )
    found = []
    for folder in folders:
        for ending in (".xz", ".gz", ".bz2", ""):
            path = next(
                (
                    item
                    for item in (f"{folder}Packages{ending}", f"./{folder}Packages{ending}")
                    if item in release["files"]
                ),
                None,
            )
            if path:
                found.append(path)
                break
    return found


async def _packages(described: dict, release: dict, wanted: set[str], architecture: str, fetcher: Fetcher):
    newest: dict[str, str] = {}
    details: dict[str, list[dict]] = {name: [] for name in wanted}
    paths = _indexes(release, described["parts"], described["suite"], architecture)
    base = _base(described["uri"], described["suite"])
    for path in paths:
        kind, digest, size = release["files"][path]
        if size > MAX_INDEX:
            raise Refused("too_large")
        data = await fetcher.get(f"{base}/{path.removeprefix('./')}", MAX_INDEX, missing=True)
        if data is None or hashlib.new(kind, data).hexdigest() != digest:
            raise Refused("index_differs")

        def read(data=data, path=path):
            return apt_formats.packages(apt_formats.expand(data, path, MAX_EXPANDED), wanted, architecture)

        names, rows = await asyncio.to_thread(read)
        for name, version in names.items():
            if name not in newest or apt_formats.compare_versions(version, newest[name]) > 0:
                newest[name] = version
        for name, versions in rows.items():
            details[name] += versions
    return paths, newest, details


_slots: dict[int, asyncio.Semaphore] = {}


async def analyse(
    address: Address,
    target: Target,
    wanted: list[str],
    installed: dict[str, str],
    *,
    key_url: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> tuple[dict, bytes | None]:
    """(facts for the page, the binary keyring that the guest would get). Raises ``Refused`` with a code."""
    slot = _slots.setdefault(id(asyncio.get_running_loop()), asyncio.Semaphore(PARALLEL))
    try:
        async with asyncio.timeout(TOTAL_SECONDS), slot:
            return await _analyse(
                address, target, wanted, installed, key_url, Fetcher(transport), now or datetime.now(UTC)
            )
    except TimeoutError:
        raise Refused("unreachable") from None
    except apt_formats.Invalid as exc:
        LOG.info("Repository could not be read: %s", exc)
        raise Refused("too_large" if str(exc).startswith("too ") else "content_invalid") from None


async def _analyse(address, target, wanted, installed, key_url, fetcher, now):
    described = await _describe(address, target, key_url, fetcher)
    warnings: list[dict] = []

    def warn(code: str, *names: str, blocking: bool = False) -> None:
        warnings.append({"code": code, "names": list(names)[:MAX_ROWS], "blocking": blocking})

    keyring, found_keys = None, []
    if described["key"]:
        keyring = apt_formats.dearmor(described["key"])
        found_keys = apt_formats.keys(keyring)
        if len(keyring) > gpu_resident_package_guest.MAX_KEY:
            raise Refused("too_large")
        expected = described["expected"]
        if expected and not any(key["fingerprint"] in expected for key in found_keys):
            warn("key_unexpected", *(key["fingerprint"] for key in found_keys), blocking=True)
        elif extra := [key["fingerprint"] for key in found_keys if expected and key["fingerprint"] not in expected]:
            warn("key_additional", *extra)
    # Without a suite the usual one is tried, and then a repository without suites.
    release = None
    for suite in [described["suite"]] if described["suite"] else [target.codename, "/"]:
        signed = await _release(described["uri"], suite, keyring, fetcher)
        if signed:
            described["suite"] = suite
            release = apt_formats.release(signed["text"].decode("utf-8", "replace"))
            break
    described["suite"] = described["suite"] or target.codename
    data = {
        "kind": address.kind,
        "address": f"ppa:{address.value}" if address.kind == "ppa" else described["uri"],
        **{name: described[name] for name in ("name", "title", "owner", "docs", "uri", "suite", "known", "key_url")},
        "target": {
            "os": target.os,
            "version": target.version,
            "codename": target.codename,
            "architecture": target.architecture,
        },
        "keys": found_keys,
        "expected": {"fingerprints": described["expected"], "source": described["expected_source"]},
        "checked_at": now.isoformat(),
        "signature": None,
        "signer": None,
        "release": None,
        "parts": described["parts"],
        "packages": [],
        "package_count": 0,
        "replaces": [],
        "replaces_total": 0,
    }
    newest: dict[str, str] = {}
    if release is None:
        warn("suite_missing", described["suite"], blocking=True)
    else:
        if not described["suite"].endswith("/") and not described["parts"]:
            offered = release["components"]
            described["parts"] = data["parts"] = (
                ["main"] if "main" in offered or not offered else offered[:MAX_COMPONENTS]
            )
        data["signature"], data["signer"] = signed["state"], signed["signer"]
        data["release"] = {
            **{name: release[name] for name in ("origin", "label", "suite", "codename", "architectures", "components")},
            "date": release["date"].isoformat() if release["date"] else None,
            "valid_until": release["valid_until"].isoformat() if release["valid_until"] else None,
        }
        if signed["state"] != "valid":
            warn(f"signature_{signed['state']}", blocking=True)
        weak = [
            key["fingerprint"]
            for key in found_keys
            if key["fingerprint"] == signed["signer"] and (key["bits"] or 4096) < 2048
        ]
        if weak:
            warn("key_short", *weak)
        if described["pin"].startswith("release:") and release["origin"] != described["pin"].partition(":")[2]:
            described["pin"] = "host"
        if release["valid_until"] and release["valid_until"] < now:
            warn("release_expired", blocking=True)
        if release["date"] and release["date"] < now - STALE:
            warn("old", release["date"].date().isoformat())
        other = described["suite"].partition("-")[0]
        if other != target.codename and other in CODENAMES.values():
            warn("other_system", described["suite"])
        paths, newest, details = await _packages(described, release, set(wanted), target.architecture, fetcher)
        if not paths or not newest:
            warn("no_packages", target.architecture, blocking=True)
        data["package_count"] = len(newest)
        data["packages"] = [
            {"name": name, "installed": installed.get(name), "versions": details[name][:20]} for name in wanted
        ]
        if newest and (missing := [name for name in wanted if not details[name]]):
            warn("package_missing", *missing)
    replaced = [
        {"name": name, "installed": installed[name], "version": version}
        for name, version in sorted(newest.items())
        if name in installed and apt_formats.compare_versions(version, installed[name]) > 0
    ]
    data["replaces"], data["replaces_total"] = replaced[:MAX_ROWS], len(replaced)
    names = [row["name"] for row in replaced]
    if system := [name for name in names if system_package(name)]:
        warn("replaces_system", *system)
    provided = {*names, *(name for name in wanted if name in newest)}
    if gpu := sorted(name for name in provided if gpu_resident_package_guest.protected(name)):
        warn("replaces_gpu", *gpu)
    if fetcher.hosts:
        warn("redirect", *sorted(fetcher.hosts))
    for name, known in _lookalikes(address, described, wanted, installed):
        warn("similar_name", name, known)
    data["warnings"] = warnings
    data["usable"] = not any(item["blocking"] for item in warnings)
    data["pin"] = described["pin"]
    return data, keyring


def _lookalikes(address, described, wanted, installed):
    if address.kind == "ppa":
        if known := similar(address.value, KNOWN["well_known_ppas"]):
            yield f"ppa:{address.value}", f"ppa:{known}"
    elif not described["known"]:
        host = urlsplit(described["uri"]).hostname or ""
        hosts = {*KNOWN["archives"], *(urlsplit(item["uri"]).hostname for item in KNOWN["sources"])}
        if known := similar(host, sorted(hosts)):
            yield host, known
    for name in wanted:
        if name not in installed and (known := similar(name, KNOWN["well_known_packages"])):
            yield name, known
