"""Exact authored input and immutable model-revision references; no resolution."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json
from ai_support.domain import fail
from ai_support.model_connections.service import validate_text

MAX_REVISION = 9007199254740991
BODY_LIMIT = 64 * 1024
PURPOSES = (
    "general",
    "code",
    "investigation",
    "decision",
    "troubleshooting",
    "judging",
    "review",
    "verification",
)


@dataclass(frozen=True, slots=True)
class ModelReference:
    configuration_id: str
    revision: int
    candidate_digest: str


def validate_update(registry, value):
    """Reject noninteger wire intent before canonicalization or receipt lookup."""
    try:
        registry.validate("ProjectAgentDefaultsUpdate", value)
    except ValueError:
        fail(422)
    if type(value["expected_revision"]) is not int:
        fail(422)
    validate_text(value)
    for selection in value["purpose_defaults"].values():
        if selection is not None:
            tokens = selection["settings"]["max_output_tokens"]
            if tokens is not None and type(tokens) is not int:
                fail(422)
    try:
        canonical_json(value)
    except (ValueError, UnicodeError):
        fail(422)
    return value
