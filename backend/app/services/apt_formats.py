"""Strict readers for the formats of apt: sources, Release and Packages files, OpenPGP keyrings and versions.

Everything here is written by somebody else, a guest or a repository on the internet. So every reader has limits, takes
only what it knows, and never runs anything.
"""

import base64
import bz2
import hashlib
import lzma
import re
import zlib
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


class Invalid(ValueError):
    """The data is not what it claims to be, or larger than allowed."""


# --- text ---------------------------------------------------------------------

_LOGIN = re.compile(r"(?<=://)[^/\s@]+@")


def plain(value: str, limit: int = 200) -> str:
    """One line without control, bidirectional or astral characters, for pages and for utf8mb3 columns."""
    text = "".join(char if char.isprintable() and ord(char) <= 0xFFFF else " " for char in value[: limit * 4])
    return " ".join(text.split())[:limit]


def without_login(uri: str) -> tuple[str, bool]:
    """(address without user name and token, whether it had one)"""
    text = _LOGIN.sub("", uri)
    return text, text != uri


def paragraphs(text: str, *, fields: int = 64) -> Iterator[dict[str, str]]:
    """deb822 paragraphs with lower-case field names; continuation lines are joined with a line feed."""
    current: dict[str, str] = {}
    last = None
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        if not line.strip():
            if current:
                yield current
            current, last = {}, None
        elif line[0] in " \t":
            if last is None:
                raise Invalid("continuation without a field")
            current[last] += "\n" + line.strip()
        else:
            name, colon, value = line.partition(":")
            if not colon or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", name) or len(current) >= fields:
                raise Invalid("not a field")
            last = name.lower()
            current[last] = value.strip()
    if current:
        yield current


# --- sources ------------------------------------------------------------------

_OPTION = re.compile(r"([A-Za-z-]+)[+-]?=(.*)")


def one_line_source(line: str) -> dict | None:
    """``deb [options] uri suite components``, also when it is commented out."""
    text = line.strip()
    enabled = not text.startswith("#")
    text = text.lstrip("# \t")
    match = re.fullmatch(r"(deb|deb-src)\s+(?:\[([^\]]*)\]\s+)?(\S+)\s+(\S+)((?:\s+[^\s#]+)*)\s*(?:#.*)?", text)
    if match is None or ":" not in match[3]:
        return None
    options = {}
    for item in (match[2] or "").split():
        if option := _OPTION.fullmatch(item):
            options[option[1].lower()] = option[2]
    return {
        "types": [match[1]],
        "uris": [match[3]],
        "suites": [match[4]],
        "components": match[5].split(),
        "architectures": [item for item in options.get("arch", "").split(",") if item],
        "signed_by": options.get("signed-by", ""),
        "trusted": options.get("trusted", "").lower() in {"yes", "true", "1", "on"},
        "enabled": enabled,
    }


def sources(path: str, text: str, *, limit: int = 200) -> list[dict]:
    """The entries of one file below /etc/apt. An unreadable one gives a single entry that says so."""
    found: list[dict] = []
    if not path.endswith(".sources"):
        for line in text.splitlines():
            entry = one_line_source(line)
            if entry and len(found) < limit:
                found.append({**entry, "format": "one-line", "embedded_key": ""})
        return found
    try:
        for item in paragraphs(text):
            if "uris" not in item or len(found) >= limit:
                continue
            signed = item.get("signed-by", "")
            embedded = "-----BEGIN" in signed
            found.append(
                {
                    "types": item.get("types", "").split(),
                    "uris": item["uris"].split(),
                    "suites": item.get("suites", "").split(),
                    "components": item.get("components", "").split(),
                    "architectures": item.get("architectures", "").split(),
                    "signed_by": "" if embedded else signed.replace("\n", " ").strip(),
                    # A line with only a dot stands for an empty one.
                    "embedded_key": re.sub(r"(?m)^\.$", "", signed) if embedded else "",
                    "trusted": item.get("trusted", "").lower() in {"yes", "true", "1", "on"},
                    "enabled": item.get("enabled", "yes").lower()
                    not in {"no", "false", "0", "off", "without", "disable"},
                    "format": "deb822",
                }
            )
    except Invalid:
        found.append({"unreadable": True, "uris": [], "suites": [], "components": [], "types": [], "format": "deb822"})
    return found


# --- what apt prints ------------------------------------------------------------

_FETCH = re.compile(r"(Hit|Get|Ign|Err):\d+ (\S+) (\S+)(?: (\S+))?.*")


def update_results(text: str) -> dict[tuple[str, str], str]:
    """(address, suite) -> ok or failed, from the output of ``apt-get update``."""
    results: dict[tuple[str, str], str] = {}
    for line in text.splitlines():
        match = _FETCH.fullmatch(line)
        if match is None:
            continue
        kind, uri, suite, _ = match.groups()
        key = (without_login(uri)[0].rstrip("/"), suite.partition("/")[0] if not suite.startswith("./") else "/")
        # Ign is normal for InRelease before Release is tried; only an error is final.
        if kind == "Err":
            results[key] = "failed"
        elif kind in {"Hit", "Get"}:
            results.setdefault(key, "ok")
    return results


def madison(text: str) -> dict[tuple[str, str], tuple[str, str]]:
    """(package, version) -> (address, suite/component) of the first archive that has it."""
    found: dict[tuple[str, str], tuple[str, str]] = {}
    for line in text.splitlines():
        parts = [item.strip() for item in line.split("|")]
        if len(parts) != 3 or parts[2].endswith(" Sources"):
            continue
        words = parts[2].split()
        if len(words) >= 2 and "://" in words[0] or words and words[0].startswith("file:"):
            place = words[1] if len(words) > 2 and words[1] != "Packages" else ""
            found.setdefault((parts[0], parts[1]), (without_login(words[0])[0], place))
    return found


# --- versions -----------------------------------------------------------------


def _order(char: str) -> int:
    if char == "~":
        return -1
    if char.isdigit() or not char:
        return 0
    return ord(char) if char.isalpha() else ord(char) + 256


def _compare_part(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            left, right = _order(a[i : i + 1]), _order(b[j : j + 1])
            if left != right:
                return left - right
            i, j = i + 1, j + 1
        x, y = i, j
        while i < len(a) and a[i].isdigit():
            i += 1
        while j < len(b) and b[j].isdigit():
            j += 1
        left, right = int(a[x:i] or 0), int(b[y:j] or 0)
        if left != right:
            return left - right
    return 0


def compare_versions(a: str, b: str) -> int:
    """Negative, zero or positive, by the rules of dpkg."""

    def split(value: str) -> tuple[int, str, str]:
        epoch, colon, rest = value.partition(":")
        if not colon:
            epoch, rest = "0", value
        upstream, dash, revision = rest.rpartition("-")
        return int(epoch) if epoch.isdigit() else 0, upstream if dash else rest, revision if dash else ""

    left, right = split(a[:200]), split(b[:200])
    if left[0] != right[0]:
        return left[0] - right[0]
    return _compare_part(left[1], right[1]) or _compare_part(left[2], right[2])


# --- compressed files -----------------------------------------------------------


def expand(data: bytes, name: str, limit: int) -> bytes:
    """Decompress in small steps and stop at the limit, so that a tiny file cannot fill the memory."""
    try:
        if name.endswith(".gz"):
            reader, chunk = zlib.decompressobj(wbits=31), data
            out = bytearray()
            while chunk and not reader.eof:
                out += reader.decompress(chunk, 1 << 20)
                chunk = reader.unconsumed_tail
                if len(out) > limit:
                    raise Invalid("too large")
            if not reader.eof:
                raise Invalid("truncated")
            return bytes(out)
        if name.endswith((".xz", ".bz2")):
            xz = name.endswith(".xz")
            reader = lzma.LZMADecompressor(lzma.FORMAT_XZ, memlimit=128 << 20) if xz else bz2.BZ2Decompressor()
            out = bytearray(reader.decompress(data, 1 << 20))
            while not reader.eof:
                if len(out) > limit:
                    raise Invalid("too large")
                if reader.needs_input:
                    raise Invalid("truncated")
                out += reader.decompress(b"", 1 << 20)
            if len(out) > limit:
                raise Invalid("too large")
            return bytes(out)
    except (zlib.error, lzma.LZMAError, OSError, EOFError) as exc:
        raise Invalid("not a valid archive") from exc
    if len(data) > limit:
        raise Invalid("too large")
    return data


# --- Release and Packages ---------------------------------------------------------


def release_date(value: str) -> datetime | None:
    for read in (parsedate_to_datetime, lambda text: datetime.strptime(text, "%a %b %d %H:%M:%S %Y")):
        try:
            moment = read(value.strip())
        except (ValueError, TypeError, IndexError, OverflowError):
            continue
        return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return None


def release(text: str) -> dict:
    """The one paragraph of a Release file, with its SHA-256 (or SHA-512) list of index files."""
    items = list(paragraphs(text))
    if len(items) != 1:
        raise Invalid("not a Release file")
    item = items[0]
    files: dict[str, tuple[str, str, int]] = {}
    for kind in ("sha512", "sha256"):
        for line in item.get(kind, "").splitlines()[:200_000]:
            words = line.split()
            if len(words) == 3 and words[1].isdigit() and len(words[1]) < 15 and len(words[2]) < 300:
                files[words[2]] = (kind, words[0].lower(), int(words[1]))
    return {
        **{name: plain(item.get(name, "")) for name in ("origin", "label", "suite", "codename")},
        "date": release_date(item.get("date", "")),
        "valid_until": release_date(item["valid-until"]) if item.get("valid-until") else None,
        "architectures": [plain(word, 30) for word in item.get("architectures", "").split()[:50]],
        "components": [plain(word, 60) for word in item.get("components", "").split()[:100]],
        "files": files,
    }


_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]{1,99}")
_VERSION = re.compile(r"[0-9][A-Za-z0-9.+~:-]{0,199}")
_KEPT = {"depends", "pre-depends", "size", "installed-size", "description", "architecture", "section"}


def packages(data: bytes, wanted: Iterable[str], architecture: str, *, limit: int = 200_000) -> tuple[dict, dict]:
    """(newest version of every package, all versions with details of the wanted ones).

    The file is read line by line; a paragraph only keeps the few fields that are shown.
    """
    wanted = set(wanted)
    newest: dict[str, str] = {}
    details: dict[str, list[dict]] = {name: [] for name in wanted}
    current: dict[str, str] = {}
    count = 0

    def flush() -> None:
        nonlocal count
        name, version = current.get("package", ""), current.get("version", "")
        if not _NAME.fullmatch(name) or not _VERSION.fullmatch(version):
            return
        if current.get("architecture", architecture) not in {architecture, "all"}:
            return
        count += 1
        if count > limit:
            raise Invalid("too many packages")
        if name not in newest or compare_versions(version, newest[name]) > 0:
            newest[name] = version
        if name in wanted and len(details[name]) < 500:
            details[name].append(
                {
                    "version": version,
                    "architecture": plain(current.get("architecture", ""), 30),
                    "section": plain(current.get("section", ""), 60),
                    "description": plain(current.get("description", ""), 200),
                    "depends": [
                        plain(item, 120)
                        for field in ("pre-depends", "depends")
                        for item in current.get(field, "")[:8000].split(",")
                        if item.strip()
                    ][:100],
                    "size": _number(current.get("size")),
                    "installed_kib": _number(current.get("installed-size")),
                }
            )

    start = 0
    while start <= len(data):
        end = data.find(b"\n", start)
        end = len(data) if end < 0 else end
        line = data[start : min(end, start + 16_384)]
        start = end + 1
        if not line.strip():
            if current:
                flush()
            current = {}
        elif line[0] not in b" \t#":
            name, colon, value = line.partition(b":")
            field = name.decode("ascii", "replace").lower()
            if colon and (field in {"package", "version"} or field in _KEPT):
                current[field] = value.decode("utf-8", "replace").strip()
    if current:
        flush()
    for rows in details.values():
        rows.sort(key=lambda row: _Key(row["version"]), reverse=True)
    return newest, details


class _Key:
    def __init__(self, version: str):
        self.version = version

    def __lt__(self, other: "_Key") -> bool:
        return compare_versions(self.version, other.version) < 0


def _number(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() and len(value) < 15 else None


# --- OpenPGP ------------------------------------------------------------------


def dearmor(data: bytes) -> bytes:
    """Binary packets of a public key or a detached signature. ``keys`` refuses anything that is no public key."""
    if not data.lstrip().startswith(b"-----BEGIN"):
        return data
    out = bytearray()
    blocks = re.findall(
        rb"-----BEGIN PGP (?:PUBLIC KEY BLOCK|SIGNATURE)-----\r?\n(.*?)\r?\n-----END PGP", data, re.DOTALL
    )
    if not blocks:
        raise Invalid("not a public key")
    for block in blocks:
        body = []
        headers = True
        for line in block.splitlines():
            line = line.strip()
            if headers and (not line or b":" in line):
                headers = bool(line)
                continue
            headers = False
            if line.startswith(b"="):
                break  # The checksum; the fingerprint says more.
            body.append(line)
        try:
            out += base64.b64decode(b"".join(body), validate=True)
        except ValueError as exc:
            raise Invalid("not a public key") from exc
    return bytes(out)


def _packets(data: bytes) -> Iterator[tuple[int, bytes]]:
    at = count = 0
    while at < len(data):
        count += 1
        tag = data[at]
        if not tag & 0x80 or count > 5000:
            raise Invalid("not a public key")
        at += 1
        try:
            if tag & 0x40:
                kind, first = tag & 0x3F, data[at]
                if first < 192:
                    size, at = first, at + 1
                elif first < 224:
                    size, at = ((first - 192) << 8) + data[at + 1] + 192, at + 2
                elif first == 255:
                    size, at = int.from_bytes(data[at + 1 : at + 5]), at + 5
                else:
                    raise Invalid("partial packets are not allowed in a key")
            else:
                kind, width = (tag >> 2) & 0x0F, tag & 0x03
                if width == 3:
                    raise Invalid("a packet without a length")
                size, at = int.from_bytes(data[at : at + (1 << width)]), at + (1 << width)
        except IndexError:
            raise Invalid("truncated") from None
        if at + size > len(data):
            raise Invalid("truncated")
        yield kind, data[at : at + size]
        at += size


def keys(data: bytes) -> list[dict]:
    """The primary keys of a binary keyring: fingerprint, creation date, size and user IDs. No signature is checked."""
    found: list[dict] = []
    for kind, body in _packets(data):
        if kind == 6:
            if len(body) < 8 or body[0] != 4:
                raise Invalid("only version 4 keys are supported")
            algorithm = body[5]
            found.append(
                {
                    "fingerprint": hashlib.sha1(  # noqa: S324 — this is how OpenPGP defines a fingerprint
                        b"\x99" + len(body).to_bytes(2) + body, usedforsecurity=False
                    )
                    .hexdigest()
                    .upper(),
                    "created": datetime.fromtimestamp(int.from_bytes(body[1:5]), UTC).date().isoformat(),
                    "bits": int.from_bytes(body[6:8]) if algorithm in {1, 2, 3, 16, 17} else None,
                    "user_ids": [],
                }
            )
            if len(found) > 50:
                raise Invalid("too many keys")
        elif kind in {5, 7}:
            raise Invalid("a secret key")
        elif not found and kind != 10:
            raise Invalid("not a public key")
        elif kind == 13 and len(found[-1]["user_ids"]) < 5:
            found[-1]["user_ids"].append(plain(body.decode("utf-8", "replace"), 150))
    if not found:
        raise Invalid("not a public key")
    return found
