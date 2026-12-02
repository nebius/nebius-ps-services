"""Independent SLICE-006 connection policy proposal; no live authority is inferred.

Imports occur inside tests so missing production behavior fails at the exercised
boundary, not collection. Synthetic records are inputs, not approved connections.
Only the coordinator may materialize, freeze and execute this private proposal.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
ISSUER = "https://identity.example.invalid/organization"
ORIGIN = "https://portal.example.invalid"
PROFILE_ID = "approved-synthetic-profile"
CREATE_FIELDS = (
    "display_name",
    "entra_directory_id",
    "client_id",
    "provider_kind",
    "provider_profile_id",
    "issuer",
)
DRAFT_FIELDS = ("display_name", "client_id", "expected_revision", "provider_profile_id")
CONNECTION_FIELDS = (
    "tenant_id",
    "identity_provider_id",
    "display_name",
    "entra_directory_id",
    "client_id",
    "issuer",
    "redirect_uri",
    "scopes",
    "revision",
    "draft_digest",
    "active_revision",
    "state",
    "credential",
    "test_receipt_id",
    "provider_kind",
    "provider_profile_id",
    "metadata_digest",
    "first_activated_at",
)


def policy():
    from ai_support import login_connections

    return login_connections


def approved_profile(**changes):
    from ai_support.oidc_profile import OIDCProfile

    value = {
        "profile_id": PROFILE_ID,
        "issuer": ISSUER,
        "authorization_endpoint": ISSUER + "/authorize",
        "token_endpoint": ISSUER + "/token",
        "jwks_uri": ISSUER + "/keys",
        "client_auth_method": "client_secret_basic",
        "client_assertion_algorithm": None,
        "id_token_algorithms": ["RS256"],
        "authorization_response_iss_supported": True,
        "pkce_s256": True,
        "auth_time_max_age": True,
        "metadata_digest": "b" * 64,
    }
    value.update(changes)
    return OIDCProfile.from_mapping(value)


def create(**changes):
    value = {
        "display_name": "Organization sign-in",
        "entra_directory_id": None,
        "client_id": None,
        "provider_kind": "oidc",
        "provider_profile_id": PROFILE_ID,
        "issuer": ISSUER,
    }
    value.update(changes)
    return value


def draft(**changes):
    value = {
        "display_name": "Updated organization sign-in",
        "client_id": "registered-client",
        "expected_revision": 7,
        "provider_profile_id": PROFILE_ID,
    }
    value.update(changes)
    return value


def connection(**changes):
    value = {
        "tenant_id": "tenant-a",
        "identity_provider_id": "connection-a",
        "display_name": "Organization sign-in",
        "entra_directory_id": None,
        "client_id": "registered-client",
        "issuer": ISSUER,
        "redirect_uri": ORIGIN + "/auth/callback/connection-a",
        "scopes": ["openid", "profile", "email"],
        "revision": 7,
        "draft_digest": "a" * 64,
        "active_revision": 7,
        "state": "active",
        "credential": {
            "credential_generation": 3,
            "status": "verified",
            "expires_at": "2026-11-30T12:00:00Z",
            "method": "client_secret",
            "expires_at_source": "administrator",
            "certificate_sha256": None,
        },
        "test_receipt_id": "test-receipt-a",
        "provider_kind": "oidc",
        "provider_profile_id": PROFILE_ID,
        "metadata_digest": "b" * 64,
        "first_activated_at": "2026-11-28T12:00:00Z",
    }
    value.update(changes)
    return value


def reservation(**changes):
    value = connection(
        client_id=None,
        state="draft",
        active_revision=None,
        first_activated_at=None,
        test_receipt_id=None,
        credential={
            "credential_generation": 0,
            "status": "absent",
            "expires_at": None,
            "method": "client_secret",
            "expires_at_source": "unknown",
            "certificate_sha256": None,
        },
    )
    value.update(changes)
    return value


def validate_wire(name, value):
    from jsonschema import Draft202012Validator, FormatChecker

    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "docs/contracts/schemas/domain.schema.json").read_text())
    Draft202012Validator(
        {**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
    ).validate(value)
    return schema["$defs"][name]


def test_positive_inputs_are_the_complete_canonical_contracts():
    assert set(validate_wire("FederationCreate", create())["required"]) == set(CREATE_FIELDS)
    assert set(validate_wire("FederationDraftCommand", draft())["required"]) == set(DRAFT_FIELDS)
    assert set(validate_wire("FederationConnection", connection())["required"]) == set(
        CONNECTION_FIELDS
    )
    validate_wire("FederationConnection", reservation())


@pytest.mark.parametrize("identifier", ["connection-a", "A_b-09", "9" * 64])
def test_callback_is_derived_from_exact_trusted_origin_and_identifier(identifier):
    module = policy()
    assert module.derive_callback(ORIGIN, identifier) == ORIGIN + "/auth/callback/" + identifier


@pytest.mark.parametrize(
    "origin",
    [
        None,
        1,
        True,
        "",
        "http://portal.example.invalid",
        "//portal.example.invalid",
        "https://user:password@portal.example.invalid",
        "https://portal.example.invalid/path",
        "https://portal.example.invalid?next=evil",
        "https://portal.example.invalid#fragment",
        "https://portal.example.invalid\\evil",
        "https://portal.example.invalid\r\nHost: evil",
        " https://portal.example.invalid",
        "https://",
        "https://portal.example.invalid:0",
    ],
)
def test_callback_rejects_unsafe_origin_without_normalizing_it(origin):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.derive_callback(origin, "connection-a")


@pytest.mark.parametrize(
    "identifier",
    [
        None,
        True,
        7,
        "",
        "..",
        ".",
        "../other",
        "a/b",
        "a\\b",
        "a?x=1",
        "a#x",
        "a%2Fb",
        "%2e%2e",
        "a b",
        "a\nother",
        "x" * 513,
    ],
)
def test_callback_rejects_path_escaping_or_malformed_identifier(identifier):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.derive_callback(ORIGIN, identifier)


@pytest.mark.parametrize("client", [None, "registered-client"])
def test_reservation_accepts_exact_inert_or_completed_input_without_mutating_it(client):
    module = policy()
    command = create(client_id=client)
    before = copy.deepcopy(command)
    assert module.validate_reservation(command, profile=approved_profile()) is None
    assert command == before


@pytest.mark.parametrize("field", CREATE_FIELDS)
def test_reservation_rejects_every_missing_required_field(field):
    module = policy()
    command = create()
    del command[field]
    with pytest.raises(module.LoginContractError):
        module.validate_reservation(command, profile=approved_profile())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", ""),
        ("display_name", "x" * 513),
        ("display_name", 1),
        ("client_id", ""),
        ("client_id", True),
        ("client_id", "x" * 513),
        ("issuer", ISSUER + "/other"),
        ("issuer", ISSUER + "/"),
        ("provider_profile_id", "different-profile"),
        ("provider_kind", "saml"),
        ("entra_directory_id", "00000000-0000-4000-8000-000000000001"),
        ("redirect_uri", "https://attacker.example.invalid/callback"),
        ("credential", {"client_secret": "never-echo-secret"}),
        ("state", "active"),
        ("authorization_revision", 9),
    ],
)
def test_reservation_rejects_malformed_identity_or_unowned_fields(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.validate_reservation(create(**{field: value}), profile=approved_profile())


@pytest.mark.parametrize("value", [None, True, 1, [], "command"])
def test_reservation_requires_a_mapping(value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.validate_reservation(value, profile=approved_profile())


def test_revision_completes_reservation_without_mutating_identity_or_nested_input():
    module = policy()
    current, command = reservation(), draft()
    before_current, before_command = copy.deepcopy(current), copy.deepcopy(command)
    assert module.validate_revision(current, command, profile=approved_profile()) is None
    assert current == before_current
    assert command == before_command


def test_never_activated_complete_draft_can_correct_client():
    module = policy()
    current = reservation(client_id="mistyped-client")
    assert module.validate_revision(current, draft(), profile=approved_profile()) is None


@pytest.mark.parametrize("state", ["active", "disabled", "retired", "draft", "tested"])
@pytest.mark.parametrize("client", [None, "replacement-client"])
def test_first_activation_permanently_locks_client_even_after_disable_or_restore(state, client):
    module = policy()
    current = connection(state=state)
    with pytest.raises(module.LoginContractError):
        module.validate_revision(current, draft(client_id=client), profile=approved_profile())


@pytest.mark.parametrize("field", DRAFT_FIELDS)
def test_revision_requires_every_command_field(field):
    module = policy()
    command = draft()
    del command[field]
    with pytest.raises(module.LoginContractError):
        module.validate_revision(reservation(), command, profile=approved_profile())


@pytest.mark.parametrize("revision", [True, False, -1, 7.0, "7", None, 6, 8])
def test_revision_requires_exact_strict_expected_revision(revision):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.validate_revision(
            reservation(), draft(expected_revision=revision), profile=approved_profile()
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("issuer", ISSUER + "/switched"),
        ("provider_kind", "entra"),
        ("entra_directory_id", "00000000-0000-4000-8000-000000000001"),
        ("tenant_id", "tenant-b"),
        ("identity_provider_id", "connection-b"),
        ("subject_namespace", "different"),
        ("first_activated_at", None),
    ],
)
def test_revision_does_not_accept_identity_or_activation_overrides(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.validate_revision(reservation(), draft(**{field: value}), profile=approved_profile())


def test_revision_profile_switch_requires_same_issuer_and_exact_selected_profile():
    module = policy()
    switched = approved_profile(profile_id="profile-b", issuer=ISSUER + "/other")
    with pytest.raises(module.LoginContractError):
        module.validate_revision(
            reservation(), draft(provider_profile_id="profile-b"), profile=switched
        )
    with pytest.raises(module.LoginContractError):
        module.validate_revision(
            reservation(), draft(provider_profile_id="profile-b"), profile=approved_profile()
        )


def test_active_connection_is_ready_without_input_mutation():
    module = policy()
    value = connection()
    before = copy.deepcopy(value)
    assert module.require_login_ready(value, profile=approved_profile(), now=NOW) is None
    assert value == before


def test_readiness_accepts_canonical_zero_revision_without_treating_it_as_false():
    module = policy()
    value = connection(revision=0, active_revision=0)
    value["credential"]["credential_generation"] = 0
    assert module.require_login_ready(value, profile=approved_profile(), now=NOW) is None


@pytest.mark.parametrize("field", CONNECTION_FIELDS)
def test_readiness_requires_complete_snapshot(field):
    module = policy()
    value = connection()
    del value[field]
    with pytest.raises(module.LoginContractError):
        module.require_login_ready(value, profile=approved_profile(), now=NOW)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("state", "draft"),
        ("state", "tested"),
        ("state", "disabled"),
        ("state", "retired"),
        ("client_id", None),
        ("client_id", ""),
        ("first_activated_at", None),
        ("active_revision", None),
        ("active_revision", 6),
        ("active_revision", 8),
        ("active_revision", True),
        ("revision", True),
        ("revision", 7.0),
        ("provider_profile_id", "other-profile"),
        ("metadata_digest", "c" * 64),
        ("issuer", ISSUER + "/other"),
        ("scopes", ["openid", "profile", "email", "offline_access"]),
        ("unexpected", True),
    ],
)
def test_login_denies_incomplete_stale_or_mixed_connection(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.require_login_ready(
            connection(**{field: value}), profile=approved_profile(), now=NOW
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "absent"),
        ("status", "staged"),
        ("status", "revoked"),
        ("status", "uncertain"),
        ("credential_generation", True),
        ("credential_generation", -1),
        ("credential_generation", 3.0),
        ("expires_at", None),
        ("expires_at", "2026-11-29T11:59:59Z"),
        ("expires_at", "2026-11-29T12:00:00Z"),
        ("expires_at", "2026-11-30T12:00:00"),
        ("expires_at_source", "unknown"),
        ("method", "certificate"),
        ("client_secret", "never-return-this-secret"),
    ],
)
def test_login_requires_supported_verified_unexpired_credential_metadata(field, value):
    module = policy()
    candidate = connection()
    candidate["credential"][field] = value
    with pytest.raises(module.LoginContractError):
        module.require_login_ready(candidate, profile=approved_profile(), now=NOW)


@pytest.mark.parametrize(
    "now",
    [
        None,
        True,
        0,
        "2026-11-29T12:00:00Z",
        NOW.replace(tzinfo=None),
        NOW.astimezone(timezone(timedelta(hours=1))),
    ],
)
def test_login_requires_aware_utc_clock_input(now):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.require_login_ready(connection(), profile=approved_profile(), now=now)


def test_public_options_are_exact_schema_detached_and_exclude_private_metadata():
    module = policy()
    values = [
        connection(),
        connection(identity_provider_id="connection-b", display_name="Second IdP"),
    ]
    before = copy.deepcopy(values)
    result = module.public_options(values)
    validate_wire("LoginConnectionOptions", result)
    assert len(result["connections"]) == 2
    assert {item["connection_id"]: item["display_name"] for item in result["connections"]} == {
        "connection-a": "Organization sign-in",
        "connection-b": "Second IdP",
    }
    assert values == before
    values[0]["display_name"] = "changed after call"
    values[0]["credential"]["status"] = "revoked"
    assert (
        next(item for item in result["connections"] if item["connection_id"] == "connection-a")[
            "display_name"
        ]
        == "Organization sign-in"
    )
    next(item for item in result["connections"] if item["connection_id"] == "connection-b")[
        "display_name"
    ] = "changed result"
    assert values[1]["display_name"] == "Second IdP"


def test_public_options_empty_and_exact_ten_boundary():
    module = policy()
    assert module.public_options([]) == {"connections": []}
    values = [connection(identity_provider_id=f"connection-{index}") for index in range(10)]
    result = module.public_options(values)
    validate_wire("LoginConnectionOptions", result)
    assert len(result["connections"]) == 10
    assert {item["connection_id"] for item in result["connections"]} == {
        item["identity_provider_id"] for item in values
    }


@pytest.mark.parametrize("label", ["A" * 120, "組" * 120, "🙂" * 120])
def test_public_label_bound_counts_unicode_codepoints_not_utf8_bytes(label):
    module = policy()
    result = module.public_options([connection(display_name=label)])
    validate_wire("LoginConnectionOptions", result)
    assert result["connections"][0]["display_name"] == label


def test_public_options_overflow_never_returns_more_than_ten_connections():
    module = policy()
    values = [connection(identity_provider_id=f"connection-{index}") for index in range(11)]
    # The freeze specifies the public bound, not truncation order versus denial.
    try:
        result = module.public_options(values)
    except module.LoginContractError:
        return
    validate_wire("LoginConnectionOptions", result)
    assert len(result["connections"]) <= 10
    assert {item["connection_id"] for item in result["connections"]} <= {
        item["identity_provider_id"] for item in values
    }


@pytest.mark.parametrize("label", ["A" * 121, "組" * 512, "sign-in\r\n\x00\x1bother"])
def test_public_options_never_exposes_oversized_or_control_character_labels(label):
    module = policy()
    # Sanitization or explicit denial is permitted; no invented escaping scheme.
    try:
        result = module.public_options([connection(display_name=label)])
    except module.LoginContractError:
        return
    validate_wire("LoginConnectionOptions", result)
    for item in result["connections"]:
        assert not any(
            ord(character) < 32 or ord(character) == 127 for character in item["display_name"]
        )


def test_contract_errors_never_echo_untrusted_command_or_secret_fields():
    module = policy()
    assert issubclass(module.LoginContractError, ValueError)
    messages = []
    for marker in ("sensitive-one-do-not-echo", "sensitive-two-do-not-echo"):
        with pytest.raises(module.LoginContractError) as captured:
            module.validate_reservation(create(client_secret=marker), profile=approved_profile())
        assert marker not in str(captured.value)
        assert marker not in repr(captured.value)
        messages.append(str(captured.value))
    assert messages[0] == messages[1]


@pytest.mark.parametrize("value", [None, {}, True, "approved-synthetic-profile"])
def test_policy_does_not_treat_profile_label_or_mapping_as_approved_profile(value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.validate_reservation(create(), profile=value)
    with pytest.raises(module.LoginContractError):
        module.require_login_ready(connection(), profile=value, now=NOW)
