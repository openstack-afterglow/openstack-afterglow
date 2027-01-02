"""TOTP (RFC 6238) primitives shared with Keystone's native ``totp`` credentials.

Pure functions only: no storage, network, settings or logging. The parameters are
fixed (SHA1, 6 digits, 30 seconds) because Keystone and common authenticator apps
accept nothing else. ``app.services.second_factor`` owns state, replay and limits.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote, urlencode

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.hotp import HOTP

DIGITS = 6
PERIOD_SECONDS = 30
# One step either side: tolerates about 30 seconds of clock difference.
WINDOW_STEPS = 1
# RFC 4226 recommends 160 bits; Keystone refuses keys shorter than 128 bits.
SECRET_BYTES = 20
SECRET_MIN_BYTES = 16

RECOVERY_CODE_COUNT = 10
# 80 random bits per code, so a salted fast hash cannot be searched offline.
_RECOVERY_CODE_BYTES = 10
_RECOVERY_SALT_BYTES = 16
_CODE = re.compile(r"[0-9]{6}")
_RECOVERY_CODE = re.compile(r"[A-Z2-7]{16}")


def generate_secret() -> str:
    """A new unpadded base32 secret: exactly the blob Keystone stores for a ``totp`` credential."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    """Decode a Keystone blob; padding is optional there, so it is optional here."""
    try:
        text = secret.strip().rstrip("=").upper()
        key = base64.b32decode(text + "=" * (-len(text) % 8))
    except (AttributeError, ValueError, binascii.Error):
        raise ValueError("TOTP secret is not valid base32") from None
    if len(key) < SECRET_MIN_BYTES:
        raise ValueError("TOTP secret is too short")
    return key


def time_step(at: float | None = None) -> int:
    return int((time.time() if at is None else at) // PERIOD_SECONDS)


def code_at_step(secret: str, step: int) -> str:
    return HOTP(_key(secret), DIGITS, SHA1()).generate(step).decode()


def match_step(secret: str, code: object, *, at: float | None = None, last_step: int | None = None) -> int | None:
    """Return the time step ``code`` belongs to, or None when it is not acceptable now.

    Steps up to ``last_step`` were already used and never match again. Every candidate
    is compared in constant time without an early exit. This is only the check: the
    caller must still claim the returned step atomically before trusting the code.
    """
    key = _key(secret)
    supplied = code if isinstance(code, str) and _CODE.fullmatch(code) else ""
    now = time_step(at)
    hotp = HOTP(key, DIGITS, SHA1())
    matched = None
    for step in range(max(0, now - WINDOW_STEPS), now + WINDOW_STEPS + 1):
        equal = hmac.compare_digest(hotp.generate(step), supplied.encode())
        if equal and (last_step is None or step > last_step):
            matched = step
    return matched


def provisioning_uri(secret: str, *, account: str, issuer: str) -> str:
    """The otpauth:// URI an authenticator app reads from the QR code. It contains the secret."""
    _key(secret)
    issuer, account = issuer.replace(":", " ").strip(), account.replace(":", " ").strip()
    if not issuer or not account:
        raise ValueError("TOTP issuer and account are required")
    query = urlencode(
        {
            "secret": secret.strip().rstrip("=").upper(),
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": PERIOD_SECONDS,
        },
        quote_via=quote,
    )
    return f"otpauth://totp/{quote(f'{issuer}:{account}', safe=':@')}?{query}"


# ── recovery codes ──────────────────────────────────────────────────────────


def generate_recovery_codes() -> list[str]:
    """Plaintext one-time codes, shown to the person once and never stored."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = base64.b32encode(secrets.token_bytes(_RECOVERY_CODE_BYTES)).decode()
        codes.append("-".join(raw[index : index + 4] for index in range(0, len(raw), 4)))
    return codes


def _recovery_digest(user_id: str, code: str, salt: bytes) -> str:
    return hmac.new(salt, f"totp-recovery:{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _normalize_recovery_code(code: object) -> str:
    text = re.sub(r"[\s-]", "", code).upper() if isinstance(code, str) and len(code) <= 64 else ""
    return text if _RECOVERY_CODE.fullmatch(text) else ""


def hash_recovery_code(user_id: str, code: str) -> str:
    """``salt$digest`` with a fresh salt; the digest also covers the owner of the code."""
    normalized = _normalize_recovery_code(code)
    if not normalized:
        raise ValueError("Recovery code is malformed")
    salt = secrets.token_bytes(_RECOVERY_SALT_BYTES)
    return f"{salt.hex()}${_recovery_digest(user_id, normalized, salt)}"


def match_recovery_code(user_id: str, code: object, hashes: list[str]) -> int | None:
    """Index of the stored hash that ``code`` satisfies, comparing against every entry."""
    normalized = _normalize_recovery_code(code)
    matched = None
    for index, stored in enumerate(hashes):
        salt, _, digest = stored.partition("$")
        if hmac.compare_digest(_recovery_digest(user_id, normalized, bytes.fromhex(salt)), digest) and normalized:
            matched = index
    return matched
