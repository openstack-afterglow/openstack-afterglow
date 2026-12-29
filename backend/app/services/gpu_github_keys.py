"""GitHub accounts as the SSH access of a resident GPU booking.

A booking of a GitHub account opens for every supported public key of that account, like ``ssh-import-id gh:<user>``.
The keys are read when the booking is saved and once more when its access starts; what is read then stays until the
booking ends, whatever changes on GitHub. The guest never contacts GitHub. The verified set is kept next to the
resident ID in ``instance_request``; ``ssh_public_key`` holds the first key of it.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app.models.gpu_reservations import ssh_key_identity
from app.services import github_ssh, gpu_booking_access_window

_logger = logging.getLogger(__name__)
_FIELD = "github"
# Keys that the owner added later, see ``gpu_booking_keys``. Kept apart: the keys of the account are read again.
ADDED = "_added_keys"
_CODE = "gpu_ssh_key_github_"
# A booking that GitHub has no keys for is checked again this often; GitHub allows few anonymous requests an hour.
RETRY = timedelta(minutes=5)


def error_code(exc: Exception) -> str:
    if isinstance(exc, github_ssh.GitHubSshRateLimited):
        return _CODE + "rate_limited"
    if isinstance(exc, github_ssh.GitHubSshMoved):
        return _CODE + "not_found"
    if isinstance(exc, github_ssh.GitHubSshUnavailable):
        return _CODE + "unavailable"
    if isinstance(exc, github_ssh.GitHubSshNoSupportedKeys):
        return _CODE + "unsupported"
    if isinstance(exc, github_ssh.GitHubSshNoKeys):
        return _CODE + "no_keys"
    if isinstance(exc, github_ssh.GitHubSshTooManyKeys):
        return _CODE + "too_many"
    return _CODE + "not_found"


def http_error(exc: Exception) -> HTTPException:
    code = error_code(exc)
    if isinstance(exc, github_ssh.GitHubSshRateLimited):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
        return HTTPException(429, code, headers=headers)
    return HTTPException(503 if code == _CODE + "unavailable" else 422, code)


async def _verify(user_id: str, username: str) -> tuple[dict[str, Any], bool]:
    """The account with its keys, and whether it was stored in the user's list of verified accounts."""
    found = await github_ssh.resolve_keys(username)
    try:
        await github_ssh.record_verified(user_id=user_id, account=found)
        return found, True
    except github_ssh.GitHubSshHistoryUnavailable:
        _logger.warning("Verified GitHub account was not stored")
        return found, False


async def lookup(token_info: dict, username: str) -> dict[str, Any]:
    """What the booking form shows before booking: type, fingerprint and comment of each key, never more."""
    try:
        found, saved = await _verify(token_info["user_id"], username)
    except (github_ssh.GitHubSshInvalid, github_ssh.GitHubSshUnavailable) as exc:
        raise http_error(exc) from None
    keys = []
    for key in found["keys"]:
        _, key_type, fingerprint = ssh_key_identity(key["public_key"])
        keys.append({"key_type": key_type, "fingerprint": fingerprint, "comment": key["comment"]})
    return {"id": found["id"], "login": found["login"], "keys": keys, "skipped": found["skipped"], "saved": saved}


async def list_accounts(token_info: dict) -> list[dict[str, Any]]:
    try:
        return await github_ssh.list_history(user_id=token_info["user_id"])
    except github_ssh.GitHubSshHistoryUnavailable:
        raise HTTPException(503, "gpu_reservation_storage_unavailable") from None


async def forget_account(token_info: dict, github_user_id: int) -> None:
    try:
        await github_ssh.delete_history(user_id=token_info["user_id"], github_user_id=github_user_id)
    except github_ssh.GitHubSshHistoryUnavailable:
        raise HTTPException(503, "gpu_reservation_storage_unavailable") from None


def stored(row) -> dict[str, Any] | None:
    value = row.instance_request.get(_FIELD) if isinstance(row.instance_request, dict) else None
    return value if isinstance(value, dict) else None


def request_with(row_request: dict[str, Any], github: dict[str, Any] | None) -> dict[str, Any]:
    kept = {key: value for key, value in row_request.items() if key != _FIELD}
    return {**kept, _FIELD: github} if github else kept


def _verified(found: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "id": found["id"],
        "login": found["login"],
        "keys": [key["public_key"] for key in found["keys"]],
        "skipped": found["skipped"],
        "source": source,
        "verified_at": datetime.now(UTC).isoformat(),
    }


async def at_booking(token_info: dict, username: str, booking) -> dict[str, Any]:
    """Verified keys for a new or edited booking. ``booking`` is the caller's stored one, if there is one."""
    try:
        found, _ = await _verify(token_info["user_id"], username)
    except github_ssh.GitHubSshUnavailable as exc:
        # An edit or a repeated request must not fail because of GitHub when the same account is already verified.
        before = stored(booking) if booking is not None and booking.user_id == token_info["user_id"] else None
        if before is not None and before["login"].lower() == username.lower():
            return before
        raise http_error(exc) from None
    except github_ssh.GitHubSshInvalid as exc:
        raise http_error(exc) from None
    return _verified(found, "booking")


async def at_start(github: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """The keys to open the booking for, or the reason why nothing may be opened."""
    try:
        found = await github_ssh.resolve_keys(github["login"], refresh=True)
    except (github_ssh.GitHubSshInvalid, github_ssh.GitHubSshMoved) as exc:
        return None, error_code(exc)
    except github_ssh.GitHubSshUnavailable:
        return {**github, "source": "fallback"}, None
    if found["id"] != github["id"]:
        return None, _CODE + "account_changed"  # Somebody else took a login that was given up.
    return _verified(found, "start"), None


def checked_recently(row, now: datetime) -> bool:
    return bool(row.last_error_code and row.last_error_code.startswith(_CODE) and now - row.updated_at < RETRY)


def same_access(row, public_key: str, github: dict[str, Any] | None) -> bool:
    """Whether a repeated request asks for the access the booking has. The keys of an account may have changed."""
    before = stored(row)
    if github or before:
        return bool(github and before and github["id"] == before["id"])
    return row.ssh_public_key == public_key


def added(row) -> dict[str, Any] | None:
    value = row.instance_request.get(ADDED) if isinstance(row.instance_request, dict) else None
    return value if isinstance(value, dict) else None


def account_open(row) -> bool:
    """Whether the account of a booking was opened on its server, so that new keys need a change there."""
    return row.status == "active" or (
        row.status in {"scheduled", "waiting_capacity"} and gpu_booking_access_window.held_pre(row)
    )


def _own_keys(row, github: dict[str, Any] | None) -> list[str]:
    return github["keys"] if github else (row.ssh_public_key or "").splitlines()


def _later_keys(row, own: list[str]) -> list[dict[str, Any]]:
    """The added keys without those that a GitHub account has gained meanwhile."""
    known = {line.split()[1] for line in own if " " in line}
    return [key for key in (added(row) or {"keys": []})["keys"] if key["public_key"].split()[1] not in known]


def granted_keys(row, github: dict[str, Any] | None = None) -> str:
    """The public keys of a booking, one per line."""
    own = _own_keys(row, github or stored(row))
    return "\n".join([*own, *(key["public_key"] for key in _later_keys(row, own))])


def access_dto(row) -> dict[str, Any]:
    """How the owner of a booking logs in: the method and the fingerprints."""
    github = stored(row)
    own = _own_keys(row, github)
    keys = []
    for entry in [*({"public_key": line} for line in own), *_later_keys(row, own)]:
        try:
            _, key_type, fingerprint = ssh_key_identity(entry["public_key"])
        except ValueError:
            continue
        about = {key: entry[key] for key in ("source", "github_login", "added_at") if key in entry}
        keys.append({"key_type": key_type, "fingerprint": fingerprint, **({"added": about} if about else {})})
    update = {}
    later = added(row)
    if later is not None and row.status in {"scheduled", "waiting_capacity", "active"}:
        opened = account_open(row)
        update["update"] = {
            "state": later["state"] if opened else "scheduled",
            "error_code": later["error_code"] if opened and later["state"] == "pending" else None,
        }
    if github is None:
        return {"method": "key", "keys": keys, **update}
    return {
        "method": "github",
        "github_login": github["login"],
        "keys": keys,
        "skipped": github["skipped"],
        "source": github["source"],
        **update,
    }
