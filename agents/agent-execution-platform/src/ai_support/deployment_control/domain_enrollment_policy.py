"""Original policy authentication before enrollment inventory SQL locks."""

from dataclasses import dataclass

from psycopg.pq import TransactionStatus

from ai_support.configuration_artifacts import _schemas
from ai_support.configuration_budget_artifacts import (
    _check_global_budget_policy,
    _check_tenant_budget_policy,
)
from ai_support.contracts import strict_json
from ai_support.domain_budgets.enrollment_records import digest, require

from .domain_enrollment_authority import _EnrollmentAuthority, _original_owner
from .installation_inputs import MAX_BYTES, _capture, _read_regular
from .installation_originals import (
    _joined_verification,
    _review_inputs,
    _source_digests,
    _verifier_input,
)
from .installation_verification import _selection


def _inputs(owner):
    original, selection, review, verifier = owner._policy_inputs
    original, selection = _capture(original), _selection(selection)
    _review_inputs(review, original)
    _verifier_input(verifier)
    pins = _source_digests(original, selection, review, verifier)
    require(
        [list(row) for row in pins]
        == owner._lineage.originals.journal.installation.value["input_sha256"],
        "domain_enrollment_policy_original_unavailable",
    )
    return original, selection, verifier, pins


def _policy(original, profile, identity):
    """Join authenticated original bytes; this pure helper authenticates nothing."""
    require(
        original.expected_deployment_id == identity["deployment_id"]
        and original.expected_environment_id == identity["environment_id"],
        "domain_enrollment_scope",
    )
    schema = _schemas()
    arguments = dict(
        profile_bytes=profile,
        raw_manifest=original.raw_manifest,
        schema_snapshot=schema,
        expected_deployment_id=original.expected_deployment_id,
    )
    tenant = _check_tenant_budget_policy(
        **arguments,
        raw_tenant_budget_policy=original.raw_tenant_budget_policy,
    )
    global_policy = _check_global_budget_policy(
        **arguments,
        raw_global_budget_policy=original.raw_global_budget_policy,
        tenant_budget_policy=tenant,
    )
    return global_policy


def _join_policy(original, profile, purpose):
    """Join authenticated original bytes; this pure helper authenticates nothing."""
    global_policy = _policy(original, profile, purpose["identity"])
    value = strict_json(global_policy.policy_bytes)
    require(
        global_policy.policy_sha256 == purpose["global_policy_sha256"]
        and value["authority_id"] == purpose["authority_id"]
        and value["window_id"] == purpose["window_id"],
        "domain_enrollment_scope",
    )


@dataclass(frozen=True, slots=True, repr=False)
class _PreparedPolicy:
    """Private in-flight binding, never a caller-supplied observation authority."""

    owner: object
    authority: object
    authority_bytes: bytes
    original_authority: bytes
    input_pins: tuple

    def recheck(self, owner, authority):
        _original_owner(owner)
        require(
            self.owner is owner
            and self.authority is authority
            and owner._inventory_policy is self
            and type(authority) is _EnrollmentAuthority
            and authority._owner is owner
            and authority.record.canonical_bytes == self.authority_bytes
            and owner._lineage.originals.journal.installation.raw == self.original_authority,
            "domain_enrollment_policy_original_unavailable",
        )
        authority.recheck()
        require(
            _inputs(owner)[3] == self.input_pins, "domain_enrollment_policy_original_unavailable"
        )

    def __reduce_ex__(self, protocol):
        raise TypeError("Enrollment policy custody cannot be serialized")


@dataclass(frozen=True, slots=True, repr=False)
class _VerifiedOriginal:
    """Ephemeral verifier result; neither enrollment approval nor inventory custody."""

    owner: object
    original: object
    profile: bytes
    original_authority: bytes
    input_pins: tuple
    tool_identity: tuple
    tool_sha256: str

    def recheck(self, owner):
        _original_owner(owner)
        cosign = owner._directory.parent / "originals" / "cosign"
        require(
            self.owner is owner
            and owner._lineage.originals.journal.installation.raw == self.original_authority
            and _inputs(owner)[3] == self.input_pins
            and owner._identity(cosign) == self.tool_identity
            and digest(_read_regular(cosign, 256 * MAX_BYTES)) == self.tool_sha256,
            "domain_enrollment_policy_original_unavailable",
        )

    def __reduce_ex__(self, protocol):
        raise TypeError("Enrollment verification cannot be serialized")


def _idle(owner):
    _original_owner(owner)
    require(
        owner._inventory_connection is None
        and owner._inventory_policy is None
        and owner._opened_connection.info.transaction_status == TransactionStatus.IDLE,
        "domain_enrollment_policy_original_unavailable",
    )


async def _verify_original(owner):
    _idle(owner)
    original, selection, verifier, pins = _inputs(owner)
    original_authority = owner._lineage.originals.journal.installation.raw
    # Reuse the fixed protected copy created by the original review. Its existing
    # cleanup owner retains custody, including cleanup-pending signature children.
    cosign = owner._directory.parent / "originals" / "cosign"
    tool_identity = owner._identity(cosign)
    require(digest(_read_regular(cosign, 256 * MAX_BYTES)) == verifier.cosign_sha256)
    content = await _joined_verification(original, selection, cosign, owner._stop, owner._end)
    owner._local()
    require(
        content.manifest_sha256 == digest(original.raw_manifest),
        "domain_enrollment_policy_original_unavailable",
    )
    verified = _VerifiedOriginal(
        owner,
        original,
        content.profile,
        original_authority,
        pins,
        tool_identity,
        verifier.cosign_sha256,
    )
    verified.recheck(owner)
    return verified


async def _prepare(owner, authority):
    _original_owner(owner)
    require(
        type(authority) is _EnrollmentAuthority and authority._owner is owner,
        "domain_enrollment_policy_original_unavailable",
    )
    _idle(owner)
    authority.recheck()
    purpose_bytes = authority.record.canonical_bytes
    original_authority = owner._lineage.originals.journal.installation.raw
    verified = await _verify_original(owner)
    authority.recheck()
    require(
        authority.record.canonical_bytes == purpose_bytes
        and owner._lineage.originals.journal.installation.raw == original_authority,
        "domain_enrollment_policy_original_unavailable",
    )
    _join_policy(verified.original, verified.profile, authority.record.record)
    verified.recheck(owner)
    return _PreparedPolicy(owner, authority, purpose_bytes, original_authority, verified.input_pins)
