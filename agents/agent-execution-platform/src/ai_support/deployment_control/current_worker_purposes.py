"""Finite credential preparation profiles; selection conveys no enrollment authority."""

from .worker_purposes import INITIAL_CREATE, JIRA_EFFECT, JIRA_PREPARE, WorkerPurpose

LOAD_COMMANDS = WorkerPurpose(
    "asa-case-worker", "asa-case-application", "load_case_commands", "private-load-case-commands"
)
SEAL_GENERATION = WorkerPurpose(
    "asa-case-worker",
    "asa-case-application",
    "seal_case_generation",
    "private-seal-case-generation",
)
CASE_MESSAGE = WorkerPurpose(
    "asa-case-worker", "asa-case-application", "commit_case_message", "private-commit-case-message"
)
PURPOSES = (INITIAL_CREATE, JIRA_PREPARE, JIRA_EFFECT, LOAD_COMMANDS, SEAL_GENERATION, CASE_MESSAGE)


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
