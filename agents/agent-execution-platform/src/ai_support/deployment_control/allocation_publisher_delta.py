"""First allocation accounting only. No storage, authorization or publication."""

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import require
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition

from . import allocation_current_custody_records as custody
from . import application_funding_records as funding
from . import c10_source_footprint as scanner
from .allocation_publisher_absence import _match_genesis
from .c10_source_delta import _physical_changes, _source_witnesses
from .configuration_inputs import digest

_TABLE = next(table for table in scanner._TABLES if table.name == "aep.budget_allocations")


def _insert_row(original, raw):
    # Derive the physical projection independently of the observed SQL row.
    values = {
        k: original[k] for k in ("tenant_id", "domain", "window_id", "window_start", "window_end")
    }
    values.update(
        policy_digest=original["policy_sha256"],
        recovery_id=original["recovery_generation"],
        fence=str(original["allocation_fence"]),
        closed=False,
        fence_receipt=None,
        allocation_original=raw,
        allocation_original_sha256=digest(raw),
    )
    require(any(original["limits"].values()))
    for name, limit in original["limits"].items():
        values[name + "_limit"] = str(limit)
        values[name + "_partitioned"] = "0"
    require(set(values) == {col.name for col in _TABLE.columns})
    fields = []
    for col in _TABLE.columns:
        value = values[col.name]
        if value is None:
            fields.extend((True, 0, None))
        elif col.sql_type == "bytea":
            fields.extend((False, len(value), digest(value)))
        elif col.sql_type == "boolean":
            fields.extend((False, 5, False))
        else:
            fields.extend((False, len(value.encode("utf-8")), value))
    return scanner._row(_TABLE, tuple(fields))[0]


def _links(
    authority,
    command,
    raw_joint,
    raw_original,
    raw_publisher_purpose,
    raw_funding_purpose,
    raw_publish_command,
):
    funding.validate_allocation_record_links(
        raw_original,
        raw_publisher_purpose=raw_publisher_purpose,
        raw_funding_purpose=raw_funding_purpose,
        raw_publish_command=raw_publish_command,
    )
    original = funding.allocation_original(raw_original)
    purpose = funding.funding_purpose(raw_funding_purpose)
    joint = custody.authority(raw_joint)
    enrolled = authority.record
    require(original["joint_custody_authority_sha256"] == digest(raw_joint))
    require(joint["publisher_authority_sha256"] == digest(raw_publisher_purpose))
    for k in ("identity", "window_id", "window_start", "window_end", "global_policy_sha256"):
        require(purpose[k] == joint[k] == enrolled[k])
    app = joint["domains"]["application_db"]
    require(app["enrollment_authority_sha256"] == authority.digest)
    require(app["enrollment_command_sha256"] == digest(command.canonical_bytes))
    require(all(enrolled[k] == app[k] for k in app if k in enrolled))
    require(all(app[k] == v for k, v in original["origin"].items()))
    return original


def _plan_allocation_delta(
    *,
    authority,
    command,
    stored,
    raw_joint,
    raw_original,
    raw_publish_command,
    raw_publisher_purpose,
    raw_funding_purpose,
    before,
    after,
):
    """Calculate only a detached candidate from scanner results. Never a commit signal."""
    original = _links(
        authority,
        command,
        raw_joint,
        raw_original,
        raw_publisher_purpose,
        raw_funding_purpose,
        raw_publish_command,
    )
    scanner._verify_scan(before)
    _match_genesis(authority, command, stored, before)
    scanner._verify_scan(after)
    changes = _physical_changes(before, after)
    require(len(changes) == 1)
    row = changes[0]
    expected = _insert_row(original, raw_original)
    require(row.relation == "budget_allocations" and row.before is None)
    require(
        row.key == canonical_json(expected["key"])
        and row.after == (expected["row_sha256"], expected["bytes"])
    )
    keys = ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
    identity = {
        k: original[k] for k in (*keys, "publication_operation_id", "publication_request_sha256")
    }
    identity.update(
        environment_id=authority.record["identity"]["environment_id"],
        operation_kind="application_allocation",
        operation_id="application-allocation:"
        + digest(canonical_json([original[k] for k in keys])),
        allocation_original_sha256=digest(raw_original),
    )
    request = dict(
        identity=identity,
        transition="admit",
        before=None,
        after=dict(revision=1, phase="terminal", plan_sha256=None),
        operation_state="succeeded",
        blocking_codes=[],
        plan=None,
        source_before_sha256=before.source_sha256,
        source_after_sha256=after.source_sha256,
        changes=_source_witnesses(changes),
    )
    return plan_source_transition(
        authority=authority,
        head=stored.head,
        tail_anchor=stored.tails[-1],
        request=request,
        previous_source_tail=None,
        operations=stored.operations,
        tails=stored.tails,
    )
