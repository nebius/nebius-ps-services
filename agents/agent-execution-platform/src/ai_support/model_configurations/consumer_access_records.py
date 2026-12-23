"""Closed detached consumer inputs; decoding never establishes current authority."""

import base64
import re

from ai_support.agents.invocation_records import (
    closed,
    digest,
    human_reference,
    identifier,
    integer,
    require,
    sha,
    timestamp,
)
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations.qualification import decode_model_qualification

ENVELOPE_LIMIT = 2 * 1024 * 1024
SNAPSHOT_LIMIT = ENVELOPE_LIMIT - 4096
PURPOSES = frozenset(
    (
        "general",
        "code",
        "investigation",
        "decision",
        "troubleshooting",
        "judging",
        "review",
        "verification",
    )
)
UNAVAILABLE = (
    "model_missing",
    "model_disabled",
    "no_active_revision",
    "profile_unsupported",
    "connection_unavailable",
    "publication_unavailable",
    "gateway_unavailable",
    "qualification_unavailable",
)
SNAPSHOT_FIELDS = frozenset(
    [
        "schema_version",
        "kind",
        "tenant_id",
        "application_project_id",
        "invocation_id",
        "invocation_original_sha256",
        "invocation_bytes_sha256",
        "server_contract_identity_sha256",
        "invocation_head_revision",
        "cancellation_generation",
        "backend_pid",
        "transaction_id",
        "human",
        "idle_expires_at",
        "expires_at",
        "slots",
    ]
)
SLOT_FIELDS = frozenset(
    [
        "slot",
        "definition",
        "parent_agent_definition_id",
        "purpose",
        "selection_source",
        "selection",
        "default_provenance",
        "active",
    ]
)
CONFIG_FIELDS = frozenset(
    [
        "configuration_id",
        "desired_revision",
        "active_revision",
        "environment_id",
        "state",
        "candidate_digest",
        "settings",
        "source_pins",
        "requires_credentials_manage",
        "credential_generation",
    ]
)
CONNECTION_FIELDS = frozenset(
    [
        "connection_id",
        "owner_scope",
        "revision",
        "active_revision",
        "state",
        "candidate_digest",
        "credential_connection_id",
        "credential_generation",
    ]
)
PUBLICATION_FIELDS = frozenset(
    [
        "deployment_id",
        "environment_id",
        "active_generation",
        "publication_id",
        "configuration_digest",
        "release_manifest_digest",
        "import_record_sha256",
        "original_inputs_sha256",
        "activation_record_sha256",
    ]
)
QUALIFICATION_FIELDS = frozenset(
    [
        "qualification_id",
        "operation_id",
        "canonical_bytes",
        "completion_sha256",
        "valid_until",
        "approval_sha256",
        "request_sha256",
        "response_sha256",
        "transcript_sha256",
        "observation_sha256",
    ]
)
GATEWAY_FIELDS = frozenset(
    [
        "registration_id",
        "registration_revision",
        "certificate_sha256",
        "certificate_not_before",
        "certificate_not_after",
        "registration_expires_at",
        "designation_revision",
        "boot_id",
        "boot_epoch",
        "load_id",
        "load_generation",
        "load_sha256",
        "issued_at",
        "expires_at",
        "acknowledgement_sha256",
        "acknowledged_at",
        "declared_runtime_digest",
    ]
)
_INTEGER_FIELDS = frozenset(
    [
        "revision",
        "desired_revision",
        "active_revision",
        "configuration_revision",
        "connection_revision",
        "max_output_tokens",
        "max_cost_microunits",
        "deadline_seconds",
        "max_retention_seconds",
    ]
)


def _structure(value):
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 24 and count <= 20000)
        if type(item) is dict:
            for key, member in item.items():
                identifier(key)
                if key in _INTEGER_FIELDS and member is not None:
                    integer(
                        member, 0 if key in ("max_cost_microunits", "max_retention_seconds") else 1
                    )
                pending.append((member, depth + 1))
        elif type(item) is list:
            pending.extend((member, depth + 1) for member in item)
        elif type(item) is str:
            require("\x00" not in item and not any(0xD800 <= ord(char) <= 0xDFFF for char in item))
        else:
            require(item is None or type(item) in (bool, int, float))


def _bound(value, limit):
    raw = canonical_json(value)
    require(0 < len(raw) <= limit)
    return raw


def selection(value):
    _structure(value)
    ContractRegistry().validate("ModelSelection", value)
    identifier(value["configuration_id"])
    return _bound(value, 65536)


def _provenance(value, purpose):
    closed(value, {"state", "purpose", "revision", "record_sha256", "member"})
    require(value["purpose"] == purpose)
    if value["state"] in ("unconsulted", "absent"):
        require(all(value[key] is None for key in ("revision", "record_sha256", "member")))
        return
    require(value["state"] == "present")
    integer(value["revision"])
    digest(value["record_sha256"])
    member = value["member"]
    closed(
        member,
        {"purpose", "selection", "configuration_id", "configuration_revision", "candidate_digest"},
    )
    require(member["purpose"] == purpose)
    if member["selection"] is None:
        require(
            all(
                member[key] is None
                for key in ("configuration_id", "configuration_revision", "candidate_digest")
            )
        )
    else:
        selection(member["selection"])
        require(identifier(member["configuration_id"]) == member["selection"]["configuration_id"])
        integer(member["configuration_revision"])
        digest(member["candidate_digest"])


def _qualification(value):
    closed(value, QUALIFICATION_FIELDS)
    for name in ("qualification_id", "operation_id"):
        identifier(value[name])
    for name in QUALIFICATION_FIELDS - {
        "qualification_id",
        "operation_id",
        "canonical_bytes",
        "valid_until",
    }:
        digest(value[name])
    timestamp(value["valid_until"])
    packed = value["canonical_bytes"]
    closed(packed, {"encoding", "data", "sha256"})
    require(
        packed["encoding"] == "base64"
        and type(packed["data"]) is str
        and 1 <= len(packed["data"]) <= 349528
    )
    digest(packed["sha256"])
    try:
        raw = base64.b64decode(packed["data"], validate=True)
    except (ValueError, TypeError):
        raise ValueError("Model consumer qualification rejected") from None
    require(
        1 <= len(raw) <= 262144
        and base64.b64encode(raw).decode() == packed["data"]
        and sha(raw) == packed["sha256"]
    )
    result = decode_model_qualification(raw)
    q = result.record
    require(
        q["status"] == "succeeded"
        and q["qualification_id"] == value["qualification_id"]
        and q["operation_id"] == value["operation_id"]
    )
    require(q["completion"]["receipt_sha256"] == value["completion_sha256"])
    # Existing qualification originals permit UTC spelling without microseconds.
    from ai_support.model_configurations.qualification import _time

    require(_time(q["valid_until"]) == timestamp(value["valid_until"]))
    require(
        q["executor_transcript_sha256"] == value["transcript_sha256"]
        and q["independent_observations_sha256"] == value["observation_sha256"]
    )
    require(
        q["project_revision"]["source_pins"]["approval_policy_sha256"] == value["approval_sha256"]
    )
    return q


def _active(value, snapshot, slot):
    require(type(value) is dict)
    if value.get("state") == "unavailable":
        closed(value, {"state", "code"})
        require(value["code"] in UNAVAILABLE)
        return
    closed(
        value,
        {
            "state",
            "configuration",
            "connection",
            "declaration",
            "publication",
            "qualification",
            "gateway",
        },
    )
    require(value["state"] == "retained_inputs")
    config, connection, declaration, publication, gateway = (
        value[key]
        for key in ("configuration", "connection", "declaration", "publication", "gateway")
    )
    closed(config, CONFIG_FIELDS)
    closed(connection, CONNECTION_FIELDS)
    closed(publication, PUBLICATION_FIELDS)
    closed(gateway, GATEWAY_FIELDS)
    for item, bound in (
        (config, 65536),
        (connection, 16384),
        (declaration, 65536),
        (publication, 16384),
        (gateway, 65536),
    ):
        _bound(item, bound)
    registry = ContractRegistry()
    for name, record in (
        ("ProjectModelSettings", config["settings"]),
        ("ProjectModelDraftSourcePins", config["source_pins"]),
        ("ProjectModelPublication", declaration),
    ):
        registry.validate(name, record)
    require(
        declaration["publication_id"]
        == "pmp:"
        + sha(
            canonical_json(
                {key: item for key, item in declaration.items() if key != "publication_id"}
            )
        )
    )
    for name in ("configuration_id", "environment_id"):
        identifier(config[name])
    for name in ("desired_revision", "active_revision"):
        integer(config[name])
    require(
        config["requires_credentials_manage"] is False and config["credential_generation"] is None
    )
    require(
        config["state"] in ("draft", "validated", "review_pending", "reviewed", "active", "failed")
    )
    digest(config["candidate_digest"])
    require(connection["owner_scope"] == "project" and connection["credential_generation"] is None)
    for name in ("connection_id", "credential_connection_id"):
        identifier(connection[name])
    integer(connection["revision"])
    if connection["active_revision"] is not None:
        integer(connection["active_revision"])
    require(
        connection["state"]
        in ("draft", "validated", "qualification_required", "active", "reconciliation_required")
    )
    digest(connection["candidate_digest"])
    for name in PUBLICATION_FIELDS:
        if name == "active_generation":
            integer(publication[name])
        elif name.endswith(("sha256", "digest")):
            digest(publication[name])
        else:
            identifier(publication[name])
    for name in GATEWAY_FIELDS:
        if name.endswith(("sha256", "digest")):
            digest(gateway[name])
        elif name in (
            "registration_revision",
            "designation_revision",
            "boot_epoch",
            "load_generation",
        ):
            integer(gateway[name])
        elif name in (
            "certificate_not_before",
            "certificate_not_after",
            "registration_expires_at",
            "issued_at",
            "expires_at",
            "acknowledged_at",
        ):
            timestamp(gateway[name])
        else:
            identifier(gateway[name])
    q = _qualification(value["qualification"])
    p = q["project_revision"]
    require(
        config["configuration_id"]
        == slot["selection"]["configuration_id"]
        == p["configuration_id"]
        == declaration["configuration_id"]
    )
    require(config["active_revision"] == p["revision"] == declaration["configuration_revision"])
    require(config["candidate_digest"] == p["candidate_digest"] == declaration["candidate_digest"])
    require(
        config["settings"] == p["settings"] == declaration["settings"]
        and config["source_pins"] == p["source_pins"] == declaration["source_pins"]
    )
    require(
        config["environment_id"]
        == publication["environment_id"]
        == q["environment_id"]
        == declaration["environment_id"]
    )
    require(publication["deployment_id"] == q["deployment_id"])
    require(
        declaration["qualification_record_id"] == q["qualification_id"]
        and declaration["qualification_digest"]
        == value["qualification"]["canonical_bytes"]["sha256"]
    )
    require(
        connection["connection_id"] == p["connection_id"] == config["settings"]["connection_id"]
    )
    require(
        connection["revision"]
        == p["connection_revision"]
        == config["source_pins"]["connection_revision"]
    )
    require(
        connection["credential_connection_id"]
        == declaration["credential_connection_id"]
        == q["connection_revision"]["credential_connection_id"]
    )
    for key in ("tenant_id", "application_project_id"):
        require(p[key] == q["connection_revision"][key] == declaration[key] == snapshot[key])
    require(connection["candidate_digest"] == q["connection_revision"]["candidate_digest"])
    require(connection["revision"] == q["connection_revision"]["revision"])
    require(connection["connection_id"] == q["connection_revision"]["connection_id"])
    for key in (
        "model_profile_digest",
        "provider_binding_digest",
        "authentication_profile_id",
        "authentication_profile_digest",
        "auth_profile",
        "credential_generation",
        "connection_grant_revision",
    ):
        require(declaration[key] == q["selected"][key])
    for key in ("certificate_not_after", "registration_expires_at", "expires_at"):
        require(timestamp(snapshot["expires_at"]) <= timestamp(gateway[key]))


def decode_snapshot(raw):
    require(type(raw) is bytes and 0 < len(raw) <= SNAPSHOT_LIMIT)
    value = strict_json(raw, max_bytes=SNAPSHOT_LIMIT, max_nodes=20000)
    _structure(value)
    closed(value, SNAPSHOT_FIELDS)
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(value["kind"] == "activation_model_access_inputs")
    for key in ("tenant_id", "application_project_id", "invocation_id"):
        identifier(value[key])
    for key in (
        "invocation_original_sha256",
        "invocation_bytes_sha256",
        "server_contract_identity_sha256",
    ):
        digest(value[key])
    require(
        type(value["invocation_head_revision"]) is int and value["invocation_head_revision"] == 1
    )
    require(type(value["cancellation_generation"]) is int and value["cancellation_generation"] == 0)
    require(type(value["backend_pid"]) is int and 1 <= value["backend_pid"] <= 2147483647)
    xid = value["transaction_id"]
    require(
        type(xid) is str
        and re.fullmatch(r"[1-9][0-9]{0,19}", xid) is not None
        and int(xid) <= 2**64 - 1
    )
    human_reference(value["human"])
    expires = timestamp(value["expires_at"])
    require(
        expires <= timestamp(value["idle_expires_at"])
        and expires <= timestamp(value["human"]["original_session_expires_at"])
    )
    require(type(value["slots"]) is list and len(value["slots"]) == 3)
    root = None
    identities = set()
    for role, slot in zip(("root", "reviewer", "verifier"), value["slots"], strict=True):
        closed(slot, SLOT_FIELDS)
        require(
            slot["slot"] == role
            and slot["purpose"] in PURPOSES
            and slot["selection_source"] in ("configured", "purpose_default", "parent")
        )
        reference = slot["definition"]
        closed(
            reference,
            {"agent_definition_id", "revision", "candidate_digest", "author_principal_id"},
        )
        identifier(reference["agent_definition_id"])
        require(reference["agent_definition_id"] not in identities)
        identities.add(reference["agent_definition_id"])
        identifier(reference["author_principal_id"])
        integer(reference["revision"])
        digest(reference["candidate_digest"])
        if role == "root":
            root = reference["agent_definition_id"]
            require(
                slot["parent_agent_definition_id"] is None and slot["selection_source"] != "parent"
            )
        else:
            require(
                slot["parent_agent_definition_id"] == root
                and slot["purpose"] == ("review" if role == "reviewer" else "verification")
            )
        selection(slot["selection"])
        _provenance(slot["default_provenance"], slot["purpose"])
        require(
            (slot["selection_source"] == "configured")
            == (slot["default_provenance"]["state"] == "unconsulted")
        )
        provenance = slot["default_provenance"]
        if slot["selection_source"] == "purpose_default":
            require(
                provenance["state"] == "present"
                and provenance["member"]["selection"] == slot["selection"]
            )
        elif slot["selection_source"] == "parent":
            require(slot["selection"] == value["slots"][0]["selection"])
            require(
                provenance["state"] == "absent"
                or (provenance["state"] == "present" and provenance["member"]["selection"] is None)
            )
        if role != "root":
            require(
                reference["author_principal_id"]
                != value["slots"][0]["definition"]["author_principal_id"]
            )
        _active(slot["active"], value, slot)
    return value


def decode_envelope(raw, snapshot_raw):
    require(type(raw) is bytes and 0 < len(raw) <= ENVELOPE_LIMIT)
    envelope = strict_json(raw, max_bytes=ENVELOPE_LIMIT, max_nodes=20000)
    closed(envelope, {"schema_version", "snapshot", "snapshot_sha256", "observed_at"})
    require(type(envelope["schema_version"]) is int and envelope["schema_version"] == 1)
    digest(envelope["snapshot_sha256"])
    require(type(snapshot_raw) is bytes and sha(snapshot_raw) == envelope["snapshot_sha256"])
    snapshot = decode_snapshot(snapshot_raw)
    require(snapshot == envelope["snapshot"])
    require(timestamp(envelope["observed_at"]) < timestamp(snapshot["expires_at"]))
    return snapshot, envelope["snapshot_sha256"], envelope["observed_at"]
