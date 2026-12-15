"""Fixed resource component identity across C1-C5; no runtime qualification."""

import dataclasses
import hashlib
import json
from threading import Event

import pytest
from tests.unit import test_resource_control_records as records_fixture
from tests.unit import test_resource_control_store as store_fixture
from tests.unit import test_resource_coverage as coverage_fixture
from tests.unit import test_resource_observation_candidates as observation_fixture
from tests.unit import test_resource_policy as policy_fixture
from tests.unit import test_resource_recovery as recovery_fixture

from ai_support import resource_control_records as records
from ai_support import resource_observation_candidates as observations
from ai_support import resource_policy as policy
from ai_support import resource_recovery as recovery
from ai_support.contracts import canonical_json
from ai_support.resource_contract import load_resource_contract_schema

CURRENT_SIZE = 1_415_756
CURRENT_SHA = "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
PREDECESSOR_SIZE = 1_414_885
PREDECESSOR_SHA = "8d4a4f5f95e3f74f53183356c0e29b531f63c3334255b6dc73d5c3d67b8f0afc"
APIS = (
    "policy",
    "observation",
    "coverage",
    "recovery",
    "record-encode",
    "record-decode",
    "request-encode",
    "request-decode",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


@pytest.fixture(scope="module")
def scenario(schema_bytes):
    # Real existing pure-owner fixture composition; no constant or schema patch.
    return store_fixture.scenario.__wrapped__(schema_bytes)


def test_component_asset_has_the_existing_resource_owners_exact_identity(schema_bytes):
    assert len(schema_bytes) == CURRENT_SIZE and sha(schema_bytes) == CURRENT_SHA
    assert (policy._SCHEMA_BYTES, policy._SCHEMA_SHA256) == (CURRENT_SIZE, CURRENT_SHA)
    for owner in (observations, recovery, records):
        assert (owner._SCHEMA_SIZE, owner._SCHEMA_SHA) == (CURRENT_SIZE, CURRENT_SHA)


def test_current_c1_through_c5_fixture_composition_is_usable(scenario, schema_bytes):
    compiled = policy_fixture.compile_policy(policy_fixture.policy(), schema_bytes)
    assert compiled.input_fingerprint
    assert coverage_fixture.classify(scenario["coverage_args"]) == scenario["coverage_candidate"]
    assert recovery_fixture.evaluate(scenario["recovery_case"]) == scenario["recovery_candidate"]
    for request in (*scenario["requests"].values(), scenario["owner_recovery_request"]):
        raw = records._encode_resource_control_request(
            request, schema_bytes=schema_bytes, cancel_event=Event()
        )
        assert raw == request.canonical_bytes
        assert (
            records._decode_resource_control_request(
                raw, schema_bytes=schema_bytes, cancel_event=Event()
            )
            == request
        )


@pytest.fixture(scope="module")
def predecessor_schema(schema_bytes):
    value = json.loads(schema_bytes)
    binding = value["$defs"]["ApplicationServiceDatabaseBinding"]
    for suffix in ("role", "secret_ref", "database_access", "pool_limit"):
        key = "case_command_control_" + suffix
        del binding["properties"][key]
        binding["required"].remove(key)
    raw = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
    # This establishes the exact previous whole file, not an arbitrary mutation.
    assert len(raw) == PREDECESSOR_SIZE and sha(raw) == PREDECESSOR_SHA
    return raw


def invoke(api, schema, scenario):
    if api == "policy":
        return policy_fixture.compile_policy(policy_fixture.policy(), schema)
    if api == "observation":
        return observation_fixture.classify(
            observation_fixture.batch(observation_fixture.sample()), schema
        )
    if api == "coverage":
        return coverage_fixture.classify(scenario["coverage_args"] | {"schema_bytes": schema})
    if api == "recovery":
        return recovery_fixture.evaluate(scenario["recovery_case"], schema_bytes=schema)
    scope = scenario["records"]["StoreScope"]
    request = scenario["requests"]["fence"]
    kwargs = {"schema_bytes": schema, "cancel_event": Event()}
    if api == "record-encode":
        return records._encode_resource_control_record(scope, **kwargs)
    if api == "record-decode":
        return records._decode_resource_control_record(
            "StoreScope", canonical_json(records_fixture.projection(scope)), **kwargs
        )
    if api == "request-encode":
        return records._encode_resource_control_request(request, **kwargs)
    assert api == "request-decode"
    return records._decode_resource_control_request(request.canonical_bytes, **kwargs)


@pytest.mark.parametrize("api", APIS)
def test_exact_predecessor_is_refused_by_every_current_entry(api, predecessor_schema, scenario):
    with pytest.raises(
        ValueError,
        match=r"^(resource_policy_schema|observation_batch_schema|resource_coverage_schema|resource_recovery_schema|resource_control_shape)$",
    ):
        invoke(api, predecessor_schema, scenario)


def altered_schema(schema, mutation):
    if mutation == "same-length-whitespace":
        changed = schema.replace(b"{\n", b"{ ", 1)
        assert len(changed) == len(schema) and changed != schema
        assert json.loads(changed) == json.loads(schema)
        return changed
    if mutation == "malformed":
        return b"[" + schema[1:]
    if mutation == "truncation":
        return schema[:-1]
    if mutation == "append":
        return schema + b"\n"
    value = json.loads(schema)
    target = value["$defs"]["ResourceManagementPolicy"]
    if mutation == "reachable-constraint":
        target["properties"]["recovery_stable_ms"]["minimum"] = 0
    else:
        assert mutation == "remote-ref"
        target["$ref"] = "https://schemas.invalid/never-fetch.json"
    raw = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
    assert raw != schema
    return raw


@pytest.mark.parametrize("api", APIS)
@pytest.mark.parametrize(
    "mutation",
    (
        "same-length-whitespace",
        "malformed",
        "reachable-constraint",
        "remote-ref",
        "truncation",
        "append",
    ),
)
def test_altered_whole_schema_is_refused(api, mutation, schema_bytes, scenario):
    changed = altered_schema(schema_bytes, mutation)
    with pytest.raises(
        ValueError,
        match=r"^(resource_policy_schema|observation_batch_schema|resource_coverage_schema|resource_recovery_schema|resource_control_shape)$",
    ):
        invoke(api, changed, scenario)


def project(value):
    """Independent dataclass-field projection; never call the production projector."""
    if dataclasses.is_dataclass(value):
        return {
            field.name: project(getattr(value, field.name)) for field in dataclasses.fields(value)
        }
    if type(value) is bytes:
        return {"json": json.loads(value), "sha256": sha(value)}
    if type(value) is tuple:
        return [project(item) for item in value]
    return value


def fingerprint(kind, value):
    return sha(canonical_json({"kind": kind, "version": 1, "value": value}))


def test_current_digest_is_bound_by_independent_c1_through_c4_fingerprints(scenario, schema_bytes):
    value = policy_fixture.policy()
    compiled = policy_fixture.compile_policy(value, schema_bytes)
    policy_inputs = {
        "policy": value,
        "expected_platform_profile_digest": value["platform_profile_digest"],
        "schema_sha256": sha(schema_bytes),
    }
    assert compiled.input_fingerprint == fingerprint(
        "resource-policy-compilation-v1", policy_inputs
    )

    batch = observation_fixture.batch(observation_fixture.sample())
    candidate = observation_fixture.classify(batch, schema_bytes)
    observation_inputs = {
        "batch": batch,
        "registration": dataclasses.asdict(observation_fixture.registration()),
        "prior": dataclasses.asdict(observation_fixture.empty_prior()),
        "received_time_pins": dataclasses.asdict(candidate.received_time_pins),
        "schema_sha256": sha(schema_bytes),
    }
    assert candidate.input_fingerprint == fingerprint(
        "resource-observation-candidate-v1", observation_inputs
    )

    args = scenario["coverage_args"]
    coverage_inputs = {
        name: project(args[name])
        for name in (
            "batch_json",
            "registration",
            "observation_candidate",
            "correlations",
            "qualification",
            "received_pins",
        )
    }
    coverage_inputs["schema_sha256"] = sha(schema_bytes)
    assert scenario["coverage_candidate"].input_fingerprint == fingerprint(
        "resource-coverage-candidate-v1", coverage_inputs
    )

    case = scenario["recovery_case"]
    recovery_inputs = {
        name: project(case[name]) for name in ("policy", "registration", "prior", "evidence", "now")
    }
    recovery_inputs["schema_sha256"] = sha(schema_bytes)
    assert scenario["recovery_candidate"].input_fingerprint == fingerprint(
        "resource-recovery-candidate-v1", recovery_inputs
    )
    for kind, inputs in (
        ("resource-policy-compilation-v1", policy_inputs),
        ("resource-observation-candidate-v1", observation_inputs),
        ("resource-coverage-candidate-v1", coverage_inputs),
        ("resource-recovery-candidate-v1", recovery_inputs),
    ):
        assert fingerprint(kind, inputs) != fingerprint(
            kind, inputs | {"schema_sha256": PREDECESSOR_SHA}
        )


@pytest.mark.parametrize("operation", ("ingestion", "recovery"))
def test_c5_old_schema_envelope_is_refused_before_connection_access(
    operation, scenario, schema_bytes
):
    original = (
        scenario["owner_recovery_request"]
        if operation == "recovery"
        else scenario["requests"][operation]
    )
    before = original.canonical_bytes
    changed = records_fixture.replace_payload(original, schema_sha256=PREDECESSOR_SHA)
    altered = dict(scenario)
    if operation == "recovery":
        altered["owner_recovery_request"] = changed
    else:
        altered["requests"] = scenario["requests"] | {operation: changed}
    owner, arguments = store_fixture.arguments(operation, altered, schema_bytes)

    class NoConnectionAccess:
        def __getattribute__(self, name):
            pytest.fail("old schema envelope reached connection access: " + name)

    with pytest.raises(ValueError, match="^resource_control_identity$"):
        owner(NoConnectionAccess(), **arguments)
    assert original.canonical_bytes == before
    assert dict(original.payload)["schema_sha256"] == CURRENT_SHA
