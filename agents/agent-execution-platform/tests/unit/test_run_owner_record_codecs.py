"""Synthetic inert records test representation, never current authority or actual storage."""

import ast
import base64
import copy
import datetime
import hashlib
import io
import itertools
import json
import os
import socket
import subprocess
import time
import traceback
import uuid
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

import psycopg
import pytest

from ai_support import human_lease_records
from ai_support.contracts import ContractRegistry
from ai_support.runs import owner_records as owner

H = "a" * 64
MAX = 9007199254740991
NOW = "2026-01-02T03:00:00.000000Z"
DEADLINE = "2026-01-02T04:00:00.000000Z"
PERMISSIONS = {
    "create_project_run": ("project.agents.read", "project.models.use", "project.runs.create"),
    "cancel_project_run": ("project.runs.cancel",),
    "resume_project_run_authorization": (
        "project.agents.read",
        "project.models.use",
        "project.runs.create",
        "project.runs.read",
    ),
}

SETTINGS = {
    "name": "Synthetic agent",
    "instructions": "Summarize authorized documents.",
    "template_id": "managed-agent",
    "runtime_profile_id": "managed-sdk",
    "model_selection": None,
    "extension_installation_ids": [],
    "output_contract_id": "task-result",
    "resource_profile_id": "bounded",
    "budget_profile_id": "small",
    "profile": None,
    "description": None,
    "examples": [],
    "reference_selections": [],
    "safeguards": {
        "public_web": "off",
        "private_connection_ids": [],
        "workspace_files": "none",
        "code_execution": "off",
        "code_egress": "none",
        "code_destination_ids": [],
        "external_effects": "none",
        "optional_helpers": False,
        "max_helpers": 0,
        "max_parallel_helpers": 0,
        "max_depth": 0,
        "max_model_calls": 20,
        "max_cost_microunits": 1000000,
        "max_duration_seconds": 900,
        "memory": "off",
        "background_eligible": False,
    },
    "helpers": [],
    "tool_selections": [],
    "scorer_selection": None,
}

BUDGET = {
    "profile_id": "standard-test",
    "max_tokens": 64000,
    "max_tool_calls": 100,
    "max_cost_microunits": 1000000,
    "currency": "USD",
    "max_children": 6,
    "max_parallel_children": 3,
    "max_model_steps": 20,
    "max_duration_ms": 3600000,
}

PUBLIC_RUN = {
    "run_id": "run-example",
    "tenant_id": "tenant-a",
    "application_project_id": "project-a",
    "case_id": None,
    "case_generation": None,
    "objective": "Investigate distributed GPU training throughput",
    "objective_revision": 1,
    "graph_revision": 1,
    "state": "active",
    "cancellation_generation": 0,
    "budget_ledger_id": "ledger-a",
    "effective_bundle_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "projection_version": 1,
    "created_at": "2026-11-06T12:00:00Z",
    "updated_at": "2026-11-06T12:00:00Z",
    "result_artifact_id": None,
    "agent_definition_id": "agent-a",
    "agent_revision": 1,
    "execution_snapshot_id": "snapshot-a",
    "events_cursor": "opaque_run_cursor_0001",
    "cleanup_pending": False,
    "wait_reason": None,
    "authorization": {
        "state": "authorized",
        "reason": None,
        "revision": 0,
        "initiating_user_id": "synthetic-user",
        "lease_expires_at": "2026-11-16T20:00:00Z",
    },
    "steering": None,
    "control_revision": 0,
}

GRAPH = {
    "max_tasks_per_run": 10000,
    "max_groups_per_run": 100,
    "max_dependency_edges_per_run": 40000,
    "max_dependency_depth": 32,
    "max_graph_revisions_per_run": 100,
    "max_pending_runs_per_project": 1000,
    "max_pending_runs_global": 2000,
    "max_pending_runs_per_tenant": 1000,
}

POLICY = {
    "schema_version": 1,
    "policy_id": "resource-test-v1",
    "platform_profile_digest": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
    "workload_profiles": [
        {
            "profile_id": "runtime-test",
            "workload_class": "runtime",
            "requests": {
                "runtime_pods": 1,
                "workspace_pods": 0,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 1,
                "workspace_pods": 0,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
        {
            "profile_id": "workspace-test",
            "workload_class": "workspace",
            "requests": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
        {
            "profile_id": "control-test",
            "workload_class": "control",
            "requests": {
                "runtime_pods": 0,
                "workspace_pods": 0,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 0,
                "workspace_pods": 0,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
        {
            "profile_id": "hook-test",
            "workload_class": "hook",
            "requests": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
        {
            "profile_id": "build-test",
            "workload_class": "build",
            "requests": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 0,
                "workspace_pods": 1,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
        {
            "profile_id": "ingestion-test",
            "workload_class": "ingestion",
            "requests": {
                "runtime_pods": 0,
                "workspace_pods": 0,
                "cpu_millicores": 500,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "limits": {
                "runtime_pods": 0,
                "workspace_pods": 0,
                "cpu_millicores": 2000,
                "memory_bytes": 2147483648,
                "ephemeral_bytes": 4294967296,
                "persistent_bytes": 1073741824,
                "pids": 256,
                "output_bytes": 1048576,
                "storage_inodes": 20000,
            },
            "memory_watermarks": {
                "recovery_percent": 60,
                "warning_percent": 70,
                "shedding_percent": 80,
                "draining_percent": 90,
            },
            "response_reserve_bytes": 268435456,
            "max_allocation_bytes_per_second": 1048576,
            "max_uninterruptible_allocation_bytes": 1048576,
            "checkpoint_guard_bytes": 33554432,
            "storage_reserve_bytes": 134217728,
            "inode_reserve": 1024,
            "pid_reserve": 16,
            "max_queue_items": 100,
            "max_stream_bytes": 1048576,
            "cpu_throttled_shedding_basis_points": 2000,
            "control_latency_draining_ms": 500,
            "pressure_window_ms": 5000,
        },
    ],
    "local_sample_ms": 1000,
    "node_sample_ms": 5000,
    "local_stale_ms": 3000,
    "node_stale_ms": 15000,
    "decision_latency_ms": 1000,
    "stop_latency_ms": 15000,
    "visibility_loss_ms": 15000,
    "recovery_stable_ms": 60000,
    "max_clock_skew_ms": 1000,
    "node_warning_available_bytes": 8589934592,
    "node_shedding_available_bytes": 6442450944,
    "node_draining_available_bytes": 4294967296,
    "memory_request_equals_limit": True,
    "unknown_reservations_held": True,
}

PUBLIC_COMMAND = {
    "schema_version": 1,
    "command_id": "synthetic-example",
    "tenant_id": "synthetic-example",
    "case_id": "synthetic-example",
    "generation": 1,
    "sequence": 1,
    "kind": "create",
    "principal_id": "synthetic-example",
    "audience_id": "synthetic-example",
    "payload_ref": "synthetic-example",
    "payload_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "expected_objective_revision": 1,
    "received_at": "2026-10-17T00:00:00Z",
    "deadline": "2026-10-17T00:00:00Z",
    "workflow_binding_id": "synthetic-case-stream",
    "application_project_id": "project-example",
    "run_id": "run-example",
}

PUBLIC_RECEIPT = {
    "schema_version": 1,
    "command_id": "synthetic-example",
    "case_id": "synthetic-example",
    "generation": 1,
    "sequence": 1,
    "status": "received",
    "projection_version": 0,
    "workflow_binding_id": "synthetic-case-stream",
    "run_id": "run-example",
}

PUBLIC_LEASE = {
    "binding": {
        "tenant_id": "synthetic-example",
        "case_id": "synthetic-example",
        "generation": 1,
        "task_id": "synthetic-example",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "synthetic-example",
        "principal_id": "synthetic-example",
        "audience_id": "synthetic-example",
        "application_project_id": "project-example",
        "project_authorization_revision": 1,
        "run_id": "run-example",
    },
    "coordinator": {
        "instance_id": "coordinator-a",
        "incarnation_id": "incarnation-a",
        "lease_id": "lease-a",
        "lease_revision": 1,
    },
    "expires_at": "2026-10-28T12:00:00Z",
    "state": "active",
}

HUMAN = {
    "tenant_id": "tenant",
    "user_id": "person",
    "lease_id": "0123456789abcdef0123456789abcdef",
    "identity_provider_id": "provider",
    "provider_revision": 2,
    "authorization_revision": 5,
    "recovery_generation": "recovery",
    "validated_at": NOW,
    "expires_at": DEADLINE,
}


def wire(data):
    # Independent serializer: fixture keys are ASCII and numeric values native integers.
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def byte_record(raw):
    return {"encoding": "base64", "sha256": sha(raw), "data": base64.b64encode(raw).decode()}


def outer_wire(data):
    return wire(
        {
            key: byte_record(value)
            if type(value) is bytes
            else list(value)
            if type(value) is tuple
            else value
            for key, value in data.items()
        }
    )


def reference(operation="cancel_project_run"):
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "principal_id": "person",
        "session_hash": H,
        "identity_provider_id": "provider",
        "provider_revision": 2,
        "recovery_generation": "recovery",
        "original_session_expires_at": DEADLINE,
        "identity_validated_at": NOW,
        "tenant_authorization_revision": 4,
        "project_authorization_revision": 5,
        "source_operation": operation,
        "canonical_target": "/literal/%2F/run?unchanged=yes",
        "required_permissions": PERMISSIONS[operation],
    }


def semantic(data):
    return {
        "schema_version": data["schema_version"],
        "tenant_id": data["tenant_id"],
        "application_project_id": data["application_project_id"],
        "run_id": data["run_id"],
        "kind": data["kind"],
        "expected_objective_revision": data["expected_objective_revision"],
        "expected_cancellation_generation": data["expected_cancellation_generation"],
        "expected_authorization_revision": data["expected_authorization_revision"],
        "expected_execution_epoch": data["expected_execution_epoch"],
    }


def control(kind="cancel"):
    operation = "cancel_project_run" if kind == "cancel" else "resume_project_run_authorization"
    ref = reference(operation)
    body = {"expected_objective_revision": 3}
    if kind == "resume_authorization":
        body.update(expected_cancellation_generation=2, expected_authorization_revision=7)
    result = {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
        "command_id": "command",
        "source_operation": operation,
        "canonical_target": ref["canonical_target"],
        "request_bytes": wire(body),
        "semantic_sha256": H,
        "kind": kind,
        "expected_objective_revision": 3,
        "expected_cancellation_generation": 2 if kind == "resume_authorization" else None,
        "expected_authorization_revision": 7 if kind == "resume_authorization" else None,
        "expected_execution_epoch": None,
        "authority_reference_bytes": outer_wire(ref),
        "deadline": DEADLINE,
        "created_at": NOW,
    }
    result["semantic_sha256"] = sha(wire(semantic(result)))
    return result


def binding():
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "workflow_binding_id": "workflow",
        "run_id": "run",
        "case_id": None,
        "generation": None,
        "objective_revision": 3,
        "admission_open": True,
        "next_sequence": 2,
        "deadline": DEADLINE,
        "controller_registration_original_id": "controller",
    }


def handoff(kind="start"):
    return {
        "schema_version": 1,
        "state": "pending",
        "workflow_binding_id": "workflow",
        "command_id": "command",
        "sequence": 1,
        "handoff_kind": kind,
        "start_expires_at": "2026-01-02T03:30:00.000000Z" if kind == "start" else None,
    }


def command_tuple(kind="create"):
    command = {
        **PUBLIC_COMMAND,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
        "case_id": None,
        "generation": None,
        "command_id": "command",
        "sequence": 1,
        "kind": kind,
        "payload_ref": "command",
        "expected_objective_revision": 3,
        "received_at": "2026-01-02T03:00:00Z",
        "deadline": "2026-01-02T03:45:00Z",
        "workflow_binding_id": "workflow",
    }
    receipt = {
        **PUBLIC_RECEIPT,
        "command_id": "command",
        "case_id": None,
        "generation": None,
        "sequence": 1,
        "workflow_binding_id": "workflow",
        "run_id": "run",
    }
    return {
        "schema_version": 1,
        "workflow_binding_bytes": outer_wire(binding()),
        "command_bytes": wire(command),
        "receipt_bytes": wire(receipt),
        "handoff_bytes": outer_wire(handoff("start" if kind == "create" else kind)),
    }


def dependency(kind="human_identity_lease", payload=None):
    if payload is None:
        payload = {
            "human_identity_lease": HUMAN,
            "agent_settings_revision": SETTINGS,
            "agent_budget_profile": BUDGET,
            "distributed_execution_policy": GRAPH,
            "resource_management_policy": POLICY,
        }[kind]
    raw = wire(payload)
    identity = {
        "human_identity_lease": payload.get("lease_id"),
        "agent_settings_revision": "agent",
        "agent_budget_profile": payload.get("profile_id"),
        "resource_management_policy": payload.get("policy_id"),
        "distributed_execution_policy": sha(raw),
    }[kind]
    return {
        "schema_version": 1,
        "kind": kind,
        "original_id": identity,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "revision": 1 if kind == "agent_settings_revision" else None,
        "sha256": sha(raw),
        "canonical_bytes": raw,
    }


def head():
    run = {
        **PUBLIC_RUN,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
    }
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
        "head_revision": 9,
        "admission_sha256": H,
        "run_projection_bytes": wire(run),
        "current_root_epoch": None,
        "authority_original_id": "authority",
        "pending_steer_command_id": None,
        "cancellation_command_id": None,
        "deadline": DEADLINE,
        "last_history_id": "history",
    }


def lease_head():
    lease = copy.deepcopy(PUBLIC_LEASE)
    lease["binding"].update(
        tenant_id="tenant",
        application_project_id="project",
        run_id="run",
        task_id="task",
        execution_epoch=2,
    )
    lease["coordinator"]["lease_revision"] = 9
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
        "task_id": "task",
        "execution_epoch": 2,
        "epoch_original_sha256": H,
        "lease_bytes": wire(lease),
        "renewal_revision": 17,
        "controller_original_id": "controller",
        "controller_fence": 1,
        "last_history_id": "history",
    }


def claim():
    original = control("resume_authorization")
    raw = wire(semantic(original))
    return {
        "schema_version": 1,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "run_id": "run",
        "authorization_block_revision": 7,
        "command_id": "command",
        "semantic_bytes": raw,
        "semantic_sha256": sha(raw),
        "source_operation": "resume_project_run_authorization",
        "canonical_target": original["canonical_target"],
        "state": "pending",
        "outcome_history_id": None,
        "successor_epoch": None,
    }


CUSTODY = {
    "schema_version": 1,
    "tenant_id": "tenant",
    "application_project_id": "project",
    "revision": 0,
    "originals_count": 0,
    "history_records": 0,
    "charged_bytes": 0,
    "ordinary_records_limit": 3840,
    "ordinary_bytes_limit": 117440512,
    "closure_records_limit": 256,
    "closure_bytes_limit": 16777216,
}
CASES = (
    (owner.DependencyOriginal, dependency),
    (owner.RunOriginalHumanReference, reference),
    (owner.RunWorkflowBinding, binding),
    (owner.RunCommandHandoff, handoff),
    (owner.RunCommandTuple, command_tuple),
    (owner.RunControlInput, control),
    (owner.RunHead, head),
    (owner.RunLeaseHead, lease_head),
    (owner.RunResumeClaim, claim),
    (owner.RunOwnerCustody, lambda: dict(CUSTODY)),
)


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


def rejects(function, *args, **kwargs):
    with pytest.raises(ValueError) as caught:
        function(*args, **kwargs)
    error = caught.value
    assert type(error) is ValueError and error.args == ("run_owner_input",)
    assert error.__cause__ is None and error.__suppress_context__
    assert "".join(traceback.format_exception_only(error)) == "ValueError: run_owner_input\n"


def both(cls, data, registry, valid=True):
    record = cls(**data)
    if valid:
        raw = outer_wire(data)
        decoded = owner._decode_run_owner_record(cls.__name__, raw, registry=registry)
        assert type(decoded) is cls
        assert decoded == record
        assert owner._encode_run_owner_record(record, registry=registry) == raw
        assert owner._encode_run_owner_record(decoded, registry=registry) == raw
        return decoded
    rejects(owner._encode_run_owner_record, record, registry=registry)
    rejects(owner._decode_run_owner_record, cls.__name__, outer_wire(data), registry=registry)


@pytest.mark.parametrize("cls,factory", CASES)
def test_ten_complete_roundtrips_use_original_fields_and_safe_immutable_values(
    cls, factory, registry
):
    data = factory()
    decoded = both(cls, data, registry)
    assert tuple(f.name for f in fields(cls)) == tuple(data)
    assert repr(decoded) == cls.__name__ + "()"
    assert not hasattr(decoded, "__dict__")
    with pytest.raises(FrozenInstanceError):
        decoded.schema_version = 2
    for field, value in data.items():
        if type(value) is bytes:
            assert getattr(decoded, field) == value
    object.__setattr__(decoded, "schema_version", False)
    rejects(owner._encode_run_owner_record, decoded, registry=registry)
    rejects(owner._encode_run_owner_record, object.__new__(cls), registry=registry)


@pytest.mark.parametrize("cls,factory", CASES)
def test_closed_every_required_field_and_no_aliases(cls, factory, registry):
    data = json.loads(outer_wire(factory()))
    for key in data:
        missing = {k: v for k, v in data.items() if k != key}
        rejects(owner._decode_run_owner_record, cls.__name__, wire(missing), registry=registry)
    for key in ("extra", "version", "authorized"):
        rejects(
            owner._decode_run_owner_record, cls.__name__, wire({**data, key: 1}), registry=registry
        )


@pytest.mark.parametrize("cls,factory", CASES)
@pytest.mark.parametrize("version", [False, True, 0, 2, -1, "1", None, 1.0])
def test_required_private_version_is_exact(cls, factory, version, registry):
    both(cls, {**factory(), "schema_version": version}, registry, False)


@pytest.mark.parametrize(
    "kind",
    (
        "RunAdmissionOriginal",
        "RunEpochOriginal",
        "RunOwnerHistory",
        "CurrentRunHumanEvidence",
        "StoredRunReceipt",
        "RunLeaseTarget",
        "",
        "__class__",
        "runs.RunHead",
    ),
)
def test_unselected_formats_and_old_controls_are_not_new_selectors(kind, registry):
    rejects(owner._decode_run_owner_record, kind, b"{}", registry=registry)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"null",
        b"[]",
        b"true",
        b"1",
        b"{",
        b"\xff",
        b"\xef\xbb\xbf{}",
        b"NaN",
        b"Infinity",
        b"-Infinity",
        b"1e999",
        b"[" * 33 + b"0" + b"]" * 33,
        b"[" * 2000 + b"0" + b"]" * 2000,
    ],
)
def test_parser_failure_has_fixed_redacted_diagnostic(raw, registry):
    rejects(owner._decode_run_owner_record, "RunOwnerCustody", raw, registry=registry)


@pytest.mark.parametrize("cls,factory", CASES)
def test_noncanonical_outer_bytes_reject(cls, factory, registry):
    raw = outer_wire(factory())
    for changed in (
        b" " + raw,
        raw + b"\n",
        raw + b"{}",
        raw.replace(b'"schema_version":1', b'"schema_version":1.0', 1),
        raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1', 1),
        raw.replace(b'"schema_version"', b'"schema_versio\\u006e"', 1),
    ):
        rejects(owner._decode_run_owner_record, cls.__name__, changed, registry=registry)


@pytest.mark.parametrize(
    "kind",
    (
        "agent_settings_revision",
        "resource_management_policy",
        "agent_budget_profile",
        "distributed_execution_policy",
        "human_identity_lease",
    ),
)
def test_all_five_dependency_producer_branches_and_distinct_raw_digest(kind, registry):
    data = dependency(kind)
    decoded = both(owner.DependencyOriginal, data, registry)
    assert decoded.canonical_bytes == data["canonical_bytes"]
    assert sha(outer_wire(data)) != data["sha256"]
    for revision in [None, 0, True, MAX + 1] if kind == "agent_settings_revision" else [0, 1, 5]:
        both(owner.DependencyOriginal, {**data, "revision": revision}, registry, False)
    both(owner.DependencyOriginal, {**data, "sha256": sha(outer_wire(data))}, registry, False)
    if kind != "agent_settings_revision":
        both(owner.DependencyOriginal, {**data, "original_id": "wrong"}, registry, False)


@pytest.mark.parametrize(
    "kind", ("activation", "workspace", "controller", "service", "budget_allocation")
)
def test_no_unselected_original_kind(kind, registry):
    both(owner.DependencyOriginal, {**dependency(), "kind": kind}, registry, False)


def test_dependency_schema_swap_recursive_wrapper_and_human_scope_fail(registry):
    for payload in (BUDGET, {"canonical_bytes": "recursive"}, json.loads(outer_wire(dependency()))):
        both(owner.DependencyOriginal, dependency("human_identity_lease", payload), registry, False)
    data = dependency()
    both(owner.DependencyOriginal, {**data, "tenant_id": "wrong"}, registry, False)
    body = dict(HUMAN, validated_at="2026-01-02T03:00:00Z")
    both(owner.DependencyOriginal, dependency(payload=body), registry, False)
    budget = dict(BUDGET, max_parallel_children=BUDGET["max_children"] + 1)
    both(owner.DependencyOriginal, dependency("agent_budget_profile", budget), registry, False)


@pytest.mark.parametrize(
    "field,ceiling",
    [
        ("max_tasks_per_run", 10000),
        ("max_groups_per_run", 100),
        ("max_dependency_edges_per_run", 40000),
        ("max_dependency_depth", 32),
        ("max_graph_revisions_per_run", 100),
        ("max_pending_runs_per_project", 1000),
        ("max_pending_runs_per_tenant", MAX),
        ("max_pending_runs_global", MAX),
    ],
)
def test_distributed_original_retains_all_eight_actual_release_ceilings(field, ceiling, registry):
    for invalid in (0, ceiling + 1, True):
        both(
            owner.DependencyOriginal,
            dependency("distributed_execution_policy", {**GRAPH, field: invalid}),
            registry,
            False,
        )
    body = {
        **GRAPH,
        field: ceiling,
        "max_pending_runs_per_tenant": MAX,
        "max_pending_runs_global": MAX,
    }
    if field == "max_pending_runs_per_project":
        body[field] = ceiling
    both(owner.DependencyOriginal, dependency("distributed_execution_policy", body), registry)
    for bad in (
        {**GRAPH, "max_pending_runs_per_tenant": 1},
        {**GRAPH, "max_pending_runs_global": 1},
    ):
        both(
            owner.DependencyOriginal,
            dependency("distributed_execution_policy", bad),
            registry,
            False,
        )


def test_human_dependency_calls_the_integrated_original_owner_exactly(registry, monkeypatch):
    original = human_lease_records._validate_original
    calls = []

    def observed(raw, *, registry):
        calls.append((raw, registry))
        return original(raw, registry=registry)

    monkeypatch.setattr(human_lease_records, "_validate_original", observed)
    data = dependency()
    record = owner._decode_run_owner_record(
        "DependencyOriginal", outer_wire(data), registry=registry
    )
    assert calls == [(data["canonical_bytes"], registry)]
    assert record.canonical_bytes == data["canonical_bytes"]
    calls.clear()
    assert owner._encode_run_owner_record(record, registry=registry) == outer_wire(data)
    assert calls == [(data["canonical_bytes"], registry)]
    bad = dependency(payload={**HUMAN, "expires_at": NOW})
    both(owner.DependencyOriginal, bad, registry, False)


@pytest.mark.parametrize("operation", tuple(PERMISSIONS))
def test_human_reference_operation_permissions_and_time_bounds(operation, registry):
    data = reference(operation)
    both(owner.RunOriginalHumanReference, data, registry)
    for permissions in (
        (),
        ("unknown",),
        tuple(reversed(PERMISSIONS[operation])) + ("unknown",),
        PERMISSIONS[operation] + PERMISSIONS[operation],
    ):
        both(
            owner.RunOriginalHumanReference,
            {**data, "required_permissions": permissions},
            registry,
            False,
        )
    for expiry in (NOW, "0001-01-01T00:00:00.000000Z"):
        both(
            owner.RunOriginalHumanReference,
            {**data, "original_session_expires_at": expiry},
            registry,
            False,
        )
    rejects(
        owner._encode_run_owner_record,
        owner.RunOriginalHumanReference(
            **{**data, "required_permissions": list(data["required_permissions"])}
        ),
        registry=registry,
    )


@pytest.mark.parametrize("kind", ("cancel", "resume_authorization"))
def test_control_body_operation_reference_and_exact_semantic_domain(kind, registry):
    data = control(kind)
    both(owner.RunControlInput, data, registry)
    for field in ("tenant_id", "application_project_id", "source_operation", "canonical_target"):
        ref = json.loads(data["authority_reference_bytes"])
        ref[field] = "different"
        both(
            owner.RunControlInput, {**data, "authority_reference_bytes": wire(ref)}, registry, False
        )
    for field in (
        "expected_objective_revision",
        "expected_cancellation_generation",
        "expected_authorization_revision",
    ):
        changed = {**data, field: 17}
        changed["semantic_sha256"] = sha(wire(semantic(changed)))
        both(owner.RunControlInput, changed, registry, False)
    for bad_kind in ("fence", "resume", "steer", "create"):
        both(owner.RunControlInput, {**data, "kind": bad_kind}, registry, False)
    both(owner.RunControlInput, {**data, "expected_execution_epoch": 1}, registry, False)
    body = json.loads(data["request_bytes"])
    for changed in ({**body, "extra": 1}, {}):
        both(owner.RunControlInput, {**data, "request_bytes": wire(changed)}, registry, False)
    domain_digest = sha(
        wire(
            {
                "operation": data["source_operation"],
                "target": data["canonical_target"],
                "body": body,
            }
        )
    )
    digests = (
        sha(data["request_bytes"]),
        domain_digest,
        data["semantic_sha256"],
        sha(outer_wire(data)),
    )
    assert len(set(digests)) == 4
    for wrong in (digests[0], digests[1], digests[3]):
        both(owner.RunControlInput, {**data, "semantic_sha256": wrong}, registry, False)


def test_control_nonsemantic_changes_retain_exact_semantic_identity(registry):
    original = control("resume_authorization")
    changed = dict(
        original,
        command_id="different-command",
        created_at="2026-01-02T03:01:00.000000Z",
        deadline="2026-01-02T03:59:00.000000Z",
    )
    ref = json.loads(original["authority_reference_bytes"])
    ref["session_hash"] = "b" * 64
    ref["canonical_target"] = "not/a/normalized/url/%2f/é"
    changed["canonical_target"] = ref["canonical_target"]
    changed["authority_reference_bytes"] = wire(ref)
    both(owner.RunControlInput, changed, registry)
    assert changed["semantic_sha256"] == original["semantic_sha256"]
    assert sha(outer_wire(original)) != sha(outer_wire(changed))
    for field in ("run_id", "expected_objective_revision"):
        bad = dict(original)
        bad[field] = "changed" if field == "run_id" else 4
        assert sha(wire(semantic(bad))) != original["semantic_sha256"]
        both(owner.RunControlInput, bad, registry, False)


@pytest.mark.parametrize(
    "created,deadline,valid",
    [
        (NOW, DEADLINE, True),
        ("2026-01-02T02:59:59.999999Z", DEADLINE, False),
        (DEADLINE, DEADLINE, False),
        (NOW, "2026-01-02T04:00:00.000001Z", False),
        ("0001-01-01T00:00:00.000000Z", DEADLINE, False),
    ],
)
def test_control_supplied_session_time_ceiling_not_current_clock(
    created, deadline, valid, registry
):
    both(
        owner.RunControlInput,
        {**control(), "created_at": created, "deadline": deadline},
        registry,
        valid,
    )


@pytest.mark.parametrize(
    "case,generation,valid",
    [(None, None, True), ("case", 1, True), (None, 1, False), ("case", None, False)],
)
def test_workflow_case_pair_is_intrinsic(case, generation, valid, registry):
    both(
        owner.RunWorkflowBinding,
        {**binding(), "case_id": case, "generation": generation},
        registry,
        valid,
    )


@pytest.mark.parametrize(
    "kind,expiry,valid",
    [
        ("start", NOW, True),
        ("start", None, False),
        ("cancel", None, True),
        ("cancel", NOW, False),
        ("resume_authorization", None, True),
        ("resume_authorization", NOW, False),
    ],
)
def test_handoff_presence_matrix_without_workflow_execution(kind, expiry, valid, registry):
    both(owner.RunCommandHandoff, {**handoff(kind), "start_expires_at": expiry}, registry, valid)


@pytest.mark.parametrize("kind", ("create", "cancel", "resume_authorization"))
def test_all_original_command_handoff_branches_and_shared_joins(kind, registry):
    data = command_tuple(kind)
    both(owner.RunCommandTuple, data, registry)
    for component, keys in (
        (
            "command_bytes",
            (
                "command_id",
                "workflow_binding_id",
                "sequence",
                "case_id",
                "generation",
                "run_id",
                "tenant_id",
                "application_project_id",
                "payload_ref",
                "expected_objective_revision",
            ),
        ),
        (
            "receipt_bytes",
            ("command_id", "workflow_binding_id", "sequence", "case_id", "generation", "run_id"),
        ),
        ("handoff_bytes", ("command_id", "workflow_binding_id", "sequence", "handoff_kind")),
        ("workflow_binding_bytes", ("next_sequence", "objective_revision")),
    ):
        for key in keys:
            body = json.loads(data[component])
            body[key] = (
                7
                if key
                in (
                    "sequence",
                    "generation",
                    "next_sequence",
                    "objective_revision",
                    "expected_objective_revision",
                )
                else "different"
            )
            both(owner.RunCommandTuple, {**data, component: wire(body)}, registry, False)
    receipt = json.loads(data["receipt_bytes"])
    for changed in (
        {**receipt, "status": "applied"},
        {**receipt, "projection_version": 1},
        {**receipt, "reason_code": "unexpected"},
    ):
        both(owner.RunCommandTuple, {**data, "receipt_bytes": wire(changed)}, registry, False)
    hand = json.loads(data["handoff_bytes"])
    both(
        owner.RunCommandTuple,
        {**data, "handoff_bytes": wire({**hand, "state": "consumed"})},
        registry,
        False,
    )
    command = json.loads(data["command_bytes"])
    command["sequence"] = MAX
    receipt["sequence"] = MAX
    hand["sequence"] = MAX
    bound = json.loads(data["workflow_binding_bytes"])
    bound["next_sequence"] = MAX
    both(
        owner.RunCommandTuple,
        {
            **data,
            "command_bytes": wire(command),
            "receipt_bytes": wire(receipt),
            "handoff_bytes": wire(hand),
            "workflow_binding_bytes": wire(bound),
        },
        registry,
        False,
    )


@pytest.mark.parametrize(
    "received,deadline,start,valid",
    [
        (
            "2026-01-02T04:00:00+01:00",
            "2026-01-02T04:45:00+01:00",
            "2026-01-02T03:30:00.000000Z",
            True,
        ),
        ("2026-01-02T03:00:00.123456789Z", "2026-01-02T03:00:00.123456790Z", None, True),
        ("2026-01-02T03:00:00.123456790Z", "2026-01-02T03:00:00.123456789Z", None, False),
        ("2026-01-02T03:00:00.100000000Z", "2026-01-02T03:00:00.1Z", None, False),
        ("2026-01-02T03:00:00Z", "2026-01-02T04:00:00.000000001Z", None, False),
        ("2026-01-02T03:00:00Z", "2026-01-02T03:45:00Z", NOW, False),
        ("2026-01-02T03:00:00Z", "2026-01-02T03:45:00Z", "2026-01-02T03:45:00.000001Z", False),
    ],
)
def test_command_public_offsets_and_exact_fraction_comparison(
    received, deadline, start, valid, registry
):
    data = command_tuple("cancel" if start is None else "create")
    command = json.loads(data["command_bytes"])
    command.update(received_at=received, deadline=deadline)
    data["command_bytes"] = wire(command)
    if start is not None:
        hand = json.loads(data["handoff_bytes"])
        hand["start_expires_at"] = start
        data["handoff_bytes"] = wire(hand)
    both(owner.RunCommandTuple, data, registry, valid)


def test_public_fraction_is_not_converted_to_an_integer_or_rounded(registry):
    data = command_tuple("cancel")
    command = json.loads(data["command_bytes"])
    command["received_at"] = "2026-01-02T03:00:00." + "0" * 5000 + "1Z"
    command["deadline"] = "2026-01-02T03:00:00." + "0" * 5000 + "2Z"
    data["command_bytes"] = wire(command)
    decoded = both(owner.RunCommandTuple, data, registry)
    assert decoded.command_bytes == data["command_bytes"]


@pytest.mark.parametrize("state", (None, "pending", "blocked", "applied", "canceled"))
@pytest.mark.parametrize("cancellation", (0, 1, 27))
def test_head_cancellation_and_steering_presence_only(state, cancellation, registry):
    data = head()
    run = json.loads(data["run_projection_bytes"])
    run["cancellation_generation"] = cancellation
    run["steering"] = (
        None
        if state is None
        else {
            "command_id": "steer",
            "state": state,
            "from_objective_revision": 1,
            "applied_objective_revision": 2 if state == "applied" else None,
            "old_revision_fenced": True,
        }
    )
    data["run_projection_bytes"] = wire(run)
    data["cancellation_command_id"] = None if cancellation == 0 else "cancel"
    data["pending_steer_command_id"] = "steer" if state in ("pending", "blocked") else None
    both(owner.RunHead, data, registry)
    both(
        owner.RunHead,
        {**data, "cancellation_command_id": "cancel" if cancellation == 0 else None},
        registry,
        False,
    )
    both(owner.RunHead, {**data, "pending_steer_command_id": "wrong"}, registry, False)


@pytest.mark.parametrize("state", ("active", "fenced", "released"))
def test_lease_head_states_are_data_and_renewal_revision_is_not_lease_generation(state, registry):
    data = lease_head()
    lease = json.loads(data["lease_bytes"])
    lease["state"] = state
    data["lease_bytes"] = wire(lease)
    both(owner.RunLeaseHead, data, registry)
    assert lease["coordinator"]["lease_revision"] != data["renewal_revision"]
    for key in ("tenant_id", "application_project_id", "run_id", "task_id", "execution_epoch"):
        changed = copy.deepcopy(lease)
        changed["binding"][key] = 3 if key == "execution_epoch" else "wrong"
        both(owner.RunLeaseHead, {**data, "lease_bytes": wire(changed)}, registry, False)


@pytest.mark.parametrize(
    "state,history,epoch",
    tuple(
        itertools.product(
            ("pending", "applied", "rejected", "expired", "canceled"), (None, "history"), (None, 2)
        )
    ),
)
def test_resume_claim_complete_nullability_matrix(state, history, epoch, registry):
    valid = (
        (state == "pending" and history is None and epoch is None)
        or (state == "applied" and history is not None and epoch is not None)
        or (state in ("rejected", "expired", "canceled") and history is not None and epoch is None)
    )
    both(
        owner.RunResumeClaim,
        {**claim(), "state": state, "outcome_history_id": history, "successor_epoch": epoch},
        registry,
        valid,
    )


def test_resume_claim_closed_semantic_fields_and_digest_domains(registry):
    data = claim()
    for key, value in (
        ("kind", "cancel"),
        ("tenant_id", "wrong"),
        ("application_project_id", "wrong"),
        ("run_id", "wrong"),
        ("expected_authorization_revision", 8),
        ("expected_cancellation_generation", None),
        ("expected_execution_epoch", 2),
        ("schema_version", True),
        ("extra", 1),
    ):
        semantic_data = json.loads(data["semantic_bytes"])
        semantic_data[key] = value
        raw = wire(semantic_data)
        both(
            owner.RunResumeClaim,
            {**data, "semantic_bytes": raw, "semantic_sha256": sha(raw)},
            registry,
            False,
        )
    both(owner.RunResumeClaim, {**data, "semantic_sha256": sha(outer_wire(data))}, registry, False)


@pytest.mark.parametrize(
    "originals,history,charge,valid",
    [
        (0, 0, 0, True),
        (4096, 0, 134217728, True),
        (0, 4096, 134217728, True),
        (3840, 256, 134217728, True),
        (4096, 1, 0, False),
        (0, 4097, 0, False),
        (0, 0, 134217729, False),
        (-1, 0, 0, False),
        (True, 0, 0, False),
    ],
)
def test_custody_declared_counter_bounds_do_not_assert_actual_rows(
    originals, history, charge, valid, registry
):
    both(
        owner.RunOwnerCustody,
        {
            **CUSTODY,
            "originals_count": originals,
            "history_records": history,
            "charged_bytes": charge,
        },
        registry,
        valid,
    )


@pytest.mark.parametrize(
    "field",
    (
        "ordinary_records_limit",
        "ordinary_bytes_limit",
        "closure_records_limit",
        "closure_bytes_limit",
    ),
)
def test_custody_constants_cannot_expand_or_shrink(field, registry):
    for delta in (-1, 1):
        both(owner.RunOwnerCustody, {**CUSTODY, field: CUSTODY[field] + delta}, registry, False)


def test_retained_copy_arithmetic_is_not_storage_qualification(registry):
    data = dependency()
    raw = data["canonical_bytes"]
    envelope = outer_wire(data)
    # Declared fixture inventory: envelope and two separately retained equal originals.
    charged = len(envelope) + len(raw) + len(raw)
    assert charged > len(envelope) + len(raw)
    assert len(envelope) > len(raw)  # Base64 and wrapper are part of the stored envelope.
    decoded = both(
        owner.RunOwnerCustody, {**CUSTODY, "originals_count": 1, "charged_bytes": charged}, registry
    )
    assert decoded.charged_bytes == charged


@pytest.mark.parametrize(
    "field,value,valid",
    [
        ("tenant_id", "é" * 512, True),
        ("tenant_id", "é" * 513, False),
        ("canonical_target", "😀" * 1024, True),
        ("canonical_target", "😀" * 1025, False),
        ("canonical_target", "", False),
        ("tenant_id", "a\0b", False),
        ("provider_revision", MAX, True),
        ("provider_revision", MAX + 1, False),
        ("provider_revision", True, False),
        ("provider_revision", 1.0, False),
        ("provider_revision", -1, False),
        ("original_session_expires_at", "9999-12-31T23:59:59.999999Z", True),
        ("identity_validated_at", "0001-01-01T00:00:00.000000Z", True),
        ("identity_validated_at", "1900-02-29T00:00:00.000000Z", False),
        ("identity_validated_at", "2000-02-29T00:00:00.000000Z", True),
        ("identity_validated_at", "2026-01-02T03:00:60.000000Z", False),
        ("identity_validated_at", "2026-01-02T03:00:00.000000+00:00", False),
    ],
)
def test_private_scalar_codepoints_utf8_integer_and_calendar_edges(field, value, valid, registry):
    both(owner.RunOriginalHumanReference, {**reference(), field: value}, registry, valid)


def test_surrogates_and_mutable_permission_aliases_reject_without_normalization(registry):
    data = reference()
    for field in ("tenant_id", "canonical_target"):
        record = owner.RunOriginalHumanReference(**{**data, field: "\ud800"})
        rejects(owner._encode_run_owner_record, record, registry=registry)
        raw = json.dumps({**data, field: "\ud800"}, sort_keys=True, separators=(",", ":")).encode()
        rejects(owner._decode_run_owner_record, "RunOriginalHumanReference", raw, registry=registry)
    decoded = both(owner.RunOriginalHumanReference, data, registry)
    parsed = json.loads(outer_wire(data))
    parsed["required_permissions"].append("extra")
    assert decoded.required_permissions == PERMISSIONS["cancel_project_run"]


NULLABLE_FIELDS = {
    "DependencyOriginal": {"revision"},
    "RunCommandHandoff": {"start_expires_at"},
    "RunCommandTuple": set(),
    "RunControlInput": {
        "expected_authorization_revision",
        "expected_cancellation_generation",
        "expected_execution_epoch",
    },
    "RunHead": {"cancellation_command_id", "current_root_epoch", "pending_steer_command_id"},
    "RunLeaseHead": set(),
    "RunOriginalHumanReference": set(),
    "RunOwnerCustody": set(),
    "RunResumeClaim": {"outcome_history_id", "successor_epoch"},
    "RunWorkflowBinding": {"case_id", "generation"},
}


@pytest.mark.parametrize("cls,factory", CASES)
def test_every_field_rejects_wrong_shape_and_required_nulls(cls, factory, registry):
    data = factory()
    for key in data:
        both(cls, {**data, key: {"invalid": "field-shape"}}, registry, False)
        if key not in NULLABLE_FIELDS[cls.__name__]:
            both(cls, {**data, key: None}, registry, False)
        forged = cls(**data)
        object.__delattr__(forged, key)
        rejects(owner._encode_run_owner_record, forged, registry=registry)


@pytest.mark.parametrize("cls,factory", CASES)
def test_every_native_field_is_frozen_and_no_hidden_carrier_state(cls, factory, registry):
    value = both(cls, factory(), registry)
    assert cls.__slots__ == tuple(field.name for field in fields(cls))
    for field in fields(cls):
        with pytest.raises(FrozenInstanceError):
            setattr(value, field.name, None)
        with pytest.raises(FrozenInstanceError):
            delattr(value, field.name)


def hostile_subclass(base, callbacks):
    def forbidden(*args, **kwargs):
        callbacks.append("caller callback")
        raise AssertionError("caller callback executed")

    return type(
        "Hostile" + base.__name__,
        (base,),
        dict.fromkeys(
            (
                "__getattribute__",
                "__eq__",
                "__hash__",
                "__repr__",
                "__str__",
                "__len__",
                "__iter__",
                "__getitem__",
                "__bool__",
                "__int__",
                "__index__",
                "encode",
                "decode",
            ),
            forbidden,
        ),
    )


@pytest.mark.parametrize("cls,factory", CASES)
def test_hostile_native_scalar_and_byte_subclasses_never_run_callbacks(cls, factory, registry):
    data, callbacks = factory(), []
    classes = {base: hostile_subclass(base, callbacks) for base in (str, int, bytes, tuple)}
    for key, value in data.items():
        if type(value) in classes:
            bad = classes[type(value)](value)
            rejects(owner._encode_run_owner_record, cls(**{**data, key: bad}), registry=registry)
    assert callbacks == []


@pytest.mark.parametrize("api", ("encode", "decode"))
def test_hostile_registry_subclasses_and_ducks_are_rejected_before_access(api, registry):
    callbacks = []
    bad_registry = object.__new__(hostile_subclass(ContractRegistry, callbacks))
    duck = object.__new__(hostile_subclass(object, callbacks))
    for bad in (bad_registry, duck, None, ContractRegistry):
        if api == "encode":
            rejects(owner._encode_run_owner_record, owner.RunOwnerCustody(**CUSTODY), registry=bad)
        else:
            rejects(
                owner._decode_run_owner_record, "RunOwnerCustody", outer_wire(CUSTODY), registry=bad
            )
    assert callbacks == []


@pytest.mark.parametrize("cls,factory", CASES)
def test_hostile_record_subclasses_and_metaclasses_are_never_dispatched(cls, factory, registry):
    callbacks = []

    def forbidden(*args, **kwargs):
        callbacks.append("class or instance callback")
        raise AssertionError("class or instance callback executed")

    class HostileMeta(type):
        __eq__ = forbidden
        __hash__ = forbidden
        __instancecheck__ = forbidden
        __subclasscheck__ = forbidden

    subclass = HostileMeta("HostileRecord", (cls,), {"__getattribute__": forbidden})
    rejects(owner._encode_run_owner_record, object.__new__(subclass), registry=registry)
    rejects(owner._encode_run_owner_record, subclass, registry=registry)
    assert callbacks == []


def test_hostile_decoder_selector_and_raw_carriers_are_not_touched(registry):
    callbacks = []
    bad_selector = hostile_subclass(str, callbacks)("RunOwnerCustody")
    rejects(owner._decode_run_owner_record, bad_selector, outer_wire(CUSTODY), registry=registry)
    raw = outer_wire(CUSTODY)
    for bad in (hostile_subclass(bytes, callbacks)(raw), bytearray(raw), memoryview(raw)):
        rejects(owner._decode_run_owner_record, "RunOwnerCustody", bad, registry=registry)
    assert callbacks == []


def test_oversized_exact_selector_rejects_before_hash_lookup(registry, monkeypatch):
    class CheckedSelectors(dict):
        def __contains__(self, key):
            assert len(key) <= 25, "unbounded selector reached a hash lookup"
            return super().__contains__(key)

    monkeypatch.setattr(owner, "_SPECS", CheckedSelectors(owner._SPECS))
    rejects(owner._decode_run_owner_record, "x" * 1024, outer_wire(CUSTODY), registry=registry)


@pytest.mark.parametrize("cls,factory", CASES)
def test_all_byte_fields_have_closed_strict_wrappers_and_original_digest(cls, factory, registry):
    data = factory()
    for key, original in data.items():
        if type(original) is not bytes:
            continue
        wrapper = byte_record(original)
        mutations = [
            {name: value for name, value in wrapper.items() if name != missing}
            for missing in wrapper
        ]
        mutations.extend(
            [
                {**wrapper, "extra": None},
                {**wrapper, "encoding": "BASE64"},
                {**wrapper, "sha256": "0" * 64},
                {**wrapper, "sha256": wrapper["sha256"].upper()},
                {**wrapper, "data": wrapper["data"] + "\n"},
                {**wrapper, "data": wrapper["data"] + "="},
                {**wrapper, "data": ""},
                {**wrapper, "data": []},
            ]
        )
        if wrapper["data"].endswith("="):
            mutations.append({**wrapper, "data": wrapper["data"].rstrip("=")})
        for changed in mutations:
            rejects(
                owner._decode_run_owner_record,
                cls.__name__,
                outer_wire({**data, key: changed}),
                registry=registry,
            )
        encoded = outer_wire(data)
        duplicate = encoded.replace(
            b'"encoding":"base64"', b'"encoding":"base64","encoding":"base64"', 1
        )
        rejects(owner._decode_run_owner_record, cls.__name__, duplicate, registry=registry)


@pytest.mark.parametrize("text", ("-_8=", "+/8", "+/8==", "+/8=\n", "+/9=", "+/8=é"))
def test_byte_record_nonstandard_alphabet_padding_and_unused_bits_reject(text):
    # A raw-byte boundary control, not evidence of producer-schema validity.
    wrapper = {"encoding": "base64", "sha256": sha(b"\xfb\xff"), "data": text}
    with pytest.raises(ValueError):
        owner._unpack_bytes(wrapper, 2)
    assert owner._unpack_bytes(byte_record(b"\xfb\xff"), 2) == b"\xfb\xff"


@pytest.mark.parametrize("cls,factory", CASES)
def test_resealed_noncanonical_nested_originals_are_not_normalized(cls, factory, registry):
    data = factory()
    for key, original in data.items():
        if type(original) is not bytes:
            continue
        for changed in (b" " + original, original + b"\n", original + original):
            mutation = {**data, key: changed}
            if cls is owner.DependencyOriginal:
                mutation["sha256"] = sha(changed)
            both(cls, mutation, registry, False)


@pytest.mark.parametrize("cap", (65536, 1048576))
def test_exact_decoded_byte_caps_without_claiming_nested_schema_validity(cap):
    raw = b"x" * cap
    spec = {"type": "BYTES", "decoded_maximum_bytes": cap}
    assert owner._field(raw, spec, native=True) is raw
    assert owner._unpack_bytes(byte_record(raw), cap) == raw
    with pytest.raises(ValueError):
        owner._field(raw + b"x", spec, native=True)
    with pytest.raises(ValueError):
        owner._unpack_bytes(byte_record(raw + b"x"), cap)


@pytest.mark.parametrize("depth,valid", ((32, True), (33, False)))
def test_actual_document_depth_boundary(depth, valid):
    raw = b'{"root":' + b"[" * (depth - 1) + b"0" + b"]" * (depth - 1) + b"}"
    if valid:
        assert owner._document(raw, 65536) == json.loads(raw)
    else:
        with pytest.raises(ValueError):
            owner._document(raw, 65536)


@pytest.mark.parametrize("nodes,valid", ((100000, True), (100001, False)))
def test_actual_document_node_boundary(nodes, valid):
    raw = b'{"root":[' + b",".join([b"0"] * (nodes - 2)) + b"]}"
    if valid:
        assert len(owner._document(raw, 1048576)["root"]) == nodes - 2
    else:
        with pytest.raises(ValueError):
            owner._document(raw, 1048576)


def large_valid_dependency():
    payload = copy.deepcopy(SETTINGS)
    payload["instructions"] = "😀" * 32768
    payload["examples"] = [str(i) + "😀" * 15999 for i in range(9)] + ["x"]
    payload["extension_installation_ids"] = [str(i).zfill(3) + "x" * 509 for i in range(64)]
    for padding in range(4):
        data = dependency("agent_settings_revision", payload)
        data["original_id"] += "x" * padding
        overhead = len(outer_wire(data)) - len(base64.b64encode(data["canonical_bytes"]))
        if (1048576 - overhead) % 4 == 0:
            break
    target = (1048576 - overhead) // 4 * 3
    delta = target - len(wire(payload))
    assert 0 < delta < 63996
    payload["examples"][-1] = "😀" * (delta // 4) + "x" * (delta % 4 + 1)
    assert len(payload["examples"][-1]) <= 16000
    raw = wire(payload)
    data.update(canonical_bytes=raw, sha256=sha(raw))
    assert len(outer_wire(data)) == 1048576 and len(raw) < 1048576
    return data


def test_valid_complete_composite_exact_outer_cap_and_one_byte_over(registry):
    data = large_valid_dependency()
    both(owner.DependencyOriginal, data, registry)
    changed = {**data, "tenant_id": data["tenant_id"] + "x"}
    assert len(outer_wire(changed)) == 1048577
    both(owner.DependencyOriginal, changed, registry, False)


def test_both_apis_do_no_io_clock_randomness_or_process_work(monkeypatch):
    registry = ContractRegistry()
    prepared = [(cls, factory(), cls(**factory()), outer_wire(factory())) for cls, factory in CASES]
    calls = []

    def forbidden(*args, **kwargs):
        calls.append("external effect")
        raise AssertionError("codec attempted an external effect")

    class Clock(datetime.datetime):
        now = classmethod(forbidden)
        utcnow = classmethod(forbidden)

    with monkeypatch.context() as patch:
        patch.setattr("builtins.open", forbidden)
        patch.setattr(io, "open", forbidden)
        for method in ("read_bytes", "read_text", "write_bytes", "write_text"):
            patch.setattr(Path, method, forbidden)
        patch.setattr(socket, "socket", forbidden)
        patch.setattr(socket, "create_connection", forbidden)
        patch.setattr(subprocess, "Popen", forbidden)
        patch.setattr(subprocess, "run", forbidden)
        patch.setattr(os, "urandom", forbidden)
        patch.setattr(uuid, "uuid1", forbidden)
        patch.setattr(uuid, "uuid4", forbidden)
        patch.setattr(psycopg, "connect", forbidden)
        patch.setattr(psycopg.Connection, "connect", forbidden)
        patch.setattr(psycopg.AsyncConnection, "connect", forbidden)
        for method in ("time", "monotonic", "perf_counter"):
            patch.setattr(time, method, forbidden)
        patch.setattr(datetime, "datetime", Clock)
        for cls, data, record, raw in prepared:
            decoded = owner._decode_run_owner_record(cls.__name__, raw, registry=registry)
            assert decoded == record
            assert owner._encode_run_owner_record(record, registry=registry) == raw
            assert {field.name: getattr(decoded, field.name) for field in fields(cls)} == data
    assert calls == []


# Frozen independently from the fixture-only sorted JSON serializer. Codec output
# never supplies these expected values, including nested original-byte wrappers.
WIRE_SHA256 = {
    "DependencyOriginal": "6c84c6dc026f85d83d8c32832be9ae38f8c06cad7a4b51aee0210b47644c0e1b",
    "RunOriginalHumanReference": "1be453bd305c09bc29651caa80d8d98a51296dac7e2c43007b4fdee02f4b61d0",
    "RunWorkflowBinding": "05bb9c3e906187dfaed26d5a2890995111539cbb63cd4dbc46651fd35b970865",
    "RunCommandHandoff": "16bd5d2aa46dc3eb000d69d3b8efa0d865686d85e9968e9cc20f6ae5a3a67f81",
    "RunCommandTuple": "4be691265536628ce5977cf77bb0daf8a4ac36816a55d2733c750412b1e86d44",
    "RunControlInput": "664182c1fed124af6d55f58bfef65b8ac3c4f19ec222823a22238d95bcb70303",
    "RunHead": "b50916cedac35d27eeb0e1049fa961a0ec83cfed38ff7d7dccedb44fe1fbe59d",
    "RunLeaseHead": "1eedfaacbfa6050fd9e850dca00a18b1ca1f4c9f670b11f5facc0ea57f0dc0d3",
    "RunResumeClaim": "dafb839545c50a61babd38622b456ec21aedc00e56d093b2b330ca78608afd04",
    "RunOwnerCustody": "afc5f5ae71cb3da5cd84151420723992085cffa04fb6f074a15aa9eeff2f232b",
}


@pytest.mark.parametrize("cls,factory", CASES)
def test_frozen_complete_wire_hash_vectors(cls, factory, registry):
    expected = outer_wire(factory())
    assert sha(expected) == WIRE_SHA256[cls.__name__]
    encoded = owner._encode_run_owner_record(cls(**factory()), registry=registry)
    assert encoded == expected and sha(encoded) == WIRE_SHA256[cls.__name__]
    assert owner._decode_run_owner_record(cls.__name__, expected, registry=registry) == cls(
        **factory()
    )


def test_complete_handoff_literal_wire_vector(registry):
    expected = (
        b'{"command_id":"command","handoff_kind":"start","schema_version":1,'
        b'"sequence":1,"start_expires_at":"2026-01-02T03:30:00.000000Z",'
        b'"state":"pending","workflow_binding_id":"workflow"}'
    )
    value = owner.RunCommandHandoff(**handoff())
    assert owner._encode_run_owner_record(value, registry=registry) == expected
    assert owner._decode_run_owner_record("RunCommandHandoff", expected, registry=registry) == value


@pytest.mark.parametrize("cls,factory", CASES)
def test_every_integer_rejects_bool_float_string_and_overflow(cls, factory, registry):
    data = factory()
    for key, original in data.items():
        if type(original) is int:
            for bad in (False, True, 1.0, "1", -1, MAX + 1):
                both(cls, {**data, key: bad}, registry, False)


def test_boolean_and_permission_member_exact_types(registry):
    for admission in (True, False):
        both(owner.RunWorkflowBinding, {**binding(), "admission_open": admission}, registry)
    for admission in (0, 1, "true", None):
        both(owner.RunWorkflowBinding, {**binding(), "admission_open": admission}, registry, False)
    callbacks = []
    bad = hostile_subclass(str, callbacks)("project.runs.cancel")
    rejects(
        owner._encode_run_owner_record,
        owner.RunOriginalHumanReference(**{**reference(), "required_permissions": (bad,)}),
        registry=registry,
    )
    assert callbacks == []


@pytest.mark.parametrize(
    "kind,cap",
    (
        ("DependencyOriginal", 1048576),
        ("RunCommandHandoff", 65536),
        ("RunCommandTuple", 1048576),
        ("RunControlInput", 65536),
        ("RunHead", 1048576),
        ("RunLeaseHead", 1048576),
        ("RunOriginalHumanReference", 65536),
        ("RunOwnerCustody", 65536),
        ("RunResumeClaim", 65536),
        ("RunWorkflowBinding", 65536),
    ),
)
def test_each_outer_cap_precedes_any_parser_work(kind, cap, registry, monkeypatch):
    calls = []

    def parser(*args, **kwargs):
        calls.append("parser")
        raise AssertionError("oversized input reached parser")

    monkeypatch.setattr(owner, "strict_json", parser)
    rejects(owner._decode_run_owner_record, kind, b" " * (cap + 1), registry=registry)
    assert calls == []


def test_source_keeps_two_closed_interfaces_without_dynamic_dispatch():
    tree = ast.parse(Path(owner.__file__).read_text())
    public = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in ("_decode_run_owner_record", "_encode_run_owner_record")
    }
    assert set(public) == {"_decode_run_owner_record", "_encode_run_owner_record"}
    for name, arguments in (
        ("_decode_run_owner_record", ["kind", "raw"]),
        ("_encode_run_owner_record", ["record"]),
    ):
        signature = public[name].args
        assert [arg.arg for arg in signature.args] == arguments
        assert [arg.arg for arg in signature.kwonlyargs] == ["registry"]
        assert not signature.vararg and not signature.kwarg
    forbidden = {
        "eval",
        "exec",
        "open",
        "__import__",
        "getattr",
        "setattr",
        "hasattr",
        "asdict",
        "isinstance",
    }
    calls = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert not calls & forbidden


def object_paths(value, path=()):
    if type(value) is dict:
        if value:
            yield path
        for key, member in value.items():
            yield from object_paths(member, (*path, key))
    elif type(value) is list:
        for index, member in enumerate(value):
            yield from object_paths(member, (*path, index))


def duplicate_at(value, target, path=()):
    if type(value) is dict:
        entries = [(key, duplicate_at(value[key], target, (*path, key))) for key in sorted(value)]
        if path == target:
            entries.append(entries[0])
        return b"{" + b",".join(wire(key) + b":" + member for key, member in entries) + b"}"
    if type(value) is list:
        return (
            b"["
            + b",".join(duplicate_at(v, target, (*path, i)) for i, v in enumerate(value))
            + b"]"
        )
    return wire(value)


@pytest.mark.parametrize("cls,factory", CASES)
def test_duplicate_members_at_each_nested_original_object_reject(cls, factory, registry):
    data = factory()
    for field, raw in data.items():
        if type(raw) is not bytes:
            continue
        parsed = json.loads(raw)
        for path in object_paths(parsed):
            changed = duplicate_at(parsed, path)
            # Standard JSON keeps the last duplicate; the strict codec must not.
            assert json.loads(changed) == parsed
            mutation = {**data, field: changed}
            if cls is owner.DependencyOriginal:
                mutation["sha256"] = sha(changed)
            both(cls, mutation, registry, False)
