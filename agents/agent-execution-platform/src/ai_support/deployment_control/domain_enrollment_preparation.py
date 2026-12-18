"""Detached enrollment proposals derived from an active original Application owner.

The external custodian must independently approve, provision and retain the
result. Preparing these bytes neither creates authority nor authorizes effects.
"""

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import digest, encode, require, text, utc6

from .domain_enrollment_authority import EnrollmentAuthorityRecord, _join, _original_owner
from .domain_enrollment_policy import _idle, _policy, _verify_original
from .installation_database_io import validate_payload


def _candidate(payload, original, policy, *, enrollment_id, window_start, window_end):
    """Pure closed encoding; inputs alone carry no authenticated custody."""
    value = strict_json(policy.policy_bytes)
    initial = strict_json(original)
    return EnrollmentAuthorityRecord(
        encode(
            {
                "format": "aep.installation-domain-enrollment-authority.v1",
                "purpose": "configuration-verification-allocation-v1",
                "domain": "application_db",
                "enrollment_id": enrollment_id,
                "authority_id": value["authority_id"],
                "identity": payload["origin"]["identity"],
                "installation_operation_id": initial["intent"]["operation_id"],
                "original_authority_sha256": digest(original),
                "database_origin_sha256": digest(canonical_json(payload["origin"])),
                "schema_origin_sha256": digest(canonical_json(payload["schema"]["origin"])),
                "journal_pin_sha256": digest(canonical_json(payload["pin_record"])),
                "binding_sha256": digest(canonical_json(payload["binding"])),
                "global_policy_sha256": policy.policy_sha256,
                "window_id": value["window_id"],
                "window_start": window_start,
                "window_end": window_end,
            }
        )
    )


async def prepare_application_enrollment_authority(
    owner, *, enrollment_id, window_start, window_end
) -> EnrollmentAuthorityRecord:
    """Return bounded candidate bytes; caller identifiers/windows are proposals."""
    _original_owner(owner)
    require(owner._lineage.originals.profile.domain == "application_db", "domain_enrollment_scope")
    text(enrollment_id)
    require(utc6(window_start) < utc6(window_end))

    async def prepare():
        _idle(owner)
        payload_raw, locator_raw = owner._lineage.payload_raw, owner._lineage.locator_raw
        payload = validate_payload(strict_json(payload_raw))
        require(canonical_json(payload) == payload_raw, "domain_enrollment_scope")
        verified = await _verify_original(owner)
        policy = _policy(verified.original, verified.profile, payload["origin"]["identity"])
        initial = owner._lineage.originals.journal.installation
        require(
            canonical_json(initial.value) == verified.original_authority, "domain_enrollment_scope"
        )
        candidate = _candidate(
            payload,
            verified.original_authority,
            policy,
            enrollment_id=enrollment_id,
            window_start=window_start,
            window_end=window_end,
        )
        _join(candidate, owner)
        require(
            owner._lineage.payload_raw == payload_raw and owner._lineage.locator_raw == locator_raw,
            "domain_enrollment_scope",
        )
        verified.recheck(owner)
        _idle(owner)
        return candidate

    return await owner._invoke(prepare)
