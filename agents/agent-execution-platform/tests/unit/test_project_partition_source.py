"""Partition source syntax and attribution bounds, without signed-map authority."""

from copy import deepcopy

import pytest
from tests.unit.test_application_funding_source import terminal_request
from tests.unit.test_source_tail_records import witness

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import EnrollmentError
from ai_support.domain_budgets.source_tail_records import SourceIdentity, SourceRequest, source_key


def partition_identity(**changes):
    value = dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        operation_kind="project_partition",
        application_project_id="project",
        original_operation_id="operation-one",
        context_sha256="a" * 64,
        tenant_publication_sha256="b" * 64,
        allocation_original_sha256="c" * 64,
        partition_original_sha256="d" * 64,
    )
    value.update(changes)
    value["operation_id"] = "project-partition:" + value["partition_original_sha256"]
    return value


def partition_request(**changes):
    return terminal_request(
        partition_identity(**changes),
        [
            witness("budget_allocations", before=dict(sha256="c" * 64, bytes=9), size=3),
            witness("budget_projects", size=8),
        ],
    )


def test_selected_partition_source_admission():
    value = partition_request()
    assert SourceRequest.from_record(value).record == value
    assert source_key(value["identity"]) == canonical_json(value["identity"]["operation_id"])


@pytest.mark.parametrize("field", tuple(partition_identity()))
@pytest.mark.parametrize("mutation", ("missing", "null", "extra"))
def test_closed_required_nonnull_partition_identity(field, mutation):
    value = partition_identity()
    if mutation == "missing":
        del value[field]
    elif mutation == "null":
        value[field] = None
    else:
        value[field + "_extra"] = value[field]
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "field",
    (
        "deployment_id",
        "environment_id",
        "tenant_id",
        "application_project_id",
        "original_operation_id",
    ),
)
@pytest.mark.parametrize("invalid", (None, True, 1.0, [], {}, "", "bad\x00value", "\ud800"))
def test_partition_text_types_and_bounds(field, invalid):
    value = partition_identity()
    value[field] = invalid
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)
    maximum = 128 if field == "application_project_id" else 512
    value[field] = "界" * maximum
    SourceIdentity.from_record(value)
    value[field] += "x"
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "field",
    (
        "context_sha256",
        "tenant_publication_sha256",
        "allocation_original_sha256",
        "partition_original_sha256",
    ),
)
@pytest.mark.parametrize("invalid", (None, True, "A" * 64, "f" * 63, "f" * 65, "g" * 64))
def test_partition_digest_types(field, invalid):
    value = partition_identity()
    value[field] = invalid
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


def test_partition_key_and_cross_kind_substitution():
    value = partition_identity()
    for field, changed in (
        ("operation_id", "project-partition:" + "e" * 64),
        ("operation_kind", "application_allocation"),
        ("partition_original_sha256", "e" * 64),
    ):
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(value | {field: changed})


def test_direct_partition_api_and_witness_refusals():
    from ai_support.domain_budgets.project_partition_source_records import (
        check_identity,
        check_terminal_admission,
    )

    request = partition_request()
    assert check_identity(request["identity"]) is None
    assert check_terminal_admission(request) is None
    for mutation in (
        "extra",
        "update_as_insert",
        "insert_as_update",
        "missing",
        "wrong_relation",
        "order",
    ):
        value = deepcopy(request)
        if mutation == "extra":
            value["changes"].append(witness("budget_requests"))
        elif mutation == "update_as_insert":
            value["changes"][0]["before"] = None
        elif mutation == "insert_as_update":
            value["changes"][1]["before"] = dict(sha256="c" * 64, bytes=1)
        elif mutation == "missing":
            value["changes"].pop()
        elif mutation == "wrong_relation":
            value["changes"][0]["relation"] = "project_model_operations"
        else:
            value["changes"].reverse()
        with pytest.raises(EnrollmentError):
            check_terminal_admission(value)
