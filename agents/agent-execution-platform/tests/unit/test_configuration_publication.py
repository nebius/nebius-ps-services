"""C10 boundary tests; no SQL/Kubernetes/signature or positive runtime claim."""

import asyncio
import copy
import dataclasses
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.unit.test_deployment_coordination import harness as harness
from tests.unit.test_kubernetes_ownership import NOW as LEASE_NOW

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_inputs as inputs
from ai_support.deployment_control import configuration_publication as owner
from ai_support.deployment_control import coordination

NOW = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.mark.parametrize("kind", ["new_or_changed", "active_carryover"])
def test_runtime_closure_uses_retained_qualification_not_closed_declaration(monkeypatch, kind):
    entry = {
        "tenant_id": "t",
        "application_project_id": "p",
        "configuration_id": "m",
        "configuration_revision": 1,
        "candidate_digest": "a" * 64,
        "qualification_record_id": "q",
        "qualification_digest": "b" * 64,
    }
    assert "runtime_digest" not in entry
    original = copy.deepcopy(entry)
    imported = SimpleNamespace(
        record={
            "deployment_id": "d",
            "environment_id": "e",
            "selected": {"runtime_digest": "c" * 64},
        },
        runtime_lock_sha256="d" * 64,
    )
    selected = {"runtime_digest": "c" * 64, "runtime_lock_sha256": "d" * 64}
    reads = []

    def fresh(connection, **kwargs):
        reads.append("new_or_changed")
        assert kwargs["qualification_id"] == "q" and kwargs["revision"] == 1
        return SimpleNamespace(digest="b" * 64, record={"selected": selected})

    def active(connection, **kwargs):
        value = fresh(connection, **kwargs)
        reads[-1] = "active_carryover"
        return value

    monkeypatch.setitem(
        sys.modules,
        "ai_support.model_configurations.qualification_reader",
        SimpleNamespace(_read_model_qualification=fresh, _read_active_model_qualification=active),
    )
    rows = ({"declaration": entry, "mapping_kind": kind},)
    assert owner._publication_runtime(object(), object(), imported, rows) == "c" * 64
    assert reads == [kind] and entry == original
    for field in ("runtime_digest", "runtime_lock_sha256"):
        prior = selected[field]
        selected[field] = "e" * 64
        with pytest.raises(ValueError, match="closure_incompatible"):
            owner._publication_runtime(object(), object(), imported, rows)
        selected[field] = prior


@pytest.mark.parametrize(
    "prior,generation,expected", [(None, 1, None), ({"desired_generation": 1, "fence": 7}, 2, 1)]
)
def test_import_absence_or_exact_successor(prior, generation, expected):
    assert owner._next_import(prior, {"generation": generation}, expected) == (
        1 if prior is None else 8
    )


@pytest.mark.parametrize(
    "prior,generation,expected",
    [
        (None, 2, None),
        (None, 1, 0),
        (None, True, None),
        (None, 1.0, None),
        ({"desired_generation": 2, "fence": 7}, 3, 1),
        ({"desired_generation": 2, "fence": 7}, 3, True),
        ({"desired_generation": 2, "fence": 2**53 - 1}, 3, 2),
    ],
)
def test_import_rejects_stale_ambiguous_or_overflow(prior, generation, expected):
    with pytest.raises(ValueError):
        owner._next_import(prior, {"generation": generation}, expected)


def pending(kind="new_or_changed"):
    return {
        "schema_version": 1,
        "operation_id": "operation",
        "publication_id": "publication",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "configuration_digest": "a" * 64,
        "release_manifest_digest": "b" * 64,
        "desired_generation": 2,
        "verification_id": "verification",
        "deployment_lock_id": "lock",
        "recovery_generation": "recovery",
        "review_evidence_id": "review",
        "review_policy_digest": "c" * 64,
        "expected_active_digest": "d" * 64,
        "designation_revision": 1,
        "registration_id": "registration",
        "registration_revision": 1,
        "boot_id": "boot",
        "boot_epoch": 1,
        "runtime_digest": "e" * 64,
        "expires_at": inputs.utc(NOW + timedelta(seconds=30)),
        "mappings": [
            {
                "declaration": {
                    "tenant_id": "tenant",
                    "application_project_id": "project",
                    "configuration_id": "model",
                },
                "expected_active_revision": 1,
                "expected_active_publication_id": "prior",
                "qualification_valid_until": inputs.utc(NOW + timedelta(seconds=30))
                if kind == "new_or_changed"
                else None,
                "mapping_kind": kind,
            }
        ],
    }


def test_pending_new_cutoff_is_not_renewed():
    record = owner.PendingPublication(canonical_json(pending()))
    owner._pending_fresh(record, NOW)
    with pytest.raises(ValueError, match="expired"):
        owner._pending_fresh(record, NOW + timedelta(seconds=30))


def test_active_carryover_has_no_fresh_q_ttl_but_still_pending_expiry():
    record = owner.PendingPublication(canonical_json(pending("active_carryover")))
    owner._pending_fresh(record, NOW)
    with pytest.raises(ValueError, match="expired"):
        owner._pending_fresh(record, NOW + timedelta(seconds=31))


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(boot_epoch=True),
        lambda v: v.update(desired_generation=1.0),
        lambda v: v.update(authorized=True),
        lambda v: v["mappings"].append(copy.deepcopy(v["mappings"][0])),
        lambda v: v["mappings"][0].update(qualification_valid_until=inputs.utc(NOW)),
        lambda v: v["mappings"][0].update(
            mapping_kind="active_carryover",
            qualification_valid_until=None,
            expected_active_revision=None,
        ),
    ],
)
def test_pending_shape_never_creates_eligibility(change):
    value = pending()
    change(value)
    with pytest.raises((ValueError, TypeError)):
        owner.PendingPublication(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


@pytest.mark.parametrize(
    "actual",
    [
        (("tenant", "project", "other"),),
        (),
        (("tenant", "project", "model"), ("tenant", "other", "model")),
    ],
)
def test_complete_impact_set_cannot_drop_or_add_scope(actual):
    with pytest.raises(ValueError, match="impact_changed"):
        owner._same_affected_set((("tenant", "project", "model"),), actual)


def test_original_receipt_replay_is_not_current_head():
    raw = canonical_json({"operation_id": "original", "generation": 1})
    record = owner._same_operation(("a" * 64, raw, inputs.digest(raw)), "a" * 64)
    assert record.record["generation"] == 1
    with pytest.raises(ValueError, match="conflict"):
        owner._same_operation(("a" * 64, raw, inputs.digest(raw)), "b" * 64)


def test_caller_connection_import_is_not_a_supported_path():
    with pytest.raises(ValueError):
        asyncio.run(
            owner._import_revision(
                object(),
                operation_id="import",
                review_evidence_id="review",
                evidence_artifact_id="evidence",
                original=object(),
                model_profile_id="model",
                expected_prior_generation=None,
                coordination_owner=object(),
                cancel_event=object(),
            )
        )


def test_component_selection_retains_explicit_unchecked_profiles():
    model = {
        "profile_id": "m",
        "binding_id": "b",
        "protocol": "responses",
        "wire_contract_id": "w",
    }
    service = {"binding_id": "b", "kind": "model", "secret_refs": []}
    references = SimpleNamespace(
        assembly=SimpleNamespace(
            profile_bytes=canonical_json(
                {"spec": {"model_profiles": [model], "services": [service]}}
            )
        ),
        references=SimpleNamespace(
            model_references=(("m", "w"),), unchecked_integration_profile_ids=("smtp", "rest")
        ),
        model_artifacts=SimpleNamespace(
            runtime_lock_sha256="a" * 64, runner_artifact=("runner", "b" * 64)
        ),
    )
    registry = {
        "authentication_profiles": [
            {"profile_id": "auth", "auth_profile": "none", "allowed_destination_binding_ids": ["b"]}
        ],
        "model_wire_contracts": [{"wire_contract_id": "w"}],
    }
    observed = inputs.selected_model(references, canonical_json(registry), "m")
    assert observed["unchecked_integration_profile_ids"] == ["smtp", "rest"]
    assert observed["qualified_for_runtime"] is False
    assert observed["excluded_effects"] == [
        "tools",
        "integrations",
        "workload_identity",
        "ordinary_intake",
    ]
    for change in ({"protocol": "messages"},):
        references.assembly.profile_bytes = canonical_json(
            {"spec": {"model_profiles": [{**model, **change}], "services": [service]}}
        )
        with pytest.raises(ValueError):
            inputs.selected_model(references, canonical_json(registry), "m")


def test_explicit_authentication_association_does_not_infer_name_equality():
    auth = {
        "profile_id": "auth",
        "auth_profile": "none",
        "target": {"kind": "model_provider", "definition_id": "target-not-provider-name"},
        "allowed_destination_binding_ids": ["binding"],
    }
    registry = canonical_json({"authentication_profiles": [auth]})
    fixture = {
        "authentication_profile_id": "auth",
        "authentication_profile_sha256": inputs.digest(canonical_json(auth)),
        "authentication_target": auth["target"],
        "provider_profile_id": "provider-name",
    }
    result = inputs.selected_authentication(registry, {"target_binding_id": "binding"}, fixture)
    assert result["provider_profile_id"] != result["authentication_target"]["definition_id"]
    for changes in (
        {"authentication_profile_sha256": "f" * 64},
        {"authentication_target": {"kind": "model_provider", "definition_id": "other"}},
    ):
        with pytest.raises(ValueError):
            inputs.selected_authentication(
                registry, {"target_binding_id": "binding"}, {**fixture, **changes}
            )
    with pytest.raises(ValueError):
        inputs.selected_authentication(registry, {"target_binding_id": "foreign"}, fixture)


def test_status_locks_genuine_scopes_without_historical_human_authority(monkeypatch):
    record = owner.PendingPublication(canonical_json(pending("active_carryover")))
    calls = []

    class DB:
        def execute(self, query, args=()):
            calls.append((query, args))
            return SimpleNamespace(fetchone=lambda: ("exists",))

    monkeypatch.setattr(owner, "_read_pending_publication", lambda *a, **k: record)
    owner.lock_pending_publication_status_scopes(DB(), record)
    assert [args for query, args in calls if "FOR SHARE" in query] == [
        ("tenant",),
        ("tenant", "project"),
    ]
    assert all("session" not in query and "publisher_reference" not in query for query, _ in calls)
    changed = pending("active_carryover")
    changed["mappings"][0]["declaration"]["tenant_id"] = "foreign"
    calls.clear()
    with pytest.raises(ValueError):
        owner.lock_pending_publication_status_scopes(
            DB(), owner.PendingPublication(canonical_json(changed))
        )
    assert calls == []


def test_publication_lease_is_actual_read_and_expires_without_io_under_sql(harness):
    runtime, path, server, clock, _options = harness

    async def run():
        async with coordination.coordination(runtime, path) as coordinator:
            first = await coordinator.acquire()
            before = len(server.requests)
            pins = await coordinator.publication_lease()
            assert (
                pins.lease_uid == first.lease.uid and pins.holder_identity == first.holder_identity
            )
            assert len(server.requests) > before
            sampled = len(server.requests)
            pins.check(LEASE_NOW)
            assert len(server.requests) == sampled
            for change in (
                {"deployment_id": "foreign"},
                {"namespace_uid": "foreign"},
                {"lease_name": "foreign"},
                {"resource_version": "foreign"},
                {"intent_sha256": "f" * 64},
                {"monotonic_deadline": 1000000},
                {"expires_at": pins.expires_at + timedelta(seconds=1)},
            ):
                with pytest.raises(coordination.CoordinationError, match="lease_lost"):
                    dataclasses.replace(pins, **change).check(LEASE_NOW)
            clock["elapsed"] = pins.monotonic_deadline
            with pytest.raises(coordination.CoordinationError, match="lease_lost"):
                pins.check(LEASE_NOW)
            assert len(server.requests) == sampled

    asyncio.run(run())


def test_loader_rejects_extra_executable_or_secret_transport_fields():
    value = {
        "bytes": {key: "e30=" for key in inputs.LOADER_BYTES},
        "public": {key: "value" for key in inputs.LOADER_PUBLIC},
        "artifacts": {},
    }
    value["public"]["cosign_executable"] = "/untrusted"
    with pytest.raises(ValueError):
        inputs.PublicationLoaderInputs(canonical_json(value)).verification_arguments(
            cosign_executable=Path("/trusted")
        )
    value["public"].pop("cosign_executable")
    value["reader_credential"] = "never accepted"
    with pytest.raises(ValueError):
        inputs.PublicationLoaderInputs(canonical_json(value)).verification_arguments(
            cosign_executable=Path("/trusted")
        )


def test_loader_requires_and_preserves_exact_global_policy_bytes():
    import base64

    raw = b"private-global-policy-\xc3\xa9"
    value = {
        "bytes": {key: "e30=" for key in inputs.LOADER_BYTES},
        "public": {key: "value" for key in inputs.LOADER_PUBLIC},
        "artifacts": {},
    }
    value["bytes"]["raw_global_budget_policy"] = base64.b64encode(raw).decode("ascii")
    loader = inputs.PublicationLoaderInputs(canonical_json(value))
    assert (
        loader.verification_arguments(cosign_executable=Path("/trusted"))[
            "raw_global_budget_policy"
        ]
        == raw
    )
    del value["bytes"]["raw_global_budget_policy"]
    with pytest.raises(ValueError):
        inputs.PublicationLoaderInputs(canonical_json(value)).verification_arguments(
            cosign_executable=Path("/trusted")
        )
