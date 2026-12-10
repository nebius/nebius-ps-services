"""Constructed retained-byte checks; these fixtures establish no original custody."""

import base64
import copy
import dataclasses
import json
import pickle

import pytest
from tests.unit.test_configuration_native_resources import candidate

from ai_support.configuration_native_resources import NativeReviewCandidate
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    CanonicalRecord,
    PublicationLoaderInputs,
    digest,
)
from ai_support.native_profiles import current_review as owner


def fixture():
    case = candidate()
    environment = case["scope"][2]
    parsed = strict_json(case["raw_payload"])
    parsed["metadata"]["name"] = "deployment-a"
    parsed["spec"]["configuration_repositories"][0].update(
        binding_id="configuration-repository", environment_id=environment
    )
    payload = case["raw_payload"] = canonical_json(parsed)
    desired = {
        "repository_binding_id": "configuration-repository",
        "environment_id": environment,
        "commit_sha": "a" * 40,
        "configuration_digest": digest(payload),
        "generation": 1,
        "review_evidence_id": "review-a",
    }
    profile = strict_json(payload)
    profile["spec"]["configuration_digest"] = digest(payload)
    profile["spec"]["release_manifest_digest"] = "b" * 64
    record = {
        "schema_version": 1,
        "deployment_id": "deployment-a",
        "environment_id": environment,
        "recovery_generation": "recovery-a",
        "qualified_for_runtime": False,
        "desired_revision": desired,
        "profile_sha256": digest(canonical_json(profile)),
        "release_manifest_digest": "b" * 64,
    }
    transport = {
        "bytes": {key: "eA==" for key in LOADER_BYTES},
        "public": {key: "fixture" for key in LOADER_PUBLIC},
        "artifacts": {},
    }
    transport["bytes"].update(
        raw_payload=base64.b64encode(payload).decode("ascii"),
        raw_revision=base64.b64encode(canonical_json(desired)).decode("ascii"),
    )
    transport["public"].update(
        expected_deployment_id="deployment-a",
        expected_environment_id=environment,
        expected_repository_binding_id="configuration-repository",
    )
    scope = dict(
        deployment="deployment-a", environment=environment, generation=1, recovery="recovery-a"
    )
    return case, record, transport, scope


def read(record, transport, scope):
    return owner._retained_base(
        CanonicalRecord(canonical_json(record)),
        PublicationLoaderInputs(canonical_json(transport)),
        **scope,
    )


def test_original_payload_is_returned_without_injected_digest_fields():
    case, record, transport, scope = fixture()
    before = copy.deepcopy((record, transport))
    payload, revision = read(record, transport, scope)
    assert payload == case["raw_payload"]
    assert revision == record["desired_revision"]
    assert "configuration_digest" not in strict_json(payload)["spec"]
    assert "release_manifest_digest" not in strict_json(payload)["spec"]
    assert (record, transport) == before


@pytest.mark.parametrize("field", ["deployment", "environment", "generation", "recovery"])
def test_locked_original_scope_cannot_be_substituted(field):
    _, record, transport, scope = fixture()
    scope[field] = 2 if field == "generation" else "foreign"
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("deployment_id", "foreign"),
        ("environment_id", "foreign"),
        ("recovery_generation", "foreign"),
        ("qualified_for_runtime", True),
        ("profile_sha256", "c" * 64),
        ("release_manifest_digest", "c" * 64),
    ],
)
def test_retained_receipt_identity_is_checked_beyond_its_own_hash(field, value):
    _, record, transport, scope = fixture()
    record[field] = value
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize(
    "field,value",
    [
        ("generation", True),
        ("generation", 2),
        ("generation", 2**53),
        ("environment_id", "foreign"),
        ("repository_binding_id", "foreign"),
        ("commit_sha", "b" * 40),
        ("configuration_digest", "c" * 64),
        ("review_evidence_id", "other-review"),
    ],
)
def test_desired_revision_must_match_its_original_signed_bytes(field, value):
    _, record, transport, scope = fixture()
    record["desired_revision"][field] = value
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize(
    "field", ["expected_deployment_id", "expected_environment_id", "expected_repository_binding_id"]
)
def test_retained_public_scope_must_agree(field):
    _, record, transport, scope = fixture()
    transport["public"][field] = "foreign"
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize("fault", ["deployment", "repository", "environment", "duplicate"])
def test_hash_consistent_foreign_payload_scope_is_rejected(fault):
    case, record, transport, scope = fixture()
    payload = strict_json(case["raw_payload"])
    repositories = payload["spec"]["configuration_repositories"]
    if fault == "deployment":
        payload["metadata"]["name"] = "foreign"
    elif fault == "duplicate":
        repositories.append(copy.deepcopy(repositories[0]))
    else:
        repositories[0]["binding_id" if fault == "repository" else "environment_id"] = "foreign"
    raw = canonical_json(payload)
    desired = record["desired_revision"]
    desired["configuration_digest"] = digest(raw)
    transport["bytes"].update(
        raw_payload=base64.b64encode(raw).decode("ascii"),
        raw_revision=base64.b64encode(canonical_json(desired)).decode("ascii"),
    )
    payload["spec"]["configuration_digest"] = digest(raw)
    payload["spec"]["release_manifest_digest"] = record["release_manifest_digest"]
    record["profile_sha256"] = digest(canonical_json(payload))
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize("field", ["raw_payload", "raw_revision"])
@pytest.mark.parametrize("value", ["", "%%%%", "eA==\n", "eA===", "é", 7, "eA=="])
def test_consumed_original_encodings_refuse_malformed_or_substituted_bytes(field, value):
    _, record, transport, scope = fixture()
    transport["bytes"][field] = value
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize("field", ["bytes", "public", "artifacts"])
def test_loader_collections_are_closed_and_typed(field):
    _, record, transport, scope = fixture()
    transport[field] = []
    with pytest.raises(ValueError):
        read(record, transport, scope)


@pytest.mark.parametrize("where", [None, "bytes", "public"])
def test_extra_loader_fields_refuse(where):
    _, record, transport, scope = fixture()
    (transport if where is None else transport[where])["extra"] = "x"
    with pytest.raises(ValueError):
        read(record, transport, scope)


def test_transport_must_be_canonical_and_bounded_before_parsing(monkeypatch):
    _, record, transport, scope = fixture()
    imported = CanonicalRecord(canonical_json(record))
    with pytest.raises(ValueError):
        owner._retained_base(
            imported, PublicationLoaderInputs(json.dumps(transport).encode()), **scope
        )
    monkeypatch.setattr(owner, "_TRANSPORT_BYTES", 5)

    def forbidden_parse(*args, **kwargs):
        pytest.fail("Oversized transport reached JSON parsing")

    monkeypatch.setattr(owner, "strict_json", forbidden_parse)
    with pytest.raises(ValueError):
        owner._retained_base(imported, PublicationLoaderInputs(canonical_json(transport)), **scope)


def test_original_byte_limit_is_checked_before_and_after_decoding(monkeypatch):
    monkeypatch.setattr(owner, "MAX_BYTES", 4)
    assert owner._decode("eHh4eA==") == b"xxxx"
    for encoded in ("eHh4eHg=", "eHh4eHh4eA=="):
        with pytest.raises(ValueError):
            owner._decode(encoded)


def test_private_result_is_detached_redacted_unsigned_and_nonserializable():
    case, record, _, _ = fixture()
    compiled = NativeReviewCandidate(case["scope"], case["raw_payload"], ())
    result = owner._CurrentNativeReviewCandidate(
        "deployment-a", case["scope"], 1, 1, "c" * 64, "d" * 64, "a" * 40, compiled
    )
    assert result.qualified_for_runtime is compiled.qualified_for_runtime is False
    assert repr(result) == "<CurrentNativeReviewCandidate redacted>"
    assert case["raw_payload"].decode() not in repr(result)
    with pytest.raises(TypeError):
        pickle.dumps(result)
    with pytest.raises(TypeError):
        json.dumps(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.desired_generation = 2
    assert result.base_commit_sha == record["desired_revision"]["commit_sha"]
    change = owner._CurrentConfigurationChangeCandidate(
        result, b"{}", digest(b"{}"), digest(compiled.payload_bytes)
    )
    assert change.base is result and change.intent_bytes == b"{}"
    assert change.qualified_for_runtime is False
    assert repr(change) == "<CurrentConfigurationChangeCandidate redacted>"
    with pytest.raises(TypeError):
        pickle.dumps(change)
    with pytest.raises(TypeError):
        json.dumps(change)
    with pytest.raises(dataclasses.FrozenInstanceError):
        change.candidate_digest = "e" * 64


@pytest.mark.parametrize("bounded", [False, True])
@pytest.mark.parametrize("reject_identity", [False, True])
def test_runtime_identity_query_is_inside_fixed_bounds_only_for_private_admission(
    monkeypatch, bounded, reject_identity
):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from psycopg.pq import TransactionStatus

    from ai_support.db import pool as module

    observed = []
    connection_info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)

    class Connection:
        info = connection_info

        def execute(self, statement):
            assert connection_info.transaction_status == TransactionStatus.INTRANS
            observed.append(statement)

        @contextmanager
        def transaction(self):
            observed.append("begin")
            connection_info.transaction_status = TransactionStatus.INTRANS
            try:
                yield
            finally:
                observed.append("end")
                connection_info.transaction_status = TransactionStatus.IDLE

    connection = Connection()

    @contextmanager
    def checkout(*, timeout):
        assert timeout == (10 if bounded else None)
        yield connection
        assert connection_info.transaction_status == TransactionStatus.IDLE

    def identity(current, binding, role):
        assert current is connection and role == "runtime"
        if bounded:
            assert observed == [
                "begin",
                "SET LOCAL lock_timeout='2s'",
                "SET LOCAL statement_timeout='5s'",
                "SET LOCAL idle_in_transaction_session_timeout='5s'",
                "SET LOCAL transaction_timeout='10s'",
            ]
        else:
            assert observed == []
        observed.append("identity")
        if reject_identity:
            raise ValueError("identity rejected")

    monkeypatch.setattr(module, "check_identity", identity)
    pool = object.__new__(module.DomainPool)
    pool.binding = {}
    pool._pool = SimpleNamespace(connection=checkout)
    selected = pool._bounded_connection if bounded else pool.connection
    if reject_identity:
        with pytest.raises(ValueError, match="identity rejected"), selected():
            pytest.fail("Rejected identity must never escape checkout")
    else:
        with selected() as current:
            assert current is connection and observed[-1] == "identity"
            assert connection_info.transaction_status == (
                TransactionStatus.INTRANS if bounded else TransactionStatus.IDLE
            )
    assert connection_info.transaction_status == TransactionStatus.IDLE
    assert observed[-1] == ("end" if bounded else "identity")
