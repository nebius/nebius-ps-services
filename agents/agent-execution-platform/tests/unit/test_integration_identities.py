"""Intent identity and unchanged caller declarations at the canonical record boundary."""

import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.integration_identities.service import IntegrationIdentities, validate_intent


def intent(**changes):
    return {
        "application_project_id": "project",
        "environment_id": "environment",
        "service": "research",
        "display_name": "Research identity",
        "principal_kind": "provider_account",
        "owner_ref": "declared-owner",
        "entra_identity_ref": None,
        "provider_subject": "declared-subject",
        "provider_tenant": "declared-provider",
        "approved_resources": ["b", "a"],
        "approved_permissions": ["search"],
        "approval_evidence_ref": "declared-evidence",
        "review_due_at": "2030-01-01T01:00:00+01:00",
        **changes,
    }


class Capture:
    def __init__(self):
        self.calls = []

    def execute(self, statement, values):
        self.calls.append((statement, values))


def record(value):
    registry = ContractRegistry()
    registry.validate("IntegrationIdentityRequest", value)
    validate_intent(value)
    db = Capture()
    service = IntegrationIdentities(
        db,
        SimpleNamespace(registry=registry),
        {
            "tenant_id": "tenant",
            "principal_id": "actor",
            "project_permissions": {"application_project_id": "project"},
        },
    )
    result = service.create(value)
    return result[1], db.calls


def test_digest_is_exact_declaration_not_generated_identity_or_observation():
    value = intent(display_name="é / e\u0301")
    first, calls = record(value)
    second, _ = record(dict(reversed(list(value.items()))))
    assert first["identity_id"] != second["identity_id"]
    assert (
        first["intent_digest"]
        == second["intent_digest"]
        == hashlib.sha256(canonical_json(value)).hexdigest()
    )
    assert {key: first[key] for key in value} == value
    assert first["generation"] == 1 and first["verification_state"] == "unverified"
    assert [query.split()[2] for query, _ in calls] == [
        "aep.integration_identities",
        "aep.access_audit",
        "aep.access_outbox",
    ]
    assert calls[1][1][-1].obj == {"application_project_id": "project"}
    assert "provider_subject" not in calls[1][1][-2].obj
    reordered, _ = record(intent(approved_resources=["a", "b"]))
    original, _ = record(intent())
    equivalent_time, _ = record(intent(review_due_at="2030-01-01T00:00:00Z"))
    assert (
        len(
            {
                reordered["intent_digest"],
                original["intent_digest"],
                equivalent_time["intent_digest"],
            }
        )
        == 3
    )


@pytest.mark.parametrize(
    "kind,reference",
    [
        ("entra_user", "declared-entra"),
        ("entra_application", "declared-entra"),
        ("provider_service_account", None),
        ("provider_app", None),
        ("provider_bot", None),
        ("workload", None),
        ("delegated_user", None),
        ("provider_account", None),
    ],
)
def test_declared_principal_kinds_are_never_verified(kind, reference):
    result, _ = record(intent(principal_kind=kind, entra_identity_ref=reference))
    assert result["principal_kind"] == kind and result["verification_state"] == "unverified"


@pytest.mark.parametrize(
    "field,value",
    [
        ("provider_subject", "a\x00b"),
        ("approved_resources", ["a\x00b"]),
        ("display_name", "\ud800"),
        ("approved_permissions", ["\udfff"]),
        ("review_due_at", "2030-02-31T01:00:00Z"),
        ("review_due_at", "2030-01-01"),
        ("approved_permissions", ["repeat", "repeat"]),
        ("generation", 1),
        ("verification_state", "unverified"),
        ("owner_scope", "project"),
        ("identity_id", "caller"),
        ("intent_digest", "0" * 64),
        ("principal_kind", "unknown"),
        ("environment_id", ""),
        ("service", "x" * 513),
    ],
)
def test_invalid_or_forged_intent_is_rejected_before_any_record(field, value):
    with pytest.raises((ValueError, HTTPException)):
        record(intent(**{field: value}))


def test_single_record_must_fit_the_bounded_page():
    # date-time permits arbitrarily precise fractions; body bounds alone do not
    # reserve the generated metadata needed in a response.
    from ai_support.integration_identities.service import PAGE_BYTES

    value = intent(review_due_at="2030-01-01T00:00:00." + "1" * (PAGE_BYTES - 400) + "Z")
    assert len(canonical_json(value)) < 1024 * 1024
    with pytest.raises(HTTPException) as rejected:
        record(value)
    assert rejected.value.status_code == 413
