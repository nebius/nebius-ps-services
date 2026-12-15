"""Unnumbered loader CHECK contribution over the immutable two-purpose owner.

The accepted initial/message expressions remain literal subexpressions. Only the
closed loader branch is added; no current parser participates in this closure.
"""

from . import worker_registration_purpose_schema as predecessor

LOADER = "load_case_commands"
_initial = predecessor.initial
_response = predecessor._R
_loader_enrollment = tuple(
    predecessor._purpose(LOADER) if clause == predecessor._purpose(predecessor.INITIAL) else clause
    for clause in _initial._enrollment
)
_old_response = _initial._closed(_response, _initial.records.INSTALL_RESPONSE_FIELDS)
assert _initial._evidence.count(_old_response) == 1
_loader_evidence = tuple(
    _initial._closed(_response, _initial.records.INSTALL_RESPONSE_FIELDS | {"credential_purpose"})
    if clause == _old_response
    else clause
    for clause in _initial._evidence
) + (_initial._constant(f"{_response}->'credential_purpose'", '"' + LOADER + '"'),)

_message_tag = '"credential_purpose":"commit_case_message"'
assert predecessor.MESSAGE_REQUEST_PREIMAGE.count(_message_tag) == 1
LOADER_REQUEST_PREIMAGE = predecessor.MESSAGE_REQUEST_PREIMAGE.replace(
    _message_tag, '"credential_purpose":"load_case_commands"'
)
_loader_evidence += (
    f"{_response}->>'request_digest'=encode(sha256(convert_to(({LOADER_REQUEST_PREIMAGE}),'UTF8')),'hex')",
)


def _extend(definition, branch):
    assert definition.startswith("CHECK (") and definition.endswith(" IS TRUE)")
    retained = definition[len("CHECK (") : -len(" IS TRUE)")]
    return "CHECK ((" + retained + " OR " + branch + ") IS TRUE)"


_branches = {
    "case_worker_binding_enrollment": _initial._all(*_loader_enrollment),
    "case_worker_binding_evidence": _initial._all(predecessor._purpose(LOADER), *_loader_evidence),
}
CONSTRAINTS = tuple(
    (name, _extend(definition, _branches[name])) for name, definition in predecessor.CONSTRAINTS
)
