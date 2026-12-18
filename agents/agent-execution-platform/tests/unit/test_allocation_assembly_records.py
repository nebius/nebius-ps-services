"""Closed encoding controls; every original below is explicitly synthetic."""

from copy import deepcopy

import pytest
from tests.fixtures.domain_enrollment import authority, command

from ai_support.deployment_control import allocation_assembly_records as r
from ai_support.domain_budgets.enrollment_records import DOMAINS, EnrollmentError, digest, encode


def synthetic_intent():
    purposes = {domain: authority(domain) for domain in DOMAINS}
    value = {
        "format": "aep.allocation-assembly-intent.v1",
        "assembly_id": "assembly-operation",
        "allocation_purpose_sha256": "1" * 64,
        **{k: purposes[DOMAINS[0]].record[k] for k in r.COMMON},
        "domains": {},
    }
    for domain, purpose in purposes.items():
        value["domains"][domain] = {
            **{k: purpose.record[k] for k in r.DOMAIN_FIELDS if k in purpose.record},
            "enrollment_authority_sha256": purpose.digest,
            "database_payload_sha256": "2" * 64,
            "command": command(purpose, operation_id=domain + "-enroll").record,
        }
    return value


def reference(label="version"):
    return r.object_reference(b"{}", label)


def heads():
    result = [r.genesis(digest(encode(synthetic_intent())))]
    for revision in range(1, 9):
        result.append(
            r.successor(
                result[-1],
                reference(str(revision - 1)),
                intent_ref=reference("intent") if revision == 1 else None,
                ack_ref=reference("ack-" + str(revision)) if revision in (3, 5, 7) else None,
            )
        )
    return result


def synthetic_ack():
    return {
        "format": "aep.allocation-assembly-ack.v1",
        "intent_sha256": "1" * 64,
        "domain": DOMAINS[0],
        "authority_sha256": "2" * 64,
        "command_sha256": "3" * 64,
        "operation_sha256": "4" * 64,
        "receipt_sha256": "5" * 64,
        "head_sha256": "6" * 64,
        "revision": 1,
        "fence": 1,
        "state": "enrolled",
        "inventory_sha256": "7" * 64,
        "tail_sequence": 1,
        "tail_sha256": "8" * 64,
    }


def test_exact_intent_and_nine_phase_shapes_roundtrip():
    value = synthetic_intent()
    assert r.intent(r.decode(encode(value))) == value
    assert [x["phase"] for x in heads()] == [
        "genesis",
        "prepared",
        "pending",
        "acknowledged",
        "pending",
        "acknowledged",
        "pending",
        "acknowledged",
        "complete",
    ]
    for value in heads():
        assert r.head(r.decode(encode(value))) == value


@pytest.mark.parametrize("field", tuple(synthetic_intent()))
@pytest.mark.parametrize("mutation", ["missing", "null", "extra"])
def test_intent_is_closed_and_required(field, mutation):
    value = synthetic_intent()
    if mutation == "missing":
        del value[field]
    elif mutation == "null":
        value[field] = None
    else:
        value["extra"] = True
    with pytest.raises((EnrollmentError, ValueError, TypeError)):
        r.intent(value)


@pytest.mark.parametrize("field", r.DOMAIN_FIELDS)
def test_each_domain_original_join_is_required(field):
    value = synthetic_intent()
    del value["domains"][DOMAINS[1]][field]
    with pytest.raises(EnrollmentError):
        r.intent(value)


@pytest.mark.parametrize(
    "fault",
    [
        "alias",
        "assembly-alias",
        "close",
        "fence",
        "authority",
        "uuid",
        "unknown-domain",
        "missing-domain",
    ],
)
def test_domain_command_scope_is_not_interchangeable(fault):
    value = synthetic_intent()
    selected = value["domains"][DOMAINS[1]]
    if fault == "alias":
        selected["command"]["operation_id"] = value["domains"][DOMAINS[0]]["command"][
            "operation_id"
        ]
    elif fault == "assembly-alias":
        selected["command"]["operation_id"] = value["assembly_id"]
    elif fault == "close":
        selected["command"].update(action="close", expected_revision=1, expected_fence=1)
    elif fault == "fence":
        selected["command"]["expected_fence"] = True
    elif fault == "authority":
        selected["command"]["authority_sha256"] = "0" * 64
    elif fault == "uuid":
        selected["installation_operation_id"] = "alias"
    elif fault == "unknown-domain":
        value["domains"]["other"] = selected
    else:
        del value["domains"][DOMAINS[2]]
    with pytest.raises(EnrollmentError):
        r.intent(value)


@pytest.mark.parametrize("revision", range(9))
@pytest.mark.parametrize("fault", ["phase", "pending", "prefix", "previous", "boolean", "extra"])
def test_head_rejects_noncanonical_progression(revision, fault):
    value = deepcopy(heads()[revision])
    if fault == "phase":
        value["phase"] = "arbitrary"
    elif fault == "pending":
        value["pending_domain"] = "unknown"
    elif fault == "prefix":
        value["acknowledgments"][DOMAINS[2]] = None if revision >= 7 else reference()
    elif fault == "previous":
        value["previous"] = reference() if revision == 0 else None
    elif fault == "boolean":
        value["revision"] = True
    else:
        value["extra"] = 1
    with pytest.raises(EnrollmentError):
        r.head(value)


@pytest.mark.parametrize("field", r.ACK_FIELDS)
def test_ack_is_closed_and_has_no_nullable_original(field):
    value = synthetic_ack()
    value[field] = None
    with pytest.raises((EnrollmentError, TypeError)):
        r.acknowledgment(value)


def test_no_head_successor_after_complete_or_unrequested_reference():
    with pytest.raises(EnrollmentError):
        r.successor(heads()[-1], reference())
    with pytest.raises(EnrollmentError):
        r.successor(heads()[1], reference(), ack_ref=reference())


def test_maximum_escaped_versions_fit_complete_head_and_oversize_refuses():
    value = deepcopy(heads()[-1])
    for ref in [value["previous"], value["intent_ref"], *value["acknowledgments"].values()]:
        ref["version_id"] = '"' * 1024
    assert len(encode(r.head(value))) <= r.LIMIT
    value["previous"]["version_id"] += "x"
    with pytest.raises(ValueError):
        r.head(value)


@pytest.mark.parametrize("raw", [b"", b"{}" * 8193, b'{"a":1,"a":1}', b' {"a":1}', b"\xff"])
def test_raw_records_fail_before_custody(raw):
    with pytest.raises(EnrollmentError):
        r.authority(raw)


def test_keys_are_fixed_and_genesis_is_only_detached_expected_bytes():
    value = synthetic_intent()
    names = r.keys("journal", value["allocation_purpose_sha256"])
    assert set(names) == {"intent", "head", *DOMAINS}
    assert len(set(names.values())) == 5
    assert all(name.startswith("journal/allocation-assemblies/") for name in names.values())
    raw = encode(r.genesis(digest(encode(value))))
    observed = r.AssemblyObservation(value["assembly_id"], raw)
    assert not observed.complete and observed.qualified_for_runtime is False
    with pytest.raises(EnrollmentError):
        r.AssemblyObservation(value["assembly_id"], raw, True)
