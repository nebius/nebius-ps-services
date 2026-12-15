"""Composition tests with an explicit unit-only authentication seam.

These tests exercise concrete archive bytes and the real payload reader. They
do not claim signature-chain proof; independently signed cases live separately.
"""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import io
import json
import os
import tarfile
import threading
import time
from types import SimpleNamespace

import pytest

from ai_support import release_archives
from ai_support import release_chart_dependencies as owner
from ai_support.boundaries._common import Budget, Denied
from ai_support.chart_dependency_contract import ChartDependencyError

REPOSITORY = "https://example.invalid/charts"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dependency(name, alias=None):
    row = {"name": name, "version": "1.0.0", "repository": REPOSITORY}
    if alias is not None:
        row["alias"] = alias
    return row


def archive(name, dependencies=(), members=(), *, directories=(), metadata=None):
    # JSON is an accepted YAML subset. These small ASCII-only rows preserve the
    # specified Go struct field order; no product lock encoder is used here.
    requested = list(dependencies)
    body = metadata or {"apiVersion": "v2", "name": name, "version": "1.0.0"}
    if requested:
        body = {**body, "dependencies": requested}
    files = [("Chart.yaml", json.dumps(body).encode())]
    if requested:
        locked = [{key: row[key] for key in ("name", "version", "repository")} for row in requested]
        hash_input = json.dumps([requested, locked], separators=(",", ":")).encode()
        lock = {
            "generated": "2026-01-01T00:00:00Z",
            "digest": "sha256:" + digest(hash_input),
            "dependencies": locked,
        }
        files.append(("Chart.lock", json.dumps(lock).encode()))
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path, content in [*files, *members]:
            entry = tarfile.TarInfo(name + "/" + path)
            entry.size = len(content)
            tar.addfile(entry, io.BytesIO(content))
        for path in directories:
            entry = tarfile.TarInfo(name + "/" + path)
            entry.type = tarfile.DIRTYPE
            tar.addfile(entry)
    return gzip.compress(buffer.getvalue(), mtime=0)


def artifact(artifact_id, name, data, dependencies=(), *, origin="upstream_vendor"):
    return {
        "artifact_id": artifact_id,
        "kind": "chart",
        "name": name,
        "version": "1.0.0",
        "origin": origin,
        "archive_digest": digest(data),
        "dependencies": list(dependencies),
    }


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    calls = []

    def authenticate(**arguments):
        calls.append(arguments)
        return SimpleNamespace(
            inventory=SimpleNamespace(
                manifest=SimpleNamespace(manifest_bytes=arguments["raw_manifest"])
            )
        )

    monkeypatch.setattr(owner, "verify_release_artifacts", authenticate)

    def prepare(rows):
        paths = {}
        for row, data in rows:
            name = row["archive_digest"]
            (tmp_path / name).write_bytes(data)
            paths[name] = name
        return {
            "raw_manifest": json.dumps({"artifacts": [row for row, _ in rows]}).encode(),
            "detached_signature": object(),
            "trust_policy": object(),
            "public_key_pem": b"unit public key placeholder",
            "bundle_bytes": b"unit bundle placeholder",
            "cosign_executable": tmp_path / "never-executed",
            "packaging_catalog_bytes": b"unit packaging",
            "deployment_catalog_bytes": b"unit deployment",
            "configuration_schema_bytes": b"unit schema",
            "artifact_root": tmp_path,
            "payload_paths": paths,
            "cancel_event": threading.Event(),
        }

    return prepare, calls


def parent_and_child(*, aliases=False, members=(), directories=()):
    child = archive("child")
    declarations = (
        [dependency("child", "left"), dependency("child", "right")]
        if aliases
        else [dependency("child")]
    )
    parent = archive(
        "parent",
        declarations,
        [("charts/unrelated-filename.tgz", child), *members],
        directories=directories,
    )
    return [
        (artifact("parent", "parent", parent, ["child"]), parent),
        (artifact("child", "child", child), child),
    ]


def test_original_arguments_authenticate_before_payloads_and_are_not_replaced(inputs, monkeypatch):
    prepare, calls = inputs
    arguments = prepare(parent_and_child())
    original = owner._Payloads

    def observe(*args, **kwargs):
        assert len(calls) == 1
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, "_Payloads", observe)
    result = owner.verify_release_chart_dependencies(**arguments)
    assert calls == [arguments]
    assert result.artifacts.inventory.manifest.manifest_bytes == arguments["raw_manifest"]
    with pytest.raises(TypeError):
        owner.verify_release_chart_dependencies(**arguments, verified=True)


def test_authentication_failure_stops_before_archive_read(inputs, monkeypatch):
    prepare, _ = inputs
    arguments = prepare(parent_and_child())

    def refuse(**kwargs):
        raise ValueError("original_signature_refusal")

    def forbidden(*args, **kwargs):
        pytest.fail("payload reader reached after authentication refusal")

    monkeypatch.setattr(owner, "verify_release_artifacts", refuse)
    monkeypatch.setattr(owner, "_Payloads", forbidden)
    with pytest.raises(ValueError, match="^original_signature_refusal$"):
        owner.verify_release_chart_dependencies(**arguments)


def test_aliases_share_physical_package_but_retain_order_and_occurrences(inputs):
    prepare, _ = inputs
    result = owner.verify_release_chart_dependencies(**prepare(parent_and_child(aliases=True)))
    assert [row.artifact_id for row in result.charts] == ["child", "parent"]
    assert [edge.declaration_index for edge in result.edges] == [0, 1]
    assert [edge.effective_name for edge in result.edges] == ["left", "right"]
    assert {edge.child_artifact_id for edge in result.edges} == {"child"}
    assert result.traversed_edge_occurrences == 2
    assert result.edges[0].member_path == "charts/unrelated-filename.tgz"
    assert result.edges[0].repository_declaration_sha256 == digest(REPOSITORY.encode())
    assert result.scope == "authenticated-locked-packaged-chart-closure"
    for name in (
        "evidence_verified",
        "repository_origin_verified",
        "rendering_verified",
        "qualified_for_runtime",
    ):
        assert getattr(result, name) is False
        with pytest.raises(ValueError):
            dataclasses.replace(result, **{name: True})
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.edges = ()
    assert "unit public key" not in repr(result)
    assert "artifacts=" not in repr(result)


def test_all_roots_and_alias_occurrences_are_walked_even_with_cached_bytes(inputs):
    prepare, _ = inputs
    leaf = archive("leaf")
    middle = archive("middle", [dependency("leaf")], [("charts/leaf.tgz", leaf)])
    root = archive(
        "root",
        [dependency("middle", "left"), dependency("middle", "right")],
        [("charts/middle.tgz", middle)],
    )
    rows = [
        (artifact("leaf", "leaf", leaf), leaf),
        (artifact("middle", "middle", middle, ["leaf"]), middle),
        (artifact("root", "root", root, ["middle"]), root),
    ]
    result = owner.verify_release_chart_dependencies(**prepare(rows))
    assert len(result.edges) == 3
    assert result.traversed_edge_occurrences == 5


def test_actual_payload_is_reopened_and_rehashed_after_authentication(inputs, monkeypatch):
    prepare, calls = inputs
    arguments = prepare(parent_and_child())
    original = owner.verify_release_artifacts

    def mutate(**kwargs):
        result = original(**kwargs)
        path = next(iter(arguments["payload_paths"].values()))
        (arguments["artifact_root"] / path).write_bytes(b"substituted")
        return result

    monkeypatch.setattr(owner, "verify_release_artifacts", mutate)
    with pytest.raises(ValueError, match="^payload_digest$"):
        owner.verify_release_chart_dependencies(**arguments)
    assert len(calls) == 1


@pytest.mark.parametrize("mutation", ["missing", "ambiguous", "wrong_name", "wrong_version"])
def test_declarations_must_join_exactly_one_signed_child(inputs, mutation):
    prepare, _ = inputs
    rows = parent_and_child()
    if mutation == "missing":
        rows[0][0]["dependencies"] = []
    elif mutation == "ambiguous":
        duplicate = {**rows[1][0], "artifact_id": "duplicate"}
        rows.append((duplicate, rows[1][1]))
        rows[0][0]["dependencies"].append("duplicate")
    else:
        field = mutation.removeprefix("wrong_")
        rows[1][0][field] = "other" if field == "name" else "2.0.0"
    with pytest.raises(ValueError):
        owner.verify_release_chart_dependencies(**prepare(rows))


def test_identical_unrelated_archive_elsewhere_is_not_ambiguous(inputs):
    prepare, _ = inputs
    rows = parent_and_child()
    rows.append(({**rows[1][0], "artifact_id": "unrelated"}, rows[1][1]))
    result = owner.verify_release_chart_dependencies(**prepare(rows))
    assert len(result.charts) == 3
    assert result.edges[0].child_artifact_id == "child"


def test_other_authenticated_build_dependencies_are_not_helm_children(inputs):
    prepare, _ = inputs
    rows = parent_and_child()
    rows[0][0]["dependencies"].append("other-build-artifact")
    data = b"opaque independently authenticated build artifact"
    build = {**artifact("other-build-artifact", "build", data), "kind": "image"}
    rows.append((build, data))
    result = owner.verify_release_chart_dependencies(**prepare(rows))
    assert len(result.charts) == 2
    assert len(result.edges) == 1


def test_duplicate_physical_identity_is_ambiguous_even_for_identical_bytes(inputs):
    prepare, _ = inputs
    child = archive("child")
    rows = parent_and_child(members=[("charts/duplicate.tgz", child)])
    with pytest.raises(ChartDependencyError, match="^chart_dependency_graph$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


@pytest.mark.parametrize(
    "path", ["charts/loose.txt", "charts/child/Chart.yaml", "charts/_hidden.tgz"]
)
def test_other_charts_content_is_rejected(inputs, path):
    prepare, _ = inputs
    with pytest.raises(ChartDependencyError, match="^chart_dependency_format$"):
        owner.verify_release_chart_dependencies(
            **prepare(parent_and_child(members=[(path, b"opaque")]))
        )


def test_unpacked_empty_directory_rejects_only_in_new_closure_context(inputs):
    prepare, _ = inputs
    rows = parent_and_child(directories=["charts/unpacked/"])
    with pytest.raises(ChartDependencyError, match="^chart_dependency_format$"):
        owner.verify_release_chart_dependencies(**prepare(rows))
    row, data = rows[0]
    observed = release_archives._inspect_chart(
        data, row, Budget.create(), cancel_event=threading.Event()
    )
    assert observed.name == "parent"


def test_empty_charts_directory_and_matching_opaque_sidecar_are_allowed(inputs):
    prepare, _ = inputs
    rows = parent_and_child(
        members=[("charts/unrelated-filename.tgz.prov", b"opaque provenance")],
        directories=["charts/"],
    )
    result = owner.verify_release_chart_dependencies(**prepare(rows))
    assert len(result.edges) == 1
    assert result.evidence_verified is False


def test_orphan_sidecar_is_rejected(inputs):
    prepare, _ = inputs
    rows = parent_and_child(members=[("charts/orphan.tgz.prov", b"opaque provenance")])
    with pytest.raises(ChartDependencyError, match="^chart_dependency_format$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


def test_missing_and_extra_packages_do_not_return_partial_success(inputs):
    prepare, _ = inputs
    child = archive("child")
    missing = archive("parent", [dependency("child")])
    extra = archive("parent", members=[("charts/child.tgz", child)])
    for parent in (missing, extra):
        rows = [
            (artifact("parent", "parent", parent, ["child"]), parent),
            (artifact("child", "child", child), child),
        ]
        with pytest.raises(ChartDependencyError, match="^chart_dependency_graph$"):
            owner.verify_release_chart_dependencies(**prepare(rows))


@pytest.mark.parametrize("path", ["requirements.yaml", "requirements.lock"])
def test_legacy_requirement_files_are_explicitly_unsupported(inputs, path):
    prepare, _ = inputs
    rows = parent_and_child(members=[(path, b"opaque")])
    with pytest.raises(ChartDependencyError, match="^chart_dependency_format$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


def test_cached_archive_rechecks_each_artifact_origin(inputs):
    prepare, _ = inputs
    data = archive("shared")
    rows = [
        (artifact("a-upstream", "shared", data), data),
        (artifact("z-first-party", "shared", data, origin="first_party"), data),
    ]
    with pytest.raises(ValueError, match="^chart_first_party_metadata$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


def test_cached_archive_rechecks_first_party_regular_file_requirements(inputs):
    prepare, _ = inputs
    data = archive(
        "shared",
        metadata={"apiVersion": "v2", "name": "shared", "version": "1.0.0", "appVersion": "2"},
    )
    rows = [
        (artifact("a-upstream", "shared", data), data),
        (artifact("z-first-party", "shared", data, origin="first_party"), data),
    ]
    with pytest.raises(ValueError, match="^chart_first_party_files$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


@pytest.mark.parametrize("field,value", [("name", "different"), ("version", "2.0.0")])
def test_cached_archive_rechecks_artifact_identity(inputs, field, value):
    prepare, _ = inputs
    data = archive("shared")
    other = artifact("z-other", "shared", data)
    other[field] = value
    rows = [(artifact("a-original", "shared", data), data), (other, data)]
    with pytest.raises(ValueError, match="^chart_identity$"):
        owner.verify_release_chart_dependencies(**prepare(rows))


def test_cached_empty_directory_depth_is_rechecked_at_deeper_occurrence(inputs):
    prepare, _ = inputs
    child = archive("child", directories=["a/b/c/"])
    parent = archive("parent", [dependency("child")], [("charts/child.tgz", child)])
    rows = [
        (artifact("a-child", "child", child), child),
        (artifact("z-parent", "parent", parent, ["a-child"]), parent),
    ]
    with pytest.raises(ChartDependencyError, match="^chart_dependency_limit$"):
        owner.verify_release_chart_dependencies(
            **prepare(rows), limits={"max_bytes": 1024**2, "max_members": 100, "max_depth": 5}
        )


def test_private_reader_returns_immutable_files_and_directory_inclusive_depth():
    data = archive("sample", directories=["a/b/c/"])
    row = artifact("sample", "sample", data)
    observed, files, maximum = release_archives._inspect_chart_files(
        data, row, Budget.create(), cancel_event=threading.Event()
    )
    assert maximum == 4
    assert isinstance(files, tuple) and files[0][0] == "Chart.yaml"
    assert observed.files == ("Chart.yaml",)


def test_distinct_archives_share_one_member_budget(inputs):
    prepare, _ = inputs
    rows = parent_and_child()
    with pytest.raises(ChartDependencyError, match="^chart_dependency_limit$"):
        owner.verify_release_chart_dependencies(
            **prepare(rows), limits={"max_bytes": 1024**2, "max_members": 3, "max_depth": 8}
        )


def test_observation_bound_is_enforced_before_return(inputs, monkeypatch):
    prepare, _ = inputs
    monkeypatch.setattr(owner, "_MAX_OBSERVATION_BYTES", 32)
    with pytest.raises(ChartDependencyError, match="^chart_dependency_limit$"):
        owner.verify_release_chart_dependencies(**prepare(parent_and_child()))


@pytest.mark.parametrize("outcome", ["success", "cancel", "deadline", "graph"])
def test_payload_root_closes_on_all_exit_paths(inputs, monkeypatch, outcome):
    prepare, _ = inputs
    arguments = prepare(parent_and_child())
    descriptors = []
    original = owner._Payloads

    def observe(*args, **kwargs):
        payloads = original(*args, **kwargs)
        descriptors.append(payloads.root)
        return payloads

    monkeypatch.setattr(owner, "_Payloads", observe)
    walk = owner._Closure.walk

    def interrupt(self, *args, **kwargs):
        if outcome == "cancel":
            arguments["cancel_event"].set()
        elif outcome == "deadline":
            self.budget.deadline = time.monotonic() - 1
        elif outcome == "graph":
            raise ChartDependencyError("chart_dependency_graph")
        return walk(self, *args, **kwargs)

    monkeypatch.setattr(owner._Closure, "walk", interrupt)
    if outcome == "success":
        owner.verify_release_chart_dependencies(**arguments)
    else:
        error = RuntimeError if outcome == "cancel" else ChartDependencyError
        code = "verification_cancelled" if outcome == "cancel" else "chart_dependency_" + outcome
        with pytest.raises(error, match="^" + code + "$"):
            owner.verify_release_chart_dependencies(**arguments)
    assert len(descriptors) == 1
    with pytest.raises(OSError):
        os.fstat(descriptors[0])


def test_occurrence_ceiling_is_independent_of_unique_edge_count(inputs, monkeypatch):
    prepare, _ = inputs
    monkeypatch.setattr(owner, "_MAX_EDGES", 1)
    with pytest.raises(ChartDependencyError, match="^chart_dependency_limit$"):
        owner.verify_release_chart_dependencies(**prepare(parent_and_child(aliases=True)))


def test_guarded_budget_checks_cancellation_inside_tar_operations():
    event = threading.Event()
    budget = owner._ClosureBudget(Budget.create().limits, event, time.monotonic() + 120)
    event.set()
    for operation in (
        lambda: budget.size(1, "archive"),
        lambda: budget.take(1, "archive"),
        lambda: budget.member(1),
    ):
        with pytest.raises(RuntimeError, match="^verification_cancelled$"):
            operation()


def test_final_cancellation_guard_runs_after_owned_root_is_closed(inputs, monkeypatch):
    prepare, _ = inputs
    arguments = prepare(parent_and_child())
    real_payloads = owner._Payloads
    real_close = os.close
    owned = []

    def capture(*args, **kwargs):
        payloads = real_payloads(*args, **kwargs)
        owned.append(payloads.root)
        return payloads

    def close(descriptor):
        real_close(descriptor)
        if descriptor in owned:
            arguments["cancel_event"].set()

    monkeypatch.setattr(owner, "_Payloads", capture)
    monkeypatch.setattr(owner.os, "close", close)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner.verify_release_chart_dependencies(**arguments)
    with pytest.raises(OSError):
        os.fstat(owned[0])


def test_legacy_reader_still_rejects_local_member_depth():
    data = archive("sample", directories=["a/b/c/"])
    with pytest.raises(Denied):
        release_archives._inspect_chart(
            data,
            artifact("sample", "sample", data),
            Budget.create({"max_bytes": 1024**2, "max_members": 100, "max_depth": 3}),
            cancel_event=threading.Event(),
        )
