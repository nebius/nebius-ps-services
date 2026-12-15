"""Closed partition source data; signed-map and physical original joins are external."""

from .application_funding_source_records import COMMON_FIELDS, _domain_id
from .enrollment_records import closed, encode, require, sha, text

IDENTITY_FIELDS = (
    *COMMON_FIELDS,
    "application_project_id",
    "original_operation_id",
    "context_sha256",
    "tenant_publication_sha256",
    "allocation_original_sha256",
    "partition_original_sha256",
)


def check_identity(value: dict) -> None:
    closed(value, IDENTITY_FIELDS)
    require(type(value["operation_kind"]) is str and value["operation_kind"] == "project_partition")
    for name in (
        "deployment_id",
        "environment_id",
        "tenant_id",
        "operation_id",
        "original_operation_id",
    ):
        text(value[name])
    _domain_id(value["application_project_id"])
    for name in IDENTITY_FIELDS:
        if name.endswith("sha256"):
            sha(value[name])
    require(value["operation_id"] == "project-partition:" + value["partition_original_sha256"])
    encode(value)


def check_terminal_admission(request: dict) -> None:
    from .source_tail_records import REQUEST_FIELDS, _terminal_changes

    closed(request, REQUEST_FIELDS)
    check_identity(request["identity"])
    _terminal_changes(request, (("budget_allocations", False), ("budget_projects", True)))
