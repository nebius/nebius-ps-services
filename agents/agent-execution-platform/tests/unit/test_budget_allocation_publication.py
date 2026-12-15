"""Synthetic state mechanics, never authentic custody, funding, or current rights."""

import asyncio
import copy
import os
from dataclasses import replace
from threading import current_thread

import pytest
from tests.unit.test_budget_allocation_records import STAMP, H, values
from tests.unit.test_configuration_database import session as session

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_current as current
from ai_support.deployment_control import budget_allocation_publication as p
from ai_support.deployment_control import budget_allocation_records as r
from ai_support.deployment_control import configuration_database as database_owner
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import digest


def registered():
    data = values()
    return p.plan_transition(
        None,
        canonical_json(data["command"]),
        canonical_json(data["registration"]),
        STAMP,
        raw_purpose=canonical_json(data["purpose"]),
    )


def publish(snapshot, tenant="tenant"):
    old = r.head(snapshot.head)
    value = values()["publication"] | dict(
        tenant_id=tenant,
        operation_id="publish-" + tenant,
        revision=old["publication_revision"] + 1,
        previous_publication_sha256=old["publication_sha256"],
    )
    command = values()["command"] | dict(
        action="publish",
        operation_id=value["operation_id"],
        expected_revision=old["revision"],
        expected_fence=old["fence"],
        subject=p._pub_subject(value),
    )
    raw = canonical_json(command)
    value["request_sha256"] = digest(raw)
    value["publication_id"] = r.publication_id("deployment", value["revision"], digest(raw))
    return p.plan_transition(snapshot, raw, canonical_json(value), STAMP)


def bind(snapshot, verification="verify", tenant="tenant"):
    old = r.head(snapshot.head)
    tenant_raw = next(
        raw for raw in snapshot.publications if r.publication(raw)["tenant_id"] == tenant
    )
    tenant_pub = r.publication(tenant_raw)
    value = values()["verification"] | dict(
        verification_id=verification,
        tenant_id=tenant,
        allocation_operation_id=r.bind_operation_id("deployment", verification),
        publication_revision=old["publication_revision"],
        publication_sha256=old["publication_sha256"],
        tenant_publication_sha256=digest(tenant_raw),
        policy_id=tenant_pub["policy_id"],
    )
    value["child"] = value["child"] | dict(
        owner_id=verification, envelope_id="child-" + verification
    )
    value["ancestry_sha256"] = r.ancestry(value)
    command = values()["command"] | dict(
        action="bind_verification",
        operation_id=value["allocation_operation_id"],
        expected_revision=old["revision"],
        expected_fence=old["fence"],
        subject=dict(verification_id=verification),
    )
    raw = canonical_json(command)
    value["request_sha256"] = digest(raw)
    return p.plan_transition(snapshot, raw, canonical_json(value), STAMP)


def revoke(snapshot, operation="revoke"):
    head = r.head(snapshot.head)
    command = values()["command"] | dict(
        action="revoke",
        operation_id=operation,
        expected_revision=head["revision"],
        expected_fence=head["fence"],
    )
    return p.plan_transition(snapshot, canonical_json(command), None, STAMP)


def test_registration_publish_bind_and_terminal_receipts_are_acyclic():
    initial = registered()
    first = publish(initial.snapshot)
    association = bind(first.snapshot)
    terminal = revoke(association.snapshot)
    for plan in (initial, first, association, terminal):
        assert p.validate_snapshot(plan.snapshot) is plan.snapshot
        assert plan.receipt == plan.snapshot.operations[-1][1]
    assert r.head(terminal.snapshot.head)["fence"] == 2
    assert len(terminal.snapshot.operations) == 4
    assert association.snapshot.head == first.snapshot.head


def test_exact_replay_after_revoke_and_expiry_preserves_bytes_without_new_capacity():
    before = bind(publish(registered().snapshot).snapshot).snapshot
    after = revoke(before).snapshot
    for command, receipt in after.operations:
        replay = p.plan_transition(after, command, None, "2039-01-01T00:00:00.000000Z")
        assert replay.replay and replay.receipt == receipt and replay.snapshot is after
        changed = r.command(command) | dict(expected_revision=256)
        if changed["action"] == "register":
            changed["authority_sha256"] = "b" * 64
            changed["expected_revision"] = 0
        with pytest.raises(ValueError):
            p.plan_transition(after, canonical_json(changed), None, STAMP)
    with pytest.raises(ValueError, match="revoked"):
        revoke(after, "second-revoke")
    with pytest.raises(ValueError, match="revoked"):
        publish(after, "new-tenant")


def test_new_tenant_append_preserves_old_association_and_rejects_changed_tenant():
    first = bind(publish(registered().snapshot).snapshot).snapshot
    added = publish(first, "tenant-two").snapshot
    assert added.verifications == first.verifications
    assert p.validate_snapshot(added) is added
    assert bind(added, "verify-two").snapshot.head == added.head
    with pytest.raises(ValueError):
        publish(added)
    changed = r.publication(added.publications[0]) | dict(
        allocated_vector=dict(tokens=0, tool_calls=0, model_calls=0, cost_microunits=0)
    )
    with pytest.raises(ValueError):
        p.validate_snapshot(
            replace(added, publications=(canonical_json(changed),) + added.publications[1:])
        )


@pytest.mark.parametrize(
    "field,bad",
    (
        ("revision", 2),
        ("previous_publication_sha256", H),
        ("authority_sha256", H),
        ("global_policy_sha256", H),
        ("window_id", "other"),
        ("recovery_generation", "other"),
        ("operation_id", "other"),
        ("tenant_id", "other"),
    ),
)
def test_snapshot_refuses_changed_publication_ancestry_and_original_joins(field, bad):
    snapshot = publish(registered().snapshot).snapshot
    value = r.publication(snapshot.publications[0]) | {field: bad}
    with pytest.raises(ValueError):
        p.validate_snapshot(replace(snapshot, publications=(canonical_json(value),)))


@pytest.mark.parametrize(
    "field,bad",
    (
        ("tenant_publication_sha256", "b" * 64),
        ("publication_sha256", "b" * 64),
        ("publication_revision", 2),
        ("import_sha256", "b" * 64),
        ("window_id", "changed"),
        ("allocation_fence", 2),
        ("recovery_generation", "changed"),
        ("policy_id", "changed"),
        ("environment_id", "changed"),
    ),
)
def test_association_rejoins_exact_tenant_publication_and_current_chain(field, bad):
    snapshot = bind(publish(registered().snapshot).snapshot).snapshot
    value = r.verification(snapshot.verifications[0]) | {field: bad}
    with pytest.raises(ValueError):
        p.validate_snapshot(replace(snapshot, verifications=(canonical_json(value),)))


@pytest.mark.parametrize(
    "fault",
    (
        "missing-receipt",
        "duplicate-receipt",
        "wrong-head",
        "wrong-subject",
        "missing-registration",
        "duplicate-association",
    ),
)
def test_no_pending_receipt_or_inconsistent_subject_is_admitted(fault):
    snapshot = bind(publish(registered().snapshot).snapshot).snapshot
    if fault == "missing-receipt":
        bad = replace(snapshot, operations=snapshot.operations[:-1])
    elif fault == "duplicate-receipt":
        bad = replace(snapshot, operations=snapshot.operations + snapshot.operations[-1:])
    elif fault == "missing-registration":
        bad = replace(snapshot, operations=snapshot.operations[1:])
    elif fault == "duplicate-association":
        bad = replace(snapshot, verifications=snapshot.verifications * 2)
    else:
        command, receipt = snapshot.operations[-1]
        value = r.receipt(receipt) | {
            "head_sha256" if fault == "wrong-head" else "subject_sha256": H
        }
        bad = replace(
            snapshot, operations=snapshot.operations[:-1] + ((command, canonical_json(value)),)
        )
    with pytest.raises(ValueError):
        p.validate_snapshot(bad)


def test_stale_cas_and_registration_replacement_refuse():
    snapshot = publish(registered().snapshot).snapshot
    command = values()["command"] | dict(action="revoke", operation_id="revoke", expected_fence=1)
    with pytest.raises(ValueError, match="cas"):
        p.plan_transition(snapshot, canonical_json(command), None, STAMP)
    command = values()["command"] | dict(operation_id="new-registration")
    with pytest.raises(ValueError):
        p.plan_transition(
            snapshot, canonical_json(command), canonical_json(values()["registration"]), STAMP
        )


def test_full_ordinary_capacity_reserved_terminal_and_exact_replay():
    base = publish(registered().snapshot).snapshot
    # Each synthetic association is individually prepared against the same
    # immutable head, then joined once as one complete protected-store image.
    plans = [bind(base, f"v-{index}") for index in range(1021)]
    full = replace(
        base,
        verifications=tuple(plan.snapshot.verifications[-1] for plan in plans),
        operations=base.operations + tuple(plan.snapshot.operations[-1] for plan in plans),
    )
    assert p.validate_snapshot(full) is full
    assert len(full.operations) == 1023
    assert p.capacity(1, 1021, 1023, terminal=False) == (59756544, 2047)
    with pytest.raises(ValueError, match="capacity"):
        bind(full, "one-too-many")
    terminal = revoke(full).snapshot
    assert p.capacity(1, 1021, 1024, terminal=True) == (59777024, 2048)
    command, receipt = full.operations[-1]
    replay = p.plan_transition(terminal, command, None, STAMP)
    assert replay.replay and replay.receipt == receipt
    with pytest.raises(ValueError, match="revoked"):
        revoke(terminal, "again")


@pytest.mark.parametrize(
    "pubs,bindings,ops,terminal",
    (
        (257, 0, 258, False),
        (1, 1022, 1024, False),
        (1, 1022, 1025, True),
        (0, 0, 0, False),
        (True, 0, 2, False),
        (-1, 0, 0, False),
    ),
)
def test_capacity_rejects_counts_above_bound_or_inconsistent(pubs, bindings, ops, terminal):
    with pytest.raises(ValueError):
        p.capacity(pubs, bindings, ops, terminal=terminal)


def test_consumer_entries_do_not_accept_any_data_as_domain_authority():
    for value in (None, object(), {}, registered().snapshot, copy.copy(registered().snapshot)):
        with pytest.raises(ValueError, match="domain_original_unavailable"):
            current.prepare_model_allocation(value, operation_id="operation", plan_sha256=H)
        with pytest.raises(ValueError, match="domain_original_unavailable"):
            current.bind_model_grant(value, verification_id="verify")


@pytest.mark.parametrize(
    "method",
    ("register_budget_allocation", "publish_budget_allocation", "revoke_budget_allocation"),
)
def test_facades_refuse_unregistered_forged_and_copied_owners_before_any_effect(method):
    async def run():
        for owner in (None, object(), object.__new__(_ConfigurationDatabase)):
            with pytest.raises(ValueError):
                await getattr(_ConfigurationDatabase, method)(
                    owner, canonical_json(values()["command"])
                )

    asyncio.run(run())


@pytest.mark.parametrize("action", ("register", "publish", "revoke"))
def test_inert_registered_context_seam_still_refuses_missing_assembly_without_sql(session, action):
    """Synthetic lifecycle admission seam only; no genuine custody is claimed."""
    owner, _lineage, _borrow, connection = session
    command = values()["command"]
    if action == "publish":
        command = r.command(publish(registered().snapshot).snapshot.operations[-1][0])
    elif action == "revoke":
        command = r.command(revoke(registered().snapshot).snapshot.operations[-1][0])

    async def run():
        database_owner._ASA_OWNERS[owner] = database_owner._AsaProvenance(
            owner._lineage, os.getpid(), current_thread(), asyncio.get_running_loop()
        )
        try:
            with pytest.raises(ValueError, match="budget_allocation_current_assembly_unavailable"):
                await getattr(owner, action + "_budget_allocation")(canonical_json(command))
            assert connection.events == []
        finally:
            assert await owner.close()
        assert owner not in database_owner._ASA_OWNERS

    asyncio.run(run())


def test_oversized_association_ceiling_cannot_adopt_a_tenant_publication():
    snapshot = bind(publish(registered().snapshot).snapshot).snapshot
    value = r.verification(snapshot.verifications[0])
    value["ceiling"]["model_calls"] = 101
    with pytest.raises(ValueError):
        p.validate_snapshot(replace(snapshot, verifications=(canonical_json(value),)))
