"""Actual HTTP/SQL/versioned-S3 installation; setup supplies identity only."""

import copy
import hashlib
import secrets
from dataclasses import asdict, replace

import pytest
from psycopg.conninfo import make_conninfo
from tests.fixtures.extension_installation_http import (
    blocked_object_get,
    installation_http,
    installation_rows,
)
from tests.fixtures.installation_database import CommitReplyProxy, TLSDatabaseFixture
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.backend.test_extension_upload import native as native
from tests.integration.backend.test_extension_upload import objects as objects
from tests.integration.backend.test_extension_upload import pool, send, setup_project, versions
from tests.unit.test_extension_package_validation import FILES, archive, manifest

from ai_support.contracts import canonical_json
from ai_support.extensions.upload_types import MAX_BYTES

pytestmark = pytest.mark.local_network


@pytest.fixture
def native_tls(objects, record_testsuite_property):
    binding, observer, _ = objects
    binding = replace(
        binding, namespace=binding.namespace + "/installation-" + secrets.token_hex(8)
    )
    config = {
        "profile": "inert-zip-v1",
        "object_store": asdict(binding),
        "max_bytes": MAX_BYTES * 2,
        "max_objects": 2,
        "max_transfers": 2,
    }
    with (
        TLSDatabaseFixture() as database,
        fixture.ProtocolFixture(
            database, extension_upload_settings={"extension_quarantine": config}
        ) as protocol,
    ):
        setup_project(protocol)
        protocol.config = config
        record_testsuite_property("extension_api_pid", protocol.server.pid)
        record_testsuite_property("extension_database_container", database.container_id)
        yield protocol, database, binding, observer


def candidate(protocol, receipt, content, *, scope_revision=0):
    package = manifest(content)
    package["namespace"] = "project/" + protocol.project
    package["source"]["reference"] = receipt["artifact_id"]
    for component in package["components"]:
        component["artifact_id"] = receipt["artifact_id"]
    return {
        "source": copy.deepcopy(package["source"]),
        "kind": "skill",
        "access": {
            "eligible_role_ids": ["unverified-agent-role"],
            "execution_profile_id": "instruction-only-v1",
            "credential_connection_ids": [],
            "destination_binding_ids": [],
        },
        "expected_scope_revision": scope_revision,
        "external_manifest": package,
    }


def mutate(protocol, path, value, *, key=None):
    return protocol.client.post(
        path, json=value, headers=protocol.headers(protocol.session, key=key)
    )


def test_native_install_validate_retry_list_disable_remove(native):
    check_install_validate_retry_list_disable_remove(*native)


def check_install_validate_retry_list_disable_remove(protocol, database, binding, observer):
    base, content = protocol.base.removesuffix("/uploads"), archive()
    uploaded = send(protocol, content)
    assert uploaded.status_code == 201, uploaded.text
    before = versions(observer, binding)
    assert len(before) == 1
    scope = protocol.client.get(base + "/scope")
    assert scope.status_code == 200 and scope.json()["scope_revision"] == 0
    value = candidate(protocol, uploaded.json(), content)
    install_key = secrets.token_hex(16)
    admitted = mutate(protocol, base, value, key=install_key)
    assert admitted.status_code == 201, admitted.text
    initial = admitted.json()
    assert initial["state"] == "uploaded" and initial["revision"] == 1
    assert initial["scope_revision"] == 1 and initial["package_digest"] is None
    path = base + "/" + initial["installation_id"]
    assert admitted.headers["Location"] == path
    retry = mutate(protocol, base, value, key=install_key)
    assert retry.status_code == 201 and retry.json() == initial
    assert mutate(protocol, base, value).status_code == 409

    validate_key = secrets.token_hex(16)
    response = mutate(protocol, path + "/validate", {"expected_revision": 1}, key=validate_key)
    assert response.status_code == 202, (response.text, protocol.client.get(path).text)
    assert response.json()["state"] == "validating" and response.json()["revision"] == 2
    current = protocol.client.get(path)
    assert current.status_code == 200, current.text
    record = current.json()
    assert record["state"] == "validated" and record["revision"] == 3
    assert record["reason_code"] == "instruction_only_structure"
    assert (
        record["package_digest"]
        == hashlib.sha256(canonical_json(value["external_manifest"])).hexdigest()
    )
    assert record["source"]["digest"] == hashlib.sha256(content).hexdigest()
    assert record["bundle_digest"] is None and record["evidence_ids"] == []
    assert record["component_ids"] == ["all"]
    again = mutate(protocol, path + "/validate", {"expected_revision": 1}, key=validate_key)
    assert again.status_code == 202 and again.json() == response.json()
    assert (
        mutate(protocol, path + "/validate", {"expected_revision": 3}, key=validate_key).status_code
        == 409
    )
    listed = protocol.client.get(base)
    assert listed.status_code == 200, listed.text
    assert listed.json()["scope_revision"] == 3 and listed.json()["items"] == [record]

    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        assert db.execute(
            "SELECT artifact_version,manifest_digest FROM aep.extension_installation_heads"
        ).fetchall() == [(before[0]["VersionId"], record["package_digest"])]
        assert db.execute("SELECT referenced FROM aep.extension_uploads").fetchall() == [(True,)]
        assert db.execute("SELECT count(*) FROM aep.extension_validation_claims").fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM aep.extension_validation_observations"
        ).fetchone() == (1,)
        assert db.execute(
            "SELECT count(*) FROM aep.extension_upload_attempts WHERE NOT released"
        ).fetchone() == (0,)

    disabled = mutate(protocol, path + "/disable", {"expected_revision": 3})
    assert disabled.status_code == 202 and disabled.json()["state"] == "disabled", disabled.text
    removed = mutate(protocol, path + "/remove", {"expected_revision": 4})
    assert removed.status_code == 202 and removed.json()["state"] == "removed", removed.text
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        assert db.execute("SELECT referenced FROM aep.extension_uploads").fetchall() == [(False,)]
        assert db.execute(
            "SELECT released FROM aep.extension_installation_references"
        ).fetchall() == [(True,)]
        assert db.execute(
            "SELECT count(*) FROM aep.extension_installation_revisions"
        ).fetchone() == (5,)
    assert pool(database)[2] == 0
    assert versions(observer, binding) == before
    assert protocol.client.get(path).json()["state"] == "removed"


def installed(protocol, content, *, files=None, scope_revision=0):
    receipt = send(protocol, content)
    assert receipt.status_code == 201, receipt.text
    value = candidate(protocol, receipt.json(), content, scope_revision=scope_revision)
    if files is not None:
        package = manifest(content, files)
        package["namespace"] = value["external_manifest"]["namespace"]
        package["source"] = value["source"].copy()
        for component in package["components"]:
            component["artifact_id"] = receipt.json()["artifact_id"]
        value["external_manifest"] = package
    response = mutate(protocol, protocol.base.removesuffix("/uploads"), value)
    assert response.status_code == 201, response.text
    return response.headers["Location"], value


def test_native_validation_reads_retained_version_despite_newer_object(native):
    protocol, database, binding, observer = native
    path, _ = installed(protocol, archive())
    original = versions(observer, binding)[0]
    # Declared provider interference cannot satisfy the retained exact version.
    replacement = observer.put_object(Bucket=binding.bucket, Key=original["Key"], Body=b"not a ZIP")
    assert replacement["VersionId"] != original["VersionId"]
    result = mutate(protocol, path + "/validate", {"expected_revision": 1})
    assert result.status_code == 202, result.text
    assert protocol.client.get(path).json()["state"] == "validated"
    assert installation_rows(
        database, protocol, "SELECT artifact_version FROM aep.extension_installation_heads"
    ) == [(original["VersionId"],)]
    assert len(versions(observer, binding)) == 2


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("malformed", "extension_invalid_package"),
        ("oversized-file", "extension_invalid_package"),
        ("oversized-carrier", "extension_invalid_package"),
        ("secret", "extension_secret"),
        ("file-digest", "extension_invalid_package"),
    ],
)
def test_native_invalid_package_never_becomes_validated(native, fault, reason):
    protocol, database, _, _ = native
    files = dict(FILES)
    if fault == "oversized-file":
        files["alpha/notes.txt"] = b"x" * (1024 * 1024 + 1)
    elif fault == "secret":
        # Generated synthetic assignment, never a real credential.
        files["alpha/notes.txt"] = ("api_key=" + secrets.token_hex(24)).encode()
    content = (
        b"not a ZIP"
        if fault == "malformed"
        else b"x" * (8 * 1024 * 1024 + 1)
        if fault == "oversized-carrier"
        else archive(files)
    )
    if fault == "file-digest":
        files["alpha/notes.txt"] = b"substituted content"
    path, _ = installed(protocol, content, files=files)
    result = mutate(protocol, path + "/validate", {"expected_revision": 1})
    assert result.status_code == 202, result.text
    current = protocol.client.get(path).json()
    assert (current["state"], current["reason_code"], current["package_digest"]) == (
        "validation_failed",
        reason,
        None,
    )
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_validation_observations"
    ) == [(1,)]
    assert pool(database)[2] == 0


@pytest.mark.parametrize("fault,status", [("manifest", 422), ("source", 422), ("digest", 409)])
def test_native_installation_rejects_substituted_intent_before_reference(native, fault, status):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content)
    value = candidate(protocol, receipt.json(), content)
    if fault == "manifest":
        value["external_manifest"]["namespace"] = "project/foreign"
    elif fault == "source":
        value["source"]["reference"] = "f" * 32
    else:
        value["source"]["digest"] = "f" * 64
        value["external_manifest"]["source"]["digest"] = "f" * 64
        value["external_manifest"]["artifact_digest"] = "f" * 64
        value["external_manifest"]["components"][0]["artifact_digest"] = "f" * 64
    response = mutate(protocol, protocol.base.removesuffix("/uploads"), value)
    assert response.status_code == status, response.text
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_installation_references"
    ) == [(0,)]
    assert installation_rows(
        database, protocol, "SELECT referenced FROM aep.extension_uploads"
    ) == [(False,)]


def test_reference_limit_and_independent_removal(native):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content)
    base = protocol.base.removesuffix("/uploads")
    paths = []
    for revision in range(32):
        result = mutate(
            protocol, base, candidate(protocol, receipt.json(), content, scope_revision=revision)
        )
        assert result.status_code == 201, result.text
        paths.append(result.headers["Location"])
    denied = mutate(protocol, base, candidate(protocol, receipt.json(), content, scope_revision=32))
    assert denied.status_code == 429, denied.text
    assert mutate(protocol, paths[0] + "/remove", {"expected_revision": 1}).status_code == 202
    assert installation_rows(
        database, protocol, "SELECT referenced FROM aep.extension_uploads"
    ) == [(True,)]
    assert installation_rows(
        database,
        protocol,
        "SELECT count(*) FROM aep.extension_installation_references WHERE NOT released",
    ) == [(31,)]
    assert (
        mutate(
            protocol, base, candidate(protocol, receipt.json(), content, scope_revision=33)
        ).status_code
        == 201
    )
    assert mutate(protocol, paths[1] + "/validate", {"expected_revision": 1}).status_code == 202
    assert protocol.client.get(paths[1]).json()["state"] == "validated"


def test_current_permission_loss_after_real_inspection_cannot_publish_success(native, monkeypatch):
    protocol, database, _, _ = native
    path, _ = installed(protocol, archive())
    observations = []

    def configure(owner):
        inspect = owner.storage.inspect_package

        def revoke(*args, **kwargs):
            observation = inspect(*args, **kwargs)
            assert observation.summary is not None and observation.local_quiescent
            # Declared authority revocation after actual GET/parser completion.
            with database.connect() as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                    (protocol.tenant, protocol.project),
                )
            observations.append(observation)
            return observation

        owner.storage.inspect_package = revoke

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        response = mutate(controlled, path + "/validate", {"expected_revision": 1})
        assert response.status_code == 202, response.text
        assert len(observations) == 1
        assert installation_rows(
            database, protocol, "SELECT state,code FROM aep.extension_validation_observations"
        ) == [("policy_denied", "extension_permission_denied")]
        assert installation_rows(
            database,
            protocol,
            "SELECT record->>'state',record->'package_digest' FROM aep.extension_installation_revisions WHERE revision=3",
        ) == [("policy_denied", None)]
        assert pool(database)[2] == 0 and not controlled.owner.held


@pytest.mark.parametrize("phase", ["admit", "settle", "release"])
def test_actual_sql_commit_reply_loss_uses_exact_original_claim(native_tls, monkeypatch, phase):
    protocol, database, _, _ = native_tls
    path, _ = installed(protocol, archive())
    events = []
    # Frozen fault: actual PostgreSQL executes COMMIT; the TLS relay drops its
    # reply only for the selected transaction. No adapter fakes commit success.
    with CommitReplyProxy(database, operation="extension_" + phase) as proxy:

        def configure(owner):
            for name in ("observed_admission", "observed_terminal", "observed_release"):
                original = getattr(owner.store, name)

                def observed(*args, _name=name, _original=original, **kwargs):
                    result = _original(*args, **kwargs)
                    events.append(_name)
                    return result

                setattr(owner.store, name, observed)
            original_inspect = owner.storage.inspect_package

            def inspect(*args, **kwargs):
                if phase == "admit":
                    assert proxy.committed.is_set() and "observed_admission" in events
                events.append("inspect")
                return original_inspect(*args, **kwargs)

            owner.storage.inspect_package = inspect

        url = make_conninfo(database.runtime_urls["application_db"], port=proxy.port)
        with installation_http(
            protocol, monkeypatch, configure=configure, database_url=url
        ) as controlled:
            key = secrets.token_hex(16)
            result = mutate(controlled, path + "/validate", {"expected_revision": 1}, key=key)
            assert result.status_code == 202, result.text
            assert proxy.committed.is_set() and proxy.dropped == 1
            assert controlled.client.get(path).json()["state"] == "validated"
            retry = mutate(controlled, path + "/validate", {"expected_revision": 1}, key=key)
            assert retry.status_code == 202 and retry.json() == result.json()
            assert events.count("inspect") == 1
            expected = {
                "admit": "observed_admission",
                "settle": "observed_terminal",
                "release": "observed_release",
            }[phase]
            assert expected in events
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_validation_claims"
            ) == [(1,)]
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_validation_observations"
            ) == [(1,)]
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_installation_revisions"
            ) == [(3,)]
            assert pool(database)[2] == 0 and not controlled.owner.held


def test_initial_expiry_rejected_but_retained_candidate_still_validates(native, monkeypatch):
    """Short upload TTL is fixture configuration; PostgreSQL proves expiry."""
    import time

    from ai_support.extensions import upload_store

    protocol, database, _, _ = native
    monkeypatch.setattr(upload_store, "EXPIRY_SECONDS", 3)
    with installation_http(protocol, monkeypatch) as controlled:
        content = archive()
        receipt = send(controlled, content)
        assert receipt.status_code == 201, receipt.text
        value = candidate(controlled, receipt.json(), content)
        base = controlled.base.removesuffix("/uploads")
        result = mutate(controlled, base, value)
        assert result.status_code == 201, result.text
        path = result.headers["Location"]
        deadline = time.monotonic() + 10
        while installation_rows(
            database, controlled, "SELECT expires_at<=clock_timestamp() FROM aep.extension_uploads"
        ) != [(True,)]:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert mutate(controlled, base, dict(value, expected_scope_revision=1)).status_code == 410
        assert mutate(controlled, path + "/validate", {"expected_revision": 1}).status_code == 202
        assert controlled.client.get(path).json()["state"] == "validated"
        assert installation_rows(
            database, controlled, "SELECT count(*) FROM aep.extension_installation_references"
        ) == [(1,)]


def test_active_reader_blocks_competing_validation_remove_and_collection(native, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from ai_support.extensions import upload_store

    protocol, database, binding, observer = native
    content = archive()
    first, value = installed(protocol, content)
    second = mutate(
        protocol, protocol.base.removesuffix("/uploads"), dict(value, expected_scope_revision=1)
    )
    assert second.status_code == 201
    second_path = second.headers["Location"]
    entered, finish = threading.Event(), threading.Event()
    inspections = []

    def configure(owner):
        original = owner.storage.inspect_package

        def inspect(*args, **kwargs):
            inspections.append(kwargs["version"])
            observation = original(*args, **kwargs)
            entered.set()
            assert finish.wait(15)
            return observation

        owner.storage.inspect_package = inspect

    with (
        installation_http(protocol, monkeypatch, configure=configure) as controlled,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        future = workers.submit(mutate, controlled, first + "/validate", {"expected_revision": 1})
        try:
            assert entered.wait(10)
            assert pool(database)[2] == 1
            assert (
                mutate(controlled, second_path + "/validate", {"expected_revision": 1}).status_code
                == 409
            )
            assert (
                mutate(controlled, second_path + "/remove", {"expected_revision": 1}).status_code
                == 409
            )
            cutoff = upload_store.collection_cutoff
            monkeypatch.setattr(
                upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
            )
            # Collector is invoked by the second upload. Existing references and
            # the active reader retain the exact first object despite cutoff.
            assert send(controlled, content).status_code == 201
            assert len(versions(observer, binding)) == 2 and pool(database)[2] == 1
        finally:
            finish.set()
        assert future.result(timeout=10).status_code == 202
        assert len(inspections) == 1 and pool(database)[2] == 0
        assert (
            mutate(controlled, second_path + "/remove", {"expected_revision": 1}).status_code == 202
        )
        assert controlled.client.get(first).json()["state"] == "validated"


@pytest.mark.parametrize("observation_available", [True, False])
def test_repeated_real_release_commits_with_lost_replies_do_not_retain_manifests(
    native, monkeypatch, observation_available
):
    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content).json()
    releases = []

    def configure(owner):
        original = owner.store.release

        def release(*args, **kwargs):
            result = original(*args, **kwargs)
            assert result
            releases.append(True)
            raise OSError("Declared reply loss after actual committed release")

        owner.store.release = release
        if not observation_available:

            def unavailable(*_args):
                raise OSError("Declared independent observation outage")

            owner.store.observed_release = unavailable

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        for index in range(4):
            value = candidate(controlled, receipt, content, scope_revision=index * 3)
            admitted = mutate(controlled, controlled.base.removesuffix("/uploads"), value)
            assert admitted.status_code == 201, admitted.text
            result = mutate(
                controlled, admitted.headers["Location"] + "/validate", {"expected_revision": 1}
            )
            assert result.status_code == 202, result.text
            assert pool(database)[2] == 0 and not controlled.owner.held
        assert len(releases) == 4
        assert installation_rows(
            database,
            controlled,
            "SELECT count(*) FROM aep.extension_upload_attempts WHERE purpose='validate' AND released",
        ) == [(4,)]


@pytest.mark.parametrize("permission", ["read", "install", "manage"])
def test_current_project_permissions_are_independent(native, permission):
    from psycopg.types.json import Jsonb

    protocol, database, _, _ = native
    path, value = installed(protocol, archive())
    role_id = "extension-fixture-" + permission
    role = {
        "tenant_id": protocol.tenant,
        "role_id": role_id,
        "scope": "project",
        "revision": 1,
        "name": "One explicit permission",
        "kind": "custom",
        "permissions": ["project.tools." + permission],
    }
    # Declared current-authority setup, independent from candidate transitions.
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,record,page_key) VALUES (%s,%s,'project',1,%s,%s)",
            (protocol.tenant, role_id, Jsonb(role), hashlib.sha256(role_id.encode()).digest()),
        )
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
        db.execute(
            "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, role_id, protocol.group, role_id, protocol.project),
        )
    base = protocol.base.removesuffix("/uploads")
    assert protocol.client.get(base + "/scope").status_code == 200
    assert protocol.client.get(path).status_code == (200 if permission == "read" else 403)
    assert protocol.client.get(base).status_code == (200 if permission == "read" else 403)
    install = mutate(protocol, base, dict(value, expected_scope_revision=1))
    assert install.status_code == (201 if permission == "install" else 403), install.text
    validate = mutate(protocol, path + "/validate", {"expected_revision": 1})
    assert validate.status_code == (202 if permission == "install" else 403), validate.text
    remove = mutate(protocol, path + "/remove", {"expected_revision": 1})
    assert remove.status_code == (202 if permission == "manage" else 403), remove.text


def test_owned_failure_locks_tenant_before_shared_pool(native_tls):
    """Two actual runtime SQL connections reproduce the former inverse order.

    Authority is declared component fixture setup. Product claim, terminal and
    release methods own all installation state. Observed SQL blockers establish
    the interleaving; sleeps never substitute for observing the lock boundary.
    """
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from types import SimpleNamespace

    from starlette.requests import Request

    from ai_support.contracts import ContractRegistry
    from ai_support.db.transaction import tenant_transaction
    from ai_support.domain import Domain
    from ai_support.extensions.installation_store import InstallationStore
    from ai_support.extensions.upload_runtime import configure

    protocol, database, _, _ = native_tls
    path, _ = installed(protocol, archive())
    scope = (protocol.tenant, protocol.project)
    domain = Domain(None, ContractRegistry(), b"fixture" * 8, {}, "fixture")
    uploads = configure(protocol.config, domain, "https://example.invalid")
    store = InstallationStore(domain, "https://example.invalid", uploads.store.configuration)
    request = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("example.invalid", 443),
            "path": path + "/validate",
            "query_string": b"",
            "headers": [],
        }
    )

    @contextmanager
    def authority(*_args):
        with (
            database.connect(runtime=True) as db,
            tenant_transaction(
                db,
                tenant_id=scope[0],
                principal_id=protocol.session["principal_id"],
                application_project_id=scope[1],
            ),
        ):
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (scope[0],)
            )
            yield db, protocol.session, secrets.token_hex(16)

    store.authorized = authority
    ready, pids = threading.Event(), []

    @contextmanager
    def connection():
        with database.connect(runtime=True) as db:
            pids.append(db.info.backend_pid)
            ready.set()
            yield db

    domain.pool = SimpleNamespace(connection=connection)
    try:
        _, work = store.admit_validation(
            request, scope, path.rsplit("/", 1)[1], {"expected_revision": 1}, secrets.token_hex(16)
        )
        with ThreadPoolExecutor(max_workers=1) as workers:
            with authority() as (writer, _, _):
                writer.execute("SET LOCAL lock_timeout='3s'")
                future = workers.submit(store.settle_failure, scope, work, denied=True)
                assert ready.wait(5)
                deadline = time.monotonic() + 8
                while True:
                    waiting = database.observe(
                        "SELECT query,pg_blocking_pids(pid) FROM pg_stat_activity WHERE pid=%s",
                        (pids[0],),
                    )
                    if waiting and writer.info.backend_pid in waiting[0][1]:
                        assert "FOR KEY SHARE" in waiting[0][0]
                        break
                    assert time.monotonic() < deadline and not future.done()
                    time.sleep(0.01)
                # Wrong lock order makes this wait/deadlock against the reader.
                assert store.uploads.pool(writer)["transfers"] == 1
            assert future.result(timeout=8)["state"] == "policy_denied"
        assert store.release(scope, work, cleaned=True, quiescent=True)
        assert pool(database)[2] == 0
    finally:
        assert uploads.close()


def test_foundation_and_project_upload_references_never_cross_scope(native):
    protocol, database, _, _ = native
    content = archive()
    project_upload = send(protocol, content).json()
    # Governance authority is fixture setup, never inferred from agent roles.
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES (%s,'foundation-fixture',%s,'tenant-administrator',NULL,1)",
            (protocol.tenant, protocol.group),
        )
    foundation = f"/v1/tenants/{protocol.tenant}/foundation"
    foundation_upload = send(protocol, content, path=foundation + "/uploads")
    assert foundation_upload.status_code == 201, foundation_upload.text
    wrong_tenant = candidate(protocol, project_upload, content)
    wrong_tenant["external_manifest"]["namespace"] = "tenant/" + protocol.tenant
    assert mutate(protocol, foundation, wrong_tenant).status_code == 404
    wrong_project = candidate(protocol, foundation_upload.json(), content)
    assert (
        mutate(protocol, protocol.base.removesuffix("/uploads"), wrong_project).status_code == 404
    )
    value = candidate(protocol, foundation_upload.json(), content)
    value["external_manifest"]["namespace"] = "tenant/" + protocol.tenant
    installed = mutate(protocol, foundation, value)
    assert installed.status_code == 201, installed.text
    assert installed.json()["scope"] == "tenant" and installed.json()["mandatory"]
    path = installed.headers["Location"]
    assert mutate(protocol, path + "/validate", {"expected_revision": 1}).status_code == 202
    assert protocol.client.get(path).json()["state"] == "validated"
    assert protocol.client.get(protocol.base.removesuffix("/uploads")).json()["items"] == []


def test_actual_spool_cleanup_failure_retains_transfer_and_blocks_remove(native, monkeypatch):
    from ai_support.extensions import installation_runtime

    protocol, database, _, _ = native
    path, _ = installed(protocol, archive())
    original, spools = installation_runtime.Spool, []

    class CleanupFault(original):
        failed = False

        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

        def cleanup(self):
            if not self.failed:
                self.failed = True
                return False
            return super().cleanup()

    monkeypatch.setattr(installation_runtime, "Spool", CleanupFault)
    with installation_http(protocol, monkeypatch) as controlled:
        try:
            response = mutate(controlled, path + "/validate", {"expected_revision": 1})
            assert response.status_code == 202, response.text
            assert controlled.client.get(path).json()["state"] == "validated"
            assert pool(database)[2] == 1 and len(controlled.owner.held) == 1
            retained = next(iter(controlled.owner.held.values()))[1]
            assert "manifest_bytes" not in retained and "intent" not in retained["row"]
            assert spools[0].directory.exists()
            assert mutate(controlled, path + "/remove", {"expected_revision": 3}).status_code == 409
        finally:
            assert controlled.owner.close(quiescent=True)
        assert not spools[0].directory.exists() and pool(database)[2] == 0
        assert mutate(controlled, path + "/remove", {"expected_revision": 3}).status_code == 202


def test_cancelled_actual_inspection_joins_worker_before_spool_and_sql_release(native, monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import suppress

    import httpx

    from ai_support.extensions import installation_runtime

    protocol, database, binding, _ = native
    path, _ = installed(protocol, archive())
    exited, cancelled = threading.Event(), threading.Event()
    holder, spools = {}, []
    original_spool = installation_runtime.Spool

    class Tracked(original_spool):
        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

        def cleanup(self):
            assert exited.is_set()
            return super().cleanup()

    monkeypatch.setattr(installation_runtime, "Spool", Tracked)

    def configure(owner):
        actual_validate, actual_inspect = owner.validate, owner.storage.inspect_package
        owner.storage.binding = replace(binding, endpoint_url=gate.endpoint)

        async def validate(*args, **kwargs):
            holder.update(loop=asyncio.get_running_loop(), task=asyncio.current_task())
            try:
                return await actual_validate(*args, **kwargs)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        def inspect(*args, **kwargs):
            try:
                result = actual_inspect(*args, **kwargs)
                assert result.local_quiescent and result.summary is not None
                return result
            finally:
                exited.set()

        owner.validate, owner.storage.inspect_package = validate, inspect

    with (
        blocked_object_get(binding) as gate,
        installation_http(protocol, monkeypatch, configure=configure) as controlled,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        future = workers.submit(mutate, controlled, path + "/validate", {"expected_revision": 1})
        try:
            assert gate.entered.wait(10)
            holder["loop"].call_soon_threadsafe(holder["task"].cancel)
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_validation_observations"
            ) == [(0,)]
            assert pool(database)[2] == 1 and spools[0].directory.exists()
            assert not cancelled.is_set() and not future.done()
        finally:
            gate.finish.set()
        with suppress(httpx.RemoteProtocolError):
            assert future.result(timeout=10).status_code >= 500
        assert cancelled.is_set() and exited.is_set()
        assert not spools[0].directory.exists() and pool(database)[2] == 0
        assert not controlled.owner.held
        assert installation_rows(
            database, protocol, "SELECT count(*) FROM aep.extension_validation_observations"
        ) == [(1,)]


def test_current_pagination_cursor_is_bound_to_scope_revision(native):
    protocol, database, _, _ = native
    first, value = installed(protocol, archive())
    base = protocol.base.removesuffix("/uploads")
    second = mutate(protocol, base, dict(value, expected_scope_revision=1))
    assert second.status_code == 201
    page = protocol.client.get(base, params={"limit": 1}).json()
    cursor = page["next_cursor"]
    assert cursor and page["scope_revision"] == 2
    next_page = protocol.client.get(base, params={"limit": 1, "cursor": cursor})
    assert next_page.status_code == 200
    assert {
        page["items"][0]["installation_id"],
        next_page.json()["items"][0]["installation_id"],
    } == {first.rsplit("/", 1)[1], second.json()["installation_id"]}
    assert next_page.json()["next_cursor"] is None
    # Failed lifecycle CAS cannot advance either head; successful mutation
    # invalidates the old continuation before it can combine two snapshots.
    assert mutate(protocol, first + "/disable", {"expected_revision": 2}).status_code == 409
    assert protocol.client.get(base, params={"limit": 1, "cursor": cursor}).status_code == 200
    assert mutate(protocol, first + "/disable", {"expected_revision": 1}).status_code == 202
    assert protocol.client.get(base, params={"limit": 1, "cursor": cursor}).status_code == 400
    assert installation_rows(
        database, protocol, "SELECT revision FROM aep.extension_scope_heads"
    ) == [(3,)]


def test_foreign_project_and_tenant_cannot_consume_uploaded_artifact(native):
    from types import SimpleNamespace

    protocol, database, _, _ = native
    content = archive()
    receipt = send(protocol, content).json()
    created = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Other artifact scope"},
        headers=protocol.headers(protocol.session),
    )
    assert created.status_code == 202
    project = created.json()["application_project_id"]
    foreign = candidate(SimpleNamespace(project=project), receipt, content)
    assert (
        mutate(
            protocol, f"/v1/tenants/{protocol.tenant}/projects/{project}/tools", foreign
        ).status_code
        == 404
    )
    with fixture.ProtocolFixture(
        database, extension_upload_settings={"extension_quarantine": protocol.config}
    ) as other:
        setup_project(other)
        response = mutate(
            other, other.base.removesuffix("/uploads"), candidate(other, receipt, content)
        )
        assert response.status_code == 404, response.text
    assert installation_rows(
        database, protocol, "SELECT referenced FROM aep.extension_uploads"
    ) == [(False,)]
    assert pool(database)[2] == 0
