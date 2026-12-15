"""Genuine current MCP and native correspondence; run --assert=plain.

Product reservation/import/retention perform their own transitions. Controlled
peers, signers and declared negative faults are not runtime qualification.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb
from starlette.exceptions import HTTPException
from tests.fixtures.configuration_change_drafts import unchanged
from tests.fixtures.configuration_change_reviews import assert_only_tables
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.configuration_protocol_references import (
    native_original_declarations,
    original_snapshot,
    verifier_observation,
)
from tests.fixtures.current_connection_review import (
    advance_desired,
    assert_observation,
    import_review,
    request_arguments,
    reserve,
    reserve_native,
    stage_review,
)
from tests.fixtures.installation_database import (
    observed_database_children,
    original_database_fixture,
)
from tests.integration.backend import test_credential_connections as credentials
from tests.integration.backend.test_connection_disconnection import disconnect
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections_fixture
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_current_native_review import (
    import_desired,
    observe_cancellation,
    review_protocol,
    wait_blocked,
)

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import PublicationError, digest
from ai_support.deployment_control.coordination import _name_for
from ai_support.domain import COOKIE
from ai_support.security import digest as session_digest

pytestmark = pytest.mark.local_network
connections = connections_fixture
CURRENT_MODES = ["authenticated", "native-rest", "native-smtp"]
NATIVE_MODES = [
    "native-rest",
    "native-rest:none",
    "native-smtp",
    "native-smtp:smtp_app_password",
    "native-smtp:smtp_expiring_token",
    "native-smtp:service_oauth",
    "native-smtp:delegated_oauth",
]
# Closed retained-input contract, deliberately independent of the serializer's
# field lists so dropping a product field cannot weaken this oracle with it.
_IMPORT_ASSEMBLY_BYTES = (
    "raw_revision",
    "raw_payload",
    "configuration_public_key_pem",
    "configuration_bundle_bytes",
    "raw_manifest",
    "release_public_key_pem",
    "release_bundle_bytes",
    "packaging_catalog_bytes",
    "deployment_catalog_bytes",
)
_IMPORT_REFERENCE_BYTES = (
    "raw_registry",
    "raw_permission_catalog",
    "raw_tenant_budget_policy",
    "raw_global_budget_policy",
)
_IMPORT_REVIEW_BYTES = (
    "raw_policy",
    "raw_repository_binding",
    "raw_service_binding",
    "raw_reader_secret_ref",
    "raw_expected_review_scope",
    "tls_ca_pem",
)
_IMPORT_PUBLIC = (
    "configuration_trust_policy",
    "configuration_signer_identity",
    "expected_repository_binding_id",
    "expected_environment_id",
    "expected_deployment_id",
    "release_signature",
    "release_trust_policy",
)


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    wheel_path = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not wheel_path:
        pytest.skip("Explicit ordinary application wheel required")
    wheel = Path(wheel_path).resolve(strict=True).read_bytes()
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    record_property(
        "installation_database_product_origin", str(Path(installation_database.__file__).resolve())
    )
    parameters = getattr(getattr(request.node, "callspec", None), "params", {})
    with (
        observed_database_children(monkeypatch),
        native_original_declarations(
            monkeypatch,
            parameters.get("scenario", "authenticated"),
            fault=parameters.get("declaration_fault"),
        ),
        original_database_fixture(
            tmp_path,
            storage,
            monkeypatch,
            record_property,
            tools,
            application_wheel=wheel,
            mcp_review=True,
        ) as value,
    ):
        yield value


@pytest.fixture
def scenario(trial, monkeypatch, request):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original = trial.journal.original
    mode = getattr(request, "param", "authenticated")
    with review_protocol(
        trial.database, environment_id=original.expected_environment_id
    ) as protocol:
        if mode == "oversized-identity":
            # Explicit negative storage fault, never product identity-creation proof.
            record = {
                **protocol.identity,
                "identity_id": "oversized-" + uuid.uuid4().hex,
                "fixture_oversized_field": "x" * (1024**2 + 1),
            }
            with protocol.database.connect() as db:
                credentials.scoped(db, protocol)
                db.execute(
                    "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,sha256(convert_to(%s,'UTF8')))",
                    (
                        protocol.tenant,
                        protocol.project,
                        record["identity_id"],
                        original.expected_environment_id,
                        Jsonb(record),
                        record["identity_id"],
                    ),
                )
            protocol.identity = record
        reservation = (
            reserve_native(protocol, original, transport=mode.removeprefix("native-").split(":")[0])
            if mode.startswith("native-")
            else reserve(protocol, original, anonymous=mode == "anonymous")
        )
        yield SimpleNamespace(
            trial=trial,
            peer=peer,
            root=root,
            protocol=protocol,
            reservation=reservation,
            arguments=request_arguments(protocol, reservation),
        )


async def initial_import(s, connections):
    async with opened(s.trial, s.root, connections) as (owner, values):
        result = await import_desired(s.trial, s.peer, owner, values)
        assert result.record["desired_revision"]["generation"] == 1


async def prepare(s, owner, values):
    await stage_review(s)
    await import_review(s, owner, values)


def _import_row_expectation(s):
    """Encode retained original data independently; reuse no importer serializer.

    The actual importer owns the timestamp and verification observations inside
    its returned canonical receipt. The complete receipt must be stored exactly;
    its deterministic scope, request and original byte pins are checked here.
    """
    original = s.staged
    revision = strict_json(original.raw_revision)
    review = s.peer.original.review_inputs
    public_trust = {
        key: strict_json(getattr(original, key))
        for key in ("configuration_trust_policy", "release_trust_policy", "release_signature")
    }
    blobs = {
        **{key: getattr(original, key) for key in _IMPORT_ASSEMBLY_BYTES},
        **{key: review[key] for key in _IMPORT_REVIEW_BYTES},
    }
    semantic = {
        "action": "retain_configuration_evidence",
        "version": 1,
        "deployment_id": original.expected_deployment_id,
        "environment_id": original.expected_environment_id,
        "review_evidence_id": revision["review_evidence_id"],
        "evidence_artifact_id": s.peer.intent["operation_id"] + "-evidence",
        "operation_id": s.peer.operation_id,
        "repository_binding_id": original.expected_repository_binding_id,
        "configuration_signer_identity": original.configuration_signer_identity,
        "public_trust": public_trust,
        "original_inputs": {
            key: {"sha256": digest(raw), "size": len(raw)} for key, raw in blobs.items()
        },
        "review_request_id": review["review_request_id"],
        "application_directory": review["application_directory"],
        "prior_desired_commit_sha": review["prior_desired_commit_sha"],
    }
    request_sha = digest(
        canonical_json(
            {
                "original_request": digest(canonical_json(semantic)),
                "model_profile_id": s.peer.model_profile_id,
                "expected_prior_generation": s.peer.expected_prior_generation,
                "registry": digest(original.raw_registry),
                "permissions": digest(original.raw_permission_catalog),
                "budget": digest(original.raw_tenant_budget_policy),
                "global_budget": digest(original.raw_global_budget_policy),
                "artifacts": {key: digest(raw) for key, raw in original.artifact_bytes_by_id},
            }
        )
    )
    loader_public = {key: getattr(original, key) for key in _IMPORT_PUBLIC}
    for key in public_trust:
        loader_public[key] = strict_json(loader_public[key])
    loader_raw = canonical_json(
        {
            "bytes": {
                key: base64.b64encode(getattr(original, key)).decode("ascii")
                for key in (*_IMPORT_ASSEMBLY_BYTES, *_IMPORT_REFERENCE_BYTES)
            },
            "public": loader_public,
            "artifacts": {
                key: base64.b64encode(raw).decode("ascii")
                for key, raw in original.artifact_bytes_by_id
            },
        }
    )
    receipt_fields = {
        "schema_version": 1,
        "operation_id": s.peer.operation_id,
        "request_sha256": request_sha,
        "deployment_id": original.expected_deployment_id,
        "environment_id": original.expected_environment_id,
        "desired_revision": revision,
        "release_manifest_digest": digest(original.raw_manifest),
        "policy_sha256": digest(original.raw_tenant_budget_policy),
        "qualified_for_runtime": False,
    }
    profile = strict_json(original.raw_payload)
    profile["spec"].update(
        configuration_digest=digest(original.raw_payload),
        release_manifest_digest=digest(original.raw_manifest),
    )
    receipt_fields["profile_sha256"] = digest(canonical_json(profile))
    row_fields = {
        "deployment_id": original.expected_deployment_id,
        "environment_id": original.expected_environment_id,
        "generation": revision["generation"],
        "operation_id": s.peer.operation_id,
        "request_sha256": request_sha,
        "configuration_digest": digest(original.raw_payload),
        "original_inputs": "\\x" + loader_raw.hex(),
        "original_inputs_sha256": digest(loader_raw),
    }
    # Freeze before dispatch; later mutation of a caller dictionary cannot move
    # this independent expectation along with a corrupted stored row.
    return canonical_json({"receipt": receipt_fields, "row": row_fields})


def _expected_import_row(imported, expectation):
    expected = strict_json(expectation, max_bytes=68 * 1024**2)
    receipt = strict_json(imported.canonical_bytes)
    assert canonical_json(receipt) == imported.canonical_bytes
    assert receipt == imported.record and digest(imported.canonical_bytes) == imported.digest
    for key, value in expected["receipt"].items():
        assert receipt[key] == value
    return {
        **expected["row"],
        "record": "\\x" + imported.canonical_bytes.hex(),
        "record_sha256": digest(imported.canonical_bytes),
    }


def _assert_import_rows(before_rows, after_rows, expected_row):
    """Compare every column of every old row and the single new row."""
    old = [strict_json(row[0].encode(), max_bytes=68 * 1024**2) for row in before_rows]
    new = [strict_json(row[0].encode(), max_bytes=68 * 1024**2) for row in after_rows]
    assert sorted(new, key=canonical_json) == sorted([*old, expected_row], key=canonical_json)


def _assert_disconnect_session_delta(before_rows, after_rows, session_key, absolute_expiry):
    def indexed(rows):
        values = [strict_json(row[0].encode()) for row in rows]
        result = {(row["tenant_id"], row["session_hash"]): row for row in values}
        assert len(result) == len(values)
        return result

    old, new = indexed(before_rows), indexed(after_rows)
    assert old.keys() == new.keys() and session_key in old
    for key, previous in old.items():
        current = new[key]
        if key == session_key:
            assert datetime.fromisoformat(current["idle_expires_at"]) >= datetime.fromisoformat(
                previous["idle_expires_at"]
            )
            assert datetime.fromisoformat(current["idle_expires_at"]) <= datetime.fromisoformat(
                absolute_expiry
            )
            assert {
                name: value for name, value in current.items() if name != "idle_expires_at"
            } == {name: value for name, value in previous.items() if name != "idle_expires_at"}
        else:
            assert current == previous


def _oracle_rows(*rows):
    """SQL-shaped synthetic observations for oracle controls, never SQL writers."""
    return [(canonical_json(row).decode(),) for row in rows]


@pytest.fixture
def import_oracle_rows():
    raw_receipt = canonical_json({"control": "new-receipt"})
    raw_originals = canonical_json({"control": "retained-originals"})
    expected = {
        "deployment_id": "control-deployment",
        "environment_id": "control-environment",
        "record": "\\x" + raw_receipt.hex(),
        "record_sha256": digest(raw_receipt),
        "generation": 2,
        "operation_id": "control-new",
        "request_sha256": "a" * 64,
        "configuration_digest": "b" * 64,
        "original_inputs": "\\x" + raw_originals.hex(),
        "original_inputs_sha256": digest(raw_originals),
    }
    old = {**expected, "generation": 1, "operation_id": "control-old"}
    return old, expected


def test_import_row_oracle_accepts_only_complete_expected_delta(import_oracle_rows):
    old, expected = import_oracle_rows
    _assert_import_rows(_oracle_rows(old), _oracle_rows(expected, old), expected)


@pytest.mark.parametrize(
    "field",
    [
        "deployment_id",
        "environment_id",
        "record",
        "record_sha256",
        "generation",
        "operation_id",
        "request_sha256",
        "configuration_digest",
        "original_inputs",
        "original_inputs_sha256",
    ],
)
def test_import_row_oracle_rejects_every_corrupted_new_column(import_oracle_rows, field):
    old, expected = import_oracle_rows
    changed = {**expected, field: 3 if field == "generation" else "corrupted-control"}
    with pytest.raises(AssertionError):
        _assert_import_rows(_oracle_rows(old), _oracle_rows(old, changed), expected)


def test_import_row_oracle_rejects_self_consistent_originals_substitution(import_oracle_rows):
    old, expected = import_oracle_rows
    replacement = canonical_json({"control": "different-retained-originals"})
    changed = {
        **expected,
        "original_inputs": "\\x" + replacement.hex(),
        "original_inputs_sha256": digest(replacement),
    }
    with pytest.raises(AssertionError):
        _assert_import_rows(_oracle_rows(old), _oracle_rows(old, changed), expected)


def test_import_row_oracle_rejects_mutated_preexisting_row(import_oracle_rows):
    old, expected = import_oracle_rows
    with pytest.raises(AssertionError):
        _assert_import_rows(
            _oracle_rows(old), _oracle_rows({**old, "request_sha256": "c" * 64}, expected), expected
        )


@pytest.mark.parametrize("fault", ["receipt-bytes", "receipt-digest", "receipt-field"])
def test_import_receipt_oracle_rejects_inconsistent_returned_receipt(fault):
    # Oracle-only data, not a substituted product response or verified result.
    receipt = {"operation_id": "control-import"}
    raw = canonical_json(receipt)
    actual = SimpleNamespace(canonical_bytes=raw, digest=digest(raw), record=receipt)
    expectation = canonical_json({"receipt": receipt, "row": {"control": "row"}})
    if fault == "receipt-bytes":
        actual.canonical_bytes = canonical_json({"operation_id": "different-import"})
    elif fault == "receipt-digest":
        actual.digest = "0" * 64
    else:
        actual.record = {"operation_id": "different-import"}
        actual.canonical_bytes = canonical_json(actual.record)
        actual.digest = digest(actual.canonical_bytes)
    with pytest.raises(AssertionError):
        _expected_import_row(actual, expectation)


def test_session_delta_oracle_uses_exact_request_identity_not_row_order():
    target = {
        "tenant_id": "control-tenant",
        "session_hash": "target",
        "idle_expires_at": "2030-01-01T00:00:00+00:00",
    }
    other = {**target, "session_hash": "other"}
    renewed = {**target, "idle_expires_at": "2030-01-01T00:01:00+00:00"}
    _assert_disconnect_session_delta(
        _oracle_rows(target, other),
        _oracle_rows(other, renewed),
        ("control-tenant", "target"),
        "2030-01-01T01:00:00+00:00",
    )


def test_session_delta_oracle_rejects_unrelated_idle_renewal():
    target = {
        "tenant_id": "control-tenant",
        "session_hash": "target",
        "idle_expires_at": "2030-01-01T00:00:00+00:00",
    }
    other = {**target, "session_hash": "other"}
    changed = {**other, "idle_expires_at": "2030-01-01T00:01:00+00:00"}
    with pytest.raises(AssertionError):
        _assert_disconnect_session_delta(
            _oracle_rows(target, other),
            _oracle_rows(target, changed),
            ("control-tenant", "target"),
            "2030-01-01T01:00:00+00:00",
        )


def assert_import_delta(s, before, after, imported, expectation):
    """The one selected head changes; all other complete head/import rows survive."""
    allowed = {"configuration_publication_heads", "configuration_publication_imports"}
    assert_only_tables(before, after, allowed)
    old_heads = [
        strict_json(row[0].encode())
        for row in before["all_application_rows"]["configuration_publication_heads"]
    ]
    new_heads = [
        strict_json(row[0].encode())
        for row in after["all_application_rows"]["configuration_publication_heads"]
    ]
    expected = []
    matched = 0
    for row in old_heads:
        if (row["deployment_id"], row["environment_id"]) == (
            s.staged.expected_deployment_id,
            s.staged.expected_environment_id,
        ):
            matched += 1
            lease_name = _name_for("aep-lock-", s.staged.expected_deployment_id)
            lease = next(
                value
                for value in s.peer.server.objects.values()
                if value.get("kind") == "Lease" and value["metadata"]["name"] == lease_name
            )
            row = {
                **row,
                "revision": row["revision"] + 1,
                "desired_generation": strict_json(s.staged.raw_revision)["generation"],
                "fence": row["fence"] + 1,
                "policy_sha256": digest(s.staged.raw_tenant_budget_policy),
                "lease_uid": lease["metadata"]["uid"],
                "holder_identity": _name_for(
                    "owner-", [s.peer.intent["operation_id"], s.peer.intent["attempt_id"]]
                ),
            }
        expected.append(row)
    assert matched == 1
    assert imported.record["fence"] == next(
        row["fence"]
        for row in expected
        if (row["deployment_id"], row["environment_id"])
        == (s.staged.expected_deployment_id, s.staged.expected_environment_id)
    )
    assert sorted(expected, key=canonical_json) == sorted(new_heads, key=canonical_json)
    old_imports = before["all_application_rows"]["configuration_publication_imports"]
    new_imports = after["all_application_rows"]["configuration_publication_imports"]
    _assert_import_rows(old_imports, new_imports, _expected_import_row(imported, expectation))


@pytest.mark.parametrize("scenario", ["authenticated", "anonymous"], indirect=True)
def test_current_exact_signed_mcp_correspondence_is_private_and_inert(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            result = await owner.observe_current_connection_review(**s.arguments)
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls
            assert s.reservation.record["approved_configuration_digest"] is None
            assert s.reservation.record["credential_ref"] is None

    asyncio.run(run())


@pytest.mark.parametrize("scenario", NATIVE_MODES, indirect=True)
def test_current_exact_signed_native_correspondence_is_private_and_inert(
    scenario, connections, monkeypatch
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            originals = original_snapshot(s.staged)
            calls = len(s.trial.journal.review.calls)
            with verifier_observation(monkeypatch) as processes:
                result = await owner.observe_current_connection_review(**s.arguments)
            assert not processes.roots and not processes.children
            assert_observation(s, result)
            assert unchanged(s.trial, s.root) == before
            assert original_snapshot(s.staged) == originals
            assert len(s.trial.journal.review.calls) == calls
            smtp = s.reservation.request["smtp_profile"]
            if smtp is not None:
                assert smtp["display_name"] == ""
                assert smtp["profile_id"] != s.reservation.record["target"]["definition_id"]
                if smtp["authentication"]["kind"] == "oauth":
                    assert (
                        smtp["authentication"]["oauth_connection_id"]
                        != s.reservation.record["connection_id"]
                    )

    asyncio.run(run())


async def rejected(
    s,
    connections,
    *,
    command=None,
    arguments=None,
    role=None,
    status=None,
    error=ConfigurationDatabaseError,
):
    """One fresh scenario, one refusal, complete state and provider-call comparison."""
    await initial_import(s, connections)
    async with opened(s.trial, s.root, connections) as (owner, values):
        await prepare(s, owner, values)
        request = {**s.arguments, **(arguments or {})}
        if command is not None:
            request["raw_connection_enrollment"] = canonical_json(
                {
                    **strict_json(request["raw_connection_enrollment"]),
                    **command,
                }
            )
        if role is not None:
            # Explicit raw role-assignment fault, not supported product revocation.
            credentials.revoke(s.protocol, role)
        before = unchanged(s.trial, s.root)
        originals = original_snapshot(s.staged)
        calls = len(s.trial.journal.review.calls)
        assert status is None or error is ConfigurationDatabaseError
        with pytest.raises(
            error if status is None else HTTPException,
            match="^configuration_publication_rejected$" if error is PublicationError else None,
        ) as denied:
            await owner.observe_current_connection_review(**request)
        if error is PublicationError:
            assert type(denied.value) is PublicationError
        if status is not None:
            assert denied.value.status_code == status
        assert unchanged(s.trial, s.root) == before
        assert original_snapshot(s.staged) == originals
        assert len(s.trial.journal.review.calls) == calls


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_generation", 2),
        ("expected_authorization_generation", 2),
        ("expected_desired_generation", 1),
        ("expected_reviewed_configuration_digest", "0" * 64),
        ("configuration_review_evidence_id", "missing-review"),
    ],
)
def test_exact_enrollment_pins_refuse_without_effects(scenario, connections, field, value):
    asyncio.run(
        rejected(
            scenario,
            connections,
            command={field: value},
            status=404 if field == "configuration_review_evidence_id" else None,
            error=PublicationError
            if field == "expected_desired_generation"
            else ConfigurationDatabaseError,
        )
    )


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_both_current_grants_are_required(scenario, connections, role):
    asyncio.run(rejected(scenario, connections, role=role, status=403))


@pytest.mark.parametrize(
    "scenario,declaration_fault",
    [
        ("native-rest", "tool-row"),
        ("native-rest", "origin"),
        ("native-rest", "ambiguous-definition"),
        ("native-smtp", "action-effect"),
        ("native-smtp", "route"),
    ],
    indirect=["scenario"],
)
def test_current_native_semantic_refusal_uses_fixed_database_envelope(
    scenario, connections, declaration_fault
):
    assert declaration_fault
    asyncio.run(rejected(scenario, connections))


@pytest.mark.parametrize("field", ["connection_id", "application_project_id"])
def test_missing_scope_does_not_disclose_review(scenario, connections, field):
    asyncio.run(rejected(scenario, connections, arguments={field: "absent-resource"}, status=404))


@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_another_genuine_reservation_cannot_substitute_for_signed_connection(scenario, connections):
    s = scenario
    response = credentials.create(s.protocol, s.reservation.request)
    assert response.status_code == 201
    other = response.json()
    assert other["connection_id"] != s.reservation.record["connection_id"]
    asyncio.run(rejected(s, connections, arguments={"connection_id": other["connection_id"]}))


@pytest.mark.parametrize("scenario", ["oversized-identity"], indirect=True)
def test_oversized_identity_storage_fault_refuses_before_comparison(
    scenario, connections, monkeypatch
):
    from ai_support.credential_connections import current_review

    actual = current_review._compare_current_connection_review
    compared = []

    def observe_comparison(**arguments):
        compared.append(True)
        return actual(**arguments)

    with monkeypatch.context() as observing:
        observing.setattr(current_review, "_compare_current_connection_review", observe_comparison)
        asyncio.run(rejected(scenario, connections, error=PublicationError))
    assert compared == []


@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_genuine_successor_desired_import_invalidates_old_command(scenario, connections):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before_source = unchanged(s.trial, s.root)
            successor = advance_desired(s)
            assert unchanged(s.trial, s.root) == before_source
            result = await import_desired(s.trial, s.peer, owner, values)
            assert result.record["desired_revision"] == strict_json(successor.raw_revision)
            assert_only_tables(
                before_source,
                unchanged(s.trial, s.root),
                {"configuration_publication_heads", "configuration_publication_imports"},
            )
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with pytest.raises(PublicationError, match="^configuration_publication_rejected$"):
                await owner.observe_current_connection_review(**s.arguments)
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@contextmanager
def refresh_arrivals(monkeypatch, owners, refresh_counts):
    """Controlled ordering after real refresh, never deadline-performance proof.

    Every original refresh call returns unchanged. Only the final pre-SQL arrival
    is scheduled; admissions, locks and all custody/SQL deadlines stay intact.
    """
    arrived = [asyncio.Event() for _ in owners]
    release = [asyncio.Event() for _ in owners]
    counts = [0 for _ in owners]
    with monkeypatch.context() as scheduling:
        assert len(owners) == len(refresh_counts)
        for index, owner in enumerate(owners):
            actual = owner._refresh

            def wrapper(actual=actual, index=index):
                async def refresh_then_arrive():
                    assert counts[index] < refresh_counts[index]
                    result = await actual()
                    counts[index] += 1
                    if counts[index] == refresh_counts[index]:
                        arrived[index].set()
                        await release[index].wait()
                    return result

                return refresh_then_arrive

            scheduling.setattr(owner, "_refresh", wrapper())
        try:
            yield SimpleNamespace(arrived=arrived, release=release)
            assert counts == list(refresh_counts)
        finally:
            for gate in release:
                gate.set()


async def wait_owned_lock(s, task, pid, *, query, blocker_pid):
    deadline = time.monotonic() + 30
    while not s.trial.database.observe(
        "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock' "
        "AND %s=ANY(pg_blocking_pids(pid)) AND query LIKE %s",
        (pid, blocker_pid, query),
    ):
        if task.done():
            await task
            pytest.fail("Owned operation returned before its declared SQL wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("import_first", [True, False], ids=["import-first", "observe-first"])
@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_desired_import_and_observation_have_serialized_base_outcomes(
    scenario, connections, monkeypatch, import_first
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with (
            opened(s.trial, s.root, connections) as (observer, _),
            opened(s.trial, s.root, connections) as (importer, values),
        ):
            await stage_review(s)
            before = unchanged(s.trial, s.root)
            expected_import = _import_row_expectation(s)
            original_inputs_before = original_snapshot(s.staged)
            caller_inputs_before = copy.deepcopy(
                (s.peer.original.assembly_inputs, s.peer.original.review_inputs)
            )
            with (
                admin(s.trial) as blocker,
                refresh_arrivals(monkeypatch, (observer, importer), (1, 2)) as arrivals,
            ):
                blocker.execute("SELECT 1 FROM aep.configuration_publication_heads FOR UPDATE")
                tasks = {
                    False: asyncio.create_task(
                        observer.observe_current_connection_review(**s.arguments)
                    ),
                    True: asyncio.create_task(import_desired(s.trial, s.peer, importer, values)),
                }
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*(event.wait() for event in arrivals.arrived)), 30
                    )
                    calls = len(s.trial.journal.review.calls)
                    first_owner = importer if import_first else observer
                    for index, importing in enumerate((import_first, not import_first)):
                        owner = importer if importing else observer
                        arrivals.release[int(importing)].set()
                        # The original transaction takes its exclusive schema
                        # lock before the head lock. The second owner must wait
                        # on that first owner, not on the unreachable head row.
                        await wait_owned_lock(
                            s,
                            tasks[importing],
                            owner._opened_connection.info.backend_pid,
                            query=(
                                "%configuration_publication_heads%"
                                if index == 0
                                else "%pg_advisory_xact_lock%"
                            ),
                            blocker_pid=(
                                blocker.info.backend_pid
                                if index == 0
                                else first_owner._opened_connection.info.backend_pid
                            ),
                        )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    for gate in arrivals.release:
                        gate.set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            result_by_kind = dict(zip(tasks, results, strict=True))
            imported, observed = result_by_kind[True], result_by_kind[False]
            if isinstance(imported, BaseException):
                raise imported
            s.imported = imported
            assert imported.record["desired_revision"] == strict_json(s.staged.raw_revision)
            if import_first:
                assert_observation(s, observed)
            else:
                assert type(observed) is PublicationError
                assert str(observed) == "configuration_publication_rejected"
            assert len(s.trial.journal.review.calls) == calls
            assert_import_delta(s, before, unchanged(s.trial, s.root), imported, expected_import)
            assert original_snapshot(s.staged) == original_inputs_before
            assert (
                s.peer.original.assembly_inputs,
                s.peer.original.review_inputs,
            ) == caller_inputs_before

    asyncio.run(run())


async def wait_disconnect_lock(s, task):
    deadline = time.monotonic() + 5
    while True:
        rows = s.trial.database.observe(
            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND state='active' "
            "AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0 "
            "AND query LIKE %s",
            ("SELECT record FROM aep.credential_connections%FOR UPDATE",),
        )
        if rows:
            assert len(rows) == 1
            return rows[0][0]
        if task.done():
            await task
            pytest.fail("Disconnect returned before the reservation wait")
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    "disconnect_first", [True, False], ids=["disconnect-first", "observe-first"]
)
@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_disconnect_fence_is_read_after_reservation_lock(
    scenario, connections, monkeypatch, disconnect_first
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        async with (
            opened(s.trial, s.root, connections) as (owner, values),
            opened(s.trial, s.root, connections) as (fence_owner, _),
        ):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            with (
                admin(s.trial) as blocker,
                refresh_arrivals(monkeypatch, (owner,), (1,)) as arrivals,
            ):
                blocker.execute(
                    "SELECT 1 FROM aep.credential_connections WHERE connection_id=%s FOR UPDATE",
                    (s.reservation.record["connection_id"],),
                )
                tasks = {
                    False: asyncio.create_task(
                        owner.observe_current_connection_review(**s.arguments)
                    )
                }
                try:
                    await asyncio.wait_for(arrivals.arrived[0].wait(), 30)
                    reservation_blocker_pid = blocker.info.backend_pid
                    for disconnecting in (disconnect_first, not disconnect_first):
                        if disconnecting:
                            tasks[True] = asyncio.create_task(
                                asyncio.to_thread(disconnect, s.protocol, s.reservation.record)
                            )
                            # A disconnect queued first becomes the observer's
                            # immediate blocker while it waits on the fixture.
                            reservation_blocker_pid = await wait_disconnect_lock(s, tasks[True])
                        else:
                            arrivals.release[0].set()
                            await wait_owned_lock(
                                s,
                                tasks[False],
                                owner._opened_connection.info.backend_pid,
                                query="%credential_connections%",
                                blocker_pid=reservation_blocker_pid,
                            )
                    blocker.rollback()
                    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
                finally:
                    arrivals.release[0].set()
                    blocker.rollback()
                    await asyncio.gather(*tasks.values(), return_exceptions=True)
            result_by_kind = dict(zip(tasks, results, strict=True))
            response, observed = result_by_kind[True], result_by_kind[False]
            assert response.status_code == 202
            if disconnect_first:
                assert isinstance(observed, HTTPException) and observed.status_code == 409
            else:
                assert_observation(s, observed)
            # The completed disconnect remains a fence after either winner order.
            with pytest.raises(HTTPException) as sticky:
                await fence_owner.observe_current_connection_review(**s.arguments)
            assert sticky.value.status_code == 409
            after = unchanged(s.trial, s.root)
            changed = {
                "connection_disconnections",
                "idempotency_requests",
                "access_audit",
                "access_outbox",
            }
            assert_only_tables(before, after, changed | {"session_activity"})
            for table in changed:
                assert (
                    len(after["all_application_rows"][table])
                    == len(before["all_application_rows"][table]) + 1
                )
                assert all(
                    row in after["all_application_rows"][table]
                    for row in before["all_application_rows"][table]
                )
            # Bind renewal to the cookie actually sent by the disconnect HTTP
            # request; every other complete session row must be unchanged.
            cookies = SimpleCookie()
            cookies.load(response.request.headers["cookie"])
            session_key = (s.protocol.tenant, session_digest(cookies[COOKIE].value))
            sessions = [
                strict_json(row[0].encode()) for row in before["all_application_rows"]["sessions"]
            ]
            selected_session = [
                row for row in sessions if (row["tenant_id"], row["session_hash"]) == session_key
            ]
            assert len(selected_session) == 1
            _assert_disconnect_session_delta(
                before["all_application_rows"]["session_activity"],
                after["all_application_rows"]["session_activity"],
                session_key,
                selected_session[0]["expires_at"],
            )
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["revoke", "expiry", "event-cancel", "task-cancel"])
@pytest.mark.parametrize("scenario", CURRENT_MODES, indirect=True)
def test_evidence_wait_rechecks_authority_and_joins_cancellation(
    scenario, connections, monkeypatch, fault
):
    s = scenario

    async def run():
        await initial_import(s, connections)
        before = None
        completed_inner_assertions = False

        async def exercise():
            nonlocal before, completed_inner_assertions
            async with opened(s.trial, s.root, connections) as (owner, values):
                await prepare(s, owner, values)
                arguments = s.arguments
                before = unchanged(s.trial, s.root)
                calls = len(s.trial.journal.review.calls)
                with admin(s.trial) as blocker, monkeypatch.context() as fault_schedule:
                    # Block the actual evidence SELECT, not a current-head lookup.
                    blocker.execute(
                        "LOCK TABLE aep.project_configuration_evidence IN ACCESS EXCLUSIVE MODE"
                    )
                    expires = None
                    if fault == "expiry":
                        actual_refresh = owner._refresh

                        async def refresh_then_schedule_expiry():
                            nonlocal expires
                            # Fixture scheduling for this exact owner/request only:
                            # preserve the real refresh, then shorten the session
                            # before unchanged admission takes its FOR SHARE lock.
                            # Clock, product checks and SQL/custody deadlines
                            # stay unchanged.
                            await actual_refresh()
                            assert expires is None
                            assert owner._busy and owner._workers == {asyncio.current_task()}
                            session_hash = session_digest(arguments["request"].cookies[COOKIE])
                            with s.protocol.database.connect() as db:
                                credentials.scoped(db, s.protocol)
                                expires = db.execute(
                                    "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
                                    "WHERE tenant_id=%s AND session_hash=%s RETURNING expires_at",
                                    (s.protocol.tenant, session_hash),
                                ).fetchone()[0]
                                db.execute(
                                    "UPDATE aep.session_activity SET idle_expires_at=%s "
                                    "WHERE tenant_id=%s AND session_hash=%s",
                                    (expires, s.protocol.tenant, session_hash),
                                )
                            # Record exactly the declared fixture changes; every
                            # resulting row must remain unchanged by the product.
                            before["all_application_rows"]["sessions"] = s.trial.database.observe(
                                "SELECT row_to_json(t)::text FROM aep.sessions t "
                                "ORDER BY row_to_json(t)::text"
                            )
                            before["all_application_rows"]["session_activity"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.session_activity t "
                                    "ORDER BY row_to_json(t)::text"
                                )
                            )

                        assert not owner._workers
                        fault_schedule.setattr(owner, "_refresh", refresh_then_schedule_expiry)
                    task = asyncio.create_task(owner.observe_current_connection_review(**arguments))
                    try:
                        await wait_blocked(
                            s.trial,
                            task,
                            owner._opened_connection.info.backend_pid,
                            blocker,
                            "%project_configuration_evidence%",
                        )
                        if fault == "revoke":
                            # Raw fixture DELETE, not supported product revocation:
                            # this does not acquire the tenant/session write guards.
                            credentials.revoke(s.protocol, "credential-administrator")
                            before["all_application_rows"]["role_assignments"] = (
                                s.trial.database.observe(
                                    "SELECT row_to_json(t)::text FROM aep.role_assignments t "
                                    "ORDER BY row_to_json(t)::text"
                                )
                            )
                        elif fault == "expiry":
                            assert expires is not None
                            # Real database time elapses during the evidence wait;
                            # this is scheduled shortened-session fault evidence,
                            # not unmodified natural full-session lifetime proof.
                            remaining = s.trial.database.observe(
                                "SELECT greatest(0,extract(epoch FROM (%s::timestamptz-clock_timestamp())))",
                                (expires,),
                            )[0][0]
                            await asyncio.sleep(float(remaining) + 0.05)
                        else:
                            worker = await observe_cancellation(
                                owner, values, task, task_cancel=fault == "task-cancel"
                            )
                            # Keep the lock until the product joins its SQL worker;
                            # fixture unlock must not pre-satisfy product cleanup.
                            expected = (
                                asyncio.CancelledError
                                if fault == "task-cancel"
                                else ConfigurationDatabaseError
                            )
                            with pytest.raises(expected):
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert worker.done() and not owner._workers
                        blocker.rollback()
                        if fault in {"revoke", "expiry"}:
                            with pytest.raises(HTTPException) as denied:
                                await asyncio.wait_for(asyncio.shield(task), 10)
                            assert denied.value.status_code == (401 if fault == "expiry" else 403)
                    finally:
                        blocker.rollback()
                        await asyncio.gather(task, return_exceptions=True)
                assert len(s.trial.journal.review.calls) == calls
                completed_inner_assertions = True

        if fault == "event-cancel":
            # The shared event also cancels the outer borrowed custody. Its
            # terminal error remains observable after the operation is joined.
            with pytest.raises(ConfigurationDatabaseError) as error:
                await exercise()
            assert error.type is ConfigurationDatabaseError
        else:
            await exercise()
        assert completed_inner_assertions
        assert_only_tables(before, unchanged(s.trial, s.root))

    asyncio.run(run())


def test_repeatable_read_connection_fault_refuses_before_data_comparison(
    scenario, connections, monkeypatch
):
    from ai_support.credential_connections import current_review

    s = scenario
    actual_compare = current_review._compare_current_connection_review
    compared = []

    def observe_comparison(**arguments):
        compared.append(True)
        return actual_compare(**arguments)

    async def run():
        await initial_import(s, connections)
        async with opened(s.trial, s.root, connections) as (owner, values):
            await prepare(s, owner, values)
            before = unchanged(s.trial, s.root)
            calls = len(s.trial.journal.review.calls)
            connection = owner._opened_connection
            assert connection.execute("SHOW default_transaction_isolation").fetchone() == (
                "read committed",
            )
            actual_refresh = owner._refresh
            scheduled = 0

            async def refresh_then_schedule_isolation():
                nonlocal scheduled
                await actual_refresh()
                assert scheduled == 0 and connection.info.transaction_status.name == "IDLE"
                # Declared setting fault on this owned observer connection only.
                # Real refresh and every subsequent product check remain intact.
                connection.execute(
                    "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
                scheduled += 1

            try:
                with monkeypatch.context() as schedule:
                    schedule.setattr(owner, "_refresh", refresh_then_schedule_isolation)
                    schedule.setattr(
                        current_review, "_compare_current_connection_review", observe_comparison
                    )
                    with pytest.raises(
                        PublicationError, match="^configuration_publication_rejected$"
                    ):
                        await owner.observe_current_connection_review(**s.arguments)
                assert scheduled == 1 and compared == []
            finally:
                if not connection.closed:
                    assert connection.info.transaction_status.name == "IDLE"
                    connection.execute(
                        "SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED"
                    )
            assert unchanged(s.trial, s.root) == before
            assert len(s.trial.journal.review.calls) == calls

    asyncio.run(run())
