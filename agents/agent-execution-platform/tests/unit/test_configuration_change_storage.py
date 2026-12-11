"""Protected encodings over coherent declarations, without SQL authority."""

import copy
import hashlib
import json
import pickle
from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus
from tests.unit.test_configuration_change_intent import declared_documents, inputs_for

from ai_support.contracts import canonical_json, strict_json
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles.change_migration import CREATE, MAX_BYTES, METADATA_BYTES, REVISE


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def declared_arguments():
    inputs = inputs_for(*declared_documents())
    return {
        "scope": dict(
            zip(
                ("tenant_id", "application_project_id", "environment_id"),
                inputs["scope"],
                strict=True,
            ),
            deployment_id=strict_json(inputs["raw_payload"])["metadata"]["name"],
        ),
        "change_id": "1" * 32,
        "expected_revision": None,
        "principal_id": "declared-principal",
        "operation": CREATE,
        "request_sha256": sha(b"declared-create-envelope"),
        "retry_key_sha256": sha(b"declared-retry-key"),
        "desired_generation": 1,
        "head_revision": 1,
        "import_receipt_sha256": sha(b"declared-import"),
        "base_configuration_digest": sha(inputs["raw_payload"]),
        "intent_bytes": inputs["raw_intent"],
        "payload_bytes": inputs["raw_payload"],
        "created_at": "2026-12-10T03:00:00.000001Z",
        "updated_at": "2026-12-10T03:00:00.000001Z",
        "schema": inputs["schema"],
    }


def metadata_for(arguments):
    prior = arguments["expected_revision"]
    result = {
        name: copy.deepcopy(arguments[name])
        for name in (
            "scope",
            "change_id",
            "principal_id",
            "operation",
            "request_sha256",
            "retry_key_sha256",
            "desired_generation",
            "head_revision",
            "import_receipt_sha256",
            "base_configuration_digest",
            "created_at",
            "updated_at",
        )
    }
    result.update(
        version=1,
        revision=1 if prior is None else prior + 1,
        prior_revision=prior,
        candidate_digest=sha(arguments["intent_bytes"]),
        configuration_digest=sha(arguments["payload_bytes"]),
        status="draft",
        review_request_ref=None,
    )
    raw = canonical_json(result)
    return storage._DraftMetadata(raw, sha(raw))


@pytest.fixture
def arguments():
    return declared_arguments()


def observed(arguments, metadata=None):
    return storage._result(
        metadata or metadata_for(arguments),
        arguments["intent_bytes"],
        arguments["payload_bytes"],
        arguments["schema"],
    )


def test_exact_bytes_projection_detachment_and_serialization_refusal(arguments):
    result = observed(arguments)
    record = strict_json(result.record_bytes, max_bytes=storage.RECORD_BYTES)
    assert result.intent_bytes == arguments["intent_bytes"]
    assert result.payload_bytes == arguments["payload_bytes"]
    assert canonical_json(record["candidate"]) == result.intent_bytes
    assert record["candidate_digest"] == sha(result.intent_bytes)
    assert record["configuration_digest"] == sha(result.payload_bytes)
    assert record["status"] == "draft" and record["review_request_ref"] is None
    assert result.qualified_for_runtime is False and len(result.record_bytes) <= 2097152
    value = result.metadata.document
    value["scope"]["tenant_id"] = "changed"
    assert result.metadata.document["scope"] == arguments["scope"]
    head = storage._DraftHead(
        arguments["scope"], arguments["change_id"], 1, arguments["created_at"]
    )
    arguments["scope"]["tenant_id"] = "changed"
    assert head.scope["tenant_id"] != "changed"
    with pytest.raises(TypeError):
        head.scope["tenant_id"] = "changed"
    for item in (head, result.metadata, result):
        assert "redacted" in repr(item) and "declared-principal" not in repr(item)
        with pytest.raises(TypeError):
            pickle.dumps(item)
        with pytest.raises(TypeError):
            json.dumps(item)
    with pytest.raises(FrozenInstanceError):
        result.record_bytes = b"changed"


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", True),
        ("revision", True),
        ("desired_generation", True),
        ("head_revision", True),
        ("revision", 0),
        ("revision", 2**53),
        ("prior_revision", 1),
        ("operation", REVISE),
        ("status", "validated"),
        ("review_request_ref", "forbidden"),
        ("principal_id", ""),
        ("retry_key_sha256", "A" * 64),
        ("request_sha256", "not-a-hash"),
        ("created_at", "2026-02-30T00:00:00.000000Z"),
        ("updated_at", "2026-12-10T03:00:00Z"),
    ],
)
def test_closed_metadata_rejects_substitution(arguments, field, value):
    document = metadata_for(arguments).document
    document[field] = value
    # Deliver oversized integers to the storage parser instead of rejecting them
    # in the fixture's canonical encoder before the product is called.
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    with pytest.raises(
        storage.ConfigurationChangeStorageError, match="^configuration_change_storage$"
    ):
        observed(arguments, storage._DraftMetadata(raw, sha(raw)))


@pytest.mark.parametrize(
    "fault", ["extra", "missing", "scope_extra", "wrong_hash", "noncanonical", "oversize"]
)
def test_metadata_canonical_shape_and_bounds(arguments, fault):
    document = metadata_for(arguments).document
    if fault == "extra":
        document["payload"] = "not-retained-here"
    elif fault == "missing":
        document.pop("request_sha256")
    elif fault == "scope_extra":
        document["scope"]["authority"] = True
    raw = canonical_json(document)
    if fault == "noncanonical":
        raw += b" "
    elif fault == "oversize":
        raw = b" " * (METADATA_BYTES + 1)
    with pytest.raises(storage.ConfigurationChangeStorageError):
        _ = storage._DraftMetadata(raw, "0" * 64 if fault == "wrong_hash" else sha(raw)).document


def test_revision_time_is_fresh_input_without_monotonic_or_clamp_rule(arguments):
    arguments.update(
        expected_revision=1, operation=REVISE, updated_at="2026-12-09T23:59:00.000000Z"
    )
    result = observed(arguments)
    assert result.metadata.document["prior_revision"] == 1
    assert result.metadata.document["updated_at"] == arguments["updated_at"]


@pytest.mark.parametrize("field", ["intent_bytes", "payload_bytes"])
@pytest.mark.parametrize(
    "fault", ["empty", "oversize", "noncanonical", "wrong_digest", "invalid_schema"]
)
def test_each_protected_family_is_canonical_bounded_schema_valid_and_hash_bound(
    arguments, field, fault
):
    metadata = metadata_for(arguments)
    if fault == "empty":
        arguments[field] = b""
    elif fault == "oversize":
        arguments[field] = b" " * (MAX_BYTES + 1)
    elif fault == "noncanonical":
        arguments[field] += b" "
    elif fault == "wrong_digest":
        document = metadata.document
        document["candidate_digest" if field == "intent_bytes" else "configuration_digest"] = (
            "0" * 64
        )
        raw = canonical_json(document)
        metadata = storage._DraftMetadata(raw, sha(raw))
    else:
        arguments[field] = canonical_json({"invalid": "declared"})
    if fault != "wrong_digest":
        metadata = metadata_for(arguments)
    with pytest.raises(storage.ConfigurationChangeStorageError):
        observed(arguments, metadata)


@pytest.mark.parametrize(
    "key", ["tenant_id", "application_project_id", "environment_id", "deployment_id"]
)
def test_scope_is_not_restricted_to_lifecycle_128_character_ids(arguments, key):
    scope = dict(arguments["scope"], **{key: "é" * 512})
    head = storage._DraftHead(scope, "lookup-id", 1, arguments["created_at"])
    assert head.scope[key] == scope[key]
    for invalid in ("", "x" * 513, "x\x00", "\ud800"):
        with pytest.raises(storage.ConfigurationChangeStorageError):
            storage._DraftHead({**scope, key: invalid}, "lookup-id", 1, arguments["created_at"])


def test_database_reads_require_existing_transaction(arguments):
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
    with pytest.raises(storage.ConfigurationChangeStorageError):
        storage._read_head(connection, scope=arguments["scope"], change_id=arguments["change_id"])


def test_metadata_lookup_does_not_select_protected_payloads(arguments):
    metadata = metadata_for(arguments)
    document = metadata.document
    columns = {
        **document,
        **document["scope"],
        "metadata": document,
        "metadata_bytes": metadata.metadata_bytes,
        "metadata_sha256": metadata.metadata_sha256,
    }

    class Connection:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def execute(self, query, parameters):
            statement = query.as_string()
            assert '"intent_bytes"' not in statement and '"payload_bytes"' not in statement
            assert parameters[-1] == 1
            return SimpleNamespace(
                fetchone=lambda: tuple(columns[name] for name in storage._META_COLUMNS)
            )

    retained = storage._read_metadata(
        Connection(), scope=arguments["scope"], change_id=arguments["change_id"], revision=1
    )
    assert retained == metadata
