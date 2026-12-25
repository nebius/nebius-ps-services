"""IAM observations and enrollment restoration against the legacy SDK-shaped code.

Each ``legacy_*`` helper is the pre-observation code, kept verbatim, run on
the same generated messages the adapter now converts.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any

import pytest
from google.protobuf.json_format import ParseDict
from tests import observed

from nebius_vpngw import vm_ha_managed_credentials as managed
from nebius_vpngw import vpngw_sa
from nebius_vpngw.deploy import credential_enrollment
from nebius_vpngw.deploy.credential_enrollment_schema import REQUESTS
from nebius_vpngw.nebius import iam, observations
from nebius_vpngw.nebius.mutations import MUTATIONS, message_digest
from nebius_vpngw.nebius.prepared import PreparedRequest, journal_summary
from nebius_vpngw.nebius.prepared import message as prepared_message

# --- legacy code (36e156b5), verbatim ------------------------------------------


def legacy_resource_identity(resource):
    metadata = getattr(resource, "metadata", None)
    return (
        str(getattr(metadata, "id", "") or ""),
        str(getattr(metadata, "parent_id", "") or ""),
        str(getattr(metadata, "name", "") or ""),
    )


def legacy_require_named_identity(
    resource, *, kind, project_id, expected_name, ownership_labels=None
):
    resource_id, parent_id, name = legacy_resource_identity(resource)
    if not resource_id or parent_id != project_id or name != expected_name:
        raise RuntimeError(f"{kind} identity did not reread exactly")
    if ownership_labels is not None:
        labels = dict(getattr(getattr(resource, "metadata", None), "labels", {}) or {})
        if labels != dict(ownership_labels):
            raise RuntimeError(f"{kind} has foreign or incomplete ownership metadata")
    return resource_id


def legacy_verify_created_iam_edge(observed_edge, parent, expected_spec):
    if observed_edge.metadata.parent_id != parent or message_digest(
        observed_edge.spec
    ) != message_digest(expected_spec):
        raise RuntimeError("Created IAM edge differs from its exact operation receipt")


def legacy_protobuf_timestamp_is_configured(value, field):
    raw = getattr(value, "__pb2_message__", value)
    has_field = getattr(raw, "HasField", None)
    if callable(has_field):
        try:
            if not has_field(field):
                return False
            timestamp = getattr(raw, field, None)
            seconds = getattr(timestamp, "seconds", None)
            nanos = getattr(timestamp, "nanos", None)
            if isinstance(seconds, int) and isinstance(nanos, int):
                return bool(seconds or nanos)
            return True
        except (TypeError, ValueError):
            pass
    return getattr(value, field, None) is not None


def legacy_authorized_key_identity(item):
    metadata = getattr(item, "metadata", None)
    spec = getattr(item, "spec", None)
    account = getattr(getattr(spec, "account", None), "service_account", None)
    return (
        str(getattr(metadata, "id", "") or ""),
        str(getattr(metadata, "parent_id", "") or ""),
        str(getattr(metadata, "name", "") or ""),
        dict(getattr(metadata, "labels", {}) or {}),
        str(getattr(account, "id", "") or ""),
        str(getattr(spec, "data", "") or "").strip(),
        str(getattr(spec, "description", "") or ""),
        legacy_protobuf_timestamp_is_configured(spec, "expires_at"),
    )


def legacy_require_exact_key(
    item, *, project_id, service_account_id, key_name, labels, public_key, expected_key_id=None
):
    key_id, parent_id, name, actual_labels, account_id, data, description, has_expiry = (
        legacy_authorized_key_identity(item)
    )
    if (
        not key_id
        or (expected_key_id is not None and key_id != expected_key_id)
        or parent_id != project_id
        or name != key_name
        or actual_labels != dict(labels)
        or account_id != service_account_id
        or data != public_key.strip()
        or description != managed._key_description(labels)
        or has_expiry
    ):
        raise managed.VMHAManagedCredentialError(
            "managed authorized key has foreign identity or data"
        )
    return key_id


def legacy_restore(record, *, selected, public_key):
    if REQUESTS.get(record["label"]) != record["request_type"]:
        raise RuntimeError("Enrollment request type changed")
    request = MUTATIONS[record["request_type"]].new_request()
    ParseDict(record["request_metadata"], request.__pb2_message__)
    if record["label"] == "authorized-key":
        if record["public_key_sha256"] != selected:
            raise RuntimeError("Enrollment public key changed")
        request.spec.data = public_key
    if message_digest(request) != record["request_sha256"]:
        raise RuntimeError("Enrollment request reconstruction changed")
    return request


def _outcome(call):
    try:
        return "ok", call()
    except Exception as error:
        return type(error), str(error)


# --- named identities ----------------------------------------------------------

LABELS = {"owner": "vpngw", "purpose": "vm-ha"}


@pytest.mark.parametrize("build", ["service_account", "group"])
@pytest.mark.parametrize(
    "fields,expected_name,ownership",
    [
        ({}, "named", LABELS),
        ({}, "named", None),
        ({"labels": {"owner": "vpngw"}}, "named", LABELS),
        ({"labels": {}}, "named", None),
        ({"id": ""}, "named", LABELS),
        ({"parent_id": "project-b"}, "named", LABELS),
        ({}, "other", LABELS),
        ({"labels": {**LABELS, "extra": "x"}}, "named", LABELS),
    ],
)
def test_named_identity_decisions_match_legacy(build, fields, expected_name, ownership):
    kwargs = {"id": "resource-a", "parent_id": "project-a", "name": "named", "labels": LABELS}
    kwargs.update(fields)
    message = getattr(observed, f"{build}_message")(**kwargs)
    convert = getattr(observations, build)
    check = {
        "kind": "Managed VM-HA Service Account",
        "project_id": "project-a",
        "expected_name": expected_name,
        "ownership_labels": ownership,
    }
    legacy = _outcome(lambda: legacy_require_named_identity(message, **check))
    current = _outcome(lambda: vpngw_sa._require_named_identity(convert(message), **check))
    assert current == legacy


def test_absent_reread_fails_as_the_legacy_empty_identity():
    check = {"kind": "Service Account", "project_id": "project-a", "expected_name": "named"}
    legacy = _outcome(lambda: legacy_require_named_identity(None, **check))
    assert _outcome(lambda: vpngw_sa._require_named_identity(None, **check)) == legacy


# --- created grants -----------------------------------------------------------


@pytest.mark.parametrize("kind", ["membership", "permit"])
@pytest.mark.parametrize("change", [None, "parent", "spec", "unknown"])
def test_created_grant_check_matches_legacy(kind, change):
    if kind == "membership":
        prepared = iam.create_membership_request("group-a", "service-account-a")
        message = observed.group_membership_message(
            parent_id="group-a", member_id="service-account-a"
        )
        convert = observations.group_membership
    else:
        prepared = iam.create_access_permit_request("group-a", "project-a", role="editor")
        message = observed.access_permit_message(
            parent_id="group-a", resource_id="project-a", role="editor"
        )
        convert = observations.access_permit
    parent = "group-a"
    if change == "parent":
        parent = "group-b"
    elif change == "spec":
        if kind == "membership":
            message.spec.member_id = "service-account-b"
        else:
            message.spec.role = "viewer"
    elif change == "unknown":
        message.__pb2_message__.spec.MergeFromString(b"\xf8\x3e\x07")
    request = prepared_message(prepared)
    legacy = _outcome(lambda: legacy_verify_created_iam_edge(message, parent, request.spec))
    current = _outcome(
        lambda: vpngw_sa._verify_created_iam_edge(convert(message), parent, prepared)
    )
    assert current == legacy
    assert (current[0] == "ok") == (change is None)


# --- authorized keys ------------------------------------------------------------

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIexample vpngw"
KEY_LABELS = {"vpngw": "gateway-a"}


def _key_fields(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "id": "key-a",
        "parent_id": "project-a",
        "name": "gateway-a-key",
        "labels": KEY_LABELS,
        "service_account_id": "service-account-a",
        "data": KEY,
        "description": managed._key_description(KEY_LABELS),
        "expires_at": None,
    }
    fields.update(changes)
    return fields


@pytest.mark.parametrize(
    "changes,expected_key_id",
    [
        ({}, None),
        ({}, "key-a"),
        ({}, "key-b"),
        ({"id": ""}, None),
        ({"parent_id": "project-b"}, None),
        ({"name": "other"}, None),
        ({"labels": {}}, None),
        ({"service_account_id": "service-account-b"}, None),
        ({"service_account_id": None}, None),
        ({"data": "  " + KEY + "\n"}, None),
        ({"data": KEY + "x"}, None),
        ({"description": "other"}, None),
        ({"expires_at": (0, 0)}, None),
        ({"expires_at": (1, 0)}, None),
        ({"expires_at": (0, 5)}, None),
    ],
)
def test_authorized_key_decisions_match_legacy(changes, expected_key_id):
    message = observed.authorized_key_message(**_key_fields(**changes))
    check = {
        "project_id": "project-a",
        "service_account_id": "service-account-a",
        "key_name": "gateway-a-key",
        "labels": KEY_LABELS,
        "public_key": " " + KEY + " ",
        "expected_key_id": expected_key_id,
    }
    legacy = _outcome(lambda: legacy_require_exact_key(message, **check))
    current = _outcome(
        lambda: managed._require_exact_key(observations.authorized_key(message), **check)
    )
    assert current == legacy


def test_authorized_key_projection_matches_legacy_identity():
    for changes in ({}, {"service_account_id": None}, {"expires_at": (0, 0)}, {"data": " k "}):
        message = observed.authorized_key_message(**_key_fields(**changes))
        key = observations.authorized_key(message)
        legacy = legacy_authorized_key_identity(message)
        assert (
            key.id,
            key.parent_id,
            key.name,
            dict(key.labels),
            key.service_account_id,
            key.public_key.strip(),
            key.description,
            key.expires,
        ) == legacy


# --- enrollment restoration -----------------------------------------------------


def _requests() -> dict[str, Any]:
    labels = {"owner": "vpngw"}
    return {
        "service-account": iam.create_service_account_request(
            "project-a", "gateway-ha", labels=labels, description="VPNGW"
        ),
        "group": iam.create_group_request("project-a", "gateway-ha", labels=labels),
        "membership": iam.create_membership_request("group-a", "service-account-a"),
        "permit": iam.create_access_permit_request("group-a", "project-a", role="editor"),
        "authorized-key": iam.create_authorized_key_request(
            "project-a",
            "gateway-ha-key",
            service_account_id="service-account-a",
            labels=labels,
            description="VPNGW key",
            public_key=KEY,
        ),
    }


def _legacy_requests() -> dict[str, Any]:
    """The generated requests each IAM builder returned before it prepared them."""
    from nebius.api.nebius.common.v1 import ResourceMetadata
    from nebius.api.nebius.iam.v1 import (
        AccessPermitSpec,
        Account,
        AuthPublicKeySpec,
        GroupMembershipSpec,
        GroupSpec,
        ServiceAccountSpec,
    )

    labels = {"owner": "vpngw"}
    account = Account(service_account=Account.ServiceAccount(id="service-account-a"))
    return {
        "service-account": MUTATIONS["CreateServiceAccountRequest"].new_request(
            metadata=ResourceMetadata(parent_id="project-a", name="gateway-ha", labels=labels),
            spec=ServiceAccountSpec(description="VPNGW"),
        ),
        "group": MUTATIONS["CreateGroupRequest"].new_request(
            metadata=ResourceMetadata(parent_id="project-a", name="gateway-ha", labels=labels),
            spec=GroupSpec(),
        ),
        "membership": MUTATIONS["CreateGroupMembershipRequest"].new_request(
            metadata=ResourceMetadata(parent_id="group-a"),
            spec=GroupMembershipSpec(member_id="service-account-a"),
        ),
        "permit": MUTATIONS["CreateAccessPermitRequest"].new_request(
            metadata=ResourceMetadata(parent_id="group-a"),
            spec=AccessPermitSpec(resource_id="project-a", role="editor"),
        ),
        "authorized-key": MUTATIONS["CreateAuthPublicKeyRequest"].new_request(
            metadata=ResourceMetadata(parent_id="project-a", name="gateway-ha-key", labels=labels),
            spec=AuthPublicKeySpec(account=account, description="VPNGW key", data=KEY),
        ),
    }


@pytest.mark.parametrize("label", sorted(REQUESTS))
def test_iam_builders_prepare_the_legacy_request_bytes(label):
    prepared = _requests()[label]
    legacy = _legacy_requests()[label]
    assert isinstance(prepared, PreparedRequest)
    assert prepared.request_type == type(legacy).__name__
    assert prepared.sha256 == message_digest(legacy)
    assert prepared_message(prepared).__pb2_message__.SerializeToString(
        deterministic=True
    ) == legacy.__pb2_message__.SerializeToString(deterministic=True)
    assert prepared.facts.spec_sha256 == message_digest(legacy.spec)
    assert prepared == PreparedRequest(legacy)


def _record(label: str, prepared: PreparedRequest) -> dict[str, Any]:
    assert isinstance(prepared, PreparedRequest)
    record = {"label": label, "request_sha256": prepared.sha256}
    record.update(journal_summary(prepared).record_fields())
    return record


def _current_restore(monkeypatch, *, selected: str, public_key: str):
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        credential_enrollment, "Cloud", lambda *args, **kwargs: captured.update(kwargs)
    )
    journal = credential_enrollment.EnrollmentJournal.__new__(
        credential_enrollment.EnrollmentJournal
    )
    journal.state = {"transaction": {"selected": selected, "execution_id": "e" * 32}}
    journal.cloud(SimpleNamespace(), public_key)
    return captured["restore_request"]


RESTORE_CASES = []
for _label in REQUESTS:
    for _tamper in (None, "type", "digest", "metadata"):
        RESTORE_CASES.append((_label, _tamper))
RESTORE_CASES.append(("authorized-key", "key"))  # only that receipt binds the selected key digest


@pytest.mark.parametrize(("label", "tamper"), RESTORE_CASES)
def test_enrollment_restore_matches_legacy_bytes_and_refusals(monkeypatch, label, tamper):
    request = _requests()[label]
    record = _record(label, request)
    selected = hashlib.sha256(KEY.encode()).hexdigest()
    public_key = KEY
    if tamper == "type":
        record["request_type"] = (
            "CreateGroupRequest" if label != "group" else "CreateAccessPermitRequest"
        )
    elif tamper == "digest":
        record["request_sha256"] = "0" * 64
    elif tamper == "key":
        record["public_key_sha256"] = "0" * 64
    elif tamper == "metadata":
        record["request_metadata"]["metadata"]["name"] = "renamed"
    legacy = _outcome(lambda: legacy_restore(record, selected=selected, public_key=public_key))
    restore = _current_restore(monkeypatch, selected=selected, public_key=public_key)
    current = _outcome(lambda: restore(record))
    if legacy[0] == "ok":
        assert current[0] == "ok"
        restored = current[1]
        assert isinstance(restored, PreparedRequest)
        assert restored.request_type == type(legacy[1]).__name__
        assert restored.sha256 == message_digest(legacy[1]) == record["request_sha256"]
        assert restored == request
    else:
        assert current == legacy
    if tamper is None:
        assert current[0] == "ok"


def test_public_key_text_is_restored_only_for_authorized_keys():
    from nebius_vpngw.nebius.prepared import PreparedRequestError, restore_summary

    record = _record("group", _requests()["group"])
    with pytest.raises(PreparedRequestError):
        restore_summary(record["request_type"], record["request_metadata"], public_key=KEY)


# --- detachment -------------------------------------------------------------------


def test_iam_observations_are_detached_and_frozen():
    message = observed.authorized_key_message(**_key_fields())
    key = observations.authorized_key(message)
    message.metadata.labels = {"changed": "yes"}
    message.spec.data = "other"
    message.__pb2_message__.spec.expires_at.seconds = 9
    assert dict(key.labels) == KEY_LABELS and key.public_key == KEY and not key.expires
    with pytest.raises(AttributeError):
        key.public_key = "x"  # type: ignore[misc]
    group = observed.group_message(labels=LABELS)
    value = observations.group(group)
    group.metadata.labels = {}
    assert dict(value.labels) == LABELS
