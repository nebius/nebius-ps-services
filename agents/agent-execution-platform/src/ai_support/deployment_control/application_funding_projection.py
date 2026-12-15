"""Derive first-allocation content. No signature, completeness or spending authority."""

from ai_support.budget_allocations import project_tenant_budget_revision
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

from . import allocation_current_custody_records as custody
from . import application_funding_records as funding
from . import budget_allocation_records as publisher
from .budget_allocation_authority import _nat, _text
from .configuration_inputs import digest


def _require(valid):
    if not valid:
        raise ValueError("application_funding_projection")


def _derive_original(
    *,
    raw_snapshot,
    raw_tenant,
    raw_global,
    raw_joint,
    raw_publish_command,
    raw_publisher_purpose,
    raw_funding_purpose,
):
    """Check every budget dimension before extracting the four physical amounts.

    This is a content join over detached records. The publisher still needs
    the original signed import, its review evidence and a locked census.
    """
    try:
        command = publisher.command(raw_publish_command)
        _require(command["action"] == "publish")
        _require(command["expected_revision"] == 0 and command["expected_fence"] == 1)
        subject = command["subject"]
        purpose = publisher.purpose(raw_publisher_purpose)
        joint = custody.authority(raw_joint)
        _require(all(joint[k] == purpose[k] for k in custody.COMMON))
        _require(joint["publisher_authority_sha256"] == digest(raw_publisher_purpose))
        origin = {k: purpose[k] for k in publisher.ORIGIN_FIELDS}
        _require(all(joint["domains"]["application_db"][k] == v for k, v in origin.items()))

        _require(type(raw_global) is bytes and 0 < len(raw_global) <= 1024**2)
        _require(digest(raw_global) == purpose["global_policy_sha256"])
        capacity = strict_json(raw_global)
        _require(canonical_json(capacity) == raw_global)
        ContractRegistry().validate("GlobalBudgetCapacityPolicy", capacity)
        publisher.positive(capacity["revision"])
        _text(capacity["authority_id"])
        for value in capacity["global_limits"].values():
            _nat(value)

        # This also validates the two bounded canonical inputs, all preexisting
        # liabilities, project partitions and the projected aggregate ceiling.
        proposal = project_tenant_budget_revision(
            snapshot_bytes=raw_snapshot, policy_bytes=raw_tenant
        )
        _require(proposal.changed and proposal.policy_sha256 == subject["policy_sha256"])
        snapshot = strict_json(raw_snapshot)
        tenant = strict_json(raw_tenant)
        _require(
            tenant["revision"] == 1
            and not any(row["tenant_id"] == tenant["tenant_id"] for row in snapshot["policies"])
        )
        _require(
            capacity["deployment_id"]
            == tenant["deployment_id"]
            == purpose["identity"]["deployment_id"]
        )
        _require(capacity["window_id"] == tenant["window_id"] == purpose["window_id"])
        _require(capacity["global_limits"] == snapshot["global_limits"])
        limits = {
            row["dimension"]: row["domain_allocations"]["application_db"]
            for row in tenant["dimensions"]
            if row["dimension"] in ("tokens", "tool_calls", "model_calls", "cost_microunits")
        }
        _require(any(limits.values()))
        raw = canonical_json(
            dict(
                format="aep.application-domain-allocation-original.v1",
                deployment_id=tenant["deployment_id"],
                tenant_id=tenant["tenant_id"],
                domain="application_db",
                publication_operation_id=command["operation_id"],
                publication_request_sha256=digest(raw_publish_command),
                publisher_authority_sha256=digest(raw_publisher_purpose),
                funding_authority_sha256=digest(raw_funding_purpose),
                joint_custody_authority_sha256=digest(raw_joint),
                origin=origin,
                policy_id=tenant["policy_id"],
                policy_revision=tenant["revision"],
                policy_sha256=proposal.policy_sha256,
                global_policy_sha256=purpose["global_policy_sha256"],
                window_id=tenant["window_id"],
                window_start=purpose["window_start"],
                window_end=purpose["window_end"],
                recovery_generation=purpose["identity"]["recovery_generation"],
                allocation_fence=1,
                source_import=dict(
                    environment_id=subject["source_environment_id"],
                    generation=subject["import_generation"],
                    record_sha256=subject["import_sha256"],
                ),
                limits=limits,
            )
        )
        funding.validate_allocation_record_links(
            raw,
            raw_publisher_purpose=raw_publisher_purpose,
            raw_funding_purpose=raw_funding_purpose,
            raw_publish_command=raw_publish_command,
        )
        return raw
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        raise ValueError("application_funding_projection") from None
