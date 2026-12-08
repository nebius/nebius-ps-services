"""Real ZIP/FD qualification with injected transport and child-return boundaries.

These controls do not launch an SDK process or prove OS reaping. Native tests
exercise that owner separately; this module verifies interpretation and custody.
"""

import copy
import io
import os
import time
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from tests.unit.test_extension_package_validation import FILES, archive, digest, manifest, skill

from ai_support.contracts import canonical_json, strict_json
from ai_support.extensions.package_validation import (
    inspect_upload_package,
    project_instruction_inventory,
)
from ai_support.extensions.qualification_types import (
    QUALIFICATION_REPORT_BYTES,
    QUALIFICATION_RESPONSE_BYTES,
    QUALIFICATION_SCOPE,
    QualificationObservation,
    check_qualification_summary,
)
from ai_support.extensions.upload_custody import ExtensionCustody, Storage
from ai_support.extensions.upload_types import UploadIntent
from ai_support.s3_io import ChildResult, ObjectStoreBinding
from ai_support.upload_spool import Spool


def package():
    carrier = archive()
    value = manifest(carrier)
    # Declaration order deliberately differs from dependency and path order.
    value["components"] = [
        skill("second", ["beta/SKILL.md"], FILES, carrier, dependencies=("first",)),
        skill("first", ["alpha/notes.txt", "alpha/SKILL.md"], FILES, carrier),
    ]
    return canonical_json(value), carrier


def full_summary(raw, carrier):
    inspected = inspect_upload_package(raw, carrier)
    files = [asdict(row) for row in inspected.files]
    order = list(inspected.skill_order)
    return {
        "manifest_digest": inspected.manifest_digest,
        "carrier_digest": inspected.carrier_digest,
        "inventory_digest": digest(canonical_json(files)),
        "order_digest": digest(canonical_json(order)),
        "file_count": len(files),
        "skill_count": len(order),
        "scope": QUALIFICATION_SCOPE,
        "qualified_for_runtime": False,
        "profile": "instruction-only-v1",
        "files": files,
        "skill_order": order,
    }


def compact_summary(summary):
    compact = {key: value for key, value in summary.items() if key not in {"files", "skill_order"}}
    compact["file_sizes"] = [row["size"] for row in summary["files"]]
    return compact


def envelope(summary, *, code=None, local_quiescent=False):
    return canonical_json({"summary": summary, "code": code, "local_quiescent": local_quiescent})


@pytest.fixture
def qualification(request):
    raw, carrier = package()
    summary = full_summary(raw, carrier)
    spool = Spool(1024**2)

    def cleanup():
        assert spool.cleanup()
        assert not spool.directory.exists()

    request.addfinalizer(cleanup)
    spool.write(raw)
    sealed = spool.seal(digest(raw), len(raw))
    owner = object.__new__(ExtensionCustody)
    owner.binding = ObjectStoreBinding(
        storage_binding_id="fixture",
        endpoint_url="https://objects.example.invalid",
        region="fixture-region",
        bucket="fixture-bucket",
        namespace="fixture",
        access_key_id="unused-fixture-placeholder",
        secret_access_key="unused-fixture-placeholder",
    )
    result = SimpleNamespace(
        owner=owner,
        spool=spool,
        sealed=sealed,
        raw=raw,
        carrier=carrier,
        summary=summary,
        intent=UploadIntent(
            artifact_id="a" * 32,
            scope_digest="b" * 64,
            sha256=digest(carrier),
            size_bytes=len(carrier),
        ),
        calls=[],
        after_child=None,
        child_result=ChildResult(envelope(compact_summary(summary)), True),
    )

    def child(module, payload, end, fds):
        assert len(canonical_json(payload)) < 4096
        result.calls.append((module, payload["operation"], payload["version"], end, fds))
        if result.after_child is not None:
            result.after_child()
        return result.child_result

    owner.children = SimpleNamespace(run=child)
    return result


def invoke(trial, *, seconds=20, manifest=None):
    return trial.owner.qualify_package(
        trial.intent,
        datetime.now(UTC) + timedelta(seconds=seconds),
        manifest=trial.sealed if manifest is None else manifest,
        version="retained-version",
    )


def test_complete_projection_is_manifest_bound_and_dependency_ordered(qualification):
    trial = qualification
    files, order = project_instruction_inventory(
        trial.raw, [len(FILES[path]) for path in sorted(FILES)], trial.intent.sha256
    )
    assert files == trial.summary["files"]
    assert order == ["first", "second"]
    observed = invoke(trial)
    assert observed.summary == trial.summary and observed.code is None
    assert observed.local_quiescent is True
    assert trial.calls[0][:3] == (
        "ai_support.extensions.upload_custody",
        "qualify",
        "retained-version",
    )
    assert trial.calls[0][4] == (trial.sealed.fd,)
    assert check_qualification_summary(observed.summary, digest(trial.raw), digest(trial.carrier))
    assert "manifest_digest" not in repr(observed) and "alpha" not in repr(observed)
    with pytest.raises(FrozenInstanceError):
        observed.code = "changed"


@pytest.mark.parametrize(
    "field,value",
    [
        ("manifest_digest", "f" * 64),
        ("carrier_digest", "f" * 64),
        ("inventory_digest", "f" * 64),
        ("order_digest", "f" * 64),
        ("file_count", True),
        ("file_count", 2),
        ("skill_count", 1),
        ("scope", "instruction-only-upload-structure"),
        ("profile", "different"),
        ("qualified_for_runtime", True),
        ("qualified_for_runtime", 0),
        ("file_sizes", [True, 13, 7]),
        ("file_sizes", [22, 13]),
        ("file_sizes", [22, 13, -1]),
        ("file_sizes", [22, 13, 1024**2 + 1]),
        ("file_sizes", "22,13,7"),
        ("file_sizes", [0, 0, 0]),
    ],
)
def test_child_summary_substitution_never_qualifies(qualification, field, value):
    compact = compact_summary(qualification.summary)
    compact[field] = value
    qualification.child_result = ChildResult(envelope(compact), True)
    observed = invoke(qualification)
    assert observed.summary is None and observed.code == "extension_custody_unavailable"
    assert observed.local_quiescent is True


@pytest.mark.parametrize(
    "output",
    [
        None,
        b"",
        b"{",
        b"[]",
        b"null",
        b"\xff",
        b'{"summary":NaN}',
        b'{"summary":null,"summary":null,"code":"extension_secret","local_quiescent":false}',
        b" " * (QUALIFICATION_RESPONSE_BYTES + 1),
    ],
)
def test_qualification_child_protocol_is_bounded_and_strict(qualification, output):
    qualification.child_result = ChildResult(output, True)
    observed = invoke(qualification)
    assert observed.summary is None and observed.code == "extension_custody_unavailable"
    assert observed.local_quiescent is True


@pytest.mark.parametrize(
    "fault",
    [
        "extra-summary",
        "missing-summary",
        "error-success",
        "extra-envelope",
        "quiet-type",
        "oversized",
    ],
)
def test_qualification_envelopes_are_closed(qualification, fault):
    compact = compact_summary(qualification.summary)
    value = {"summary": compact, "code": None, "local_quiescent": False}
    if fault == "extra-summary":
        compact["files"] = qualification.summary["files"]
    elif fault == "missing-summary":
        del compact["file_sizes"]
    elif fault == "error-success":
        value["code"] = "extension_secret"
    elif fault == "extra-envelope":
        value["private"] = "unexpected"
    elif fault == "quiet-type":
        value["local_quiescent"] = 0
    output = canonical_json(value)
    if fault == "oversized":
        output += b" " * QUALIFICATION_RESPONSE_BYTES
    qualification.child_result = ChildResult(output, True)
    assert invoke(qualification).summary is None


@pytest.mark.parametrize("reported,owned", [(True, False), (False, False), (False, True)])
def test_unquiet_child_owner_cannot_produce_success(qualification, reported, owned):
    qualification.child_result = ChildResult(
        envelope(compact_summary(qualification.summary), local_quiescent=reported), owned
    )
    observed = invoke(qualification)
    assert observed.local_quiescent is owned
    assert (observed.summary is not None) is owned
    if not owned:
        assert observed.code == "extension_custody_unavailable"


@pytest.mark.parametrize("seconds", [-1, 301, 600])
def test_qualification_deadline_cannot_inherit_longer_transfer_limit(qualification, seconds):
    observed = invoke(qualification, seconds=seconds)
    assert observed.summary is None and observed.local_quiescent is True
    assert not qualification.calls


def test_manifest_fingerprint_is_checked_after_child_return(qualification):
    def change():
        info = os.stat(qualification.spool.path)
        os.utime(qualification.spool.path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000))

    qualification.after_child = change
    observed = invoke(qualification)
    assert observed.summary is None and observed.code == "extension_custody_unavailable"


def test_manifest_substitution_is_rejected_before_dispatch(qualification):
    observed = invoke(qualification, manifest=replace(qualification.sealed, sha256="e" * 64))
    assert observed.summary is None and observed.local_quiescent is True
    assert not qualification.calls


def test_same_zip_with_another_manifest_cannot_reuse_the_first_report(qualification):
    value = strict_json(qualification.raw)
    value["version"] = "another-manifest-over-identical-carrier"
    raw = canonical_json(value)
    spool = Spool(1024**2)
    try:
        spool.write(raw)
        sealed = spool.seal(digest(raw), len(raw))
        observed = invoke(qualification, manifest=sealed)
        assert observed.summary is None and observed.code == "extension_custody_unavailable"
        assert digest(raw) != qualification.summary["manifest_digest"]
        assert value["source"]["digest"] == qualification.summary["carrier_digest"]
    finally:
        assert spool.cleanup()


def test_expired_child_return_has_no_success_but_keeps_physical_return(qualification, monkeypatch):
    def advance():
        observed_end = qualification.calls[-1][3]
        monkeypatch.setattr(
            "ai_support.extensions.upload_custody.time.monotonic", lambda: observed_end + 1
        )

    qualification.after_child = advance
    observed = invoke(qualification)
    assert observed.summary is None and observed.local_quiescent is True
    assert observed.code == "extension_custody_unavailable"


def test_maximum_inventory_uses_bounded_compact_sizes_without_paths():
    files = {f"s{i:03d}/SKILL.md": b"# Instruction\n" for i in range(500)}
    carrier = archive(files)
    raw = canonical_json(manifest(carrier, files))
    full = full_summary(raw, carrier)
    compact = compact_summary(full)
    assert full["file_count"] == 500 and full["skill_count"] == 1
    assert len(envelope(compact)) <= QUALIFICATION_RESPONSE_BYTES
    assert len(canonical_json(full)) > QUALIFICATION_RESPONSE_BYTES
    assert b"s000/SKILL.md" not in envelope(compact)
    assert check_qualification_summary(full, digest(raw), digest(carrier))
    projected, order = project_instruction_inventory(raw, compact["file_sizes"], digest(carrier))
    assert projected == full["files"] and order == full["skill_order"]


@pytest.mark.parametrize(
    "code", ["extension_invalid_package", "extension_secret", "extension_custody_unavailable"]
)
def test_finite_child_failures_are_preserved(qualification, code):
    qualification.child_result = ChildResult(envelope(None, code=code), True)
    observed = invoke(qualification)
    assert observed == QualificationObservation(code=code, local_quiescent=True)


@pytest.mark.parametrize(
    "fault", ["version", "type", "length", "metadata", "truncated", "changed", "extra"]
)
def test_child_rechecks_exact_carrier_custody_and_closes_body(qualification, fault):
    storage = object.__new__(Storage)
    storage.binding = qualification.owner.binding
    storage.deadline = time.monotonic() + 20
    carrier = qualification.carrier
    if fault == "truncated":
        carrier = carrier[:-1]
    elif fault == "changed":
        carrier = b"x" + carrier[1:]
    elif fault == "extra":
        carrier += b"x"
    body = io.BytesIO(carrier)
    response = {
        "VersionId": "retained-version",
        "ContentType": "application/zip",
        "ContentLength": qualification.intent.size_bytes,
        "Metadata": Storage.metadata(qualification.intent),
        "Body": body,
    }
    if fault in {"version", "type", "length", "metadata"}:
        response[
            {
                "version": "VersionId",
                "type": "ContentType",
                "length": "ContentLength",
                "metadata": "Metadata",
            }[fault]
        ] = None
    calls = []

    def get(operation, **kwargs):
        calls.append((operation, kwargs))
        return response

    storage.call = get
    observed = storage.qualify_package(
        qualification.intent, "retained-version", qualification.sealed
    )
    assert observed.summary is None and observed.code == "extension_custody_unavailable"
    assert body.closed and calls == [
        ("get_object", {"Key": "fixture/extensions/" + "a" * 32, "VersionId": "retained-version"})
    ]


def test_child_runs_bounded_parser_then_returns_only_sizes_and_independent_digests(qualification):
    storage = object.__new__(Storage)
    storage.binding = qualification.owner.binding
    storage.deadline = time.monotonic() + 20
    body = io.BytesIO(qualification.carrier)
    storage.call = lambda *args, **kwargs: {
        "VersionId": "retained-version",
        "ContentType": "application/zip",
        "ContentLength": qualification.intent.size_bytes,
        "Metadata": Storage.metadata(qualification.intent),
        "Body": body,
    }
    observed = storage.qualify_package(
        qualification.intent, "retained-version", qualification.sealed
    )
    assert observed.summary == compact_summary(qualification.summary)
    assert observed.local_quiescent is False and body.closed
    assert len(envelope(observed.summary)) < QUALIFICATION_RESPONSE_BYTES
    assert b"alpha/SKILL.md" not in envelope(observed.summary)


@pytest.mark.parametrize(
    "fault",
    [
        "file-extra",
        "size-bool",
        "size-huge",
        "path-order",
        "duplicate",
        "digest",
        "skill-order",
        "missing",
        "unicode",
    ],
)
def test_full_private_summary_rejects_malformed_inventory(qualification, fault):
    value = copy.deepcopy(qualification.summary)
    if fault == "file-extra":
        value["files"][0]["content"] = "private text"
    elif fault == "size-bool":
        value["files"][0]["size"] = True
    elif fault == "size-huge":
        value["files"][0]["size"] = 1024**2 + 1
    elif fault == "path-order":
        value["files"].reverse()
    elif fault == "duplicate":
        value["files"][1] = value["files"][0]
    elif fault == "digest":
        value["files"][0]["sha256"] = "A" * 64
    elif fault == "skill-order":
        value["skill_order"] = ["first", "first"]
    elif fault == "missing":
        del value["profile"]
    else:
        value["files"][0]["skill_id"] = "\ud800"
        value["skill_order"][0] = "\ud800"
    assert not check_qualification_summary(
        value, digest(qualification.raw), digest(qualification.carrier)
    )


def test_full_report_bound_is_enforced_independently_of_digest_consistency():
    files = [
        {
            "path": f"s{i:03d}/SKILL.md",
            "skill_id": f"{i:03d}" + "\U0001f600" * 509,
            "sha256": "a" * 64,
            "size": 1,
        }
        for i in range(500)
    ]
    order = [row["skill_id"] for row in files]
    value = {
        "manifest_digest": "b" * 64,
        "carrier_digest": "c" * 64,
        "inventory_digest": digest(canonical_json(files)),
        "order_digest": digest(canonical_json(order)),
        "file_count": 500,
        "skill_count": 500,
        "scope": QUALIFICATION_SCOPE,
        "qualified_for_runtime": False,
        "profile": "instruction-only-v1",
        "files": files,
        "skill_order": order,
    }
    assert len(canonical_json(value)) > QUALIFICATION_REPORT_BYTES
    assert not check_qualification_summary(value, "b" * 64, "c" * 64)
