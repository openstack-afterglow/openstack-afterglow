"""RFC 6238 vectors, clock skew, replay and recovery-code hashing for the pure TOTP primitives."""

from __future__ import annotations

import base64
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from app.services import totp

# RFC 6238 appendix B seed for SHA1; the published 8-digit values end in these 6 digits.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]
NOW = 1_800_000_000


@pytest.mark.parametrize(("at", "published"), RFC_VECTORS)
def test_rfc6238_sha1_vectors(at, published):
    assert totp.code_at_step(RFC_SECRET, totp.time_step(at)) == published[-6:]
    assert totp.match_step(RFC_SECRET, published[-6:], at=at) == at // 30


def test_new_secret_is_a_keystone_totp_blob():
    secret = totp.generate_secret()
    # Keystone pads the blob back to a multiple of 8 and base32-decodes it.
    assert "=" not in secret and secret == secret.upper()
    assert len(base64.b32decode(secret + "=" * (-len(secret) % 8))) == 20
    assert secret != totp.generate_secret()


@pytest.mark.parametrize("length", [16, 20, 25, 32])
def test_keystone_blobs_work_with_and_without_padding(length):
    padded = base64.b32encode(bytes(range(length))).decode()
    assert totp.code_at_step(padded, 7) == totp.code_at_step(padded.rstrip("="), 7)


@pytest.mark.parametrize("secret", ["", "not base32!", "AAAA", None, base64.b32encode(b"x" * 15).decode()])
def test_malformed_or_short_secrets_are_refused(secret):
    with pytest.raises(ValueError, match="TOTP secret"):
        totp.match_step(secret, "000000", at=NOW)


@pytest.mark.parametrize(("skew", "accepted"), [(-2, False), (-1, True), (0, True), (1, True), (2, False)])
def test_exactly_one_step_of_clock_skew_is_tolerated(skew, accepted):
    step = totp.time_step(NOW) + skew
    matched = totp.match_step(RFC_SECRET, totp.code_at_step(RFC_SECRET, step), at=NOW)
    assert matched == (step if accepted else None)


def test_a_used_step_and_everything_before_it_never_match_again():
    now = totp.time_step(NOW)
    codes = {step: totp.code_at_step(RFC_SECRET, step) for step in (now - 1, now, now + 1)}
    assert totp.match_step(RFC_SECRET, codes[now], at=NOW, last_step=now - 1) == now
    assert totp.match_step(RFC_SECRET, codes[now], at=NOW, last_step=now) is None
    assert totp.match_step(RFC_SECRET, codes[now - 1], at=NOW, last_step=now) is None
    assert totp.match_step(RFC_SECRET, codes[now + 1], at=NOW, last_step=now) == now + 1


@pytest.mark.parametrize(
    "code", ["", "12345", "1234567", "12345a", " 123456", "123456\n", "１２３４５６", 123456, None]
)
def test_only_six_ascii_digits_are_a_code(code):
    assert totp.match_step(RFC_SECRET, code, at=NOW) is None


def test_provisioning_uri_round_trips_through_an_authenticator_parser():
    secret = totp.generate_secret()
    uri = totp.provisioning_uri(secret, account="a+b@example.test", issuer="After: glow")
    parts = urlsplit(uri)
    assert (parts.scheme, parts.netloc) == ("otpauth", "totp")
    # A colon separates issuer and account, so neither may bring its own.
    assert unquote(parts.path) == "/After  glow:a+b@example.test"
    assert "+" not in parts.query
    assert parse_qs(parts.query) == {
        "secret": [secret],
        "issuer": ["After  glow"],
        "algorithm": ["SHA1"],
        "digits": ["6"],
        "period": ["30"],
    }
    with pytest.raises(ValueError, match="required"):
        totp.provisioning_uri(secret, account=" ", issuer="Afterglow")


def test_recovery_codes_are_unique_and_stored_only_as_salted_hashes():
    codes = totp.generate_recovery_codes()
    assert len(set(codes)) == totp.RECOVERY_CODE_COUNT == 10
    hashes = [totp.hash_recovery_code("user", code) for code in codes]
    assert not any(code in stored or code.replace("-", "") in stored for code in codes for stored in hashes)
    # The same code hashed twice differs: the salt is per entry.
    assert totp.hash_recovery_code("user", codes[0]) != hashes[0]
    assert [totp.match_recovery_code("user", code, hashes) for code in codes] == list(range(10))


def test_recovery_code_input_is_forgiving_but_bound_to_its_owner():
    code = totp.generate_recovery_codes()[0]
    hashes = [totp.hash_recovery_code("user", code)]
    assert totp.match_recovery_code("user", f" {code.lower().replace('-', ' ')} ", hashes) == 0
    assert totp.match_recovery_code("other", code, hashes) is None
    for wrong in ("", None, 5, code[:-1], code + "A", "A" * 1000):
        assert totp.match_recovery_code("user", wrong, hashes) is None
    with pytest.raises(ValueError, match="malformed"):
        totp.hash_recovery_code("user", "short")
