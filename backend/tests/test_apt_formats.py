"""Readers for files that somebody else wrote: what they understand, what they refuse, and that they stay small."""

import base64
import bz2
import gzip
import lzma
import time

import pytest

from app.services import apt_formats as formats

# --- sources ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "deb http://archive.ubuntu.com/ubuntu jammy main restricted",
            {"uris": ["http://archive.ubuntu.com/ubuntu"], "suites": ["jammy"], "enabled": True, "trusted": False},
        ),
        (
            "deb [arch=amd64,arm64 signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu noble stable",
            {"architectures": ["amd64", "arm64"], "signed_by": "/etc/apt/keyrings/docker.gpg"},
        ),
        ("# deb https://example.org/apt stable main", {"enabled": False, "suites": ["stable"]}),
        ("deb [trusted=yes] https://example.org/apt ./", {"trusted": True, "suites": ["./"]}),
        ("deb-src https://example.org/apt stable main # why", {"types": ["deb-src"]}),
    ],
)
def test_one_line_sources(line, expected):
    entry = formats.one_line_source(line)
    assert {key: entry[key] for key in expected} == expected


@pytest.mark.parametrize("line", ["", "# only a comment", "deb", "deb https://example.org", "rpm https://x y z"])
def test_other_lines_are_no_source(line):
    assert formats.one_line_source(line) is None


def test_deb822_sources():
    text = """# comment
Types: deb deb-src
URIs: http://archive.ubuntu.com/ubuntu/
  http://mirror.example/ubuntu
Suites: noble noble-updates
Components: main universe
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Enabled: no
Types: deb
URIs: https://example.org/apt
Suites: /
Trusted: yes
Signed-By:
 -----BEGIN PGP PUBLIC KEY BLOCK-----
 .
 AAAA
 -----END PGP PUBLIC KEY BLOCK-----
"""
    first, second = formats.sources("/etc/apt/sources.list.d/x.sources", text)
    assert first["uris"] == ["http://archive.ubuntu.com/ubuntu/", "http://mirror.example/ubuntu"]
    assert (first["suites"], first["enabled"], first["embedded_key"]) == (["noble", "noble-updates"], True, "")
    assert (second["enabled"], second["trusted"], second["signed_by"]) == (False, True, "")
    assert "\n\nAAAA\n" in second["embedded_key"]


def test_an_unreadable_file_says_so_and_a_long_one_is_cut():
    assert formats.sources("x.sources", "not a field\n")[0]["unreadable"]
    text = "deb https://example.org/apt stable main\n" * 1000
    assert len(formats.sources("x.list", text)) == 200


# --- apt output -----------------------------------------------------------------


def test_the_result_of_every_repository():
    text = """Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease
Get:2 http://user:secret@mirror.example/ubuntu jammy-updates InRelease [128 kB]
Ign:3 https://flat.example/deb ./ InRelease
Get:4 https://flat.example/deb ./ Release [10 B]
Err:5 https://gone.example/apt stable InRelease
  404  Not Found
Err:6 http://archive.ubuntu.com/ubuntu jammy InRelease
"""
    assert formats.update_results(text) == {
        ("http://archive.ubuntu.com/ubuntu", "jammy"): "failed",
        ("http://mirror.example/ubuntu", "jammy-updates"): "ok",
        ("https://flat.example/deb", "/"): "ok",
        ("https://gone.example/apt", "stable"): "failed",
    }


def test_the_first_archive_that_has_a_version():
    text = (
        " openssl | 3.0.2-0ubuntu1.18 | http://security.ubuntu.com/ubuntu jammy-security/main amd64 Packages\n"
        " openssl | 3.0.2-0ubuntu1.18 | http://archive.ubuntu.com/ubuntu jammy-updates/main amd64 Packages\n"
        " openssl | 3.0.2-0ubuntu1 | http://archive.ubuntu.com/ubuntu jammy/main Sources\n"
    )
    assert formats.madison(text) == {
        ("openssl", "3.0.2-0ubuntu1.18"): ("http://security.ubuntu.com/ubuntu", "jammy-security/main")
    }


def test_shown_text_has_no_control_characters_or_logins():
    assert formats.plain("a\x1b[31m\u202eb\n\x00c\U0001f600") == "a [31m b c"
    assert formats.without_login("https://user:pass@example.org/x") == ("https://example.org/x", True)
    assert formats.without_login("https://example.org/x@y") == ("https://example.org/x@y", False)


# --- versions, against the documented order of dpkg -----------------------------------


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ("1.0", "1.1"),
        ("1.9", "1.10"),
        ("1.0~rc1", "1.0"),
        ("1.0~~", "1.0~"),
        ("9.9", "1:0.1"),
        ("1.0-1", "1.0-1ubuntu1"),
        ("1.0-9", "1.0-10"),
        ("1.0a", "1.0+"),
        ("2.34.1-1ubuntu1.11", "1:2.43.0-0ppa1~ubuntu22.04.1"),
        ("5:26.1.4-1~ubuntu.22.04~jammy", "5:27.0.1-1~ubuntu.22.04~jammy"),
    ],
)
def test_version_order(older, newer):
    assert formats.compare_versions(older, newer) < 0 < formats.compare_versions(newer, older)
    assert formats.compare_versions(older, older) == 0


def test_a_huge_version_does_not_take_long():
    started = time.monotonic()
    formats.compare_versions("9" * 1_000_000, "9" * 1_000_000 + "1")
    assert time.monotonic() - started < 0.5


# --- compressed files -------------------------------------------------------------------

PACK = {".gz": gzip.compress, ".xz": lzma.compress, ".bz2": bz2.compress, "": bytes}


@pytest.mark.parametrize("ending", PACK)
def test_expands_every_format_and_stops_at_the_limit(ending):
    data = b"Package: x\n" * 1000
    packed = PACK[ending](data)
    assert formats.expand(packed, f"Packages{ending}", len(data)) == data
    with pytest.raises(formats.Invalid, match="too large"):
        formats.expand(packed, f"Packages{ending}", len(data) - 1)


@pytest.mark.parametrize("ending", [".gz", ".xz", ".bz2"])
def test_a_bomb_is_stopped_early(ending):
    packed = PACK[ending](bytes(200 << 20))
    assert len(packed) < 1 << 20
    started = time.monotonic()
    with pytest.raises(formats.Invalid, match="too large"):
        formats.expand(packed, f"Packages{ending}", 4 << 20)
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("ending", [".gz", ".xz", ".bz2"])
def test_broken_archives(ending):
    packed = PACK[ending](b"Package: x\n" * 1000)
    for data in (packed[:-9], b"nonsense", b""):
        with pytest.raises(formats.Invalid):
            formats.expand(data, f"Packages{ending}", 1 << 20)


def test_xz_that_wants_a_lot_of_memory_is_refused():
    filters = [{"id": lzma.FILTER_LZMA2, "dict_size": 512 << 20}]
    with pytest.raises(formats.Invalid):
        formats.expand(lzma.compress(b"x", filters=filters), "Packages.xz", 1 << 20)


# --- Release and Packages ---------------------------------------------------------------


def test_release_files():
    text = """Origin: Docker
Label: Docker\x1b[31m CE
Suite: jammy
Codename: jammy
Date: Tue, 09 Dec 2026 10:11:12 +0000
Valid-Until: Wed Dec 10 10:11:12 2026
Architectures: amd64 arm64
Components: stable test
MD5Sum:
 aaaa 1 stable/binary-amd64/Packages.md5
SHA256:
 AABB 12 stable/binary-amd64/Packages
 ccdd x stable/binary-amd64/Packages.gz
 eeff 7 a b
"""
    item = formats.release(text)
    assert (item["origin"], item["label"]) == ("Docker", "Docker [31m CE")
    assert item["date"].isoformat() == "2026-12-09T10:11:12+00:00"
    assert item["valid_until"].isoformat() == "2026-12-10T10:11:12+00:00"
    # Only strong digests count, and only complete lines.
    assert item["files"] == {"stable/binary-amd64/Packages": ("sha256", "aabb", 12)}


@pytest.mark.parametrize("text", ["", "<html>\n", "Origin: a\n\nOrigin: b\n", " continued\n", "a: b\n" * 100])
def test_what_is_no_release_file(text):
    if text.startswith("a: b"):
        text = "".join(f"a{n}: b\n" for n in range(100))
    with pytest.raises(formats.Invalid):
        formats.release(text)


def test_packages_of_one_architecture():
    data = b"""Package: tool
Version: 1.0
Architecture: amd64
Depends: libc6 (>= 2.35), helper | other
Pre-Depends: dpkg
Size: 1024
Installed-Size: 4
Description: A \x1b[31mtool
 long text
 Version: 99

Package: tool
Version: 1.10
Architecture: amd64

Package: tool
Version: 2.0
Architecture: arm64

Package: common
Version: 3
Architecture: all

Package: ../../etc/passwd
Version: 1

Package: odd
Version: $(id)
"""
    newest, details = formats.packages(data, ["tool"], "amd64")
    assert newest == {"tool": "1.10", "common": "3"}
    assert [row["version"] for row in details["tool"]] == ["1.10", "1.0"]
    row = details["tool"][1]
    assert row["depends"] == ["dpkg", "libc6 (>= 2.35)", "helper | other"]
    assert (row["size"], row["installed_kib"], row["description"]) == (1024, 4, "A [31mtool")


def test_too_many_packages_are_refused():
    data = b"".join(b"Package: p%d\nVersion: 1\n\n" % n for n in range(50))
    with pytest.raises(formats.Invalid, match="too many"):
        formats.packages(data, [], "amd64", limit=49)


def test_one_endless_line_is_cut():
    data = b"Package: tool\nVersion: 1\nDescription: " + b"x" * (5 << 20) + b"\nDepends: " + b"a," * (1 << 20) + b"\n"
    _, details = formats.packages(data, ["tool"], "amd64")
    (row,) = details["tool"]
    assert len(row["description"]) == 200 and len(row["depends"]) == 100


# --- keys -------------------------------------------------------------------------------


def packet(tag, body, *, new=True):
    if not new:
        return bytes([0x80 | tag << 2 | 1]) + len(body).to_bytes(2) + body
    return bytes([0xC0 | tag, 255]) + len(body).to_bytes(4) + body


KEY = b"\x04" + (1_700_000_000).to_bytes(4) + b"\x01" + (3072).to_bytes(2) + b"\xff" * 384


def armor(data, *, kind="PUBLIC KEY BLOCK"):
    body = base64.encodebytes(data).decode()
    return f"-----BEGIN PGP {kind}-----\nComment: x\n\n{body}=abcd\n-----END PGP {kind}-----\n".encode()


@pytest.mark.parametrize("new", [True, False])
def test_the_facts_of_a_key(new):
    ring = packet(6, KEY, new=new) + packet(13, "Tarsus \u202e<t@example.org>".encode(), new=new) + packet(2, b"sig")
    (key,) = formats.keys(formats.dearmor(armor(ring)))
    assert (key["bits"], key["created"], key["user_ids"]) == (3072, "2023-11-14", ["Tarsus <t@example.org>"])
    assert len(key["fingerprint"]) == 40 and formats.keys(ring) == [key]
    # Two keys in one file, also when each has its own armor.
    assert len(formats.keys(formats.dearmor(armor(ring) + armor(ring)))) == 2


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<html>not found</html>",
        packet(5, KEY),  # a secret key
        packet(6, b"\x03" + KEY[1:]),
        packet(6, KEY)[:-5],
        packet(13, b"only a name"),
        packet(6, KEY) + packet(7, KEY),
        b"\xc6\xe1x",  # partial length
        b"\x9b",  # no length
        packet(6, KEY) * 60,
        bytes([0xC0 | 10, 0]) * 6000,
    ],
)
def test_what_is_no_public_key(data):
    with pytest.raises(formats.Invalid):
        formats.keys(data)


@pytest.mark.parametrize(
    "data", [armor(KEY, kind="PRIVATE KEY BLOCK"), b"-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n%%%\n-----END PGP X"]
)
def test_broken_armor(data):
    with pytest.raises(formats.Invalid):
        formats.keys(formats.dearmor(data))
