"""Native mapping pin derived from the Kolla mapping source must equal the backend guard's digest."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import native_oidc

_HELPER = Path(__file__).resolve().parents[2] / "deploy/kolla/ansible/roles/afterglow/files/render_effective_config.py"

RULES = [
    {
        "local": [{"user": {"name": "alice", "domain": {"id": "acct"}, "type": "local"}}],
        "remote": [
            {"type": "OIDC-email", "any_one_of": ["alice@example.test"]},
            {"type": "OIDC-email_verified", "any_one_of": ["1", "true"]},
        ],
    },
    {
        "local": [{"groups": "{0}", "domain": {"id": "dmslab"}}],
        "remote": [{"type": "OIDC-groups_direct"}, {"type": "OIDC-email_verified", "any_one_of": ["true"]}],
    },
]


@pytest.fixture
def renderer():
    spec = importlib.util.spec_from_file_location("kolla_native_pin_renderer", _HELPER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source(tmp_path: Path, rules) -> Path:
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(rules), encoding="utf-8")
    return path


def _config(pin: str | None = None) -> dict:
    native = {
        "mode": "ephemeral",
        "mapping_id": "sso_oidc_mapping",
        "account_domain_id": "acct",
        "personal_domain_id": "personal",
    }
    if pin is not None:
        native["sha256"] = pin
    return {"auth": {"providers": {"dmslab_gitlab_domain": {"native_mapping": native}}}}


def _mappings(path: Path) -> list[dict]:
    return [{"name": "sso_oidc_mapping", "file": str(path)}]


def _pin(config: dict) -> str:
    return config["auth"]["providers"]["dmslab_gitlab_domain"]["native_mapping"]["sha256"]


def test_derived_pin_is_accepted_by_backend_guard(renderer, tmp_path: Path) -> None:
    pin = _pin(renderer.pin_native_mappings(_config(), _mappings(_source(tmp_path, RULES))))
    live = {"id": "sso_oidc_mapping", "schema_version": "2.0", "rules": RULES}
    assert native_oidc.mapping_matches(
        live, SimpleNamespace(mapping_id="sso_oidc_mapping", sha256=pin, account_domain_id="acct")
    )


def test_changed_source_rules_move_the_derived_pin_and_reject_the_old_one(renderer, tmp_path: Path) -> None:
    old = _pin(renderer.pin_native_mappings(_config(), _mappings(_source(tmp_path, RULES))))
    changed = RULES + [{"local": [], "remote": []}]
    new = _pin(renderer.pin_native_mappings(_config(), _mappings(_source(tmp_path, changed))))
    assert new != old
    live = {"id": "sso_oidc_mapping", "schema_version": "2.0", "rules": changed}
    assert not native_oidc.mapping_matches(
        live, SimpleNamespace(mapping_id="sso_oidc_mapping", sha256=old, account_domain_id="acct")
    )


def test_operator_declared_pin_must_equal_the_derived_value(renderer, tmp_path: Path) -> None:
    source = _source(tmp_path, RULES)
    derived = _pin(renderer.pin_native_mappings(_config(), _mappings(source)))
    assert _pin(renderer.pin_native_mappings(_config(derived), _mappings(source))) == derived
    with pytest.raises(ValueError, match="differs"):
        renderer.pin_native_mappings(_config("f" * 64), _mappings(source))


def test_missing_or_ambiguous_source_fails_closed(renderer, tmp_path: Path) -> None:
    source = _source(tmp_path, RULES)
    with pytest.raises(ValueError, match="missing or ambiguous"):
        renderer.pin_native_mappings(_config(), [])
    with pytest.raises(ValueError, match="missing or ambiguous"):
        renderer.pin_native_mappings(_config(), _mappings(source) + _mappings(source))


def test_non_native_config_needs_no_mapping_source(renderer) -> None:
    config = {"auth": {"providers": {"plain": {"kind": "oidc"}}}}
    assert renderer.pin_native_mappings(config, []) == config


def test_invalid_schema_or_empty_rules_are_rejected(renderer) -> None:
    with pytest.raises(ValueError):
        renderer.native_mapping_digest("1.0", RULES)
    with pytest.raises(ValueError):
        renderer.native_mapping_digest("2.0", [])


def test_live_digest_cli_matches_the_derived_pin(renderer, tmp_path: Path) -> None:
    derived = _pin(renderer.pin_native_mappings(_config(), _mappings(_source(tmp_path, RULES))))
    live = json.dumps({"id": "sso_oidc_mapping", "schema_version": "2.0", "rules": RULES})
    completed = subprocess.run(
        [sys.executable, str(_HELPER), "--mapping-digest"],
        input=live,
        text=True,
        capture_output=True,
        check=True,
    )
    assert completed.stdout.strip() == derived


def test_live_digest_sets_aside_only_afterglow_account_rules(renderer) -> None:
    pin = renderer.native_mapping_digest("2.0", RULES)
    approved = {
        "local": [{"user": {"name": "newcomer", "type": "local", "domain": {"id": "acct"}}}],
        "remote": [
            {"type": "OIDC-email", "any_one_of": ["Newcomer@Example.test", "Newcomer@example.test"]},
            {"type": "OIDC-email_verified", "any_one_of": ["1", "true"]},
        ],
    }

    def live(version, rules, pin, account="acct"):
        return renderer.live_mapping_digest(version, rules, pin, account)

    assert live("2.0", RULES, pin) == pin
    assert live("2.0", [approved, *RULES], pin) == pin
    assert live("2.0", [approved, approved, *RULES], pin) == pin
    # The same documents are what the backend guard accepts.
    descriptor = SimpleNamespace(mapping_id="m", sha256=pin, account_domain_id="acct")
    mapping = SimpleNamespace(id="m", schema_version="2.0", rules=[approved, *RULES])
    assert native_oidc.split_mapping(mapping, descriptor) == ([approved], RULES)
    ephemeral = {**approved, "local": [{"user": {"name": "{0}", "type": "ephemeral", "domain": {"id": "acct"}}}]}
    grouped = {**approved, "local": [*approved["local"], {"group": {"name": "admins", "domain": {"id": "acct"}}}]}
    for tampered in (
        [*RULES, approved],
        [ephemeral, *RULES],
        [grouped, *RULES],
        [approved, RULES[1]],
        [approved, RULES[0], {**RULES[1], "remote": [{"type": "OIDC-groups_direct"}]}],
    ):
        assert live("2.0", tampered, pin) != pin
        assert (
            native_oidc.split_mapping(SimpleNamespace(id="m", schema_version="2.0", rules=tampered), descriptor) is None
        )
    result = subprocess.run(
        [sys.executable, str(_HELPER), "--live-mapping-digest", pin, "acct"],
        input=json.dumps({"schema_version": "2.0", "rules": [approved, *RULES], "id": "m"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == pin


def _variants(approved):
    """Leading rules on which a loose shape check and the backend guard used to disagree."""
    user = approved["local"][0]["user"]
    emails, fence = approved["remote"]

    def with_user(**changes):
        return {**approved, "local": [{"user": {**user, **changes}}]}

    def with_emails(values):
        return {**approved, "remote": [{**emails, "any_one_of": values}, fence]}

    return {
        "exact": approved,
        "no-fence": {**approved, "remote": [emails]},
        "other-domain": with_user(domain={"id": "elsewhere"}),
        "template-name": with_user(name="{0}"),
        "empty-name": with_user(name=""),
        "numeric-name": with_user(name=7),
        "two-people": with_emails(["a@example.test", "b@example.test"]),
        "four-spellings": with_emails(["A@x.test", "a@x.test", "a@X.test", "A@X.test"]),
        "no-email": with_emails([]),
        "not-an-address": with_emails(["newcomer"]),
        "non-string-email": with_emails([1]),
        "regex-email": {**approved, "remote": [{**emails, "regex": True}, fence]},
        "other-second-predicate": {**approved, "remote": [emails, {"type": "OIDC-groups", "any_one_of": ["x"]}]},
        "fence-not-any-one-of": {**approved, "remote": [emails, {"type": "OIDC-email_verified", "not_any_of": ["0"]}]},
        "three-predicates": {**approved, "remote": [emails, fence, fence]},
        "extra-key": {**approved, "extra": 1},
        "not-a-rule": "rule",
    }


def test_precheck_and_runtime_accept_exactly_the_same_leading_rules(renderer) -> None:
    pin = renderer.native_mapping_digest("2.0", RULES)
    approved = {
        "local": [{"user": {"name": "newcomer", "type": "local", "domain": {"id": "acct"}}}],
        "remote": [
            {"type": "OIDC-email", "any_one_of": ["Newcomer@Example.test", "newcomer@example.test"]},
            {"type": "OIDC-email_verified", "any_one_of": ["1", "true"]},
        ],
    }
    descriptor = SimpleNamespace(mapping_id="m", sha256=pin, account_domain_id="acct")
    accepted = set()
    for name, rule in _variants(approved).items():
        runtime = native_oidc._managed_rule(rule, descriptor)
        assert renderer._afterglow_account_rule(rule, "acct") is runtime, name
        mapping = SimpleNamespace(id="m", schema_version="2.0", rules=[rule, *RULES])
        assert (renderer.live_mapping_digest("2.0", [rule, *RULES], pin, "acct") == pin) is (
            native_oidc.split_mapping(mapping, descriptor) is not None
        ), name
        if runtime:
            accepted.add(name)
    assert accepted == {"exact", "no-fence"}
    assert renderer.MAX_ACCOUNT_RULES == native_oidc.MAX_MANAGED_RULES
    # The precheck receives the same Accounts domain the runtime pins.
    assert renderer.native_mapping_pins(_config(pin)) == [
        {"mapping_id": "sso_oidc_mapping", "sha256": pin, "account_domain_id": "acct"}
    ]
