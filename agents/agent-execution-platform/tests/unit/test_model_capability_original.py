"""No synthetic record or reconstructed object is an original attempt owner."""

import copy
import hashlib
import inspect
import pickle
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.unit.test_model_capability_records import transport_material
from tests.unit.test_model_qualification import qualification_record

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control.configuration_inputs import CanonicalRecord
from ai_support.model_configurations import capability_original as original
from ai_support.model_configurations.capability_original import read_model_capability_original
from ai_support.model_configurations.qualification import decode_model_qualification


@pytest.mark.parametrize("owner", [None, {}, {"completed": True}, object()])
def test_projection_cannot_extract_live_original(owner):
    with (
        pytest.raises(ValueError),
        read_model_capability_original(
            owner,
            operation_id="operation",
            verification_id="verification",
            reservation_id="reservation",
        ),
    ):
        pytest.fail("Caller projection became original custody")


def test_reconstructed_actual_type_and_detached_material_cannot_supply_custody(monkeypatch):
    def transaction(*args):
        pytest.fail("Unregistered owner reached SQL")

    monkeypatch.setattr(original, "_transaction", transaction)
    stale = object.__new__(verification.VerificationAttemptOwner)

    class Lookalike(verification.VerificationAttemptOwner):
        pass

    for owner in (
        stale,
        object.__new__(Lookalike),
        transport_material(),
        transport_material().record,
    ):
        with (
            pytest.raises(ValueError),
            read_model_capability_original(
                owner,
                operation_id="operation",
                verification_id="verification",
                reservation_id="reservation",
            ),
        ):
            pytest.fail("Reconstructed owner became live custody")
    assert stale not in verification._ATTEMPTS


def test_public_factory_has_only_actual_owner_and_three_selectors():
    assert tuple(inspect.signature(read_model_capability_original).parameters) == (
        "owner",
        "operation_id",
        "verification_id",
        "reservation_id",
    )
    for supplied in ("qualification", "report", "callback", "connection", "endpoint", "payload"):
        with pytest.raises(TypeError):
            read_model_capability_original(
                None,
                operation_id="o",
                verification_id="v",
                reservation_id="r",
                **{supplied: object()},
            )


@pytest.mark.parametrize("field", ["operation_id", "verification_id", "reservation_id"])
@pytest.mark.parametrize("value", ["other", 1, True, "", "x" * 513, "bad\0id"])
def test_exact_selector_correspondence(field, value):
    retained = {
        "operation_id": "operation",
        "verification_id": "verification",
        "reservation_id": "reservation",
    }
    requested = {**retained, field: value}
    with pytest.raises(ValueError):
        original._matches_selectors(retained, requested)


def test_live_original_has_no_reconstruction_constructor_and_no_serialization():
    with pytest.raises(TypeError):
        original.CurrentModelCapabilityOriginal()
    with pytest.raises(ValueError):
        original.CurrentModelCapabilityOriginal(object(), None, {}, "x", None, object())
    reconstructed = object.__new__(original.CurrentModelCapabilityOriginal)
    object.__setattr__(reconstructed, "_lifetime", object())
    object.__setattr__(reconstructed, "_material_bytes", transport_material().canonical_bytes)
    with pytest.raises(ValueError):
        reconstructed.recheck()
    with pytest.raises(ValueError):
        _ = reconstructed.material
    for transform in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            transform(reconstructed)


def completed_projection():
    """Pure comparison input; constructing these bytes issues no live original."""
    q = qualification_record()
    report = b"{}"
    q["completion"]["evidence_sha256"] = hashlib.sha256(report).hexdigest()
    q["completion"]["receipt_sha256"] = hashlib.sha256(
        canonical_json(
            {key: value for key, value in q["completion"].items() if key != "receipt_sha256"}
        )
    ).hexdigest()
    q["qualification_id"] = (
        "pmq:"
        + hashlib.sha256(
            canonical_json(
                {
                    "profile": q["qualification_profile"],
                    "operation_id": q["operation_id"],
                    "completion_receipt_sha256": q["completion"]["receipt_sha256"],
                }
            )
        ).hexdigest()
    )
    decode_model_qualification(canonical_json(q))
    completed = verification.CompletedVerification(
        CanonicalRecord(canonical_json(q["grant"])),
        canonical_json(q["reservation"]),
        canonical_json(q["completion"]),
        q["authority"]["recovery_generation"],
        False,
        report,
    )
    return q, completed


@pytest.mark.parametrize(
    "change",
    [
        "revocation",
        "recovery",
        "grant",
        "reservation",
        "completion",
        "report",
        "expiry",
        "after-expiry",
        "reconstructed",
    ],
)
def test_original_comparison_refuses_revocation_expiry_and_changed_bytes(change):
    q, completed = completed_projection()
    now = datetime(2030, 1, 1, 0, 2, tzinfo=UTC)
    original._completion_current(completed, q, now)  # pure equality only, no issuer
    if change == "revocation":
        completed = replace(completed, explicit_revocation=True)
    elif change == "recovery":
        completed = replace(completed, recovery_generation="new")
    elif change == "grant":
        completed = replace(completed, grant=CanonicalRecord(b"{}"))
    elif change == "reservation":
        completed = replace(completed, _reservation_bytes=b"{}")
    elif change == "completion":
        completed = replace(completed, _completion_bytes=b"{}")
    elif change == "report":
        completed = replace(completed, report_bytes=b"[]")
    elif change == "reconstructed":
        completed = SimpleNamespace()
    else:
        now = datetime(2030, 1, 1, 1, tzinfo=UTC) + timedelta(seconds=int(change == "after-expiry"))
    with pytest.raises(ValueError):
        original._completion_current(completed, q, now)


@pytest.mark.parametrize(
    "state", [TransactionStatus.IDLE, TransactionStatus.INERROR, TransactionStatus.UNKNOWN]
)
def test_transaction_identity_never_creates_a_replacement_transaction(state):
    def execute(*args):
        pytest.fail("Inactive transaction reached query")

    projection = SimpleNamespace(
        _connection=SimpleNamespace(
            closed=False, info=SimpleNamespace(transaction_status=state), execute=execute
        )
    )
    with pytest.raises(ValueError):
        original._transaction_identity(projection)


def test_error_propagation_does_not_convert_system_failure_into_unavailable_material(monkeypatch):
    def unavailable(*args):
        raise OSError("inert owner connection failure")

    # Fault injection only: no original can be constructed or yielded here.
    monkeypatch.setattr(original, "_identities", lambda *args: {})
    monkeypatch.setattr(original, "_transaction", unavailable)
    owner = SimpleNamespace(_connection=None, _binding=None)
    with (
        pytest.raises(OSError, match="inert owner connection failure"),
        read_model_capability_original(
            owner, operation_id="o", verification_id="v", reservation_id="r"
        ),
    ):
        pytest.fail("System failure became a result")


@pytest.mark.parametrize("replacement", ["connection", "binding"])
def test_owner_replacement_refuses_before_any_original_read(monkeypatch, replacement):
    """Privileged negative fault injection only; no genuine owner/issuer is tested."""

    def forbidden(*args):
        pytest.fail("Replaced owner reached the original reader")

    monkeypatch.setattr(original, "_read_original", forbidden)
    owner = SimpleNamespace(_connection=object(), _binding={"identity": "original"})
    lifetime = object()
    original._LIVE.add(lifetime)
    try:
        current = original.CurrentModelCapabilityOriginal(
            original._TOKEN, owner, {}, "transaction", transport_material(), lifetime
        )
        if replacement == "connection":
            owner._connection = object()
        else:
            owner._binding["identity"] = "changed"
        with pytest.raises(ValueError):
            current.recheck()
    finally:
        original._LIVE.remove(lifetime)
