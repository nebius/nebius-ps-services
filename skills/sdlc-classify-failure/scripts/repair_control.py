#!/usr/bin/env python3
"""Deterministic Agentic SDLC failure routing and repair-budget control."""

from __future__ import annotations

import argparse
import copy
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
    from workflow_runtime import dispatch
    dispatch(__file__)


FAILURE_EVENT_SCHEMA = "agentic-sdlc/failure-event-v2"
DIAGNOSIS_SCHEMA = "agentic-sdlc/diagnosis-v3"
CLASSIFICATION_SCHEMA = "agentic-sdlc/failure-classification-v2"
REPAIR_CONTROL_SCHEMA = "agentic-sdlc/repair-control-v3"
# Context retention is a resource bound, independent of each issue's allowance.
MAX_SUSPENDED_REPAIRS = 16
MAX_REPAIR_RECORD_BYTES = 4 * 1024 * 1024
REPAIR_CONTEXT_FIELDS = (
    "active_blocker", "current_event_id", "current_diagnosis_id",
    "current_classification_id", "revalidation", "status",
)
REPAIR_JOURNAL_SCHEMA = "agentic-sdlc/repair-journal-event-v2"
DESIGN_APPROVAL_SCHEMA = "agentic-sdlc/design-approval-v2"
REVALIDATION_EVIDENCE_SCHEMA = "agentic-sdlc/revalidation-evidence-v2"

FEATURE_RE = re.compile(r"FEAT-[0-9]{3,}")
COMMIT_RE = re.compile(r"[0-9a-f]{40,64}")
DIGEST_RE = re.compile(r"(?:sha256:)?[0-9a-f]{64}")
CLASSIFICATIONS = {
    "SPEC_GAP",
    "CONTEXT_GAP",
    "DESIGN_DEFECT",
    "PLAN_DEFECT",
    "EXECUTION_PREPARATION_DEFECT",
    "WORKTREE_CONFLICT",
    "REPLAN_REQUIRED",
    "TEST_DEFECT",
    "IMPLEMENTATION_DEFECT",
    "INTEGRATION_CONFLICT",
    "CLEANUP_BLOCKED",
    "PROMOTION_BLOCKED",
    "PROMOTION_FAILED",
    "WORKFLOW_UPGRADE_REQUIRED",
    "VALIDATION_DEFECT",
    "EVALUATION_DEFECT",
    "UAT_DEFECT",
    "DOCUMENTATION_DRIFT",
    "PR_HEAD_DRIFT",
    "ENVIRONMENT_DEFECT",
    "POLICY_BLOCK",
    "HUMAN_INPUT_REQUIRED",
    "UNKNOWN_DEFECT",
}
CAUSE_STATUSES = {"proven", "high_confidence", "probable", "ambiguous", "unknown"}
CONFIDENCE = {"proven", "high_confidence", "probable", "unknown"}
EXECUTION_LIFECYCLES = {
    "unprepared",
    "prepared",
    "between_waves",
    "prelaunch",
    "revision_replanning",
    "source_revision_pending",
    "post_source_revision",
    "active_task",
    "integrated_wave",
    "waves_completed",
    "sealed",
    "promoted",
    "completed",
}
DIAGNOSIS_RESULTS = {
    "localized_implementation_defect",
    "plan_defect",
    "test_defect",
    "validation_defect",
    "evaluation_defect",
    "environment_defect",
    "spec_gap",
    "design_defect",
    "blocked_missing_evidence",
    "unresolved",
    "policy_block",
    "human_input_required",
}
SYSTEM_CONTRACT_CHANGES = {
    "architecture_topology",
    "component_responsibility",
    "service_boundary",
    "public_interface",
    "data_ownership",
    "data_lifecycle",
    "migration_behavior",
    "security_boundary",
    "cross_component_workflow",
}
EXTERNAL_CHANGE_FLAGS = {
    "requirements",
    "public_contracts",
    "data_lifecycle",
    "security",
    "permissions",
    "deployment_scope",
    "external_behavior",
}
SENSITIVE_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE),
    re.compile(
        r"\b(?:password|passwd|api[_-]?key|access[_-]?token)\s*[:=]", re.IGNORECASE
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(
        r"https?://(?:localhost|127\.0\.0\.1|[^/\s]*\.(?:internal|local))\b",
        re.IGNORECASE,
    ),
)

RESULT_TO_CLASSIFICATION = {
    "localized_implementation_defect": "IMPLEMENTATION_DEFECT",
    "plan_defect": "PLAN_DEFECT",
    "test_defect": "TEST_DEFECT",
    "validation_defect": "VALIDATION_DEFECT",
    "evaluation_defect": "EVALUATION_DEFECT",
    "environment_defect": "ENVIRONMENT_DEFECT",
    "spec_gap": "SPEC_GAP",
    "design_defect": "DESIGN_DEFECT",
    "blocked_missing_evidence": "UNKNOWN_DEFECT",
    "unresolved": "UNKNOWN_DEFECT",
    "policy_block": "POLICY_BLOCK",
    "human_input_required": "HUMAN_INPUT_REQUIRED",
}

DIRECT_ROUTES = {
    "SPEC_GAP": "sdlc-create-requirements",
    "CONTEXT_GAP": "sdlc-gather-context",
    "DESIGN_DEFECT": "sdlc-create-design",
    "PLAN_DEFECT": "sdlc-create-plan",
    "EXECUTION_PREPARATION_DEFECT": "sdlc-prepare-execution",
    "WORKTREE_CONFLICT": "sdlc-prepare-execution",
    "REPLAN_REQUIRED": "sdlc-create-plan",
    "TEST_DEFECT": "sdlc-tdd",
    "INTEGRATION_CONFLICT": "sdlc-implement-plan",
    "CLEANUP_BLOCKED": None,
    "PROMOTION_BLOCKED": "sdlc-commit",
    "PROMOTION_FAILED": None,
    "WORKFLOW_UPGRADE_REQUIRED": None,
    "VALIDATION_DEFECT": "sdlc-validate-codes",
    "EVALUATION_DEFECT": "sdlc-evaluate",
    "UAT_DEFECT": "sdlc-uat-tests",
    "DOCUMENTATION_DRIFT": "sdlc-update-documents",
    "PR_HEAD_DRIFT": None,
    "ENVIRONMENT_DEFECT": None,
    "POLICY_BLOCK": None,
    "HUMAN_INPUT_REQUIRED": None,
    "UNKNOWN_DEFECT": None,
}
PREPARATION_VALIDATION_OWNERS = frozenset({
    "sdlc-create-requirements", "sdlc-gather-context", "sdlc-create-design",
    "sdlc-auto-steering", "sdlc-create-plan", "sdlc-prepare-execution",
})
REVALIDATION_ROUTES = {
    "requirements": "sdlc-create-requirements",
    "design": "sdlc-create-design",
    "plan": "sdlc-create-plan",
    "execution_preparation": "sdlc-prepare-execution",
    "implementation": "sdlc-implement-plan",
    "validation": "sdlc-validate-codes",
    "tests": "sdlc-unit-tests",
    "evaluation": "sdlc-evaluate",
    "documentation": "sdlc-update-documents",
    "alignment": "align",
    "commit": "sdlc-commit",
}


def _environment_gate_surface(phase: str) -> str | None:
    """Resolve only an existing gate surface or its exact owning skill."""
    if phase in REVALIDATION_ROUTES:
        return phase
    return next(
        (surface for surface, owner in REVALIDATION_ROUTES.items() if owner == phase),
        None,
    )


class RepairControlError(RuntimeError):
    """Fail-closed repair-control error with a stable code."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _bounded_string(value: Any, label: str, *, maximum: int = 2048) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RepairControlError(
            "RECORD_INVALID", f"{label} must be a non-empty string"
        )
    result = value.strip()
    if len(result) > maximum or any(ord(character) < 32 for character in result):
        raise RepairControlError(
            "RECORD_INVALID", f"{label} is not a bounded text field"
        )
    return result


def _string_list(
    value: Any, label: str, *, required: bool = True, maximum: int = 32
) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise RepairControlError("RECORD_INVALID", f"{label} must be a bounded list")
    result = [_bounded_string(item, f"{label} item", maximum=1024) for item in value]
    if required and not result:
        raise RepairControlError("RECORD_INVALID", f"{label} must not be empty")
    return result


def _contains_sensitive(value: Any) -> bool:
    text = json.dumps(value, sort_keys=True, ensure_ascii=True)
    return any(pattern.search(text) for pattern in SENSITIVE_PATTERNS)


def _reject_sensitive(value: Any) -> None:
    if _contains_sensitive(value):
        raise RepairControlError(
            "SECURITY_BLOCKER",
            "structured failure evidence contains sensitive material",
        )


def _now(value: Any) -> str:
    candidate = _bounded_string(value, "created_at", maximum=64)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", candidate) is None:
        raise RepairControlError(
            "RECORD_INVALID",
            "created_at must use YYYY-MM-DDTHH:MM:SSZ (whole-second UTC; no fractions or offsets)",
        )
    return candidate


def _normalize_blocker_field(value: Any, label: str) -> str:
    candidate = _bounded_string(value, label, maximum=128).lower()
    if COMMIT_RE.search(candidate):
        raise RepairControlError(
            "RECORD_INVALID", f"{label} must exclude commit or content hashes"
        )
    candidate = re.sub(r":\d+\b", "", candidate)
    candidate = re.sub(r"\b\d{4}-\d{2}-\d{2}t[^\s|]+", "", candidate)
    candidate = re.sub(
        r"\b(?:request|run|job|attempt)[-_ ]?[0-9a-f]{6,}\b", "", candidate
    )
    candidate = re.sub(r"\s+", "-", candidate).strip("-| ")
    if not candidate:
        raise RepairControlError("RECORD_INVALID", f"{label} has no stable content")
    return candidate


def _feature_id(value: Any) -> str:
    candidate = _bounded_string(value, "execution_id", maximum=32)
    if re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", candidate) is None:
        raise RepairControlError("RECORD_INVALID", "execution_id must match FEAT-NNN")
    return candidate


def _validate_digests(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict) or not value or len(value) > 32:
        raise RepairControlError(
            "RECORD_INVALID", f"{label} must be a non-empty object"
        )
    result: dict[str, str] = {}
    for raw_key, raw_digest in value.items():
        key = _bounded_string(raw_key, f"{label} key", maximum=128)
        digest = _bounded_string(raw_digest, f"{label}.{key}", maximum=72).lower()
        if DIGEST_RE.fullmatch(digest) is None:
            raise RepairControlError(
                "RECORD_INVALID", f"{label}.{key} must be a SHA-256 digest"
            )
        result[key] = digest if digest.startswith("sha256:") else f"sha256:{digest}"
    return result


def _identity_payload(value: dict[str, Any], *derived: str) -> dict[str, Any]:
    excluded = {"created_at", "updated_at", "checkpoint_id", *derived}
    return {key: item for key, item in value.items() if key not in excluded}


def _recurrence_call(operation, *args):
    from types import SimpleNamespace
    import repair_recurrence
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        return getattr(repair_recurrence, operation)(SimpleNamespace(**globals()), *args)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "recurrence evidence is unavailable or malformed") from error


def _initial_tdd_call(operation, *args):
    from types import SimpleNamespace
    import repair_initial_tdd
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        return getattr(repair_initial_tdd, operation)(SimpleNamespace(**globals()), *args)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial TDD continuation evidence is unavailable or malformed") from error


def _initial_setup_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_initial_setup
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        return getattr(repair_initial_setup, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial setup retry evidence is unavailable or malformed") from error


def _stopped_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_stopped
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        return getattr(repair_stopped, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped failure evidence is unavailable or malformed") from error


def _pending_source_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_pending_source
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        return getattr(repair_pending_source, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source evidence is unavailable or malformed") from error


def _authored_source_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_authored_source
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return getattr(repair_authored_source, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ProjectSpecError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source evidence is unavailable or malformed") from error


def _post_source_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_post_source
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return getattr(repair_post_source, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ProjectSpecError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "post-source evidence is unavailable or malformed") from error


def _replanning_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_replanning
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from project_specs_lib.contracts import ProjectSpecError
    from workflow_impact import ObjectiveImpactError
    try:
        return getattr(repair_replanning, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ProjectSpecError, ObjectiveImpactError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replanning evidence is unavailable or malformed") from error


def _current_interruption_call(*args, **kwargs):
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from workflow_current_revalidation import resumption_bridge
    try:
        return resumption_bridge(*args, **kwargs)
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "historical interruption proof is unavailable or malformed") from error


def _prelaunch_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_prelaunch
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from workflow_impact import ObjectiveImpactError
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return getattr(repair_prelaunch, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ObjectiveImpactError, ProjectSpecError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "prelaunch evidence is unavailable or malformed") from error


def _helper_continuation_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_helper_continuation
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from workflow_impact import ObjectiveImpactError
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return getattr(repair_helper_continuation, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ObjectiveImpactError, ProjectSpecError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation is unavailable or malformed") from error


def _initial_plan_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_initial_plan
    try:
        return getattr(repair_initial_plan, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial plan continuation is unavailable or malformed") from error


def _worker_binding_call(operation, *args, **kwargs):
    from types import SimpleNamespace
    import repair_worker_binding
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    from workflow_impact import ObjectiveImpactError
    try:
        return getattr(repair_worker_binding, operation)(SimpleNamespace(**globals()), *args, **kwargs)
    except (WorkflowError, engine.ExecutionError, ObjectiveImpactError) as error:
        raise RepairControlError(error.code, str(error)) from error
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "worker binding correction is unavailable or malformed") from error


def publish_worker_binding_correction(run_dir, execution_id, dispatch_id, review, helper_review):
    return _worker_binding_call("publish", run_dir, execution_id, dispatch_id, review, helper_review)


def _cursor_helper_proof(run_dir, execution_id, cursor):
    reference = cursor.get("helper_continuation")
    if reference is None:
        if "retained_prefix" in cursor:
            raise RepairControlError("STATE_TAMPERED", "retained gates require an immutable continuation")
        return None
    proof = _helper_continuation_call("verify", run_dir, execution_id, reference)
    if (cursor.get("retained_prefix") != proof["retained_prefix"]
            or cursor.get("required") != proof["required"]
            or cursor.get("classification_id") != proof["repair"]["classification_id"]
            or cursor.get("repair_dispatch_id") != proof["repair"]["dispatch_id"]):
        raise RepairControlError("STATE_TAMPERED", "cursor differs from its helper continuation")
    return proof


def _verify_cursor_progress(run_dir, execution_id, cursor):
    """Old receipts keep their own identity; only new receipts use this cursor."""
    proof = _cursor_helper_proof(run_dir, execution_id, cursor)
    retained = len(proof["retained_prefix"]) if proof is not None else 0
    completed = cursor.get("completed_revalidation_ids")
    progress, required = cursor.get("cursor"), cursor.get("required")
    if (not isinstance(completed, list) or len(set(str(item) for item in completed)) != len(completed)
            or type(progress) is not int or not isinstance(required, list)
            or progress != retained + len(completed) or not 0 <= progress <= len(required)):
        raise RepairControlError("STATE_TAMPERED", "revalidation progress is invalid")
    for index, identity in enumerate(completed, start=retained):
        if not isinstance(identity, str) or re.fullmatch(r"[0-9a-f]{64}", identity) is None:
            raise RepairControlError("STATE_TAMPERED", "gate identity is invalid")
        evidence = _read_json(_revalidation_path(run_dir, execution_id, identity))
        if (evidence.get("revalidation_id") != identity
                or _digest(_identity_payload(evidence, "revalidation_id")) != identity
                or evidence.get("cursor_id") != cursor["cursor_id"]
                or evidence.get("surface") != required[index]["surface"]
                or evidence.get("next_recommended_skill") != required[index]["next_recommended_skill"]):
            raise RepairControlError("STATE_TAMPERED", "gate evidence changed")
    return proof


def build_failure_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize and identify one immutable SDLC gate failure."""

    if payload.get("schema") != FAILURE_EVENT_SCHEMA:
        raise RepairControlError("RECORD_INVALID", "failure event schema is invalid")
    execution_id = _feature_id(payload.get("execution_id"))
    phase = _bounded_string(payload.get("phase"), "phase", maximum=64)
    criterion_id = _bounded_string(
        payload.get("criterion_id"), "criterion_id", maximum=128
    )
    integration_commit = _bounded_string(
        payload.get("integration_commit"), "integration_commit", maximum=64
    ).lower()
    if COMMIT_RE.fullmatch(integration_commit) is None:
        raise RepairControlError(
            "RECORD_INVALID", "integration_commit must be a full Git object ID"
        )
    cause_status = _bounded_string(
        payload.get("cause_status"), "cause_status", maximum=32
    )
    if cause_status not in CAUSE_STATUSES:
        raise RepairControlError("RECORD_INVALID", "cause_status is unsupported")
    proposed = payload.get("proposed_classification")
    if proposed is not None:
        proposed = _bounded_string(
            proposed, "proposed_classification", maximum=64
        ).upper()
        if proposed not in CLASSIFICATIONS:
            raise RepairControlError(
                "RECORD_INVALID", "proposed_classification is unsupported"
            )
    component = _normalize_blocker_field(payload.get("component"), "component")
    operation = _normalize_blocker_field(payload.get("operation"), "operation")
    error_class = _normalize_blocker_field(payload.get("error_class"), "error_class")
    source_boundary = _normalize_blocker_field(
        payload.get("source_boundary"), "source_boundary"
    )
    blocker_key = "|".join((component, operation, error_class, source_boundary))
    result = {
        "schema": FAILURE_EVENT_SCHEMA,
        "execution_id": execution_id,
        "phase": phase,
        "criterion_id": criterion_id,
        "expected": _bounded_string(payload.get("expected"), "expected"),
        "observed": _bounded_string(payload.get("observed"), "observed"),
        "evidence_digests": _validate_digests(
            payload.get("evidence_digests"), "evidence_digests"
        ),
        "reproduction": _bounded_string(payload.get("reproduction"), "reproduction"),
        "integration_commit": integration_commit,
        "fingerprints": _validate_digests(payload.get("fingerprints"), "fingerprints"),
        "component": component,
        "operation": operation,
        "error_class": error_class,
        "source_boundary": source_boundary,
        "blocker_key": blocker_key,
        "cause_status": cause_status,
        "proposed_classification": proposed,
        "execution_lifecycle": _bounded_string(
            payload.get("execution_lifecycle", "unprepared"),
            "execution_lifecycle",
            maximum=32,
        ),
        "independent_blocker_evidence": (
            _bounded_string(
                payload["independent_blocker_evidence"],
                "independent_blocker_evidence",
                maximum=1024,
            )
            if payload.get("independent_blocker_evidence")
            else None
        ),
        "design_gate": payload.get("design_gate"),
        "created_at": _now(payload.get("created_at")),
    }
    if result["execution_lifecycle"] not in EXECUTION_LIFECYCLES:
        raise RepairControlError("RECORD_INVALID", "execution_lifecycle is unsupported")
    if {"helper_qualification", "helper_delta"} & result["evidence_digests"].keys():
        if (not {"helper_qualification", "helper_delta", "worker_result"} <= result["evidence_digests"].keys()
                or result["execution_lifecycle"] != "active_task" or proposed != "VALIDATION_DEFECT"):
            raise RepairControlError("RECORD_INVALID", "helper observation requires exact stopped-worker validation context")
    if "recurrence" in payload:
        result["recurrence"] = _recurrence_call("reference", payload["recurrence"])
        result["blocker_key"] = result["recurrence"]["blocker_key"]
        if (result["execution_lifecycle"] != "active_task" or proposed != "VALIDATION_DEFECT"
                or not {"worker_result", "recurrence_review", "stopped_context"} <= result["evidence_digests"].keys()
                or {"helper_qualification", "helper_delta"} & result["evidence_digests"].keys()):
            raise RepairControlError("RECORD_INVALID", "recurrence requires its typed stopped validation context")
    if "initial_tdd_continuation" in payload:
        result["initial_tdd_continuation"] = _initial_tdd_call("reference", payload["initial_tdd_continuation"])
        result["blocker_key"] = result["initial_tdd_continuation"]["blocker_key"]
        if (result["execution_lifecycle"] != "prepared" or result["phase"] != "sdlc-tdd"
                or proposed != "VALIDATION_DEFECT" or result["cause_status"] != "proven"
                or not {"initial_tdd_review", "initial_tdd_context"} <= result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "pending_source", "authored_source", "post_source", "replanning", "prelaunch"} & payload.keys()
                or {"worker_result", "helper_qualification", "helper_delta", "stopped_context"} & result["evidence_digests"].keys()):
            raise RepairControlError("RECORD_INVALID", "initial TDD continuation requires its exact prepared context")
    if "stopped_failure" in payload:
        result["stopped_failure"] = _stopped_call("reference", payload["stopped_failure"])
        kind = result["stopped_failure"]["kind"]
        expected = "TEST_DEFECT" if kind == "candidate-test" else "VALIDATION_DEFECT"
        if (result["execution_lifecycle"] != "active_task" or proposed != expected
                or not {"worker_result", "stopped_context"} <= result["evidence_digests"].keys()
                or {"helper_qualification", "helper_delta", "recurrence_review"} & result["evidence_digests"].keys()
                or "recurrence" in payload
                or ("candidate_test" in result["evidence_digests"]) != (kind == "candidate-test")):
            raise RepairControlError("RECORD_INVALID", "stopped failure requires its exact typed worker context")
    if "prelaunch" in payload:
        result["prelaunch"] = _prelaunch_call("reference", payload["prelaunch"])
        if (result["execution_lifecycle"] != "prelaunch" or proposed != "VALIDATION_DEFECT"
                or result["phase"] != "sdlc-implement-plan" or result["operation"] != "arm-task"
                or not {"prelaunch_context", "prelaunch_finding", "prelaunch_review"} <= result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "pending_source", "authored_source", "post_source", "replanning"} & payload.keys()
                or {"worker_result", "helper_delta", "helper_qualification"} & result["evidence_digests"].keys()):
            raise RepairControlError("RECORD_INVALID", "prelaunch requires its typed unarmed source context")
    if "replanning" in payload:
        result["replanning"] = _replanning_call("reference", payload["replanning"])
        expected = "PLAN_DEFECT" if result["replanning"]["kind"] == "plan" else "VALIDATION_DEFECT"
        if (result["execution_lifecycle"] != "revision_replanning" or proposed != expected
                or result["phase"] != "sdlc-create-plan"
                or result["operation"] not in {"replan-future", "resource-scopes-verify", "markdownlint-plan-draft"}
                or not {"replan_context", "replan_observation"} <= result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "pending_source", "authored_source", "post_source"} & payload.keys()
                or {"worker_result", "helper_delta", "helper_qualification"} & result["evidence_digests"].keys()):
            raise RepairControlError("RECORD_INVALID", "replanning requires typed sealed revision evidence")
    if "post_source" in payload:
        result["post_source"] = _post_source_call("reference", payload["post_source"])
        expected_operation = ("capture-post-source-failure" if result["post_source"]["kind"] == "owner-gap"
                              else "steering-inputs")
        if (result["execution_lifecycle"] != "post_source_revision" or proposed != "VALIDATION_DEFECT"
                or result["phase"] != "sdlc-auto-steering" or result["operation"] != expected_operation
                or not {"post_source_context", "steering_observation"} <= result["evidence_digests"].keys()
                or {"worker_result", "helper_qualification", "helper_delta", "recurrence_review", "stopped_context",
                    "pending_source_context", "draft_observation", "authored_source_context"} & result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "pending_source", "authored_source"} & payload.keys()):
            raise RepairControlError("RECORD_INVALID", "post-source requires its exact typed diagnostic context")
    if "authored_source" in payload:
        result["authored_source"] = _authored_source_call("reference", payload["authored_source"])
        if (result["execution_lifecycle"] != "source_revision_pending" or proposed != "VALIDATION_DEFECT"
                or result["phase"] != "sdlc-validate-codes"
                or not {"authored_source_context", "source_validation"} <= result["evidence_digests"].keys()
                or {"worker_result", "helper_qualification", "helper_delta", "recurrence_review", "stopped_context",
                    "pending_source_context", "draft_observation"} & result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "pending_source"} & payload.keys()):
            raise RepairControlError("RECORD_INVALID", "authored source requires its exact typed amendment context")
    if "pending_source" in payload:
        result["pending_source"] = _pending_source_call("reference", payload["pending_source"])
        kind = result["pending_source"]["kind"]
        phase = "sdlc-create-design" if kind == "draft-format" else "sdlc-validate-codes"
        if (result["execution_lifecycle"] != "source_revision_pending" or proposed != "VALIDATION_DEFECT"
                or result["phase"] != phase
                or not {"pending_source_context", "draft_observation"} <= result["evidence_digests"].keys()
                or {"worker_result", "helper_qualification", "helper_delta", "recurrence_review", "stopped_context"}
                & result["evidence_digests"].keys()
                or {"recurrence", "stopped_failure", "authored_source"} & payload.keys()):
            raise RepairControlError("RECORD_INVALID", "pending source requires its exact typed draft context")
    _reject_sensitive(result)
    result["event_id"] = _digest(_identity_payload(result, "event_id", "blocker_key"))
    return result


def _validate_design_gate(
    value: Any, *, require_human_approval_id: bool = True
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED", "design_gate must be a structured object"
        )
    required_true = (
        "requirements_stable",
        "evaluator_valid",
        "environment_valid",
        "reproducible",
    )
    for field in required_true:
        if value.get(field) is not True:
            raise RepairControlError(
                "DESIGN_ADMISSION_DENIED", f"design_gate.{field} must be true"
            )
    changes = _string_list(
        value.get("system_contract_changes"), "system_contract_changes"
    )
    unknown = sorted(set(changes) - SYSTEM_CONTRACT_CHANGES)
    if unknown:
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED",
            f"unsupported system-contract changes: {', '.join(unknown)}",
        )
    result: dict[str, Any] = {
        **{field: True for field in required_true},
        "system_contract_changes": changes,
        "violated_design_contract": _bounded_string(
            value.get("violated_design_contract"), "violated_design_contract"
        ),
        "localized_repair_insufficient_evidence": _string_list(
            value.get("localized_repair_insufficient_evidence"),
            "localized_repair_insufficient_evidence",
        ),
        "affected_features": _string_list(
            value.get("affected_features"), "affected_features"
        ),
        "invalidation_scope": _string_list(
            value.get("invalidation_scope"), "invalidation_scope"
        ),
        "estimated_work": _bounded_string(
            value.get("estimated_work"), "estimated_work", maximum=512
        ),
        "rollback_path": _bounded_string(value.get("rollback_path"), "rollback_path"),
        "external_change_flags": value.get("external_change_flags", {}),
        "human_approval_id": value.get("human_approval_id"),
    }
    if any(FEATURE_RE.fullmatch(item) is None for item in result["affected_features"]):
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED", "affected_features contains an invalid FEAT ID"
        )
    flags = result["external_change_flags"]
    if (
        not isinstance(flags, dict)
        or set(flags) != EXTERNAL_CHANGE_FLAGS
        or any(not isinstance(item, bool) for item in flags.values())
    ):
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED",
            "external_change_flags must explicitly cover every approval boundary",
        )
    broader = any(flags.values())
    if broader:
        if require_human_approval_id:
            result["human_approval_id"] = _bounded_string(
                result["human_approval_id"], "human_approval_id", maximum=256
            )
        elif result["human_approval_id"] is not None:
            raise RepairControlError(
                "DESIGN_ADMISSION_DENIED",
                "approval draft must not predeclare human_approval_id",
            )
        result["approval_mode"] = "human"
    else:
        if result["human_approval_id"] is not None:
            result["human_approval_id"] = _bounded_string(
                result["human_approval_id"], "human_approval_id", maximum=256
            )
        result["approval_mode"] = "automatic_internal_reconsideration"
    return result


def build_diagnosis(payload: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    """Validate one troubleshooting handoff against its immutable failure."""

    if payload.get("schema") != DIAGNOSIS_SCHEMA:
        raise RepairControlError("DIAGNOSIS_INVALID", "diagnosis schema is invalid")
    if _feature_id(payload.get("execution_id")) != event["execution_id"]:
        raise RepairControlError(
            "DIAGNOSIS_INVALID", "diagnosis feature does not match"
        )
    if payload.get("event_id") != event["event_id"]:
        raise RepairControlError("DIAGNOSIS_INVALID", "diagnosis event does not match")
    if payload.get("blocker_key") != event["blocker_key"]:
        raise RepairControlError(
            "DIAGNOSIS_INVALID", "diagnosis blocker does not match"
        )
    result_name = _bounded_string(payload.get("result"), "result", maximum=64)
    if result_name not in DIAGNOSIS_RESULTS:
        raise RepairControlError("DIAGNOSIS_INVALID", "diagnosis result is unsupported")
    confidence = _bounded_string(payload.get("confidence"), "confidence", maximum=32)
    if confidence not in CONFIDENCE:
        raise RepairControlError(
            "DIAGNOSIS_INVALID", "diagnosis confidence is unsupported"
        )
    authorizes_change = result_name not in {
        "blocked_missing_evidence",
        "unresolved",
        "environment_defect",
        "policy_block",
        "human_input_required",
    }
    if authorizes_change and confidence not in {"proven", "high_confidence"}:
        raise RepairControlError(
            "DIAGNOSIS_INCOMPLETE",
            "probable or unknown diagnosis cannot authorize repair or redesign",
        )
    diagnosis = {
        "schema": DIAGNOSIS_SCHEMA,
        "execution_id": event["execution_id"],
        "event_id": event["event_id"],
        "blocker_key": event["blocker_key"],
        "result": result_name,
        "confidence": confidence,
        "expected": _bounded_string(
            payload.get("expected", event["expected"]), "expected"
        ),
        "observed": _bounded_string(
            payload.get("observed", event["observed"]), "observed"
        ),
        "earliest_divergence": payload.get("earliest_divergence"),
        "violated_invariant": payload.get("violated_invariant"),
        "causal_chain": payload.get("causal_chain", []),
        "bounded_repair_target": payload.get("bounded_repair_target"),
        "counterfactual": payload.get("counterfactual"),
        "alternatives_eliminated": payload.get("alternatives_eliminated", []),
        "affected_files": payload.get("affected_files", []),
        "regression_oracle": payload.get("regression_oracle"),
        "required_regression_test": payload.get("required_regression_test"),
        "evidence_references": payload.get("evidence_references", []),
        "constraints": payload.get("constraints", []),
        "design_gate": payload.get("design_gate"),
        "created_at": _now(payload.get("created_at")),
    }
    if result_name in {
        "localized_implementation_defect",
        "plan_defect",
        "test_defect",
        "validation_defect",
        "evaluation_defect",
        "spec_gap",
        "design_defect",
    }:
        divergence = diagnosis["earliest_divergence"]
        if not isinstance(divergence, dict):
            raise RepairControlError(
                "DIAGNOSIS_INCOMPLETE", "earliest_divergence must be structured"
            )
        diagnosis["earliest_divergence"] = {
            field: _bounded_string(
                divergence.get(field), f"earliest_divergence.{field}"
            )
            for field in ("component", "operation", "source_boundary")
        }
        diagnosis["violated_invariant"] = _bounded_string(
            diagnosis["violated_invariant"], "violated_invariant"
        )
        diagnosis["causal_chain"] = _string_list(
            diagnosis["causal_chain"], "causal_chain"
        )
        diagnosis["counterfactual"] = _bounded_string(
            diagnosis["counterfactual"], "counterfactual"
        )
        diagnosis["alternatives_eliminated"] = _string_list(
            diagnosis["alternatives_eliminated"], "alternatives_eliminated"
        )
        diagnosis["regression_oracle"] = _bounded_string(
            diagnosis["regression_oracle"], "regression_oracle"
        )
        diagnosis["evidence_references"] = _string_list(
            diagnosis["evidence_references"], "evidence_references"
        )
        diagnosis["constraints"] = _string_list(diagnosis["constraints"], "constraints")
    if result_name in {"localized_implementation_defect", "validation_defect", "plan_defect"}:
        diagnosis["bounded_repair_target"] = _bounded_string(
            diagnosis["bounded_repair_target"], "bounded_repair_target"
        )
        diagnosis["affected_files"] = _string_list(
            diagnosis["affected_files"], "affected_files"
        )
        diagnosis["required_regression_test"] = _bounded_string(
            diagnosis["required_regression_test"], "required_regression_test"
        )
    if result_name == "design_defect":
        diagnosis["design_gate"] = _validate_design_gate(diagnosis["design_gate"])
    _reject_sensitive(diagnosis)
    diagnosis["diagnosis_id"] = _digest(_identity_payload(diagnosis, "diagnosis_id"))
    return diagnosis


def _approval_gate(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "approval design_gate must be an object"
        )
    draft = dict(value)
    draft["human_approval_id"] = None
    return _validate_design_gate(draft, require_human_approval_id=False)


def _design_gate_digest(value: Any) -> str:
    return _digest(_approval_gate(value))


def build_design_approval(
    payload: dict[str, Any], event: dict[str, Any]
) -> dict[str, Any]:
    if payload.get("schema") != DESIGN_APPROVAL_SCHEMA:
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "design approval schema is invalid"
        )
    execution_id = _feature_id(payload.get("execution_id"))
    if (
        execution_id != event["execution_id"]
        or payload.get("event_id") != event["event_id"]
    ):
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "design approval failure identity changed"
        )
    gate = _approval_gate(payload.get("design_gate"))
    if not any(gate["external_change_flags"].values()):
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID",
            "human approval is only valid for a broader design change",
        )
    if payload.get("decision") != "approved":
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "design approval decision must be approved"
        )
    approval = {
        "schema": DESIGN_APPROVAL_SCHEMA,
        "execution_id": execution_id,
        "event_id": event["event_id"],
        "blocker_key": event["blocker_key"],
        "decision": "approved",
        "design_gate": gate,
        "design_gate_digest": _design_gate_digest(gate),
        "approver": _bounded_string(payload.get("approver"), "approver", maximum=256),
        "approval_evidence_reference": _bounded_string(
            payload.get("approval_evidence_reference"),
            "approval_evidence_reference",
            maximum=1024,
        ),
        "approval_evidence_digest": _bounded_string(
            payload.get("approval_evidence_digest"),
            "approval_evidence_digest",
            maximum=80,
        ),
        "approval_statement": _bounded_string(
            payload.get("approval_statement"),
            "approval_statement",
            maximum=512,
        ),
        "approved_at": _now(payload.get("approved_at")),
    }
    if DIGEST_RE.fullmatch(approval["approval_evidence_digest"]) is None:
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID",
            "approval evidence digest must be SHA-256",
        )
    _reject_sensitive(approval)
    approval["approval_id"] = _digest(_identity_payload(approval, "approval_id"))
    return approval


def _repair_root(run_dir: Path, execution_id: str) -> Path:
    candidate = run_dir.expanduser().absolute()
    if candidate.is_symlink():
        raise RepairControlError(
            "STATE_INVALID", "repair-control run directory is symlinked"
        )
    return candidate.resolve() / "repairs" / execution_id


def _control_path(run_dir: Path, execution_id: str) -> Path:
    return _repair_root(run_dir, execution_id) / "repair-control.json"


def _event_path(run_dir: Path, execution_id: str, event_id: str) -> Path:
    return _repair_root(run_dir, execution_id) / "events" / f"{event_id}.json"


def _diagnosis_path(run_dir: Path, execution_id: str, diagnosis_id: str) -> Path:
    return _repair_root(run_dir, execution_id) / "diagnoses" / f"{diagnosis_id}.json"


def _classification_path(
    run_dir: Path, execution_id: str, classification_id: str
) -> Path:
    return (
        _repair_root(run_dir, execution_id)
        / "classifications"
        / f"{classification_id}.json"
    )


def _approval_path(run_dir: Path, execution_id: str, approval_id: str) -> Path:
    return _repair_root(run_dir, execution_id) / "approvals" / f"{approval_id}.json"


def _revalidation_path(run_dir: Path, execution_id: str, revalidation_id: str) -> Path:
    return (
        _repair_root(run_dir, execution_id) / "revalidations" / f"{revalidation_id}.json"
    )


def _journal_path(run_dir: Path, execution_id: str) -> Path:
    return _repair_root(run_dir, execution_id) / "repair-journal.jsonl"


def _reject_unsafe_target(path: Path) -> None:
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise RepairControlError(
                "STATE_INVALID", "repair-control path is symlinked"
            )
        if candidate.name in {"repairs", "evidence"}:
            return
    raise RepairControlError(
        "STATE_INVALID", "repair-control path is outside a private state subtree"
    )


@contextmanager
def _transition_lock(run_dir: Path, execution_id: str):
    _workflow_engine()
    from workflow_unresolved_recovery import frozen, diagnostic_operation
    if frozen(run_dir, execution_id) and not diagnostic_operation(run_dir, execution_id):
        raise RepairControlError("EXECUTION_DEFERRED", "deferred execution is frozen for unresolved review")
    root = _repair_root(run_dir, _feature_id(execution_id))
    _reject_unsafe_target(root)
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o700)
    path = root / ".repair-control.lock"
    _reject_unsafe_target(path)
    try:
        descriptor = os.open(
            path,
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
    except OSError as exc:
        raise RepairControlError(
            "STATE_INVALID", "repair-control transition lock is unsafe"
        ) from exc
    os.fchmod(descriptor, 0o600)
    deadline = time.monotonic() + 10
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RepairControlError(
                        "STATE_BUSY", "repair-control transition lock is busy"
                    )
                time.sleep(0.05)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _bounded_record(value: dict[str, Any]) -> bytes:
    encoded = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(encoded) > MAX_REPAIR_RECORD_BYTES:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "repair record exceeds bounded private storage")
    return encoded


def _write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    encoded = _bounded_record(value)
    _reject_unsafe_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _read_json(path: Path) -> dict[str, Any]:
    _reject_unsafe_target(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepairControlError("STATE_INVALID", f"cannot read {path.name}") from exc
    if not isinstance(value, dict):
        raise RepairControlError("STATE_INVALID", f"{path.name} is not an object")
    return value


def _append_journal(
    run_dir: Path, execution_id: str, event: str, transition_id: str, **details: Any
) -> None:
    path = _journal_path(run_dir, execution_id)
    _reject_unsafe_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    record = {
        "schema": REPAIR_JOURNAL_SCHEMA,
        "event": event,
        "transition_id": transition_id,
        **details,
    }
    _reject_sensitive(record)
    if path.exists():
        try:
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                existing = json.loads(raw_line)
                if (
                    existing.get("event") == event
                    and existing.get("transition_id") == transition_id
                ):
                    if existing != record:
                        raise RepairControlError(
                            "STATE_TAMPERED",
                            "repair journal transition content changed",
                        )
                    return
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise RepairControlError(
                "STATE_INVALID", "repair journal is unreadable or malformed"
            ) from exc
    try:
        descriptor = os.open(
            path,
            os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
    except OSError as exc:
        raise RepairControlError(
            "STATE_INVALID", "repair journal path is unsafe"
        ) from exc
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _continuation():
    _workflow_engine()
    import workflow_continuation
    return workflow_continuation


def _issue_count(run_dir, execution_id, blocker_key):
    from types import SimpleNamespace
    owner = SimpleNamespace(_read_json=_read_json, _digest=_digest)
    history = _continuation().issue_history(run_dir, execution_id, blocker_key, owner)
    return max((len(items) for items in history.values()), default=0)


def _issue_attempts(run_dir, execution_id, blocker_key):
    from types import SimpleNamespace
    history = _continuation().issue_history(run_dir, execution_id, blocker_key,
        SimpleNamespace(_read_json=_read_json, _digest=_digest))
    records = []
    for identity in sorted({item for values in history.values() for item in values}):
        execution, dispatch = identity.split(":", 1)
        record = _read_json(_repair_root(run_dir, execution) / "dispatches" / (dispatch + ".json"))
        classification = _load_classification(run_dir, execution, record["classification_id"])
        if record.get("diagnosis_id") != classification.get("diagnosis_id"):
            raise RepairControlError("STATE_TAMPERED", "historical issue diagnosis changed")
        completion = _repair_root(run_dir, execution) / "completions" / (dispatch + ".json")
        if completion.exists():
            saved = _read_json(completion)
            if (saved.get("schema") != "agentic-sdlc/repair-completion-v1"
                    or saved.get("dispatch_id") != dispatch or saved.get("execution_id") != execution
                    or saved.get("result") not in {"succeeded", "failed_same_blocker", "failed_verification"}
                    or (saved.get("result") == "failed_verification" and not isinstance(saved.get("qualification"), dict))
                    or saved.get("sha256") != _digest({k: v for k, v in saved.items() if k != "sha256"})):
                raise RepairControlError("STATE_TAMPERED", "historical repair completion changed")
            record["result"] = saved["result"]
        records.append(record)
    return records


def _time_exhausted(blocker, delta=0):
    return (blocker["time_limit_seconds"] is not None
            and blocker["active_seconds"] + delta >= blocker["time_limit_seconds"])


def _queue_exhausted(run_dir, execution_id, control):
    return _continuation().record_issue(run_dir, execution_id, control)


def _new_blocker(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "blocker_key": event["blocker_key"],
        "tranche": 1,
        "started_at": event["created_at"],
        "active_seconds": 0,
        "attempt_limit": _continuation().REPAIR_ATTEMPTS_PER_ISSUE,
        "localized_limit": _continuation().REPAIR_ATTEMPTS_PER_ISSUE,
        "design_limit": _continuation().REPAIR_ATTEMPTS_PER_ISSUE,
        "time_limit_seconds": None,
        "localized_attempts": 0,
        "design_attempts": 0,
        "total_attempts": 0,
        "attempts": [],
        "experiments": [],
        "low_information_experiments": 0,
        "model_rebuild_required": False,
        "design_remediated": False,
        "status": "active",
        "stop_trigger": None,
    }


def _new_control(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": REPAIR_CONTROL_SCHEMA,
        "execution_id": event["execution_id"],
        "active_blocker": _new_blocker(event),
        "previous_blockers": [],
        "suspended_repairs": [],
        "resumptions": {},
        "feature_dispatches": 0,
        "feature_dispatch_limit": None,
        "repair_policy": _continuation().REPAIR_POLICY_ID,
        "route_history": [],
        "invalidations": [],
        "current_event_id": event["event_id"],
        "current_diagnosis_id": None,
        "current_classification_id": None,
        "revalidation": None,
        "status": "active",
        "updated_at": event["created_at"],
    }


def _load_control(run_dir: Path, execution_id: str) -> dict[str, Any]:
    control = _read_json(_control_path(run_dir, execution_id))
    if control.get("repair_policy") != _continuation().REPAIR_POLICY_ID:
        raise RepairControlError("WORKFLOW_UPGRADE_REQUIRED", "adopt the current issue repair policy without resetting history")
    if control.get("feature_dispatch_limit") is not None:
        raise RepairControlError("STATE_TAMPERED", "feature-wide repair ceilings are not current policy")
    if (
        control.get("schema") != REPAIR_CONTROL_SCHEMA
        or control.get("execution_id") != execution_id
        or not isinstance(control.get("active_blocker"), dict)
        or not isinstance(control.get("suspended_repairs"), list)
        or len(control["suspended_repairs"]) > MAX_SUSPENDED_REPAIRS
        or any(not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{64}", item) is None
               for item in control["suspended_repairs"])
        or len(set(control["suspended_repairs"])) != len(control["suspended_repairs"])
        or not isinstance(control.get("resumptions"), dict)
        or any(not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{64}", item) is None
               for pair in control["resumptions"].items() for item in pair)
    ):
        raise RepairControlError("STATE_INVALID", "repair control schema is invalid")
    diagnosis_id = control.get("current_diagnosis_id")
    if type(control["active_blocker"].get("active_seconds")) is not int or control["active_blocker"]["active_seconds"] < 0:
        raise RepairControlError("STATE_TAMPERED", "active diagnostic time must be nonnegative")
    if diagnosis_id is not None:
        event = _load_event(run_dir, execution_id, control.get("current_event_id"))
        if event["blocker_key"] != control["active_blocker"].get("blocker_key"):
            raise RepairControlError("STATE_INVALID", "active diagnosis blocker is invalid")
        _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
    for identity in control["suspended_repairs"]:
        _load_suspension(run_dir, execution_id, identity)
    for dispatch_id, identity in control["resumptions"].items():
        resumed = _load_resumption(run_dir, execution_id, identity)
        if resumed["completed_attempt"]["dispatch_id"] != dispatch_id:
            raise RepairControlError("STATE_TAMPERED", "resumption dispatch changed")
        continuation = resumed.get("source_continuation")
        if continuation is not None and any(item not in control["invalidations"] for item in continuation["invalidations"]):
            raise RepairControlError("STATE_TAMPERED", "source continuation lost an inherited invalidation")
    cursor = control.get("revalidation")
    if isinstance(cursor, dict) and ("helper_continuation" in cursor or "retained_prefix" in cursor):
        proof = _verify_cursor_progress(run_dir, execution_id, cursor)
        if proof is not None and any(row not in control["invalidations"] for row in proof["invalidations"]):
            raise RepairControlError("STATE_TAMPERED", "helper continuation lost an inherited invalidation")
    return control


def _store_immutable(path: Path, value: dict[str, Any], label: str) -> bool:
    if path.exists() or path.is_symlink():
        existing = _read_json(path)
        if existing != value:
            raise RepairControlError("STATE_TAMPERED", f"{label} content changed")
        return False
    _write_json_atomic(path, value)
    return True


def _archive_active_blocker(control: dict[str, Any]) -> None:
    blocker = control["active_blocker"]
    control["previous_blockers"].append(
        {
            "blocker_key": blocker["blocker_key"],
            "status": blocker["status"],
            "total_attempts": blocker["total_attempts"],
            "active_seconds": blocker["active_seconds"],
            "stop_trigger": blocker["stop_trigger"],
        }
    )


def _pending_repair(run_dir: Path, execution_id: str, context: dict) -> tuple[dict, dict]:
    classification = _load_classification(run_dir, execution_id, context["current_classification_id"])
    event = _load_event(run_dir, execution_id, context["current_event_id"])
    blocker = context["active_blocker"]
    pending = [item for item in blocker["attempts"] if item.get("result") is None]
    if (context["status"] != "remediating" or blocker["status"] != "remediating"
            or classification["status"] != "routed" or len(pending) != 1
            or classification["event_id"] != event["event_id"]
            or classification["blocker_key"] != blocker["blocker_key"]
            or event["blocker_key"] != blocker["blocker_key"]
            or classification.get("diagnosis_id") != context["current_diagnosis_id"]
            or blocker["stop_trigger"] is not None
            or not 0 < blocker["total_attempts"] <= blocker["attempt_limit"]
            or blocker["localized_attempts"] > blocker["localized_limit"]
            or blocker["design_attempts"] > blocker["design_limit"]
            or _time_exhausted(blocker)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending repair context is invalid")
    attempt = pending[0]
    if re.fullmatch(r"[0-9a-f]{64}", str(attempt.get("dispatch_id"))) is None:
        raise RepairControlError("STATE_TAMPERED", "pending dispatch identity is invalid")
    path = _repair_root(run_dir, execution_id) / "dispatches" / f"{attempt['dispatch_id']}.json"
    receipt = _read_json(path)
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (receipt != attempt or _digest(identity) != attempt["dispatch_id"]
            or attempt["classification_id"] != classification["classification_id"]
            or attempt["event_id"] != event["event_id"]
            or attempt["status"] != "dispatched"):
        raise RepairControlError("STATE_TAMPERED", "pending dispatch authority changed")
    return classification, attempt


def _load_suspension(run_dir: Path, execution_id: str, identity: str) -> dict:
    value = _read_json(_repair_root(run_dir, execution_id) / "suspended" / f"{identity}.json")
    if (value.get("schema") != "agentic-sdlc/suspended-repair-v1"
            or value.get("execution_id") != execution_id
            or _digest(value) != identity):
        raise RepairControlError("STATE_TAMPERED", "suspended repair identity changed")
    _pending_repair(run_dir, execution_id, value["context"])
    _validated_invalidations(run_dir, execution_id, value["invalidations"])
    return value


def _load_resumption(run_dir: Path, execution_id: str, identity: str) -> dict:
    value = _read_json(_repair_root(run_dir, execution_id) / "resumptions" / f"{identity}.json")
    if (value.get("schema") != "agentic-sdlc/repair-resumption-v1"
            or value.get("execution_id") != execution_id or _digest(value) != identity):
        raise RepairControlError("STATE_TAMPERED", "repair resumption identity changed")
    parent = _load_suspension(run_dir, execution_id, value["suspension_id"])
    attempt = value["completed_attempt"]
    context = value["completed_context"]
    classification = _load_classification(run_dir, execution_id, context["current_classification_id"])
    dispatch = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{attempt['dispatch_id']}.json")
    if (attempt.get("result") != "succeeded" or attempt.get("status") != "completed"
            or dispatch != {**attempt, "status": "dispatched", "result": None, "verification_reference": None}
            or attempt["classification_id"] != classification["classification_id"]
            or attempt not in context["active_blocker"]["attempts"]
            or parent["dispatch_id"] != value["parent_dispatch_id"]):
        raise RepairControlError("STATE_TAMPERED", "resumption completion authority changed")
    invalidations = _validated_invalidations(run_dir, execution_id, value["invalidations"])
    parent_classification, parent_attempt = _pending_repair(run_dir, execution_id, parent["context"])
    interrupted = _load_event(run_dir, execution_id, parent["interruption_event_id"])
    if interrupted["blocker_key"] != context["active_blocker"]["blocker_key"]:
        event = _load_event(run_dir, execution_id, context["current_event_id"])
        if event.get("replanning"):
            if value.get("current_interruption") is not None or value.get("replan_interruption") != _replanning_call(
                "resumption_bridge", run_dir, event, parent, interrupted,
                admitted=value.get("replan_interruption"), count=value["feature_dispatches"]):
                raise RepairControlError("STATE_TAMPERED", "resumption interruption proof changed")
        elif (value.get("replan_interruption") is not None or value.get("current_interruption") is None
              or value["current_interruption"] != _current_interruption_call(
                  run_dir, event, parent, interrupted, attempt["dispatch_id"], admitted=value["current_interruption"])):
            raise RepairControlError("STATE_TAMPERED", "resumption interruption proof changed")
    elif value.get("replan_interruption") is not None or value.get("current_interruption") is not None:
        raise RepairControlError("STATE_TAMPERED", "resumption has an unrelated interruption proof")
    _source_invalidation_continuation(
        run_dir, execution_id, parent_attempt["dispatch_id"], parent_classification, invalidations,
        admitted=value.get("source_continuation"), historical=True,
    )
    cursor = context.get("revalidation")
    if isinstance(cursor, dict) and cursor.get("source_continuation") is not None:
        _verify_revalidation_authority(run_dir, {**context, "execution_id": execution_id,
                                               "invalidations": invalidations}, cursor, require_current_gate=False)
    pin = _completed_pin_qualification(run_dir, execution_id, attempt["dispatch_id"], attempt["verification_reference"],
        {"resumptions": {attempt["dispatch_id"]: identity}, "active_blocker": context["active_blocker"]})
    if value.get("completed_test_pin_qualification") != pin:
        raise RepairControlError("STATE_TAMPERED", "resumption pin qualification changed")
    return value


def _prepare_suspension(run_dir: Path, control: dict, event: dict) -> dict | None:
    if control["status"] != "remediating":
        return None
    _classification, attempt = _pending_repair(run_dir, event["execution_id"], control)
    if len(control["suspended_repairs"]) >= MAX_SUSPENDED_REPAIRS:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "suspended repair depth exceeded")
    value = {
        "schema": "agentic-sdlc/suspended-repair-v1", "execution_id": event["execution_id"],
        "interruption_event_id": event["event_id"], "dispatch_id": attempt["dispatch_id"],
        "feature_dispatches": control["feature_dispatches"],
        "context": {key: control[key] for key in REPAIR_CONTEXT_FIELDS},
        "invalidations": control["invalidations"],
    }
    _bounded_record(value)
    # Deny capacity before the first event/frame write. Account for the exact
    # upcoming active projection, including the new reference and event text.
    projected = copy.deepcopy(control)
    projected["suspended_repairs"].append(_digest(value))
    projected.update(active_blocker=_new_blocker(event), status="active",
                     current_event_id=event["event_id"], current_diagnosis_id=None,
                     current_classification_id=None, revalidation=None, updated_at=event["created_at"])
    _bounded_record(projected)
    return value


def _suspend_pending_repair(run_dir: Path, control: dict, event: dict) -> bool:
    value = _prepare_suspension(run_dir, control, event)
    if value is None:
        return False
    identity = _digest(value)
    _store_immutable(_repair_root(run_dir, event["execution_id"]) / "suspended" / f"{identity}.json",
                     value, "suspended repair")
    control["suspended_repairs"].append(identity)
    return True


def _resumption_projection(run_dir: Path, control: dict, attempt: dict, active_seconds_delta: int,
                           *, initial_continuation=None, pin_qualification=None):
    """Build the exact immutable resumption and restored control without writes."""
    if not control["suspended_repairs"]:
        return None
    execution_id = control["execution_id"]
    identity = control["suspended_repairs"][-1]
    parent = _load_suspension(run_dir, execution_id, identity)
    classification, pending = _pending_repair(run_dir, execution_id, parent["context"])
    invalidations = _validated_invalidations(run_dir, execution_id, control["invalidations"])
    child = _load_classification(run_dir, execution_id, control["current_classification_id"])
    interrupted = _load_event(run_dir, execution_id, parent["interruption_event_id"])
    interruption = None
    current_interruption = None
    if interrupted["blocker_key"] != control["active_blocker"]["blocker_key"]:
        event = _load_event(run_dir, execution_id, control["current_event_id"])
        if event.get("replanning"):
            interruption = _replanning_call("resumption_bridge", run_dir, event, parent, interrupted,
                                           count=control["feature_dispatches"])
        else:
            current_interruption = _current_interruption_call(
                run_dir, event, parent, interrupted, attempt["dispatch_id"])
    if initial_continuation is None:
        continuation = _source_invalidation_continuation(
            run_dir, execution_id, pending["dispatch_id"], classification, invalidations, control=control,
        )
    else:
        # This is the exact proof validated against the pending child and its
        # prospective completion before that attempt was projected completed.
        if (initial_continuation.get("schema") != "agentic-sdlc/initial-plan-invalidation-continuation-v1"
                or initial_continuation.get("parent_dispatch_id") != pending["dispatch_id"]
                or initial_continuation.get("child_dispatch_id") != attempt["dispatch_id"]
                or initial_continuation.get("invalidations") != invalidations):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial plan resumption projection changed")
        continuation = initial_continuation
    if (any(item not in invalidations for item in parent["invalidations"])
            or any({"event_id": child["event_id"], "classification_id": child["classification_id"],
                    "surface": surface} not in invalidations for surface in child["invalidates"])
            or (interrupted["blocker_key"] != control["active_blocker"]["blocker_key"]
                and interruption is None and current_interruption is None)
            or not parent["feature_dispatches"] < control["feature_dispatches"]
            or _time_exhausted(control["active_blocker"])
            or any(item["result"] is None for item in control["active_blocker"]["attempts"])
            or attempt["classification_id"] != control["current_classification_id"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "interposed repair cannot safely resume its parent")
    value = {
        "schema": "agentic-sdlc/repair-resumption-v1", "execution_id": execution_id,
        "suspension_id": identity, "parent_dispatch_id": pending["dispatch_id"],
        "completed_attempt": attempt, "active_seconds_delta": active_seconds_delta,
        "completed_context": {key: control[key] for key in REPAIR_CONTEXT_FIELDS},
        "feature_dispatches": control["feature_dispatches"], "invalidations": invalidations,
    }
    if continuation is not None:
        value["source_continuation"] = continuation
    if interruption is not None:
        value["replan_interruption"] = interruption
    if current_interruption is not None:
        value["current_interruption"] = current_interruption
    if pin_qualification is not None:
        value["completed_test_pin_qualification"] = pin_qualification
    resumption_id = _digest(value)
    control = copy.deepcopy(control)
    _archive_active_blocker(control)
    control.update(parent["context"])
    # A recurrence can spend another ordinal while this old context is suspended.
    # The immutable snapshot stays untouched; only the current projection refreshes.
    control["active_blocker"]["total_attempts"] = max(
        control["active_blocker"]["total_attempts"],
        _issue_count(run_dir, execution_id, control["active_blocker"]["blocker_key"]),
    )
    control["active_blocker"]["active_seconds"] = max(
        [control["active_blocker"]["active_seconds"], *[
            row["active_seconds"] for row in control["previous_blockers"]
            if row["blocker_key"] == control["active_blocker"]["blocker_key"]
        ]]
    )
    control["suspended_repairs"].pop()
    control["resumptions"][attempt["dispatch_id"]] = resumption_id
    route = next((item for item in reversed(control["route_history"])
                  if item["classification_id"] == classification["classification_id"]), None)
    if route is None:
        raise RepairControlError("STATE_TAMPERED", "suspended repair route is missing")
    control["route_history"].append({
        **route, "resumed_from_dispatch_id": attempt["dispatch_id"], "resumption_id": resumption_id,
    })
    return value, control, pending["dispatch_id"]


def _commit_resumption(run_dir, control, projection):
    value, restored, parent_dispatch = projection
    _store_immutable(_repair_root(run_dir, control["execution_id"]) / "resumptions" / f"{_digest(value)}.json",
                     value, "repair resumption")
    control.clear()
    control.update(restored)
    return parent_dispatch


def _resume_suspended_repair(run_dir: Path, control: dict, attempt: dict, active_seconds_delta: int,
                             *, pin_qualification=None) -> str | None:
    projection = _resumption_projection(run_dir, control, attempt, active_seconds_delta, pin_qualification=pin_qualification)
    return _commit_resumption(run_dir, control, projection) if projection is not None else None


def _validated_invalidations(
    run_dir: Path, execution_id: str, references: Any
) -> list[dict[str, str]]:
    """Bind carried obligations to immutable classifications, never mutable prose."""
    if not isinstance(references, list):
        raise RepairControlError("STATE_TAMPERED", "invalidation lineage is missing")
    result = []
    for reference in references:
        if (
            not isinstance(reference, dict)
            or set(reference) != {"event_id", "classification_id", "surface"}
            or any(
                not isinstance(reference.get(key), str)
                or re.fullmatch(r"[0-9a-f]{64}", reference[key]) is None
                for key in ("event_id", "classification_id")
            )
            or not isinstance(reference["surface"], str)
            or reference["surface"] not in REVALIDATION_ROUTES
        ):
            raise RepairControlError("STATE_TAMPERED", "invalidation reference is invalid")
        source = _read_json(_classification_path(
            run_dir, execution_id, reference["classification_id"]
        ))
        if (
            source.get("schema") != CLASSIFICATION_SCHEMA
            or source.get("classification_id") != reference["classification_id"]
            or _digest(_identity_payload(source, "classification_id"))
            != reference["classification_id"]
            or source.get("execution_id") != execution_id
            or source.get("event_id") != reference["event_id"]
            or not isinstance(source.get("invalidates"), list)
            or reference["surface"] not in source.get("invalidates", [])
        ):
            raise RepairControlError("STATE_TAMPERED", "invalidation authority changed")
        if reference not in result:
            result.append(dict(reference))
    return result


def _archive_revalidation(
    run_dir: Path, control: dict[str, Any], transition_id: str
) -> None:
    previous = control.get("revalidation")
    if previous is None:
        return
    _verify_revalidation_authority(
        run_dir, control, {"cursor_id": previous.get("cursor_id")},
        require_current_gate=False,
    )
    _verify_cursor_progress(run_dir, control["execution_id"], previous)
    _store_immutable(
        _repair_root(run_dir, control["execution_id"]) / "cursor-archives" / f"{transition_id}.json",
        {"schema": "agentic-sdlc/revalidation-archive-v1",
         "execution_id": control["execution_id"], "transition_id": transition_id,
         "event_id": control["current_event_id"],
         "classification_id": control["current_classification_id"],
         "blocker": control["active_blocker"], "previous": previous,
         "invalidations": control["invalidations"]},
        "prior revalidation cursor",
    )


def _record_failure_event_unlocked(
    run_dir: Path, payload: dict[str, Any], *, worker_context=None, recurrence_proof=None, stopped_proof=None,
    pending_source_proof=None, authored_source_proof=None, post_source_proof=None, replanning_proof=None, prelaunch_proof=None,
    initial_tdd_proof=None,
) -> dict[str, Any]:
    event = build_failure_event(payload)
    if event.get("initial_tdd_continuation"):
        if initial_tdd_proof is None or _digest(initial_tdd_proof) != event["initial_tdd_continuation"]["sha256"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial TDD continuation requires typed capture")
        _initial_tdd_call("current", run_dir, event, initial_tdd_proof)
    if event["execution_lifecycle"] == "prelaunch":
        if (not event.get("prelaunch") or prelaunch_proof is None
                or _digest(prelaunch_proof) != event["prelaunch"]["sha256"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "prelaunch requires typed capture")
        _prelaunch_call("current", run_dir, event, prelaunch_proof)
    if event["execution_lifecycle"] == "revision_replanning":
        if (not event.get("replanning") or replanning_proof is None
                or _digest(replanning_proof) != event["replanning"]["sha256"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replanning requires typed capture")
        _replanning_call("current", run_dir, event, replanning_proof)
    if event["execution_lifecycle"] == "post_source_revision":
        if (not event.get("post_source") or post_source_proof is None
                or _digest(post_source_proof) != event["post_source"]["sha256"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "post-source requires typed capture")
        _post_source_call("current", run_dir, event, post_source_proof)
    if event["execution_lifecycle"] == "source_revision_pending":
        if event.get("authored_source"):
            if authored_source_proof is None or _digest(authored_source_proof) != event["authored_source"]["sha256"]:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source requires typed capture")
            _authored_source_call("current", run_dir, event, authored_source_proof)
        else:
            if (not event.get("pending_source") or pending_source_proof is None
                    or _digest(pending_source_proof) != event["pending_source"]["sha256"]):
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source requires typed capture")
            _pending_source_call("current", run_dir, event, pending_source_proof)
    if event.get("stopped_failure"):
        if stopped_proof is None or _digest(stopped_proof) != event["stopped_failure"]["sha256"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped failure requires typed capture")
        _stopped_call("current", run_dir, event, stopped_proof)
    if event.get("recurrence"):
        if recurrence_proof is None or _digest(recurrence_proof) != event["recurrence"]["sha256"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "recurrence requires typed capture")
        _recurrence_call("current", run_dir, event, recurrence_proof)
    path = _event_path(run_dir, event["execution_id"], event["event_id"])
    if path.exists() or path.is_symlink():
        existing = _read_json(path)
        if _identity_payload(existing, "event_id", "blocker_key") != _identity_payload(
            event, "event_id", "blocker_key"
        ):
            raise RepairControlError("STATE_TAMPERED", "failure event content changed")
        event = existing
        created = False
    else:
        control_path = _control_path(run_dir, event["execution_id"])
        if control_path.exists():
            before = _load_control(run_dir, event["execution_id"])
            if before["active_blocker"]["blocker_key"] != event["blocker_key"]:
                _prepare_suspension(run_dir, before, event)
        if event["execution_lifecycle"] == "between_waves":
            _validate_between_waves_failure(run_dir, event)
        if _worker_bound(event):
            _validate_worker_failure(run_dir, event, context=worker_context)
            # A later checkpoint cannot rebind an already observed receipt and
            # erase its classification. Historical event replay above stays pure.
            for prior_path in path.parent.glob("*.json"):
                prior = _load_event(run_dir, event["execution_id"], prior_path.stem)
                if prior["evidence_digests"].get("worker_result") == event["evidence_digests"]["worker_result"]:
                    if any(prior[key] != event[key] for key in (
                        "fingerprints", "integration_commit", "phase", "execution_lifecycle",
                    )):
                        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "worker receipt already has a different failure binding")
        created = _store_immutable(path, event, "failure event")
    control_path = _control_path(run_dir, event["execution_id"])
    transition_id = _digest({"action": "record-failure", "event_id": event["event_id"]})
    if control_path.exists():
        control = _load_control(run_dir, event["execution_id"])
        current_key = control["active_blocker"]["blocker_key"]
        if not created and control.get("current_event_id") == event["event_id"]:
            _append_journal(
                run_dir,
                event["execution_id"],
                "failure-recorded",
                transition_id,
                event_id=event["event_id"],
                blocker_key=event["blocker_key"],
            )
            _write_failure_log(run_dir, event["execution_id"], control)
            return {"created": False, "event": event, "control": control}
        if current_key != event["blocker_key"] and not event.get("independent_blocker_evidence"):
            raise RepairControlError(
                "BLOCKER_IDENTITY_UNPROVEN",
                "a different blocker requires causal-independence evidence",
            )
        for identity in control["suspended_repairs"]:
            suspended = _load_suspension(run_dir, event["execution_id"], identity)
            if suspended["context"]["active_blocker"]["blocker_key"] == event["blocker_key"]:
                accounting_proof = recurrence_proof if recurrence_proof is not None else initial_tdd_proof
                if (accounting_proof is None
                        or identity != accounting_proof["review"]["ancestor_suspension_id"]):
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "suspended blocker must resume without a new budget")
        for identity in control["resumptions"].values():
            resumed = _load_resumption(run_dir, event["execution_id"], identity)
            if resumed["completed_context"]["current_event_id"] == event["event_id"]:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed interposed event cannot become active again")
        import repair_prerequisite_work
        repair_prerequisite_work.invalidate_for_failure(run_dir, event["execution_id"], event, control)
        _archive_revalidation(run_dir, control, transition_id)
        if current_key != event["blocker_key"]:
            if not _suspend_pending_repair(run_dir, control, event):
                _archive_active_blocker(control)
            control["active_blocker"] = _new_blocker(event)
            if recurrence_proof is not None:
                _recurrence_call("inherit_budget", run_dir, event, control, recurrence_proof)
            if initial_tdd_proof is not None:
                _recurrence_call("inherit_budget", run_dir, event, control, initial_tdd_proof)
            control["active_blocker"]["total_attempts"] = _issue_count(run_dir, event["execution_id"], event["blocker_key"])
            control["status"] = "active"
        control["current_event_id"] = event["event_id"]
        control["current_diagnosis_id"] = None
        control["current_classification_id"] = None
        control["revalidation"] = None
        control["updated_at"] = event["created_at"]
    else:
        control = _new_control(event)
    _write_json_atomic(control_path, control)
    _append_journal(
        run_dir,
        event["execution_id"],
        "failure-recorded",
        transition_id,
        event_id=event["event_id"],
        blocker_key=event["blocker_key"],
    )
    _write_failure_log(run_dir, event["execution_id"], control)
    return {"created": created, "event": event, "control": control}


def _load_event(run_dir: Path, execution_id: str, event_id: str) -> dict[str, Any]:
    if not isinstance(event_id, str) or re.fullmatch(r"[0-9a-f]{64}", event_id) is None:
        raise RepairControlError("STATE_INVALID", "failure event identity is invalid")
    event = _read_json(_event_path(run_dir, execution_id, event_id))
    rebuilt = build_failure_event(event)
    if rebuilt != event or rebuilt["event_id"] != event_id or rebuilt["execution_id"] != execution_id:
        raise RepairControlError("STATE_TAMPERED", "failure event digest is invalid")
    if event.get("recurrence"):
        _recurrence_call("historical", run_dir, event)
    if event.get("initial_tdd_continuation"):
        _initial_tdd_call("historical", run_dir, event)
    if event.get("stopped_failure"):
        _stopped_call("historical", run_dir, event)
    if event.get("pending_source"):
        _pending_source_call("historical", run_dir, event)
    if event.get("authored_source"):
        _authored_source_call("historical", run_dir, event)
    if event.get("post_source"):
        _post_source_call("historical", run_dir, event)
    if event.get("prelaunch"):
        _prelaunch_call("historical", run_dir, event)
    if event.get("replanning"):
        _replanning_call("historical", run_dir, event)
    return event


def _verify_human_approval_source(run_dir: Path, approval: dict[str, Any]) -> None:
    canonical_run = run_dir.expanduser().absolute().resolve()
    inputs_root = canonical_run / "inputs"
    if inputs_root.is_symlink():
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "approval input root is symlinked"
        )
    reference = Path(approval["approval_evidence_reference"])
    if reference.is_absolute() or ".." in reference.parts:
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID",
            "approval evidence must be a relative private input snapshot",
        )
    candidate = canonical_run / reference
    current = canonical_run
    for part in reference.parts:
        current = current / part
        if current.is_symlink():
            raise RepairControlError(
                "DESIGN_APPROVAL_INVALID", "approval evidence path is symlinked"
            )
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(inputs_root.resolve(strict=True))
        evidence = resolved.read_bytes()
    except (OSError, ValueError) as exc:
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID",
            "approval evidence is not a readable private input snapshot",
        ) from exc
    recorded_digest = approval["approval_evidence_digest"].removeprefix("sha256:")
    if hashlib.sha256(evidence).hexdigest() != recorded_digest:
        raise RepairControlError(
            "STATE_TAMPERED", "human approval input snapshot digest changed"
        )
    try:
        text = evidence.decode("utf-8")
    except UnicodeError as exc:
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID", "approval input snapshot is not UTF-8"
        ) from exc
    statement = approval["approval_statement"]
    if (
        statement not in text
        or re.search(r"\bapprov(?:e|ed|es|al)\b", statement, re.I) is None
    ):
        raise RepairControlError(
            "DESIGN_APPROVAL_INVALID",
            "approval statement is not an explicit excerpt from the user input",
        )


def _verify_revalidation_evidence_source(
    run_dir: Path, record: dict[str, Any]
) -> dict[str, Any]:
    canonical_run = run_dir.expanduser().absolute().resolve()
    evidence_root = canonical_run / "evidence"
    reference = Path(record["evidence_reference"])
    if evidence_root.is_symlink() or reference.is_absolute() or ".." in reference.parts:
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "revalidation evidence must be a relative private evidence file",
        )
    candidate = canonical_run / reference
    current = canonical_run
    for part in reference.parts:
        current = current / part
        if current.is_symlink():
            raise RepairControlError(
                "REVALIDATION_INVALID", "revalidation evidence path is symlinked"
            )
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(evidence_root.resolve(strict=True))
        evidence = resolved.read_bytes()
    except (OSError, ValueError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "revalidation evidence is not a readable private evidence file",
        ) from exc
    recorded_digest = record["evidence_digest"].removeprefix("sha256:")
    if hashlib.sha256(evidence).hexdigest() != recorded_digest:
        raise RepairControlError(
            "STATE_TAMPERED", "revalidation evidence digest changed"
        )
    try:
        gate = json.loads(evidence.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "revalidation source must be structured UTF-8 JSON",
        ) from exc
    if (
        not isinstance(gate, dict)
        or gate.get("schema") != "agentic-sdlc/gate-evidence-v2"
        or gate.get("execution_id") != record["execution_id"]
        or gate.get("surface") != record["surface"]
        or gate.get("owner_skill") != record["next_recommended_skill"]
        or gate.get("status") != "passed"
        or gate.get("integration_commit") != record["integration_commit"]
        or gate.get("fingerprints") != record["fingerprints"]
        or not isinstance(gate.get("evidence"), list)
        or not gate["evidence"]
    ):
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "phase-owned gate evidence is not an exact passing result",
        )
    _reject_sensitive(gate)
    return gate


def _load_private_state_json(path: Path, label: str) -> dict[str, Any]:
    if path.is_symlink():
        raise RepairControlError("STATE_INVALID", f"{label} is symlinked")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepairControlError("STATE_INVALID", f"{label} is unreadable") from exc
    if not isinstance(value, dict):
        raise RepairControlError("STATE_INVALID", f"{label} is not an object")
    return value


def _phase_state(run_dir, execution_id):
    _workflow_engine()
    from workflow_phase import current
    from workflow_state import WorkflowError
    try:
        return current(run_dir.resolve(), execution_id)
    except (WorkflowError, OSError, KeyError, ValueError, TypeError) as error:
        raise RepairControlError(getattr(error, "code", "STATE_INVALID"), str(error)) from error


def _current_fingerprints(run_dir: Path, execution_id: str) -> dict[str, str]:
    state = _phase_state(run_dir, execution_id)
    identifiers = state.get("fingerprint_ids")
    if not isinstance(identifiers, list) or not identifiers:
        raise RepairControlError(
            "REVALIDATION_INVALID", "current state has no fingerprint identities"
        )
    fingerprints: dict[str, str] = {}
    for identifier in identifiers:
        if not isinstance(identifier, str) or ":" not in identifier:
            raise RepairControlError(
                "REVALIDATION_INVALID", "current fingerprint identity is malformed"
            )
        name, value = identifier.split(":", 1)
        if name in fingerprints or DIGEST_RE.fullmatch(value) is None:
            raise RepairControlError(
                "REVALIDATION_INVALID", "current fingerprint identity is malformed"
            )
        fingerprints[name] = value
    if not {"requirements", "design", "plan"}.issubset(fingerprints):
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "current workflow fingerprints are incomplete",
        )
    return fingerprints


def _git_output(project: Path, arguments: list[str], label: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *arguments],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID", f"{label} is unavailable"
        ) from exc
    if result.returncode != 0:
        raise RepairControlError("REVALIDATION_INVALID", f"{label} is unavailable")
    return result.stdout.strip()


def _current_integration_head(run_dir: Path, coordinator: dict[str, Any]) -> str:
    worktree_value = coordinator.get("integration_worktree")
    if not isinstance(worktree_value, str) or not worktree_value:
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration worktree identity is missing"
        )
    worktree = Path(worktree_value)
    try:
        worktree.resolve(strict=True).relative_to(run_dir.resolve())
    except (OSError, ValueError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration worktree escapes the private run"
        ) from exc
    observed = _git_output(
        worktree, ["rev-parse", "HEAD"], "current integration commit"
    ).lower()
    if COMMIT_RE.fullmatch(observed) is None:
        raise RepairControlError(
            "REVALIDATION_INVALID", "current integration commit is malformed"
        )
    return observed


def _worker_bound(event):
    evidence = event.get("evidence_digests")
    return isinstance(evidence, dict) and "worker_result" in evidence


def _validate_between_waves_failure(run_dir, event):
    """Prove a coordinator preparation failure after immutable worker history."""
    engine = _workflow_engine()
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_impact import verify_execution, canonical_digest, ObjectiveImpactError
    from workflow_reconcile import validate_retained_wave, observe_termination
    from workflow_revision_retirement import observe_sealed_termination
    from workflow_resources import require_released
    from workflow_state import WorkflowError, read, digest
    from workflow_validation import require_quiescent
    try:
        authorize_coordinator(run_dir, native_session_id(), owner="agentic-sdlc")
        execution = event["execution_id"]
        coordinator = engine._load_coordinator(run_dir, execution)
        route = (event["phase"], event["operation"], event["proposed_classification"])
        if (route not in {
                ("sdlc-implement-plan", "wave-prepare", "VALIDATION_DEFECT"),
                ("sdlc-prepare-execution", "wave-prepare", "VALIDATION_DEFECT"),
                ("sdlc-prepare-execution", "prepare-project-selection", "WORKTREE_CONFLICT"),
                } or _worker_bound(event)
                or coordinator.get("status") != "waves_running" or coordinator.get("active_wave") is not None):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "failure is not between unallocated waves")
        _writers_quiescent(run_dir)
        require_released(run_dir)
        require_quiescent(run_dir, execution)
        integration = Path(coordinator["integration_worktree"])
        registration = engine.worktrees(Path(coordinator["git_root"])).get(integration.resolve())
        if (registration is None or registration.get("branch") != "refs/heads/" + coordinator["integration_branch"]
                or engine.git_common_dir(integration) != Path(coordinator["git_common_dir"])
                or engine.branch(integration) != coordinator["integration_branch"] or not engine.clean(integration)):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "between-waves integration identity changed")
        state = _phase_state(run_dir, execution)
        basis = verify_execution(run_dir, execution, coordinator["plan_digest"],
                                 Path(coordinator["selected_project_root"]))
        fingerprints = _current_fingerprints(run_dir, execution)
        if (state.get("current_execution") != execution or event["fingerprints"] != fingerprints
                or fingerprints.get("basis") != "sha256:" + canonical_digest(basis)
                or fingerprints["plan"] != "sha256:" + coordinator["plan_digest"]
                or event["integration_commit"] != coordinator["integration_head"]
                or _current_integration_head(run_dir, coordinator) != coordinator["integration_head"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "between-waves failure target is stale")
        historical = planned = 0
        for wave_id in coordinator["wave_ids"]:
            wave = read(engine.wave_path(run_dir, execution, wave_id))
            if wave["status"] == "planned":
                planned += 1
                root = run_dir / "execution" / execution
                if (wave.get("active_task_ids") or wave.get("base_head") is not None
                        or any((root / "assignments" / wave_id).glob("*.json"))
                        or any((root / "results" / wave_id).glob("*.json"))
                        or (run_dir / "worktrees" / execution / "waves" / wave_id).exists()):
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "next wave already owns resources")
                for task in wave["task_ids"]:
                    row = read(engine.task_path(run_dir, execution, wave_id, task))
                    branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run_dir.name)}/"
                              f"{engine._safe_id(execution)}/{engine._safe_id(wave_id)}/{engine._safe_id(task)}")
                    if (row.get("status") != "planned" or row.get("attempt") != 0 or row.get("assignment_digest")
                            or engine.local_branch_exists(Path(coordinator["git_root"]), branch)):
                        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "next task is already allocated")
            elif not planned and wave["status"] in {"superseded", "done"}:
                historical += 1
                if wave["status"] == "superseded":
                    retention = validate_retained_wave(run_dir, execution, wave)
                    for row in retention["assignments"]:
                        if any(wave.get(key) for key in (
                            "test_revision_id", "design_revision_id", "validation_revision_id", "source_revision_id",
                        )):
                            observe_sealed_termination(run_dir, execution, wave_id, row["task_id"])
                            continue
                        proof = read(run_dir / row["proof_path"])
                        matches = [path for path in (run_dir / "execution" / execution / "terminations").glob("*.json")
                                   if digest(read(path)) == proof.get("termination_sha256")]
                        if len(matches) != 1:
                            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "historical termination is unproven")
                        observe_termination(run_dir, execution, wave_id, row["task_id"], matches[0])
                elif not engine._wave_satisfied(run_dir, execution, coordinator, wave_id):
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "historical wave is not complete")
            else:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "wave history is not quiescent")
        if not historical or not planned:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "between-waves lifecycle requires history and a future wave")
    except OSError as error:
        raise RepairControlError(
            "REPAIR_NOT_AUTHORIZED", "historical execution evidence is unavailable"
        ) from error
    except (WorkflowError, engine.ExecutionError, ObjectiveImpactError) as error:
        raise RepairControlError(error.code, str(error)) from error


def _workflow_engine():
    import sys
    scripts = Path(__file__).resolve().parents[2] / "worktree/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import workflow_execution
    return workflow_execution


@contextmanager
def _failure_transition_lock(run_dir, execution_id, *, worker_bound):
    """Keep project -> execution -> repair lock ordering for worker effects."""
    if not worker_bound:
        _workflow_engine()
        from workflow_state import lock
        with lock(run_dir.parent):
            with _transition_lock(run_dir, execution_id):
                yield
        return
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        with engine._execution_transition_lock(run_dir, execution_id):
            with _transition_lock(run_dir, execution_id):
                yield
    except (WorkflowError, engine.ExecutionError) as error:
        raise RepairControlError(error.code, str(error)) from error


def _require_worker_basis(fingerprints, assignment, receipt):
    if fingerprints.get("basis") != "sha256:" + assignment["basis_sha256"] or (
            receipt["basis_sha256"] != assignment["basis_sha256"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "worker failure checkpoint must bind the selected basis")


def _worker_failure_context(run_dir, execution_id, receipt_sha256, *, wave_id=None, task_id=None,
                            helper_qualification=None, recurrence_context=None):
    """Read a current blocked receipt under owner locks; never accept caller authority."""
    engine = _workflow_engine()
    from workflow_objectives import authorize_coordinator
    from workflow_state import WorkflowError, read
    from workflow_transition import runtime_session_identity
    from workflow_worker_results import _context, read_receipt, receipt_path
    try:
        run, _ = authorize_coordinator(run_dir, runtime_session_identity(), owner="agentic-sdlc")
        checkpoint = _phase_state(run_dir, execution_id)
        if (checkpoint.get("run_id") != run["run_id"]
                or checkpoint.get("project_id") != run["project_id"]
                or checkpoint.get("current_execution") != execution_id):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "checkpoint belongs to a different execution")
        fingerprints = _current_fingerprints(run_dir, execution_id)
        coordinator = engine._load_coordinator(run_dir, execution_id)
        active_wave = coordinator.get("active_wave")
        if not active_wave or (wave_id is not None and wave_id != active_wave):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "failure has no current worker wave")
        wave = read(engine.wave_path(run_dir, execution_id, active_wave))
        matches = []
        qualification = None
        stopped = None
        cohort_context = None
        baseline_context = None
        for current_task in wave["active_task_ids"]:
            if task_id is not None and current_task != task_id:
                continue
            assignment = read(engine.assignment_path(run_dir, execution_id, active_wave, current_task))
            if (assignment.get("run_dir") != str(run_dir)
                    or assignment.get("execution_id") != execution_id
                    or assignment.get("wave_id") != active_wave
                    or assignment.get("task_id") != current_task):
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "worker assignment path identity changed")
            state = read(engine.task_path(run_dir, execution_id, active_wave, current_task))
            if not state.get("attempt"):
                continue
            path = receipt_path(assignment, state["attempt"])
            if not path.exists() and not path.is_symlink():
                continue
            if read(path).get("receipt_sha256") != receipt_sha256:
                continue
            from workflow_support_revision import PENDING, _selected_revision, stopped_revision_context
            selected = _selected_revision(run_dir, assignment)
            if (state.get("status") in {PENDING, "baseline_revision_pending"} and selected is not None
                    and selected[0].get("kind") in {"stopped-cohort", "stopped-baseline"}):
                if recurrence_context is not None or helper_qualification is not None:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "cohort proof cannot be combined with another stopped context")
                observed = stopped_revision_context(run_dir, assignment, state)
                if fingerprints.get("basis") != "sha256:" + assignment["basis_sha256"]:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "cohort checkpoint must bind the current selected basis")
                projection = {
                    "revision_id": selected[0]["revision_id"],
                    "assignment_digest": assignment["assignment_digest"],
                    "old_assignment_digest": observed["old_assignment"]["assignment_digest"],
                    "basis_sha256": assignment["basis_sha256"],
                    "old_basis_sha256": observed["old_assignment"]["basis_sha256"],
                    "worker_result_receipt_sha256": observed["blocked"]["receipt_sha256"],
                }
                if selected[0]["kind"] == "stopped-cohort":
                    cohort_context = {"cohort_id": observed["cohort_id"], **projection}
                else:
                    baseline_context = {**projection, "receipt_sha256": selected[0]["receipt_sha256"],
                        "previous_assignment_digest": observed["previous_assignment"]["assignment_digest"],
                        "old_head": selected[0]["old_head"], "new_head": selected[0]["new_head"],
                        "cohort_context_sha256": _digest(observed["cohort_context"])}
                assignment, state, receipt = observed["old_assignment"], observed["prior_state"], observed["blocked"]
                _require_worker_basis({"basis": "sha256:" + assignment["basis_sha256"]}, assignment, receipt)
            elif recurrence_context is not None:
                if helper_qualification is not None:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped contexts cannot be combined")
                from workflow_support_revision import stopped_failure_context
                state, receipt, stopped = stopped_failure_context(
                    run_dir, execution_id, assignment, receipt_sha256, runtime_session_identity(),
                    **recurrence_context)
                if fingerprints.get("basis") != "sha256:" + stopped["basis_sha256"]:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "recurrence checkpoint must bind selected old basis")
            elif helper_qualification is not None:
                if not isinstance(helper_qualification, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", helper_qualification) is None:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "invalid helper qualification identity")
                from workflow_support_revision import qualification_failure_context
                state, receipt, qualification = qualification_failure_context(
                    run_dir, execution_id, assignment, receipt_sha256,
                    helper_qualification.removeprefix("sha256:"), runtime_session_identity())
                if fingerprints.get("basis") != "sha256:" + qualification["basis_sha256"]:
                    raise RepairControlError("REPAIR_NOT_AUTHORIZED", "checkpoint does not bind the selected stopped basis")
            else:
                assignment, state = _context(run_dir, execution_id, active_wave, current_task)
                _, receipt = read_receipt(assignment, state)
            if cohort_context is None and baseline_context is None:
                _require_worker_basis(fingerprints, assignment, receipt)
            if state["status"] != "running" or receipt["worker_result"]["status"] != "blocked":
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "failure must bind a current blocked worker")
            matches.append(receipt)
        if len(matches) != 1:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "exact current blocked receipt is required")
        head = _current_integration_head(run_dir, coordinator)
        if head != coordinator["integration_head"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "integration HEAD changed")
        if _phase_state(run_dir, execution_id) != checkpoint:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "checkpoint changed during failure capture")
        return {"checkpoint": checkpoint, "qualification": qualification, "cohort_context": cohort_context,
                "baseline_context": baseline_context,
                "stopped_context": stopped, "assignment": assignment, "worker_state": state, "binding": {
                "execution_id": execution_id, "phase": "sdlc-implement-plan",
                "execution_lifecycle": "active_task", "integration_commit": head,
                "fingerprints": fingerprints,
                "worker_result": "sha256:" + matches[0]["receipt_sha256"]}}
    except (WorkflowError, engine.ExecutionError, OSError, KeyError) as error:
        raise RepairControlError(getattr(error, "code", "REPAIR_NOT_AUTHORIZED"), str(error)) from error


def _validate_worker_failure(run_dir, event, *, context=None):
    from workflow_unresolved_recovery import historical_worker_event
    if historical_worker_event(run_dir, event):
        return
    expected = event["evidence_digests"]["worker_result"]
    if event.get("stopped_failure"):
        stopped_proof = _stopped_call("historical", run_dir, event)
        verified = _stopped_call("current", run_dir, event, stopped_proof)
        if context is not None and context != verified:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped failure context changed")
        context = verified
    proof = _recurrence_call("historical", run_dir, event) if event.get("recurrence") else None
    recurrence_context = None
    if proof is not None:
        _recurrence_call("current", run_dir, event, proof)
        review = proof["stopped_context"]["helper_review"]
        recurrence_context = {"review_path": run_dir / review["reference"] if review else None,
                              "admitted": proof["stopped_context"]}
    if context is None:
        context = _worker_failure_context(run_dir, event["execution_id"], expected.removeprefix("sha256:"),
            helper_qualification=event["evidence_digests"].get("helper_qualification"),
            recurrence_context=recurrence_context)
    if proof is not None and context.get("stopped_context") != proof["stopped_context"]:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "recurrence stopped proof changed")
    binding = context["binding"]
    cohort_context = context.get("cohort_context")
    if event["evidence_digests"].get("helper_cohort") != (
            "sha256:" + _digest(cohort_context) if cohort_context is not None else None):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "cohort diagnostic proof changed")
    baseline_context = context.get("baseline_context")
    if event["evidence_digests"].get("baseline_revision") != (
            "sha256:" + _digest(baseline_context) if baseline_context is not None else None):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "baseline diagnostic proof changed")
    if (any(event.get(key) != value for key, value in binding.items() if key != "worker_result")
            or expected != binding["worker_result"]
            or _phase_state(run_dir, event["execution_id"]) != context["checkpoint"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "worker failure context is stale or incomplete")
    qualification = context.get("qualification")
    if qualification is not None:
        if (event["blocker_key"] != qualification["blocker_key"]
                or event["proposed_classification"] != "VALIDATION_DEFECT"
                or any(event["evidence_digests"].get(key) != qualification[key]
                       for key in ("helper_qualification", "helper_delta"))
                or qualification["pending_event_id"] not in {None, event["event_id"]}):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "qualified diagnostic intake changed issue or observed helpers")
    elif "helper_delta" in event["evidence_digests"]:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper delta has no qualified stopped context")


def capture_worker_failure(run_dir, execution_id, wave_id, task_id, receipt_sha256, payload):
    """Derive and record initial worker failure bindings in one owner transition."""
    execution_id = _feature_id(execution_id)
    if not isinstance(payload, dict) or not isinstance(payload.get("evidence_digests", {}), dict):
        raise RepairControlError("RECORD_INVALID", "worker diagnostic input must contain an evidence object")
    if {"recurrence", "stopped_failure", "pending_source", "authored_source", "post_source", "replanning"} & payload.keys():
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped evidence requires its typed capture")
    with _failure_transition_lock(run_dir, execution_id, worker_bound=True):
        context = _worker_failure_context(run_dir, execution_id, receipt_sha256,
                                          wave_id=wave_id, task_id=task_id,
                                          helper_qualification=payload.get("evidence_digests", {}).get("helper_qualification"))
        binding = context["binding"]
        candidate = dict(payload)
        evidence = dict(candidate.get("evidence_digests", {}))
        if "worker_result" in evidence and evidence["worker_result"] != binding["worker_result"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "caller worker receipt conflicts with capture")
        evidence["worker_result"] = binding["worker_result"]
        cohort_context = context.get("cohort_context")
        if cohort_context is not None:
            expected_cohort = "sha256:" + _digest(cohort_context)
            if "helper_cohort" in evidence and evidence["helper_cohort"] != expected_cohort:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "caller cohort evidence conflicts with its owner")
            evidence["helper_cohort"] = expected_cohort
        elif "helper_cohort" in evidence:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "cohort evidence has no current adoption owner")
        baseline_context = context.get("baseline_context")
        if baseline_context is not None:
            expected_baseline = "sha256:" + _digest(baseline_context)
            if "baseline_revision" in evidence and evidence["baseline_revision"] != expected_baseline:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "caller baseline evidence conflicts with its owner")
            evidence["baseline_revision"] = expected_baseline
        elif "baseline_revision" in evidence:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "baseline evidence has no current revision owner")
        if context.get("qualification") is not None:
            expected_delta = context["qualification"]["helper_delta"]
            if "helper_delta" in evidence and evidence["helper_delta"] != expected_delta:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "caller helper delta conflicts with observation")
            evidence["helper_delta"] = expected_delta
        for key, value in binding.items():
            if key == "worker_result":
                continue
            if key in candidate and candidate[key] != value:
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "caller context conflicts with capture")
            candidate[key] = value
        candidate["evidence_digests"] = evidence
        return _record_failure_event_unlocked(run_dir, candidate, worker_context=context)


def capture_suspended_recurrence(run_dir, execution_id, wave_id, task_id, receipt_sha256, payload, review_path):
    return _recurrence_call("capture", run_dir, execution_id, wave_id, task_id, receipt_sha256, payload, review_path)


def capture_initial_tdd_continuation(run_dir, execution_id, payload, review_path):
    return _initial_tdd_call("capture", run_dir, execution_id, payload, review_path)


def capture_reviewed_worker_failure(run_dir, execution_id, wave_id, task_id, receipt_sha256, payload, review_path):
    return _stopped_call("capture", run_dir, execution_id, wave_id, task_id, receipt_sha256, payload,
                         kind="reviewed-helper", review_path=review_path)


def capture_candidate_test_failure(run_dir, execution_id, wave_id, task_id, receipt_sha256, payload, files):
    return _stopped_call("capture", run_dir, execution_id, wave_id, task_id, receipt_sha256, payload,
                         kind="candidate-test", files=files)


def capture_post_source_failure(run_dir, execution_id, payload, observation_path, *, kind, helper_review=None):
    return _post_source_call("capture", run_dir, execution_id, payload, observation_path,
                             kind=kind, helper_review=helper_review)


def capture_authored_source_failure(run_dir, execution_id, payload, observation_path, amendment_path, *, helper_review=None):
    return _authored_source_call("capture", run_dir, execution_id, payload, observation_path,
                                 amendment_path, helper_review=helper_review)


def capture_prelaunch_failure(run_dir, execution_id, wave_id, task_id, payload, finding, review):
    return _prelaunch_call("capture", run_dir, execution_id, wave_id, task_id, payload, finding, review)


def capture_replan_failure(run_dir, execution_id, payload, observation_path, *, kind, helper_review=None):
    return _replanning_call("capture", run_dir, execution_id, payload, observation_path,
                           kind=kind, helper_review=helper_review)


def capture_pending_source_failure(run_dir, execution_id, payload, observation_path, *, kind, helper_review=None):
    return _pending_source_call("capture", run_dir, execution_id, payload, observation_path,
                                kind=kind, helper_review=helper_review)


def _verify_protected_cleanup(run_dir: Path, coordinator: dict[str, Any]) -> None:
    engine = _workflow_engine()
    from workflow_revision_retirement import verify_protected_cleanup
    from workflow_state import WorkflowError
    try:
        verify_protected_cleanup(run_dir, coordinator["execution_id"], coordinator["cleanup_retained"])
    except (WorkflowError, engine.ExecutionError, KeyError) as error:
        raise RepairControlError("REVALIDATION_INVALID", "retained diagnostics are not verified") from error


def _current_promoted_head(run_dir: Path, coordinator: dict[str, Any]) -> str:
    promoted = coordinator.get("promoted_head")
    composition_valid = False
    if coordinator.get("factory_epoch") is not None:
        _workflow_engine()
        from workflow_composition import proof
        from workflow_state import WorkflowError
        try:
            value = proof(run_dir, coordinator["execution_id"], reference=coordinator.get("composition"))
            composition_valid = (value["receipt"]["head"] == promoted
                                 and value["intent"]["candidate_head"] == coordinator.get("integration_head"))
        except (WorkflowError, OSError, KeyError, ValueError) as error:
            raise RepairControlError("REVALIDATION_INVALID", "promoted composition proof is unavailable") from error
    project_value = coordinator.get("project_root")
    selected_value = coordinator.get("selected_project_root")
    integration_value = coordinator.get("integration_worktree")
    integration_branch = coordinator.get("integration_branch")
    base_branch = coordinator.get("base_branch")
    if (
        coordinator.get("status") != "done"
        or not isinstance(coordinator.get("cleanup_retained"), list)
        or not isinstance(promoted, str)
        or COMMIT_RE.fullmatch(promoted.lower()) is None
        or (coordinator.get("integration_head") != promoted and not composition_valid)
        or not isinstance(project_value, str)
        or not project_value
        or not isinstance(selected_value, str)
        or not selected_value
        or not isinstance(integration_value, str)
        or not integration_value
        or not isinstance(integration_branch, str)
        or not integration_branch
        or not isinstance(base_branch, str)
        or not base_branch
    ):
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "commit revalidation requires completed promotion and cleanup",
        )
    _verify_protected_cleanup(run_dir, coordinator)
    project_candidate = Path(project_value)
    selected_candidate = Path(selected_value)
    if project_candidate.is_symlink() or selected_candidate.is_symlink():
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project identity is symlinked"
        )
    try:
        project = project_candidate.resolve(strict=True)
        selected = selected_candidate.resolve(strict=True)
        selected.relative_to(project)
    except (OSError, ValueError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project identity is invalid"
        ) from exc
    observed_root = _git_output(
        project, ["rev-parse", "--show-toplevel"], "promoted project root"
    )
    try:
        if Path(observed_root).resolve(strict=True) != project:
            raise RepairControlError(
                "REVALIDATION_INVALID", "promoted project root changed"
            )
    except OSError as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project root is unavailable"
        ) from exc
    observed = _git_output(
        project, ["rev-parse", "HEAD"], "current promoted commit"
    ).lower()
    if observed != promoted.lower():
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project HEAD drifted"
        )
    if (
        _git_output(project, ["branch", "--show-current"], "promoted project branch")
        != base_branch
    ):
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project branch drifted"
        )
    if _git_output(
        project,
        ["status", "--porcelain=v1", "--untracked-files=normal"],
        "promoted project status",
    ):
        raise RepairControlError(
            "REVALIDATION_INVALID", "promoted project checkout is dirty"
        )
    integration = Path(integration_value)
    if integration.exists() or integration.is_symlink():
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration worktree cleanup is incomplete"
        )
    try:
        integration.resolve(strict=False).relative_to(run_dir.resolve())
    except ValueError as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID",
            "integration worktree identity escapes the private run",
        ) from exc
    try:
        branch_result = subprocess.run(
            [
                "git",
                "-C",
                str(project),
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{integration_branch}",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration branch cleanup is unverifiable"
        ) from exc
    if branch_result.returncode != 1:
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration branch cleanup is incomplete"
        )
    return promoted.lower()


def _current_revalidation_commit(run_dir: Path, execution_id: str, surface: str) -> str:
    coordinator = _load_private_state_json(
        run_dir.resolve() / "execution" / execution_id / "coordinator.json",
        "execution coordinator",
    )
    if coordinator.get("schema") != "workflow/execution-coordinator-v3":
        raise RepairControlError(
            "REVALIDATION_INVALID", "current execution coordinator is unsupported"
        )
    # A completed promotion has removed the integration checkout. Every gate
    # still requires the same strict promoted identity and cleanup proof.
    if surface == "commit" or coordinator.get("status") == "done":
        return _current_promoted_head(run_dir, coordinator)
    return _current_integration_head(run_dir, coordinator)


def _verify_revalidation_authority(
    run_dir: Path,
    control: dict[str, Any],
    record: dict[str, Any],
    *,
    require_current_gate: bool = True,
) -> None:
    revalidation = control["revalidation"]
    classification = _load_classification(
        run_dir, control["execution_id"], revalidation["classification_id"]
    )
    continuation = _source_invalidation_continuation(
        run_dir, control["execution_id"], revalidation.get("repair_dispatch_id"), classification,
        control["invalidations"], admitted=revalidation.get("source_continuation"), historical=True,
    )
    invalidates = _effective_invalidations(classification, continuation)
    if not isinstance(invalidates, list) or any(
        surface not in REVALIDATION_ROUTES for surface in invalidates
    ):
        raise RepairControlError(
            "STATE_TAMPERED", "classification invalidation route is invalid"
        )
    expected_required = [
        {
            "surface": surface,
            "next_recommended_skill": REVALIDATION_ROUTES[surface],
        }
        for surface in invalidates
    ]
    projection = {
        "schema": "agentic-sdlc/revalidation-cursor-v2",
        "classification_id": classification["classification_id"],
        "repair_dispatch_id": revalidation.get("repair_dispatch_id"),
        "required": expected_required,
    }
    if continuation is not None:
        projection["source_continuation"] = continuation
    helper = _verify_cursor_progress(run_dir, control["execution_id"], revalidation)
    if helper is not None:
        if any(row not in control["invalidations"] for row in helper["invalidations"]):
            raise RepairControlError("STATE_TAMPERED", "helper continuation lost inherited obligations")
        projection["helper_continuation"] = revalidation["helper_continuation"]
        projection["retained_prefix"] = helper["retained_prefix"]
    attempt = next(
        (
            item
            for item in control["active_blocker"].get("attempts", [])
            if item.get("dispatch_id") == revalidation.get("repair_dispatch_id")
        ),
        None,
    )
    if (
        classification.get("execution_id") != control["execution_id"]
        or classification.get("event_id") != control["current_event_id"]
        or classification.get("blocker_key") != control["active_blocker"]["blocker_key"]
        or revalidation.get("required") != expected_required
        or revalidation.get("cursor_id") != _digest(projection)
        or attempt is None
        or attempt.get("classification_id") != classification["classification_id"]
        or attempt.get("status") != "completed"
        or attempt.get("result") != "succeeded"
        or record.get("cursor_id") != revalidation.get("cursor_id")
    ):
        raise RepairControlError(
            "STATE_TAMPERED",
            "revalidation cursor is not bound to the proven repair transition",
        )
    if require_current_gate:
        if record["integration_commit"] != _current_revalidation_commit(
            run_dir, control["execution_id"], record["surface"]
        ):
            raise RepairControlError(
                "REVALIDATION_INVALID",
                "revalidation evidence is stale for the current gate commit",
            )
        if record["fingerprints"] != _current_fingerprints(run_dir, control["execution_id"]):
            raise RepairControlError(
                "REVALIDATION_INVALID",
                "revalidation evidence is stale for current workflow fingerprints",
            )


def _record_design_approval_unlocked(
    run_dir: Path, payload: dict[str, Any]
) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    event_id = _bounded_string(payload.get("event_id"), "event_id", maximum=64)
    event = _load_event(run_dir, execution_id, event_id)
    approval = build_design_approval(payload, event)
    _verify_human_approval_source(run_dir, approval)
    created = _store_immutable(
        _approval_path(run_dir, execution_id, approval["approval_id"]),
        approval,
        "design approval",
    )
    transition_id = _digest(
        {"action": "record-design-approval", "approval_id": approval["approval_id"]}
    )
    _append_journal(
        run_dir,
        execution_id,
        "design-approval-recorded",
        transition_id,
        event_id=event_id,
        approval_id=approval["approval_id"],
        blocker_key=event["blocker_key"],
    )
    return {"created": created, "approval": approval}


def _load_design_approval(
    run_dir: Path,
    execution_id: str,
    approval_id: str,
    event: dict[str, Any],
    gate: dict[str, Any],
) -> dict[str, Any]:
    approval = _read_json(_approval_path(run_dir, execution_id, approval_id))
    rebuilt = build_design_approval(approval, event)
    if rebuilt != approval or rebuilt["approval_id"] != approval_id:
        raise RepairControlError("STATE_TAMPERED", "design approval digest is invalid")
    _verify_human_approval_source(run_dir, approval)
    if approval["design_gate_digest"] != _design_gate_digest(gate):
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED",
            "design approval is not bound to the admitted design change",
        )
    return approval


def _record_diagnosis_unlocked(
    run_dir: Path, payload: dict[str, Any]
) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    event_id = _bounded_string(payload.get("event_id"), "event_id", maximum=64)
    event = _load_event(run_dir, execution_id, event_id)
    helper_root = _repair_root(run_dir, execution_id) / "helpers" / event_id
    if helper_root.exists():
        import sys
        scripts = Path(__file__).resolve().parents[2] / "worktree/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        from workflow_diagnostics import require_reconciled
        from workflow_state import WorkflowError
        try:
            require_reconciled(run_dir, execution_id, event_id)
        except WorkflowError as error:
            raise RepairControlError(error.code, str(error)) from error
    diagnosis = build_diagnosis(payload, event)
    path = _diagnosis_path(run_dir, execution_id, diagnosis["diagnosis_id"])
    if path.exists() or path.is_symlink():
        existing = _read_json(path)
        if _identity_payload(existing, "diagnosis_id") != _identity_payload(
            diagnosis, "diagnosis_id"
        ):
            raise RepairControlError("STATE_TAMPERED", "diagnosis content changed")
        diagnosis = existing
        created = False
    else:
        created = _store_immutable(path, diagnosis, "diagnosis")
    control = _load_control(run_dir, execution_id)
    if control.get("current_event_id") != event_id:
        raise RepairControlError(
            "STATE_INVALID", "diagnosis event is not the current failure event"
        )
    transition_id = _digest(
        {"action": "record-diagnosis", "diagnosis_id": diagnosis["diagnosis_id"]}
    )
    if not created and control.get("current_diagnosis_id") == diagnosis["diagnosis_id"]:
        _append_journal(
            run_dir,
            execution_id,
            "diagnosis-recorded",
            transition_id,
            event_id=event_id,
            diagnosis_id=diagnosis["diagnosis_id"],
            blocker_key=diagnosis["blocker_key"],
        )
        _write_failure_log(run_dir, execution_id, control)
        return {"created": False, "diagnosis": diagnosis, "control": control}
    if control["active_blocker"]["blocker_key"] != diagnosis["blocker_key"]:
        raise RepairControlError(
            "STATE_INVALID", "diagnosis is not for the active blocker"
        )
    _archive_revalidation(run_dir, control, transition_id)
    control["current_event_id"] = event_id
    control["current_diagnosis_id"] = diagnosis["diagnosis_id"]
    control["current_classification_id"] = None
    control["revalidation"] = None
    control["status"] = "diagnosed"
    control["updated_at"] = diagnosis["created_at"]
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    _append_journal(
        run_dir,
        execution_id,
        "diagnosis-recorded",
        transition_id,
        event_id=event_id,
        diagnosis_id=diagnosis["diagnosis_id"],
        blocker_key=diagnosis["blocker_key"],
    )
    _write_failure_log(run_dir, execution_id, control)
    return {"created": created, "diagnosis": diagnosis, "control": control}


def _load_diagnosis(
    run_dir: Path, execution_id: str, diagnosis_id: str, event: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(diagnosis_id, str) or re.fullmatch(r"[0-9a-f]{64}", diagnosis_id) is None:
        raise RepairControlError("STATE_INVALID", "diagnosis identity is invalid")
    diagnosis = _read_json(_diagnosis_path(run_dir, execution_id, diagnosis_id))
    rebuilt = build_diagnosis(diagnosis, event)
    if (rebuilt != diagnosis or rebuilt["diagnosis_id"] != diagnosis_id
            or rebuilt["execution_id"] != execution_id):
        raise RepairControlError("STATE_TAMPERED", "diagnosis digest is invalid")
    return diagnosis


def _implementation_route(event: dict[str, Any]) -> tuple[str, str]:
    lifecycle = event["execution_lifecycle"]
    if lifecycle == "active_task":
        return "sdlc-implement-plan", "existing_task_attempt"
    if lifecycle in {"sealed", "promoted", "completed"}:
        return "sdlc-create-plan", "new_corrective_run_from_promoted_commit"
    return "sdlc-create-plan", "corrective_plan_v_next"


def _classification_from(
    event: dict[str, Any], diagnosis: dict[str, Any] | None
) -> dict[str, Any]:
    if diagnosis is None:
        proposed = event.get("proposed_classification")
        if (
            event["cause_status"] in {"proven", "high_confidence"}
            and proposed in CLASSIFICATIONS
        ):
            classification = str(proposed)
            source = "proven_failure_event"
            confidence = event["cause_status"]
        else:
            classification = (
                "EVALUATION_DEFECT"
                if event["phase"] in {"evaluation", "sdlc-evaluate", "uat"}
                else "UNKNOWN_DEFECT"
            )
            return {
                "classification": classification,
                "next_recommended_skill": "troubleshoot",
                "status": "diagnosis_required",
                "reason": "responsible cause is not yet proven",
                "confidence": event["cause_status"],
                "source": "failure_event",
                "corrective_mode": None,
                "invalidates": [],
            }
    else:
        if diagnosis["result"] in {"blocked_missing_evidence", "unresolved"}:
            return {
                "classification": "UNKNOWN_DEFECT",
                "next_recommended_skill": None,
                "status": diagnosis["result"],
                "reason": "diagnosis did not establish a repair owner",
                "confidence": diagnosis["confidence"],
                "source": "diagnosis",
                "corrective_mode": None,
                "invalidates": [],
            }
        classification = RESULT_TO_CLASSIFICATION[diagnosis["result"]]
        source = "diagnosis"
        confidence = diagnosis["confidence"]
    if classification == "DESIGN_DEFECT":
        gate = (
            diagnosis.get("design_gate")
            if diagnosis is not None
            else _validate_design_gate(event.get("design_gate"))
        )
        if diagnosis is not None:
            gate = _validate_design_gate(gate)
    else:
        gate = None
    if event.get("replanning"):
        expected = "PLAN_DEFECT" if event["replanning"]["kind"] == "plan" else "VALIDATION_DEFECT"
        if classification != expected:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replanning cause changed")
        route, corrective_mode, invalidates = "sdlc-create-plan", "revision_plan_repair", []
    elif event.get("post_source"):
        if classification != "VALIDATION_DEFECT":
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "post-source requires its validation cause")
        route, corrective_mode, invalidates = "sdlc-auto-steering", "post_source_validation_repair", []
    elif event.get("authored_source"):
        if classification != "VALIDATION_DEFECT":
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source requires its validation cause")
        route, corrective_mode, invalidates = "sdlc-validate-codes", "source_amendment_repair", []
    elif event["execution_lifecycle"] == "source_revision_pending":
        kind = event.get("pending_source", {}).get("kind")
        if classification != "VALIDATION_DEFECT" or kind not in {"owner-gap", "draft-format"}:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source requires its proven typed validation cause")
        route, corrective_mode, invalidates = (
            ("sdlc-create-design", "revision_draft_repair", []) if kind == "draft-format"
            else ("sdlc-validate-codes", "pending_source_owner_repair", [])
        )
    elif (classification == "VALIDATION_DEFECT" and event["execution_lifecycle"] == "prepared"
            and event["phase"] == "sdlc-tdd"):
        route, corrective_mode, invalidates = "sdlc-tdd", "initial_tdd_draft_repair", []
    elif (classification == "ENVIRONMENT_DEFECT" and event["execution_lifecycle"] == "prepared"
            and event["phase"] == "sdlc-tdd"):
        # Retry only the failed setup/collection at the retained initial draft.
        # This grants no TDD qualification, sealing or implementation dispatch.
        route, corrective_mode, invalidates = "sdlc-tdd", "initial_tdd_setup_retry", []
    elif classification == "VALIDATION_DEFECT" and event["execution_lifecycle"] == "unprepared":
        # Artifact validation before preparation cannot require an integration checkout.
        route = event["phase"] if event["phase"] in PREPARATION_VALIDATION_OWNERS else None
        corrective_mode = "phase_artifact_repair" if route else None
        invalidates = []
    elif classification == "IMPLEMENTATION_DEFECT" or (
        classification == "ENVIRONMENT_DEFECT"
        and event["execution_lifecycle"] == "active_task"
        and event["phase"] == "sdlc-implement-plan"
    ):
        route, corrective_mode = _implementation_route(event)
        invalidates = [
            "validation",
            "tests",
            "evaluation",
            "documentation",
            "alignment",
            "commit",
        ]
    elif classification == "DOCUMENTATION_DRIFT":
        if event["execution_lifecycle"] in {"sealed", "promoted", "completed"}:
            route, corrective_mode = _implementation_route(event)
            invalidates = ["validation", "tests", "evaluation", "documentation", "alignment", "commit"]
        else:
            route, corrective_mode = "sdlc-update-documents", None
            invalidates = ["documentation", "alignment", "commit"]
    elif classification == "TEST_DEFECT":
        route = "sdlc-tdd"
        if event.get("stopped_failure", {}).get("kind") == "candidate-test":
            if diagnosis is None or diagnosis["result"] != "test_defect":
                raise RepairControlError("DIAGNOSIS_INCOMPLETE", "candidate test repair requires its proven diagnosis")
            corrective_mode = "candidate_test_repair"
        else:
            corrective_mode = "test_revision" if event["execution_lifecycle"] == "active_task" else "test_repair"
        invalidates = ["tests", "evaluation", "documentation", "alignment", "commit"]
        if corrective_mode == "candidate_test_repair":
            invalidates = ["validation", *invalidates]
        if corrective_mode == "test_revision":
            invalidates = ["plan", "execution_preparation", "implementation", "validation", *invalidates]
    elif classification == "PLAN_DEFECT":
        route, corrective_mode = "sdlc-create-plan", "plan_v_next"
        invalidates = [
            "execution_preparation",
            "implementation",
            "validation",
            "tests",
            "evaluation",
            "documentation",
            "alignment",
            "commit",
        ]
    elif classification == "DESIGN_DEFECT":
        route, corrective_mode = "sdlc-create-design", "design_reconsideration"
        invalidates = [
            "plan",
            "execution_preparation",
            "implementation",
            "validation",
            "tests",
            "evaluation",
            "documentation",
            "alignment",
            "commit",
        ]
    elif classification == "SPEC_GAP":
        route, corrective_mode = "sdlc-create-requirements", "requirements_revision"
        invalidates = [
            "design",
            "plan",
            "execution_preparation",
            "implementation",
            "validation",
            "tests",
            "evaluation",
            "documentation",
            "alignment",
            "commit",
        ]
    elif classification == "EVALUATION_DEFECT":
        route, corrective_mode = "sdlc-evaluate", "evaluator_repair_same_commit"
        invalidates = ["evaluation"]
    elif (classification == "ENVIRONMENT_DEFECT"
          and event["phase"] in {"sdlc-implement-plan", "sdlc-uat-tests"}
          and event["execution_lifecycle"] != "active_task"
          and "task_acceptance" in event["evidence_digests"]):
        # The acceptance producer consumes a one-use charged dispatch bound to
        # this failure, reruns the exact frozen check and records its outcome.
        route, corrective_mode, invalidates = event["phase"], "acceptance_retry_same_tree", []
    elif classification == "ENVIRONMENT_DEFECT":
        surface = _environment_gate_surface(event["phase"])
        route, corrective_mode, invalidates = (
            None,
            "rerun_gate_same_commit" if surface is not None else None,
            [surface] if surface is not None else [],
        )
    else:
        route = DIRECT_ROUTES.get(classification)
        corrective_mode = None
        invalidates = []
    blocked = route is None
    return {
        "classification": classification,
        "next_recommended_skill": route,
        "status": "blocked" if blocked else "routed",
        "reason": (
            "unprepared validation has no supported phase owner"
            if classification == "VALIDATION_DEFECT" and blocked
            else f"{source} established {classification}"
        ),
        "confidence": confidence,
        "source": source,
        "corrective_mode": corrective_mode,
        "invalidates": invalidates,
        "design_admission": gate,
    }


def _classify_failure_unlocked(
    run_dir: Path,
    execution_id: str,
    event_id: str,
    diagnosis_id: str | None = None,
) -> dict[str, Any]:
    execution_id = _feature_id(execution_id)
    event = _load_event(run_dir, execution_id, event_id)
    if event.get("initial_tdd_continuation"):
        _initial_tdd_call("current", run_dir, event, _initial_tdd_call("historical", run_dir, event))
    if event.get("pending_source"):
        _pending_source_call("current", run_dir, event, _pending_source_call("historical", run_dir, event))
    if event.get("authored_source"):
        _authored_source_call("current", run_dir, event, _authored_source_call("historical", run_dir, event))
    if event.get("post_source"):
        _post_source_call("current", run_dir, event, _post_source_call("historical", run_dir, event))
    if event.get("prelaunch"):
        _prelaunch_call("current", run_dir, event, _prelaunch_call("historical", run_dir, event))
    if event.get("replanning"):
        _replanning_call("current", run_dir, event, _replanning_call("historical", run_dir, event))
    if "helper_qualification" in event["evidence_digests"] or event.get("recurrence") or event.get("stopped_failure"):
        _validate_worker_failure(run_dir, event)
    diagnosis = (
        _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
        if diagnosis_id
        else None
    )
    if event.get("initial_tdd_continuation") and diagnosis is not None and RESULT_TO_CLASSIFICATION[diagnosis["result"]] != "VALIDATION_DEFECT":
        raise RepairControlError("DIAGNOSIS_INCOMPLETE", "initial TDD continuation cannot change its admitted validation cause")
    if ((event.get("stopped_failure") or event.get("pending_source") or event.get("authored_source") or event.get("post_source") or event.get("replanning") or event.get("prelaunch")) and diagnosis is not None
            and RESULT_TO_CLASSIFICATION[diagnosis["result"]] != event["proposed_classification"]):
        raise RepairControlError("DIAGNOSIS_INCOMPLETE", "typed stopped diagnosis cannot change the admitted cause")
    if event.get("stopped_failure", {}).get("kind") == "candidate-test":
        proof = _stopped_call("historical", run_dir, event)
        if (diagnosis is None or diagnosis.get("result") != "test_defect"
                or sorted(_string_list(diagnosis.get("affected_files"), "affected_files"))
                != proof["parameters"]["files"]):
            raise RepairControlError("DIAGNOSIS_INCOMPLETE", "candidate test diagnosis must name exactly the admitted files")
        for field in ("bounded_repair_target", "required_regression_test"):
            _bounded_string(diagnosis.get(field), field)
    control = _load_control(run_dir, execution_id)
    if (
        control.get("current_event_id") != event_id
        or control["active_blocker"]["blocker_key"] != event["blocker_key"]
    ):
        raise RepairControlError("STATE_INVALID", "classification is not the current failure")
    history = control["route_history"]
    routed = _classification_from(event, diagnosis)
    design_admission = routed.get("design_admission")
    if (
        routed["classification"] == "DESIGN_DEFECT"
        and isinstance(design_admission, dict)
        and design_admission.get("approval_mode") == "human"
    ):
        approval_id = _bounded_string(
            design_admission.get("human_approval_id"),
            "human_approval_id",
            maximum=256,
        )
        _load_design_approval(run_dir, execution_id, approval_id, event, design_admission)
    if (history and history[-1].get("event_id") == event_id
            and history[-1].get("diagnosis_id") == diagnosis_id):
        record = _load_classification(run_dir, execution_id, history[-1]["classification_id"])
        # An owner repair may make this previously unsupported route available.
        # Append its new classification to the same issue; never rewrite the
        # old evidence, invent another failure or reset its accounting.
        reassess_setup = (
            record["status"] == control["status"] == "blocked"
            and record["classification"] == routed["classification"] == "ENVIRONMENT_DEFECT"
            and record["next_recommended_skill"] is None
            and routed.get("corrective_mode") == "initial_tdd_setup_retry"
            and not control["active_blocker"]["attempts"]
        )
        if not reassess_setup:
            return {"created": False, "classification": record, "control": control}
    inherited = _validated_invalidations(run_dir, execution_id, control["invalidations"])
    if routed["status"] == "routed":
        surfaces = set(routed["invalidates"]) | {item["surface"] for item in inherited}
        routed["invalidates"] = [surface for surface in REVALIDATION_ROUTES if surface in surfaces]
    record = {
        "schema": CLASSIFICATION_SCHEMA,
        "execution_id": execution_id,
        "event_id": event_id,
        "diagnosis_id": diagnosis_id,
        "blocker_key": event["blocker_key"],
        "inherited_invalidations": inherited,
        **routed,
    }
    record["classification_id"] = _digest(
        _identity_payload(record, "classification_id")
    )
    path = _classification_path(run_dir, execution_id, record["classification_id"])
    created = _store_immutable(path, record, "classification")
    if (
        not created
        and control["route_history"]
        and control["route_history"][-1].get("classification_id")
        == record["classification_id"]
    ):
        return {"created": False, "classification": record, "control": control}
    if control.get("current_event_id") != event_id:
        raise RepairControlError(
            "STATE_INVALID", "classification event is not the current failure event"
        )
    if control["active_blocker"]["blocker_key"] != event["blocker_key"]:
        raise RepairControlError(
            "STATE_INVALID", "classification is not for active blocker"
        )
    history = control["route_history"]
    semantic_key = "|".join(
        (
            record["classification"],
            str(record["next_recommended_skill"] or "stop"),
            event["blocker_key"],
        )
    )
    evidence_key = diagnosis_id or event_id
    duplicate = (
        history[-1]
        if history
        and history[-1].get("classification_id") == record["classification_id"]
        else None
    )
    if duplicate is None and len(history) >= 2:
        prior = history[-2]
        if (
            prior.get("semantic_key") == semantic_key
            and prior.get("evidence_key") == evidence_key
        ):
            record = dict(record)
            record["next_recommended_skill"] = None
            record["status"] = "blocked_semantic_cycle"
            record["reason"] = (
                "A-to-B-to-A routing repeated without semantic evidence progress"
            )
            record["classification_id"] = _digest(
                _identity_payload(record, "classification_id")
            )
            path = _classification_path(
                run_dir, execution_id, record["classification_id"]
            )
            created = _store_immutable(path, record, "classification")
            semantic_key = "|".join(
                (record["classification"], "stop", event["blocker_key"])
            )
    if duplicate is None:
        history.append(
            {
                "classification_id": record["classification_id"],
                "event_id": event_id,
                "diagnosis_id": diagnosis_id,
                "classification": record["classification"],
                "next_recommended_skill": record["next_recommended_skill"],
                "semantic_key": semantic_key,
                "evidence_key": evidence_key,
                "status": record["status"],
            }
        )
    _archive_revalidation(
        run_dir, control, _digest({"action": "classify", "classification_id": record["classification_id"]})
    )
    control["current_event_id"] = event_id
    control["current_diagnosis_id"] = diagnosis_id
    control["current_classification_id"] = record["classification_id"]
    control["revalidation"] = None
    control["status"] = record["status"]
    for item in record["invalidates"]:
        invalidation = {
            "event_id": event_id,
            "classification_id": record["classification_id"],
            "surface": item,
        }
        if invalidation not in control["invalidations"]:
            control["invalidations"].append(invalidation)
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    if record["status"] in {"blocked_missing_evidence", "unresolved"}:
        _continuation().record_issue(run_dir.resolve(), execution_id, control,
                                     reason=record["status"].upper())
    transition_id = _digest(
        {"action": "classify", "classification_id": record["classification_id"]}
    )
    if duplicate is None:
        _append_journal(
            run_dir,
            execution_id,
            "classification-recorded",
            transition_id,
            classification_id=record["classification_id"],
            event_id=event_id,
            diagnosis_id=diagnosis_id,
            blocker_key=event["blocker_key"],
        )
    _write_failure_log(run_dir, execution_id, control)
    return {
        "created": created and duplicate is None,
        "classification": record,
        "control": control,
    }


def _load_classification(
    run_dir: Path, execution_id: str, classification_id: str
) -> dict[str, Any]:
    if not isinstance(classification_id, str) or re.fullmatch(r"[0-9a-f]{64}", classification_id) is None:
        raise RepairControlError("STATE_INVALID", "classification identity is invalid")
    record = _read_json(_classification_path(run_dir, execution_id, classification_id))
    expected = _digest(_identity_payload(record, "classification_id"))
    if (record.get("schema") != CLASSIFICATION_SCHEMA or expected != classification_id
            or record.get("execution_id") != execution_id):
        raise RepairControlError("STATE_TAMPERED", "classification digest is invalid")
    diagnosis_id = record.get("diagnosis_id")
    if diagnosis_id is not None:
        event = _load_event(run_dir, execution_id, record.get("event_id"))
        _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
    inherited = _validated_invalidations(run_dir, execution_id, record.get("inherited_invalidations"))
    if record.get("status") == "routed" and any(
        item["surface"] not in record.get("invalidates", []) for item in inherited
    ):
        raise RepairControlError("STATE_TAMPERED", "classification dropped inherited obligations")
    if record.get("classification") == "CURRENT_CONTRACT_REVALIDATION":
        from workflow_current_revalidation import authority
        authority(run_dir, execution_id, record)
    return record


def worker_recovery_authority(
    run_dir: Path, execution_id: str, worker_result_sha256: str, integration_commit: str,
) -> dict[str, Any]:
    """Read the charged repair for one exact blocked active-task result."""
    execution_id = _feature_id(execution_id)
    if not isinstance(worker_result_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", worker_result_sha256) is None:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "blocked worker result identity is invalid")
    peer = _helper_peer_call("authority", run_dir, execution_id, worker_result_sha256, integration_commit)
    if peer is not None:
        return peer
    control = _load_control(run_dir, execution_id)
    classification_id = control.get("current_classification_id")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    mode = classification.get("corrective_mode")
    same_attempt = (
        classification.get("classification") in {"IMPLEMENTATION_DEFECT", "ENVIRONMENT_DEFECT"}
        and classification.get("next_recommended_skill") == "sdlc-implement-plan"
        and mode == "existing_task_attempt"
    ) or (
        classification.get("classification") == "VALIDATION_DEFECT"
        and classification.get("next_recommended_skill") == "sdlc-validate-codes"
        and mode is None
    ) or (
        classification.get("classification") == "TEST_DEFECT"
        and classification.get("next_recommended_skill") == "sdlc-tdd"
        and mode == "candidate_test_repair"
        and event.get("stopped_failure", {}).get("kind") == "candidate-test"
    )
    fingerprints = _validate_digests(_current_fingerprints(run_dir, execution_id), "current fingerprints")
    fingerprints_match = event.get("fingerprints") == fingerprints
    if not fingerprints_match:
        from workflow_unresolved_recovery import current as recovery_current
        if classification.get("classification") == "VALIDATION_DEFECT" or recovery_current(run_dir, execution_id) is not None:
            from workflow_support_revision import permits_fingerprint_transition
            fingerprints_match = permits_fingerprint_transition(run_dir, execution_id, event, fingerprints)
    current_binding = event.get("integration_commit") == integration_commit and fingerprints_match
    if not current_binding and classification.get("classification") == "VALIDATION_DEFECT":
        from workflow_baseline_revision import permits_transition
        current_binding = permits_transition(run_dir, execution_id, event, fingerprints, integration_commit)
    if (not same_attempt or classification.get("status") != "routed"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or event.get("execution_lifecycle") != "active_task"
            or not current_binding
            or event["evidence_digests"].get("worker_result") != "sha256:" + worker_result_sha256
            or control.get("current_event_id") != event["event_id"]
            or control.get("status") != "remediating"
            or control["active_blocker"].get("status") != "remediating"):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "blocked worker recovery is not classified for this result and target")
    attempts = control["active_blocker"].get("attempts")
    if not isinstance(attempts, list) or not attempts or not isinstance(attempts[-1], dict):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "blocked worker recovery has no counted dispatch")
    active = attempts[-1]
    dispatch_id = active.get("dispatch_id")
    if not isinstance(dispatch_id, str) or re.fullmatch(r"[0-9a-f]{64}", dispatch_id) is None:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "blocked worker dispatch identity is invalid")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt != active
            or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("blocker_key") != event["blocker_key"]
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "blocked worker repair dispatch is not active and exact")
    result = {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "classification": classification["classification"],
        "corrective_mode": mode, "integration_commit": integration_commit,
        "fingerprints": event["fingerprints"], "worker_result_receipt_sha256": worker_result_sha256,
    }
    if mode == "candidate_test_repair":
        result["candidate_test"] = _stopped_call("historical", run_dir, event)["candidate_test"]
    return result


def acceptance_retry_authority(run_dir: Path, execution_id: str, dispatch_id: str,
                               failure_sha256: str) -> dict[str, Any]:
    """Admit one already-budgeted repair dispatch for exact failed acceptance."""
    execution_id = _feature_id(execution_id)
    if re.fullmatch(r"[0-9a-f]{64}", dispatch_id) is None:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "invalid acceptance repair dispatch")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    classification = _load_classification(run_dir, execution_id, receipt["classification_id"])
    event = _load_event(run_dir, execution_id, classification["event_id"])
    control = _load_control(run_dir, execution_id)
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("event_id") != event["event_id"] or classification.get("status") != "routed"
            or event["evidence_digests"].get("task_acceptance") != "sha256:" + failure_sha256
            or control.get("status") != "remediating"
            or control.get("current_classification_id") != receipt["classification_id"]
            or receipt not in control["active_blocker"]["attempts"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "acceptance retry requires an active charged dispatch bound to its failure")
    return receipt


def composition_recovery_authority(
    run_dir: Path, execution_id: str, dispatch_id: str, failure_sha256: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Admit retirement of one exact failed aggregate, never product edits or a PASS."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (dispatch_id, failure_sha256)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "invalid composition recovery identity")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    classification = _load_classification(run_dir, execution_id, receipt["classification_id"])
    event = _load_event(run_dir, execution_id, classification["event_id"])
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("event_id") != event["event_id"] or classification.get("status") != "routed"
            or classification.get("classification") not in {
                "IMPLEMENTATION_DEFECT", "PLAN_DEFECT", "TEST_DEFECT", "VALIDATION_DEFECT", "ENVIRONMENT_DEFECT"}
            or event.get("execution_lifecycle") != "waves_completed"
            or event["evidence_digests"].get("composition_failure") != "sha256:" + failure_sha256
            or not classification.get("diagnosis_id")
            or receipt.get("diagnosis_id") != classification["diagnosis_id"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "composition recovery lacks an exact charged diagnosis")
    diagnosis = _load_diagnosis(run_dir, execution_id, classification["diagnosis_id"], event)
    if diagnosis.get("confidence") not in {"proven", "high_confidence"}:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "composition cause is not proven")
    if require_active:
        control = _load_control(run_dir, execution_id)
        if (control.get("status") != "remediating"
                or control.get("current_classification_id") != receipt["classification_id"]
                or receipt not in control["active_blocker"]["attempts"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "composition recovery dispatch is not active")
    return {"event_id": event["event_id"], "classification_id": receipt["classification_id"],
            "dispatch_id": dispatch_id, "diagnosis_id": classification["diagnosis_id"],
            "classification": classification["classification"], "integration_commit": event["integration_commit"],
            "plan_sha256": event["fingerprints"]["plan"], "failure_sha256": failure_sha256}


def integrated_wave_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Read canonical authority for retiring/correcting a failed integrated wave."""
    execution_id = _feature_id(execution_id)
    for value in (classification_id, dispatch_id):
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    if classification.get("classification") == "CURRENT_CONTRACT_REVALIDATION":
        from workflow_current_revalidation import authority
        return authority(run_dir, execution_id, classification, dispatch_id, active=require_active)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    diagnosis_id = classification.get("diagnosis_id")
    if (
        classification.get("classification") not in {"IMPLEMENTATION_DEFECT", "PLAN_DEFECT"}
        or classification.get("status") != "routed"
        or classification.get("execution_id") != execution_id
        or event.get("execution_id") != execution_id
        or event.get("execution_lifecycle") != "integrated_wave"
        or not diagnosis_id
    ):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "integrated repair is not classified")
    diagnosis = _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
    expected_result = {"IMPLEMENTATION_DEFECT": "localized_implementation_defect", "PLAN_DEFECT": "plan_defect"}
    if diagnosis.get("result") != expected_result[classification["classification"]] or diagnosis.get(
        "confidence"
    ) not in {"proven", "high_confidence"}:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "localized diagnosis is not proven")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (
        _digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
        or receipt.get("classification_id") != classification_id
        or receipt.get("event_id") != event["event_id"]
        or receipt.get("diagnosis_id") != diagnosis_id
        or receipt.get("remedy_scale") != "localized"
    ):
        raise RepairControlError("STATE_TAMPERED", "repair dispatch receipt is invalid")
    if require_active:
        control = _load_control(run_dir, execution_id)
        if (
            control.get("current_classification_id") != classification_id
            or control.get("status") != "remediating"
            or receipt not in control["active_blocker"]["attempts"]
        ):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "repair dispatch is not active")
    return {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "diagnosis_id": diagnosis_id,
        "classification": classification["classification"],
        "integration_commit": event["integration_commit"],
        "blocker_key": event["blocker_key"], "oracle": diagnosis["regression_oracle"],
    }


def observe_integrated_wave_repair(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
) -> dict[str, Any]:
    """Validate a pending repair's current lineage without granting execution authority."""
    authority = integrated_wave_authority(
        run_dir, execution_id, classification_id, dispatch_id, require_active=False,
    )
    control = _load_control(run_dir, execution_id)
    count = control.get("feature_dispatches")
    if (control.get("feature_dispatch_limit") is not None or type(count) is not int or count <= 0
            or count != len(list((_repair_root(run_dir, execution_id) / "dispatches").glob("*.json")))):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "observation repair budget is invalid")
    invalidations = _validated_invalidations(run_dir, execution_id, control["invalidations"])
    snapshots = [_load_suspension(run_dir, execution_id, identity)
                 for identity in control["suspended_repairs"]]
    contexts = [item["context"] for item in snapshots] + [control]
    counts = [item["feature_dispatches"] for item in snapshots] + [count]
    matched = False
    for index, context in enumerate(contexts):
        classification, attempt = _pending_repair(run_dir, execution_id, context)
        event = _load_event(run_dir, execution_id, context["current_event_id"])
        if event["integration_commit"] != authority["integration_commit"]:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "observation repair commit changed")
        obligations = [{"event_id": event["event_id"],
                        "classification_id": classification["classification_id"], "surface": surface}
                       for surface in classification["invalidates"]]
        if any(item not in invalidations for item in obligations):
            raise RepairControlError("STATE_TAMPERED", "observation repair obligations are missing")
        if (classification["classification_id"], attempt["dispatch_id"]) == (classification_id, dispatch_id):
            matched = True
        if index == len(snapshots):
            continue
        snapshot = snapshots[index]
        child = contexts[index + 1]
        interrupted = _load_event(run_dir, execution_id, snapshot["interruption_event_id"])
        if (type(counts[index]) is not int or type(counts[index + 1]) is not int
                or not 0 < counts[index] < counts[index + 1]
                or snapshot["dispatch_id"] != attempt["dispatch_id"]
                or interrupted["blocker_key"] != child["active_blocker"]["blocker_key"]
                or interrupted["integration_commit"] != authority["integration_commit"]
                or any(item not in invalidations for item in snapshot["invalidations"])):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "observation suspension lineage is invalid")
    if not matched:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "observed repair is not pending in the current lineage")
    if _read_json(_control_path(run_dir, execution_id)) != control:
        raise RepairControlError("STATE_TAMPERED", "repair control changed during observation")
    return authority


def prepared_design_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Admit an unmerged active-task design revision without expanding repair authority."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "design repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    diagnosis_id = classification.get("diagnosis_id")
    if (classification.get("classification") != "DESIGN_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("execution_id") != execution_id
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "active_task" or not diagnosis_id):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "active-task design repair is not classified")
    diagnosis = _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
    if (diagnosis.get("result") != "design_defect"
            or diagnosis.get("confidence") not in {"proven", "high_confidence"}):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "design diagnosis is not proven")
    gate = _validate_design_gate(diagnosis.get("design_gate"))
    if gate != classification.get("design_admission") or gate["affected_features"] != [execution_id]:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "design revision requires one admitted feature")
    if gate["approval_mode"] == "human":
        _load_design_approval(run_dir, execution_id, gate["human_approval_id"], event, gate)
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != diagnosis_id or receipt.get("remedy_scale") != "design"):
        raise RepairControlError("STATE_TAMPERED", "design dispatch receipt is invalid")
    if require_active:
        control = _load_control(run_dir, execution_id)
        if (control.get("current_classification_id") != classification_id
                or control.get("status") != "remediating"
                or receipt not in control["active_blocker"]["attempts"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "design dispatch is not active")
    return {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "diagnosis_id": diagnosis_id,
        "integration_commit": event["integration_commit"],
        "fingerprints": event["fingerprints"], "design_admission": gate,
    }


def completed_test_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    failure_sha256: str, *, require_active: bool = True,
) -> dict[str, Any]:
    """Bind a completed-candidate test edit to one counted retired composition.

    The Worktree owner separately verifies retirement, inherited file ownership,
    quiescence and exact reviewed bytes. This does not authorize ordinary edits.
    """
    authority = composition_recovery_authority(
        run_dir, execution_id, dispatch_id, failure_sha256, require_active=require_active)
    if authority["classification_id"] != classification_id:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed test classification changed")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    diagnosis = _load_diagnosis(run_dir, execution_id, classification["diagnosis_id"], event)
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    if (classification.get("classification") != "TEST_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("corrective_mode") != "test_repair"
            or classification.get("next_recommended_skill") != "sdlc-tdd"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("execution_id") != execution_id
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "waves_completed"
            or diagnosis.get("result") != "test_defect"
            or diagnosis.get("confidence") not in {"proven", "high_confidence"}
            or receipt.get("remedy_scale") != "localized"
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed test repair lacks exact proven TEST authority")
    if require_active:
        current, pending = _pending_repair(run_dir, execution_id, _load_control(run_dir, execution_id))
        if current != classification or pending != receipt:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed test dispatch is not the active counted attempt")
    return {**authority, "fingerprints": event["fingerprints"]}


def completed_test_pin_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    failure_sha256: str, *, require_active: bool = True, parent: dict | None = None,
) -> dict[str, Any]:
    """One counted post-seal final-check correction; never composition authority."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id, failure_sha256)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    diagnosis = _load_diagnosis(run_dir, execution_id, classification.get("diagnosis_id"), event)
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("remedy_scale") != "localized"
            or classification.get("classification") != "TEST_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("corrective_mode") != "test_repair"
            or classification.get("next_recommended_skill") != "sdlc-tdd"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("execution_id") != execution_id
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "waves_completed"
            or event.get("evidence_digests", {}).get("final_validation_receipt") != "sha256:" + failure_sha256
            or diagnosis.get("result") != "test_defect"
            or diagnosis.get("confidence") not in {"proven", "high_confidence"}):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin repair lacks exact proven TEST authority")
    if require_active:
        control = _load_control(run_dir, execution_id)
        current, pending = _pending_repair(run_dir, execution_id, control)
        if (current != classification or pending != receipt or control.get("status") != "remediating"
                or receipt.get("status") != "dispatched" or receipt.get("result") is not None
                or not control["suspended_repairs"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin dispatch or parent is not active")
        selected = control["suspended_repairs"][-1]
        frame = _load_suspension(run_dir, execution_id, selected)
        observed = {"suspension_id": selected, "dispatch_id": frame["dispatch_id"],
                    "context_sha256": _digest(frame["context"])}
        if parent is not None and parent != observed:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin parent changed")
        parent = observed
    if (not isinstance(parent, dict) or set(parent) != {"suspension_id", "dispatch_id", "context_sha256"}
            or any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
                   for value in parent.values())):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin parent binding is missing")
    frame = _load_suspension(run_dir, execution_id, parent["suspension_id"])
    _, pending_parent = _pending_repair(run_dir, execution_id, frame["context"])
    if (frame["dispatch_id"] != parent["dispatch_id"] or pending_parent["dispatch_id"] != parent["dispatch_id"]
            or _digest(frame["context"]) != parent["context_sha256"]
            or frame["interruption_event_id"] != event["event_id"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin parent provenance changed")
    return {"event_id": event["event_id"], "classification_id": classification_id,
            "dispatch_id": dispatch_id, "diagnosis_id": classification["diagnosis_id"],
            "integration_commit": event["integration_commit"], "fingerprints": event["fingerprints"],
            "failure_sha256": failure_sha256, "parent": parent}


def prepared_test_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Admit a counted test-only revision of a quiescent active worker wave."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "test repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    if (classification.get("classification") != "TEST_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("corrective_mode") != "test_revision"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("execution_id") != execution_id
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "active_task"):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "active-task test repair is not classified")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("STATE_TAMPERED", "test dispatch receipt is invalid")
    if require_active:
        control = _load_control(run_dir, execution_id)
        if (control.get("current_classification_id") != classification_id
                or control.get("status") != "remediating"
                or receipt not in control["active_blocker"]["attempts"]):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "test dispatch is not active")
    corrected = _worker_binding_call("corrected_authority", run_dir, execution_id, event, dispatch_id)
    return {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "diagnosis_id": classification.get("diagnosis_id"),
        "integration_commit": event["integration_commit"], "fingerprints": event["fingerprints"],
        **(corrected or {}),
    }


def prepared_validation_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Bind a counted mechanical baseline revision to its blocked worker evidence."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "validation repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    worker_result = event["evidence_digests"].get("worker_result")
    if (classification.get("classification") != "VALIDATION_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("next_recommended_skill") != "sdlc-validate-codes"
            or classification.get("corrective_mode") is not None
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("execution_id") != execution_id
            or classification.get("blocker_key") != event["blocker_key"]
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "active_task"
            or not isinstance(worker_result, str)
            or re.fullmatch(r"sha256:[0-9a-f]{64}", worker_result) is None):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "active-task validation repair is not classified")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("blocker_key") != event["blocker_key"]
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("STATE_TAMPERED", "validation dispatch receipt is invalid")
    if require_active:
        control = _load_control(run_dir, execution_id)
        current, pending = _pending_repair(run_dir, execution_id, control)
        if current != classification or pending != receipt:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "validation dispatch is not active")
    return {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "diagnosis_id": classification.get("diagnosis_id"),
        "integration_commit": event["integration_commit"], "fingerprints": event["fingerprints"],
        "worker_result_receipt_sha256": worker_result.removeprefix("sha256:"),
    }


def prepared_source_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Bind a source-input revision to a proven, counted specification gap."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "source repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    worker_result = event["evidence_digests"].get("worker_result")
    diagnosis_id = classification.get("diagnosis_id")
    if (classification.get("classification") != "SPEC_GAP"
            or classification.get("status") != "routed"
            or classification.get("next_recommended_skill") != "sdlc-create-requirements"
            or classification.get("corrective_mode") != "requirements_revision"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("execution_id") != execution_id
            or classification.get("blocker_key") != event["blocker_key"]
            or event.get("execution_id") != execution_id
            or event.get("execution_lifecycle") != "active_task"
            or not diagnosis_id or not isinstance(worker_result, str)
            or re.fullmatch(r"sha256:[0-9a-f]{64}", worker_result) is None):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "active-task source repair is not classified")
    diagnosis = _load_diagnosis(run_dir, execution_id, diagnosis_id, event)
    if (diagnosis.get("result") != "spec_gap"
            or diagnosis.get("confidence") not in {"proven", "high_confidence"}):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "source diagnosis is not proven")
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"] or receipt.get("diagnosis_id") != diagnosis_id
            or receipt.get("blocker_key") != event["blocker_key"]
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("STATE_TAMPERED", "source dispatch receipt is invalid")
    if require_active:
        control = _load_control(run_dir, execution_id)
        current, pending = _pending_repair(run_dir, execution_id, control)
        if current != classification or pending != receipt:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "source dispatch is not active")
    return {
        "event_id": event["event_id"], "classification_id": classification_id,
        "dispatch_id": dispatch_id, "diagnosis_id": diagnosis_id,
        "integration_commit": event["integration_commit"], "fingerprints": event["fingerprints"],
        "worker_result_receipt_sha256": worker_result.removeprefix("sha256:"),
    }


def prepared_pending_source_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Authorize only the counted pending-source helper owner, never publication."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    if (classification.get("classification") != "VALIDATION_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("next_recommended_skill") != "sdlc-validate-codes"
            or classification.get("corrective_mode") != "pending_source_owner_repair"
            or classification.get("blocker_key") != event["blocker_key"]
            or event.get("execution_lifecycle") != "source_revision_pending"
            or event.get("pending_source", {}).get("kind") != "owner-gap"):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source helper repair is not classified")
    proof = _pending_source_call("historical", run_dir, event)
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("blocker_key") != event["blocker_key"]
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("STATE_TAMPERED", "pending source repair dispatch changed")
    if require_active:
        control = _load_control(run_dir, execution_id)
        current, pending = _pending_repair(run_dir, execution_id, control)
        if current != classification or pending != receipt:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "pending source helper dispatch is not active")
        _pending_source_call("current", run_dir, event, proof)
    return {"event_id": event["event_id"], "classification_id": classification_id,
            "dispatch_id": dispatch_id, "pending_source_context": proof["pending_source_context"]}


def prepared_authored_source_authority(
    run_dir: Path, execution_id: str, classification_id: str, dispatch_id: str,
    *, require_active: bool = True,
) -> dict[str, Any]:
    """Authorize only the counted authored-source amendment owner, never publication."""
    execution_id = _feature_id(execution_id)
    if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
           for value in (classification_id, dispatch_id)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source repair identity is invalid")
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    if (classification.get("classification") != "VALIDATION_DEFECT"
            or classification.get("status") != "routed"
            or classification.get("confidence") not in {"proven", "high_confidence"}
            or classification.get("next_recommended_skill") != "sdlc-validate-codes"
            or classification.get("corrective_mode") != "source_amendment_repair"
            or classification.get("blocker_key") != event["blocker_key"]
            or event.get("execution_lifecycle") != "source_revision_pending"
            or not event.get("authored_source")):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source amendment repair is not classified")
    proof = _authored_source_call("historical", run_dir, event)
    receipt = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json")
    identity = {name: receipt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    if (_digest(identity) != dispatch_id or receipt.get("dispatch_id") != dispatch_id
            or receipt.get("classification_id") != classification_id
            or receipt.get("event_id") != event["event_id"]
            or receipt.get("diagnosis_id") != classification.get("diagnosis_id")
            or receipt.get("blocker_key") != event["blocker_key"]
            or receipt.get("status") != "dispatched" or receipt.get("result") is not None
            or receipt.get("remedy_scale") != "localized"):
        raise RepairControlError("STATE_TAMPERED", "authored source repair dispatch changed")
    if require_active:
        control = _load_control(run_dir, execution_id)
        current, pending = _pending_repair(run_dir, execution_id, control)
        if current != classification or pending != receipt:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "authored source amendment dispatch is not active")
        _authored_source_call("current", run_dir, event, proof)
    return {"event_id": event["event_id"], "classification_id": classification_id,
            "dispatch_id": dispatch_id, "authored_source_context": proof["authored_source_context"],
            "validation_observation": proof["validation"]}


def verify_authored_source_validation(run_dir, execution_id, classification_id, dispatch_id, observation_path):
    return _authored_source_call("verify_validation", run_dir, execution_id,
                                 classification_id, dispatch_id, observation_path)


def worker_verification_receipt(event: dict[str, Any]) -> str | None:
    """Select explicit worker provenance; a caller failure never invents it."""
    evidence = event["evidence_digests"]
    if "worker_result" not in evidence:
        return None
    value = evidence["worker_result"]
    if not isinstance(value, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", value) is None:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "inherited worker receipt is invalid")
    return value.removeprefix("sha256:")


def pending_verification_obligations(run_dir: Path, execution_id: str) -> dict[str, Any]:
    """Observe receipt-bound ENV contracts without granting repair effects.

    The source-revision owner holds its execution/repair locks while freezing
    this snapshot. Historical dispatches stay in their original suspensions.
    """
    execution_id = _feature_id(execution_id)
    control = _load_control(run_dir, execution_id)
    frames = [_load_suspension(run_dir, execution_id, identity)
              for identity in control["suspended_repairs"]]
    contexts = [frame["context"] for frame in frames] + [control]
    counts = [frame["feature_dispatches"] for frame in frames] + [control["feature_dispatches"]]
    for index, frame in enumerate(frames):
        interrupted = _load_event(run_dir, execution_id, frame["interruption_event_id"])
        _, dispatch = _pending_repair(run_dir, execution_id, frame["context"])
        if (interrupted["blocker_key"] != contexts[index + 1]["active_blocker"]["blocker_key"]
                or frame["dispatch_id"] != dispatch["dispatch_id"]
                or type(counts[index]) is not int or type(counts[index + 1]) is not int
                or not 0 < counts[index] < counts[index + 1]
                or any(item not in control["invalidations"] for item in frame["invalidations"])):
            raise RepairControlError("STATE_TAMPERED", "inherited repair lineage changed")
    obligations = []
    seen = set()
    for index, context in enumerate(contexts):
        if context["status"] != "remediating":
            continue
        classification, dispatch = _pending_repair(run_dir, execution_id, context)
        if dispatch["dispatch_id"] in seen:
            raise RepairControlError("STATE_TAMPERED", "inherited dispatch is duplicated")
        seen.add(dispatch["dispatch_id"])
        if (classification["classification"] != "ENVIRONMENT_DEFECT"
                or classification.get("corrective_mode") != "existing_task_attempt"):
            continue
        event = _load_event(run_dir, execution_id, dispatch["event_id"])
        if (classification["next_recommended_skill"] != "sdlc-implement-plan"
                or classification["confidence"] not in {"proven", "high_confidence"}
                or event["execution_lifecycle"] != "active_task"
                or event["phase"] != "sdlc-implement-plan"
                or dispatch["remedy_scale"] != "localized"):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "inherited environment contract is invalid")
        diagnosis = (_load_diagnosis(run_dir, execution_id, classification["diagnosis_id"], event)
                     if classification.get("diagnosis_id") else None)
        worker_result = worker_verification_receipt(event)
        if worker_result is None:
            # The complete suspension remains in the lineage. Its original
            # caller obligation still needs ordinary independent completion.
            continue
        identity = control["suspended_repairs"][index] if index < len(frames) else None
        obligations.append({
            "suspension_reference": f"repairs/{execution_id}/suspended/{identity}.json" if identity else None,
            "event": event, "classification": classification, "dispatch": dispatch, "diagnosis": diagnosis,
            "worker_result_receipt_sha256": worker_result,
            "verification_contract": {
                "original_environment_operation": event["operation"],
                "original_oracle": diagnosis["regression_oracle"] if diagnosis else event["reproduction"],
                "required_regression_test": diagnosis["required_regression_test"] if diagnosis else None,
                "requires_original_assignment_validation": True,
                "requires_normal_task_completion": True,
            },
        })
    proof = {"schema": "agentic-sdlc/pending-verification-obligations-v1", "execution_id": execution_id,
             "suspension_chain": control["suspended_repairs"], "contexts": obligations,
             "invalidations": _validated_invalidations(run_dir, execution_id, control["invalidations"])}
    _bounded_record(proof)
    if _read_json(_control_path(run_dir, execution_id)) != control:
        raise RepairControlError("STATE_TAMPERED", "repair control changed during obligation observation")
    return proof


def _budget_stop(blocker: dict[str, Any], trigger: str) -> None:
    blocker["status"] = "exhausted"
    blocker["stop_trigger"] = trigger


def _new_revalidation(
    classification: dict[str, Any], dispatch_id: str, *, source_continuation: dict | None = None,
    helper_continuation: dict | None = None, helper_proof: dict | None = None,
) -> dict[str, Any] | None:
    required: list[dict[str, str]] = []
    for surface in _effective_invalidations(classification, source_continuation):
        route = REVALIDATION_ROUTES.get(surface)
        if route is None:
            raise RepairControlError(
                "STATE_INVALID",
                f"invalidated surface has no deterministic route: {surface}",
            )
        required.append(
            {
                "surface": surface,
                "next_recommended_skill": route,
            }
        )
    if not required:
        return None
    projection = {
        "schema": "agentic-sdlc/revalidation-cursor-v2",
        "classification_id": classification["classification_id"],
        "repair_dispatch_id": dispatch_id,
        "required": required,
    }
    if source_continuation is not None:
        projection["source_continuation"] = source_continuation
    retained = 0
    integration_commit = None
    if helper_continuation is not None:
        if (not isinstance(helper_proof, dict) or helper_proof.get("required") != required
                or helper_proof.get("repair", {}).get("classification_id") != classification["classification_id"]
                or helper_proof["repair"].get("dispatch_id") != dispatch_id
                or not isinstance(helper_proof.get("retained_prefix"), list)
                or not 0 < len(helper_proof["retained_prefix"]) < len(required)):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation does not match the new cursor")
        projection["helper_continuation"] = helper_continuation
        projection["retained_prefix"] = helper_proof["retained_prefix"]
        retained = len(helper_proof["retained_prefix"])
        integration_commit = helper_proof["integration_commit"]
    elif helper_proof is not None:
        raise RepairControlError("STATE_TAMPERED", "helper proof has no immutable reference")
    return {
        **projection,
        "cursor_id": _digest(projection),
        "status": "pending",
        "cursor": retained,
        "completed_revalidation_ids": [],
        "integration_commit": integration_commit,
    }


def _begin_remediation_unlocked(
    run_dir: Path,
    execution_id: str,
    classification_id: str,
    remedy_scale: str,
    hypothesis: str,
    evidence_reference: str,
    active_seconds_delta: int = 0,
) -> dict[str, Any]:
    """Admit one bounded remediation dispatch and atomically count it."""

    execution_id = _feature_id(execution_id)
    classification = _load_classification(run_dir, execution_id, classification_id)
    if classification["status"] != "routed":
        raise RepairControlError(
            "REPAIR_NOT_AUTHORIZED", "classification does not authorize remediation"
        )
    if remedy_scale not in {"localized", "design"}:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "remedy_scale is invalid")
    if remedy_scale == "design" and classification["classification"] != "DESIGN_DEFECT":
        raise RepairControlError(
            "DESIGN_ADMISSION_DENIED", "only DESIGN_DEFECT can dispatch design repair"
        )
    if (
        remedy_scale == "localized"
        and classification["classification"] == "DESIGN_DEFECT"
    ):
        raise RepairControlError(
            "REPAIR_NOT_AUTHORIZED", "design defect cannot dispatch localized repair"
        )
    hypothesis = _bounded_string(hypothesis, "hypothesis")
    evidence_reference = _bounded_string(
        evidence_reference, "evidence_reference", maximum=1024
    )
    _validate_seconds(active_seconds_delta)
    control = _load_control(run_dir, execution_id)
    blocker = control["active_blocker"]
    if blocker["blocker_key"] != classification["blocker_key"]:
        raise RepairControlError(
            "STATE_INVALID", "classification blocker is not active"
        )
    duplicate = next(
        (
            attempt
            for attempt in blocker["attempts"]
            if attempt["classification_id"] == classification_id
            and attempt["hypothesis"] == hypothesis
            and attempt["evidence_reference"] == evidence_reference
            and attempt["remedy_scale"] == remedy_scale
        ),
        None,
    )
    if duplicate is not None:
        _store_immutable(
            _repair_root(run_dir, execution_id) / "dispatches" / f"{duplicate['dispatch_id']}.json",
            {**duplicate, "status": "dispatched", "result": None, "verification_reference": None},
            "repair dispatch",
        )
        transition_id = _digest(
            {"action": "dispatch", "dispatch_id": duplicate["dispatch_id"]}
        )
        _append_journal(
            run_dir,
            execution_id,
            "remediation-dispatch-committed",
            transition_id,
            dispatch_id=duplicate["dispatch_id"],
            blocker_key=blocker["blocker_key"],
        )
        return {"created": False, "attempt": duplicate, "control": control}
    event = _load_event(run_dir, execution_id, classification["event_id"])
    if event.get("initial_tdd_continuation"):
        if (classification["classification"] != "VALIDATION_DEFECT"
                or classification["next_recommended_skill"] != "sdlc-tdd"
                or classification.get("corrective_mode") != "initial_tdd_draft_repair" or remedy_scale != "localized"):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial TDD continuation retains its localized draft owner")
        _initial_tdd_call("current", run_dir, event, _initial_tdd_call("historical", run_dir, event))
    if event.get("pending_source"):
        _pending_source_call("current", run_dir, event, _pending_source_call("historical", run_dir, event))
    if event.get("authored_source"):
        _authored_source_call("current", run_dir, event, _authored_source_call("historical", run_dir, event))
    if event.get("post_source"):
        _post_source_call("current", run_dir, event, _post_source_call("historical", run_dir, event))
    if event.get("prelaunch"):
        _prelaunch_call("current", run_dir, event, _prelaunch_call("historical", run_dir, event))
    if event.get("replanning"):
        _replanning_call("current", run_dir, event, _replanning_call("historical", run_dir, event))
    if event["execution_lifecycle"] == "between_waves":
        _validate_between_waves_failure(run_dir, event)
        if event["operation"] == "prepare-project-selection" and (
                classification["classification"] != "WORKTREE_CONFLICT"
                or classification["next_recommended_skill"] != "sdlc-prepare-execution"
                or classification.get("corrective_mode") is not None or remedy_scale != "localized"):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "project-selection repair requires its preparation owner")
    if classification.get("classification") == "CURRENT_CONTRACT_REVALIDATION":
        from workflow_current_revalidation import authority
        authority(run_dir, execution_id, classification, active=True)
    elif _worker_bound(event):
        _validate_worker_failure(run_dir, event)
    blocker["active_seconds"] += active_seconds_delta
    if event["execution_lifecycle"] == "prepared":
        import repair_initial_wave
        if repair_initial_wave.selected(event):
            if (classification["classification"] != "VALIDATION_DEFECT"
                    or classification["next_recommended_skill"] != "sdlc-validate-codes"
                    or classification.get("corrective_mode") is not None or remedy_scale != "localized"):
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial wave requires localized validation repair")
            from types import SimpleNamespace
            repair_initial_wave.validate(SimpleNamespace(**globals()), run_dir, event, evidence_reference)
        else:
            engine = _workflow_engine()
            coordinator = engine._load_coordinator(run_dir, execution_id)
            from workflow_objectives import _writers_quiescent
            _writers_quiescent(run_dir)
            if (coordinator.get("status") != "prepared"
                    or engine.head(Path(coordinator["integration_worktree"])) != coordinator["integration_head"]
                    or any((run_dir / "execution" / execution_id / "assignments").rglob("*.json"))):
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial TDD repair requires prepared unsealed drafts with no workers")
            if (classification.get("corrective_mode") == "initial_tdd_setup_retry"
                    and (coordinator["integration_head"] != event["integration_commit"]
                         or remedy_scale != "localized")):
                raise RepairControlError("REPAIR_NOT_AUTHORIZED", "initial TDD setup retry requires its original head and fingerprints")
            if classification.get("corrective_mode") == "initial_tdd_setup_retry":
                _initial_setup_call("admit", run_dir, event, classification, evidence_reference)
    count = _issue_count(run_dir, execution_id, blocker["blocker_key"])
    blocker["total_attempts"] = max(blocker["total_attempts"], count)
    if blocker["total_attempts"] >= _continuation().REPAIR_ATTEMPTS_PER_ISSUE:
        _budget_stop(blocker, "attempt_limit")
        control["status"] = "exhausted"
        _write_json_atomic(_control_path(run_dir, execution_id), control)
        _queue_exhausted(run_dir, execution_id, control)
        raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "ten repairs for this issue are exhausted; recorded in Unresolved-queue")
    prior_attempts = _issue_attempts(run_dir, execution_id, blocker["blocker_key"])
    if prior_attempts:
        current_diagnosis = classification.get("diagnosis_id")
        uncertain_or_failed = [item for item in prior_attempts if item.get("result") != "succeeded"]
        if uncertain_or_failed and (not current_diagnosis or any(
                current_diagnosis == item.get("diagnosis_id") for item in uncertain_or_failed)):
            raise RepairControlError(
                "TROUBLESHOOT_REQUIRED",
                "a failed repair requires a new diagnosis before another remediation",
            )
        if any(item["hypothesis"] == hypothesis for item in prior_attempts):
            raise RepairControlError(
                "RETRY_EVIDENCE_REQUIRED", "retry hypothesis is not genuinely new"
            )
        if any(
            item["evidence_reference"] == evidence_reference
            for item in prior_attempts
        ):
            raise RepairControlError(
                "RETRY_EVIDENCE_REQUIRED", "retry evidence is not newly acquired"
            )
    ordinal = blocker["total_attempts"] + 1
    dispatch_id = _digest(
        {
            "blocker_key": blocker["blocker_key"],
            "ordinal": ordinal,
            "classification_id": classification_id,
            "remedy_scale": remedy_scale,
            "hypothesis": hypothesis,
            "evidence_reference": evidence_reference,
        }
    )
    attempt = {
        "dispatch_id": dispatch_id,
        "ordinal": ordinal,
        "blocker_key": blocker["blocker_key"],
        "classification_id": classification_id,
        "event_id": classification["event_id"],
        "diagnosis_id": classification.get("diagnosis_id"),
        "remedy_scale": remedy_scale,
        "hypothesis": hypothesis,
        "evidence_reference": evidence_reference,
        "status": "dispatched",
        "result": None,
        "verification_reference": None,
    }
    transition_id = _digest({"action": "dispatch", "dispatch_id": dispatch_id})
    _append_journal(
        run_dir,
        execution_id,
        "remediation-dispatch-intent",
        transition_id,
        dispatch_id=dispatch_id,
        blocker_key=blocker["blocker_key"],
    )
    blocker["attempts"].append(attempt)
    blocker["total_attempts"] += 1
    blocker[f"{remedy_scale}_attempts"] += 1
    blocker["status"] = "remediating"
    control["feature_dispatches"] += 1
    control["status"] = "remediating"
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    _store_immutable(
        _repair_root(run_dir, execution_id) / "dispatches" / f"{dispatch_id}.json",
        attempt, "repair dispatch",
    )
    _append_journal(
        run_dir,
        execution_id,
        "remediation-dispatch-committed",
        transition_id,
        dispatch_id=dispatch_id,
        blocker_key=blocker["blocker_key"],
    )
    _write_failure_log(run_dir, execution_id, control)
    return {"created": True, "attempt": attempt, "control": control}


def _completion_helper_continuation(run_dir, execution_id, dispatch_id, result, reference, control):
    saved_path = _repair_root(run_dir, execution_id) / "completions" / (dispatch_id + ".json")
    saved = _read_json(saved_path) if saved_path.exists() else None
    admitted = saved.get("helper_continuation") if saved is not None else None
    if admitted is not None:
        if (saved.get("sha256") != _digest({k: v for k, v in saved.items() if k != "sha256"})
                or saved.get("execution_id") != execution_id or saved.get("dispatch_id") != dispatch_id
                or saved.get("result") != result or reference is not None and reference != admitted):
            raise RepairControlError("STATE_TAMPERED", "completed helper continuation changed")
        reference = admitted
    elif saved is not None and reference is not None:
        raise RepairControlError("STATE_TAMPERED", "a saved completion cannot gain a continuation")
    if reference is None:
        prepared = _repair_root(run_dir, execution_id) / "helper-continuations" / (dispatch_id + ".json")
        if prepared.exists() or prepared.is_symlink():
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "prepared helper continuation requires its exact reference")
        return None, None
    if result != "succeeded" or control["suspended_repairs"] or dispatch_id in control["resumptions"]:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation requires terminal successful repair")
    completed = any(item["dispatch_id"] == dispatch_id and item.get("result") is not None
                    for item in control["active_blocker"]["attempts"])
    proof = _helper_continuation_call("verify", run_dir, execution_id, reference, current=not completed)
    if (proof["repair"] != {"event_id": control["current_event_id"],
                           "classification_id": control["current_classification_id"], "dispatch_id": dispatch_id}
            or proof["invalidations"] != control["invalidations"]):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation belongs to another repair")
    return reference, proof


def _completed_pin_qualification(run_dir, execution_id, dispatch_id, reference, control):
    """Fence the authenticated completed-final TEST route before any success write."""
    dispatch = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / (dispatch_id + ".json"))
    classification = _load_classification(run_dir, execution_id, dispatch["classification_id"])
    identity = {key: dispatch.get(key) for key in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    if (_digest(identity) != dispatch_id or dispatch.get("dispatch_id") != dispatch_id
            or dispatch.get("classification_id") != classification["classification_id"]
            or dispatch.get("event_id") != classification["event_id"]
            or dispatch.get("diagnosis_id") != classification.get("diagnosis_id")):
        raise RepairControlError("STATE_TAMPERED", "completed pin dispatch identity changed")
    completed = dispatch_id in control["resumptions"] or any(
        row["dispatch_id"] == dispatch_id and row.get("result") is not None
        for row in control["active_blocker"]["attempts"])
    path = _repair_root(run_dir, execution_id) / "completions" / (dispatch_id + ".json")
    saved = _read_json(path) if path.exists() else None
    admitted = saved.get("completed_test_pin_qualification") if saved is not None else None
    _workflow_engine()
    from workflow_completed_test_revision import completed_test_pin_completion_selected, verify_completed_test_pin_completion
    try:
        expected = completed_test_pin_completion_selected(run_dir, execution_id, dispatch_id, classification["classification_id"])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "completed pin owner selection is missing or inconsistent") from error
    expected = expected or admitted is not None
    if not expected:
        return None
    if saved is not None and (saved.get("sha256") != _digest({k: v for k, v in saved.items() if k != "sha256"})
            or saved.get("execution_id") != execution_id or saved.get("dispatch_id") != dispatch_id
            or saved.get("result") != "succeeded" or saved.get("verification_reference") != reference
            or admitted is None):
        raise RepairControlError("STATE_TAMPERED", "completed pin proof is missing or changed")
    if completed and saved is None:
        raise RepairControlError("STATE_TAMPERED", "completed pin qualification cannot be added after success")
    try:
        return verify_completed_test_pin_completion(run_dir, execution_id, dispatch_id, reference,
                                                    admitted=admitted, historical=completed)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, RecursionError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "exact completed pin seal and fresh final PASS required") from error


def _complete_remediation_unlocked(
    run_dir: Path,
    execution_id: str,
    dispatch_id: str,
    result: str,
    verification_reference: str,
    active_seconds_delta: int = 0,
    *, helper_continuation: dict | None = None,
) -> dict[str, Any]:
    if result not in {"failed_same_blocker", "failed_verification", "succeeded"}:
        raise RepairControlError("RECORD_INVALID", "remediation result is invalid")
    verification_reference = _bounded_string(
        verification_reference, "verification_reference", maximum=1024
    )
    _validate_seconds(active_seconds_delta)
    control = _load_control(run_dir, _feature_id(execution_id))
    pin_qualification = None
    if result == "succeeded":
        pin_qualification = _completed_pin_qualification(run_dir, execution_id, dispatch_id, verification_reference, control)
        dispatched = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / (dispatch_id + ".json"))
        selected = _load_classification(run_dir, execution_id, dispatched["classification_id"])
        if selected.get("corrective_mode") == "revision_plan_repair":
            selected_event = _load_event(run_dir, execution_id, selected["event_id"])
            if selected_event.get("replanning", {}).get("kind") == "draft-format":
                completed = dispatch_id in control["resumptions"] or any(
                    row["dispatch_id"] == dispatch_id and row.get("result") is not None
                    for row in control["active_blocker"]["attempts"])
                _replanning_call("verify_draft_completion", run_dir, selected_event, verification_reference,
                                 current=not completed)
        if selected.get("classification") == "CURRENT_CONTRACT_REVALIDATION":
            from workflow_current_revalidation import verify_completion
            verify_completion(run_dir, execution_id, dispatch_id, verification_reference)
        _worker_binding_call("verify_completion", run_dir, execution_id, dispatch_id, verification_reference, control)
    helper_continuation, helper_proof = _completion_helper_continuation(
        run_dir, execution_id, dispatch_id, result, helper_continuation, control,
    )
    prelaunch_claim = _prelaunch_call("completion", run_dir, execution_id, dispatch_id, result,
        completed=dispatch_id in control["resumptions"] or any(
            item["dispatch_id"] == dispatch_id and item.get("result") is not None
            for item in control["active_blocker"]["attempts"]))
    replacement_verification = _replacement_completion_proof(
        run_dir, execution_id, dispatch_id, result, verification_reference, active_seconds_delta,
        completed=dispatch_id in control["resumptions"] or any(
            item["dispatch_id"] == dispatch_id and item.get("result") is not None
            for item in control["active_blocker"]["attempts"]
        ),
    )
    resumption_id = control["resumptions"].get(dispatch_id)
    if resumption_id is not None:
        resumed = _load_resumption(run_dir, execution_id, resumption_id)
        completed = resumed.get("completed_attempt", {})
        if (_digest(resumed) != resumption_id or resumed.get("execution_id") != execution_id
                or completed.get("dispatch_id") != dispatch_id or completed.get("result") != result
                or completed.get("verification_reference") != verification_reference
                or resumed.get("active_seconds_delta") != active_seconds_delta):
            raise RepairControlError("STATE_TAMPERED", "completed interposed remediation changed")
        _append_journal(run_dir, execution_id, "remediation-completion-committed",
            _digest({"action": "complete", "dispatch_id": dispatch_id, "result": result}),
            dispatch_id=dispatch_id, blocker_key=completed["blocker_key"], result=result)
        _write_failure_log(run_dir, execution_id, control)
        return {"updated": False, "attempt": completed, "control": control,
                "resumed_dispatch_id": resumed["parent_dispatch_id"]}
    blocker = control["active_blocker"]
    attempt = next(
        (item for item in blocker["attempts"] if item["dispatch_id"] == dispatch_id),
        None,
    )
    if attempt is None:
        raise RepairControlError("STATE_INVALID", "remediation dispatch is unknown")
    classification = _load_classification(
        run_dir, _feature_id(execution_id), attempt["classification_id"]
    )
    if result == "succeeded" and classification.get("corrective_mode") == "initial_tdd_setup_retry":
        _initial_setup_call("completion", run_dir, execution_id, classification, attempt,
                            verification_reference, historical=attempt["result"] is not None)
    if attempt["result"] is not None:
        if (
            attempt["result"] == result
            and attempt["verification_reference"] == verification_reference
        ):
            cursor = control.get("revalidation")
            if result == "succeeded" and isinstance(cursor, dict) and (
                cursor.get("source_continuation") is not None
                or cursor.get("helper_continuation") is not None
                or any(row["surface"] not in classification["invalidates"] for row in control["invalidations"])
            ):
                _verify_revalidation_authority(run_dir, control, cursor, require_current_gate=False)
            if result == "failed_verification":
                saved = _read_json(_repair_root(run_dir, execution_id) / "completions" / (dispatch_id + ".json"))
                if (saved.get("schema") != "agentic-sdlc/repair-completion-v1"
                        or saved.get("execution_id") != execution_id or saved.get("dispatch_id") != dispatch_id
                        or saved.get("result") != result or saved.get("verification_reference") != verification_reference
                        or saved.get("active_seconds_delta") != active_seconds_delta
                        or saved.get("sha256") != _digest({k: v for k, v in saved.items() if k != "sha256"})
                        or not isinstance(saved.get("qualification"), dict)):
                    raise RepairControlError("STATE_TAMPERED", "failed qualification completion changed")
                _verify_failed_qualification(run_dir, execution_id, dispatch_id, verification_reference,
                                             admitted=saved["qualification"])
            transition_id = _digest(
                {
                    "action": "complete",
                    "dispatch_id": dispatch_id,
                    "result": result,
                }
            )
            _append_journal(
                run_dir,
                execution_id,
                "remediation-completion-committed",
                transition_id,
                dispatch_id=dispatch_id,
                blocker_key=blocker["blocker_key"],
                result=result,
            )
            return {"updated": False, "attempt": attempt, "control": control}
        raise RepairControlError("STATE_TAMPERED", "completed remediation changed")
    source_continuation = None
    parent_continuation = None
    if result == "succeeded":
        source_continuation = _source_invalidation_continuation(
            run_dir, execution_id, dispatch_id, classification, control["invalidations"], control=control,
        )
        # Preflight broader obligations before any completion intent. An exact
        # initial PLAN child carries obligations without claiming a source seal.
        if control["suspended_repairs"]:
            parent = _load_suspension(run_dir, execution_id, control["suspended_repairs"][-1])
            parent_classification, parent_attempt = _pending_repair(run_dir, execution_id, parent["context"])
            parent_continuation = _source_invalidation_continuation(run_dir, execution_id, parent_attempt["dispatch_id"],
                parent_classification, control["invalidations"], control=control,
                prospective_completion=_completion_record(execution_id, dispatch_id, result,
                    verification_reference, active_seconds_delta, replacement_verification=replacement_verification,
                    helper_continuation=helper_continuation, prelaunch_claim=prelaunch_claim,
                    completed_test_pin_qualification=pin_qualification))
            interrupted = _load_event(run_dir, execution_id, parent["interruption_event_id"])
            if interrupted["blocker_key"] != blocker["blocker_key"]:
                event = _load_event(run_dir, execution_id, control["current_event_id"])
                if event.get("replanning"):
                    _replanning_call("resumption_bridge", run_dir, event, parent, interrupted,
                                     count=control["feature_dispatches"])
                else:
                    _current_interruption_call(run_dir, event, parent, interrupted, dispatch_id)
    qualification = None
    next_revalidation = None
    if result == "succeeded":
        next_revalidation = _new_revalidation(
            classification, dispatch_id, source_continuation=source_continuation,
            helper_continuation=helper_continuation, helper_proof=helper_proof,
        )
    if result == "failed_verification":
        current_classification, pending = _pending_repair(run_dir, execution_id, control)
        setup_failure = (classification["classification"] == "ENVIRONMENT_DEFECT"
                         and classification["next_recommended_skill"] == "sdlc-tdd"
                         and classification.get("corrective_mode") == "initial_tdd_setup_retry")
        if (pending != attempt or current_classification != classification
                or (not setup_failure and (classification["classification"] != "VALIDATION_DEFECT"
                    or classification["next_recommended_skill"] != "sdlc-validate-codes"
                    or classification.get("corrective_mode") is not None))
                or attempt["remedy_scale"] != "localized"):
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "qualification requires the active helper or setup repair")
        qualification = _verify_failed_qualification(run_dir, execution_id, dispatch_id, verification_reference)
    if control["suspended_repairs"]:
        if control["status"] == "exhausted" or blocker["status"] == "exhausted":
            raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "interposed repair budget is exhausted")
        if (result == "succeeded"
                and _time_exhausted(blocker, active_seconds_delta)):
            blocker["active_seconds"] += active_seconds_delta
            _budget_stop(blocker, "time_limit")
            control["status"] = "exhausted"
            _write_json_atomic(_control_path(run_dir, execution_id), control)
            _write_failure_log(run_dir, execution_id, control)
            raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "interposed repair time limit reached")
    transition_id = _digest(
        {"action": "complete", "dispatch_id": dispatch_id, "result": result}
    )
    completion = _completion_record(execution_id, dispatch_id, result, verification_reference,
        active_seconds_delta, qualification=qualification, replacement_verification=replacement_verification,
        helper_continuation=helper_continuation, prelaunch_claim=prelaunch_claim,
        completed_test_pin_qualification=pin_qualification)
    prepared_resumption = None
    if any(isinstance(proof, dict) and proof.get("schema") == "agentic-sdlc/initial-plan-invalidation-continuation-v1"
           for proof in (source_continuation, parent_continuation)):
        projected = copy.deepcopy(control)
        projected_attempt = next(item for item in projected["active_blocker"]["attempts"]
                                 if item["dispatch_id"] == dispatch_id)
        _apply_completion_result(projected, projected_attempt, result, verification_reference,
                                 active_seconds_delta, next_revalidation)
        if parent_continuation is not None:
            prepared_resumption = _resumption_projection(run_dir, projected, projected_attempt,
                active_seconds_delta, initial_continuation=parent_continuation, pin_qualification=pin_qualification)
            _bounded_record(prepared_resumption[0])
            projected = prepared_resumption[1]
        _bounded_record(completion)
        _bounded_record(projected)
    _store_immutable(_repair_root(run_dir, execution_id) / "completions" / (dispatch_id + ".json"),
                     completion, "repair completion")
    _append_journal(
        run_dir,
        execution_id,
        "remediation-completion-intent",
        transition_id,
        dispatch_id=dispatch_id,
        blocker_key=blocker["blocker_key"],
    )
    _apply_completion_result(control, attempt, result, verification_reference, active_seconds_delta, next_revalidation)
    resumed_dispatch_id = None
    if result == "succeeded":
        resumed_dispatch_id = (_commit_resumption(run_dir, control, prepared_resumption)
            if prepared_resumption is not None else _resume_suspended_repair(run_dir, control, attempt, active_seconds_delta,
                                                                          pin_qualification=pin_qualification))
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    _append_journal(
        run_dir,
        execution_id,
        "remediation-completion-committed",
        transition_id,
        dispatch_id=dispatch_id,
        blocker_key=blocker["blocker_key"],
        result=result,
    )
    if control["status"] == "exhausted":
        _queue_exhausted(run_dir, execution_id, control)
    _write_failure_log(run_dir, execution_id, control)
    return {"updated": True, "attempt": attempt, "control": control,
            "resumed_dispatch_id": resumed_dispatch_id}


def _apply_completion_result(control, attempt, result, reference, seconds, revalidation):
    """Apply the identical completion projection during bounds preflight and commit."""
    blocker = control["active_blocker"]
    blocker["active_seconds"] += seconds
    attempt.update(status="completed", result=result, verification_reference=reference)
    if attempt["remedy_scale"] == "design":
        blocker["design_remediated"] = True
    if result == "succeeded":
        blocker["stop_trigger"] = None
        control["revalidation"] = revalidation
        blocker["status"] = control["status"] = "resolved" if revalidation is None else "revalidation_required"
    elif (blocker["total_attempts"] >= blocker["attempt_limit"]
          or (result == "failed_verification" and _time_exhausted(blocker))):
        _budget_stop(blocker, "time_limit" if result == "failed_verification" and _time_exhausted(blocker) else "attempt_limit")
        control["status"] = "exhausted"
    else:
        blocker["status"] = control["status"] = "diagnosis_required"


def _completion_record(execution, dispatch, result, reference, seconds, *, qualification=None,
                       replacement_verification=None, helper_continuation=None, prelaunch_claim=None,
                       completed_test_pin_qualification=None):
    value = {"schema": "agentic-sdlc/repair-completion-v1", "execution_id": execution,
             "dispatch_id": dispatch, "result": result,
             "verification_reference": reference, "active_seconds_delta": seconds}
    for key, proof in (("qualification", qualification), ("replacement_verification", replacement_verification),
                       ("helper_continuation", helper_continuation), ("prelaunch_claim", prelaunch_claim),
                       ("completed_test_pin_qualification", completed_test_pin_qualification)):
        if proof is not None:
            value[key] = proof
    value["sha256"] = _digest(value)
    return value


def _build_revalidation_evidence(
    payload: dict[str, Any], control: dict[str, Any]
) -> dict[str, Any]:
    if payload.get("schema") != REVALIDATION_EVIDENCE_SCHEMA:
        raise RepairControlError(
            "REVALIDATION_INVALID", "revalidation evidence schema is invalid"
        )
    execution_id = _feature_id(payload.get("execution_id"))
    if execution_id != control["execution_id"]:
        raise RepairControlError("REVALIDATION_INVALID", "revalidation feature changed")
    revalidation = control.get("revalidation")
    if not isinstance(revalidation, dict):
        raise RepairControlError(
            "REVALIDATION_INVALID", "repair has no active revalidation cursor"
        )
    surface = _bounded_string(payload.get("surface"), "surface", maximum=64)
    required = revalidation.get("required")
    matching = (
        next(
            (
                item
                for item in required
                if isinstance(item, dict) and item.get("surface") == surface
            ),
            None,
        )
        if isinstance(required, list)
        else None
    )
    if matching is None:
        raise RepairControlError(
            "REVALIDATION_INVALID", "surface is not invalidated by this repair"
        )
    integration_commit = _bounded_string(
        payload.get("integration_commit"),
        "integration_commit",
        maximum=64,
    ).lower()
    if COMMIT_RE.fullmatch(integration_commit) is None:
        raise RepairControlError(
            "REVALIDATION_INVALID", "integration_commit is not a full Git object ID"
        )
    evidence_digest = _bounded_string(
        payload.get("evidence_digest"), "evidence_digest", maximum=80
    )
    if DIGEST_RE.fullmatch(evidence_digest) is None:
        raise RepairControlError(
            "REVALIDATION_INVALID", "evidence_digest must be SHA-256"
        )
    record = {
        "schema": REVALIDATION_EVIDENCE_SCHEMA,
        "execution_id": execution_id,
        "event_id": control["current_event_id"],
        "classification_id": revalidation["classification_id"],
        "repair_dispatch_id": revalidation["repair_dispatch_id"],
        "cursor_id": revalidation["cursor_id"],
        "blocker_key": control["active_blocker"]["blocker_key"],
        "surface": surface,
        "next_recommended_skill": matching["next_recommended_skill"],
        "integration_commit": integration_commit,
        "fingerprints": _validate_digests(payload.get("fingerprints"), "fingerprints"),
        "evidence_reference": _bounded_string(
            payload.get("evidence_reference"),
            "evidence_reference",
            maximum=1024,
        ),
        "evidence_digest": evidence_digest,
        "recorded_at": _now(payload.get("recorded_at")),
    }
    _reject_sensitive(record)
    record["revalidation_id"] = _digest(_identity_payload(record, "revalidation_id"))
    return record


def _record_revalidation_unlocked(
    run_dir: Path, payload: dict[str, Any]
) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    control = _load_control(run_dir, execution_id)
    import repair_prerequisite_work
    repair_prerequisite_work.require_gates_available(run_dir, execution_id)
    record = _build_revalidation_evidence(payload, control)
    _verify_revalidation_evidence_source(run_dir, record)
    revalidation = control["revalidation"]
    revalidation_id = record["revalidation_id"]
    if revalidation_id in revalidation["completed_revalidation_ids"]:
        _verify_revalidation_authority(
            run_dir, control, record, require_current_gate=False
        )
        _store_immutable(
            _revalidation_path(run_dir, execution_id, revalidation_id),
            record,
            "revalidation evidence",
        )
        transition_id = _digest(
            {"action": "record-revalidation", "revalidation_id": revalidation_id}
        )
        _append_journal(
            run_dir,
            execution_id,
            "revalidation-recorded",
            transition_id,
            revalidation_id=revalidation_id,
            surface=record["surface"],
            blocker_key=record["blocker_key"],
        )
        return {"created": False, "revalidation": record, "control": control}
    _verify_revalidation_authority(run_dir, control, record)
    cursor = revalidation.get("cursor")
    required = revalidation.get("required")
    if (
        revalidation.get("status") != "pending"
        or not isinstance(cursor, int)
        or not isinstance(required, list)
        or cursor < 0
        or cursor >= len(required)
        or required[cursor].get("surface") != record["surface"]
    ):
        raise RepairControlError(
            "REVALIDATION_OUT_OF_ORDER",
            "revalidation must advance the authoritative invalidation cursor",
        )
    bound_commit = revalidation.get("integration_commit")
    if record["surface"] != "commit":
        if bound_commit is None:
            revalidation["integration_commit"] = record["integration_commit"]
        elif bound_commit != record["integration_commit"]:
            raise RepairControlError(
                "REVALIDATION_INVALID",
                "pre-commit revalidation evidence spans multiple integration commits",
            )
    created = _store_immutable(
        _revalidation_path(run_dir, execution_id, revalidation_id),
        record,
        "revalidation evidence",
    )
    revalidation["completed_revalidation_ids"].append(revalidation_id)
    revalidation["cursor"] += 1
    if revalidation["cursor"] == len(required):
        revalidation["status"] = "complete"
        control["status"] = "resolved"
        control["active_blocker"]["status"] = "resolved"
    else:
        control["status"] = "revalidation_required"
        control["active_blocker"]["status"] = "revalidation_required"
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    transition_id = _digest(
        {"action": "record-revalidation", "revalidation_id": revalidation_id}
    )
    _append_journal(
        run_dir,
        execution_id,
        "revalidation-recorded",
        transition_id,
        revalidation_id=revalidation_id,
        surface=record["surface"],
        blocker_key=record["blocker_key"],
    )
    _write_failure_log(run_dir, execution_id, control)
    return {"created": created, "revalidation": record, "control": control}


def _validate_seconds(value: Any) -> None:
    if type(value) is not int or value < 0:
        raise RepairControlError("BUDGET_INVALID", "active time must be a nonnegative integer")


def _interval_union(intervals: list[list[int]]) -> list[list[int]]:
    if not isinstance(intervals, list) or len(intervals) > 256:
        raise RepairControlError("BUDGET_INVALID", "diagnostic intervals are invalid")
    for interval in intervals:
        if (not isinstance(interval, list) or len(interval) != 2
                or any(type(value) is not int or value < 0 for value in interval)
                or interval[1] < interval[0]):
            raise RepairControlError("BUDGET_INVALID", "diagnostic interval is invalid")
    merged: list[list[int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _record_experiment_unlocked(
    run_dir: Path,
    execution_id: str,
    question: str,
    hypothesis: str,
    evidence_reference: str,
    information_gain: str,
    *,
    model_rebuilt: bool = False,
    active_seconds_delta: int = 0,
    active_intervals: list[list[int]] | None = None,
) -> dict[str, Any]:
    _validate_seconds(active_seconds_delta)
    if type(model_rebuilt) is not bool:
        raise RepairControlError("RECORD_INVALID", "model_rebuilt must be boolean")
    intervals = _interval_union([] if active_intervals is None else active_intervals)
    if active_intervals is not None and active_seconds_delta:
        raise RepairControlError("BUDGET_INVALID", "use intervals or a serial delta, never both")
    if information_gain not in {"decision_changing", "model_update", "low"}:
        raise RepairControlError("RECORD_INVALID", "information_gain is invalid")
    control = _load_control(run_dir, _feature_id(execution_id))
    blocker = control["active_blocker"]
    experiment = {
        "question": _bounded_string(question, "question"),
        "hypothesis": _bounded_string(hypothesis, "hypothesis"),
        "evidence_reference": _bounded_string(evidence_reference, "evidence_reference"),
        "information_gain": information_gain,
        "model_rebuilt": model_rebuilt,
    }
    experiment["experiment_id"] = _digest(experiment)
    experiment["active_seconds_delta"] = active_seconds_delta
    experiment["active_intervals"] = intervals
    duplicate = next((item for item in blocker["experiments"]
                      if item["experiment_id"] == experiment["experiment_id"]), None)
    if duplicate is not None:
        if any(duplicate.get(key) != value for key, value in experiment.items()):
            raise RepairControlError("RECORD_INVALID", "observation accounting changed on replay")
        if duplicate["outcome"] == "exhausted":
            raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "60-minute ceiling reached")
        return {"created": False, "experiment": duplicate, "control": control}
    if blocker["stop_trigger"] is not None or control["status"] == "exhausted":
        raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "diagnostic budget is exhausted")
    if blocker["model_rebuild_required"] and not model_rebuilt:
        raise RepairControlError("MODEL_REBUILD_REQUIRED",
                                 "three low-information experiments require a rebuilt model")
    previous = _interval_union([interval for item in blocker["experiments"]
                                for interval in item.get("active_intervals", [])])
    combined = _interval_union(previous + intervals)
    charged = active_seconds_delta + sum(end - start for start, end in combined) - sum(
        end - start for start, end in previous)
    blocker["active_seconds"] += charged
    exhausted = (blocker["time_limit_seconds"] is not None
                 and _time_exhausted(blocker))
    experiment.update(charged_seconds=charged, outcome="exhausted" if exhausted else "recorded")
    blocker["experiments"].append(experiment)
    if information_gain == "low":
        blocker["low_information_experiments"] += 1
        if blocker["low_information_experiments"] >= 3:
            blocker["model_rebuild_required"] = True
    elif model_rebuilt:
        blocker["model_rebuild_required"] = False
        blocker["low_information_experiments"] = 0
    if exhausted:
        _budget_stop(blocker, "time_limit")
        control["status"] = "exhausted"
    # Identity, exact charge and outcome are one atomic authoritative write.
    _write_json_atomic(_control_path(run_dir, execution_id), control)
    transition_id = _digest({"action": "experiment", "experiment_id": experiment["experiment_id"]})
    _append_journal(run_dir, execution_id, "diagnostic-experiment-recorded", transition_id,
                    experiment_id=experiment["experiment_id"], blocker_key=blocker["blocker_key"])
    if exhausted:
        raise RepairControlError("REPAIR_BUDGET_EXHAUSTED", "60-minute ceiling reached")
    return {"created": True, "experiment": experiment, "control": control}


def record_failure_event(run_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    if ({"recurrence", "initial_tdd_continuation", "stopped_failure", "pending_source", "authored_source", "post_source", "replanning"} & payload.keys()
            or payload.get("execution_lifecycle") in {"source_revision_pending", "post_source_revision", "revision_replanning"}):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "stopped evidence requires its typed capture")
    execution_id = _feature_id(payload.get("execution_id"))
    with _failure_transition_lock(run_dir, execution_id, worker_bound=(
            _worker_bound(payload) or payload.get("execution_lifecycle") == "between_waves")):
        return _record_failure_event_unlocked(run_dir, payload)


def record_design_approval(run_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    with _transition_lock(run_dir, execution_id):
        return _record_design_approval_unlocked(run_dir, payload)


def record_diagnosis(run_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    with _transition_lock(run_dir, execution_id):
        return _record_diagnosis_unlocked(run_dir, payload)


def classify_failure(
    run_dir: Path,
    execution_id: str,
    event_id: str,
    diagnosis_id: str | None = None,
) -> dict[str, Any]:
    event = _load_event(run_dir, execution_id, event_id)
    with _failure_transition_lock(run_dir, execution_id,
            worker_bound="helper_qualification" in event["evidence_digests"]
            or bool(event.get("recurrence")) or bool(event.get("initial_tdd_continuation")) or bool(event.get("stopped_failure"))
            or bool(event.get("pending_source")) or bool(event.get("authored_source")) or bool(event.get("post_source")) or bool(event.get("replanning"))):
        return _classify_failure_unlocked(run_dir, execution_id, event_id, diagnosis_id)


def begin_remediation(
    run_dir: Path,
    execution_id: str,
    classification_id: str,
    remedy_scale: str,
    hypothesis: str,
    evidence_reference: str,
    active_seconds_delta: int = 0,
) -> dict[str, Any]:
    # Classification/event records are immutable; reloaded under the repair lock.
    classification = _load_classification(run_dir, execution_id, classification_id)
    event = _load_event(run_dir, execution_id, classification["event_id"])
    import repair_initial_wave
    with _failure_transition_lock(run_dir, execution_id, worker_bound=(
            _worker_bound(event) or bool(event.get("initial_tdd_continuation")) or repair_initial_wave.selected(event)
            or event["execution_lifecycle"] in {"between_waves", "source_revision_pending", "post_source_revision", "revision_replanning"})):
        return _begin_remediation_unlocked(
            run_dir,
            execution_id,
            classification_id,
            remedy_scale,
            hypothesis,
            evidence_reference,
            active_seconds_delta,
        )


def complete_remediation(
    run_dir: Path,
    execution_id: str,
    dispatch_id: str,
    result: str,
    verification_reference: str,
    active_seconds_delta: int = 0,
    *, helper_continuation: dict | None = None,
) -> dict[str, Any]:
    with _completion_transition_lock(run_dir, execution_id, result):
        return _complete_remediation_unlocked(
            run_dir,
            execution_id,
            dispatch_id,
            result,
            verification_reference,
            active_seconds_delta,
            helper_continuation=helper_continuation,
        )


def prepare_helper_continuation(run_dir: Path, execution_id: str, dispatch_id: str, review_reference: dict) -> dict:
    """Qualify an exact installed repair without completing it or advancing gates."""
    with _completion_transition_lock(run_dir, execution_id, "succeeded"):
        _workflow_engine()
        from workflow_objectives import authorize_coordinator
        from workflow_transition import runtime_session_identity
        authorize_coordinator(run_dir, runtime_session_identity(), owner="agentic-sdlc")
        return _helper_continuation_call("prepare", run_dir, execution_id, dispatch_id, review_reference)


def _helper_peer_call(action, *args):
    """Keep exact peer coverage typed and separate from ordinary repair dispatches."""
    from types import SimpleNamespace
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        import repair_helper_peers
        return getattr(repair_helper_peers, action)(SimpleNamespace(**globals()), *args)
    except (WorkflowError, engine.ExecutionError, OSError, ValueError, KeyError, TypeError,
            ImportError, AttributeError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper peer evidence is missing or invalid") from error


def qualify_helper_operations(run_dir: Path, execution_id: str, dispatch_id: str, review_path: Path) -> dict:
    _workflow_engine()
    from workflow_transition import runtime_session_identity
    return _helper_peer_call("qualify", run_dir, execution_id, dispatch_id, review_path, runtime_session_identity())


def publish_helper_peer_coverage(run_dir: Path, review_path: Path) -> dict:
    _workflow_engine()
    from workflow_transition import runtime_session_identity
    return _helper_peer_call("publish", run_dir, review_path, runtime_session_identity())


@contextmanager
def _completion_transition_lock(run_dir, execution_id, result):
    # Decide whether an execution exists under its project lock, so a concurrent
    # source preparation cannot add a carry between selection and completion.
    # Unprepared repairs do not create a synthetic execution just to lock it.
    _workflow_engine()
    from workflow_state import WorkflowError, lock
    try:
        with lock(run_dir.parent):
            registered = (run_dir / "execution" / _feature_id(execution_id)).exists()
            with _failure_transition_lock(
                run_dir, execution_id, worker_bound=registered or result == "failed_verification",
            ):
                yield
    except WorkflowError as error:
        raise RepairControlError(error.code, str(error)) from error


def _source_obligation_call(action, *args, **kwargs):
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        import workflow_source_obligations
        return getattr(workflow_source_obligations, action)(*args, **kwargs)
    except (WorkflowError, engine.ExecutionError, OSError, ValueError, KeyError, TypeError, ImportError, AttributeError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replacement verification is missing or invalid") from error


def _test_obligation_call(action, *args, **kwargs):
    engine = _workflow_engine()
    from workflow_state import WorkflowError
    try:
        import workflow_test_obligations
        return getattr(workflow_test_obligations, action)(*args, **kwargs)
    except (WorkflowError, engine.ExecutionError, OSError, ValueError, KeyError, TypeError, ImportError, AttributeError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "test replacement verification is missing or invalid") from error


def _source_invalidation_continuation(
    run_dir, execution_id, dispatch_id, classification, invalidations, *, admitted=None, historical=False,
    control=None, prospective_completion=None,
):
    current = _validated_invalidations(run_dir, execution_id, invalidations)
    broader = any(row["surface"] not in classification["invalidates"] for row in current)
    if not broader:
        if admitted is not None:
            raise RepairControlError("STATE_TAMPERED", "source continuation is unrelated to these obligations")
        return None
    if historical and admitted is None:
        raise RepairControlError("STATE_TAMPERED", "broader source continuation proof is missing")
    test_schema = "workflow/test-invalidation-continuation-v1"
    initial_schema = "agentic-sdlc/initial-plan-invalidation-continuation-v1"
    current_schema = "workflow/current-contract-revalidation-v1/obligation-continuation"
    current_proof = None
    if admitted is None or admitted.get("schema") == current_schema:
        from workflow_current_revalidation import observe_obligations
        current_proof = observe_obligations(run_dir, execution_id, dispatch_id,
            admitted=admitted, prospective_completion=prospective_completion)
    if current_proof is not None:
        proof = current_proof
    elif (admitted is not None and admitted.get("schema") == initial_schema
            or admitted is None and _initial_plan_call("eligible", run_dir, execution_id, classification)):
        proof = _initial_plan_call("observe", run_dir, execution_id, dispatch_id, classification, current,
            control=control, prospective_completion=prospective_completion, admitted=admitted)
    elif admitted is not None and admitted.get("schema") == test_schema:
        proof = _test_obligation_call("observe_test_invalidation_continuation", run_dir, execution_id,
                                     dispatch_id, admitted=admitted)
    else:
        proof = _source_obligation_call("observe_source_invalidation_continuation", run_dir, execution_id,
                                       dispatch_id, admitted=admitted)
        if proof is None and admitted is None:
            proof = _test_obligation_call("observe_test_invalidation_continuation", run_dir, execution_id,
                                         dispatch_id)
    if (not isinstance(proof, dict) or proof.get("schema") not in {
            "workflow/source-invalidation-continuation-v1", test_schema, initial_schema, current_schema}
            or proof.get("parent_dispatch_id") != dispatch_id
            or (admitted is not None and admitted != proof)):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "broader obligations lack an exact sealed revision continuation")
    frozen = _validated_invalidations(run_dir, execution_id, proof.get("invalidations"))
    surfaces = {row["surface"] for row in frozen}
    if (any(row not in current for row in frozen)
            or any(row["surface"] not in surfaces for row in current)
            or any(surface not in surfaces for surface in classification["invalidates"])):
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "source continuation does not cover the full invalidation union")
    _bounded_record(proof)
    return proof


def _effective_invalidations(classification, continuation):
    if continuation is None:
        return classification.get("invalidates", [])
    surfaces = set(classification["invalidates"]) | {row["surface"] for row in continuation["invalidations"]}
    return [surface for surface in REVALIDATION_ROUTES if surface in surfaces]


def _carried_verification_required(run_dir, execution_id, dispatch_id):
    required = _source_obligation_call("carried_verification_required", run_dir, execution_id, dispatch_id)
    if type(required) is not bool:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replacement obligation inventory is invalid")
    if not required:
        required = _test_obligation_call("carried_verification_required", run_dir, execution_id, dispatch_id)
        if type(required) is not bool:
            raise RepairControlError("REPAIR_NOT_AUTHORIZED", "test replacement obligation inventory is invalid")
    return required


def _verify_replacement_verification(run_dir, execution_id, dispatch_id, reference, *, admitted=None):
    test_reference = isinstance(reference, str) and reference.startswith(f"execution/{execution_id}/test-obligations/")
    observe = _test_obligation_call if test_reference else _source_obligation_call
    proof = observe("observe_replacement_verification", run_dir, execution_id, dispatch_id,
                    reference, admitted=admitted)
    expected = "workflow/test-replacement-verification-v1" if test_reference else "workflow/source-replacement-verification-v1"
    if not isinstance(proof, dict) or proof.get("schema") != expected:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "replacement verification schema is invalid")
    if admitted is not None and proof != admitted:
        raise RepairControlError("STATE_TAMPERED", "replacement verification changed during replay")
    _bounded_record(proof)
    return proof


def _replacement_completion_proof(run_dir, execution_id, dispatch_id, result, reference, seconds, *, completed):
    if not isinstance(dispatch_id, str) or re.fullmatch(r"[0-9a-f]{64}", dispatch_id) is None:
        raise RepairControlError("RECORD_INVALID", "completion dispatch identity is invalid")
    if result != "succeeded":
        return None
    path = _repair_root(run_dir, execution_id) / "completions" / (dispatch_id + ".json")
    saved = _read_json(path) if path.exists() or path.is_symlink() else None
    admitted = saved.get("replacement_verification") if saved else None
    dispatch = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / (dispatch_id + ".json"))
    identity = {name: dispatch.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference"
    )}
    classification = _load_classification(run_dir, execution_id, dispatch.get("classification_id"))
    if (_digest(identity) != dispatch_id or dispatch.get("dispatch_id") != dispatch_id
            or dispatch.get("event_id") != classification["event_id"]
            or dispatch.get("blocker_key") != classification["blocker_key"]
            or dispatch.get("diagnosis_id") != classification.get("diagnosis_id")
            or dispatch.get("status") != "dispatched" or dispatch.get("result") is not None):
        raise RepairControlError("STATE_TAMPERED", "completion dispatch authority changed")
    # Only this typed class can carry an original assignment requirement.
    # An unrelated helper repair can finish while a source seal is pending.
    if (classification["classification"] != "ENVIRONMENT_DEFECT"
            or classification.get("corrective_mode") != "existing_task_attempt"):
        if admitted is not None:
            raise RepairControlError("STATE_TAMPERED", "replacement proof belongs to another repair kind")
        return None
    required = _carried_verification_required(run_dir, execution_id, dispatch_id)
    if not required and admitted is None:
        return None
    if not required:
        raise RepairControlError("STATE_TAMPERED", "completed replacement obligation disappeared")
    if completed and saved is None:
        raise RepairControlError("STATE_TAMPERED", "completed replacement proof is missing")
    if saved is not None and (
        saved.get("schema") != "agentic-sdlc/repair-completion-v1"
        or saved.get("execution_id") != execution_id or saved.get("dispatch_id") != dispatch_id
        or saved.get("result") != result or saved.get("verification_reference") != reference
        or saved.get("active_seconds_delta") != seconds
        or saved.get("sha256") != _digest({key: value for key, value in saved.items() if key != "sha256"})
        or not isinstance(admitted, dict)
    ):
        raise RepairControlError("STATE_TAMPERED", "replacement completion proof changed")
    return _verify_replacement_verification(run_dir, execution_id, dispatch_id, reference, admitted=admitted)


def _verify_failed_qualification(run_dir, execution_id, dispatch_id, reference, *, admitted=None):
    dispatch = _read_json(_repair_root(run_dir, execution_id) / "dispatches" / (dispatch_id + ".json"))
    classification = _load_classification(run_dir, execution_id, dispatch["classification_id"])
    if classification.get("corrective_mode") == "initial_tdd_setup_retry":
        receipt = _initial_setup_call("completion", run_dir, execution_id, classification, dispatch,
            reference, historical=admitted is not None, expected_outcome="failed")
        proof = {"initial_setup_receipt_sha256": _digest(receipt)}
        if admitted is not None and admitted != proof:
            raise RepairControlError("STATE_TAMPERED", "failed initial setup receipt changed")
        return proof
    _workflow_engine()
    from workflow_state import WorkflowError
    from workflow_support_revision import verify_failed_qualification
    from workflow_transition import runtime_session_identity
    try:
        return verify_failed_qualification(run_dir, execution_id, dispatch_id, reference,
                                          runtime_session_identity(), admitted=admitted)
    except (WorkflowError, OSError, ValueError, KeyError, TypeError) as error:
        raise RepairControlError("REPAIR_NOT_AUTHORIZED", "helper qualification proof is missing or invalid") from error


def record_experiment(
    run_dir: Path,
    execution_id: str,
    question: str,
    hypothesis: str,
    evidence_reference: str,
    information_gain: str,
    *,
    model_rebuilt: bool = False,
    active_seconds_delta: int = 0,
    active_intervals: list[list[int]] | None = None,
    expected_event_id: str | None = None,
    expected_blocker_key: str | None = None,
) -> dict[str, Any]:
    with _transition_lock(run_dir, execution_id):
        if expected_event_id is not None or expected_blocker_key is not None:
            current = _load_control(run_dir, execution_id)
            if (current["current_event_id"] != expected_event_id
                    or current["active_blocker"]["blocker_key"] != expected_blocker_key):
                raise RepairControlError("RECORD_INVALID", "diagnostic observation belongs to a historical blocker")
        return _record_experiment_unlocked(
            run_dir,
            execution_id,
            question,
            hypothesis,
            evidence_reference,
            information_gain,
            model_rebuilt=model_rebuilt,
            active_seconds_delta=active_seconds_delta,
            active_intervals=active_intervals,
        )


def record_revalidation(run_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    execution_id = _feature_id(payload.get("execution_id"))
    with _transition_lock(run_dir, execution_id):
        return _record_revalidation_unlocked(run_dir, payload)


def record_environment_recovery(
    run_dir: Path, payload: dict[str, Any]
) -> dict[str, Any]:
    """Resolve a completed-wave environment block after its unchanged gate passes."""
    execution_id = _feature_id(payload.get("execution_id"))
    with _transition_lock(run_dir, execution_id):
        control = _load_control(run_dir, execution_id)
        classification = _load_classification(
            run_dir, execution_id, control["current_classification_id"]
        )
        event = _load_event(run_dir, execution_id, control["current_event_id"])
        surface = _environment_gate_surface(event["phase"])
        invalidations = [
            {
                "event_id": event["event_id"],
                "classification_id": classification["classification_id"],
                "surface": surface,
            }
        ]
        if (
            payload.get("schema") != "agentic-sdlc/environment-recovery-v2"
            or payload.get("event_id") != event["event_id"]
            or payload.get("classification_id") != classification["classification_id"]
            or classification["event_id"] != event["event_id"]
            or classification["blocker_key"] != control["active_blocker"]["blocker_key"]
            or classification["classification"] != "ENVIRONMENT_DEFECT"
            or classification["corrective_mode"] != "rerun_gate_same_commit"
            or classification["status"] != "blocked"
            or classification["invalidates"] != [surface]
            or surface not in REVALIDATION_ROUTES
            or event["execution_lifecycle"] != "waves_completed"
            or control["status"] not in {"blocked", "resolved"}
            or control.get("revalidation") is not None
            or control.get("invalidations")
            != ([] if control["status"] == "resolved" else invalidations)
            or control["active_blocker"]["attempts"]
            or control["active_blocker"]["stop_trigger"] is not None
            or payload.get("surface") != surface
            or payload.get("integration_commit") != event["integration_commit"]
            or payload.get("fingerprints") != event["fingerprints"]
        ):
            raise RepairControlError(
                "ENVIRONMENT_RECOVERY_INVALID",
                "recovery is not the active unchanged environment gate",
            )
        record = {
            "schema": "agentic-sdlc/environment-recovery-v2",
            "execution_id": execution_id,
            "event_id": event["event_id"],
            "classification_id": classification["classification_id"],
            "surface": surface,
            "next_recommended_skill": REVALIDATION_ROUTES[surface],
            "integration_commit": event["integration_commit"],
            "fingerprints": event["fingerprints"],
            "invalidations": invalidations,
            "evidence_reference": _bounded_string(
                payload.get("evidence_reference"), "evidence_reference", maximum=1024
            ),
            "evidence_digest": _bounded_string(
                payload.get("evidence_digest"), "evidence_digest", maximum=80
            ),
            "recorded_at": _now(payload.get("recorded_at")),
        }
        if DIGEST_RE.fullmatch(record["evidence_digest"]) is None:
            raise RepairControlError(
                "ENVIRONMENT_RECOVERY_INVALID", "invalid evidence digest"
            )
        _reject_sensitive(record)
        _verify_revalidation_evidence_source(run_dir, record)
        coordinator = _load_private_state_json(
            run_dir / "execution" / execution_id / "coordinator.json",
            "execution coordinator",
        )
        head = _current_revalidation_commit(run_dir, execution_id, surface)
        worktree = Path(coordinator["integration_worktree"])
        if (
            coordinator.get("status") != "integrated"
            or coordinator.get("active_wave") is not None
            or not isinstance(coordinator.get("cleanup_retained"), list)
            or coordinator.get("integration_head") != head
            or head != record["integration_commit"]
            or _git_output(
                worktree, ["symbolic-ref", "--short", "HEAD"], "integration branch"
            )
            != coordinator.get("integration_branch")
            or _git_output(worktree, ["status", "--porcelain"], "integration status")
            or _current_fingerprints(run_dir, execution_id) != record["fingerprints"]
        ):
            raise RepairControlError(
                "ENVIRONMENT_RECOVERY_INVALID",
                "recovery requires the clean unchanged integrated checkpoint",
            )
        _verify_protected_cleanup(run_dir, coordinator)
        record["recovery_id"] = _digest(_identity_payload(record, "recovery_id"))
        recovery_id = record["recovery_id"]
        if (
            control["status"] == "resolved"
            and control.get("environment_recovery_id") != recovery_id
        ):
            raise RepairControlError(
                "STATE_TAMPERED", "resolved environment recovery changed"
            )
        path = (
            _control_path(run_dir, execution_id).parent
            / "environment-recoveries"
            / f"{recovery_id}.json"
        )
        created = _store_immutable(path, record, "environment recovery")
        control["status"] = "resolved"
        control["active_blocker"]["status"] = "resolved"
        control["environment_recovery_id"] = recovery_id
        # The sole invalidated gate has passed. Preserve its history in the
        # immutable recovery above, leaving no pending gate in the projection.
        control["invalidations"] = []
        _write_json_atomic(_control_path(run_dir, execution_id), control)
        _append_journal(
            run_dir,
            execution_id,
            "environment-recovery-recorded",
            recovery_id,
            recovery_id=recovery_id,
            event_id=event["event_id"],
        )
        _write_failure_log(run_dir, execution_id, control)
        return {"created": created, "recovery": record, "control": control}


def refresh_revalidation_routes(
    run_dir: Path, execution_id: str, expected_cursor: str, evidence_reference: str
) -> dict[str, Any]:
    """Invalidate pending gate progress after an owner-route policy repair."""
    execution_id = _feature_id(execution_id)
    if re.fullmatch(r"[0-9a-f]{64}", expected_cursor) is None:
        raise RepairControlError("STATE_INVALID", "expected cursor is invalid")
    evidence_reference = _bounded_string(
        evidence_reference, "evidence_reference", maximum=1024
    )
    _reject_sensitive(evidence_reference)
    with _transition_lock(run_dir, execution_id):
        control = _load_control(run_dir, execution_id)
        previous = control.get("revalidation")
        if not isinstance(previous, dict):
            raise RepairControlError("STATE_INVALID", "no revalidation cursor")
        classification = _load_classification(
            run_dir, execution_id, previous["classification_id"]
        )
        continuation = _source_invalidation_continuation(
            run_dir, execution_id, previous["repair_dispatch_id"], classification, control["invalidations"],
            admitted=previous.get("source_continuation"), historical=True,
        )
        fresh = _new_revalidation(classification, previous["repair_dispatch_id"], source_continuation=continuation)
        if fresh is None:
            raise RepairControlError("STATE_INVALID", "no invalidated gates")
        # Validate the immutable repair authority independently of the old route
        # names. Old routes are never accepted as executable gate owners.
        _verify_revalidation_authority(
            run_dir,
            {**control, "revalidation": fresh},
            fresh,
            require_current_gate=False,
        )
        if classification["classification_id"] != control["current_classification_id"]:
            raise RepairControlError("STATE_TAMPERED", "classification changed")
        archive_path = (
            _repair_root(run_dir, execution_id)
            / "route-refreshes"
            / f"{expected_cursor}.json"
        )
        transition_id = _digest(
            {
                "action": "refresh-revalidation-routes",
                "previous_cursor": expected_cursor,
                "next_cursor": fresh["cursor_id"],
            }
        )
        if previous["cursor_id"] != expected_cursor:
            archive = _read_json(archive_path)
            _verify_cursor_progress(run_dir, execution_id, archive["previous"])
            if (
                previous["cursor_id"] != fresh["cursor_id"]
                or archive.get("next_cursor_id") != fresh["cursor_id"]
                or archive.get("evidence_reference") != evidence_reference
                or archive.get("previous", {}).get("cursor_id") != expected_cursor
            ):
                raise RepairControlError("STATE_TAMPERED", "cursor refresh changed")
            changed = False
        else:
            projection = {
                key: previous.get(key)
                for key in (
                    "schema",
                    "classification_id",
                    "repair_dispatch_id",
                    "required",
                )
            }
            if "source_continuation" in previous:
                projection["source_continuation"] = previous["source_continuation"]
            helper = _verify_cursor_progress(run_dir, execution_id, previous)
            retained = len(helper["retained_prefix"]) if helper is not None else 0
            if helper is not None:
                projection["helper_continuation"] = previous["helper_continuation"]
                projection["retained_prefix"] = previous["retained_prefix"]
            required = previous.get("required")
            completed = previous.get("completed_revalidation_ids")
            cursor = previous.get("cursor")
            if (
                control["status"] != "revalidation_required"
                or previous.get("status") != "pending"
                or _digest(projection) != expected_cursor
                or not isinstance(required, list)
                or any(not isinstance(item, dict) for item in required)
                or [item.get("surface") for item in required]
                != [item["surface"] for item in fresh["required"]]
                or required == fresh["required"]
                or not isinstance(completed, list)
                or type(cursor) is not int
                or cursor != retained + len(completed)
                or not 0 <= cursor < len(required)
            ):
                raise RepairControlError(
                    "STATE_INVALID", "only pending route-policy drift can be refreshed"
                )
            for index, record_id in enumerate(completed, start=retained):
                if (
                    not isinstance(record_id, str)
                    or re.fullmatch(r"[0-9a-f]{64}", record_id) is None
                ):
                    raise RepairControlError("STATE_TAMPERED", "invalid gate identity")
                record = _read_json(_revalidation_path(run_dir, execution_id, record_id))
                if (
                    _digest(_identity_payload(record, "revalidation_id")) != record_id
                    or record.get("cursor_id") != expected_cursor
                    or record.get("surface") != required[index]["surface"]
                ):
                    raise RepairControlError("STATE_TAMPERED", "prior gate changed")
            archive = {
                "schema": "agentic-sdlc/revalidation-route-refresh-v2",
                "previous": previous,
                "next_cursor_id": fresh["cursor_id"],
                "evidence_reference": evidence_reference,
            }
            _store_immutable(archive_path, archive, "route refresh")
            _append_journal(run_dir, execution_id, "route-refresh-intent", transition_id)
            control["revalidation"] = fresh
            _write_json_atomic(_control_path(run_dir, execution_id), control)
            changed = True
        _append_journal(run_dir, execution_id, "route-refresh-committed", transition_id)
        _write_failure_log(run_dir, execution_id, control)
        return {"updated": changed, "control": control}


def _write_failure_log(run_dir: Path, execution_id: str, control: dict[str, Any]) -> None:
    path = run_dir.resolve() / "evidence" / execution_id / "failure-log.md"
    blocker = control["active_blocker"]
    lines = [
        f"# {execution_id} Failure Log",
        "",
        "<!-- Derived from failure-event-v2, diagnosis-v3, and repair-control-v3. -->",
        "",
        f"- Active blocker: `{blocker['blocker_key']}`",
        f"- Status: `{control['status']}`",
        f"- Current event: `{control['current_event_id']}`",
        f"- Current diagnosis: `{control['current_diagnosis_id'] or 'none'}`",
        f"- Feature repair dispatches (observed total, no shared ceiling): `{control['feature_dispatches']}`",
        f"- Blocker attempts: `{blocker['total_attempts']}` / `{blocker['attempt_limit']}`",
        f"- Active time: `{blocker['active_seconds']}` / `{blocker['time_limit_seconds']}` seconds",
        "",
    ]
    revalidation = control.get("revalidation")
    if isinstance(revalidation, dict):
        cursor = int(revalidation.get("cursor", 0) or 0)
        required = revalidation.get("required", [])
        next_surface = (
            required[cursor].get("surface")
            if isinstance(required, list) and cursor < len(required)
            else "complete"
        )
        lines.extend(
            [
                "## Revalidation",
                "",
                f"- Status: `{revalidation.get('status')}`",
                f"- Cursor: `{cursor}` / `{len(required)}`",
                f"- Next invalidated surface: `{next_surface}`",
                "",
            ]
        )
    lines.extend(["## Routes", ""])
    if control["route_history"]:
        for route in control["route_history"]:
            lines.append(
                "- "
                f"`{route['classification']}` -> "
                f"`{route['next_recommended_skill'] or 'stop'}` "
                f"({route['status']})"
            )
    else:
        lines.append("- None recorded.")
    lines.extend(["", "## Remediation Attempts", ""])
    if blocker["attempts"]:
        for attempt in blocker["attempts"]:
            lines.append(
                "- "
                f"attempt-{attempt['ordinal']}: `{attempt['remedy_scale']}` "
                f"`{attempt['status']}` / `{attempt['result'] or 'pending'}`"
            )
    else:
        lines.append("- None recorded.")
    lines.extend(["", "## Invalidated Evidence", ""])
    if control["invalidations"]:
        for invalidation in control["invalidations"]:
            lines.append(f"- `{invalidation['surface']}`")
    else:
        lines.append("- None.")
    lines.append("")
    _reject_sensitive(lines)
    _reject_unsafe_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _load_input(path: Path) -> dict[str, Any]:
    candidate = path.expanduser().absolute()
    if candidate.is_symlink():
        raise RepairControlError("STATE_INVALID", "input record is symlinked")
    try:
        value = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepairControlError("STATE_INVALID", "input record is unreadable") from exc
    if not isinstance(value, dict):
        raise RepairControlError("STATE_INVALID", "input record is not an object")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in (
        "record-failure",
        "record-diagnosis",
        "record-approval",
        "record-revalidation",
        "record-environment-recovery",
    ):
        command = subparsers.add_parser(name, allow_abbrev=False)
        command.add_argument("--run-dir", type=Path, required=True)
        command.add_argument(
            "--input", type=Path, required=True,
            help="JSON record; created_at uses YYYY-MM-DDTHH:MM:SSZ (whole-second UTC)",
        )
    capture = subparsers.add_parser("capture-worker-failure", allow_abbrev=False)
    capture.add_argument("--run-dir", type=Path, required=True)
    capture.add_argument("--execution", required=True)
    capture.add_argument("--wave", required=True)
    capture.add_argument("--task", required=True)
    capture.add_argument("--receipt-sha256", required=True)
    capture.add_argument("--input", type=Path, required=True)
    binding = subparsers.add_parser("publish-worker-binding-correction", allow_abbrev=False)
    binding.add_argument("--run-dir", type=Path, required=True)
    binding.add_argument("--execution", required=True)
    binding.add_argument("--dispatch", required=True)
    binding.add_argument("--review", type=Path, required=True)
    binding.add_argument("--helper-review", type=Path, required=True)
    prelaunch = subparsers.add_parser("capture-prelaunch-failure", allow_abbrev=False)
    prelaunch.add_argument("--run-dir", type=Path, required=True)
    prelaunch.add_argument("--execution", required=True)
    prelaunch.add_argument("--wave", required=True)
    prelaunch.add_argument("--task", required=True)
    prelaunch.add_argument("--input", type=Path, required=True)
    prelaunch.add_argument("--finding", type=Path, required=True)
    prelaunch.add_argument("--review", type=Path, required=True)
    replan = subparsers.add_parser("capture-replan-failure", allow_abbrev=False)
    replan.add_argument("--run-dir", type=Path, required=True)
    replan.add_argument("--execution", required=True)
    replan.add_argument("--input", type=Path, required=True)
    replan.add_argument("--observation", type=Path, required=True)
    replan.add_argument("--kind", choices=("plan", "owner-gap", "draft-format"), required=True)
    replan.add_argument("--review", type=Path)
    post_source = subparsers.add_parser("capture-post-source-failure", allow_abbrev=False)
    post_source.add_argument("--run-dir", type=Path, required=True)
    post_source.add_argument("--execution", required=True)
    post_source.add_argument("--input", type=Path, required=True)
    post_source.add_argument("--observation", type=Path, required=True)
    post_source.add_argument("--kind", choices=("owner-gap", "inventory-capacity"), required=True)
    post_source.add_argument("--review", type=Path)
    authored_source = subparsers.add_parser("capture-authored-source-failure", allow_abbrev=False)
    authored_source.add_argument("--run-dir", type=Path, required=True)
    authored_source.add_argument("--execution", required=True)
    authored_source.add_argument("--input", type=Path, required=True)
    authored_source.add_argument("--observation", type=Path, required=True)
    authored_source.add_argument("--amendment", type=Path, required=True)
    authored_source.add_argument("--review", type=Path)
    pending_source = subparsers.add_parser("capture-pending-source-failure", allow_abbrev=False)
    pending_source.add_argument("--run-dir", type=Path, required=True)
    pending_source.add_argument("--execution", required=True)
    pending_source.add_argument("--input", type=Path, required=True)
    pending_source.add_argument("--observation", type=Path, required=True)
    pending_source.add_argument("--kind", choices=("owner-gap", "draft-format"), required=True)
    pending_source.add_argument("--review", type=Path)
    recurrence = subparsers.add_parser("capture-suspended-recurrence", allow_abbrev=False)
    recurrence.add_argument("--run-dir", type=Path, required=True)
    recurrence.add_argument("--execution", required=True)
    recurrence.add_argument("--wave", required=True)
    recurrence.add_argument("--task", required=True)
    recurrence.add_argument("--receipt-sha256", required=True)
    recurrence.add_argument("--input", type=Path, required=True)
    recurrence.add_argument("--review", type=Path, required=True)
    initial_tdd = subparsers.add_parser("capture-initial-tdd-continuation", allow_abbrev=False)
    initial_tdd.add_argument("--run-dir", type=Path, required=True)
    initial_tdd.add_argument("--execution", required=True)
    initial_tdd.add_argument("--input", type=Path, required=True)
    initial_tdd.add_argument("--review", type=Path, required=True)
    setup_retry = subparsers.add_parser("retry-initial-tdd-setup", allow_abbrev=False)
    setup_retry.add_argument("--run-dir", type=Path, required=True)
    setup_retry.add_argument("--execution", required=True)
    setup_retry.add_argument("--dispatch", required=True)
    for name in ("capture-reviewed-worker-failure", "capture-candidate-test-failure"):
        stopped = subparsers.add_parser(name, allow_abbrev=False)
        stopped.add_argument("--run-dir", type=Path, required=True)
        stopped.add_argument("--execution", required=True)
        stopped.add_argument("--wave", required=True)
        stopped.add_argument("--task", required=True)
        stopped.add_argument("--receipt-sha256", required=True)
        stopped.add_argument("--input", type=Path, required=True)
        if name == "capture-reviewed-worker-failure":
            stopped.add_argument("--review", type=Path, required=True)
        else:
            stopped.add_argument("--file", action="append", required=True)
    refresh = subparsers.add_parser("refresh-revalidation-routes", allow_abbrev=False)
    refresh.add_argument("--run-dir", type=Path, required=True)
    refresh.add_argument("--execution", required=True)
    refresh.add_argument("--expected-cursor", required=True)
    refresh.add_argument("--evidence-reference", required=True)
    classify = subparsers.add_parser("classify", allow_abbrev=False)
    classify.add_argument("--run-dir", type=Path, required=True)
    classify.add_argument("--execution", required=True)
    classify.add_argument("--event", required=True)
    classify.add_argument("--diagnosis")
    dispatch = subparsers.add_parser("dispatch", allow_abbrev=False)
    dispatch.add_argument("--run-dir", type=Path, required=True)
    dispatch.add_argument("--execution", required=True)
    dispatch.add_argument("--classification", required=True)
    dispatch.add_argument(
        "--remedy-scale", choices=("localized", "design"), required=True
    )
    dispatch.add_argument("--hypothesis", required=True)
    dispatch.add_argument("--evidence-reference", required=True)
    dispatch.add_argument("--active-seconds", type=int, default=0)
    complete = subparsers.add_parser("complete", allow_abbrev=False)
    complete.add_argument("--run-dir", type=Path, required=True)
    complete.add_argument("--execution", required=True)
    complete.add_argument("--dispatch", required=True)
    complete.add_argument(
        "--result", choices=("failed_same_blocker", "failed_verification", "succeeded"), required=True
    )
    complete.add_argument("--verification-reference", required=True)
    complete.add_argument("--active-seconds", type=int, default=0)
    complete.add_argument("--helper-continuation", type=Path)
    helper = subparsers.add_parser("prepare-helper-continuation", allow_abbrev=False)
    helper.add_argument("--run-dir", type=Path, required=True)
    helper.add_argument("--execution", required=True)
    helper.add_argument("--dispatch", required=True)
    helper.add_argument("--review-reference", type=Path, required=True)
    qualify = subparsers.add_parser("qualify-helper-operations", allow_abbrev=False)
    qualify.add_argument("--run-dir", type=Path, required=True)
    qualify.add_argument("--execution", required=True)
    qualify.add_argument("--dispatch", required=True)
    qualify.add_argument("--review", type=Path, required=True)
    peers = subparsers.add_parser("publish-helper-peer-coverage", allow_abbrev=False)
    peers.add_argument("--run-dir", type=Path, required=True)
    peers.add_argument("--review", type=Path, required=True)
    prerequisite = subparsers.add_parser("begin-prerequisite-work", allow_abbrev=False)
    prerequisite.add_argument("--run-dir", type=Path, required=True)
    prerequisite.add_argument("--execution", required=True)
    prerequisite.add_argument("--cursor", required=True)
    completed_prerequisite = subparsers.add_parser("complete-prerequisite-work", allow_abbrev=False)
    completed_prerequisite.add_argument("--run-dir", type=Path, required=True)
    completed_prerequisite.add_argument("--execution", required=True)
    completed_prerequisite.add_argument("--receipt-sha256", required=True)
    return parser


def prerequisite_work(run_dir, execution_id, identity, *, completing=False):
    engine = _workflow_engine()
    from workflow_transition import runtime_session_identity
    from workflow_state import WorkflowError
    import repair_prerequisite_work
    try:
        operation = repair_prerequisite_work.complete if completing else repair_prerequisite_work.begin
        return operation(run_dir, execution_id, identity, runtime_session_identity())
    except (WorkflowError, engine.ExecutionError) as exc:
        raise RepairControlError(exc.code, str(exc)) from exc


def main() -> int:
    args = _parser().parse_args()
    try:
        if args.command == "record-failure":
            result = record_failure_event(args.run_dir, _load_input(args.input))
        elif args.command == "capture-worker-failure":
            result = capture_worker_failure(args.run_dir, args.execution, args.wave,
                                            args.task, args.receipt_sha256, _load_input(args.input))
        elif args.command == "publish-worker-binding-correction":
            result = publish_worker_binding_correction(args.run_dir, args.execution, args.dispatch,
                                                       args.review, args.helper_review)
        elif args.command == "capture-prelaunch-failure":
            result = capture_prelaunch_failure(args.run_dir, args.execution, args.wave, args.task,
                                               _load_input(args.input), args.finding, args.review)
        elif args.command == "capture-replan-failure":
            result = capture_replan_failure(args.run_dir, args.execution, _load_input(args.input),
                args.observation, kind=args.kind, helper_review=args.review)
        elif args.command == "capture-post-source-failure":
            result = capture_post_source_failure(args.run_dir, args.execution, _load_input(args.input),
                args.observation, kind=args.kind, helper_review=args.review)
        elif args.command == "capture-authored-source-failure":
            result = capture_authored_source_failure(args.run_dir, args.execution, _load_input(args.input),
                                                     args.observation, args.amendment, helper_review=args.review)
        elif args.command == "capture-pending-source-failure":
            result = capture_pending_source_failure(args.run_dir, args.execution, _load_input(args.input),
                args.observation, kind=args.kind, helper_review=args.review)
        elif args.command == "capture-suspended-recurrence":
            result = capture_suspended_recurrence(args.run_dir, args.execution, args.wave,
                args.task, args.receipt_sha256, _load_input(args.input), args.review)
        elif args.command == "capture-initial-tdd-continuation":
            result = capture_initial_tdd_continuation(args.run_dir, args.execution,
                _load_input(args.input), args.review)
        elif args.command == "capture-reviewed-worker-failure":
            result = capture_reviewed_worker_failure(args.run_dir, args.execution, args.wave,
                args.task, args.receipt_sha256, _load_input(args.input), args.review)
        elif args.command == "capture-candidate-test-failure":
            result = capture_candidate_test_failure(args.run_dir, args.execution, args.wave,
                args.task, args.receipt_sha256, _load_input(args.input), args.file)
        elif args.command == "record-diagnosis":
            result = record_diagnosis(args.run_dir, _load_input(args.input))
        elif args.command == "record-approval":
            result = record_design_approval(args.run_dir, _load_input(args.input))
        elif args.command == "record-revalidation":
            result = record_revalidation(args.run_dir, _load_input(args.input))
        elif args.command == "record-environment-recovery":
            result = record_environment_recovery(args.run_dir, _load_input(args.input))
        elif args.command == "refresh-revalidation-routes":
            result = refresh_revalidation_routes(
                args.run_dir,
                args.execution,
                args.expected_cursor,
                args.evidence_reference,
            )
        elif args.command == "classify":
            result = classify_failure(
                args.run_dir, args.execution, args.event, args.diagnosis
            )
        elif args.command == "dispatch":
            result = begin_remediation(
                args.run_dir,
                args.execution,
                args.classification,
                args.remedy_scale,
                args.hypothesis,
                args.evidence_reference,
                args.active_seconds,
            )
        elif args.command == "retry-initial-tdd-setup":
            result = _initial_setup_call("run_retry", args.run_dir, args.execution, args.dispatch)
        elif args.command == "prepare-helper-continuation":
            result = prepare_helper_continuation(args.run_dir, args.execution, args.dispatch, _load_input(args.review_reference))
        elif args.command == "qualify-helper-operations":
            result = qualify_helper_operations(args.run_dir, args.execution, args.dispatch, args.review)
        elif args.command == "publish-helper-peer-coverage":
            result = publish_helper_peer_coverage(args.run_dir, args.review)
        elif args.command == "begin-prerequisite-work":
            result = prerequisite_work(args.run_dir, args.execution, args.cursor)
        elif args.command == "complete-prerequisite-work":
            result = prerequisite_work(args.run_dir, args.execution, args.receipt_sha256, completing=True)
        else:
            result = complete_remediation(
                args.run_dir,
                args.execution,
                args.dispatch,
                args.result,
                args.verification_reference,
                args.active_seconds,
                helper_continuation=_load_input(args.helper_continuation) if args.helper_continuation else None,
            )
        print(json.dumps(result, sort_keys=True))
        return 0
    except RepairControlError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}, sort_keys=True))
        return 2


if __name__ == "__main__":
    # Dynamic helper imports must use this owner, including its error class.
    sys.modules["repair_control"] = sys.modules[__name__]
    raise SystemExit(main())
