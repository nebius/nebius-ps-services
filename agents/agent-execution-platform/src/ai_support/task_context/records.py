"""Immutable preparation records; none authenticates a task or grants dispatch."""

from dataclasses import dataclass

ERROR_CODES = frozenset(
    {
        "shape_rejected",
        "authority_unavailable",
        "idempotency_conflict",
        "revision_conflict",
        "input_closure_unavailable",
        "input_binding_mismatch",
        "claim_identity_conflict",
        "supersession_unavailable",
        "protected_claim_unresolved",
        "bounded_profile_exceeded",
    }
)


class WorkingStateError(ValueError):
    """A closed, input-free invariant diagnostic; operational failures are separate."""

    def __init__(self, code: str):
        if type(code) is not str or code not in ERROR_CODES:
            raise ValueError("Unknown working-state error")
        self.code = code
        super().__init__("task_context:" + code)


@dataclass(frozen=True, slots=True, repr=False)
class WorkingStateScope:
    tenant_id: str
    application_project_id: str
    run_id: str
    task_id: str
    principal_id: str
    execution_epoch: int
    recovery_generation: str


@dataclass(frozen=True, slots=True, repr=False)
class WorkingClaim:
    claim_id: str
    kind: str
    text: str
    evidence_refs: tuple[str, ...]
    original_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class ParsedWorkingState:
    original_bytes: bytes
    canonical_bytes: bytes
    canonical_sha256: str
    expected_revision: int
    claims: tuple[WorkingClaim, ...]
    supersedes_claim_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class WorkingStateAdmission:
    receipt_bytes: bytes
    receipt_sha256: str
    canonical_proposal_sha256: str
    revision: int
