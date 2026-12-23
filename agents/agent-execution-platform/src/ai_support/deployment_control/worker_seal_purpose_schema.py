"""Two seal-purpose CHECK extensions preserving all three predecessor branches.

Only frozen declaration owners participate; current credential parsers are not
part of this unnumbered catalog contribution.
"""

from . import worker_loader_purpose_schema as predecessor
from . import worker_registration_purpose_schema as branches

SEAL = "seal_case_generation"
_initial = branches.initial
_response = branches._R
_seal_enrollment = tuple(
    branches._purpose(SEAL) if clause == branches._purpose(branches.INITIAL) else clause
    for clause in _initial._enrollment
)
_old_response = _initial._closed(_response, _initial.records.INSTALL_RESPONSE_FIELDS)
assert _initial._evidence.count(_old_response) == 1
_seal_evidence = tuple(
    _initial._closed(_response, _initial.records.INSTALL_RESPONSE_FIELDS | {"credential_purpose"})
    if clause == _old_response
    else clause
    for clause in _initial._evidence
) + (_initial._constant(f"{_response}->'credential_purpose'", '"' + SEAL + '"'),)

_message_tag = '"credential_purpose":"commit_case_message"'
assert branches.MESSAGE_REQUEST_PREIMAGE.count(_message_tag) == 1
SEAL_REQUEST_PREIMAGE = branches.MESSAGE_REQUEST_PREIMAGE.replace(
    _message_tag, '"credential_purpose":"seal_case_generation"'
)
_seal_evidence += (
    f"{_response}->>'request_digest'=encode(sha256(convert_to(({SEAL_REQUEST_PREIMAGE}),'UTF8')),'hex')",
)


def _extend(definition, branch):
    assert definition.startswith("CHECK (") and definition.endswith(" IS TRUE)")
    retained = definition[len("CHECK (") : -len(" IS TRUE)")]
    return "CHECK ((" + retained + " OR " + branch + ") IS TRUE)"


_branches = {
    "case_worker_binding_enrollment": _initial._all(*_seal_enrollment),
    "case_worker_binding_evidence": _initial._all(branches._purpose(SEAL), *_seal_evidence),
}
CONSTRAINTS = tuple(
    (name, _extend(definition, _branches[name])) for name, definition in predecessor.CONSTRAINTS
)
