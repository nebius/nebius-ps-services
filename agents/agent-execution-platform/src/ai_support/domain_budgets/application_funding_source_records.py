"""Closed funding source data. Neither digests nor witnesses establish custody."""

from datetime import datetime

from .enrollment_records import (
    EnrollmentError,
    closed,
    digest,
    encode,
    natural,
    operation_id,
    require,
    sha,
    text,
)
from .inputs import AMOUNTS, DEADLINE, MAXIMUM

COMMON_FIELDS = (
    "deployment_id",
    "environment_id",
    "tenant_id",
    "operation_kind",
    "operation_id",
)
ALLOCATION_FIELDS = (
    "policy_id",
    "window_id",
    "recovery_generation",
    "publication_operation_id",
    "publication_request_sha256",
    "allocation_original_sha256",
)
FUNDING_FIELDS = (
    "application_project_id",
    "original_operation_id",
    "verification_id",
    "c10_reservation_id",
    "plan_sha256",
    "tenant_publication_sha256",
    "allocation_original_sha256",
    "partition_original_sha256",
    "parent_envelope_id",
    "child_envelope_id",
    "ceiling",
    "deadline",
    "stage",
)


def _domain_id(value):
    text(value)
    require(len(value) <= 128)


def check_identity(value: dict) -> None:
    require(type(value) is dict)
    kind = value.get("operation_kind")
    require(type(kind) is str and kind in ("application_allocation", "c10_funding"))
    fields = ALLOCATION_FIELDS if kind == "application_allocation" else FUNDING_FIELDS
    closed(value, (*COMMON_FIELDS, *fields))
    for name in ("deployment_id", "environment_id", "tenant_id", "operation_id"):
        text(value[name])
    for name in fields:
        if name.endswith("sha256"):
            sha(value[name])
    if kind == "application_allocation":
        for name in ("policy_id", "window_id", "recovery_generation"):
            text(value[name])
        operation_id(value["publication_operation_id"])
        key = [
            value[name]
            for name in (
                "deployment_id",
                "tenant_id",
                "policy_id",
                "window_id",
                "recovery_generation",
            )
        ]
        expected = "application-allocation:" + digest(encode(key))
    else:
        for name in (
            "application_project_id",
            "c10_reservation_id",
            "parent_envelope_id",
            "child_envelope_id",
        ):
            _domain_id(value[name])
        for name in ("original_operation_id", "verification_id"):
            text(value[name])
        require(type(value["stage"]) is str and value["stage"] in ("parent", "child", "reserve"))
        closed(value["ceiling"], AMOUNTS)
        for amount in value["ceiling"].values():
            natural(amount, MAXIMUM)
        deadline = value["deadline"]
        require(type(deadline) is str and DEADLINE.fullmatch(deadline) is not None)
        try:
            datetime.fromisoformat(deadline.replace("Z", "+00:00"))
        except ValueError:
            raise EnrollmentError() from None
        key = [
            value[name]
            for name in ("deployment_id", "original_operation_id", "verification_id", "stage")
        ]
        expected = "c10-funding:" + digest(encode(key))
    require(value["operation_id"] == expected)
    encode(value)


def check_terminal_admission(request: dict) -> None:
    from .source_tail_records import REQUEST_FIELDS, _terminal_changes

    closed(request, REQUEST_FIELDS)
    check_identity(request["identity"])
    identity = request["identity"]
    if identity["operation_kind"] == "application_allocation":
        pattern = (("budget_allocations", True),)
    elif identity["stage"] == "parent":
        pattern = (("budget_projects", False), ("budget_envelopes", True))
    elif identity["stage"] == "child":
        pattern = (("budget_envelopes", False), ("budget_envelopes", True))
    else:
        pattern = (
            ("budget_envelopes", False),
            ("budget_requests", True),
            ("budget_operations", True),
            ("budget_intents", True),
        )
    _terminal_changes(request, pattern)
