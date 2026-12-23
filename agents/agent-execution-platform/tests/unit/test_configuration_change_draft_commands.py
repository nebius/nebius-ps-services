"""Private command boundaries over constructed inputs, never original-custody proof."""

import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from tests.unit.test_configuration_change_intent import declared_documents, inputs_for

from ai_support import domain as domain_module
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.configuration_database import _ConfigurationDatabase
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.domain import Domain
from ai_support.native_profiles import change_drafts as owner


@pytest.fixture
def inputs():
    return inputs_for(*declared_documents())


def scope_for(inputs):
    tenant, project, environment = inputs["scope"]
    return {
        "tenant_id": tenant,
        "application_project_id": project,
        "deployment_id": "draft-deployment",
        "environment_id": environment,
    }


def test_create_and_update_keep_the_complete_canonical_intent(inputs):
    raw = inputs["raw_intent"]
    command = strict_json(raw)
    parsed, prior, intent, _, selected = owner._command(
        raw, revise=False, scope=inputs["scope"], schema=inputs["schema"]
    )
    assert parsed == command and prior is None and intent == raw and selected == ()
    update = {"expected_revision": 7, "candidate": command}
    parsed, prior, intent, _, selected = owner._command(
        canonical_json(update), revise=True, scope=inputs["scope"], schema=inputs["schema"]
    )
    assert parsed == update and prior == 7 and intent == raw and selected == ()


@pytest.mark.parametrize("prior", [True, False, None, 0, -1, 1.0, "1", 2**53])
def test_update_rejects_noncanonical_expected_revisions(inputs, prior):
    # Keep 1.0 and oversized integers unchanged until the product receives them.
    raw = json.dumps(
        {"expected_revision": prior, "candidate": strict_json(inputs["raw_intent"])},
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
    ).encode()
    with pytest.raises(ValueError):
        owner._command(raw, revise=True, scope=inputs["scope"], schema=inputs["schema"])


@pytest.mark.parametrize("fault", ["wrong-shape", "extra", "whitespace", "duplicate", "oversize"])
@pytest.mark.parametrize("revise", [False, True])
def test_closed_command_envelope_refuses_before_storage(inputs, fault, revise):
    candidate = strict_json(inputs["raw_intent"])
    command = {"expected_revision": 1, "candidate": candidate} if revise else candidate
    if fault == "wrong-shape":
        command = candidate if revise else {"expected_revision": 1, "candidate": candidate}
    elif fault == "extra":
        command["extra"] = True
    raw = canonical_json(command)
    if fault == "whitespace":
        raw += b"\n"
    elif fault == "duplicate":
        raw = b'{"application_project_id":"foreign",' + raw[1:]
    elif fault == "oversize":
        raw = b" " * (2 * 1024**2 + 1)
    with pytest.raises(ValueError):
        owner._command(raw, revise=revise, scope=inputs["scope"], schema=inputs["schema"])


@pytest.mark.parametrize(
    "key", [None, b"a" * 16, "a" * 15, "a" * 129, "a" * 15 + "é", "a" * 16 + "\n", "a" * 15 + "/"]
)
def test_private_retry_key_is_bounded_ascii(key):
    with pytest.raises(ValueError):
        owner._retry_key(key)


def test_private_request_target_is_unambiguous_and_scope_bound(inputs):
    scope = scope_for(inputs)
    command = strict_json(inputs["raw_intent"])
    target, body, request_digest = owner._request(scope, owner.CREATE, None, 9, command)
    expected_target = (
        "private.configuration_change:"
        + canonical_json({"version": 1, "scope": scope, "change_id": None}).decode()
    )
    assert target == expected_target
    assert body == {
        "version": 1,
        "scope": scope,
        "expected_desired_generation": 9,
        "command": command,
    }
    assert request_digest == digest(
        canonical_json({"operation": owner.CREATE, "target": target, "body": body})
    )
    variants = []
    for key in scope:
        changed = {**scope, key: scope[key] + ':"/foreign'}
        variants.append(owner._request(changed, owner.CREATE, None, 9, command))
    variants.append(owner._request(scope, owner.CREATE, None, 10, command))
    variants.append(
        owner._request(
            scope, owner.REVISE, "id:/one", 9, {"expected_revision": 1, "candidate": command}
        )
    )
    assert all(value[2] != request_digest for value in variants)
    assert len({value[2] for value in variants}) == len(variants)
    assert not owner._location(scope, "id:/one", 3).startswith("/")
    assert owner._location(scope, "id:/one", 3).endswith(":id%3A%2Fone:3")


def replay_case(inputs, monkeypatch, *, revise=False):
    scope = scope_for(inputs)
    operation = owner.REVISE if revise else owner.CREATE
    change_id, revision, prior = "draft-one", (2 if revise else 1), (1 if revise else None)
    intent = inputs["raw_intent"]
    command = strict_json(intent)
    if revise:
        command = {"expected_revision": prior, "candidate": command}
    _, _, request_digest = owner._request(
        scope, operation, change_id if revise else None, 3, command
    )
    metadata = {
        "version": 1,
        "scope": scope,
        "change_id": change_id,
        "revision": revision,
        "prior_revision": prior,
        "operation": operation,
        "principal_id": "actual-principal",
        "request_sha256": request_digest,
        "retry_key_sha256": digest(b"draft-original-key"),
        "desired_generation": 3,
        "candidate_digest": digest(intent),
        "configuration_digest": digest(inputs["raw_payload"]),
    }
    receipt = {
        key: metadata[key]
        for key in ("version", "change_id", "revision", "candidate_digest", "configuration_digest")
    }
    previous = [
        200,
        receipt,
        owner._location(scope, change_id, revision),
        datetime.now(UTC) + timedelta(hours=1),
    ]
    hydrated = []
    result = SimpleNamespace(intent_bytes=intent)

    def read_metadata(*args, **kwargs):
        return SimpleNamespace(
            document=copy.deepcopy(metadata), metadata_sha256=digest(canonical_json(metadata))
        )

    def hydrate(*args, **kwargs):
        hydrated.append(kwargs)
        return result

    monkeypatch.setattr(owner, "_read_metadata", read_metadata)
    monkeypatch.setattr(owner, "_hydrate_revision", hydrate)
    arguments = dict(
        scope=scope,
        operation=operation,
        principal="actual-principal",
        change_id=change_id if revise else None,
        prior=prior,
        generation=3,
        request_sha256=request_digest,
        retry_key_sha256=metadata["retry_key_sha256"],
        intent=intent,
        schema=inputs["schema"],
    )
    return (
        metadata,
        previous,
        hydrated,
        result,
        lambda: owner._replay(object(), previous, **arguments),
    )


@pytest.mark.parametrize("revise", [False, True])
def test_exact_replay_hydrates_only_the_bound_immutable_revision(inputs, monkeypatch, revise):
    metadata, previous, hydrated, result, replay = replay_case(inputs, monkeypatch, revise=revise)
    assert replay() is result and len(hydrated) == 1
    assert hydrated[0]["change_id"] == metadata["change_id"]
    assert hydrated[0]["revision"] == metadata["revision"]
    assert hydrated[0]["expected_metadata_sha256"] == digest(canonical_json(metadata))


@pytest.mark.parametrize(
    "field,value",
    [
        ("principal_id", "foreign"),
        ("operation", owner.REVISE),
        ("request_sha256", "f" * 64),
        ("retry_key_sha256", "f" * 64),
        ("desired_generation", 4),
        ("desired_generation", True),
        ("prior_revision", 0),
        ("candidate_digest", "f" * 64),
        ("scope", {"tenant_id": "foreign"}),
    ],
)
def test_replay_provenance_mismatch_refuses_before_full_byte_hydration(
    inputs, monkeypatch, field, value
):
    metadata, _, hydrated, _, replay = replay_case(inputs, monkeypatch)
    metadata[field] = value
    with pytest.raises(ValueError):
        replay()
    assert not hydrated


@pytest.mark.parametrize(
    "fault",
    ["status", "bool-status", "location", "extra", "digest", "bool-version", "bool-revision"],
)
def test_safe_receipt_substitution_refuses_before_hydration(inputs, monkeypatch, fault):
    _, previous, hydrated, _, replay = replay_case(inputs, monkeypatch)
    if fault == "status":
        previous[0] = 201
    elif fault == "bool-status":
        previous[0] = True
    elif fault == "location":
        previous[2] += ":foreign"
    elif fault == "extra":
        previous[1]["candidate"] = strict_json(inputs["raw_intent"])
    elif fault == "digest":
        previous[1]["configuration_digest"] = "f" * 64
    elif fault == "bool-version":
        previous[1]["version"] = True
    else:
        previous[1]["revision"] = True
    with pytest.raises(ValueError):
        replay()
    assert not hydrated


def test_identical_create_body_under_another_key_cannot_redirect_receipt(inputs, monkeypatch):
    metadata, previous, hydrated, _, replay = replay_case(inputs, monkeypatch)
    # The other legitimate create has the same body and request digest. Its key
    # and server-generated resource identity are the necessary distinguishing binds.
    metadata.update(
        change_id="second-legitimate-draft", retry_key_sha256=digest(b"draft-second-key")
    )
    previous[1]["change_id"] = metadata["change_id"]
    previous[2] = owner._location(metadata["scope"], metadata["change_id"], 1)
    with pytest.raises(ValueError):
        replay()
    assert not hydrated


def test_audit_and_outbox_carry_only_closed_safe_metadata(inputs):
    scope = scope_for(inputs)
    statements = []
    connection = SimpleNamespace(execute=lambda query, values: statements.append((query, values)))
    domain = SimpleNamespace(registry=ContractRegistry())
    timestamp = "2026-12-10T03:00:00.000000Z"
    owner._audit(
        domain, connection, scope, "actual-principal", "draft-one", 1, owner.CREATE, timestamp
    )
    assert len(statements) == 2
    assert "aep.access_audit" in statements[0][0]
    assert "aep.access_outbox" in statements[1][0]
    event, metadata = statements[0][1][-2].obj, statements[0][1][-1].obj
    outbox = statements[1][1][-1].obj
    assert set(event) == {
        "event_id",
        "tenant_id",
        "actor_id",
        "operation",
        "outcome",
        "resource_id",
        "revision",
        "occurred_at",
        "changed_permissions",
    }
    assert metadata == {"application_project_id": scope["application_project_id"]}
    assert outbox == {**event, **metadata}
    assert event["actor_id"] == "actual-principal" and event["resource_id"] == "draft-one"
    assert event["revision"] == 1 and event["operation"] == owner.CREATE
    assert event["outcome"] == "succeeded" and event["changed_permissions"] == []


@pytest.mark.parametrize("kind", ["replay", "conflict", "expired"])
@pytest.mark.parametrize("authorized", [False, True])
def test_simulated_receipt_clock_preserves_current_authority_precedence(
    monkeypatch, kind, authorized
):
    """Controlled temporal evidence, not an elapsed 24-hour original trial."""
    now = datetime(2026, 12, 10, tzinfo=UTC)
    events = []
    body, operation, target = {"candidate": "private-placeholder"}, owner.CREATE, "private-target"
    request_digest = digest(
        canonical_json({"operation": operation, "target": target, "body": body})
    )
    expiry = now + timedelta(hours=24)
    row = (
        "f" * 64 if kind == "conflict" else request_digest,
        200,
        {"change_id": "one"},
        "urn:private:one",
        expiry,
    )

    class Clock:
        @staticmethod
        def now(zone):
            assert zone is UTC
            return expiry if kind == "expired" else now

    monkeypatch.setattr(domain_module, "datetime", Clock)

    def execute(statement, parameters):
        if "pg_advisory" in statement:
            events.append("lock")
            return None
        assert statement.startswith("SELECT")
        events.append("receipt-read")
        return SimpleNamespace(fetchone=lambda: row)

    def authorize():
        assert events == ["lock"]
        events.append("authorize")
        if not authorized:
            raise HTTPException(403)

    def invoke():
        return Domain.lookup_admission(
            SimpleNamespace(execute=execute),
            {"tenant_id": "tenant", "principal_id": "actor"},
            "draft-original-key",
            operation,
            target,
            body,
            validate_after_lock=authorize,
        )

    status = 403 if not authorized else {"replay": 200, "conflict": 409, "expired": 410}[kind]
    if status == 200:
        assert invoke()[1] == row[1:]
    else:
        with pytest.raises(HTTPException) as error:
            invoke()
        assert error.value.status_code == status
        if status == 410:
            assert error.value.headers == {"Location": "urn:private:one"}
    assert events == (
        ["lock", "authorize", "receipt-read"] if authorized else ["lock", "authorize"]
    )


def test_fixed_original_methods_preserve_create_and_revise_identity(monkeypatch):
    calls = []

    async def invoke(operation):
        return await operation()

    async def save(actual_owner, **kwargs):
        calls.append((actual_owner, kwargs))
        return "observed"

    monkeypatch.setattr(owner, "_save", save)
    original = SimpleNamespace(_invoke=invoke)
    common = dict(
        domain=object(),
        request=object(),
        tenant_id="tenant",
        application_project_id="project",
        expected_desired_generation=1,
        retry_key="draft-original-key",
    )
    assert (
        asyncio.run(
            _ConfigurationDatabase.create_configuration_change_draft(
                original, **common, raw_configuration_change=b"create"
            )
        )
        == "observed"
    )
    assert (
        asyncio.run(
            _ConfigurationDatabase.revise_configuration_change_draft(
                original, **common, change_id=None, raw_configuration_change_update=b"update"
            )
        )
        == "observed"
    )
    assert calls[0][1]["operation"] == owner.CREATE
    assert calls[1][1]["operation"] == owner.REVISE
    assert calls[1][1]["change_id"] is None
    assert calls[0][1]["raw_command"] == b"create" and calls[1][1]["raw_command"] == b"update"


def test_revision_with_missing_identity_refuses_before_command_or_refresh(inputs, monkeypatch):
    scope = scope_for(inputs)
    monkeypatch.setattr(
        owner, "_inputs", lambda *_: ({}, {}, scope, inputs["scope"], inputs["schema"])
    )
    seen = []
    monkeypatch.setattr(owner, "_command", lambda *a, **kw: seen.append("command"))
    with pytest.raises(ValueError):
        asyncio.run(
            owner._save(
                object(),
                domain=object(),
                request=object(),
                tenant_id=scope["tenant_id"],
                application_project_id=scope["application_project_id"],
                expected_desired_generation=1,
                raw_command=inputs["raw_intent"],
                retry_key="draft-original-key",
                operation=owner.REVISE,
                change_id=None,
            )
        )
    assert not seen
