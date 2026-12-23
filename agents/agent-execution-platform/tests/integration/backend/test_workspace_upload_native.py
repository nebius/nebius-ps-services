"""Declared HTTP/PG/S3/product-scanner workflow with independent read observers.

Identity, versioned bucket, explicit bindings and pinned scanner image are fixture
setup. Upload custody, scanning, publication and downloads use only the API. SQL
and version listings observe durable results; neither precreates product records.
"""

import hashlib
import json
import os
import secrets
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from tests.fixtures.workspace_upload_observer import ObjectTrace
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.backend.test_cloud_workspaces import create
from tests.integration.backend.test_workspace_upload_storage import manifest, upload_value
from tests.integration.test_workspace_custody_s3 import objects as objects

from ai_support.contracts import canonical_json

pytestmark = [
    pytest.mark.local_network,
    pytest.mark.slow,
    pytest.mark.skipif(
        not os.environ.get("AEP_UPLOAD_SCANNER_BINDING"),
        reason="explicit protected local scanner binding and source-bound image required",
    ),
]


@pytest.fixture
def native(database, objects):
    binding_path = os.environ.get("AEP_UPLOAD_SCANNER_BINDING")
    if not binding_path:
        pytest.fail("The native upload trial requires an explicit protected scanner binding")
    path = Path(binding_path)
    info = path.lstat()
    assert path.is_absolute() and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077
    binding, observer, image_id = objects
    # The server is module-scoped; retained originals from earlier trials must
    # remain outside this trial's object inventory without deleting evidence.
    binding = replace(binding, namespace=binding.namespace + "/trial-" + secrets.token_hex(16))
    assert not versions(observer, binding)
    settings = {
        "workspace_upload_profile": "private-text-v1",
        "workspace_object_store": asdict(binding),
        "workspace_scanner": json.loads(path.read_text()),
        "workspace_storage_quota_bytes": 4 * 1024 * 1024,
    }
    # The custody adapter deliberately uses isolated installed-module execution.
    # Validate that fixture boundary before starting a product trial.
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "import ai_support.cloud_workspaces.custody"],
        check=True,
        capture_output=True,
        timeout=10,
    )
    trace = ObjectTrace(binding, settings["workspace_scanner"], image_id)
    try:
        trace.start()
        trace.barrier(observer)
        with fixture.ProtocolFixture(database, workspace_upload_settings=settings) as result:
            yield from started_protocol(result, binding, observer, trace)
    finally:
        trace.close()


def started_protocol(result, binding, observer, trace):
    assert result.login()[0].status_code == 303
    session = result.client.get("/v1/session").json()
    created = result.client.post(
        f"/v1/tenants/{result.tenant}/projects",
        json={"display_name": "Native private upload trial"},
        headers=result.headers(session),
    )
    assert created.status_code == 202
    result.project = created.json()["application_project_id"]
    result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/workspaces"
    result.session = result.client.get(
        "/v1/session", params={"application_project_id": result.project}
    ).json()
    workspace = create(result)
    assert workspace.status_code == 201
    result.workspace = workspace.json()["cloud_workspace_id"]
    result.upload_base = result.base + "/" + result.workspace
    result.trace = trace
    yield result, binding, observer


def send_file(protocol, content, *, expected_state="ready"):
    value = upload_value(content)
    response = protocol.client.post(
        protocol.upload_base + "/uploads", json=value, headers=protocol.headers(protocol.session)
    )
    assert response.status_code == 201, response.text
    assert response.json()["state"] == "staged"
    location = response.headers["Location"]
    headers = {**protocol.headers(protocol.session), "Content-Type": "application/octet-stream"}
    uploaded = protocol.client.put(location + "/content", content=content, headers=headers)
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["state"] == "uploaded"
    complete_headers = protocol.headers(protocol.session)
    completed = protocol.client.post(
        location + "/complete",
        json={"sha256": value["sha256"], "bytes": value["bytes"]},
        headers=complete_headers,
    )
    assert completed.status_code == 201, completed.text
    record = completed.json()
    assert record["state"] == expected_state, record
    assert protocol.client.get(location).json() == record
    replay = protocol.client.post(
        location + "/complete",
        json={"sha256": value["sha256"], "bytes": value["bytes"]},
        headers=complete_headers,
    )
    assert replay.status_code == 201 and replay.json() == record
    return record


def versions(observer, binding):
    page = observer.list_object_versions(Bucket=binding.bucket, Prefix=binding.namespace + "/")
    assert not page.get("IsTruncated") and not page.get("DeleteMarkers")
    return sorted(
        (item["Key"], item["VersionId"], item["Size"]) for item in page.get("Versions", [])
    )


def test_provider_observer_read_barriers(objects):
    binding, observer, image_id = objects
    scanner = json.loads(Path(os.environ["AEP_UPLOAD_SCANNER_BINDING"]).read_text())
    trace = ObjectTrace(binding, scanner, image_id)
    try:
        trace.start()
        first = trace.barrier(observer)
        second = trace.barrier(observer)
        assert second > first
        trace.assert_no_mutations(first, second)
    finally:
        trace.close()


def test_real_two_file_two_revision_publication_reload_and_download(native, record_property):
    protocol, binding, observer = native
    contents = (b"First original evidence.\n", "Second original evidence: café.\n".encode())
    records = [send_file(protocol, content) for content in contents]
    for record in records:
        assert (
            protocol.client.get(
                protocol.upload_base + "/files/" + record["file_id"] + "/content"
            ).status_code
            == 404
        )
    before = versions(observer, binding)
    assert len(before) == 2
    trace_start = protocol.trace.barrier(observer)
    assert sum(row["api"] == "s3.PutObject" for row in protocol.trace.events) == 2
    first_manifest = manifest(*records)
    response = protocol.client.post(
        protocol.upload_base + "/revisions",
        json={"expected_head_revision_id": None, "manifest": first_manifest},
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 201, response.text
    first = response.json()
    page = protocol.client.get(protocol.upload_base + "/files", params={"limit": 1}).json()
    assert page["next_cursor"]
    second_manifest = manifest(records[0])
    response = protocol.client.post(
        protocol.upload_base + "/revisions",
        json={"expected_head_revision_id": first["revision_id"], "manifest": second_manifest},
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 201, response.text
    second = response.json()
    trace_end = protocol.trace.barrier(observer)
    protocol.trace.assert_no_mutations(trace_start, trace_end)
    record_property("manifest_provider_mutations", "0")
    record_property("provider_observer", "mc_s3_trace_live_read_barriers_before_and_after")
    assert versions(observer, binding) == before
    continued = protocol.client.get(
        protocol.upload_base + "/files", params={"limit": 1, "cursor": page["next_cursor"]}
    )
    assert continued.status_code == 200
    assert len(continued.json()["items"]) == 1 and continued.json()["next_cursor"] is None
    assert (
        protocol.client.get(protocol.upload_base).json()["head_revision_id"]
        == second["revision_id"]
    )
    for revision in (first, second):
        assert (
            protocol.client.get(
                protocol.upload_base + "/revisions/" + revision["revision_id"]
            ).json()
            == revision
        )
    for record, content in zip(records, contents, strict=True):
        downloaded = protocol.client.get(
            protocol.upload_base + "/files/" + record["file_id"] + "/content"
        )
        assert downloaded.status_code == 200 and downloaded.content == content
        assert downloaded.headers["Cache-Control"] == "no-store"
        assert downloaded.headers["X-Content-Type-Options"] == "nosniff"
        assert downloaded.headers["Content-Disposition"].startswith("attachment;")
    rows = protocol.database.observe(
        "SELECT manifest_content,manifest_digest FROM aep.workspace_revisions WHERE tenant_id=%s ORDER BY created_at",
        (protocol.tenant,),
    )
    assert [(bytes(raw), sha) for raw, sha in rows] == [
        (canonical_json(value), hashlib.sha256(canonical_json(value)).hexdigest())
        for value in (first_manifest, second_manifest)
    ]
    assert protocol.database.observe(
        "SELECT reserved_bytes,retained_bytes,manifest_bytes,revision_count FROM aep.workspace_upload_quota WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [
        (
            0,
            sum(map(len, contents)),
            sum(len(canonical_json(v)) for v in (first_manifest, second_manifest)),
            2,
        )
    ]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state!='released'",
        (protocol.tenant,),
    ) == [(0,)]
    assert protocol.database.observe(
        "SELECT operation,count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation IN ('admit_workspace_upload','upload_workspace_content','complete_workspace_upload','create_workspace_revision') GROUP BY operation ORDER BY operation",
        (protocol.tenant,),
    ) == [
        (name, 2)
        for name in sorted(
            (
                "admit_workspace_upload",
                "upload_workspace_content",
                "complete_workspace_upload",
                "create_workspace_revision",
            )
        )
    ]


def test_logout_during_stream_does_not_hold_db_locks_or_send_storage(native):
    protocol, _binding, observer = native
    content = b"Owned streamed input.\n"
    response = protocol.client.post(
        protocol.upload_base + "/uploads",
        json=upload_value(content),
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 201
    location, upload_id = response.headers["Location"], response.json()["upload_id"]
    proceed = threading.Event()
    trace_start = protocol.trace.barrier(observer)

    def body():
        yield content[:4]
        if not proceed.wait(timeout=10):
            raise AssertionError("Stream test release was not signalled")
        yield content[4:]

    headers = {
        **protocol.headers(protocol.session),
        "Content-Type": "application/octet-stream",
        "Content-Length": str(len(content)),
    }
    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(
            protocol.client.put, location + "/content", content=body(), headers=headers
        )
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                rows = protocol.database.observe(
                    "SELECT state,context FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND upload_id=%s",
                    (protocol.tenant, upload_id),
                )
                if rows and "spool" in rows[0][1]:
                    break
                time.sleep(0.02)
            else:
                raise AssertionError(
                    "API did not persist its spool ownership before body consumption"
                )
            assert rows[0][0] == "prepared"
            logged_out = protocol.client.post(
                "/auth/logout", headers=protocol.headers(protocol.session), timeout=3
            )
            assert logged_out.status_code == 303
        finally:
            proceed.set()
        denied = pending.result(timeout=5)
    assert denied.status_code == 401
    trace_end = protocol.trace.barrier(observer)
    protocol.trace.assert_no_mutations(trace_start, trace_end)
    assert protocol.database.observe(
        "SELECT state,worker_quiescent,spool_cleaned FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND upload_id=%s",
        (protocol.tenant, upload_id),
    ) == [("released", True, True)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='upload_workspace_content'",
        (protocol.tenant,),
    ) == [(0,)]
    assert all(not Path(rows[0][1]["spool"][field]).exists() for field in ("file", "directory"))
    # A fresh product login and subsequent upload can use the released capacity.
    assert protocol.login()[0].status_code == 303
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    assert send_file(protocol, b"New authorized upload.\n")["state"] == "ready"


def test_product_scanner_rejection_never_publishes_a_file(native):
    protocol, _binding, _observer = native
    record = send_file(protocol, b"invalid UTF-8: \xff\n", expected_state="blocked")
    assert record["file_id"] is None and record["ready_artifact"] is None
    assert protocol.database.observe(
        "SELECT scan_state,scan_quiescent,committed,file_id FROM aep.workspace_uploads WHERE tenant_id=%s",
        (protocol.tenant,),
    ) == [("cleaned", True, False, None)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state!='released'",
        (protocol.tenant,),
    ) == [(0,)]


def test_concurrent_complete_uses_one_semantic_scan_and_has_no_post_commit_error(native):
    protocol, _binding, observer = native
    content = b"One scan under concurrent completion.\n"
    value = upload_value(content)
    admitted = protocol.client.post(
        protocol.upload_base + "/uploads", json=value, headers=protocol.headers(protocol.session)
    )
    assert admitted.status_code == 201
    location, upload_id = admitted.headers["Location"], admitted.json()["upload_id"]
    uploaded = protocol.client.put(
        location + "/content",
        content=content,
        headers={**protocol.headers(protocol.session), "Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 201 and uploaded.json()["state"] == "uploaded"
    value = {"bytes": value["bytes"], "sha256": value["sha256"]}
    original_headers = [protocol.headers(protocol.session) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = [
            workers.submit(
                protocol.client.post,
                location + "/complete",
                json=value,
                headers=headers,
            )
            for headers in original_headers
        ]
        results = [future.result(timeout=20) for future in pending]
    assert all(response.status_code == 201 for response in results)
    assert all(
        response.json()["state"] in {"uploaded", "scanning", "ready"} for response in results
    )
    current = protocol.client.get(location).json()
    assert current["state"] == "ready"
    scan_before = protocol.database.observe(
        "SELECT scan_intent FROM aep.workspace_uploads WHERE tenant_id=%s AND upload_id=%s",
        (protocol.tenant, upload_id),
    )
    replay = protocol.client.post(
        location + "/complete", json=value, headers=protocol.headers(protocol.session)
    )
    assert replay.status_code == 201 and replay.json() == current
    for headers, original in zip(original_headers, results, strict=True):
        historical = protocol.client.post(location + "/complete", json=value, headers=headers)
        assert historical.status_code == 201 and historical.json() == original.json()
    assert (
        protocol.database.observe(
            "SELECT scan_intent FROM aep.workspace_uploads WHERE tenant_id=%s AND upload_id=%s",
            (protocol.tenant, upload_id),
        )
        == scan_before
    )
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND upload_id=%s AND purpose='scan'",
        (protocol.tenant, upload_id),
    ) == [(1,)]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state!='released'",
        (protocol.tenant,),
    ) == [(0,)]
    protocol.trace.barrier(observer)
    assert sum(row["api"] == "s3.PutObject" for row in protocol.trace.events) == 1


def test_new_admission_collects_only_aged_orphan_and_releases_exact_charge(
    native, monkeypatch, record_property
):
    """Actual adapters; collector-only +3h clock is declared setup, not elapsed-time proof."""
    from contextlib import ExitStack
    from types import SimpleNamespace

    from tests.integration.backend.test_workspace_upload_storage import (
        QUOTA,
        aged_collector_clock,
        controlled_upload_http,
    )

    from ai_support.cloud_workspaces.custody import S3Custody
    from ai_support.cloud_workspaces.scanner import LocalScanner, ScannerBinding

    original, binding, observer = native
    # Reuse the existing in-process TLS owner to inject only the collector clock.
    # All custody/scanner methods remain the real configured implementations.
    with ExitStack() as cleanup:
        scanner = LocalScanner(
            ScannerBinding.from_mapping(
                json.loads(Path(os.environ["AEP_UPLOAD_SCANNER_BINDING"]).read_text())
            )
        )
        cleanup.callback(scanner.close)
        storage = S3Custody(binding)
        cleanup.callback(storage.close)
        client, origin = cleanup.enter_context(
            controlled_upload_http(original, monkeypatch, storage, scanner)
        )
        protocol = SimpleNamespace(
            client=client,
            database=original.database,
            tenant=original.tenant,
            project=original.project,
            workspace=original.workspace,
            base=original.base,
            upload_base=original.upload_base,
            session=original.session,
            trace=original.trace,
            headers=lambda session: {**original.headers(session), "Origin": origin},
        )
        history_content = b"Committed historical original.\n"
        history = send_file(protocol, history_content)
        first_manifest, empty_manifest = manifest(history), manifest()
        revisions = []
        for selected in (first_manifest, empty_manifest):
            result = client.post(
                protocol.upload_base + "/revisions",
                json={
                    "expected_head_revision_id": revisions[-1]["revision_id"]
                    if revisions
                    else None,
                    "manifest": selected,
                },
                headers=protocol.headers(protocol.session),
            )
            assert result.status_code == 201
            revisions.append(result.json())

        def put_uncommitted(base, content):
            value, headers = upload_value(content), protocol.headers(protocol.session)
            admitted = client.post(base + "/uploads", json=value, headers=headers)
            assert admitted.status_code == 201
            location = admitted.headers["Location"]
            uploaded = client.put(
                location + "/content",
                content=content,
                headers={
                    **protocol.headers(protocol.session),
                    "Content-Type": "application/octet-stream",
                },
            )
            assert uploaded.status_code == 201 and uploaded.json()["state"] == "uploaded"
            return admitted, value, headers

        orphan_content, foreign_content = b"Uncommitted orphan.\n", b"Other workspace original.\n"
        orphan, orphan_value, orphan_headers = put_uncommitted(protocol.upload_base, orphan_content)
        foreign_workspace = create(protocol, {"name": "Separate retained workspace"})
        assert foreign_workspace.status_code == 201
        foreign_base = protocol.base + "/" + foreign_workspace.json()["cloud_workspace_id"]
        foreign, _value, _headers = put_uncommitted(foreign_base, foreign_content)
        orphan_id, foreign_id = orphan.json()["upload_id"], foreign.json()["upload_id"]
        scope = (protocol.tenant, protocol.project, protocol.workspace)

        def rows():
            return protocol.database.observe(
                "SELECT upload_id,cloud_workspace_id,gc_state,charge_state,committed,custody,"
                "created_at,expires_at FROM aep.workspace_uploads WHERE tenant_id=%s ORDER BY upload_id",
                (protocol.tenant,),
            )

        def quota():
            return protocol.database.observe(
                "SELECT reserved_bytes,retained_bytes,manifest_bytes,revision_count "
                "FROM aep.workspace_upload_quota WHERE tenant_id=%s "
                "AND application_project_id=%s AND cloud_workspace_id=%s",
                scope,
            )[0]

        before_rows, before_quota, before_versions = rows(), quota(), versions(observer, binding)
        foreign_scope = (
            protocol.tenant,
            protocol.project,
            foreign_workspace.json()["cloud_workspace_id"],
        )
        foreign_quota = protocol.database.observe(
            "SELECT reserved_bytes,retained_bytes,manifest_bytes,revision_count "
            "FROM aep.workspace_upload_quota WHERE tenant_id=%s "
            "AND application_project_id=%s AND cloud_workspace_id=%s",
            foreign_scope,
        )
        assert foreign_quota == [(len(foreign_content), 0, 0, 0)]
        assert len(before_rows) == len(before_versions) == 3
        assert before_quota == (
            len(orphan_content),
            len(history_content),
            len(canonical_json(first_manifest)) + len(canonical_json(empty_manifest)),
            2,
        )
        assert sum(before_quota[:3]) < QUOTA
        orphan_row = next(row for row in before_rows if row[0] == orphan_id)
        exact = orphan_row[5]["version"]
        deleted_version = (
            binding.namespace + "/objects/" + exact["object_id"],
            exact["provider_version_id"],
            len(orphan_content),
        )
        assert deleted_version in before_versions
        # Setup is now quiescent. No timestamps, fences, custody or accounting
        # rows are edited; only the collector's eligibility clock advances.
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state!='released'",
            (protocol.tenant,),
        ) == [(0,)]
        record_property(
            "retention_age_fixture", "exact_scope_eligibility_clock_plus_10800_seconds_only"
        )
        record_property("retention_setup_writers", "all_upload_attempts_released_before_clock")
        with aged_collector_clock(monkeypatch, scope):
            control_start = protocol.trace.barrier(observer)
            assert client.get(orphan.headers["Location"]).status_code == 200
            assert client.get(protocol.upload_base + "/files").status_code == 200
            invalid = client.post(
                protocol.upload_base + "/uploads",
                json={**orphan_value, "bytes": 0},
                headers=protocol.headers(protocol.session),
            )
            assert invalid.status_code == 422
            replay = client.post(
                protocol.upload_base + "/uploads", json=orphan_value, headers=orphan_headers
            )
            assert replay.status_code == 201 and replay.json() == orphan.json()
            assert rows() == before_rows and quota() == before_quota
            assert versions(observer, binding) == before_versions
            control_end = protocol.trace.barrier(observer)
            protocol.trace.assert_no_mutations(control_start, control_end)

            trigger_value = upload_value(b"New reservation.\n")
            trigger_headers = protocol.headers(protocol.session)
            trigger = client.post(
                protocol.upload_base + "/uploads", json=trigger_value, headers=trigger_headers
            )
            assert trigger.status_code == 201
            collection_end = protocol.trace.barrier(observer)

        after_rows = {row[0]: row for row in rows()}
        after_orphan = after_rows[orphan_id]
        assert after_orphan[2:5] == ("deleted", "released", False)
        assert after_orphan[5:] == orphan_row[5:]  # immutable custody and times
        for previous in before_rows:
            if previous[0] != orphan_id:
                assert after_rows[previous[0]] == previous
        assert after_rows[foreign_id][2:4] == ("retained", "reserved")
        assert (
            protocol.database.observe(
                "SELECT reserved_bytes,retained_bytes,manifest_bytes,revision_count "
                "FROM aep.workspace_upload_quota WHERE tenant_id=%s "
                "AND application_project_id=%s AND cloud_workspace_id=%s",
                foreign_scope,
            )
            == foreign_quota
        )
        expected_versions = [version for version in before_versions if version != deleted_version]
        assert versions(observer, binding) == expected_versions
        # A separate exact-version HEAD independently confirms absence, not only
        # a listing. Other versions and historical content remain accessible.
        from botocore.exceptions import ClientError

        with pytest.raises(ClientError) as absent:
            observer.head_object(
                Bucket=binding.bucket, Key=deleted_version[0], VersionId=deleted_version[1]
            )
        assert str(absent.value.response["Error"]["Code"]) in {
            "404",
            "NoSuchKey",
            "NoSuchVersion",
            "NotFound",
        }
        assert quota() == (trigger_value["bytes"], *before_quota[1:])
        mutations = [
            event["api"]
            for event in protocol.trace.events[control_end:collection_end]
            if not event["api"].startswith(("s3.Get", "s3.Head", "s3.List"))
        ]
        assert mutations == ["s3.DeleteObject"]

        # Replay and a later new admission cannot release the original charge twice.
        repeated = client.post(
            protocol.upload_base + "/uploads", json=trigger_value, headers=trigger_headers
        )
        assert repeated.status_code == 201 and repeated.json() == trigger.json()
        next_value = upload_value(b"Later reservation.\n")
        following = client.post(
            protocol.upload_base + "/uploads",
            json=next_value,
            headers=protocol.headers(protocol.session),
        )
        assert following.status_code == 201
        assert quota() == (trigger_value["bytes"] + next_value["bytes"], *before_quota[1:])
        assert versions(observer, binding) == expected_versions
        assert protocol.database.observe(
            "SELECT state,worker_quiescent,spool_cleaned FROM aep.workspace_upload_attempts "
            "WHERE tenant_id=%s AND upload_id=%s AND purpose='gc'",
            (protocol.tenant, orphan_id),
        ) == [("released", True, True)]
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.access_audit WHERE tenant_id=%s "
            "AND record->>'operation'='collect_workspace_upload' AND record->>'resource_id'=%s",
            (protocol.tenant, orphan_id),
        ) == [(1,)]
        for revision, selected in zip(revisions, (first_manifest, empty_manifest), strict=True):
            found = client.get(protocol.upload_base + "/revisions/" + revision["revision_id"])
            assert found.status_code == 200 and found.json()["manifest"] == selected
        downloaded = client.get(protocol.upload_base + "/files/" + history["file_id"] + "/content")
        assert downloaded.status_code == 200 and downloaded.content == history_content
