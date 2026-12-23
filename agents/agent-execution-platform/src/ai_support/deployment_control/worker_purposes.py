"""Finite credential preparation profiles; selection conveys no enrollment authority."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkerPurpose:
    service_role: str
    audience: str
    operation: str
    directory_name: str


INITIAL_CREATE = WorkerPurpose(
    "asa-case-worker", "asa-case-application", "commit_initial_create", "private"
)
JIRA_PREPARE = WorkerPurpose(
    "asa-case-worker",
    "asa-case-application",
    "prepare_case_jira_create",
    "private-prepare-case-jira-create",
)
JIRA_EFFECT = WorkerPurpose(
    "asa-case-worker", "effect-control", "case_jira_create", "private-case-jira-create"
)
PURPOSES = (INITIAL_CREATE, JIRA_PREPARE, JIRA_EFFECT)


def purpose_for(service_role: object, audience: object, operation: object) -> WorkerPurpose:
    """Exact published triples only, with no default or caller-selected path."""
    if all(type(value) is str for value in (service_role, audience, operation)):
        for purpose in PURPOSES:
            if (service_role, audience, operation) == (
                purpose.service_role,
                purpose.audience,
                purpose.operation,
            ):
                return purpose
    raise ValueError("Invalid worker credential purpose")


def checked_purpose(value: WorkerPurpose) -> WorkerPurpose:
    if type(value) is WorkerPurpose:
        selected = purpose_for(value.service_role, value.audience, value.operation)
        if value == selected:
            return selected
    raise ValueError("Invalid worker credential purpose")


def purpose_from_operation(operation: object) -> WorkerPurpose:
    if type(operation) is str:
        for purpose in PURPOSES:
            if purpose.operation == operation:
                return purpose
    raise ValueError("Invalid worker credential purpose")
