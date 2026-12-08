"""Qualification through the real TLS API, SQL and exact retained S3 version.

Setup grants synthetic identity only. Product upload, validation and test commands
own every positive installation, claim and evidence transition.
"""

import copy
import hashlib
import secrets
from dataclasses import replace

import pytest
from psycopg.types.json import Jsonb
from tests.fixtures.extension_installation_http import (
    blocked_object_get,
    installation_http,
    installation_rows,
)
from tests.fixtures.installation_database import CommitReplyProxy
from tests.integration.backend.test_extension_installation import candidate, installed, mutate
from tests.integration.backend.test_extension_installation import native_tls as native_tls
from tests.integration.backend.test_extension_upload import native as native
from tests.integration.backend.test_extension_upload import objects as objects
from tests.integration.backend.test_extension_upload import pool, send, versions
from tests.unit.test_extension_package_validation import FILES, archive

from ai_support.contracts import ContractRegistry, canonical_json

pytestmark = pytest.mark.local_network

CHECKS = [
    "carrier_custody",
    "archive_structure",
    "complete_inventory",
    "instruction_text",
    "entrypoints",
    "dependency_order",
]
NOT_APPLICABLE = ["mcp_discovery", "script_execution", "hook_events"]


def validated(protocol, *, scope_revision=0):
    """Reach the predecessor exclusively through the public product workflow."""
    content = archive()
    path, value = installed(protocol, content, scope_revision=scope_revision)
    key = secrets.token_hex(16)
    response = mutate(protocol, path + "/validate", {"expected_revision": 1}, key=key)
    assert response.status_code == 202, response.text
    record = protocol.client.get(path)
    assert record.status_code == 200 and record.json()["state"] == "validated", record.text
    return path, value, record.json(), (key, response.json())


def qualification_command(record):
    return {
        name: record[source]
        for name, source in (
            ("expected_revision", "revision"),
            ("package_digest", "package_digest"),
            ("policy_revision", "policy_revision"),
        )
    }


def qualify(protocol, path, record, *, key=None):
    receipt = mutate(protocol, path + "/test", qualification_command(record), key=key)
    assert receipt.status_code == 202, receipt.text
    assert receipt.json()["state"] == "testing"
    current = protocol.client.get(path)
    assert current.status_code == 200 and current.json()["state"] == "ready_to_activate", (
        current.text
    )
    return receipt, current.json()


def evidence(protocol, path, record):
    assert len(record["evidence_ids"]) == 1
    response = protocol.client.get(path + "/evidence/" + record["evidence_ids"][0])
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json()
    ContractRegistry().validate("ExtensionQualificationEvidence", result)
    assert result["installation_id"] == record["installation_id"]
    assert result["evidence_id"] == record["evidence_ids"][0]
    assert result["package_digest"] == record["package_digest"]
    assert result["bundle_digest"] == record["bundle_digest"]
    assert result["profile"] == "instruction-only-v1"
    assert result["scope"] == "instruction-only-content-qualification"
    assert result["qualified_for_runtime"] is False
    assert result["checks"] == CHECKS and result["not_applicable_checks"] == NOT_APPLICABLE
    assert set(result) == {
        "evidence_id",
        "tenant_id",
        "application_project_id",
        "installation_id",
        "validated_revision",
        "testing_revision",
        "qualified_revision",
        "package_digest",
        "bundle_digest",
        "inventory_digest",
        "order_digest",
        "file_count",
        "skill_count",
        "policy_revision",
        "profile",
        "scope",
        "qualified_for_runtime",
        "checks",
        "not_applicable_checks",
        "created_at",
    }
    return result


def test_native_qualification_retains_exact_zip_and_evidence(native):
    protocol, database, binding, observer = native
    path, value, before, validation = validated(protocol)
    objects_before, charges = versions(observer, binding), pool(database)
    assert len(objects_before) == 1 and charges[2] == 0
    key = secrets.token_hex(16)
    receipt, record = qualify(protocol, path, before, key=key)
    assert (receipt.json()["revision"], record["revision"]) == (4, 5)
    assert receipt.json()["bundle_digest"] is None and receipt.json()["evidence_ids"] == []
    assert receipt.json()["reason_code"] == "instruction_only_testing"
    assert record["reason_code"] == "instruction_only_qualified"
    assert (
        record["package_digest"]
        == hashlib.sha256(canonical_json(value["external_manifest"])).hexdigest()
    )
    assert record["bundle_digest"] == hashlib.sha256(archive()).hexdigest()
    observed = evidence(protocol, path, record)
    assert (
        observed["validated_revision"],
        observed["testing_revision"],
        observed["qualified_revision"],
    ) == (3, 4, 5)
    assert (
        observed["tenant_id"] == protocol.tenant
        and observed["application_project_id"] == protocol.project
    )
    assert (observed["file_count"], observed["skill_count"]) == (len(FILES), 1)
    expected_files = [
        {
            "path": name,
            "skill_id": "all",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
        for name, data in sorted(FILES.items())
    ]
    assert (
        observed["inventory_digest"] == hashlib.sha256(canonical_json(expected_files)).hexdigest()
    )
    assert observed["order_digest"] == hashlib.sha256(canonical_json(["all"])).hexdigest()
    assert versions(observer, binding) == objects_before and pool(database) == charges
    retry = mutate(protocol, path + "/test", qualification_command(before), key=key)
    assert retry.status_code == 202 and retry.json() == receipt.json()
    assert (
        mutate(protocol, path + "/test", qualification_command(record), key=key).status_code == 409
    )
    assert (
        mutate(protocol, path + "/validate", {"expected_revision": 1}, key=validation[0]).json()
        == validation[1]
    )
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
    ) == [(1,)]
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
    ) == [(1,)]
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_installation_revisions"
    ) == [(5,)]
    assert installation_rows(
        database,
        protocol,
        "SELECT purpose,released FROM aep.extension_upload_attempts WHERE purpose='test'",
    ) == [("test", True)]
    private = installation_rows(
        database,
        protocol,
        "SELECT c.validated_revision,c.revision,c.principal_id,c.artifact_id,c.artifact_version,"
        "c.artifact_size,c.manifest_digest,c.carrier_digest,c.policy_revision,c.profile,"
        "extract(epoch FROM c.deadline-c.created_at),o.summary,o.evidence_id,"
        "a.released,a.purpose,c.validation_worker=v.worker "
        "FROM aep.extension_qualification_claims c "
        "JOIN aep.extension_qualification_observations o USING(tenant_id,worker) "
        "JOIN aep.extension_upload_attempts a USING(tenant_id,worker) "
        "JOIN aep.extension_validation_claims v ON v.tenant_id=c.tenant_id AND v.worker=c.validation_worker",
    )
    assert len(private) == 1
    row = private[0]
    assert row[:10] == (
        3,
        4,
        protocol.session["principal_id"],
        value["source"]["reference"],
        objects_before[0]["VersionId"],
        len(archive()),
        record["package_digest"],
        record["bundle_digest"],
        1,
        "instruction-only-v1",
    )
    assert 0 < row[10] <= 300
    assert row[11]["files"] == expected_files and row[11]["skill_order"] == ["all"]
    assert row[12:] == (observed["evidence_id"], True, "test", True)


def test_qualification_sql_accepts_exact_512_character_path_and_evidence(native, monkeypatch):
    from ai_support.extensions import qualification_store

    protocol, database, _, _ = native
    long_path = "Az9_.-" * 83 + "Az9_." + "/SKILL.md"
    fixed_id = "Az09_-" * 85 + "Az"
    assert len(long_path) == len(fixed_id) == 512
    files = {long_path: b"# Bounded instruction\n"}
    path, _ = installed(protocol, archive(files), files=files)
    assert mutate(protocol, path + "/validate", {"expected_revision": 1}).status_code == 202
    record = protocol.client.get(path).json()
    assert record["state"] == "validated"
    # Declared identifier fixture retains the real parser, claim and settlement.
    monkeypatch.setattr(qualification_store, "identifier", lambda: fixed_id)
    with installation_http(protocol, monkeypatch) as controlled:
        _, ready = qualify(controlled, path, record)
        assert ready["evidence_ids"] == [fixed_id]
        assert evidence(controlled, path, ready)["file_count"] == 1
        assert installation_rows(
            database,
            protocol,
            "SELECT summary->'files'->0->>'path',evidence_id FROM aep.extension_qualification_observations",
        ) == [(long_path, fixed_id)]
        assert pool(database)[2] == 0


@pytest.mark.parametrize("fault", ["uploaded", "revision", "manifest", "policy"])
def test_qualification_requires_validated_exact_revision(native, fault):
    protocol, database, _, _ = native
    if fault == "uploaded":
        path, _ = installed(protocol, archive())
        command = {"expected_revision": 1, "package_digest": "f" * 64, "policy_revision": 1}
    else:
        path, _, record, _ = validated(protocol)
        command = qualification_command(record)
        command.update(
            {
                "revision": {"expected_revision": 2},
                "manifest": {"package_digest": "f" * 64},
                "policy": {"policy_revision": 2},
            }[fault]
        )
    result = mutate(protocol, path + "/test", command)
    assert result.status_code == 409, result.text
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
    ) == [(0,)]
    assert installation_rows(
        database,
        protocol,
        "SELECT count(*) FROM aep.extension_upload_attempts WHERE purpose='test'",
    ) == [(0,)]
    assert pool(database)[2] == 0


def test_qualification_exact_version_survives_newer_object(native):
    protocol, database, binding, observer = native
    path, _, record, _ = validated(protocol)
    original = versions(observer, binding)[0]
    # Declared object-store interference after structural validation.
    newer = observer.put_object(
        Bucket=binding.bucket, Key=original["Key"], Body=b"not the retained ZIP"
    )
    assert newer["VersionId"] != original["VersionId"]
    _, current = qualify(protocol, path, record)
    assert current["bundle_digest"] == hashlib.sha256(archive()).hexdigest()
    assert evidence(protocol, path, current)["file_count"] == len(FILES)
    assert installation_rows(
        database, protocol, "SELECT artifact_version FROM aep.extension_installation_heads"
    ) == [(original["VersionId"],)]
    assert len(versions(observer, binding)) == 2 and pool(database)[2] == 0


def test_qualification_evidence_and_receipt_survive_disable_remove(native):
    protocol, database, binding, observer = native
    path, _, record, _ = validated(protocol)
    key = secrets.token_hex(16)
    receipt, current = qualify(protocol, path, record, key=key)
    observed = evidence(protocol, path, current)
    versions_before = versions(observer, binding)
    disabled = mutate(protocol, path + "/disable", {"expected_revision": 5})
    assert (
        disabled.status_code == 202 and disabled.json()["evidence_ids"] == current["evidence_ids"]
    )
    assert installation_rows(
        database, protocol, "SELECT referenced FROM aep.extension_uploads"
    ) == [(True,)]
    removed = mutate(protocol, path + "/remove", {"expected_revision": 6})
    assert removed.status_code == 202 and removed.json()["state"] == "removed", removed.text
    assert evidence(protocol, path, removed.json()) == observed
    assert (
        mutate(protocol, path + "/test", qualification_command(record), key=key).json()
        == receipt.json()
    )
    assert installation_rows(
        database, protocol, "SELECT referenced FROM aep.extension_uploads"
    ) == [(False,)]
    assert installation_rows(
        database, protocol, "SELECT released FROM aep.extension_installation_references"
    ) == [(True,)]
    assert versions(observer, binding) == versions_before and pool(database)[2] == 0


def set_permission(protocol, database, permission):
    """Declared IAM fixture mutation; never writes installation state."""
    role_id = "qualification-fixture-" + permission
    role = {
        "tenant_id": protocol.tenant,
        "role_id": role_id,
        "scope": "project",
        "revision": 1,
        "name": "One explicit permission",
        "kind": "custom",
        "permissions": ["project.tools." + permission],
    }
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


@pytest.mark.parametrize("permission", ["read", "install", "manage"])
def test_qualification_current_read_and_install_are_independent(native, permission):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    key = secrets.token_hex(16)
    receipt, current = qualify(protocol, path, record, key=key)
    evidence_path = path + "/evidence/" + current["evidence_ids"][0]
    set_permission(protocol, database, permission)
    assert protocol.client.get(evidence_path).status_code == (200 if permission == "read" else 403)
    replay = mutate(protocol, path + "/test", qualification_command(record), key=key)
    assert replay.status_code == (202 if permission == "install" else 403), replay.text
    if permission == "install":
        assert replay.json() == receipt.json()
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
    ) == [(1,)]


def test_qualification_evidence_is_bound_to_exact_installation_and_scope(native):
    protocol, database, _, _ = native
    first, value, record, _ = validated(protocol)
    _, ready = qualify(protocol, first, record)
    evidence_id = ready["evidence_ids"][0]
    second = mutate(
        protocol, protocol.base.removesuffix("/uploads"), dict(value, expected_scope_revision=5)
    )
    assert second.status_code == 201, second.text
    assert (
        protocol.client.get(second.headers["Location"] + "/evidence/" + evidence_id).status_code
        == 404
    )
    assert protocol.client.get(first + "/evidence/" + secrets.token_hex(16)).status_code == 404
    assert (
        protocol.client.get(first + "/evidence/" + evidence_id + "?download=true").status_code
        == 400
    )
    foreign = first.replace("/projects/" + protocol.project + "/", "/projects/foreign/")
    assert protocol.client.get(foreign + "/evidence/" + evidence_id).status_code in {403, 404}
    tenant = first.replace("/tenants/" + protocol.tenant + "/", "/tenants/foreign/")
    assert protocol.client.get(tenant + "/evidence/" + evidence_id).status_code in {403, 404}
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
    ) == [(1,)]


def test_same_zip_different_manifest_has_distinct_qualification_identity(native):
    protocol, database, _, _ = native
    first, value, record, _ = validated(protocol)
    _, first_ready = qualify(protocol, first, record)
    changed = copy.deepcopy(value)
    changed["expected_scope_revision"] = 5
    changed["external_manifest"]["version"] = "another-manifest-version"
    admitted = mutate(protocol, protocol.base.removesuffix("/uploads"), changed)
    assert admitted.status_code == 201, admitted.text
    second = admitted.headers["Location"]
    assert mutate(protocol, second + "/validate", {"expected_revision": 1}).status_code == 202
    _, second_ready = qualify(protocol, second, protocol.client.get(second).json())
    assert first_ready["bundle_digest"] == second_ready["bundle_digest"]
    assert first_ready["package_digest"] != second_ready["package_digest"]
    assert first_ready["evidence_ids"] != second_ready["evidence_ids"]
    assert (
        protocol.client.get(second + "/evidence/" + first_ready["evidence_ids"][0]).status_code
        == 404
    )
    assert (
        evidence(protocol, first, first_ready)["package_digest"]
        != evidence(protocol, second, second_ready)["package_digest"]
    )
    assert installation_rows(database, protocol, "SELECT count(*) FROM aep.extension_uploads") == [
        (1,)
    ]


def test_qualification_permission_loss_after_real_read_cannot_publish_success(native, monkeypatch):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    observations = []

    def configure(owner):
        actual = owner.storage.qualify_package

        def revoke(*args, **kwargs):
            observation = actual(*args, **kwargs)
            assert observation.summary is not None and observation.local_quiescent
            # Declared IAM fault follows actual exact-version read/parser completion.
            with database.connect() as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                    (protocol.tenant, protocol.project),
                )
            observations.append(observation)
            return observation

        owner.storage.qualify_package = revoke

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        response = mutate(controlled, path + "/test", qualification_command(record))
        assert response.status_code == 202, response.text
        assert len(observations) == 1
        assert installation_rows(
            database,
            protocol,
            "SELECT state,code,summary,evidence_id FROM aep.extension_qualification_observations",
        ) == [("policy_denied", "extension_permission_denied", None, None)]
        assert installation_rows(
            database,
            protocol,
            "SELECT record->>'state',record->'bundle_digest',record->'evidence_ids' FROM aep.extension_installation_revisions WHERE revision=5",
        ) == [("policy_denied", None, [])]
        assert pool(database)[2] == 0 and not controlled.owner.held


def test_qualification_permission_loss_before_dispatch_prevents_artifact_read(native, monkeypatch):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    reads = []

    def configure(owner):
        actual_dispatch, actual_read = owner.qualification.dispatch, owner.storage.qualify_package

        def dispatch(*args, **kwargs):
            # Declared install revocation retains project visibility so this
            # exercises the final permission fence rather than scope hiding.
            set_permission(protocol, database, "read")
            return actual_dispatch(*args, **kwargs)

        def read(*args, **kwargs):
            reads.append(True)
            return actual_read(*args, **kwargs)

        owner.qualification.dispatch, owner.storage.qualify_package = dispatch, read

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        response = mutate(controlled, path + "/test", qualification_command(record))
        assert response.status_code == 403, response.text
        assert reads == []
        assert installation_rows(
            database,
            protocol,
            "SELECT state,code,evidence_id FROM aep.extension_qualification_observations",
        ) == [("policy_denied", "extension_permission_denied", None)]
        assert pool(database)[2] == 0 and not controlled.owner.held


@pytest.mark.parametrize("fault", ["manifest", "carrier", "inventory", "boolean_size"])
def test_qualification_rejects_substituted_report_and_requires_revalidation(
    native, monkeypatch, fault
):
    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    reads = []

    def configure(owner):
        actual = owner.storage.qualify_package

        def altered(*args, **kwargs):
            result = actual(*args, **kwargs)
            assert result.local_quiescent and result.summary is not None
            reads.append(True)
            if len(reads) > 1:
                return result
            # Declared result-channel corruption after actual custody/parser work.
            summary = copy.deepcopy(result.summary)
            if fault == "boolean_size":
                summary["files"][0]["size"] = True
            else:
                summary[fault + "_digest"] = "f" * 64
            return replace(result, summary=summary)

        owner.storage.qualify_package = altered

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        key = secrets.token_hex(16)
        failed_receipt = mutate(controlled, path + "/test", qualification_command(record), key=key)
        assert failed_receipt.status_code == 202, failed_receipt.text
        failed = controlled.client.get(path).json()
        assert failed["state"] == "deployment_failed" and failed["revision"] == 5
        assert failed["bundle_digest"] is None and failed["evidence_ids"] == []
        assert mutate(controlled, path + "/test", qualification_command(failed)).status_code == 409
        assert mutate(controlled, path + "/validate", {"expected_revision": 5}).status_code == 202
        revalidated = controlled.client.get(path).json()
        assert revalidated["state"] == "validated" and revalidated["revision"] == 7
        assert revalidated["bundle_digest"] is None and revalidated["evidence_ids"] == []
        _, ready = qualify(controlled, path, revalidated)
        assert evidence(controlled, path, ready)["qualified_revision"] == 9
        assert (
            mutate(controlled, path + "/test", qualification_command(record), key=key).json()
            == failed_receipt.json()
        )
        assert len(reads) == 2 and pool(database)[2] == 0
        assert installation_rows(
            database,
            protocol,
            "SELECT state,evidence_id IS NULL FROM aep.extension_qualification_observations ORDER BY observed_at",
        ) == [("deployment_failed", True), ("ready_to_activate", False)]


def test_qualification_foundation_evidence_does_not_cross_project_scope(native):
    protocol, database, _, _ = native
    with database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.role_assignments(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) VALUES (%s,'qualification-foundation-fixture',%s,'tenant-administrator',NULL,1)",
            (protocol.tenant, protocol.group),
        )
    base, content = f"/v1/tenants/{protocol.tenant}/foundation", archive()
    uploaded = send(protocol, content, path=base + "/uploads")
    assert uploaded.status_code == 201, uploaded.text
    value = candidate(protocol, uploaded.json(), content)
    value["external_manifest"]["namespace"] = "tenant/" + protocol.tenant
    initial = mutate(protocol, base, value)
    assert initial.status_code == 201, initial.text
    path = initial.headers["Location"]
    assert mutate(protocol, path + "/validate", {"expected_revision": 1}).status_code == 202
    _, current = qualify(protocol, path, protocol.client.get(path).json())
    observed = evidence(protocol, path, current)
    assert observed["application_project_id"] is None and current["mandatory"] is True
    project_path = protocol.base.removesuffix("/uploads") + "/" + current["installation_id"]
    assert (
        protocol.client.get(project_path + "/evidence/" + observed["evidence_id"]).status_code
        == 404
    )
    assert installation_rows(
        database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
    ) == [(0,)]


def test_qualification_retained_candidate_works_after_original_upload_expiry(native, monkeypatch):
    import time

    from ai_support.extensions import upload_store

    protocol, database, _, _ = native
    monkeypatch.setattr(upload_store, "EXPIRY_SECONDS", 3)
    with installation_http(protocol, monkeypatch) as controlled:
        path, _, record, _ = validated(controlled)
        before = installation_rows(
            database, controlled, "SELECT expires_at FROM aep.extension_uploads"
        )
        deadline = time.monotonic() + 10
        while installation_rows(
            database, controlled, "SELECT expires_at<=clock_timestamp() FROM aep.extension_uploads"
        ) != [(True,)]:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        _, ready = qualify(controlled, path, record)
        assert evidence(controlled, path, ready)["qualified_revision"] == 5
        assert (
            installation_rows(database, controlled, "SELECT expires_at FROM aep.extension_uploads")
            == before
        )
        assert pool(database)[2] == 0


@pytest.mark.parametrize("phase", ["admit", "settle", "release"])
def test_qualification_actual_commit_reply_loss_uses_original_owner(native_tls, monkeypatch, phase):
    from psycopg.conninfo import make_conninfo

    protocol, database, _, _ = native_tls
    path, _, record, _ = validated(protocol)
    events = []
    # Actual PostgreSQL commits; only the selected transaction's reply is dropped.
    with CommitReplyProxy(database, operation="qualification_" + phase) as proxy:

        def configure(owner):
            for name in ("observed_admission", "observed_terminal", "observed_release"):
                original = getattr(owner.qualification, name)

                def observed(*args, _name=name, _original=original, **kwargs):
                    result = _original(*args, **kwargs)
                    events.append(_name)
                    return result

                setattr(owner.qualification, name, observed)
            original = owner.storage.qualify_package

            def inspect(*args, **kwargs):
                if phase == "admit":
                    assert proxy.committed.is_set() and "observed_admission" in events
                    assert installation_rows(
                        database,
                        protocol,
                        "SELECT count(*) FROM aep.extension_qualification_claims",
                    ) == [(1,)]
                events.append("inspect")
                return original(*args, **kwargs)

            owner.storage.qualify_package = inspect

        url = make_conninfo(database.runtime_urls["application_db"], port=proxy.port)
        with installation_http(
            protocol, monkeypatch, configure=configure, database_url=url
        ) as controlled:
            key = secrets.token_hex(16)
            receipt, current = qualify(controlled, path, record, key=key)
            assert proxy.committed.is_set() and proxy.dropped == 1
            retry = mutate(controlled, path + "/test", qualification_command(record), key=key)
            assert retry.status_code == 202 and retry.json() == receipt.json()
            assert events.count("inspect") == 1
            assert {
                "admit": "observed_admission",
                "settle": "observed_terminal",
                "release": "observed_release",
            }[phase] in events
            assert evidence(controlled, path, current)["qualified_revision"] == 5
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_qualification_claims"
            ) == [(1,)]
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
            ) == [(1,)]
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_installation_revisions"
            ) == [(5,)]
            assert pool(database)[2] == 0 and not controlled.owner.held


def test_qualification_spool_cleanup_failure_retains_transfer(native, monkeypatch):
    from ai_support.extensions import installation_runtime

    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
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
            _, ready = qualify(controlled, path, record)
            assert pool(database)[2] == 1 and len(controlled.owner.held) == 1
            assert spools[0].directory.exists()
            assert (
                mutate(
                    controlled, path + "/remove", {"expected_revision": ready["revision"]}
                ).status_code
                == 409
            )
        finally:
            # Owner recovery is separate from the failed-cleanup observation.
            assert controlled.owner.close(quiescent=True)
        assert not spools[0].directory.exists() and pool(database)[2] == 0
        assert (
            mutate(
                controlled, path + "/remove", {"expected_revision": ready["revision"]}
            ).status_code
            == 202
        )


def test_qualification_cancel_joins_actual_child_before_cleanup(native, monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import suppress

    import httpx

    from ai_support.extensions import installation_runtime

    protocol, database, binding, _ = native
    path, _, record, _ = validated(protocol)
    exited, cancelled = threading.Event(), threading.Event()
    holder, spools = {}, []
    original = installation_runtime.Spool

    class Tracked(original):
        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

        def cleanup(self):
            assert exited.is_set()
            return super().cleanup()

    monkeypatch.setattr(installation_runtime, "Spool", Tracked)

    def configure(owner):
        actual_test, actual_read = owner.test, owner.storage.qualify_package
        owner.storage.binding = replace(binding, endpoint_url=gate.endpoint)

        async def test(*args, **kwargs):
            holder.update(loop=asyncio.get_running_loop(), task=asyncio.current_task())
            try:
                return await actual_test(*args, **kwargs)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        def read(*args, **kwargs):
            try:
                result = actual_read(*args, **kwargs)
                assert result.local_quiescent and result.summary is not None
                return result
            finally:
                exited.set()

        owner.test, owner.storage.qualify_package = test, read

    with (
        blocked_object_get(binding) as gate,
        installation_http(protocol, monkeypatch, configure=configure) as controlled,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        future = workers.submit(mutate, controlled, path + "/test", qualification_command(record))
        try:
            assert gate.entered.wait(10)
            holder["loop"].call_soon_threadsafe(holder["task"].cancel)
            assert installation_rows(
                database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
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
            database, protocol, "SELECT count(*) FROM aep.extension_qualification_observations"
        ) == [(1,)]


def test_qualification_reader_blocks_competing_test_validate_remove_and_collection(
    native, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from ai_support.extensions import upload_store

    protocol, database, binding, observer = native
    first, value, record, _ = validated(protocol)
    second = mutate(
        protocol, protocol.base.removesuffix("/uploads"), dict(value, expected_scope_revision=3)
    )
    assert second.status_code == 201
    second_path = second.headers["Location"]
    assert mutate(protocol, second_path + "/validate", {"expected_revision": 1}).status_code == 202
    second_record = protocol.client.get(second_path).json()
    entered, finish = threading.Event(), threading.Event()
    inspections = []

    def configure(owner):
        actual = owner.storage.qualify_package

        def read(*args, **kwargs):
            inspections.append(kwargs["version"])
            result = actual(*args, **kwargs)
            entered.set()
            assert finish.wait(15)
            return result

        owner.storage.qualify_package = read

    with (
        installation_http(protocol, monkeypatch, configure=configure) as controlled,
        ThreadPoolExecutor(max_workers=1) as workers,
    ):
        future = workers.submit(mutate, controlled, first + "/test", qualification_command(record))
        try:
            assert entered.wait(10) and pool(database)[2] == 1
            assert (
                mutate(
                    controlled, second_path + "/test", qualification_command(second_record)
                ).status_code
                == 409
            )
            assert (
                mutate(controlled, first + "/validate", {"expected_revision": 4}).status_code == 409
            )
            assert (
                mutate(controlled, second_path + "/remove", {"expected_revision": 3}).status_code
                == 409
            )
            cutoff = upload_store.collection_cutoff
            monkeypatch.setattr(
                upload_store, "collection_cutoff", lambda db: cutoff(db) + timedelta(hours=25)
            )
            assert send(controlled, archive()).status_code == 201
            assert len(versions(observer, binding)) == 2 and pool(database)[2] == 1
        finally:
            finish.set()
        assert future.result(timeout=10).status_code == 202
        assert len(inspections) == 1 and pool(database)[2] == 0
        assert controlled.client.get(first).json()["state"] == "ready_to_activate"


def test_qualification_deadline_crossing_inside_settlement_releases_original_owner(
    native, monkeypatch
):
    from psycopg import Error

    from ai_support.extensions import installation_runtime, upload_store

    protocol, database, _, _ = native
    path, _, record, _ = validated(protocol)
    # Declared bounded deadline fixture; production retains its 300-second bound.
    monkeypatch.setattr(upload_store, "QUALIFICATION_SECONDS", 5)
    attempts, spools, server_codes = [], [], []
    original_spool = installation_runtime.Spool

    class Tracked(original_spool):
        def __init__(self, maximum):
            super().__init__(maximum)
            spools.append(self)

    monkeypatch.setattr(installation_runtime, "Spool", Tracked)

    def configure(owner):
        original_terminal = owner.qualification.terminal

        def terminal(db, scope, work, head, state, code, summary):
            if state == "ready_to_activate":
                assert summary is not None and not attempts
                attempts.append((work["worker"], work["deadline"]))
                # Delay in the real settlement transaction after it selected
                # success. The actual SQL guard observes the crossed deadline.
                db.execute(
                    "SELECT pg_sleep(GREATEST(0,extract(epoch FROM deadline-clock_timestamp()))+0.02) FROM aep.extension_qualification_claims WHERE tenant_id=%s AND worker=%s",
                    (scope[0], work["worker"]),
                )
            try:
                return original_terminal(db, scope, work, head, state, code, summary)
            except Error as error:
                server_codes.append(error.sqlstate)
                raise

        owner.qualification.terminal = terminal

    with installation_http(protocol, monkeypatch, configure=configure) as controlled:
        response = mutate(controlled, path + "/test", qualification_command(record))
        assert response.status_code == 202, response.text
        current = controlled.client.get(path).json()
        assert current["state"] == "deployment_failed" and current["revision"] == 5
        assert current["bundle_digest"] is None and current["evidence_ids"] == []
        assert len(attempts) == 1 and len(spools) == 1
        assert server_codes == ["P5501"]
        assert installation_rows(
            database, protocol, "SELECT worker,state FROM aep.extension_qualification_observations"
        ) == [(attempts[0][0], "deployment_failed")]
        assert installation_rows(
            database,
            protocol,
            "SELECT q.worker,q.deadline,t.deadline,t.released FROM aep.extension_qualification_claims q JOIN aep.extension_upload_attempts t USING(tenant_id,worker)",
        ) == [(attempts[0][0], attempts[0][1], attempts[0][1], True)]
        assert pool(database)[2] == 0 and not controlled.owner.held
        assert not spools[0].directory.exists()
