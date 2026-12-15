"""Closed authority grammar and refusal before any detached-owner effects."""

import asyncio
from copy import deepcopy

import pytest
from tests.unit.test_allocation_current_custody import authority
from tests.unit.test_allocation_enrollment import protected_mechanics as protected_mechanics

from ai_support.deployment_control import allocation_current_custody_records as r
from ai_support.deployment_control.allocation_current_custody import (
    _assert_current,
    _original_entry,
    _Participant,
    _read_retained,
)
from ai_support.deployment_control.allocation_current_custody_authority import (
    _candidate,
    _JointOriginal,
    _load,
)
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.domain_budgets.enrollment_records import EnrollmentError


@pytest.mark.parametrize("field", tuple(r.authority(authority())))
def test_every_top_level_authority_field_is_required(field):
    value = r.authority(authority())
    del value[field]
    with pytest.raises(EnrollmentError):
        r.authority(r.encode(value))


@pytest.mark.parametrize("field", r.DOMAIN_FIELDS)
@pytest.mark.parametrize("domain", r.DOMAINS)
def test_exact_nine_domain_fields(field, domain):
    value = r.authority(authority())
    assert len(value["domains"][domain]) == 9
    del value["domains"][domain][field]
    with pytest.raises(EnrollmentError):
        r.authority(r.encode(value))


@pytest.mark.parametrize(
    "change",
    [
        "extra",
        "duplicate",
        "noncanonical",
        "wrong-purpose",
        "bool-bytes",
        "bad-uuid",
        "bad-hash",
        "oversize",
        "wrong-domain",
    ],
)
def test_authority_negative_controls(change):
    raw = authority()
    value = r.authority(raw)
    if change == "extra":
        value["domains"]["application_db"]["database_payload_sha256"] = "a" * 64
    elif change == "duplicate":
        raw = raw[:-1] + b',"purpose":"allocation-current-custody-v1"}'
    elif change == "noncanonical":
        raw += b"\n"
    elif change == "wrong-purpose":
        value["purpose"] = "configuration-verification-allocation-v1"
    elif change == "bool-bytes":
        value["assembly"]["genesis_object_reference"]["bytes"] = True
    elif change == "bad-uuid":
        value["domains"]["application_db"]["installation_operation_id"] = "anything"
    elif change == "bad-hash":
        value["publisher_authority_sha256"] = "A" * 64
    elif change == "oversize":
        raw += b" " * 32768
    elif change == "wrong-domain":
        value["domains"]["unknown_db"] = deepcopy(value["domains"]["application_db"])
    if change not in ("duplicate", "noncanonical", "oversize"):
        raw = r.encode(value)
    with pytest.raises(EnrollmentError):
        r.authority(raw)


@pytest.mark.parametrize("owner", [None, object(), object.__new__(_ConfigurationDatabase)])
def test_constructor_and_detached_owner_never_admit(owner):
    with pytest.raises(ValueError):
        _candidate(owner, {}, reservation_operation_id="reserve")
    with pytest.raises(ValueError):
        _load(owner, {})
    with pytest.raises(ValueError):
        asyncio.run(_read_retained(owner, {}))
    with pytest.raises(ValueError):
        asyncio.run(_original_entry(owner, {}, action="reserve"))


def test_unregistered_participant_has_no_transaction_authority():
    with pytest.raises(EnrollmentError):
        _assert_current(_Participant())


def test_detached_joint_constructor_has_no_original_admission():
    original = _JointOriginal(None, {}, authority(), (), (), None, None)
    with pytest.raises(EnrollmentError, match="allocation_current_original_unavailable"):
        original.recheck()


def test_existing_assembly_object_key_bound_is_preserved():
    value = r.authority(authority())
    value["assembly"]["genesis_object_reference"]["key"] = "a" * 1024
    assert r.authority(r.encode(value))["assembly"] == value["assembly"]
    value["assembly"]["genesis_object_reference"]["key"] += "a"
    with pytest.raises(EnrollmentError):
        r.authority(r.encode(value))


@pytest.fixture
def distinct_originals(protected_mechanics, monkeypatch):
    """Synthetic original admission only; real files, parsers and assembly joins."""
    from tests.unit.test_budget_allocation_authority import purpose
    from tests.unit.test_budget_allocation_publisher_authority import prepare_owner

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.deployment_control import allocation_current_custody_authority as joint
    from ai_support.deployment_control import budget_allocation_authority as observation
    from ai_support.deployment_control import (
        budget_allocation_publisher_authority as publisher_owner,
    )
    from ai_support.deployment_control import budget_allocation_records as publisher

    domains, external = protected_mechanics
    app = domains[r.DOMAINS[0]]
    owner = prepare_owner(app._lineage)
    owner._lineage.originals.journal.pin = canonical_json({"fixture": "pin"})
    monkeypatch.setattr(joint, "validate_payload", lambda value: value)
    monkeypatch.setattr(observation, "validate_payload", lambda value: value)
    monkeypatch.setattr(publisher_owner, "validate_payload", lambda value: value)
    root = app._lineage.originals.root
    selected = strict_json((root / "budget-allocation-authority.json").read_bytes())
    value = (
        selected
        | publisher.PURPOSE_LITERALS
        | dict(
            operation_id="publish-original",
            authority_id="publisher-original",
            review_sources=[
                purpose()["review_sources"][0] | {"source_environment_id": "publisher-review"}
            ],
        )
    )
    path = root / publisher.PURPOSE_FILE
    path.write_bytes(canonical_json(value))
    path.chmod(0o600)
    return owner, domains, value, external


def test_distinct_purposes_join_without_rewriting_observation(distinct_originals):
    from ai_support.deployment_control import allocation_current_custody_authority as joint
    from ai_support.deployment_control.configuration_inputs import digest

    owner, domains, publisher, external = distinct_originals
    root = owner._lineage.originals.root
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    from tests.unit.test_budget_allocation_publisher_authority import admit, run

    def candidate():
        admit(owner)
        return joint._candidate(owner, domains, reservation_operation_id="reserve-original")

    raw = run(candidate)
    value = r.authority(raw)
    assert value["authority_id"] == publisher["authority_id"]
    assert value["publisher_authority_sha256"] == digest(
        before["budget-allocation-publisher-authority.json"]
    )
    assert value["assembly"]["authority_sha256"] == digest(
        before["budget-allocation-assembly-authority.json"]
    )
    assert value["assembly"]["intent_sha256"] == digest(r.encode(external["intent"]))
    assert before == {p.name: p.read_bytes() for p in root.iterdir()}


@pytest.mark.parametrize(
    "field",
    [
        "installation_operation_id",
        "original_authority_sha256",
        "database_origin_sha256",
        "schema_origin_sha256",
        "binding_sha256",
        "deployment_id",
        "environment_id",
        "recovery_generation",
        "global_policy_sha256",
        "window_id",
        "window_start",
        "window_end",
    ],
)
def test_distinct_originals_refuse_each_foreign_shared_scalar(distinct_originals, field):
    from tests.unit.test_budget_allocation_publisher_authority import admit, run

    from ai_support.contracts import canonical_json
    from ai_support.deployment_control import allocation_current_custody_authority as joint
    from ai_support.deployment_control import budget_allocation_records as publisher

    owner, domains, value, _ = distinct_originals
    if field in value["identity"]:
        value["identity"][field] = "foreign"
    elif field.endswith("_sha256"):
        value[field] = "0" * 64
    elif field == "installation_operation_id":
        value[field] = "00000000-0000-0000-0000-000000000099"
    elif field == "window_start":
        value[field] = "2026-01-02T00:00:00.000000Z"
    elif field == "window_end":
        value[field] = "2027-01-02T00:00:00.000000Z"
    else:
        value[field] = "foreign"
    raw = canonical_json(value)
    publisher.purpose(raw)  # Valid grammar; all downstream digests use changed bytes.
    (owner._lineage.originals.root / publisher.PURPOSE_FILE).write_bytes(raw)

    def candidate():
        admit(owner)
        return joint._candidate(owner, domains, reservation_operation_id="reserve-original")

    with pytest.raises(ValueError):
        run(candidate)


@pytest.mark.parametrize("reuse", ["publisher", "observation", "installation", *r.DOMAINS])
def test_reservation_excludes_both_original_operations_and_enrollment(distinct_originals, reuse):
    from tests.unit.test_budget_allocation_publisher_authority import admit, run

    from ai_support.deployment_control import allocation_current_custody_authority as joint

    owner, domains, publisher, external = distinct_originals
    operation = (
        publisher["operation_id"]
        if reuse == "publisher"
        else external["intent"]["assembly_id"]
        if reuse == "observation"
        else publisher["installation_operation_id"]
        if reuse == "installation"
        else external["intent"]["domains"][reuse]["command"]["operation_id"]
    )

    def candidate():
        admit(owner)
        return joint._candidate(owner, domains, reservation_operation_id=operation)

    with pytest.raises(ValueError):
        run(candidate)


def test_retained_joint_worker_checks_originals_without_loop_loader(
    distinct_originals, monkeypatch
):
    from threading import current_thread

    from tests.unit.test_budget_allocation_publisher_authority import admit

    from ai_support.deployment_control import allocation_current_custody_authority as joint
    from ai_support.deployment_control import configuration_database as database

    owner, domains, _, _ = distinct_originals

    async def check():
        admit(owner)
        raw = joint._candidate(owner, domains, reservation_operation_id="reserve-original")
        path = owner._lineage.originals.root / joint.FILE
        path.write_bytes(raw)
        path.chmod(0o600)  # Synthetic custodian fixture, not product output.
        original = joint._load(owner, domains)
        original.recheck()
        proof = database._ASA_OWNERS[owner]

        def forbidden(*args):
            pytest.fail("loop-only loader entered retained worker")

        monkeypatch.setattr(joint, "load_publisher", forbidden)
        monkeypatch.setattr(joint, "_Assembly", forbidden)

        async def invoke():
            def worker():
                database._require_asa_worker(owner, proof, task, current_thread())
                original._local()
                with pytest.raises(ValueError):
                    original.recheck()

            await asyncio.to_thread(worker)

        owner._busy = True
        task = asyncio.create_task(invoke())
        owner._workers.add(task)
        try:
            await task
        finally:
            owner._workers.remove(task)
            owner._busy = False
        original.recheck()
        path.write_bytes(raw + b" ")
        with pytest.raises(ValueError):
            original._local()

    asyncio.run(check())


@pytest.mark.parametrize(
    "file",
    [
        "budget-allocation-authority.json",
        "budget-allocation-publisher-authority.json",
        "budget-allocation-assembly-authority.json",
    ],
)
def test_retained_joint_refuses_each_changed_original(distinct_originals, file):
    from tests.unit.test_budget_allocation_publisher_authority import admit, run

    from ai_support.deployment_control import allocation_current_custody_authority as joint

    owner, domains, _, _ = distinct_originals

    def check():
        admit(owner)
        raw = joint._candidate(owner, domains, reservation_operation_id="reserve-original")
        root = owner._lineage.originals.root
        path = root / joint.FILE
        path.write_bytes(raw)
        path.chmod(0o600)
        original = joint._load(owner, domains)
        changed = root / file
        changed.write_bytes(changed.read_bytes() + b" ")
        with pytest.raises(ValueError):
            original._local()

    run(check)


@pytest.mark.parametrize("fault", ["payload", "locator", "pin", "installation"])
def test_configuration_owner_must_match_actual_application_original(distinct_originals, fault):
    import copy

    from tests.unit.test_budget_allocation_publisher_authority import admit, run

    from ai_support.contracts import canonical_json, strict_json
    from ai_support.deployment_control import allocation_current_custody_authority as joint

    owner, domains, _, _ = distinct_originals
    owner._lineage = copy.copy(owner._lineage)
    owner._lineage.originals = copy.copy(owner._lineage.originals)
    owner._lineage.originals.journal = copy.copy(owner._lineage.originals.journal)
    if fault == "payload":
        value = strict_json(owner._lineage.payload_raw)
        value["pin_record"]["pin"] = {"fixture": "foreign"}
        owner._lineage.payload_raw = canonical_json(value)
    elif fault == "locator":
        owner._lineage.locator_raw = canonical_json({"fixture": "foreign"})
    elif fault == "pin":
        owner._lineage.originals.journal.pin = canonical_json({"fixture": "foreign"})
    else:
        original = copy.copy(owner._lineage.originals.journal.installation)
        original.raw += b" "
        owner._lineage.originals.journal.installation = original

    def candidate():
        admit(owner)
        return joint._candidate(owner, domains, reservation_operation_id="reserve-original")

    with pytest.raises(ValueError):
        run(candidate)


def test_candidate_does_not_open_unavailable_current_policy_facade(distinct_originals):
    from tests.unit.test_budget_allocation_publisher_authority import admit

    owner, domains, _, _ = distinct_originals

    async def check():
        from ai_support.deployment_control import allocation_current_custody_authority as joint

        admit(owner)
        raw = joint._candidate(owner, domains, reservation_operation_id="reserve-original")
        path = owner._lineage.originals.root / joint.FILE
        path.write_bytes(raw)
        path.chmod(0o600)  # Explicit synthetic custodian setup.
        with pytest.raises(ValueError, match="allocation_current_successor_unavailable"):
            await _original_entry(owner, domains, action="reserve")

    asyncio.run(check())
