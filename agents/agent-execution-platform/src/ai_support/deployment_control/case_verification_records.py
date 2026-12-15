"""Closed inert Case verification data; supplied bytes confer no authority.

Structural success is a claim in data, never authenticated observation or a
qualification verdict. Original custody and the fixed live verifier are separate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations.qualification import (
    BLOCKING_CODES,
    MAX_EXECUTION_SECONDS,
    MAX_QUALIFICATION_BYTES,
)

from .configuration_inputs import digest, hex_digest, integer, timestamp
from .inputs import identity

PROFILE = "case-worker-staged-verification-v1"
SCOPE = ("deployment_id", "environment_id", "tenant_id", "application_project_id")
OBSERVATIONS = (
    "worker_tls",
    "kubernetes_binding",
    "installed_entrypoint",
    "temporal_policy",
    "workflow_pollers",
    "activity_pollers",
    "worker_deployment",
    "worker_deployment_version",
    "quiescence",
)
ACCOUNTING = (
    "model_calls",
    "input_tokens",
    "output_tokens",
    "verification_calls",
    "billed_cost_microunits",
)
SELECTOR = (
    "schema_version",
    "operation_id",
    *SCOPE,
    "expected_import_sha256",
    "registration_digest",
    "fixture_manifest_id",
    "fixture_manifest_sha256",
)
ISSUER = (
    "registration_id",
    "revision",
    "instance_id",
    "certificate_sha256",
    "deployment_id",
    "environment_id",
    "expires_at",
)
FIXTURE = (
    "schema_version",
    "profile",
    "fixture_manifest_id",
    *SCOPE,
    "registration_digest",
    "worker_registration_id",
    "worker_registration_revision",
    "worker_enrollment_sha256",
    "worker_registration_evidence_sha256",
    "temporal_policy_artifact",
    "observer_workload_id",
    "installed_release_artifact",
    "deadline_seconds",
)
PLAN = (
    "schema_version",
    "profile",
    "selector",
    "issuer",
    "fixture",
    "desired_generation",
    "recovery_generation",
    "import_sha256",
    "expires_at",
    "budget",
)
OUTPUT = (
    "schema_version",
    "profile",
    "operation_id",
    "verification_id",
    "reservation_id",
    "attempt_id",
    "grant_sha256",
    "plan_sha256",
    "fixture_manifest_sha256",
    "registration_digest",
    *SCOPE,
    "issuer_registration_id",
    "worker_registration_id",
    "observer_workload_id",
    "started_at",
    "observed_at",
    "observations",
    "executor_transcript_sha256",
    "status",
    "blocking_codes",
    "cleanup_status",
    "accounting",
)
_REGISTRY = ContractRegistry()


def _require(condition):
    if not condition:
        raise ValueError("Case verification record rejected")


def _closed(value, fields):
    _require(type(value) is dict and set(value) == set(fields))


def _scalars(value):
    """Bound direct constructor input too; never normalize floats into integers."""
    pending, count = [(value, 0)], 0
    while pending:
        value, depth = pending.pop()
        count += 1
        _require(depth <= 32 and count <= 100000)
        if type(value) is dict:
            pending.extend((item, depth + 1) for pair in value.items() for item in pair)
        elif type(value) is list:
            pending.extend((item, depth + 1) for item in value)
        elif type(value) is str:
            _require(1 <= len(value) <= 512)
            _require(not any(c == "\x00" or 0xD800 <= ord(c) <= 0xDFFF for c in value))
        elif type(value) is int:
            integer(value, 0)
        else:
            _require(value is None)


def _version(value, fields, *, profile=False):
    _closed(value, fields)
    _scalars(value)
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    if profile:
        _require(value["profile"] == PROFILE)


def _identities(value, fields):
    for field in fields:
        identity(value[field])


def _hashes(value, fields):
    for field in fields:
        hex_digest(value[field])


def _artifact(value, scope):
    _REGISTRY.validate("Artifact", value)
    _scalars(value)
    integer(value["bytes"], 0)
    hex_digest(value["sha256"])
    _require(all(value[key] == scope[key] for key in SCOPE[2:]))


def _selector(value):
    _version(value, SELECTOR)
    _identities(value, ("operation_id", "fixture_manifest_id", *SCOPE))
    _hashes(value, ("expected_import_sha256", "registration_digest", "fixture_manifest_sha256"))


def _issuer(value):
    _closed(value, ISSUER)
    _scalars(value)
    _identities(value, ("registration_id", "instance_id", "deployment_id", "environment_id"))
    integer(value["revision"])
    hex_digest(value["certificate_sha256"])
    timestamp(value["expires_at"])


def _fixture(value):
    _version(value, FIXTURE, profile=True)
    _identities(
        value, ("fixture_manifest_id", "worker_registration_id", "observer_workload_id", *SCOPE)
    )
    _hashes(
        value,
        ("registration_digest", "worker_enrollment_sha256", "worker_registration_evidence_sha256"),
    )
    integer(value["worker_registration_revision"])
    _require(integer(value["deadline_seconds"]) <= MAX_EXECUTION_SECONDS)
    for key in ("temporal_policy_artifact", "installed_release_artifact"):
        _artifact(value[key], value)


def _plan(value):
    _version(value, PLAN, profile=True)
    selector, issuer, fixture = value["selector"], value["issuer"], value["fixture"]
    _selector(selector)
    _issuer(issuer)
    _fixture(fixture)
    integer(value["desired_generation"])
    identity(value["recovery_generation"])
    hex_digest(value["import_sha256"])
    _require(value["import_sha256"] == selector["expected_import_sha256"])
    _require(
        all(
            selector[key] == fixture[key]
            for key in (*SCOPE, "fixture_manifest_id", "registration_digest")
        )
    )
    _require(selector["fixture_manifest_sha256"] == digest(canonical_json(fixture)))
    _require(all(issuer[key] == selector[key] for key in SCOPE[:2]))
    _require(issuer["registration_id"] != fixture["worker_registration_id"])
    _require(issuer["instance_id"] != fixture["observer_workload_id"])
    budget = value["budget"]
    _REGISTRY.validate("Budget", budget)
    _identities(budget, ("reservation_id", "root_ledger_id"))
    for key in ("max_tokens", "max_tool_calls", "max_model_steps", "max_model_calls"):
        integer(budget[key])
    integer(budget["max_cost_microunits"], 0)
    _require(budget["max_children"] == budget["max_parallel_children"] == 0)
    _require(
        timestamp(budget["deadline"])
        <= timestamp(value["expires_at"])
        <= timestamp(issuer["expires_at"])
    )


def _observations(value, scope):
    _closed(value, OBSERVATIONS)
    for item in value.values():
        if item is not None:
            _artifact(item, scope)


def _output(value):
    _version(value, OUTPUT, profile=True)
    _identities(
        value,
        (
            "operation_id",
            "verification_id",
            "reservation_id",
            "attempt_id",
            *SCOPE,
            "issuer_registration_id",
            "worker_registration_id",
            "observer_workload_id",
        ),
    )
    _hashes(
        value, ("grant_sha256", "plan_sha256", "fixture_manifest_sha256", "registration_digest")
    )
    _require(value["issuer_registration_id"] != value["worker_registration_id"])
    started, observed = timestamp(value["started_at"]), timestamp(value["observed_at"])
    _require(0 <= (observed - started).total_seconds() <= MAX_EXECUTION_SECONDS)
    _observations(value["observations"], value)
    transcript = value["executor_transcript_sha256"]
    if transcript is not None:
        hex_digest(transcript)
    _require(value["status"] in ("succeeded", "failed", "blocked"))
    _require(value["cleanup_status"] in ("quiescent", "reconciliation_required"))
    codes = value["blocking_codes"]
    _require(type(codes) is list and len(codes) <= len(BLOCKING_CODES))
    _require(all(type(code) is str and code in BLOCKING_CODES for code in codes))
    _require(codes == sorted(set(codes)))
    _require((value["status"] == "succeeded") == (not codes))
    accounting = value["accounting"]
    _closed(accounting, ACCOUNTING)
    for item in accounting.values():
        if item is not None:
            integer(item, 0)
    if any(item is None for item in accounting.values()):
        _require("qualification_usage_unknown" in codes)
    if transcript is None or any(item is None for item in value["observations"].values()):
        _require(
            bool(set(codes) & {"qualification_evidence_mismatch", "qualification_unavailable"})
        )
    if value["cleanup_status"] != "quiescent":
        _require("qualification_cleanup_unresolved" in codes)
    if any(accounting[key] not in (None, 0) for key in ACCOUNTING if key != "verification_calls"):
        _require(value["status"] == "failed" and "qualification_effects_observed" in codes)
    if accounting["verification_calls"] is not None and accounting["verification_calls"] > 1:
        _require(value["status"] == "failed" and "qualification_budget_exceeded" in codes)
    if value["status"] == "succeeded":
        _require(tuple(accounting[key] for key in ACCOUNTING) == (0, 0, 0, 1, 0))
        _require(value["cleanup_status"] == "quiescent")


def _validate(kind, value):
    {
        "selector": _selector,
        "issuer": _issuer,
        "fixture": _fixture,
        "plan": _plan,
        "output": _output,
    }[kind](value)


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    canonical_bytes: bytes
    _kind: ClassVar[str]

    def __post_init__(self):
        _require(
            type(self.canonical_bytes) is bytes
            and 0 < len(self.canonical_bytes) <= MAX_QUALIFICATION_BYTES
        )
        try:
            value = strict_json(self.canonical_bytes, max_bytes=MAX_QUALIFICATION_BYTES)
        except RecursionError:
            raise ValueError("Case verification record rejected") from None
        _validate(self._kind, value)
        _require(canonical_json(value) == self.canonical_bytes)

    @classmethod
    def from_record(cls, value):
        _validate(cls._kind, value)
        return cls(canonical_json(value))

    @property
    def record(self):
        return strict_json(self.canonical_bytes, max_bytes=MAX_QUALIFICATION_BYTES)

    @property
    def digest(self):
        return digest(self.canonical_bytes)


class CaseVerificationSelector(_Record):
    __slots__ = ()
    _kind = "selector"


class CaseVerificationIssuer(_Record):
    __slots__ = ()
    _kind = "issuer"


class CaseVerificationFixture(_Record):
    __slots__ = ()
    _kind = "fixture"


class CaseVerificationPlan(_Record):
    __slots__ = ()
    _kind = "plan"


class CaseWorkerVerificationArtifact(_Record):
    __slots__ = ()
    _kind = "output"


def check_correspondence(
    plan, artifact, *, verification_id, attempt_id, grant_sha256, observations=None
):
    """Compare supplied records only; none of these inputs is authenticated here.

    Optional observations compare complete supplied descriptors, including their
    version/hash/size. Original bytes and the fixed verifier remain future gates.
    """
    _require(
        type(plan) is CaseVerificationPlan and type(artifact) is CaseWorkerVerificationArtifact
    )
    identity(verification_id)
    identity(attempt_id)
    hex_digest(grant_sha256)
    p, a = plan.record, artifact.record
    selector, fixture, issuer = p["selector"], p["fixture"], p["issuer"]
    _require(a["plan_sha256"] == plan.digest)
    _require(
        all(
            a[key] == selector[key]
            for key in (*SCOPE, "operation_id", "registration_digest", "fixture_manifest_sha256")
        )
    )
    _require(
        a["verification_id"] == verification_id
        and a["attempt_id"] == attempt_id
        and a["grant_sha256"] == grant_sha256
    )
    _require(a["reservation_id"] == p["budget"]["reservation_id"])
    _require(a["issuer_registration_id"] == issuer["registration_id"])
    _require(
        all(a[key] == fixture[key] for key in ("worker_registration_id", "observer_workload_id"))
    )
    _require(
        timestamp(a["observed_at"])
        < min(
            timestamp(p["expires_at"]),
            timestamp(p["budget"]["deadline"]),
            timestamp(issuer["expires_at"]),
        )
    )
    _require(
        (timestamp(a["observed_at"]) - timestamp(a["started_at"])).total_seconds()
        <= fixture["deadline_seconds"]
    )
    usage, budget = a["accounting"], p["budget"]
    exceeded = any(
        usage[field] is not None and usage[field] > budget[ceiling]
        for field, ceiling in (
            ("model_calls", "max_model_calls"),
            ("verification_calls", "max_tool_calls"),
            ("billed_cost_microunits", "max_cost_microunits"),
        )
    )
    # Known token usage is a lower bound, never a zero inferred for missing data.
    known_tokens = [
        usage[key] for key in ("input_tokens", "output_tokens") if usage[key] is not None
    ]
    if known_tokens and sum(known_tokens) > budget["max_tokens"]:
        exceeded = True
    if exceeded:
        _require(a["status"] == "failed" and "qualification_budget_exceeded" in a["blocking_codes"])
    if observations is not None:
        _observations(observations, selector)
        _require(observations == a["observations"])
