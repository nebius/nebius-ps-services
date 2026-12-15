"""Workspace capacity preparation with synthetic controller originals."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.resource_reservations.inputs import (
    allocation_id,
    physical_pool_id,
    request_bytes,
    reservation_id,
)
from ai_support.resource_reservations.workspace import WorkspaceIntent, workspace_request
from ai_support.task_context.inputs import sha


def setup_workspace(tenant="tenant", project="project", platform="platform"):
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_bytes()
    )["fixtures"]
    profile = next(r["value"] for r in rows if r["name"] == "DeploymentProfile-valid")
    spec = profile["spec"]
    spec["namespace_bindings"] = {k: "fixture-" + k for k in spec["namespace_bindings"]}
    sandbox = {
        "profile_id": "isolated",
        "revision": 4,
        "digest": "1" * 64,
        "runtime_class": "unqualified-fixture",
        "runtime_handler_digest": "2" * 64,
        "kernel_profile_digest": "3" * 64,
        "cri_profile_digest": "4" * 64,
        "eligible_node_profile_digest": "5" * 64,
        "network_profile_digest": "6" * 64,
        "storage_profile_digest": "7" * 64,
        "host_privileged": False,
        "host_namespaces": False,
        "host_mounts_or_sockets": False,
        "credential_injection": False,
        "non_root": True,
        "drop_all_capabilities": True,
        "allow_privilege_escalation": False,
        "termination_observer_profile": "observer",
        "qualification_evidence_ids": ["fixture-sandbox"],
    }
    storage = {
        "profile_id": "storage",
        "revision": 2,
        "digest": "7" * 64,
        "csi_driver": "fixture.invalid",
        "driver_version": "fixture",
        "storage_class_digest": "8" * 64,
        "filesystem": "ext4",
        "format_options_digest": "9" * 64,
        "max_device_bytes": 2**31,
        "max_usable_bytes": 2**30 + 4096,
        "reserved_bytes": 4096,
        "max_inodes": 16100,
        "reserved_inodes": 100,
        "allow_expansion": False,
        "single_writer_enforcement": "controller-admission-and-fencing",
        "database_storage_excluded_from_task_hosts": True,
        "reclaim_policy": "retain_quarantined",
        "qualification_evidence_ids": ["fixture-storage"],
    }
    spec["profile_registry"].update(sandbox_execution=[sandbox], workspace_storage=[storage])
    binding = {
        "tenant_id": tenant,
        "application_project_id": project,
        "case_id": None,
        "generation": None,
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 3,
        "recovery_generation": "recovery",
        "principal_id": "fixture-principal",
        "audience_id": "audience",
        "project_authorization_revision": 4,
        "run_id": "run",
    }
    profile_raw, binding_raw = canonical_json(profile), canonical_json(binding)
    intent = WorkspaceIntent(
        operation_id="workspace-op",
        binding_sha256=sha(binding_raw),
        profile_sha256=sha(profile_raw),
        task_group_id="group",
        lease_epoch=2,
        runtime_binding_id="runtime",
        resource_generation=7,
        resource_profile_id="workspace-test",
        sandbox_digest=sandbox["digest"],
        platform_uid=platform,
        node_uid="node",
        scratch_uid="scratch",
        persistent_uid="persistent",
        output_uid="output",
        attachment_generation=5,
        scratch_inodes=4000,
    )
    return dict(profile=profile_raw, binding=binding_raw, intent=intent)


@pytest.fixture
def candidate():
    return setup_workspace()


@pytest.mark.parametrize(
    "target", ["persistent_inodes", "scratch_inodes", "scratch_bytes", "persistent_bytes"]
)
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_each_bound_volume_needs_recovery_headroom(candidate, target, delta):
    profile = json.loads(candidate["profile"])
    spec = profile["spec"]
    resource = next(
        row
        for row in spec["resource_management"]["workload_profiles"]
        if row["profile_id"] == "workspace-test"
    )
    storage = spec["profile_registry"]["workspace_storage"][0]
    storage["max_inodes"] = 22000
    if target.endswith("inodes"):
        scratch = 2048 + delta if target == "scratch_inodes" else 20000 - (2048 + delta)
        candidate["intent"] = replace(candidate["intent"], scratch_inodes=scratch)
    else:
        key = "ephemeral_bytes" if target == "scratch_bytes" else "persistent_bytes"
        for side in ("limits", "requests"):
            resource[side][key] = 2**28 + delta
    candidate["profile"] = canonical_json(profile)
    candidate["intent"] = replace(candidate["intent"], profile_sha256=sha(candidate["profile"]))
    if delta > 0:
        assert workspace_request(**candidate)
    else:
        with pytest.raises(ValueError):
            workspace_request(**candidate)


def test_full_limits_are_conserved_and_bound_to_each_physical_owner(candidate):
    raw = workspace_request(**candidate)
    request = json.loads(raw)
    assert request_bytes(request) == raw == workspace_request(**candidate)
    assert request["operation_id"] == "workspace-op"
    expected = {
        ("node", "node", "workspaces"): 1,
        ("node", "node", "cpu_millicores"): 2000,
        ("node", "node", "memory_bytes"): 2**31,
        ("node", "node", "processes"): 256,
        ("volume", "scratch", "scratch_bytes"): 2**32,
        ("volume", "scratch", "storage_inodes"): 4000,
        ("volume", "persistent", "persistent_bytes"): 2**30,
        ("volume", "persistent", "storage_inodes"): 16000,
        ("provider", "output", "output_bytes"): 2**20,
    }
    policy = json.loads(candidate["profile"])["spec"]["resource_management"]
    for item in request["reservations"]:
        row = item["record"]
        key = (row["resource_scope"], row["scope_binding_id"], row["resource_class"])
        assert row["reserved"] == expected.pop(key)
        pool = physical_pool_id(key[0], "platform", *key[1:])
        assert item["pool_id"] == pool
        assert row["reservation_id"] == reservation_id(pool, "tenant", "project", "workspace-op")
        assert row["parent_reservation_id"] == allocation_id(pool, "tenant", "project")
        assert row["policy_digest"] == sha(canonical_json(policy))
        assert row["binding"] == json.loads(candidate["binding"])
        assert row["lease_epoch"] == 2 and row["resource_generation"] == 7
        assert row["runtime_binding_id"] == "runtime" and row["task_group_id"] == "group"
        assert row["profile_id"] == "workspace-test"
        assert row["state"] == "reserved" and not row["consumed"] and not row["uncertain"]
    assert not expected


@pytest.mark.parametrize(
    "field,other",
    [
        ("attachment_generation", 6),
        ("resource_generation", 8),
        ("lease_epoch", 3),
        ("runtime_binding_id", "runtime-replacement"),
        ("scratch_inodes", 4001),
    ],
)
def test_generation_or_distribution_change_rebinds_intent_without_new_pool(candidate, field, other):
    old = json.loads(workspace_request(**candidate))
    candidate["intent"] = replace(candidate["intent"], **{field: other})
    new = json.loads(workspace_request(**candidate))
    for a, b in zip(old["reservations"], new["reservations"], strict=True):
        assert a["pool_id"] == b["pool_id"]
        assert a["record"]["reservation_id"] == b["record"]["reservation_id"]
        assert a["record"]["creation_intent_id"] != b["record"]["creation_intent_id"]


@pytest.mark.parametrize(
    "field,bad",
    [
        ("profile_sha256", "a" * 64),
        ("binding_sha256", "b" * 64),
        ("resource_profile_id", "absent"),
        ("sandbox_digest", "0" * 64),
        ("lease_epoch", True),
        ("attachment_generation", 0),
        ("resource_generation", 1.0),
        ("runtime_binding_id", None),
        ("node_uid", ""),
        ("platform_uid", ""),
        ("scratch_inodes", 0),
        ("scratch_inodes", 3999),
        ("scratch_inodes", 20000),
        ("scratch_inodes", True),
        ("scratch_uid", "persistent"),
        ("output_uid", "scratch"),
        ("output_uid", "persistent"),
        ("task_group_id", ""),
        ("operation_id", ""),
    ],
)
def test_identity_and_incomplete_allocations_are_refused(candidate, field, bad):
    candidate["intent"] = replace(candidate["intent"], **{field: bad})
    with pytest.raises(ValueError):
        workspace_request(**candidate)


@pytest.mark.parametrize(
    "owner,patch",
    [
        ("storage", {"max_device_bytes": 2**30}),
        ("storage", {"max_usable_bytes": 2**30 + 4095}),
        ("storage", {"max_inodes": 16099}),
        ("storage", {"allow_expansion": True}),
        ("storage", {"database_storage_excluded_from_task_hosts": False}),
        ("storage", {"digest": "0" * 64}),
        ("storage", {"qualification_evidence_ids": []}),
        ("sandbox", {"credential_injection": True}),
        ("sandbox", {"allow_privilege_escalation": True}),
        ("sandbox", {"host_mounts_or_sockets": True}),
        ("sandbox", {"qualification_evidence_ids": []}),
        ("sandbox", {"qualification_evidence_ids": ["repeat", "repeat"]}),
        ("resource", {"workload_class": "runtime"}),
        ("resource", {"pid_reserve": 256}),
        ("limits", {"workspace_pods": 2}),
        ("limits", {"runtime_pods": 1}),
        ("requests", {"workspace_pods": 0}),
    ],
)
def test_profile_pins_do_not_excuse_insufficient_or_unqualified_capacity(candidate, owner, patch):
    profile = json.loads(candidate["profile"])
    spec = profile["spec"]
    registry = spec["profile_registry"]
    resource = next(
        row
        for row in spec["resource_management"]["workload_profiles"]
        if row["profile_id"] == "workspace-test"
    )
    {
        "storage": registry["workspace_storage"][0],
        "sandbox": registry["sandbox_execution"][0],
        "resource": resource,
        "limits": resource["limits"],
        "requests": resource["requests"],
    }[owner].update(patch)
    candidate["profile"] = canonical_json(profile)
    candidate["intent"] = replace(candidate["intent"], profile_sha256=sha(candidate["profile"]))
    with pytest.raises(ValueError):
        workspace_request(**candidate)


@pytest.mark.parametrize("family", ["workspace_storage", "sandbox_execution"])
@pytest.mark.parametrize("change", ["duplicate_id", "duplicate_digest", "absent"])
def test_selected_profiles_must_be_unambiguous(candidate, family, change):
    profile = json.loads(candidate["profile"])
    entries = profile["spec"]["profile_registry"][family]
    if change == "absent":
        entries.clear()
    else:
        entries.append(
            entries[0]
            | ({"digest": "a" * 64} if change == "duplicate_id" else {"profile_id": "other"})
        )
    candidate["profile"] = canonical_json(profile)
    candidate["intent"] = replace(candidate["intent"], profile_sha256=sha(candidate["profile"]))
    with pytest.raises(ValueError):
        workspace_request(**candidate)
