"""Pure bounds and call ordering; synthetic values never establish original custody."""

import asyncio
import copy
import inspect
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.fixtures.domain_enrollment import authority
from tests.unit.test_foundation_contract import budget_policy

from ai_support.contracts import canonical_json
from ai_support.deployment_control import domain_enrollment as owner_module
from ai_support.deployment_control import domain_enrollment_inventory as inventory
from ai_support.deployment_control import domain_enrollment_policy as policy
from ai_support.deployment_control.domain_enrollment_authority import _EnrollmentAuthority
from ai_support.domain_budgets.enrollment_guard import _source_names
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    EnrollmentError,
    digest,
)


def observation(domain="knowledge_db"):
    return {
        "schema_version": 1,
        "domain": domain,
        "authority_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "row_counts": dict.fromkeys(inventory._NONAPPLICATION_NAMES, 0),
        "source_bytes": 0,
        "completion_reserved_bytes": 0,
        "qualified_for_runtime": False,
    }


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_detached_observation_has_exact_seven_sources_and_no_authority(domain):
    value = observation(domain)
    result = inventory.EnrollmentInventoryObservation(canonical_json(value))
    assert result.record == value
    assert tuple(value["row_counts"]) == _source_names(domain)
    assert len(value["row_counts"]) == 7
    assert result.record["qualified_for_runtime"] is False
    result.record["row_counts"].clear()
    assert len(result.record["row_counts"]) == 7
    assert "knowledge_db" not in repr(result)


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "extra",
        "application",
        "row_bool",
        "row_float",
        "rows",
        "source",
        "reserve",
        "qualified",
        "schema",
        "domain",
    ],
)
def test_observation_closed_shape_and_shared_bounds(fault):
    value = observation()
    if fault == "missing":
        value["row_counts"].pop("aep.domain_records")
    elif fault == "extra":
        value["row_counts"]["other"] = 0
    elif fault == "application":
        value["domain"] = "application_db"
    elif fault in {"row_bool", "row_float", "rows"}:
        value["row_counts"]["aep.domain_records"] = {
            "row_bool": True,
            "row_float": 1.5,
            "rows": MAX_ROWS + 1,
        }[fault]
    elif fault in {"source", "reserve"}:
        value["source_bytes" if fault == "source" else "completion_reserved_bytes"] = MAX_BYTES + 1
    else:
        field, replacement = {
            "qualified": ("qualified_for_runtime", True),
            "schema": ("schema_version", True),
            "domain": ("domain", "other"),
        }[fault]
        value[field] = replacement
    with pytest.raises(EnrollmentError):
        inventory.EnrollmentInventoryObservation(canonical_json(value))


def policy_content():
    """Unsigned semantic fixture only; never passed as authenticated verifier output."""
    tenant = budget_policy()
    global_value = {
        "authority_id": "synthetic-authority",
        "deployment_id": tenant["deployment_id"],
        "window_id": tenant["window_id"],
        "revision": 1,
        "global_limits": {row["dimension"]: row["tenant_limit"] for row in tenant["dimensions"]},
    }
    raw_tenant, raw_global = canonical_json(tenant), canonical_json(global_value)
    original = SimpleNamespace(
        expected_deployment_id=tenant["deployment_id"],
        expected_environment_id="environment",
        raw_tenant_budget_policy=raw_tenant,
        raw_global_budget_policy=raw_global,
        raw_manifest=canonical_json({"artifacts": [{"digest": "0" * 64}]}),
    )
    profile = canonical_json(
        {
            "spec": {
                "project_execution": {
                    "tenant_budget_policy_digest": digest(raw_tenant),
                    "global_budget_policy_digest": digest(raw_global),
                }
            }
        }
    )
    purpose = authority("knowledge_db").record
    purpose["identity"]["deployment_id"] = tenant["deployment_id"]
    purpose["window_id"] = tenant["window_id"]
    purpose["global_policy_sha256"] = digest(raw_global)
    return original, profile, purpose


def test_policy_content_join_is_pure_and_does_not_create_custody():
    original, profile, purpose = policy_content()
    before = copy.deepcopy(vars(original)), profile, copy.deepcopy(purpose)
    assert policy._join_policy(original, profile, purpose) is None
    assert (vars(original), profile, purpose) == before


@pytest.mark.parametrize(
    "field",
    [
        "deployment",
        "environment",
        "authority_id",
        "window_id",
        "global_policy_sha256",
        "bytes",
        "raw_float",
    ],
)
def test_policy_content_and_protected_purpose_must_correspond(field):
    original, profile, purpose = policy_content()
    if field in {"deployment", "environment"}:
        purpose["identity"][field + "_id"] = "other"
    elif field == "bytes":
        original.raw_global_budget_policy += b" "
    elif field == "raw_float":
        original.raw_global_budget_policy = original.raw_global_budget_policy.replace(
            b'"revision":1', b'"revision":1.0', 1
        )
    else:
        purpose[field] = "c" * 64 if field == "global_policy_sha256" else "other"
    with pytest.raises(ValueError):
        policy._join_policy(original, profile, purpose)


@pytest.mark.parametrize(
    "candidate", [None, True, {}, object(), observation(), authority("memory_db")]
)
def test_detached_inputs_cannot_enter_original_reader_or_policy(candidate):
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        inventory._capture_nonapplication(candidate, authority("memory_db"))
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        asyncio.run(policy._prepare(candidate, authority("memory_db")))


def test_actual_owner_type_without_database_originals_still_refuses():
    owner = object.__new__(owner_module._DomainEnrollmentOwner)
    owner._local = lambda: None
    owner._lineage = SimpleNamespace(originals=object())
    with pytest.raises(EnrollmentError, match="domain_enrollment_owner_unavailable"):
        inventory._capture_nonapplication(owner, authority("memory_db"))


def test_owner_retains_exact_input_objects_without_treating_them_as_authority(tmp_path):
    values = tuple(object() for _ in range(4))
    lineage = SimpleNamespace(end=monotonic() + 50, journal=SimpleNamespace(end=monotonic() + 50))
    owner = owner_module._DomainEnrollmentOwner(
        lineage,
        object(),
        tmp_path,
        Event(),
        datetime.now(UTC) + timedelta(seconds=50),
        original_inputs=values[0],
        selection=values[1],
        review_inputs=values[2],
        verifier=values[3],
    )
    assert all(a is b for a, b in zip(owner._policy_inputs, values, strict=True))
    assert owner._inventory_policy is None
    with pytest.raises(ValueError):
        policy._inputs(owner)


def test_factory_passes_original_inputs_to_private_owner(monkeypatch, tmp_path):
    values = tuple(object() for _ in range(4))

    @asynccontextmanager
    async def borrowed(**kwargs):
        assert all(
            kwargs[key] is item
            for key, item in zip(
                ("original_inputs", "selection", "review_inputs", "verifier"), values, strict=True
            )
        )
        yield object()

    class BeforeOwnerOpen(Exception):
        pass

    def stopped(*args, **kwargs):
        assert tuple(kwargs.values()) == values
        raise BeforeOwnerOpen

    monkeypatch.setattr(owner_module, "_borrow_domain_originals", borrowed)
    monkeypatch.setattr(owner_module, "_DomainEnrollmentOwner", stopped)

    async def run():
        async with owner_module.original_domain_enrollment(
            domain="memory_db",
            environment_root=None,
            private_directory=tmp_path,
            runtime=None,
            witness=None,
            original_inputs=values[0],
            selection=values[1],
            review_inputs=values[2],
            verifier=values[3],
            cancel_event=Event(),
            expires_at=datetime.now(UTC) + timedelta(seconds=20),
        ):
            pytest.fail("Call-wiring test must stop before original owner creation")

    with pytest.raises(BeforeOwnerOpen):
        asyncio.run(run())


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_failed_original_verifier_prevents_first_sql_transaction(monkeypatch, domain):
    from ai_support.deployment_control import domain_enrollment_authority

    owner = object.__new__(owner_module._DomainEnrollmentOwner)
    owner._lineage = SimpleNamespace(
        originals=SimpleNamespace(profile=SimpleNamespace(domain=domain))
    )
    owner._inventory_policy = owner._inventory_connection = None
    events = []

    async def refresh():
        events.append("refresh")

    async def invoke(operation):
        return await operation()

    async def refuse(actual, selected):
        assert actual is owner and selected is marker
        events.append("original-verifier")
        raise ValueError("explicit-fixture-verifier-refusal")

    marker = object()
    owner._refresh, owner._invoke = refresh, invoke
    owner._historical_transaction = lambda: pytest.fail("SQL locks preceded original verification")
    monkeypatch.setattr(domain_enrollment_authority, "_load", lambda actual: marker)
    monkeypatch.setattr(policy, "_prepare", refuse)
    with pytest.raises(ValueError, match="explicit-fixture-verifier-refusal"):
        asyncio.run(owner.observe_inventory())
    assert events == ["refresh", "original-verifier"]
    assert owner._inventory_policy is owner._inventory_connection is None


def test_public_owner_accepts_no_inventory_or_verification_override():
    signature = inspect.signature(owner_module.original_domain_enrollment)
    assert not {
        "connection",
        "role",
        "catalog",
        "inventory",
        "rows",
        "verified",
        "policy_binding",
    } & set(signature.parameters)
    assert list(inspect.signature(inventory._capture_nonapplication).parameters) == [
        "owner",
        "authority",
    ]


@pytest.mark.parametrize("field", ["window_start", "window_end", "window_id", "authority_id"])
def test_private_binding_rejects_changed_protected_purpose_before_revalidation(monkeypatch, field):
    """Candidate-rejection test only: no successful original owner is manufactured."""
    owner = SimpleNamespace()
    original = authority("knowledge_db")
    changed = original.record
    changed[field] = {
        "window_start": "2026-02-01T00:00:00.000000Z",
        "window_end": "2027-02-01T00:00:00.000000Z",
    }.get(field, "different")
    selected = _EnrollmentAuthority(
        owner, type(original)(canonical_json(changed)), b"", b"", (), ()
    )
    binding = policy._PreparedPolicy(owner, selected, original.canonical_bytes, b"original", ())
    owner._inventory_policy = binding
    monkeypatch.setattr(policy, "_original_owner", lambda candidate: None)
    monkeypatch.setattr(
        _EnrollmentAuthority,
        "recheck",
        lambda candidate: pytest.fail("Changed purpose reached recheck"),
    )
    with pytest.raises(EnrollmentError, match="domain_enrollment_policy_original_unavailable"):
        binding.recheck(owner, selected)


@pytest.mark.parametrize("state", [TransactionStatus.INTRANS, TransactionStatus.INERROR])
def test_original_verification_cannot_start_inside_sql_transaction(monkeypatch, state):
    owner = SimpleNamespace(
        _inventory_connection=None,
        _inventory_policy=None,
        _opened_connection=SimpleNamespace(info=SimpleNamespace(transaction_status=state)),
    )
    selected = _EnrollmentAuthority(owner, authority("knowledge_db"), b"", b"", (), ())
    monkeypatch.setattr(policy, "_original_owner", lambda candidate: None)
    monkeypatch.setattr(
        policy, "_inputs", lambda candidate: pytest.fail("Original verifier reached locked SQL")
    )
    with pytest.raises(EnrollmentError, match="domain_enrollment_policy_original_unavailable"):
        asyncio.run(policy._prepare(owner, selected))


def test_real_policy_preparation_calls_joined_verifier_and_retains_tool_on_refusal(
    monkeypatch, tmp_path
):
    """Explicit stopped-verifier mechanics; no verification success is supplied."""
    directory = tmp_path / "originals"
    directory.mkdir(mode=0o700)
    tool = directory / "cosign"
    tool.write_bytes(b"fixture bytes, never executed")
    tool.chmod(0o500)
    original = SimpleNamespace(raw_manifest=b"unverified manifest")
    verifier = SimpleNamespace(cosign_sha256=digest(tool.read_bytes()))
    installation = SimpleNamespace(raw=b"unverified original")
    owner = SimpleNamespace(
        _directory=tmp_path / "domain-enrollment",
        _inventory_connection=None,
        _inventory_policy=None,
        _opened_connection=SimpleNamespace(
            info=SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        ),
        _lineage=SimpleNamespace(
            originals=SimpleNamespace(journal=SimpleNamespace(installation=installation))
        ),
        _stop=Event(),
        _end=monotonic() + 10,
        _identity=owner_module._DomainEnrollmentOwner._identity,
    )
    selected = _EnrollmentAuthority(owner, authority("knowledge_db"), b"", b"", (), ())
    monkeypatch.setattr(policy, "_original_owner", lambda candidate: None)
    monkeypatch.setattr(_EnrollmentAuthority, "recheck", lambda candidate: None)
    monkeypatch.setattr(policy, "_inputs", lambda candidate: (original, "selection", verifier, ()))

    class BeforeVerificationSuccess(Exception):
        pass

    async def stopped(actual, selection, cosign, cancel, deadline):
        assert actual is original and selection == "selection" and cosign == tool
        assert cancel is owner._stop and deadline == owner._end
        assert owner._opened_connection.info.transaction_status == TransactionStatus.IDLE
        raise BeforeVerificationSuccess

    monkeypatch.setattr(policy, "_joined_verification", stopped)
    with pytest.raises(BeforeVerificationSuccess):
        asyncio.run(policy._prepare(owner, selected))
    assert tool.read_bytes() == b"fixture bytes, never executed"
    assert owner._inventory_policy is None


@pytest.mark.parametrize("nonempty", inventory._NONAPPLICATION_NAMES)
def test_every_fixed_source_is_unsupported_when_nonempty(monkeypatch, nonempty):
    """Scanner-result mechanics only; no caller result can enter the owner API."""
    scanned = []

    def scan(connection, table, *, remaining_rows, remaining_bytes, check):
        scanned.append(table.name)
        present = table.name == nonempty
        return {"name": table.name, "rows": [{}] if present else []}, 7 if present else 0, []

    monkeypatch.setattr(inventory.historical, "_scan", scan)
    with pytest.raises(EnrollmentError, match="domain_enrollment_unsupported_originals"):
        inventory._read_nonapplication(object(), lambda: None)
    assert tuple(scanned) == inventory._NONAPPLICATION_NAMES
