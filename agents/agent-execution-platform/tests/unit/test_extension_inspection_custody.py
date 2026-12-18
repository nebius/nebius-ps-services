"""Child protocol and real manifest FD checks with an injected child result.

These component tests create no SDK process or network connection. Physical
quiescence is supplied by the child-owner stub; it is not OS reaping proof.
"""

import copy
import hashlib
import os
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.extensions.installation_types import MANIFEST_BYTES, check_summary
from ai_support.extensions.upload_custody import ExtensionCustody, Source, Storage
from ai_support.extensions.upload_types import UploadIntent
from ai_support.s3_io import ChildResult, CustodyError, ObjectStoreBinding
from ai_support.upload_spool import Spool


class ChildBoundary:
    """Inject only the finite child's return boundary, never its interpretation."""

    def __init__(self):
        self.result = ChildResult(None, True)
        self.calls = []

    def run(self, module, payload, end, fds):
        # Retain only public control metadata; credentials are never test output.
        self.calls.append(
            (module, payload["operation"], payload["spool"], payload["version"], end, fds)
        )
        assert len(canonical_json(payload)) < 4096
        return self.result

    def close(self):
        return self.result.local_quiescent


@pytest.fixture
def inspection():
    raw = b'{"untrusted_declaration":"fixture"}'
    spool = Spool(MANIFEST_BYTES)
    spool.write(raw)
    sealed = spool.seal(hashlib.sha256(raw).hexdigest(), len(raw))
    intent = UploadIntent(
        artifact_id="a" * 32,
        scope_digest="b" * 64,
        sha256=hashlib.sha256(b"fixture carrier").hexdigest(),
        size_bytes=15,
    )
    # Native acceptance owns SDK qualification. This fixture injects the child
    # boundary without importing/initializing that unrelated SDK surface.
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
    owner.binding.validate()
    boundary = ChildBoundary()
    owner.children = boundary
    summary = {
        "manifest_digest": sealed.sha256,
        "carrier_digest": intent.sha256,
        "inventory_digest": "c" * 64,
        "order_digest": "d" * 64,
        "file_count": 3,
        "skill_count": 1,
        "scope": "instruction-only-upload-structure",
        "qualified_for_runtime": False,
    }
    try:
        yield SimpleNamespace(
            owner=owner,
            child=boundary,
            spool=spool,
            sealed=sealed,
            intent=intent,
            summary=summary,
            raw=raw,
        )
    finally:
        assert spool.cleanup()
        assert not spool.directory.exists()


def invoke(trial, *, manifest=None, intent=None):
    return trial.owner.inspect_package(
        intent or trial.intent,
        datetime.now(UTC) + timedelta(seconds=20),
        manifest=manifest if manifest is not None else trial.sealed,
        version="retained-version",
    )


def envelope(summary, *, code=None, local_quiescent=True):
    return {"summary": summary, "code": code, "local_quiescent": local_quiescent}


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
        b'{"summary":null,"summary":null,"code":"extension_secret","local_quiescent":true}',
        b" " * 4097,
    ],
)
def test_malformed_or_oversized_child_output_never_becomes_success(inspection, output):
    inspection.child.result = ChildResult(output, True)
    result = invoke(inspection)
    assert result.summary is None and result.code == "extension_custody_unavailable"
    assert result.local_quiescent is True and len(inspection.child.calls) == 1
    assert os.pread(inspection.sealed.fd, len(inspection.raw), 0) == inspection.raw


def test_valid_child_json_over_the_wire_bound_is_still_rejected(inspection):
    output = canonical_json(envelope(inspection.summary)) + b" " * 4096
    inspection.child.result = ChildResult(output, True)
    result = invoke(inspection)
    assert result.summary is None and result.code == "extension_custody_unavailable"


def test_manifest_at_size_limit_is_borrowed_as_fd_in_a_small_control_message(inspection):
    """Protocol transport only; the injected child does not validate this JSON."""
    raw = b'{"data":"' + b"x" * (MANIFEST_BYTES - 11) + b'"}'
    assert len(raw) == MANIFEST_BYTES
    spool = Spool(MANIFEST_BYTES)
    try:
        spool.write(raw)
        sealed = spool.seal(hashlib.sha256(raw).hexdigest(), len(raw))
        summary = dict(inspection.summary, manifest_digest=sealed.sha256)
        inspection.child.result = ChildResult(canonical_json(envelope(summary)), True)
        result = invoke(inspection, manifest=sealed)
        assert result.summary == summary
        assert inspection.child.calls[0][5] == (sealed.fd,)
        assert os.pread(sealed.fd, 10, 0) == raw[:10]
    finally:
        assert spool.cleanup()


@pytest.mark.parametrize(
    "fault",
    ["extra-field", "missing-field", "unknown-code", "success-and-error", "nonboolean-quiet"],
)
def test_child_envelope_is_closed_and_success_cannot_carry_an_error(inspection, fault):
    value = envelope(inspection.summary)
    if fault == "extra-field":
        value["activated"] = True
    elif fault == "missing-field":
        del value["code"]
    elif fault == "unknown-code":
        value.update(summary=None, code="unexpected_failure")
    elif fault == "success-and-error":
        value["code"] = "extension_secret"
    else:
        value["local_quiescent"] = 1
    inspection.child.result = ChildResult(canonical_json(value), True)
    result = invoke(inspection)
    assert result.summary is None and result.code == "extension_custody_unavailable"


@pytest.mark.parametrize(
    "field,value",
    [
        ("manifest_digest", "e" * 64),
        ("carrier_digest", "f" * 64),
        ("inventory_digest", "not-a-digest"),
        ("order_digest", "A" * 64),
        ("file_count", True),
        ("file_count", 501),
        ("skill_count", 0),
        ("skill_count", "1"),
        ("scope", "runtime-qualified"),
        ("qualified_for_runtime", True),
        ("qualified_for_runtime", 0),
    ],
)
def test_summary_cannot_substitute_identity_or_claim_runtime_authority(inspection, field, value):
    summary = dict(inspection.summary, **{field: value})
    assert not check_summary(summary, inspection.sealed.sha256, inspection.intent.sha256)
    inspection.child.result = ChildResult(canonical_json(envelope(summary)), True)
    result = invoke(inspection)
    assert result.summary is None and result.code == "extension_custody_unavailable"


@pytest.mark.parametrize("fault", ["extra", "missing", "array"])
def test_summary_has_only_the_declared_compact_fields(inspection, fault):
    summary = copy.deepcopy(inspection.summary)
    if fault == "extra":
        summary["manifest_json"] = {"untrusted": "content"}
    elif fault == "missing":
        del summary["qualified_for_runtime"]
    else:
        summary = list(summary)
    assert not check_summary(summary, inspection.sealed.sha256, inspection.intent.sha256)
    inspection.child.result = ChildResult(canonical_json(envelope(summary)), True)
    assert invoke(inspection).summary is None


@pytest.mark.parametrize("reported,owned", [(True, False), (False, True), (True, True)])
def test_only_child_owner_observation_controls_physical_quiescence(inspection, reported, owned):
    inspection.child.result = ChildResult(
        canonical_json(envelope(inspection.summary, local_quiescent=reported)), owned
    )
    assert check_summary(inspection.summary, inspection.sealed.sha256, inspection.intent.sha256)
    result = invoke(inspection)
    assert result.summary == inspection.summary and result.code is None
    assert result.summary["qualified_for_runtime"] is False
    assert result.local_quiescent is owned
    call = inspection.child.calls[0]
    assert call[0:2] == ("ai_support.extensions.upload_custody", "inspect")
    assert call[2] == {
        "fd": inspection.sealed.fd,
        "bytes": len(inspection.raw),
        "sha256": inspection.sealed.sha256,
    }
    assert call[3] == "retained-version" and call[5] == (inspection.sealed.fd,)
    assert inspection.owner.close() is owned


@pytest.mark.parametrize(
    "code", ["extension_invalid_package", "extension_secret", "extension_custody_unavailable"]
)
def test_closed_failure_codes_survive_without_success_summary(inspection, code):
    inspection.child.result = ChildResult(canonical_json(envelope(None, code=code)), True)
    result = invoke(inspection)
    assert result.summary is None and result.code == code and result.local_quiescent


@pytest.mark.parametrize("size", [0, MANIFEST_BYTES + 1])
def test_manifest_descriptor_limits_precede_child_dispatch(inspection, size):
    result = invoke(inspection, manifest=replace(inspection.sealed, bytes=size))
    assert result.summary is None and result.code == "extension_custody_unavailable"
    assert result.local_quiescent and not inspection.child.calls


@pytest.mark.parametrize("fault", ["writable", "public-mode", "hard-link", "nonregular", "untyped"])
def test_manifest_requires_private_readonly_regular_descriptor(inspection, fault):
    extra_fd, linked = None, None
    sealed = inspection.sealed
    try:
        if fault == "writable":
            os.chmod(inspection.spool.path, 0o600)
            extra_fd = os.open(inspection.spool.path, os.O_RDWR)
            sealed = replace(sealed, fd=extra_fd)
        elif fault == "public-mode":
            os.chmod(inspection.spool.path, 0o444)
        elif fault == "hard-link":
            linked = inspection.spool.directory / "alias"
            os.link(inspection.spool.path, linked)
        elif fault == "nonregular":
            extra_fd = os.open(inspection.spool.directory, os.O_RDONLY)
            sealed = replace(sealed, fd=extra_fd)
        else:
            sealed = SimpleNamespace(fd=sealed.fd, bytes=sealed.bytes, sha256=sealed.sha256)
        result = invoke(inspection, manifest=sealed)
        assert result.summary is None and result.code == "extension_custody_unavailable"
        assert result.local_quiescent and not inspection.child.calls
        assert os.fstat(inspection.spool.fd).st_ino == inspection.spool.identity[1]
    finally:
        if extra_fd is not None:
            os.close(extra_fd)
        if linked is not None:
            linked.unlink()


@pytest.mark.parametrize("fault", ["digest", "length", "changed-during-read"])
def test_child_side_manifest_verification_precedes_any_object_request(
    inspection, monkeypatch, fault
):
    """Real FD/content checks; transport is a sentinel, never an SDK process."""
    storage = object.__new__(Storage)
    storage.deadline = time.monotonic() + 20
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Manifest custody must be checked before object I/O")

    storage.call = forbidden
    sealed = inspection.sealed
    if fault == "digest":
        sealed = replace(sealed, sha256="f" * 64)
    elif fault == "length":
        sealed = replace(sealed, bytes=sealed.bytes + 1)
    else:
        original, changed = Source.read, []

        def read(source, *args, **kwargs):
            result = original(source, *args, **kwargs)
            if result and not changed:
                metadata = os.stat(inspection.spool.path)
                os.utime(
                    inspection.spool.path,
                    ns=(metadata.st_atime_ns, metadata.st_mtime_ns + 1_000_000),
                )
                changed.append(True)
            return result

        monkeypatch.setattr(Source, "read", read)
    with pytest.raises(CustodyError, match="Manifest custody changed"):
        storage.inspect_package(inspection.intent, "retained-version", sealed)
    assert not calls
    assert os.fstat(inspection.spool.fd).st_ino == inspection.spool.identity[1]
