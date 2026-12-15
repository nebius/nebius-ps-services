"""Immutable, unnumbered Case-purpose CHECK contribution.

The initial-create branch is the historical declaration verbatim. Only the
message branch carries the purpose-bound installation response. This does not
issue credentials or establish that fixture tuples are genuine observations.
"""

from . import worker_registration_schema as initial

INITIAL = "commit_initial_create"
MESSAGE = "commit_case_message"
_E = "enrollment_record"
_V = "evidence_record"
_R = "evidence_record->'install_response'"


def _purpose(value):
    return initial._constant(f"{_E}->'operation'", '"' + value + '"')


# Exact, closed schema transformations: do not reinterpret retained JSON or
# delegate any declaration to the evolving current credential/registration owner.
assert initial._enrollment.count(_purpose(INITIAL)) == 1
_message_enrollment = tuple(
    _purpose(MESSAGE) if clause == _purpose(INITIAL) else clause for clause in initial._enrollment
)
_old_response = initial._closed(_R, initial.records.INSTALL_RESPONSE_FIELDS)
assert initial._evidence.count(_old_response) == 1
_message_evidence = tuple(
    initial._closed(_R, initial.records.INSTALL_RESPONSE_FIELDS | {"credential_purpose"})
    if clause == _old_response
    else clause
    for clause in initial._evidence
) + (initial._constant(f"{_R}->'credential_purpose'", '"' + MESSAGE + '"'),)

# The existing request digest replaces certificate_chain_pem with its digest.
# These exact ten keys are in canonical lexical order. All interpolated values
# are bounded ASCII identities/digests/UTC strings under the preserved checks;
# there is no arbitrary JSON canonicalizer or caller-supplied SQL expression.
MESSAGE_REQUEST_PREIMAGE = (
    "'{\"certificate_chain_digest\":\"' || (evidence_record->>'certificate_chain_digest')"
    ' || \'","credential_purpose":"commit_case_message","csr_sha256":"\''
    " || (evidence_record->>'csr_sha256')"
    ' || \'","enrollment_digest":"\' || enrollment_sha256'
    " || '\",\"expires_at\":\"' || (enrollment_record->>'expires_at')"
    " || '\",\"issuer_trust_digest\":\"' || (evidence_record->>'issuer_trust_digest')"
    ' || \'","operation":"install","pod_uid":"\' || (enrollment_record->\'pod\'->>\'uid\')'
    ' || \'","registration_id":"\' || registration_id || \'","schema_version":1}\''
)
_message_evidence += (
    f"{_R}->>'request_digest'=encode(sha256(convert_to(({MESSAGE_REQUEST_PREIMAGE}),'UTF8')),'hex')",
)

CONSTRAINTS = (
    (
        "case_worker_binding_enrollment",
        "CHECK (("
        + initial._all(*initial._enrollment)
        + " OR "
        + initial._all(*_message_enrollment)
        + ") IS TRUE)",
    ),
    (
        "case_worker_binding_evidence",
        "CHECK (("
        + initial._all(_purpose(INITIAL), *initial._evidence)
        + " OR "
        + initial._all(_purpose(MESSAGE), *_message_evidence)
        + ") IS TRUE)",
    ),
)
