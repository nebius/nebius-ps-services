"""Synthetic retained bytes and transaction doubles; never current/original proof."""

import asyncio
import base64
import copy
import dataclasses
import pickle
import threading
from contextlib import contextmanager, suppress
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from tests.fixtures.source_capability_originals import documents
from tests.unit.test_configuration_database import session as session
from tests.unit.test_configuration_source_capabilities import seal

from ai_support.configuration_artifacts import _schemas
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_database as database
from ai_support.deployment_control.configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    PUBLICATION_PROFILE,
    CanonicalRecord,
    PublicationLoaderInputs,
    digest,
)
from ai_support.domain import Domain
from ai_support.knowledge import current_source_capability as reader


def retained(**selectors):
    profile, registry, manifest, scope = documents()
    for key, value in selectors.items():
        assert key in {"source_profile_id", "corpus_id"}
        scope[key] = value
        if key == "source_profile_id":
            registry["sources"][0][key] = value
        else:
            registry["sources"][0]["allowed_corpora"] = [value]
    registry["sources"][0]["capability_manifest_digest"] = digest(canonical_json(scope))
    seal(profile, registry, manifest)
    profile["metadata"]["name"] = "deployment"
    repository = profile["spec"]["configuration_repositories"][0]
    environment = scope["environment_id"]
    raw_manifest = canonical_json(manifest)
    profile["spec"].pop("configuration_digest", None)
    profile["spec"].pop("release_manifest_digest", None)
    payload = canonical_json(profile)
    desired = {
        "repository_binding_id": repository["binding_id"],
        "environment_id": environment,
        "commit_sha": "a" * 40,
        "configuration_digest": digest(payload),
        "generation": 1,
        "review_evidence_id": "review",
    }
    reconstructed = copy.deepcopy(profile)
    reconstructed["spec"].update(
        configuration_digest=digest(payload), release_manifest_digest=digest(raw_manifest)
    )
    schema, _, raw_schema = _schemas()
    record = {
        "schema_version": 1,
        "deployment_id": "deployment",
        "environment_id": environment,
        "recovery_generation": "recovery",
        "qualified_for_runtime": False,
        "desired_revision": desired,
        "profile_sha256": digest(canonical_json(reconstructed)),
        "release_manifest_digest": digest(raw_manifest),
        "schema_sha256": digest(raw_schema),
    }
    transport = {
        "bytes": {key: "eA==" for key in LOADER_BYTES},
        "public": {key: "synthetic" for key in LOADER_PUBLIC},
        "artifacts": {},
    }
    for key, raw in {
        "raw_payload": payload,
        "raw_revision": canonical_json(desired),
        "raw_manifest": raw_manifest,
        "raw_registry": canonical_json(registry),
    }.items():
        transport["bytes"][key] = base64.b64encode(raw).decode("ascii")
    transport["public"].update(
        expected_deployment_id="deployment",
        expected_environment_id=environment,
        expected_repository_binding_id=repository["binding_id"],
    )
    activation = {
        "schema_version": 1,
        "operation_id": "activation",
        "publication_id": "publication",
        "configuration_digest": digest(payload),
        "generation": 1,
        "completion_sha256": "c" * 64,
        "activation": {
            "release_manifest_digest": digest(raw_manifest),
            "configuration_digest": digest(payload),
            "expected_active_digest": None,
            "deployment_lock_id": "lock",
            "recovery_generation": "recovery",
            "desired_revision": desired,
            "verification_id": "verification",
        },
        "activated_at": "2026-12-01T00:00:00.000000Z",
        "coverage_profile": PUBLICATION_PROFILE,
        "qualified_for_runtime": False,
    }
    return SimpleNamespace(
        profile=profile,
        registry=registry,
        manifest=manifest,
        scope=scope,
        record=record,
        transport=transport,
        activation=activation,
        schema=schema,
    )


def declaration(case):
    return reader._declarations(
        case.profile,
        case.manifest,
        canonical_json(case.registry),
        schema=case.schema,
        scope=tuple(
            case.scope[k] for k in ("tenant_id", "application_project_id", "environment_id")
        ),
        source_profile_id=case.scope["source_profile_id"],
        corpus_id=case.scope["corpus_id"],
    )


def test_complete_declaration_joins_are_immutable_and_redacted():
    case = retained()
    before = copy.deepcopy(vars(case))
    metadata = declaration(case)
    assert metadata["scope_sha256"] == digest(canonical_json(case.scope))
    assert metadata["native_declaration_sha256"] == digest(
        canonical_json(case.registry["native_protocols"][0])
    )
    result = reader._CurrentSourceCapability(canonical_json(metadata))
    assert not result.qualified_for_runtime and result.document == metadata
    assert repr(result) == "<CurrentSourceCapability redacted>"
    detached = result.document
    detached["connection_id"] = "changed"
    assert result.document == metadata and vars(case) == before
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    for operation in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            operation(result)


@pytest.mark.parametrize(
    "field", ["tenant_id", "application_project_id", "source_profile_id", "corpus_id"]
)
def test_foreign_or_wrong_selector_cannot_select(field):
    case = retained()
    case.scope = copy.deepcopy(case.scope)
    case.scope[field] = "foreign"
    with pytest.raises(HTTPException) as error:
        declaration(case)
    assert getattr(error.value, "status_code", None) == 404


@pytest.mark.parametrize(
    "field",
    [
        "connection_id",
        "authentication_profile_id",
        "binding_id",
        "profile_id",
        "identity_binding",
        "protocol_revision",
        "auth_profile",
    ],
)
def test_same_length_integration_substitutions_refuse(field):
    case = retained()
    row = case.profile["spec"]["integration_profiles"][-1]
    if field == "identity_binding":
        row[field]["identity_id"] = "x" * len(row[field]["identity_id"])
    elif field == "auth_profile":
        row[field] = "service_api_key"
    else:
        row[field] = "x" * len(row[field])
    with pytest.raises(ValueError):
        declaration(case)


@pytest.mark.parametrize(
    "fault",
    [
        "auth_target",
        "auth_destination",
        "provider",
        "duplicate_provider",
        "missing_provider",
        "service_kind",
        "auth_mode",
        "transport",
        "revision",
        "unselected_scope",
        "unselected_native",
        "registry_bytes",
        "registry_inner",
        "source_digest",
    ],
)
def test_all_member_validation_and_exact_native_correspondence(fault):
    case = retained()
    auth = case.registry["authentication_profiles"][-1]
    native = case.registry["native_protocols"][0]
    if fault == "auth_target":
        auth["target"]["definition_id"] = "substituted"
    elif fault == "auth_destination":
        auth["allowed_destination_binding_ids"] = ["substituted"]
    elif fault == "provider":
        native["target"]["definition_id"] = "substituted"
    elif fault == "duplicate_provider":
        case.registry["native_protocols"].append(copy.deepcopy(native))
    elif fault == "missing_provider":
        case.registry["native_protocols"] = []
    elif fault == "service_kind":
        native["service_kinds"] = ["site"]
    elif fault == "auth_mode":
        native["auth_profiles"] = ["none"]
    elif fault == "transport":
        native["transport"] = "smtp"
    elif fault == "revision":
        native["protocol_revision"] = "substituted"
    elif fault == "unselected_scope":
        other = copy.deepcopy(case.scope)
        other.update(source_profile_id="unused", app_id=True)
        case.registry["source_capability_profiles"].append(other)
    elif fault == "unselected_native":
        other = copy.deepcopy(native)
        other["target"]["definition_id"] = "unused"
        other["unknown"] = True
        case.registry["native_protocols"].append(other)
    elif fault == "source_digest":
        case.registry["sources"][0]["capability_manifest_digest"] = "a" * 64
    elif fault == "registry_bytes":
        case.registry["signature_ref"] = "same-length-replacement"
    elif fault == "registry_inner":
        case.registry["digest"] = "a" * 64
    if fault not in {"registry_bytes", "registry_inner"}:
        seal(case.profile, case.registry, case.manifest)
    with pytest.raises(ValueError):
        declaration(case)


def test_retained_payload_uses_exact_manifest_and_original_reconstruction():
    case = retained()
    args = dict(
        deployment="deployment",
        environment=case.scope["environment_id"],
        generation=1,
        recovery="recovery",
        schema=case.schema,
    )
    imported = CanonicalRecord(canonical_json(case.record))
    loader = PublicationLoaderInputs(canonical_json(case.transport))
    result = reader._retained(imported, loader, **args)
    assert result[:3] == (case.profile, case.manifest, canonical_json(case.registry))
    for key in ("raw_payload", "raw_manifest", "raw_revision"):
        bad = copy.deepcopy(case.transport)
        raw = base64.b64decode(bad["bytes"][key])
        bad["bytes"][key] = base64.b64encode(raw.replace(b"a", b"b", 1)).decode("ascii")
        with pytest.raises(ValueError):
            reader._retained(imported, PublicationLoaderInputs(canonical_json(bad)), **args)


@pytest.fixture
def mechanics(session, monkeypatch, request):
    """Run the fixed reader through real owner _invoke, with explicit SQL/authority doubles."""
    owner, lineage, borrow, connection = session
    case = retained(**getattr(request, "param", {}))
    payload = strict_json(lineage.payload_raw)
    payload["origin"]["identity"].update(
        environment_id=case.scope["environment_id"], recovery_generation="recovery"
    )
    lineage.payload_raw = canonical_json(payload)
    monkeypatch.setattr(reader, "validate_payload", lambda value: value)
    domain = object.__new__(Domain)
    domain.registry = SimpleNamespace(schema=case.schema)
    domain.pool = SimpleNamespace(binding=payload["binding"])
    state = SimpleNamespace(
        permission=True,
        principal="person",
        calls=[],
        after_sql=None,
        before_capture=None,
        head={
            "revision": 4,
            "desired_generation": 2,
            "active_generation": 1,
            "fence": 2,
            "lease_uid": "lease",
            "holder_identity": "holder",
            "recovery_generation": "recovery",
            "policy_sha256": "c" * 64,
        },
        recovery="recovery",
    )

    def authority():
        return SimpleNamespace(
            project_permissions={"project.knowledge.manage"}
            if state.permission
            else {"project.native_profiles.manage"},
            current_session=SimpleNamespace(principal_id=state.principal),
        )

    @contextmanager
    def session_context(self, request, project, tenant, **kwargs):
        assert self is domain and kwargs == {"content": False, "activity": False, "_bounded": True}
        state.calls.append("capture")
        if state.before_capture:
            state.before_capture()
        yield SimpleNamespace(authority=authority())

    def current(self, actual, tenant, session_hash, project, **kwargs):
        assert self is domain and actual is connection and kwargs == {"content": False}
        state.calls.append("permission")
        return authority()

    def execute(query, parameters=()):
        state.calls.append((query, parameters))
        if query == "SHOW transaction_isolation":
            row = ("read committed",)
        elif "current_setting(" in query:
            row = (None, None, None)
        elif "set_config(" in query:
            row = (parameters[1],)
        elif "FROM aep.configuration_publication_heads" in query:
            row = tuple(state.head.values()) if state.head is not None else None
        elif "FROM aep.local_platforms" in query:
            row = (state.recovery,)
        elif "FROM aep.configuration_publication_imports" in query:
            assert parameters[-1] == 1, "Pending generation must never be selected"
            raw, original = canonical_json(case.record), canonical_json(case.transport)
            row = (raw, digest(raw), original, digest(original))
        elif "FROM aep.configuration_publication_activations" in query:
            assert parameters[-1] == 1
            raw = canonical_json(case.activation)
            row = (raw, digest(raw), "publication")
        else:
            raise AssertionError("Unexpected SQL/effect")
        if state.after_sql:
            state.after_sql(query)
        return SimpleNamespace(fetchone=lambda: row)

    monkeypatch.setattr(connection, "execute", execute, raising=False)
    monkeypatch.setattr(Domain, "session_context", session_context)
    monkeypatch.setattr(Domain, "current_project_authority", current)
    request = Request({"type": "http", "headers": []})
    arguments = dict(
        domain=domain,
        request=request,
        **{
            key: case.scope[key]
            for key in ("tenant_id", "application_project_id", "source_profile_id", "corpus_id")
        },
    )
    return SimpleNamespace(
        owner=owner,
        connection=connection,
        lineage=lineage,
        case=case,
        state=state,
        arguments=arguments,
    )


def invoke(m, *, refusal=False, error=ValueError):
    async def run():
        try:
            if refusal:
                with pytest.raises(error):
                    await m.owner.observe_current_source_capability(**m.arguments)
            else:
                return await m.owner.observe_current_source_capability(**m.arguments)
        finally:
            assert await m.owner.close()
            assert not m.owner._workers and m.connection.closed

    return asyncio.run(run())


def test_active_generation_wins_over_newer_pending_and_result_never_grants(mechanics):
    m = mechanics
    result = invoke(m)
    assert result.document["active_generation"] == 1 and result.document["head_revision"] == 4
    assert result.document["scope_sha256"] == digest(canonical_json(m.case.scope))
    assert result.document["qualified_for_runtime"] is result.qualified_for_runtime is False
    assert m.connection.events.index("lock_schema") < m.connection.events.index("lock_platform")
    queries = [row[0] for row in m.state.calls if isinstance(row, tuple)]
    assert not any(q.startswith(("INSERT", "UPDATE", "DELETE")) for q in queries)
    assert all(
        "credential_connections" not in q and "integration_identities" not in q for q in queries
    )


@pytest.mark.parametrize(
    "mechanics",
    [
        {"source_profile_id": "source with spaces/é", "corpus_id": "corpus with spaces/é"},
        {"source_profile_id": "s" * 512, "corpus_id": "c" * 512},
    ],
    indirect=True,
)
def test_schema_text512_selectors_are_not_narrowed_to_lifecycle_ids(mechanics):
    result = invoke(mechanics)
    for key in ("source_profile_id", "corpus_id"):
        assert result.document[key] == mechanics.arguments[key]


@pytest.mark.parametrize(
    "fault",
    [
        "no_active",
        "import_recovery",
        "head_recovery",
        "original_recovery",
        "schema",
        "publication_generation",
        "publication_digest",
        "publication_recovery",
        "publication_revision",
        "publication_extra",
    ],
)
def test_retained_publication_import_and_recovery_refusals(mechanics, fault):
    m = mechanics
    if fault == "no_active":
        m.state.head["active_generation"] = None
    elif fault == "import_recovery":
        m.case.record["recovery_generation"] = "foreign"
    elif fault == "head_recovery":
        m.state.head["recovery_generation"] = "foreign"
    elif fault == "original_recovery":
        m.state.recovery = "foreign"
    elif fault == "schema":
        m.case.record["schema_sha256"] = "a" * 64
    elif fault == "publication_generation":
        m.case.activation["generation"] = 2
    elif fault == "publication_digest":
        m.case.activation["configuration_digest"] = "a" * 64
    elif fault == "publication_recovery":
        m.case.activation["activation"]["recovery_generation"] = "foreign"
    elif fault == "publication_revision":
        m.case.activation = copy.deepcopy(m.case.activation)
        m.case.activation["activation"]["desired_revision"]["commit_sha"] = "b" * 40
    elif fault == "publication_extra":
        m.case.activation["authority"] = True
    invoke(m, refusal=True)


@pytest.mark.parametrize("phase", ["head", "import", "activation", "final_capture"])
@pytest.mark.parametrize("fault", ["revoked", "principal", "expired"])
def test_authority_is_rechecked_after_every_wait(mechanics, phase, fault):
    m = mechanics

    def change():
        if fault == "revoked":
            m.state.permission = False
        elif fault == "principal":
            m.state.principal = "different-person"
        else:
            m.owner._end = 0

    if phase == "final_capture":

        def capture_change():
            if m.state.calls.count("capture") == 2:
                change()

        m.state.before_capture = capture_change
    else:
        marker = {
            "head": "configuration_publication_heads",
            "import": "configuration_publication_imports",
            "activation": "configuration_publication_activations",
        }[phase]
        m.state.after_sql = lambda query: change() if marker in query else None
    invoke(
        m,
        refusal=True,
        error=HTTPException
        if fault in {"revoked", "principal"} and phase != "final_capture"
        else (HTTPException if fault == "revoked" else ValueError),
    )


def test_native_permission_cannot_substitute_for_explicit_knowledge_permission(mechanics):
    mechanics.state.permission = False
    invoke(mechanics, refusal=True, error=HTTPException)
    assert not any(isinstance(row, tuple) for row in mechanics.state.calls)


@pytest.mark.parametrize("fault", ["head", "import", "loader", "activation", "recovery"])
def test_late_retained_substitution_is_refused_by_fresh_statement(mechanics, fault):
    m = mechanics
    seen = 0

    def change(query):
        nonlocal seen
        if "configuration_publication_activations" not in query:
            return
        seen += 1
        if seen != 1:
            return
        if fault == "head":
            m.state.head["revision"] += 1
        elif fault == "import":
            m.case.record["unused_pin"] = "replacement"
        elif fault == "loader":
            m.case.transport["public"]["configuration_signer_identity"] = "replacement"
        elif fault == "activation":
            m.case.activation["operation_id"] = "replacement"
        else:
            m.state.recovery = "replacement"

    m.state.after_sql = change
    invoke(m, refusal=True)


def test_detached_observation_cannot_be_supplied_as_owner_input(mechanics):
    m = mechanics

    async def run():
        try:
            with pytest.raises(TypeError):
                await m.owner.observe_current_source_capability(
                    **m.arguments, observation=reader._CurrentSourceCapability(b"{}")
                )
        finally:
            assert await m.owner.close()

    asyncio.run(run())
    assert m.state.calls == []


@pytest.mark.parametrize("mode", ["task", "event"])
def test_cancel_joins_blocked_sql_before_owner_cleanup(mechanics, mode):
    m = mechanics
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()

    def block(query):
        if "configuration_publication_heads" in query and "FOR UPDATE" in query:
            entered.set()
            try:
                assert release.wait(5)
            finally:
                finished.set()

    m.state.after_sql = block

    async def run():
        task = asyncio.create_task(m.owner.observe_current_source_capability(**m.arguments))
        try:
            async with asyncio.timeout(5):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                task.cancel() if mode == "task" else m.owner._cancel.set()
                while not m.owner._stop.is_set():
                    await asyncio.sleep(0.001)
                assert not task.done() and not finished.is_set() and not m.connection.closed
                release.set()
                with pytest.raises((asyncio.CancelledError, database.ConfigurationDatabaseError)):
                    await task
                assert finished.is_set()
        finally:
            release.set()
            if not task.done():
                with suppress(BaseException):
                    await task
            assert await m.owner.close()
            assert not m.owner._workers and m.connection.closed

    asyncio.run(run())
