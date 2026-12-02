"""Independent sensitive-authentication metadata and protected-file proposal.

Synthetic record construction supplies test data only. It proves neither live
authority, JWT verification, session rotation, factor strength nor real recovery.
Product imports occur inside tests; only the coordinator executes the proposal.
"""

from __future__ import annotations

import copy
import json
import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
ISSUER = "https://identity.example.invalid/organization"
GENERATION = "deployment-owned-generation-a"
PROOF_FIELDS = {
    "proof_id",
    "purpose",
    "transaction_id",
    "principal_id",
    "tenant_id",
    "session_id",
    "evidence_kind",
    "provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
    "transaction_started_at",
    "authenticated_at",
    "verified_at",
    "expires_at",
}
BINDING_FIELDS = (
    "transaction_id",
    "tenant_id",
    "principal_id",
    "session_id",
    "provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
    "issuer",
    "subject",
    "transaction_started_at",
    "expires_at",
)
CURRENT_FIELDS = (
    "tenant_id",
    "principal_id",
    "session_id",
    "provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
    "issuer",
    "subject",
    "expires_at",
)
MATCH_FIELDS = (
    "tenant_id",
    "principal_id",
    "session_id",
    "provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
    "issuer",
    "subject",
)


def policy():
    from ai_support import login_freshness

    return login_freshness


def binding_values(**changes):
    value = {
        "transaction_id": "transaction-a",
        "tenant_id": "tenant-a",
        "principal_id": "principal-a",
        "session_id": "predecessor-a",
        "provider_id": "connection-a",
        "provider_revision": 7,
        "authorization_revision": 11,
        "recovery_generation": GENERATION,
        "issuer": ISSUER,
        "subject": "opaque-case-SUBJECT-a",
        "transaction_started_at": NOW - timedelta(seconds=30),
        "expires_at": NOW + timedelta(seconds=270),
    }
    value.update(changes)
    return value


def current_values(**changes):
    value = {
        "tenant_id": "tenant-a",
        "principal_id": "principal-a",
        "session_id": "predecessor-a",
        "provider_id": "connection-a",
        "provider_revision": 7,
        "authorization_revision": 11,
        "recovery_generation": GENERATION,
        "issuer": ISSUER,
        "subject": "opaque-case-SUBJECT-a",
        "expires_at": NOW + timedelta(hours=1),
    }
    value.update(changes)
    return value


def evidence_values(**changes):
    value = {
        "issuer": ISSUER,
        "subject": "opaque-case-SUBJECT-a",
        "auth_time": int(NOW.timestamp()) - 20,
    }
    value.update(changes)
    return value


def proof_inputs(module, *, binding=None, current=None, evidence=None, **changes):
    value = {
        "binding": module.ReauthenticationBinding(
            **(binding_values() if binding is None else binding)
        ),
        "current": module.CurrentSession(**(current_values() if current is None else current)),
        "evidence": module.OidcEvidence(**(evidence_values() if evidence is None else evidence)),
        "recovery": module.PinnedRecoveryGeneration(recovery_generation=GENERATION),
        "proof_id": "proof-a",
        "successor_session_id": "successor-a",
        "successor_expires_at": NOW + timedelta(hours=1),
        "verified_at": NOW,
    }
    value.update(changes)
    return value


def successor(module, **changes):
    value = current_values(session_id="successor-a")
    value.update(changes)
    return module.CurrentSession(**value)


def json_time(value):
    assert type(value) is str
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert result.tzinfo is not None and result.utcoffset() == timedelta(0)
    return result


def canonical_proof_shape(proof):
    from jsonschema import Draft202012Validator, FormatChecker

    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "docs/contracts/schemas/domain.schema.json").read_text())
    definition = schema["$defs"]["SensitiveAuthenticationProof"]
    assert len(definition["properties"]) == len(definition["required"]) == 15
    assert set(definition["properties"]) == set(definition["required"]) == PROOF_FIELDS
    assert set(proof) == PROOF_FIELDS
    Draft202012Validator(
        {**schema, "$ref": "#/$defs/SensitiveAuthenticationProof"}, format_checker=FormatChecker()
    ).validate(proof)
    json.dumps(proof, allow_nan=False)


def write_generation(tmp_path, value=None, *, raw=None, mode=0o600):
    path = tmp_path / "recovery-generation.json"
    payload = json.dumps({"recovery_generation": GENERATION} if value is None else value).encode()
    path.write_bytes(payload if raw is None else raw)
    path.chmod(mode)
    return path


def test_proof_has_exact_fifteen_canonical_fields_and_successor_binding():
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    canonical_proof_shape(proof)
    assert proof["proof_id"] == "proof-a"
    assert proof["purpose"] == "sensitive_reauthentication"
    assert proof["evidence_kind"] == "oidc_auth_time"
    assert proof["transaction_id"] == "transaction-a"
    assert proof["session_id"] == "successor-a"
    for field in (
        "tenant_id",
        "principal_id",
        "provider_id",
        "provider_revision",
        "authorization_revision",
        "recovery_generation",
    ):
        assert proof[field] == current_values()[field]
    assert json_time(proof["transaction_started_at"]) == NOW - timedelta(seconds=30)
    assert json_time(proof["authenticated_at"]) == NOW - timedelta(seconds=20)
    assert json_time(proof["verified_at"]) == NOW
    assert json_time(proof["expires_at"]) == NOW + timedelta(seconds=280)
    assert (
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=NOW
        )
        is None
    )


@pytest.mark.parametrize(
    ("auth_delta", "session_delta", "expected_delta"),
    [(-20, 3600, 280), (20, 3600, 300), (-20, 45, 45), (0, 300, 300)],
)
def test_expiry_is_earliest_of_authentication_verification_and_successor_expiry(
    auth_delta, session_delta, expected_delta
):
    module = policy()
    inputs = proof_inputs(
        module,
        evidence=evidence_values(auth_time=int(NOW.timestamp()) + auth_delta),
        successor_expires_at=NOW + timedelta(seconds=session_delta),
    )
    proof = module.make_oidc_proof(**inputs)
    assert json_time(proof["expires_at"]) == NOW + timedelta(seconds=expected_delta)


@pytest.mark.parametrize("field", MATCH_FIELDS)
def test_each_predecessor_binding_must_match_current_authority_exactly(field):
    module = policy()
    changed = binding_values()
    changed[field] = (
        changed[field] + 1 if type(changed[field]) is int else changed[field] + "-other"
    )
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, binding=changed))


@pytest.mark.parametrize("field", ["issuer", "subject"])
@pytest.mark.parametrize("change", ["different", "case", "trailing-space"])
def test_signed_evidence_must_match_bound_issuer_and_subject_without_normalization(field, change):
    module = policy()
    value = evidence_values()
    if change == "case":
        value[field] = value[field].upper()
    elif change == "trailing-space":
        value[field] += " "
    else:
        value[field] += "-other"
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, evidence=value))


@pytest.mark.parametrize(
    "auth_time",
    [
        None,
        True,
        False,
        "1795953580",
        1.5,
        float(int(NOW.timestamp()) - 20),
        float("nan"),
        float("inf"),
        2**100,
        -(2**100),
    ],
)
def test_auth_time_is_strict_integer_never_coerced(auth_time):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(module, evidence=evidence_values(auth_time=auth_time))
        )


@pytest.mark.parametrize("delta", [-90, 60])
def test_signed_auth_time_accepts_exact_sixty_second_skew_edges(delta):
    module = policy()
    inputs = proof_inputs(module, evidence=evidence_values(auth_time=int(NOW.timestamp()) + delta))
    canonical_proof_shape(module.make_oidc_proof(**inputs))


@pytest.mark.parametrize("delta", [-91, 61, -300, -1000000, 1000000])
def test_signed_auth_time_denies_outside_bound_transaction_skew(delta):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(module, evidence=evidence_values(auth_time=int(NOW.timestamp()) + delta))
        )


@pytest.mark.parametrize("age", [300, 301])
def test_skew_never_extends_three_hundred_second_authentication_age(age):
    module = policy()
    bound = binding_values(
        transaction_started_at=NOW - timedelta(seconds=250), expires_at=NOW + timedelta(seconds=50)
    )
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(
                module,
                binding=bound,
                evidence=evidence_values(auth_time=int(NOW.timestamp()) - age),
            )
        )


def test_authentication_age_just_below_three_hundred_is_valid():
    module = policy()
    inputs = proof_inputs(
        module,
        binding=binding_values(
            transaction_started_at=NOW - timedelta(seconds=250),
            expires_at=NOW + timedelta(seconds=50),
        ),
        evidence=evidence_values(auth_time=int(NOW.timestamp()) - 299),
    )
    proof = module.make_oidc_proof(**inputs)
    assert json_time(proof["expires_at"]) == NOW + timedelta(seconds=1)


@pytest.mark.parametrize(
    ("start_delta", "expiry_delta", "verified_delta"),
    [(1, 270, 0), (-30, 0, 0), (-30, -1, 0), (-30, -31, -30), (-30, 270, 270)],
)
def test_verification_must_occur_inside_finite_transaction(
    start_delta, expiry_delta, verified_delta
):
    module = policy()
    bound = binding_values(
        transaction_started_at=NOW + timedelta(seconds=start_delta),
        expires_at=NOW + timedelta(seconds=expiry_delta),
    )
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(
                module, binding=bound, verified_at=NOW + timedelta(seconds=verified_delta)
            )
        )


def test_verification_at_transaction_start_is_valid():
    module = policy()
    inputs = proof_inputs(
        module,
        binding=binding_values(transaction_started_at=NOW),
        evidence=evidence_values(auth_time=int(NOW.timestamp())),
    )
    canonical_proof_shape(module.make_oidc_proof(**inputs))


def test_sensitive_transaction_cannot_exceed_five_minutes():
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(
                module,
                binding=binding_values(
                    transaction_started_at=NOW - timedelta(seconds=30),
                    expires_at=NOW + timedelta(seconds=271),
                ),
            )
        )


def test_zero_authority_revisions_are_canonical_integers_not_missing_values():
    module = policy()
    inputs = proof_inputs(
        module,
        binding=binding_values(provider_revision=0, authorization_revision=0),
        current=current_values(provider_revision=0, authorization_revision=0),
    )
    proof = module.make_oidc_proof(**inputs)
    assert proof["provider_revision"] == proof["authorization_revision"] == 0
    assert type(proof["provider_revision"]) is type(proof["authorization_revision"]) is int


@pytest.mark.parametrize("field", ["provider_revision", "authorization_revision"])
@pytest.mark.parametrize("value", [True, False, -1, 7.0, "7", None])
def test_matching_but_malformed_revision_inputs_do_not_gain_authority(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(
                module,
                binding=binding_values(**{field: value}),
                current=current_values(**{field: value}),
            )
        )


@pytest.mark.parametrize(
    "field",
    ["tenant_id", "principal_id", "session_id", "provider_id", "recovery_generation", "subject"],
)
@pytest.mark.parametrize("value", [None, True, 7, "", "x" * 513])
def test_matching_but_malformed_binding_strings_are_denied(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(
            **proof_inputs(
                module,
                binding=binding_values(**{field: value}),
                current=current_values(**{field: value}),
            )
        )


@pytest.mark.parametrize("field", ["proof_id", "successor_session_id"])
@pytest.mark.parametrize("value", [None, True, 1, "", "x" * 513])
def test_proof_and_successor_identifiers_are_required_bounded_strings(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, **{field: value}))


def test_successor_must_not_reuse_predecessor_session_identifier():
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, successor_session_id="predecessor-a"))


@pytest.mark.parametrize("delta", [-1, 0])
def test_both_current_and_successor_sessions_must_be_live_at_verification(delta):
    module = policy()
    expiry = NOW + timedelta(seconds=delta)
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, current=current_values(expires_at=expiry)))
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, successor_expires_at=expiry))


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        0,
        "2026-11-29T12:00:00Z",
        NOW.replace(tzinfo=None),
        NOW.astimezone(timezone(timedelta(hours=1))),
    ],
)
@pytest.mark.parametrize(
    "field",
    [
        "verified_at",
        "successor_expires_at",
        "transaction_started_at",
        "transaction_expires_at",
        "current_expires_at",
    ],
)
def test_all_datetime_arguments_require_aware_utc_values(field, value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        if field == "transaction_started_at":
            inputs = proof_inputs(module, binding=binding_values(transaction_started_at=value))
        elif field == "transaction_expires_at":
            inputs = proof_inputs(module, binding=binding_values(expires_at=value))
        elif field == "current_expires_at":
            inputs = proof_inputs(module, current=current_values(expires_at=value))
        else:
            inputs = proof_inputs(module, **{field: value})
        module.make_oidc_proof(**inputs)


@pytest.mark.parametrize("location", ["binding", "current", "pin"])
def test_recovery_generation_must_agree_across_all_three_inputs(location):
    module = policy()
    changes = {}
    if location == "binding":
        changes["binding"] = binding_values(recovery_generation="generation-b")
    elif location == "current":
        changes["current"] = current_values(recovery_generation="generation-b")
    else:
        changes["recovery"] = module.PinnedRecoveryGeneration(recovery_generation="generation-b")
    with pytest.raises(module.LoginContractError):
        module.make_oidc_proof(**proof_inputs(module, **changes))


def test_record_fields_are_immutable_and_proof_output_is_detached():
    module = policy()
    original_binding = binding_values()
    original_current = current_values()
    original_evidence = evidence_values()
    inputs = proof_inputs(
        module, binding=original_binding, current=original_current, evidence=original_evidence
    )
    original_binding["principal_id"] = "mutated-caller-binding"
    original_current["principal_id"] = "mutated-caller-session"
    original_evidence["subject"] = "mutated-caller-subject"
    proof = module.make_oidc_proof(**inputs)
    assert proof["principal_id"] == "principal-a"
    for record, field, changed in [
        (inputs["binding"], "principal_id", "other"),
        (inputs["current"], "session_id", "other"),
        (inputs["evidence"], "auth_time", 0),
        (inputs["recovery"], "recovery_generation", "other"),
    ]:
        with pytest.raises((AttributeError, TypeError)):
            setattr(record, field, changed)
    proof["principal_id"] = "mutated-output"
    assert inputs["binding"].principal_id == inputs["current"].principal_id == "principal-a"


@pytest.mark.parametrize("record", ["binding", "current", "evidence", "recovery"])
def test_record_constructors_deny_unknown_fields(record):
    module = policy()
    records = {
        "binding": (module.ReauthenticationBinding, binding_values()),
        "current": (module.CurrentSession, current_values()),
        "evidence": (module.OidcEvidence, evidence_values()),
        "recovery": (module.PinnedRecoveryGeneration, {"recovery_generation": GENERATION}),
    }
    constructor, values = records[record]
    with pytest.raises((TypeError, module.LoginContractError)):
        constructor(**values, client_claimed_authority=True)


@pytest.mark.parametrize("field", BINDING_FIELDS)
def test_binding_record_has_no_implicit_authority_or_time_defaults(field):
    module = policy()
    values = binding_values()
    del values[field]
    with pytest.raises((TypeError, module.LoginContractError)):
        module.ReauthenticationBinding(**values)


@pytest.mark.parametrize("field", CURRENT_FIELDS)
def test_current_record_has_no_implicit_identity_revision_or_expiry_defaults(field):
    module = policy()
    values = current_values()
    del values[field]
    with pytest.raises((TypeError, module.LoginContractError)):
        module.CurrentSession(**values)


def test_current_proof_check_does_not_mutate_the_metadata():
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    before = copy.deepcopy(proof)
    assert (
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=NOW
        )
        is None
    )
    assert proof == before


@pytest.mark.parametrize("field", sorted(PROOF_FIELDS))
def test_current_proof_requires_every_canonical_field(field):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    del proof[field]
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=NOW
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("purpose", "login"),
        ("purpose", "federation_test"),
        ("evidence_kind", "local_password_totp"),
        ("tenant_id", None),
        ("provider_id", None),
        ("provider_revision", None),
        ("provider_revision", True),
        ("authorization_revision", True),
        ("authorization_revision", 11.0),
        ("provider_revision", 7.0),
        ("proof_id", ""),
        ("transaction_id", ""),
        ("recovery_generation", ""),
        ("authenticated_at", True),
        ("authenticated_at", NOW),
        ("verified_at", "2026-11-29T12:00:00"),
        ("expires_at", "not-a-date"),
        ("raw_id_token", "secret-signed-token"),
        ("fresh", True),
    ],
)
def test_current_proof_denies_wrong_purpose_type_shape_and_browser_authority(field, value):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    proof[field] = value
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=NOW
        )


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "principal_id",
        "session_id",
        "provider_id",
        "provider_revision",
        "authorization_revision",
        "recovery_generation",
    ],
)
def test_current_proof_denies_each_replaced_live_binding(field):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    original = current_values(session_id="successor-a")[field]
    changed = original + 1 if type(original) is int else original + "-replacement"
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof,
            current=successor(module, **{field: changed}),
            recovery=inputs["recovery"],
            now=NOW,
        )


def test_predecessor_or_new_recovery_pin_cannot_reuse_successor_proof():
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=inputs["current"], recovery=inputs["recovery"], now=NOW
        )
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof,
            current=successor(module),
            recovery=module.PinnedRecoveryGeneration(recovery_generation="generation-b"),
            now=NOW,
        )


@pytest.mark.parametrize("now_delta", [280, 281, 300])
def test_current_proof_is_expired_at_exact_deadline_not_afterward_only(now_delta):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof,
            current=successor(module),
            recovery=inputs["recovery"],
            now=NOW + timedelta(seconds=now_delta),
        )


def test_current_proof_just_before_deadline_remains_valid():
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    assert (
        module.require_current_proof(
            proof,
            current=successor(module),
            recovery=inputs["recovery"],
            now=NOW + timedelta(seconds=279, microseconds=999999),
        )
        is None
    )


@pytest.mark.parametrize(
    "field", ["authenticated_at", "verified_at", "transaction_started_at", "expires_at"]
)
def test_mixed_time_metadata_cannot_extend_or_reorder_a_valid_proof(field):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    replacements = {
        "authenticated_at": (NOW - timedelta(seconds=301)).isoformat(),
        "verified_at": (NOW + timedelta(seconds=1)).isoformat(),
        "transaction_started_at": (NOW + timedelta(seconds=1)).isoformat(),
        "expires_at": (NOW + timedelta(seconds=301)).isoformat(),
    }
    proof[field] = replacements[field]
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=NOW
        )


def test_current_proof_denies_expired_live_session_and_time_before_verification():
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=successor(module, expires_at=NOW), recovery=inputs["recovery"], now=NOW
        )
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof,
            current=successor(module),
            recovery=inputs["recovery"],
            now=NOW - timedelta(microseconds=1),
        )


@pytest.mark.parametrize("value", [None, True, 1, [], "proof"])
def test_current_proof_requires_mapping(value):
    module = policy()
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            value,
            current=successor(module),
            recovery=module.PinnedRecoveryGeneration(recovery_generation=GENERATION),
            now=NOW,
        )


@pytest.mark.parametrize("now", [None, True, 1, "2026-11-29T12:00:00Z", NOW.replace(tzinfo=None)])
def test_current_proof_requires_typed_aware_clock(now):
    module = policy()
    inputs = proof_inputs(module)
    proof = module.make_oidc_proof(**inputs)
    with pytest.raises(module.LoginContractError):
        module.require_current_proof(
            proof, current=successor(module), recovery=inputs["recovery"], now=now
        )


@pytest.mark.parametrize("generation", [GENERATION, "g" * 512])
def test_protected_generation_load_is_exact_read_only_and_immutable(tmp_path, generation):
    module = policy()
    path = write_generation(tmp_path, {"recovery_generation": generation})
    content, before = path.read_bytes(), path.stat()
    pin = module.load_recovery_generation(path)
    assert isinstance(pin, module.PinnedRecoveryGeneration)
    assert pin.recovery_generation == generation
    assert path.read_bytes() == content
    after = path.stat()
    assert (after.st_ino, after.st_mode, after.st_uid, after.st_size, after.st_mtime_ns) == (
        before.st_ino,
        before.st_mode,
        before.st_uid,
        before.st_size,
        before.st_mtime_ns,
    )
    with pytest.raises((AttributeError, TypeError)):
        pin.recovery_generation = "application-manufactured"


def test_loaded_pin_is_detached_for_process_lifetime_not_auto_reloaded(tmp_path):
    module = policy()
    path = write_generation(tmp_path)
    pin = module.load_recovery_generation(path)
    path.write_text(json.dumps({"recovery_generation": "deployment-generation-b"}))
    assert pin.recovery_generation == GENERATION
    path.unlink()
    assert pin.recovery_generation == GENERATION


def test_absent_generation_denies_without_creating_file_or_parent(tmp_path):
    module = policy()
    path = tmp_path / "absent-parent" / "generation.json"
    before = list(tmp_path.iterdir())
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert list(tmp_path.iterdir()) == before
    assert not path.parent.exists()


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b"null",
        b"[]",
        b'"generation-a"',
        b"42",
        b"true",
        b'{"recovery_generation":"a","recovery_generation":"b"}',
        b'{"recovery_generation":"a","unexpected":true}',
        b'{"recovery_generation":"a"} trailing',
        b'{"recovery_generation":NaN}',
        b'{"recovery_generation":"\xff"}',
    ],
)
def test_generation_file_rejects_nonobject_ambiguous_or_malformed_json(tmp_path, raw):
    module = policy()
    path = write_generation(tmp_path, raw=raw)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert path.read_bytes() == raw


@pytest.mark.parametrize("generation", [None, True, False, 1, 1.0, [], {}, "", "g" * 513])
def test_generation_is_nonempty_bounded_string_without_coercion(tmp_path, generation):
    module = policy()
    path = write_generation(tmp_path, {"recovery_generation": generation})
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)


def test_generation_field_is_required(tmp_path):
    module = policy()
    path = write_generation(tmp_path, {})
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)


@pytest.mark.parametrize("mode", [0o620, 0o602, 0o622, 0o666])
def test_generation_file_denies_group_or_world_write_permissions(tmp_path, mode):
    module = policy()
    path = write_generation(tmp_path, mode=mode)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)


def test_generation_file_denies_directory_and_final_symlink(tmp_path):
    module = policy()
    target = write_generation(tmp_path)
    link = tmp_path / "generation-link.json"
    link.symlink_to(target)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(tmp_path)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(link)
    assert target.read_text() == json.dumps({"recovery_generation": GENERATION})


def test_generation_file_denies_hardlinked_content(tmp_path):
    module = policy()
    target = write_generation(tmp_path)
    alias = tmp_path / "other-generation.json"
    os.link(target, alias)
    assert target.stat().st_nlink == 2
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(target)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(alias)


def test_generation_error_never_echoes_untrusted_file_content(tmp_path):
    module = policy()
    assert issubclass(module.LoginContractError, ValueError)
    marker = "private-recovery-input-never-echo"
    path = write_generation(tmp_path, {"recovery_generation": marker, "extra": marker})
    with pytest.raises(module.LoginContractError) as captured:
        module.load_recovery_generation(path)
    assert marker not in str(captured.value)
    assert marker not in repr(captured.value)


# Proposed interface-v2 file-join extension. All earlier proposal cases above
# remain byte-for-byte unchanged. No test in this file has been executed here.


def padded_generation_bytes(size):
    content = json.dumps({"recovery_generation": GENERATION}).encode("utf-8")
    assert len(content) <= size
    return content + b" " * (size - len(content))


def replace_os_reference(monkeypatch, module, owner, name, replacement):
    """Instrument an OS boundary and any identical imported product alias.

    This does not replace a product predicate or its result. The identity-based
    alias handling avoids requiring `import os` versus `from os import read`.
    Native/C/custom I/O paths outside these boundaries are not qualified here.
    """
    original = getattr(owner, name)
    for alias, value in tuple(vars(module).items()):
        if value is original:
            monkeypatch.setattr(module, alias, replacement)
    monkeypatch.setattr(owner, name, replacement)


def observe_descriptor_reads(monkeypatch, module, path, after_first_read=None):
    """Real bytes and real descriptor; optional deterministic real-file race.

    The mutation occurs after the first actual read returns but before the
    product receives it. No thread, process, scheduler or native UID isolation
    is claimed. Missing instrumentation is an explicit fixture failure.
    """
    import builtins
    import io

    initial = path.stat()
    identity = (initial.st_dev, initial.st_ino)
    real_fstat = os.fstat
    observations = {"opens": [], "reads": [], "bytes": 0, "event_fired": False}

    def matches(fd):
        try:
            value = real_fstat(fd)
        except (OSError, TypeError, ValueError):
            return False
        return (value.st_dev, value.st_ino) == identity

    def record(fd, requested, returned):
        if not matches(fd):
            return
        observations["reads"].append(requested)
        observations["bytes"] += returned
        if after_first_read is not None and not observations["event_fired"]:
            observations["event_fired"] = True
            after_first_read()

    real_open = os.open

    def descriptor_open(*args, **kwargs):
        fd = real_open(*args, **kwargs)
        if matches(fd):
            flags = args[1] if len(args) > 1 else kwargs["flags"]
            observations["opens"].append(flags)
        return fd

    real_read = os.read

    def descriptor_read(fd, count):
        result = real_read(fd, count)
        record(fd, count, len(result))
        return result

    class ObservedFile:
        def __init__(self, stream):
            self.stream = stream

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def read(self, size=-1):
            result = self.stream.read(size)
            record(self.stream.fileno(), size, len(result))
            return result

        def read1(self, size=-1):
            result = self.stream.read1(size)
            record(self.stream.fileno(), size, len(result))
            return result

        def readinto(self, buffer):
            result = self.stream.readinto(buffer)
            record(self.stream.fileno(), len(buffer), result or 0)
            return result

    def instrument_file_open(original):
        def opened(*args, **kwargs):
            stream = original(*args, **kwargs)
            if isinstance(stream, ObservedFile):
                return stream
            return ObservedFile(stream) if matches(stream.fileno()) else stream

        return opened

    replace_os_reference(monkeypatch, module, os, "open", descriptor_open)
    replace_os_reference(monkeypatch, module, os, "read", descriptor_read)
    for owner, name in ((os, "fdopen"), (io, "open"), (builtins, "open")):
        replace_os_reference(
            monkeypatch, module, owner, name, instrument_file_open(getattr(owner, name))
        )
    return observations


class SimulatedStatMetadata:
    """Only simulated predicate evidence; never actual chown or owner isolation."""

    def __init__(self, actual, overrides):
        self.actual = actual
        self.overrides = dict(overrides)

    def __getattr__(self, name):
        return self.overrides[name] if name in self.overrides else getattr(self.actual, name)

    def __len__(self):
        return len(self.actual)

    def __getitem__(self, index):
        fields = (
            "st_mode",
            "st_ino",
            "st_dev",
            "st_nlink",
            "st_uid",
            "st_gid",
            "st_size",
            "st_atime",
            "st_mtime",
            "st_ctime",
        )
        values = tuple(getattr(self, field) for field in fields)
        return values[index]

    def __iter__(self):
        return iter(tuple(self[index] for index in range(len(self))))


def simulate_stat_metadata(monkeypatch, module, path, transform):
    """Preserve real file I/O, substitute labeled OS metadata for this inode."""
    initial = path.stat()
    identity = (initial.st_dev, initial.st_ino)
    observations = {"fstat": 0, "stat": 0, "lstat": 0}

    def instrument(name, original):
        def observed(*args, **kwargs):
            actual = original(*args, **kwargs)
            if (actual.st_dev, actual.st_ino) != identity:
                return actual
            observations[name] += 1
            overrides = transform(name, observations[name], actual)
            return SimulatedStatMetadata(actual, overrides) if overrides else actual

        return observed

    for name in ("fstat", "stat", "lstat"):
        replace_os_reference(monkeypatch, module, os, name, instrument(name, getattr(os, name)))
    return observations


@pytest.mark.parametrize("size", [8191, 8192])
def test_v2_real_file_accepts_valid_json_at_exact_byte_cap(tmp_path, size):
    module = policy()
    raw = padded_generation_bytes(size)
    path = write_generation(tmp_path, raw=raw)
    assert path.stat().st_size == size
    assert module.load_recovery_generation(path).recovery_generation == GENERATION
    assert path.read_bytes() == raw


@pytest.mark.parametrize("size", [8193, 16384])
def test_v2_real_file_rejects_otherwise_valid_json_over_byte_cap(tmp_path, size):
    module = policy()
    raw = padded_generation_bytes(size)
    path = write_generation(tmp_path, raw=raw)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert path.stat().st_size == size
    assert path.read_bytes() == raw


@pytest.mark.parametrize("generation", ["🙂" * 512, "e\u0301" * 256, "  exact-generation  "])
def test_v2_real_file_preserves_exact_unicode_value_without_normalization(tmp_path, generation):
    module = policy()
    raw = json.dumps({"recovery_generation": generation}, ensure_ascii=False).encode("utf-8")
    path = write_generation(tmp_path, raw=raw)
    assert module.load_recovery_generation(path).recovery_generation == generation


def test_v2_real_file_rejects_513_unicode_codepoints_even_below_byte_cap(tmp_path):
    module = policy()
    raw = json.dumps({"recovery_generation": "🙂" * 513}, ensure_ascii=False).encode("utf-8")
    assert len(raw) < 8192
    path = write_generation(tmp_path, raw=raw)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)


def test_v2_real_file_requires_absolute_path_without_cwd_lookup(tmp_path, monkeypatch):
    module = policy()
    path = write_generation(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(Path(path.name))
    assert path.exists()


def test_v2_real_file_effective_uid_ownership_is_accepted(tmp_path):
    module = policy()
    path = write_generation(tmp_path)
    assert path.stat().st_uid == os.geteuid()
    assert module.load_recovery_generation(path).recovery_generation == GENERATION


@pytest.mark.parametrize("owner", ["root", "effective", "foreign"])
def test_v2_simulated_owner_predicate_accepts_only_root_or_effective_uid(
    tmp_path, monkeypatch, owner
):
    module = policy()
    path = write_generation(tmp_path)
    effective = os.geteuid()
    uid = {"root": 0, "effective": effective, "foreign": max(effective, 0) + 10001}[owner]
    observed = simulate_stat_metadata(
        monkeypatch, module, path, lambda _name, _count, _actual: {"st_uid": uid}
    )
    if owner == "foreign":
        with pytest.raises(module.LoginContractError):
            module.load_recovery_generation(path)
    else:
        assert module.load_recovery_generation(path).recovery_generation == GENERATION
    assert sum(observed.values()) > 0, "OS metadata fixture was not exercised"


def test_v2_real_descriptor_open_is_nofollow_and_read_is_bounded(tmp_path, monkeypatch):
    module = policy()
    path = write_generation(tmp_path, raw=padded_generation_bytes(8192))
    observed = observe_descriptor_reads(monkeypatch, module, path)
    assert module.load_recovery_generation(path).recovery_generation == GENERATION
    assert observed["opens"], "Final descriptor open observation was not exercised"
    assert all(flags & os.O_NOFOLLOW for flags in observed["opens"])
    assert observed["reads"], "Bounded descriptor read observation was not exercised"
    assert all(type(size) is int and 0 <= size <= 8193 for size in observed["reads"])
    assert observed["bytes"] <= 8193


@pytest.mark.parametrize(
    "change", ["same-content-replacement", "different-content-replacement", "unlink", "symlink"]
)
def test_v2_real_current_path_race_after_descriptor_read_denies(tmp_path, monkeypatch, change):
    module = policy()
    path = write_generation(tmp_path)
    original = path.read_bytes()
    replacement = tmp_path / "deployment-replacement.json"
    replacement.write_bytes(
        original
        if change == "same-content-replacement"
        else json.dumps({"recovery_generation": "deployment-generation-b"}).encode("utf-8")
    )
    replacement.chmod(0o600)

    def mutate_current_path():
        if change in {"same-content-replacement", "different-content-replacement"}:
            os.replace(replacement, path)
        elif change == "unlink":
            path.unlink()
        else:
            path.unlink()
            path.symlink_to(replacement)

    observed = observe_descriptor_reads(monkeypatch, module, path, mutate_current_path)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert observed["event_fired"], "Real-file mutation did not occur at descriptor-read boundary"


@pytest.mark.parametrize("change", ["size", "mtime", "permissions", "link-count"])
def test_v2_real_descriptor_metadata_change_during_read_denies(tmp_path, monkeypatch, change):
    module = policy()
    path = write_generation(tmp_path)
    before = path.stat()

    def mutate_open_file():
        if change == "size":
            with path.open("ab") as stream:
                stream.write(b" ")
        elif change == "mtime":
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000000))
        elif change == "permissions":
            path.chmod(0o620)
        else:
            os.link(path, tmp_path / "new-hardlink.json")

    observed = observe_descriptor_reads(monkeypatch, module, path, mutate_open_file)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert observed["event_fired"], "Real-file metadata mutation did not occur during read"


@pytest.mark.parametrize(
    "field",
    ["st_dev", "st_ino", "st_uid", "st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns"],
)
def test_v2_simulated_after_read_descriptor_metadata_change_denies(tmp_path, monkeypatch, field):
    module = policy()
    path = write_generation(tmp_path)
    reads = observe_descriptor_reads(monkeypatch, module, path, lambda: None)

    def second_descriptor_metadata(name, count, actual):
        if name != "fstat" or count < 2 or not reads["event_fired"]:
            return {}
        if field == "st_uid":
            value = max(os.geteuid(), 0) + 10001
        elif field == "st_mode":
            value = actual.st_mode | 0o020
        else:
            value = getattr(actual, field) + 1
        return {field: value}

    observed = simulate_stat_metadata(monkeypatch, module, path, second_descriptor_metadata)
    with pytest.raises(module.LoginContractError):
        module.load_recovery_generation(path)
    assert reads["event_fired"], "Simulated metadata change was not preceded by actual file read"
    assert observed["fstat"] >= 2, "Before/after descriptor metadata seam was not exercised"
