"""Closed current source-tail records. Row witnesses are data, never authority."""

from .c10_tail_records import _enum, _positive, _Record
from .enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    closed,
    digest,
    encode,
    natural,
    require,
    sha,
    text,
)

IDENTITY_FIELDS = (
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "configuration_id",
    "configuration_revision",
    "operation_id",
    "operation_kind",
    "candidate_digest",
    "context_sha256",
    "command",
    "idempotency_scope",
    "idempotency_scope_sha256",
)
SNAPSHOT_FIELDS = ("revision", "phase", "plan_sha256")
RESERVE_FIELDS = ("tail_rows", "plan_rows", "plan_bytes", "refusal_bytes")
REQUEST_FIELDS = (
    "identity",
    "transition",
    "before",
    "after",
    "operation_state",
    "blocking_codes",
    "plan",
    "source_before_sha256",
    "source_after_sha256",
    "changes",
)
BODY_FIELDS = (
    "request",
    "request_sha256",
    "previous_source_tail_sha256",
    "reserve_before",
    "reserve_after",
)
PLAN_FIELDS = ("record_sha256", "template_sha256", "context_sha256", "import_sha256", "generation")
SCOPE_FIELDS = ("tenant_id", "principal_id", "operation", "target", "retry_key")
RELATIONS = (
    "budget_allocations",
    "budget_envelopes",
    "budget_intents",
    "budget_operations",
    "budget_projects",
    "budget_requests",
    "configuration_verification_plans",
    "idempotency_requests",
    "project_model_configurations",
    "project_model_disablement_audit",
    "project_model_disablement_outbox",
    "project_model_operations",
)


def _identity(value):
    if type(value) is dict and value.get("operation_kind") in (
        "application_allocation",
        "c10_funding",
    ):
        from .application_funding_source_records import check_identity

        check_identity(value)
        return
    if type(value) is dict and value.get("operation_kind") == "project_partition":
        from .project_partition_source_records import check_identity

        check_identity(value)
        return
    if type(value) is dict and value.get("operation_kind") == "activate":
        from .publication_source_records import check_identity

        check_identity(value)
        return
    if type(value) is dict and value.get("operation_kind") == "runtime_request":
        from .runtime_request_source_records import check_identity

        check_identity(value)
        return
    if type(value) is dict and value.get("operation_kind") == "model_draft":
        from .model_draft_source_records import check_identity

        check_identity(value)
        return
    if type(value) is dict and value.get("operation_kind") == "workspace_lifecycle":
        from .workspace_lifecycle_source_records import check_identity

        check_identity(value)
        return
    closed(value, IDENTITY_FIELDS)
    for name in (*IDENTITY_FIELDS[:5], "operation_id"):
        text(value[name])
    _positive(value["configuration_revision"])
    _enum(value["operation_kind"], ("probe", "validate", "disable"))
    sha(value["candidate_digest"])
    sha(value["context_sha256"])
    command = closed(value["command"], ("expected_revision", "candidate_digest"))
    _positive(command["expected_revision"])
    sha(command["candidate_digest"])
    require(
        command["expected_revision"] == value["configuration_revision"]
        and command["candidate_digest"] == value["candidate_digest"]
    )
    scope = closed(value["idempotency_scope"], SCOPE_FIELDS)
    for name in SCOPE_FIELDS:
        text(scope[name])
    require(scope["tenant_id"] == value["tenant_id"])
    sha(value["idempotency_scope_sha256"])
    require(value["idempotency_scope_sha256"] == digest(encode(scope)))


def source_key(identity):
    _identity(identity)
    # The original operation relation has a global UNIQUE operation_id.
    return encode(identity["operation_id"])


def _snapshot(value):
    closed(value, SNAPSHOT_FIELDS)
    _positive(value["revision"], 3)
    _enum(value["phase"], ("admitted", "planned", "refused", "terminal"))
    if value["plan_sha256"] is not None:
        sha(value["plan_sha256"])
    if value["phase"] in ("admitted", "terminal"):
        require(value["revision"] == 1 and value["plan_sha256"] is None)
    elif value["phase"] == "planned":
        require(value["revision"] == 2 and value["plan_sha256"] is not None)
    else:
        require(value["revision"] == (3 if value["plan_sha256"] is not None else 2))


def _reserve(value):
    closed(value, RESERVE_FIELDS)
    natural(value["tail_rows"], 2)
    natural(value["plan_rows"], 1)
    natural(value["plan_bytes"], MAX_BYTES)
    natural(value["refusal_bytes"], 262144)


def initial_reserve(identity, snapshot):
    _identity(identity)
    _snapshot(snapshot)
    if snapshot["phase"] == "admitted":
        require(identity["operation_kind"] in ("probe", "activate"))
        size = (
            2097152
            + sum(
                len(identity[k].encode("utf-8"))
                for k in ("deployment_id", "environment_id", "operation_id")
            )
            + 4 * 64
            + 16
        )
        return dict(tail_rows=2, plan_rows=1, plan_bytes=size, refusal_bytes=262144)
    require(snapshot["phase"] == "terminal")
    return dict.fromkeys(RESERVE_FIELDS, 0)


def _row(value):
    closed(value, ("sha256", "bytes"))
    sha(value["sha256"])
    _positive(value["bytes"], MAX_BYTES)


def changes_growth(changes):
    """Sum insertions and per-row positive growth; shrink never offsets charge."""
    require(type(changes) is list and 1 <= len(changes) <= 5)
    keys, rows, bytes_ = [], 0, 0
    for change in changes:
        closed(change, ("relation", "key_sha256", "before", "after"))
        _enum(change["relation"], RELATIONS)
        sha(change["key_sha256"])
        keys.append((change["relation"], change["key_sha256"]))
        _row(change["after"])
        if change["before"] is None:
            rows += 1
            bytes_ += change["after"]["bytes"]
        else:
            _row(change["before"])
            require(change["before"]["sha256"] != change["after"]["sha256"])
            bytes_ += max(0, change["after"]["bytes"] - change["before"]["bytes"])
    require(keys == sorted(keys) and len(set(keys)) == len(keys))
    natural(rows, MAX_ROWS)
    natural(bytes_, MAX_BYTES)
    return rows, bytes_


def _terminal_changes(value, pattern):
    """Check the complete terminal envelope and exact INSERT/UPDATE multiset."""
    closed(value, REQUEST_FIELDS)
    _snapshot(value["after"])
    _enum(value["transition"], ("admit",))
    _enum(value["operation_state"], ("succeeded",))
    require(
        value["before"] is None
        and value["after"] == dict(revision=1, phase="terminal", plan_sha256=None)
        and type(value["blocking_codes"]) is list
        and value["blocking_codes"] == []
        and value["plan"] is None
    )
    for name in ("source_before_sha256", "source_after_sha256"):
        sha(value[name])
    require(value["source_before_sha256"] != value["source_after_sha256"])
    changes_growth(value["changes"])
    require(
        sorted((row["relation"], row["before"] is None) for row in value["changes"])
        == sorted(pattern)
    )
    encode(value)


def _request(value):
    closed(value, REQUEST_FIELDS)
    identity, before, after = value["identity"], value["before"], value["after"]
    _identity(identity)
    _snapshot(after)
    action = value["transition"]
    _enum(action, ("admit", "plan", "refuse"))
    _enum(value["operation_state"], ("accepted", "succeeded", "failed"))
    require(type(value["blocking_codes"]) is list)
    require(
        value["blocking_codes"]
        == (["qualification_unavailable"] if value["operation_state"] == "failed" else [])
    )
    for name in ("source_before_sha256", "source_after_sha256"):
        sha(value[name])
    require(value["source_before_sha256"] != value["source_after_sha256"])
    changes_growth(value["changes"])
    relations = [change["relation"] for change in value["changes"]]
    if identity["operation_kind"] in ("application_allocation", "c10_funding"):
        from .application_funding_source_records import check_terminal_admission

        check_terminal_admission(value)
        return
    if identity["operation_kind"] == "project_partition":
        from .project_partition_source_records import check_terminal_admission

        check_terminal_admission(value)
        return
    if identity["operation_kind"] == "activate":
        from .publication_source_records import check_transition

        check_transition(value)
        return
    if identity["operation_kind"] == "runtime_request":
        from .runtime_request_source_records import check_terminal_admission

        check_terminal_admission(value)
        return
    if identity["operation_kind"] == "model_draft":
        from .model_draft_source_records import check_terminal_admission

        check_terminal_admission(value)
        return
    if identity["operation_kind"] == "workspace_lifecycle":
        from .workspace_lifecycle_source_records import check_terminal_admission

        check_terminal_admission(value)
        return
    if action == "admit":
        require(before is None and value["plan"] is None)
        if identity["operation_kind"] == "probe":
            require(value["operation_state"] in ("accepted", "failed"))
        else:
            require(value["operation_state"] == "succeeded")
        require(
            after["phase"] == ("admitted" if value["operation_state"] == "accepted" else "terminal")
        )
        expected = ["idempotency_requests", "project_model_operations"]
        if identity["operation_kind"] == "disable":
            expected += [
                "project_model_configurations",
                "project_model_disablement_audit",
                "project_model_disablement_outbox",
            ]
        require(relations == sorted(expected))
        for change in value["changes"]:
            require(
                (change["before"] is not None)
                == (change["relation"] == "project_model_configurations")
            )
    else:
        _snapshot(before)
        require(
            identity["operation_kind"] == "probe" and after["revision"] == before["revision"] + 1
        )
        if action == "plan":
            require(
                before["phase"] == "admitted"
                and after["phase"] == "planned"
                and value["operation_state"] == "accepted"
            )
            plan = closed(value["plan"], PLAN_FIELDS)
            for name in PLAN_FIELDS[:-1]:
                sha(plan[name])
            _positive(plan["generation"])
            require(
                plan["record_sha256"] == after["plan_sha256"]
                and plan["context_sha256"] == identity["context_sha256"]
            )
            require(
                relations == ["configuration_verification_plans"]
                and value["changes"][0]["before"] is None
            )
        else:
            require(
                before["phase"] in ("admitted", "planned")
                and after["phase"] == "refused"
                and value["operation_state"] == "failed"
            )
            require(after["plan_sha256"] == before["plan_sha256"] and value["plan"] is None)
            require(
                relations == ["project_model_operations"]
                and value["changes"][0]["before"] is not None
            )


def consume(request, reserve):
    _request(request)
    _reserve(reserve)
    result = dict(reserve)
    result["tail_rows"] -= 1
    rows, bytes_ = changes_growth(request["changes"])
    if request["transition"] == "plan":
        result["plan_rows"] -= rows
        result["plan_bytes"] -= bytes_
    else:
        require(request["transition"] == "refuse" and rows == 0)
        result["refusal_bytes"] -= bytes_
    _reserve(result)
    return result


def check_tail_body(body):
    closed(body, BODY_FIELDS)
    request = body["request"]
    _request(request)
    sha(body["request_sha256"])
    require(body["request_sha256"] == digest(encode(request)))
    if request["transition"] == "admit":
        require(body["previous_source_tail_sha256"] is None and body["reserve_before"] is None)
        require(body["reserve_after"] == initial_reserve(request["identity"], request["after"]))
    else:
        sha(body["previous_source_tail_sha256"])
        require(body["reserve_after"] == consume(request, body["reserve_before"]))
    _reserve(body["reserve_after"])


class SourceIdentity(_Record):
    __slots__ = ()
    validator = staticmethod(_identity)


class SourceSnapshot(_Record):
    __slots__ = ()
    validator = staticmethod(_snapshot)


class SourceReserve(_Record):
    __slots__ = ()
    validator = staticmethod(_reserve)


class SourceRequest(_Record):
    __slots__ = ()
    validator = staticmethod(_request)
