"""SQL-component storage over declared imports, not authenticated producer proof.

Identity setup uses the existing product fixture. The import rows below are
explicit component declarations; genuine signed import/lifecycle proof belongs
to the original-owner integration tests. No receipt/auth authority is inferred.
"""

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from starlette.exceptions import HTTPException
from tests.integration.backend import test_credential_connections as connections
from tests.unit.test_configuration_change_storage import declared_arguments, sha

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import identifier
from ai_support.native_profiles import change_storage as storage
from ai_support.native_profiles.change_migration import HEAD, HISTORY, REVISE

pytestmark = pytest.mark.local_network
database = connections.database
protocol = connections.protocol


@pytest.fixture
def arguments(protocol):
    value = declared_arguments()
    profile = strict_json(value["payload_bytes"])
    profile["metadata"]["name"] = "storage-" + identifier()
    value["payload_bytes"] = canonical_json(profile)
    value["scope"].update(
        tenant_id=protocol.tenant,
        application_project_id=protocol.project,
        deployment_id=profile["metadata"]["name"],
    )
    intent = strict_json(value["intent_bytes"])
    intent["application_project_id"] = protocol.project
    value.update(
        change_id=identifier(),
        principal_id=protocol.session["principal_id"],
        intent_bytes=canonical_json(intent),
        base_configuration_digest=sha(value["payload_bytes"]),
    )
    desired = {
        "generation": 1,
        "repository_binding_id": intent["repository_binding_id"],
        "environment_id": value["scope"]["environment_id"],
        "commit_sha": intent["base_commit_sha"],
        "configuration_digest": value["base_configuration_digest"],
        "review_evidence_id": "declared-component-review",
    }
    record = canonical_json(
        {
            "schema_version": 1,
            "deployment_id": value["scope"]["deployment_id"],
            "environment_id": value["scope"]["environment_id"],
            "desired_revision": desired,
            "release_manifest_digest": intent["release_manifest_digest"],
        }
    )
    value["import_receipt_sha256"] = sha(record)
    with protocol.database.connect() as db:
        db.execute(
            "INSERT INTO aep.configuration_publication_imports "
            "(deployment_id,environment_id,record,record_sha256,generation,operation_id,request_sha256,configuration_digest,original_inputs,original_inputs_sha256) "
            "VALUES (%s,%s,%s,%s,1,%s,%s,%s,%s,%s)",
            (
                value["scope"]["deployment_id"],
                value["scope"]["environment_id"],
                record,
                sha(record),
                identifier(),
                sha(b"declared-import-request"),
                value["base_configuration_digest"],
                b"{}",
                sha(b"{}"),
            ),
        )
    return value


def save(protocol, arguments):
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        storage._lock_head(db, scope=arguments["scope"], change_id=arguments["change_id"])
        return storage._store_revision(db, **arguments)


def rows(protocol, arguments):
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        return db.execute(
            "SELECT revision FROM aep." + HISTORY + " WHERE change_id=%s ORDER BY revision",
            (arguments["change_id"],),
        ).fetchall()


def successor(arguments):
    return {
        **arguments,
        "expected_revision": 1,
        "operation": REVISE,
        "request_sha256": sha(b"declared-revise-envelope"),
        "retry_key_sha256": sha(b"declared-revise-key"),
        "updated_at": "2026-12-09T23:59:00.000001Z",
    }


def test_roundtrip_head_cas_and_immutable_history(protocol, arguments):
    first = save(protocol, arguments)
    second = save(protocol, successor(arguments))
    assert second.metadata.document["revision"] == 2
    assert second.metadata.document["created_at"] == first.metadata.document["created_at"]
    assert second.metadata.document["updated_at"] == successor(arguments)["updated_at"]
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        assert (
            storage._read_head(
                db, scope=arguments["scope"], change_id=arguments["change_id"]
            ).revision
            == 2
        )
        for revision, expected in ((1, first), (2, second)):
            metadata = storage._read_metadata(
                db, scope=arguments["scope"], change_id=arguments["change_id"], revision=revision
            )
            result = storage._hydrate_revision(
                db,
                scope=arguments["scope"],
                change_id=arguments["change_id"],
                revision=revision,
                expected_metadata_sha256=metadata.metadata_sha256,
                schema=arguments["schema"],
            )
            assert result == expected and result.qualified_for_runtime is False
    with pytest.raises(HTTPException) as error:
        save(protocol, successor(arguments))
    assert error.value.status_code == 409 and rows(protocol, arguments) == [(1,), (2,)]


def test_metadata_fence_and_scope_refuse_before_hydrated_result(protocol, arguments):
    save(protocol, arguments)
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        foreign = {**arguments["scope"], "environment_id": "different"}
        assert storage._read_head(db, scope=foreign, change_id=arguments["change_id"]) is None
        assert (
            storage._read_metadata(db, scope=foreign, change_id=arguments["change_id"], revision=1)
            is None
        )
        with pytest.raises(storage.ConfigurationChangeStorageError):
            storage._hydrate_revision(
                db,
                scope=arguments["scope"],
                change_id=arguments["change_id"],
                revision=1,
                expected_metadata_sha256="0" * 64,
                schema=arguments["schema"],
            )
        with pytest.raises(HTTPException) as error:
            storage._hydrate_revision(
                db,
                scope=foreign,
                change_id=arguments["change_id"],
                revision=1,
                expected_metadata_sha256="0" * 64,
                schema=arguments["schema"],
            )
        assert error.value.status_code == 404


def test_one_exact_revision_wins_concurrent_cas(protocol, arguments):
    save(protocol, arguments)

    def attempt():
        try:
            return save(protocol, successor(arguments)).metadata.document["revision"]
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(attempt) for _ in range(2)]
        assert sorted(future.result(timeout=15) for future in results) == [2, 409]
    assert rows(protocol, arguments) == [(1,), (2,)]


def test_caller_rollback_removes_both_revision_and_head(protocol, arguments):
    with (
        pytest.raises(RuntimeError, match="declared before commit"),
        protocol.database.connect() as db,
    ):
        connections.scoped(db, protocol)
        storage._store_revision(db, **arguments)
        raise RuntimeError("declared before commit")
    assert rows(protocol, arguments) == []
    with protocol.database.connect() as db:
        connections.scoped(db, protocol)
        assert (
            storage._read_head(db, scope=arguments["scope"], change_id=arguments["change_id"])
            is None
        )


@pytest.mark.parametrize(
    "field",
    [
        "import_receipt_sha256",
        "base_configuration_digest",
        "repository_binding_id",
        "base_commit_sha",
        "release_manifest_digest",
    ],
)
def test_import_and_intent_lineage_substitution_refuses_atomically(protocol, arguments, field):
    if field in {"import_receipt_sha256", "base_configuration_digest"}:
        arguments[field] = "f" * 64
    else:
        intent = strict_json(arguments["intent_bytes"])
        intent[field] = (
            "foreign"
            if field == "repository_binding_id"
            else "f" * (40 if field == "base_commit_sha" else 64)
        )
        arguments["intent_bytes"] = canonical_json(intent)
    with pytest.raises(
        storage.ConfigurationChangeStorageError, match="^configuration_change_storage$"
    ):
        save(protocol, arguments)
    assert rows(protocol, arguments) == []


@pytest.mark.parametrize("table", [HEAD, HISTORY])
@pytest.mark.parametrize("action", ["update", "delete", "truncate"])
def test_history_and_ownership_cannot_be_rewritten(protocol, arguments, table, action):
    save(protocol, arguments)
    statement = {
        "update": "UPDATE aep." + table + " SET environment_id='foreign' WHERE change_id=%s",
        "delete": "DELETE FROM aep." + table + " WHERE change_id=%s",
        "truncate": "TRUNCATE aep." + table + " CASCADE",
    }[action]
    with pytest.raises(psycopg.Error), protocol.database.connect() as db:
        connections.scoped(db, protocol)
        db.execute(statement, () if action == "truncate" else (arguments["change_id"],))
    assert rows(protocol, arguments) == [(1,)]


@pytest.mark.parametrize("table", [HEAD, HISTORY])
def test_runtime_cannot_read_any_protected_column(protocol, arguments, table):
    save(protocol, arguments)
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        protocol.database.connect(runtime=True) as db,
    ):
        connections.scoped(db, protocol)
        db.execute("SELECT * FROM aep." + table)
    with protocol.database.connect() as db:
        runtime = protocol.database.bindings["application"]["runtime_role"]
        assert db.execute(
            "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
            (runtime, "aep." + table),
        ).fetchone() == (False,)
