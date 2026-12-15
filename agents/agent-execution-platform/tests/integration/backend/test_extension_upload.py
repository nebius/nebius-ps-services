"""Native TLS API, PostgreSQL and versioned S3 quarantine trials.

Identity and object-store setup are fixtures. No fixture creates upload records
or performs the API's PUT. Archive contents remain inert and unvalidated.
"""

import hashlib
import io
import secrets
import zipfile
from dataclasses import asdict, replace

import pytest
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.extensions.upload_types import MAX_BYTES

pytestmark = pytest.mark.local_network


def archive():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as result:
        result.writestr(
            zipfile.ZipInfo("../inert-unvalidated.txt", date_time=(2000, 1, 1, 0, 0, 0)),
            "This must never be extracted by upload.",
        )
    return stream.getvalue()


@pytest.fixture
def native(objects, record_testsuite_property):
    binding, observer, _ = objects
    binding = replace(binding, namespace=binding.namespace + "/extension-" + secrets.token_hex(8))
    config = {
        "profile": "inert-zip-v1",
        "object_store": asdict(binding),
        "max_bytes": MAX_BYTES * 2,
        "max_objects": 2,
        "max_transfers": 2,
    }
    with (
        fixture.DatabaseFixture() as database,
        fixture.ProtocolFixture(
            database, extension_upload_settings={"extension_quarantine": config}
        ) as protocol,
    ):
        assert protocol.login()[0].status_code == 303
        session = protocol.client.get("/v1/session").json()
        response = protocol.client.post(
            f"/v1/tenants/{protocol.tenant}/projects",
            json={"display_name": "Extension quarantine"},
            headers=protocol.headers(session),
        )
        assert response.status_code == 202
        protocol.project = response.json()["application_project_id"]
        protocol.session = protocol.client.get(
            "/v1/session", params={"application_project_id": protocol.project}
        ).json()
        protocol.base = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/tools/uploads"
        protocol.config = config
        record_testsuite_property("extension_api_pid", protocol.server.pid)
        record_testsuite_property("extension_fixture_directory", str(database.directory))
        record_testsuite_property("extension_database_container", database.container_id)
        for volume in database.volume_ids:
            record_testsuite_property("extension_database_volume", volume)
        yield protocol, database, binding, observer


def send(protocol, body, *, key=None, path=None, session=None):
    return protocol.client.post(
        path or protocol.base,
        content=body,
        headers={
            **protocol.headers(session or protocol.session, key=key),
            "Content-Type": "application/zip",
        },
    )


def rows(database, protocol):
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        return db.execute(
            "SELECT artifact_id,put_state,writer_settled,gc_state,charged,receipt FROM aep.extension_uploads ORDER BY created_at"
        ).fetchall()


def pool(database):
    with database.connect() as db:
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        return db.execute(
            "SELECT objects,bytes,transfers FROM aep.extension_quarantine_pool"
        ).fetchone()


def versions(observer, binding):
    result = observer.list_object_versions(
        Bucket=binding.bucket, Prefix=binding.namespace + "/extensions/"
    )
    assert not result.get("IsTruncated")
    assert not result.get("DeleteMarkers")
    return result.get("Versions", [])


def test_native_receipt_custody_retry_and_wrong_bytes(native):
    check_receipt_custody_retry_and_wrong_bytes(*native)


def check_receipt_custody_retry_and_wrong_bytes(protocol, database, binding, observer):
    content, key = archive(), secrets.token_hex(16)
    result = send(protocol, content, key=key)
    assert result.status_code == 201, result.text
    receipt = result.json()
    assert set(receipt) == {
        "artifact_id",
        "tenant_id",
        "application_project_id",
        "sha256",
        "size_bytes",
        "expires_at",
    }
    assert receipt["sha256"] == hashlib.sha256(content).hexdigest()
    assert receipt["size_bytes"] == len(content)
    assert receipt["application_project_id"] == protocol.project
    assert "location" not in result.headers
    assert result.headers["Idempotency-Key-Expires-At"] == receipt["expires_at"]
    stored = versions(observer, binding)
    assert len(stored) == 1
    data = observer.get_object(
        Bucket=binding.bucket, Key=stored[0]["Key"], VersionId=stored[0]["VersionId"]
    )
    try:
        assert data["Body"].read() == content
        assert data["ContentType"] == "application/zip"
    finally:
        data["Body"].close()
    retried = send(protocol, iter((content[:7], content[7:])), key=key)
    assert retried.status_code == 201, retried.text
    assert retried.json() == receipt
    assert (
        retried.headers["Idempotency-Key-Expires-At"]
        == result.headers["Idempotency-Key-Expires-At"]
    )
    assert send(protocol, content + b"different", key=key).status_code == 409
    assert versions(observer, binding) == stored
    assert rows(database, protocol) == [
        (receipt["artifact_id"], "stored", True, "retained", True, receipt)
    ]
    assert pool(database) == (1, MAX_BYTES, 0)


def test_project_and_foundation_share_global_capacity(native):
    protocol, database, binding, observer = native
    assert send(protocol, archive()).status_code == 201
    # Explicit governance grant is fixture setup, not an upload side effect.
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.role_assignments "
            "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
            "VALUES (%s,'foundation-upload-fixture',%s,'tenant-administrator',NULL,1)",
            (protocol.tenant, protocol.group),
        )
    governance = protocol.client.get("/v1/session").json()
    foundation = f"/v1/tenants/{protocol.tenant}/foundation/uploads"
    second = send(protocol, archive(), path=foundation, session=governance)
    assert second.status_code == 201, second.text
    assert second.json()["application_project_id"] is None
    read = []

    def body():
        read.append(True)
        yield archive()

    # The server rejects before receiving body; the HTTP client may proactively
    # send its iterable, so only server DB and S3 observations establish effects.
    denied = send(protocol, body())
    assert denied.status_code == 429
    assert pool(database) == (2, MAX_BYTES * 2, 0)
    assert len(versions(observer, binding)) == 2


def test_wrong_scope_and_headers_create_no_quarantine(native):
    protocol, database, binding, observer = native
    wrong = protocol.base.replace(protocol.tenant, protocol.other_tenant)
    assert send(protocol, archive(), path=wrong).status_code == 404
    response = protocol.client.post(
        protocol.base, content=b"x", headers=protocol.headers(protocol.session)
    )
    assert response.status_code == 415
    assert rows(database, protocol) == []
    assert versions(observer, binding) == []


def test_no_body_failure_releases_charge_and_retains_tombstone(native):
    protocol, database, binding, observer = native
    key = secrets.token_hex(16)
    response = send(protocol, iter(()), key=key)
    assert response.status_code == 422
    assert rows(database, protocol)[0][1:5] == ("failed", True, "deleted", False)
    assert pool(database) == (0, 0, 0)
    assert send(protocol, archive(), key=key).status_code == 410
    assert versions(observer, binding) == []


def setup_project(protocol):
    assert protocol.login()[0].status_code == 303
    session = protocol.client.get("/v1/session").json()
    response = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Independent quarantine owner"},
        headers=protocol.headers(session),
    )
    assert response.status_code == 202
    protocol.project = response.json()["application_project_id"]
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    protocol.base = f"/v1/tenants/{protocol.tenant}/projects/{protocol.project}/tools/uploads"


def test_two_api_owners_compete_for_last_global_slot(native, record_testsuite_property):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    first, database, binding, observer = native
    assert send(first, archive()).status_code == 201
    with fixture.ProtocolFixture(
        database, extension_upload_settings={"extension_quarantine": first.config}
    ) as second:
        setup_project(second)
        record_testsuite_property("extension_api_pid", second.server.pid)
        record_testsuite_property("extension_protocol_directory", str(second.directory))
        barrier = threading.Barrier(2, timeout=5)

        def upload(protocol):
            barrier.wait()
            return send(protocol, archive()).status_code

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(upload, (first, second)))
        assert sorted(results) == [201, 429]
        assert pool(database) == (2, MAX_BYTES * 2, 0)
        assert len(versions(observer, binding)) == 2


@pytest.mark.parametrize("change", ["limit", "alias"])
def test_restarted_owner_cannot_change_pool_identity_or_capacity(
    native, change, record_testsuite_property
):
    import copy

    first, database, binding, observer = native
    assert send(first, archive()).status_code == 201
    changed = copy.deepcopy(first.config)
    if change == "limit":
        changed["max_objects"] += 1
    else:
        changed["object_store"]["storage_binding_id"] += "-alias"
    with fixture.ProtocolFixture(
        database, extension_upload_settings={"extension_quarantine": changed}
    ) as second:
        setup_project(second)
        record_testsuite_property("extension_api_pid", second.server.pid)
        record_testsuite_property("extension_protocol_directory", str(second.directory))
        response = send(second, archive())
        assert response.status_code == 503
        assert rows(database, second) == []
        assert pool(database) == (1, MAX_BYTES, 0)
        assert len(versions(observer, binding)) == 1


def test_logout_midstream_releases_no_send_charge_and_owned_spool(native):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    protocol, database, binding, observer = native
    proceed = threading.Event()

    def body():
        yield b"inert"
        if not proceed.wait(10):
            raise AssertionError("Test stream was not released")
        yield b"-archive"

    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(send, protocol, body())
        spool = None
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                attempts = database.observe(
                    "SELECT spool FROM aep.extension_upload_attempts WHERE tenant_id=%s",
                    (protocol.tenant,),
                )
                if attempts and attempts[0][0] is not None:
                    spool = attempts[0][0]
                    break
                time.sleep(0.02)
            assert spool is not None
            assert (
                protocol.client.post(
                    "/auth/logout", headers=protocol.headers(protocol.session), timeout=3
                ).status_code
                == 303
            )
        finally:
            proceed.set()
        assert pending.result(timeout=5).status_code == 401
    assert pool(database) == (0, 0, 0)
    assert rows(database, protocol)[0][1:5] == ("failed", True, "deleted", False)
    assert versions(observer, binding) == []
    assert all(not Path(spool[field]).exists() for field in ("file", "directory"))


def test_lost_put_observation_recovers_without_resend_but_retains_writer_fence(native, monkeypatch):
    """The PUT/GET are real; discarding its response is a declared adapter fault."""
    from datetime import timedelta

    from tests.fixtures.extension_upload_http import controlled_http

    from ai_support.extensions import upload_store
    from ai_support.extensions.upload_custody import ExtensionCustody
    from ai_support.extensions.upload_types import Observation

    original, database, binding, observer = native

    class LostReply(ExtensionCustody):
        puts = 0

        def run(self, operation, *args, **kwargs):
            result = super().run(operation, *args, **kwargs)
            if operation == "put":
                self.puts += 1
                assert result.version is not None and result.local_quiescent
                return Observation(local_quiescent=True)
            return result

    storage = LostReply(binding)
    with controlled_http(original, monkeypatch, storage) as protocol:
        key = secrets.token_hex(16)
        result = send(protocol, archive(), key=key)
        assert result.status_code == 201, result.text
        assert storage.puts == 1
        assert rows(database, original)[0][1:5] == ("stored", False, "retained", True)
        assert send(protocol, archive(), key=key).json() == result.json()
        assert storage.puts == 1
        cutoff = upload_store.collection_cutoff
        monkeypatch.setattr(
            upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
        )
        assert send(protocol, archive()).status_code == 201
        assert send(protocol, archive()).status_code == 429
        assert pool(database) == (2, MAX_BYTES * 2, 0)
        assert len(versions(observer, binding)) == 2
        assert all(row[2:5] == (False, "retained", True) for row in rows(database, original))


def test_collector_clock_eligibility_deletes_exact_version_and_releases_once(native, monkeypatch):
    """Only collection cutoff advances; this is not a 24-hour elapsed-time test."""
    from datetime import timedelta

    from tests.fixtures.extension_upload_http import controlled_http

    from ai_support.extensions import upload_store
    from ai_support.extensions.upload_custody import ExtensionCustody

    original, database, binding, observer = native
    storage = ExtensionCustody(binding)
    with controlled_http(original, monkeypatch, storage) as protocol:
        key = secrets.token_hex(16)
        first = send(protocol, archive(), key=key)
        assert first.status_code == 201
        first_version = versions(observer, binding)[0]
        cutoff = upload_store.collection_cutoff
        monkeypatch.setattr(
            upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
        )
        second = send(protocol, archive())
        assert second.status_code == 201, second.text
        stored = versions(observer, binding)
        assert len(stored) == 1 and stored[0]["Key"] != first_version["Key"]
        assert pool(database) == (1, MAX_BYTES, 0)
        assert rows(database, original)[0][2:5] == (True, "deleted", False)
        # Historical content still determines conflict before expired identity.
        assert send(protocol, archive() + b"different", key=key).status_code == 409
        expired = send(protocol, archive(), key=key)
        assert expired.status_code == 410, expired.text
        assert pool(database) == (0, 0, 0)
        assert versions(observer, binding) == []


def test_unknown_write_with_no_observed_object_retains_capacity_after_expiry(native, monkeypatch):
    """Declared ambiguous adapter outcome; object absence never settles a writer."""
    from datetime import timedelta

    from tests.fixtures.extension_upload_http import controlled_http

    from ai_support.extensions import upload_store
    from ai_support.extensions.upload_custody import ExtensionCustody
    from ai_support.extensions.upload_types import Observation

    original, database, binding, observer = native

    class UnknownWriter(ExtensionCustody):
        calls = []

        def run(self, operation, *_args, **_kwargs):
            self.calls.append(operation)
            return Observation(local_quiescent=True)

    storage = UnknownWriter(binding)
    with controlled_http(original, monkeypatch, storage) as protocol:
        key = secrets.token_hex(16)
        assert send(protocol, archive(), key=key).status_code == 503
        assert send(protocol, archive(), key=key).status_code == 503
        assert storage.calls.count("put") == 1
        cutoff = upload_store.collection_cutoff
        monkeypatch.setattr(
            upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
        )
        assert send(protocol, archive()).status_code == 503
        assert send(protocol, archive()).status_code == 429
        assert "delete" not in storage.calls
        assert versions(observer, binding) == []
        assert pool(database) == (2, MAX_BYTES * 2, 0)
        assert all(
            row[1:5] == ("dispatched", False, "retained", True) for row in rows(database, original)
        )


def test_reference_fence_preserves_original_and_rejects_retired_consumption(native, monkeypatch):
    """The actual inert installation owns retention; cutoff advance is a fixture."""
    from datetime import timedelta

    from psycopg.errors import CheckViolation
    from tests.fixtures.extension_upload_http import controlled_http
    from tests.integration.backend.test_extension_installation import candidate, mutate

    from ai_support.extensions import upload_store
    from ai_support.extensions.upload_custody import ExtensionCustody

    original, database, binding, observer = native
    storage = ExtensionCustody(binding)
    with controlled_http(original, monkeypatch, storage) as protocol:
        first = send(protocol, archive()).json()
        admitted = mutate(
            protocol, protocol.base.removesuffix("/uploads"), candidate(protocol, first, archive())
        )
        assert admitted.status_code == 201, admitted.text
        second = send(protocol, archive()).json()
        cutoff = upload_store.collection_cutoff
        monkeypatch.setattr(
            upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
        )
        assert send(protocol, archive()).status_code == 201
        record = {row[0]: row for row in rows(database, original)}
        assert record[first["artifact_id"]][2:5] == (True, "retained", True)
        assert record[second["artifact_id"]][2:5] == (True, "deleted", False)
        assert len(versions(observer, binding)) == 2
        assert pool(database) == (2, MAX_BYTES * 2, 0)
        retired = candidate(protocol, second, archive(), scope_revision=1)
        assert mutate(protocol, protocol.base.removesuffix("/uploads"), retired).status_code == 410
        with pytest.raises(CheckViolation), database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
            db.execute(
                "UPDATE aep.extension_uploads SET referenced=true WHERE tenant_id=%s AND artifact_id=%s",
                (protocol.tenant, second["artifact_id"]),
            )


def test_runtime_cannot_reset_global_capacity_independently(native):
    from psycopg.errors import InsufficientPrivilege

    protocol, database, _binding, _observer = native
    assert send(protocol, archive()).status_code == 201
    with pytest.raises(InsufficientPrivilege), database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        db.execute("UPDATE aep.extension_quarantine_pool SET objects=0,bytes=0,transfers=0")
    assert pool(database) == (1, MAX_BYTES, 0)


@pytest.mark.parametrize("other_project", [None, "other"])
def test_attempt_requires_exact_parent_project_including_foundation(native, other_project):
    from psycopg.errors import ForeignKeyViolation

    protocol, database, _binding, _observer = native
    first = send(protocol, archive())
    assert first.status_code == 201
    if other_project is not None:
        session = protocol.client.get("/v1/session").json()
        response = protocol.client.post(
            f"/v1/tenants/{protocol.tenant}/projects",
            json={"display_name": "Other scope"},
            headers=protocol.headers(session),
        )
        assert response.status_code == 202
        other_project = response.json()["application_project_id"]
    with pytest.raises(ForeignKeyViolation), database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (other_project or "",))
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        db.execute(
            "INSERT INTO aep.extension_upload_attempts "
            "(tenant_id,application_project_id,artifact_id,worker,purpose,created_at,deadline) "
            "VALUES (%s,%s,%s,%s,'retry',clock_timestamp(),clock_timestamp()+interval '10 seconds')",
            (protocol.tenant, other_project, first.json()["artifact_id"], secrets.token_hex(16)),
        )


def test_full_50_mib_body_and_larger_declared_body_bound(native):
    protocol, database, binding, observer = native
    content = b"z" * MAX_BYTES
    response = send(protocol, content)
    assert response.status_code == 201, response.text
    assert response.json()["size_bytes"] == MAX_BYTES
    assert response.json()["sha256"] == hashlib.sha256(content).hexdigest()
    assert send(protocol, content + b"z").status_code == 413
    assert len(versions(observer, binding)) == 1
    assert pool(database) == (1, MAX_BYTES, 0)


def test_suspended_bucket_refuses_put_and_releases_no_send_charge(native):
    protocol, database, binding, observer = native
    # Declared object-store precondition fixture, restored before fixture exit.
    observer.put_bucket_versioning(
        Bucket=binding.bucket, VersioningConfiguration={"Status": "Suspended"}
    )
    try:
        assert send(protocol, archive()).status_code == 503
        assert rows(database, protocol)[0][1:5] == ("failed", True, "deleted", False)
        assert pool(database) == (0, 0, 0)
        assert versions(observer, binding) == []
    finally:
        observer.put_bucket_versioning(
            Bucket=binding.bucket, VersioningConfiguration={"Status": "Enabled"}
        )


def test_runtime_cannot_release_retained_charge_while_attempt_remains_active(native):
    """An explicit SQL predecessor isolates the commit-time custody invariant."""
    from psycopg.errors import CheckViolation

    protocol, database, _binding, _observer = native
    # Initialize the protected pool through ordinary product admission, then
    # declare an additional active no-send predecessor for the SQL guard trial.
    assert send(protocol, archive()).status_code == 201
    artifact_id, worker = secrets.token_hex(16), secrets.token_hex(16)
    with database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        db.execute(
            "INSERT INTO aep.extension_uploads "
            "(tenant_id,application_project_id,artifact_id,principal_id,retry_key,created_at,expires_at) "
            "VALUES (%s,%s,%s,%s,%s,clock_timestamp(),clock_timestamp()+interval '24 hours')",
            (
                protocol.tenant,
                protocol.project,
                artifact_id,
                protocol.person,
                secrets.token_hex(16),
            ),
        )
        db.execute(
            "INSERT INTO aep.extension_upload_attempts "
            "(tenant_id,application_project_id,artifact_id,worker,purpose,created_at,deadline) "
            "VALUES (%s,%s,%s,%s,'upload',clock_timestamp(),clock_timestamp()+interval '10 seconds')",
            (protocol.tenant, protocol.project, artifact_id, worker),
        )
    with pytest.raises(CheckViolation), database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        db.execute(
            "UPDATE aep.extension_uploads SET charged=false,gc_state='deleted',writer_settled=true,put_state='failed' "
            "WHERE tenant_id=%s AND artifact_id=%s",
            (protocol.tenant, artifact_id),
        )
    assert pool(database) == (2, MAX_BYTES * 2, 1)
