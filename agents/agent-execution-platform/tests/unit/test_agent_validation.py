"""Inert validation, original signatures and the actual receipt/transport owners.

Unit stores are explicit substitutes for SQL, not persistence qualification.
"""

import asyncio
import copy
import hashlib
import json
import os
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from tests.unit import test_agent_configuration as compiler_fixture
from tests.unit import test_configuration_assembly as signed_fixture

from ai_support import api
from ai_support.agents import service, validation
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.domain import CurrentAuthorityError, Domain

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def configuration():
    return compiler_fixture.inputs.__wrapped__()


def candidate(profile):
    # Pure diagnostic fixture only; loader tests below use original signatures.
    return validation._Candidate(canonical_json(profile), b'{"fixture":"pure"}')


def request(keys=("valid-command-key",), *, payload=None, path="/agents/agent/validate"):
    identity = hashlib.sha256(canonical_json({})).hexdigest()
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("example.invalid", 443),
            "path": path,
            "query_string": b"",
            "headers": [
                (b"origin", b"https://example.invalid"),
                (b"x-csrf-token", b"csrf"),
                (b"x-aep-contract-identity", identity.encode()),
                *((b"idempotency-key", key.encode("latin1")) for key in keys),
            ],
            "state": {"payload": payload},
        }
    )


def session():
    return {
        "tenant_id": "tenant",
        "principal_id": "author",
        "csrf_token": "csrf",
        "governance_permissions": [],
        "project_permissions": {"permissions": ["project.agents.manage"]},
    }


@pytest.mark.parametrize(
    "keys",
    [
        (),
        ("valid-command-key", "valid-command-key"),
        ("valid-command-key", "different-key-123"),
        ("has.a.period-1234",),
        ("has~a~tilde-12345",),
        ("contains space123",),
        ("x" * 15,),
        ("x" * 129,),
        ("x" * 15 + "é",),
        ("x" * 16 + "\n",),
    ],
)
def test_canonical_mutation_rejects_invalid_or_duplicate_retry_keys(keys):
    owner = SimpleNamespace(identity={})
    owner.contract_identity = lambda value: Domain.contract_identity(owner, value)
    with pytest.raises(HTTPException) as error:
        Domain.mutation(
            owner, request(keys), session(), "project.agents.manage", "https://example.invalid"
        )
    assert error.value.status_code == 400


@pytest.mark.parametrize("key", ["x" * 16, "x" * 128, "aA0_-aA0_-aA0_-aa"])
def test_canonical_mutation_accepts_exact_public_grammar(key):
    owner = SimpleNamespace(identity={})
    owner.contract_identity = lambda value: Domain.contract_identity(owner, value)
    assert (
        Domain.mutation(
            owner, request((key,)), session(), "project.agents.manage", "https://example.invalid"
        )
        == key
    )


def test_missing_candidate_and_all_authorities_remain_explicit(configuration):
    settings, _ = configuration
    result = validation.check_configuration(settings, None)
    assert result == {
        "rule_profile": "agent-validation-v1",
        "outcome": "draft",
        "blocking_codes": ["configuration_unavailable", "model_authority_unavailable"],
        "candidate": None,
        "template_catalog_sha256": None,
    }


def test_exact_reference_success_is_detached_and_never_a_model_grant(configuration):
    settings, profile = configuration
    settings["safeguards"].update(max_helpers=0, max_parallel_helpers=0)
    before = copy.deepcopy(settings)
    selected = candidate(profile)
    result = validation.check_configuration(settings, selected)
    assert result["outcome"] == "draft"
    assert "model_authority_unavailable" in result["blocking_codes"]
    assert result["candidate"] == {"fixture": "pure"}
    assert len(result["template_catalog_sha256"]) == 64
    result["candidate"]["fixture"] = "changed"
    assert validation.check_configuration(settings, selected)["candidate"] == {"fixture": "pure"}
    assert settings == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("resource_profile_id", "missing"),
        ("budget_profile_id", "missing"),
        ("runtime_profile_id", "custom"),
        ("output_contract_id", "judge-task-result"),
    ],
)
def test_invalid_references_do_not_become_configuration_success(configuration, field, value):
    settings, profile = configuration
    settings[field] = value
    assert (
        "configuration_reference_invalid"
        in validation.check_configuration(settings, candidate(profile))["blocking_codes"]
    )


@pytest.mark.parametrize("field", validation._LIMITS)
@pytest.mark.parametrize("value", [1.0, True])
def test_safeguard_numbers_are_exact_integers(configuration, field, value):
    settings, profile = configuration
    settings["safeguards"][field] = value
    assert (
        "safeguard_limits_invalid"
        in validation.check_configuration(settings, candidate(profile))["blocking_codes"]
    )


def test_parallel_helpers_cannot_exceed_total(configuration):
    settings, profile = configuration
    settings["safeguards"].update(max_helpers=0, max_parallel_helpers=1)
    assert (
        "safeguard_limits_invalid"
        in validation.check_configuration(settings, candidate(profile))["blocking_codes"]
    )


@pytest.mark.parametrize(
    "field,budget_field,multiplier",
    [
        ("max_model_calls", "max_model_calls", 1),
        ("max_cost_microunits", "max_cost_microunits", 1),
        ("max_duration_seconds", "max_duration_ms", 1000),
        ("max_helpers", "max_children", 1),
        ("max_parallel_helpers", "max_parallel_children", 1),
    ],
)
def test_requested_ceilings_at_boundary_and_above(configuration, field, budget_field, multiplier):
    settings, profile = configuration
    budget = profile["spec"]["agent_budget_profiles"][0]
    budget.update(
        max_model_calls=100,
        max_cost_microunits=100,
        max_duration_ms=2000,
        max_children=2,
        max_parallel_children=1,
    )
    settings["safeguards"].update(
        max_model_calls=100,
        max_cost_microunits=100,
        max_duration_seconds=2,
        max_helpers=2,
        max_parallel_helpers=1,
        optional_helpers=True,
        max_depth=1,
    )
    selected = candidate(profile)
    assert (
        "requested_budget_exceeds_profile"
        not in validation.check_configuration(settings, selected)["blocking_codes"]
    )
    settings["safeguards"][field] = budget[budget_field] // multiplier + 1
    assert (
        "requested_budget_exceeds_profile"
        in validation.check_configuration(settings, selected)["blocking_codes"]
    )


def test_model_calls_are_not_compared_to_steps_or_tool_calls(configuration):
    settings, profile = configuration
    profile["spec"]["agent_budget_profiles"][0].update(
        max_model_steps=1, max_tool_calls=1, max_model_calls=10000
    )
    settings["safeguards"]["max_model_calls"] = 10000
    result = validation.check_configuration(settings, candidate(profile))
    assert "model_authority_unavailable" in result["blocking_codes"]
    assert "requested_budget_exceeds_profile" not in result["blocking_codes"]


@pytest.mark.parametrize("field", ["extension_installation_ids", "tool_selections"])
def test_installation_selection_cannot_grant_authority(configuration, field):
    settings, _ = configuration
    settings[field] = ["selected"]
    assert (
        "installation_authority_unavailable"
        in validation.check_configuration(settings, None)["blocking_codes"]
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("private_connection_ids", ["selected"]),
        ("public_web", "governed"),
        ("workspace_files", "read_selected"),
        ("code_execution", "isolated"),
        ("code_egress", "allowlisted"),
        ("code_destination_ids", ["selected"]),
        ("external_effects", "propose"),
        ("memory", "project_scoped"),
        ("background_eligible", True),
        ("optional_helpers", True),
    ],
)
def test_each_safeguard_authority_is_independent(configuration, field, value):
    settings, _ = configuration
    settings["safeguards"][field] = value
    assert (
        "capability_authority_unavailable"
        in validation.check_configuration(settings, None)["blocking_codes"]
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("helpers", ["selected"]),
        ("reference_selections", ["selected"]),
        ("scorer_selection", {"selected": True}),
    ],
)
def test_selected_bindings_cannot_supply_authority(configuration, field, value):
    settings, _ = configuration
    settings[field] = value
    assert (
        "capability_authority_unavailable"
        in validation.check_configuration(settings, None)["blocking_codes"]
    )


@pytest.fixture
def original_inputs(tmp_path, monkeypatch):
    arguments = signed_fixture.inputs.__wrapped__(tmp_path, monkeypatch)
    profile = json.loads(arguments["raw_payload"])
    profile["spec"].update(
        configuration_digest=hashlib.sha256(arguments["raw_payload"]).hexdigest(),
        release_manifest_digest=hashlib.sha256(arguments["raw_manifest"]).hexdigest(),
    )
    options = {
        "environment_id": arguments["expected_environment_id"],
        "release_id": json.loads(arguments["raw_manifest"])["release_id"],
        "public_origin": profile["spec"]["public_origin"],
    }
    raw = {key: value for key, value in arguments.items() if not key.startswith("expected_")}
    raw["repository_binding_id"] = arguments["expected_repository_binding_id"]
    raw["cosign_executable"] = str(raw["cosign_executable"])
    return raw, profile, options


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "extra",
        "verified",
        "bytes",
        "text",
        "policy",
        "profile",
        "environment",
        "oversized",
        "aggregate",
    ],
)
def test_startup_rejects_invalid_inputs_before_verifier(original_inputs, monkeypatch, kind):
    raw, profile, options = original_inputs
    monkeypatch.setattr(
        validation,
        "verify_and_assemble_configuration",
        lambda **_: pytest.fail("verification must not start"),
    )
    if kind == "missing":
        del raw["raw_revision"]
    elif kind == "extra":
        raw["qualified"] = True
    elif kind == "verified":
        raw = SimpleNamespace(**raw)
    elif kind == "bytes":
        raw["raw_payload"] = bytearray(raw["raw_payload"])
    elif kind == "text":
        raw["repository_binding_id"] = "bad\x00value"
    elif kind == "policy":
        raw["release_trust_policy"] = {"bad": object()}
    elif kind == "profile":
        profile = None
    elif kind == "environment":
        options["environment_id"] = None
    elif kind == "oversized":
        raw["raw_revision"] = b"x" * (16384 + 1)
    else:
        monkeypatch.setattr(validation, "MAX_INPUT_BYTES", 1)
    with pytest.raises(ValueError, match="^Invalid protected agent validation candidate$"):
        validation.load_validation_candidate(
            raw, profile, **options, cancel_event=threading.Event()
        )


def test_absence_does_not_infer_startup_configuration():
    assert (
        validation.load_validation_candidate(
            None,
            {"untrusted": True},
            environment_id=None,
            release_id=None,
            public_origin=None,
            cancel_event=threading.Event(),
        )
        is None
    )


def test_cancelled_startup_cannot_open_resources_or_accept_absent_candidate(monkeypatch):
    event = threading.Event()
    event.set()
    monkeypatch.setattr(api, "DomainPool", lambda *_: pytest.fail("pool must not open"))
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        api.create_app({}, cancel_event=event)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        validation.load_validation_candidate(
            None, None, environment_id=None, release_id=None, public_origin=None, cancel_event=event
        )


def test_invalid_candidate_precedes_pool_and_credentials(monkeypatch):
    monkeypatch.setattr(api, "DomainPool", lambda *_: pytest.fail("pool must not open"))
    monkeypatch.setattr(
        api, "KubernetesCredentialResolver", lambda *_: pytest.fail("credentials must not resolve")
    )
    with pytest.raises(ValueError, match="Invalid protected agent validation candidate"):
        api.create_app(
            {
                "deployment_id": "release",
                "public_origin": "https://example.invalid",
                "contracts_dir": str(ROOT / "docs/contracts"),
                "database_urls": {"application_db": "unused"},
                "database_binding": {"database_name": "application_db"},
                "session_secret": b"s" * 32,
                "kubernetes_runtime": {},
                "recovery_generation_file": "/unused",
                "agent_validation_candidate": {},
            },
            cancel_event=threading.Event(),
        )


def test_startup_candidate_uses_operation_event_and_rechecks_before_resources(monkeypatch):
    event = threading.Event()

    def candidate(*args, cancel_event, **kwargs):
        assert cancel_event is event
        event.set()

    monkeypatch.setattr(api, "load_validation_candidate", candidate)
    monkeypatch.setattr(api, "DomainPool", lambda *_: pytest.fail("pool must not open"))
    monkeypatch.setattr(api, "approved_profiles", lambda *_: pytest.fail("cancelled startup"))
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        api.create_app(
            {
                "deployment_id": "release",
                "public_origin": "https://example.invalid",
                "contracts_dir": str(ROOT / "docs/contracts"),
                "database_urls": {"application_db": "unused"},
                "database_binding": {"database_name": "application_db"},
                "session_secret": b"s" * 32,
                "kubernetes_runtime": {},
                "recovery_generation_file": "/unused",
            },
            cancel_event=event,
        )


@pytest.mark.parametrize(
    "change",
    [
        None,
        "profile",
        "origin",
        "release",
        "environment",
        "repository",
        "configuration_signature",
        "release_signature",
    ],
)
def test_real_signed_startup_candidate(original_inputs, change):
    raw, profile, options = original_inputs
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not executable:
        pytest.skip("Requires the existing pinned local Cosign executable")
    raw["cosign_executable"] = executable
    before = copy.deepcopy((raw, profile, options))
    if change == "profile":
        profile["metadata"]["name"] += "-foreign"
    elif change == "origin":
        options["public_origin"] = "https://foreign.invalid"
    elif change == "release":
        options["release_id"] += "-foreign"
    elif change == "environment":
        options["environment_id"] += "-foreign"
    elif change == "repository":
        raw["repository_binding_id"] += "-foreign"
    elif change in {"configuration_signature", "release_signature"}:
        key = (
            "configuration_bundle_bytes"
            if change == "configuration_signature"
            else "release_bundle_bytes"
        )
        blob = json.loads(raw[key])
        blob["messageSignature"]["signature"] = "AAAA"
        raw[key] = canonical_json(blob)
    if change is not None:
        with pytest.raises(ValueError, match="^Invalid protected agent validation candidate$"):
            validation.load_validation_candidate(
                raw, profile, **options, cancel_event=threading.Event()
            )
    else:
        result = validation.load_validation_candidate(
            raw, profile, **options, cancel_event=threading.Event()
        )
        assert result.profile_bytes == canonical_json(profile)
        identity = json.loads(result.identity_bytes)
        assert identity["deployment_id"] == profile["metadata"]["name"]
        assert identity["release_id"] == options["release_id"]
        assert identity["deployment_id"] != identity["release_id"]
        assert (
            identity["configuration_revision_sha256"]
            == hashlib.sha256(raw["raw_revision"]).hexdigest()
        )
        assert (
            identity["release_manifest_sha256"] == hashlib.sha256(raw["raw_manifest"]).hexdigest()
        )
        assert (raw, profile, options) == before
        profile["metadata"]["name"] = "changed"
        assert json.loads(result.profile_bytes)["metadata"]["name"] != "changed"


@pytest.fixture
def admission(configuration):
    settings, profile = configuration
    state = SimpleNamespace(
        rows={}, queries=[], writes=0, fresh=0, deny=False, expire_at=None, fail_receipt=False
    )
    digest = hashlib.sha256(canonical_json(settings)).hexdigest()
    state.row = [
        "agent",
        "tenant",
        "project",
        1,
        None,
        "draft",
        ["configuration_not_checked"],
        settings,
        digest,
        datetime.now(UTC),
    ]

    class Store:
        def execute(self, sql, values):
            state.queries.append(sql)
            found = None
            if sql.startswith("SELECT request_digest,status,response,location,expires_at"):
                found = copy.deepcopy(state.rows.get(values))
            elif sql.startswith("SELECT revision FROM aep.agent_definition_heads"):
                assert sql.endswith("FOR UPDATE")
                found = None if state.row is None else (state.row[3],)
            elif sql.startswith("SELECT h.agent_definition_id"):
                found = copy.deepcopy(state.row)
            elif sql.startswith("UPDATE aep.agent_definition_heads"):
                state.row[5:7] = [values[0], copy.deepcopy(values[1].obj)]
                state.writes += 1
            elif sql.startswith("INSERT INTO aep.idempotency_requests"):
                if state.fail_receipt:
                    raise RuntimeError("fixture receipt failure")
                state.rows[values[:5]] = copy.deepcopy(
                    (values[5], values[6], values[7].obj, values[8], values[9])
                )
                found = (state.rows[values[:5]][2],)
            else:
                assert sql.startswith("SELECT pg_advisory_xact_lock")
            return SimpleNamespace(fetchone=lambda: found)

    class Owner:
        identity = {}
        registry = ContractRegistry()
        admitted = Domain.admitted
        mutation = Domain.mutation
        contract_identity = Domain.contract_identity

        @contextmanager
        def session_context(self, request, project, tenant, *, content):
            assert (tenant, project, content) == ("tenant", "project", True)
            if state.deny:
                raise HTTPException(403)
            before = copy.deepcopy((state.row, state.rows, state.writes))
            try:
                yield SimpleNamespace(
                    db=Store(),
                    view=session(),
                    authority=SimpleNamespace(
                        current_session=SimpleNamespace(session_id="session-hash")
                    ),
                )
            except BaseException:
                state.row, state.rows, state.writes = before
                raise

        def current_project_authority(self, db, tenant, session_id, project, *, content):
            state.fresh += 1
            assert (tenant, session_id, project, content) == (
                "tenant",
                "session-hash",
                "project",
                True,
            )
            if state.expire_at == state.fresh:
                raise CurrentAuthorityError("expired")
            return SimpleNamespace(project_permissions={"project.agents.manage"})

    routes = {}

    class App:
        @staticmethod
        def route(path, *, operation_id):
            def register(function):
                routes[operation_id] = function
                return function

            return register

        get = post = route

    async def body(request, definition):
        value = copy.deepcopy(request.state.payload)
        try:
            return Owner.registry.validate(definition, value)
        except ValueError:
            raise HTTPException(422) from None

    selected = candidate(profile)

    def send(value=None, *, key="same-validation-key", selected_candidate=selected):
        service.install_routes(
            App(),
            Owner(),
            catalog=SpecialistContracts(),
            body=body,
            query=lambda _: None,
            output=None,
            admitted_response=lambda result: result,
            origin="https://example.invalid",
            cancel_event=Event(),
            validation_candidate=selected_candidate,
        )
        value = value if value is not None else {"expected_revision": 1, "candidate_digest": digest}
        return asyncio.run(
            routes["validate_project_agent"](
                request((key,), payload=value), "tenant", "project", "agent"
            )
        )

    return state, send


def test_receipt_projection_replays_before_new_head_and_candidate(admission):
    state, send = admission
    before = copy.deepcopy(state.row)
    result = send()
    assert result[0] == 200 and result[1]["state"] == "draft"
    assert "check" not in result[1] and "record" not in result[1]
    assert set(next(iter(state.rows.values()))[2]) == {"record", "check"}
    assert state.row[:5] == before[:5] and state.row[7:] == before[7:]
    state.row = None
    state.queries.clear()
    assert send(selected_candidate=None) == result
    assert state.writes == 1 and not any("agent_definition_heads" in sql for sql in state.queries)


def test_changed_request_key_conflicts_without_rechecking(admission):
    state, send = admission
    send()
    state.queries.clear()
    with pytest.raises(HTTPException) as error:
        send({"expected_revision": 2, "candidate_digest": state.row[8]})
    assert error.value.status_code == 409 and state.writes == 1
    assert not any("agent_definition_heads" in sql for sql in state.queries)


@pytest.mark.parametrize(
    "field,value", [(3, 2), (5, "active"), (5, "disabled"), (5, "blocked"), (4, 1), (8, "f" * 64)]
)
def test_new_check_requires_exact_eligible_head(admission, field, value):
    state, send = admission
    state.row[field] = value
    with pytest.raises(HTTPException) as error:
        send()
    assert error.value.status_code == 409 and state.rows == {} and state.writes == 0


@pytest.mark.parametrize("replay", [False, True])
def test_current_authority_precedes_receipt_and_scalar_checks(admission, replay):
    state, send = admission
    if replay:
        send()
    state.deny = True
    state.queries.clear()
    with pytest.raises(HTTPException) as error:
        send({"expected_revision": 1.0, "candidate_digest": state.row[8]})
    assert error.value.status_code == 403 and state.queries == []


@pytest.mark.parametrize("revision", [1.0, True, 2**53])
def test_exact_revision_is_checked_before_lookup(admission, revision):
    state, send = admission
    with pytest.raises(HTTPException) as error:
        send({"expected_revision": revision, "candidate_digest": state.row[8]})
    assert error.value.status_code == 422 and state.queries == []


@pytest.mark.parametrize("checkpoint", [1, 2, 3, 4])
def test_expiry_at_each_wait_or_final_commit_boundary_rolls_back(admission, checkpoint):
    state, send = admission
    original = copy.deepcopy(state.row)
    state.expire_at = checkpoint
    with pytest.raises(HTTPException) as error:
        send()
    assert error.value.status_code == 401
    assert state.row == original and state.rows == {} and state.writes == 0


def test_receipt_failure_rolls_back_head(admission):
    state, send = admission
    original = copy.deepcopy(state.row)
    state.fail_receipt = True
    with pytest.raises(RuntimeError, match="fixture receipt failure"):
        send()
    assert state.row == original and state.rows == {} and state.writes == 0
