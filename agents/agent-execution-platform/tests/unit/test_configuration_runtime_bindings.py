"""Fixed package resource and signed runner declarations; no OCI equivalence."""

import copy
import dataclasses
import os
import threading
import traceback

import pytest
from tests.unit.test_configuration_assembly import inputs as inputs
from tests.unit.test_configuration_model_artifacts import (
    UNIT_RUNTIME_LOCK,
    change,
    check,
    sha,
)
from tests.unit.test_configuration_model_artifacts import content as content
from tests.unit.test_configuration_references import arguments

from ai_support import configuration_artifacts as facade
from ai_support import configuration_model_artifacts as owner
from ai_support.configuration_references import _check_configuration_references

LIMIT = 1024 * 1024


def test_selected_runner_and_raw_lock_are_private_immutable(content):
    before = copy.deepcopy(content)
    result = check(content)
    assert result.runtime_lock_bytes == UNIT_RUNTIME_LOCK
    assert result.runtime_lock_sha256 == sha(UNIT_RUNTIME_LOCK)
    assert result.runner_artifact == ("image:aep-agent-runner", "a" * 64)
    assert result.qualified_for_runtime is False
    assert not hasattr(result, "dependency_closure_verified")
    assert "ordinary-wheel" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.runtime_lock_bytes = b"different"
    assert content == before


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate_equal",
        "duplicate_different",
        "kind",
        "origin",
        "transport",
        "digest_kind",
        "platform_empty",
        "platform_arm",
        "platform_duplicate",
        "platform_mixed",
        "digest",
        "prefixed_digest",
        "uppercase_digest",
    ],
)
def test_entire_runner_family_precedes_digest_filter(content, case):
    _, _, manifest, _ = content
    runner = next(
        row for row in manifest["artifacts"] if row["catalog_id"] == "image:aep-agent-runner"
    )
    if case == "missing":
        manifest["artifacts"].remove(runner)
    elif case.startswith("duplicate_"):
        extra = copy.deepcopy(runner)
        extra.update(artifact_id="different-runner", version="0.0.99")
        if case == "duplicate_different":
            extra["digest"] = "b" * 64
        manifest["artifacts"].append(extra)
    elif case in {"kind", "origin", "transport", "digest_kind"}:
        runner[case] = {
            "kind": "policy",
            "origin": "third_party",
            "transport": "https",
            "digest_kind": "blob",
        }[case]
    elif case.startswith("platform_"):
        runner["platforms"] = {
            "platform_empty": [],
            "platform_arm": ["linux/arm64"],
            "platform_duplicate": ["linux/amd64", "linux/amd64"],
            "platform_mixed": ["linux/amd64", "linux/arm64"],
        }[case]
    else:
        runner["digest"] = {
            "digest": "b" * 64,
            "prefixed_digest": "sha256:" + "a" * 64,
            "uppercase_digest": "A" * 64,
        }[case]
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


def test_lock_identity_is_the_complete_raw_resource(content):
    from ai_support.contracts import strict_json

    policy = strict_json(content[3]["model-policy"])
    policy["sdk_policy"]["dependency_closure_sha256"] = sha(UNIT_RUNTIME_LOCK.rstrip())
    change(content, "model-policy", policy)
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


def test_matching_other_image_family_cannot_supply_runner(content):
    _, _, manifest, _ = content
    runner = next(
        row for row in manifest["artifacts"] if row["catalog_id"] == "image:aep-agent-runner"
    )
    runner["catalog_id"] = "image:aep-api"
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


def test_empty_selection_still_observes_lock_without_runner(content):
    profile, _, manifest, blobs = content
    profile["spec"]["model_profiles"] = []
    manifest["artifacts"] = [
        row for row in manifest["artifacts"] if row["catalog_id"] != "image:aep-agent-runner"
    ]
    blobs.clear()
    result = check(content)
    assert result.runner_artifact is None
    assert result.artifacts == result.wire_references == ()
    assert result.runtime_lock_bytes == UNIT_RUNTIME_LOCK
    assert result.runtime_lock_sha256 == sha(UNIT_RUNTIME_LOCK)
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("raw", [b"", b"x" * (LIMIT + 1), bytearray(b"x"), "x"])
def test_private_checker_requires_bounded_immutable_lock_even_when_empty(content, raw):
    profile, registry, manifest, blobs = content
    profile["spec"]["model_profiles"] = []
    blobs.clear()
    args = arguments(profile, registry, manifest)
    references = _check_configuration_references(**args)
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        owner._check_model_artifacts(
            artifacts=blobs,
            raw_manifest=args["raw_manifest"],
            raw_registry=args["raw_registry"],
            references=references,
            schema_snapshot=args["schema_snapshot"],
            runtime_lock_bytes=raw,
        )


@pytest.mark.parametrize("case", ["absent", "empty", "oversized", "directory", "symlink", "fifo"])
def test_fixed_resource_rejects_invalid_files_without_fallback(tmp_path, monkeypatch, case):
    package = tmp_path / "private-resource-sentinel"
    package.mkdir()
    lock = package / "agent-runtime.uv.lock"
    if case == "empty":
        lock.write_bytes(b"")
    elif case == "oversized":
        lock.write_bytes(b"x" * (LIMIT + 1))
    elif case == "directory":
        lock.mkdir()
    elif case == "symlink":
        target = tmp_path / "other-lock"
        target.write_bytes(UNIT_RUNTIME_LOCK)
        lock.symlink_to(target)
    elif case == "fifo":
        os.mkfifo(lock)
    # A checkout-like lock is never consulted when the fixed package file fails.
    (package / "uv.lock").write_bytes(UNIT_RUNTIME_LOCK)
    monkeypatch.setattr(facade, "DATA", package)
    with pytest.raises(ValueError, match="^configuration_runtime_lock_resource$") as error:
        facade._capture_runtime_lock(cancel_event=threading.Event())
    assert "private-resource-sentinel" not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("size", [1, LIMIT])
def test_resource_is_opaque_bounded_raw_bytes(inputs, monkeypatch, size):
    lock = facade.DATA / "agent-runtime.uv.lock"
    raw = b"x" * size
    lock.write_bytes(raw)
    original = facade.os.open
    opened = []

    def opened_file(path, flags, *args, **kwargs):
        opened.append((path, flags))
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(facade.os, "open", opened_file)
    assert facade._capture_runtime_lock(cancel_event=threading.Event()) == raw
    assert len(opened) == 1 and opened[0][0] == lock
    assert opened[0][1] & os.O_NOFOLLOW and opened[0][1] & os.O_NONBLOCK


@pytest.mark.parametrize("change_kind", ["same_inode", "replace_path"])
def test_resource_mutation_during_descriptor_read_is_refused(inputs, monkeypatch, change_kind):
    lock = facade.DATA / "agent-runtime.uv.lock"
    original = facade.os.fdopen
    reads = []

    class Stream:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            reads.append(size)
            result = self.stream.read(size)
            if change_kind == "replace_path":
                replacement = lock.with_name("replacement")
                replacement.write_bytes(b"new resource")
                replacement.replace(lock)
            else:
                lock.write_bytes(b"new resource")
            return result

    monkeypatch.setattr(facade.os, "fdopen", lambda *a, **k: Stream(original(*a, **k)))
    with pytest.raises(ValueError, match="^configuration_runtime_lock_resource$"):
        facade._capture_runtime_lock(cancel_event=threading.Event())
    assert reads == [LIMIT + 1]


def test_fixed_capture_occurs_once_before_original_signature_paths(inputs, monkeypatch):
    event = threading.Event()
    captures = []
    original = facade._capture_runtime_lock

    def capture(*, cancel_event):
        assert cancel_event is event
        raw = original(cancel_event=cancel_event)
        captures.append(raw)
        return raw

    class ReachedCrypto(Exception):
        pass

    def assemble(**kwargs):
        assert kwargs["cancel_event"] is event
        assert captures == [UNIT_RUNTIME_LOCK]
        assert "runtime_lock_bytes" not in kwargs
        raise ReachedCrypto

    monkeypatch.setattr(facade, "_capture_runtime_lock", capture)
    monkeypatch.setattr(facade, "_assemble_configuration", assemble)
    with pytest.raises(ReachedCrypto):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=(facade.DATA / "current-human-access.json").read_bytes(),
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=event,
        )


def test_missing_resource_refuses_before_either_signature(inputs, monkeypatch):
    (facade.DATA / "agent-runtime.uv.lock").unlink()
    monkeypatch.setattr(
        facade, "_assemble_configuration", lambda **_: pytest.fail("signature reached")
    )
    with pytest.raises(ValueError, match="^configuration_runtime_lock_resource$"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize(
    "field",
    [
        "runtime_lock_bytes",
        "runtime_lock_path",
        "packaged_runtime_lock",
        "runner_artifact",
        "installed_lock_digest",
    ],
)
def test_no_public_resource_or_verification_override(inputs, field):
    with pytest.raises(TypeError, match="unexpected keyword"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=b"{}",
            **inputs,
            **{field: object()},
            cancel_event=threading.Event(),
        )
