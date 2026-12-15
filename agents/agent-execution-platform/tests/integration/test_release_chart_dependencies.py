"""Actual signed originals; repeat unchanged against source and an installed wheel.

No authentication stub supplies accepted inputs. Locators are inert metadata;
the local verifier uses only explicitly supplied keys, bundles and payloads.
"""

from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.fixtures.release_chart_dependencies import (
    FORMAT,
    LOCK_VECTORS,
    assert_result,
    contract_bytes,
    digest,
    edge,
    input_snapshot,
    inspection_cost,
    json_bytes,
    package,
    payload_handles,
    preserved_call,
    release_inputs,
    sign_original,
    vector,
)

from ai_support import chart_dependency_contract as contract
from ai_support import release_archives, release_artifacts
from ai_support import release_chart_dependencies as product

SEMANTIC_CODES = {
    "chart_dependency_format",
    "chart_dependency_lock",
    "chart_dependency_inventory",
    "chart_dependency_graph",
}


@pytest.fixture(scope="module")
def executable():
    value = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not value:
        pytest.skip("Explicit pinned AEP_COSIGN_EXECUTABLE required for original-signature cases")
    return Path(value).resolve(strict=True)


@pytest.fixture(autouse=True)
def package_origins(record_property):
    expected = os.environ.get("AEP_EXPECTED_PACKAGE_ROOT")
    for name, module in (
        ("contract", contract),
        ("composition", product),
        ("artifacts", release_artifacts),
        ("archives", release_archives),
    ):
        origin = Path(module.__file__).resolve(strict=True)
        record_property("chart_dependency_" + name + "_origin", str(origin))
        if expected:
            assert origin.is_relative_to(Path(expected).resolve(strict=True))


def admitted(arguments):
    """Independently prove the earlier owner accepts the exact signed original."""
    result = preserved_call(release_artifacts.verify_release_artifacts, arguments)
    assert result.inventory.manifest.manifest_bytes == arguments["raw_manifest"]
    assert result.inventory.manifest.manifest_sha256 == digest(arguments["raw_manifest"])
    assert result.qualified_for_runtime is False
    return result


def chain(*, aliases=False, leaf_extras=()):
    leaf = package("leaf", extras=leaf_extras)
    middle = package("middle", dependency_vector="leaf", children=[("opaque-leaf.tgz", leaf)])
    root = package(
        "root",
        dependency_vector="aliases" if aliases else "middle",
        children=[("opaque-middle.tgz", middle)],
    )
    charts = {"chart:a-leaf": leaf, "chart:b-middle": middle, "chart:c-root": root}
    rows = [
        ("chart:c-root", root, ["chart:b-middle"]),
        ("chart:b-middle", middle, ["chart:a-leaf"]),
        ("chart:a-leaf", leaf, []),
    ]
    edges = [edge("chart:b-middle", 0, "chart:a-leaf", leaf, "charts/opaque-leaf.tgz")]
    for index, alias in enumerate(("left", "right") if aliases else (None,)):
        edges.append(
            edge(
                "chart:c-root",
                index,
                "chart:b-middle",
                middle,
                "charts/opaque-middle.tgz",
                alias=alias,
            )
        )
    return rows, charts, edges


@pytest.mark.parametrize("transport", ["https", "oci"])
@pytest.mark.parametrize("aliases", [False, True], ids=["chain", "shared-alias-dag"])
def test_authenticated_transitive_closure_is_exact_inert_and_deterministic(
    tmp_path, executable, monkeypatch, transport, aliases
):
    rows, charts, edges = chain(aliases=aliases)
    arguments = sign_original(
        release_inputs(
            tmp_path, rows, build_dependency=True, reverse_inventory=True, transport=transport
        ),
        executable,
    )
    before = input_snapshot(arguments)
    with payload_handles(monkeypatch) as roots:
        admitted(arguments)
        result = preserved_call(product.verify_release_chart_dependencies, arguments)
    assert len(roots) >= 3  # Independent admission, composed admission, then concrete chart reopen.
    assert_result(result, arguments, charts, edges, traversals=5 if aliases else 3)
    assert input_snapshot(arguments) == before
    assert "public_key_pem" not in repr(result) and "manifest_bytes" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.scope = "changed"
    for field in (
        "qualified_for_runtime",
        "repository_origin_verified",
        "evidence_verified",
        "rendering_verified",
    ):
        with pytest.raises((TypeError, ValueError)):
            dataclasses.replace(result, **{field: True})
    # This proves the older boundary's intentionally weaker observation is preserved.
    observed = preserved_call(release_archives.verify_release_archives, arguments)
    assert observed.dependencies_verified is observed.nested_charts_verified is False


@pytest.mark.parametrize(
    "case",
    ["no-dependencies", "empty-charts", "first-party", "provenance", "shared-unrelated-bytes"],
)
def test_closed_package_forms_and_unrelated_shared_bytes(tmp_path, executable, monkeypatch, case):
    leaf = package(
        "leaf",
        extras=[("charts", None)] if case == "empty-charts" else (),
        first_party=case == "first-party",
    )
    rows = [("chart:a-leaf", leaf, [])]
    charts, edges, traversals = {"chart:a-leaf": leaf}, [], 0
    if case in {"provenance", "shared-unrelated-bytes"}:
        root = package(
            "root",
            dependency_vector="leaf",
            children=[("not-the-chart-name.tgz", leaf)],
            extras=[("charts/not-the-chart-name.tgz.prov", b"opaque unsigned sidecar")]
            if case == "provenance"
            else (),
        )
        rows.append(("chart:b-root", root, ["chart:a-leaf"]))
        charts["chart:b-root"] = root
        edges.append(edge("chart:b-root", 0, "chart:a-leaf", leaf, "charts/not-the-chart-name.tgz"))
        traversals = 1
        if case == "shared-unrelated-bytes":
            rows.append(("chart:z-unrelated", leaf, []))
            charts["chart:z-unrelated"] = leaf
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    before = input_snapshot(arguments)
    with payload_handles(monkeypatch):
        admitted(arguments)
        result = preserved_call(product.verify_release_chart_dependencies, arguments)
    assert_result(result, arguments, charts, edges, traversals=traversals)
    assert input_snapshot(arguments) == before


@pytest.mark.parametrize(
    "name", sorted(set(LOCK_VECTORS) - {"upstream-http-control", "alias-collision"})
)
def test_independent_lock_bytes_survive_actual_signature_composition(tmp_path, executable, name):
    golden = vector(name)
    assert digest(golden["hash_input"].encode()) == golden["digest"].removeprefix("sha256:")
    children, selected, rows = [], {}, []
    for declaration in golden["requested"]:
        coordinate = declaration["name"], declaration["version"]
        if coordinate in selected:
            continue
        index = len(selected)
        child = package(declaration["name"], version=declaration["version"])
        artifact_id, filename = f"chart:dependency-{index}", f"opaque-{index}.tgz"
        selected[coordinate] = artifact_id, child, filename
        rows.append((artifact_id, child, []))
        children.append((filename, child))
    root = package("root", dependency_vector=name, children=children)
    rows.append(("chart:root", root, [row[0] for row in selected.values()]))
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    before = input_snapshot(arguments)
    admitted(arguments)
    result = preserved_call(product.verify_release_chart_dependencies, arguments)
    parsed = preserved_call(
        contract.parse_chart_dependency_contract,
        {
            "raw_chart_yaml": root.chart_yaml,
            "raw_chart_lock": root.chart_lock,
            "deadline": time.monotonic() + 10,
        },
    )
    assert parsed.format_id == FORMAT and parsed.hash_input == golden["hash_input"].encode()
    assert parsed.lock_digest == golden["digest"]
    expected = []
    for index, declaration in enumerate(golden["requested"]):
        artifact_id, child, filename = selected[declaration["name"], declaration["version"]]
        expected.append(
            edge(
                "chart:root",
                index,
                artifact_id,
                child,
                "charts/" + filename,
                alias=declaration.get("alias") or None,
                repository=declaration["repository"],
            )
        )
    assert_result(
        result,
        arguments,
        {identity: chart for identity, chart, _ in rows},
        expected,
        traversals=len(golden["requested"]),
    )
    assert input_snapshot(arguments) == before


def test_upstream_hash_control_does_not_widen_the_supported_repository_format():
    golden = vector("upstream-http-control")
    assert (
        golden["digest"]
        == "sha256:fb239e836325c5fa14b29d1540a13b7d3ba13151b67fe719f820e0ef6d66aaaf"
    )
    assert digest(golden["hash_input"].encode()) == golden["digest"].removeprefix("sha256:")
    raw_yaml, raw_lock = contract_bytes("root", dependency_vector="upstream-http-control")
    with pytest.raises(ValueError, match="^chart_dependency_format$"):
        preserved_call(
            contract.parse_chart_dependency_contract,
            {
                "raw_chart_yaml": raw_yaml,
                "raw_chart_lock": raw_lock,
                "deadline": time.monotonic() + 10,
            },
        )


def semantic_original(case):
    leaf = package("leaf")
    children, extras, dependencies = [("child.tgz", leaf)], [], ["chart:a-leaf"]
    options = {"dependency_vector": "leaf"}
    rows = [("chart:a-leaf", leaf, [])]
    if case == "missing-package":
        children = []
    elif case in {"disabled-missing-package", "condition-missing-package"}:
        children = []
        options["dependency_vector"] = (
            "empty-options" if case == "disabled-missing-package" else "full-options"
        )
    elif case == "alias-collision":
        child = package("middle")
        root = package(
            "root", dependency_vector="alias-collision", children=[("middle.tgz", child)]
        )
        return [("chart:a-middle", child, []), ("chart:b-root", root, ["chart:a-middle"])]
    elif case == "duplicate-physical-package":
        children.append(("same-bytes.tgz", leaf))
    elif case == "unconsumed-package":
        options = {}
    elif case == "unsigned-child-identity":
        dependencies = []
    elif case == "ambiguous-signed-identity":
        rows.append(("chart:a-second", leaf, []))
        dependencies.append("chart:a-second")
    elif case == "transitive-byte-substitution":
        substituted = package("leaf", extras=[("changed.txt", b"different signed object")])
        middle = package("middle", dependency_vector="leaf", children=[("leaf.tgz", substituted)])
        root = package("root", dependency_vector="middle", children=[("middle.tgz", middle)])
        return [
            ("chart:a-leaf", leaf, []),
            ("chart:b-middle", middle, ["chart:a-leaf"]),
            ("chart:c-root", root, ["chart:b-middle"]),
        ]
    elif case == "wrong-child-version":
        other = package("leaf", version="2.0.0")
        children, rows = [("child.tgz", other)], [("chart:a-leaf", other, [])]
    elif case == "unpacked-child":
        children, extras = [], [("charts/leaf/Chart.yaml", leaf.chart_yaml)]
    elif case == "orphan-provenance":
        extras = [("charts/no-package.tgz.prov", b"opaque")]
    elif case == "legacy-requirements":
        extras = [("requirements.yaml", b"dependencies: []")]
    elif case == "missing-lock":
        options["omit_lock"] = True
    elif case == "lock-order":
        middle = package("middle")
        rows.append(("chart:a-middle", middle, []))
        dependencies.append("chart:a-middle")
        children.append(("middle.tgz", middle))
        options["dependency_vector"] = "ordered-two"
        _, raw_lock = contract_bytes("root", dependency_vector="ordered-two")
        lock = json.loads(raw_lock)
        lock["dependencies"].reverse()
        options["raw_chart_lock"] = json_bytes(lock)
    elif case in {"bad-lock-digest", "lock-position-substitution"}:
        _, raw_lock = contract_bytes("root", dependency_vector="leaf")
        lock = json.loads(raw_lock)
        if case == "bad-lock-digest":
            lock["digest"] = "sha256:" + "0" * 64
        else:
            lock["dependencies"][0]["name"] = "other"
        options["raw_chart_lock"] = json_bytes(lock)
    elif case in {"range", "repository-alias", "null-dependencies", "unknown-dependency-key"}:
        raw_yaml, _ = contract_bytes("root", dependency_vector="leaf")
        metadata = json.loads(raw_yaml)
        if case == "null-dependencies":
            metadata["dependencies"] = None
        else:
            field, value = {
                "range": ("version", ">=1.0.0"),
                "repository-alias": ("repository", "@unresolved"),
                "unknown-dependency-key": ("invented", "forbidden"),
            }[case]
            metadata["dependencies"][0][field] = value
        options["raw_chart_yaml"] = json_bytes(metadata)
    else:
        raise AssertionError("Unknown semantic fixture")
    root = package("root", children=children, extras=extras, **options)
    rows.append(("chart:b-root", root, dependencies))
    return rows


@pytest.mark.parametrize(
    "case",
    [
        "missing-package",
        "disabled-missing-package",
        "condition-missing-package",
        "alias-collision",
        "duplicate-physical-package",
        "unconsumed-package",
        "unsigned-child-identity",
        "ambiguous-signed-identity",
        "transitive-byte-substitution",
        "wrong-child-version",
        "unpacked-child",
        "orphan-provenance",
        "legacy-requirements",
        "missing-lock",
        "bad-lock-digest",
        "lock-position-substitution",
        "lock-order",
        "range",
        "repository-alias",
        "null-dependencies",
        "unknown-dependency-key",
    ],
)
def test_freshly_signed_semantic_negatives_preserve_earlier_admission_and_cleanup(
    tmp_path, executable, monkeypatch, case
):
    arguments = sign_original(release_inputs(tmp_path, semantic_original(case)), executable)
    before = input_snapshot(arguments)
    with payload_handles(monkeypatch):
        admitted(arguments)
        with pytest.raises(ValueError) as denied:
            preserved_call(product.verify_release_chart_dependencies, arguments)
        assert type(denied.value).__name__ == "ChartDependencyError"
        assert str(denied.value) in SEMANTIC_CODES
    assert input_snapshot(arguments) == before


@pytest.mark.parametrize("boundary", ["bytes", "members", "cached-depth", "cached-empty-directory"])
def test_cumulative_limits_include_cached_nested_occurrences(
    tmp_path, executable, monkeypatch, boundary
):
    rows, charts, _ = chain(
        leaf_extras=[("empty/one/two", None)] if boundary == "cached-empty-directory" else ()
    )
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    before = input_snapshot(arguments)
    total_bytes, members = inspection_cost(charts.values())
    limits = {"max_bytes": total_bytes, "max_members": members, "max_depth": 8}
    if boundary == "bytes":
        limits["max_bytes"] -= 1
    elif boundary == "members":
        limits["max_members"] -= 1
    elif boundary == "cached-depth":
        limits["max_depth"] = 5
    else:
        limits["max_depth"] = 7
    with payload_handles(monkeypatch):
        admitted(arguments)
        with pytest.raises(ValueError, match="^chart_dependency_limit$"):
            preserved_call(product.verify_release_chart_dependencies, arguments, limits=limits)
    assert input_snapshot(arguments) == before


def test_signed_occurrence_bound_is_not_a_unique_edge_count(tmp_path, executable, monkeypatch):
    current = package("middle")
    rows = [("chart:level-0", current, [])]
    for level in range(1, 7):
        current = package(
            "middle", dependency_vector="four-aliases", children=[("next.tgz", current)]
        )
        rows.append((f"chart:level-{level}", current, [f"chart:level-{level - 1}"]))
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    before = input_snapshot(arguments)
    with payload_handles(monkeypatch):
        admitted(arguments)
        with pytest.raises(ValueError, match="^chart_dependency_limit$"):
            preserved_call(
                product.verify_release_chart_dependencies,
                arguments,
                limits={"max_bytes": 64 * 1024**2, "max_members": 10000, "max_depth": 32},
            )
    assert input_snapshot(arguments) == before


@pytest.mark.parametrize("fault", ["manifest", "bundle", "payload"])
def test_original_signature_and_payload_negative_controls_are_not_semantic_cases(
    tmp_path, executable, fault
):
    leaf = package("leaf")
    arguments = sign_original(release_inputs(tmp_path, [("chart:leaf", leaf, [])]), executable)
    admitted(arguments)
    if fault == "manifest":
        changed = json.loads(arguments["raw_manifest"])
        changed["release_id"] = "substituted-after-signing"
        arguments["raw_manifest"] = json_bytes(changed)
        arguments["detached_signature"]["manifest_digest"] = digest(arguments["raw_manifest"])
    elif fault == "bundle":
        arguments["bundle_bytes"] = b"{}"
        arguments["detached_signature"]["bundle_digest"] = digest(arguments["bundle_bytes"])
    else:
        (arguments["artifact_root"] / digest(leaf.archive)).write_bytes(
            b"substituted after signing"
        )
    before = input_snapshot(arguments)
    with pytest.raises(ValueError) as denied:
        preserved_call(product.verify_release_chart_dependencies, arguments)
    assert str(denied.value).startswith("payload_" if fault == "payload" else "release_")
    assert input_snapshot(arguments) == before


@pytest.mark.parametrize("fault", ["no-chart", "cycle", "too-many-artifacts"])
def test_original_inventory_boundary_remains_distinct(tmp_path, executable, fault):
    leaf = package("leaf")
    if fault == "no-chart":
        rows = []
    elif fault == "cycle":
        rows = [("chart:a", leaf, ["chart:b"]), ("chart:b", leaf, ["chart:a"])]
    else:
        rows = [(f"chart:leaf-{index}", leaf, []) for index in range(201)]
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    if fault == "no-chart":
        admitted(arguments)
        with pytest.raises(ValueError, match="^chart_dependency_inventory$"):
            preserved_call(product.verify_release_chart_dependencies, arguments)
    else:
        expected = "inventory_dependency_cycle" if fault == "cycle" else "release_schema"
        # These inputs never reach closure; do not label them new-owner graph/node proof.
        with pytest.raises(ValueError, match="^" + expected + "$"):
            admitted(arguments)
        with pytest.raises(ValueError, match="^" + expected + "$"):
            preserved_call(product.verify_release_chart_dependencies, arguments)


@pytest.mark.parametrize("phase", ["after-authentication", "after-chart-read"])
def test_cancellation_after_real_authentication_is_exact_and_closes_descriptors(
    tmp_path, executable, monkeypatch, phase
):
    rows, _, _ = chain()
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    before = input_snapshot(arguments)
    event = threading.Event()
    original = product.verify_release_artifacts
    original_read = product._Payloads.read
    successful = []
    chart_reads = []

    def authenticate_then_cancel(**kwargs):
        result = original(**kwargs)
        successful.append(result.inventory.manifest.manifest_sha256)
        if phase == "after-authentication":
            # Declared cancellation fault; authentication itself returned unchanged.
            event.set()
        return result

    def read_then_cancel(self, *args, **kwargs):
        data = original_read(self, *args, **kwargs)
        if successful:
            chart_reads.append(True)
            event.set()
        return data

    with payload_handles(monkeypatch), monkeypatch.context() as schedule:
        schedule.setattr(product, "verify_release_artifacts", authenticate_then_cancel)
        schedule.setattr(product._Payloads, "read", read_then_cancel)
        with pytest.raises(RuntimeError, match="^verification_cancelled$"):
            preserved_call(
                product.verify_release_chart_dependencies,
                arguments,
                cancel_event=event,
                cancellation_expected=True,
            )
    assert successful == [digest(arguments["raw_manifest"])]
    assert chart_reads == ([] if phase == "after-authentication" else [True])
    assert input_snapshot(arguments) == before


def test_controlled_closure_deadline_begins_after_authentication_and_closes_descriptors(
    tmp_path, executable, monkeypatch
):
    rows, _, _ = chain()
    arguments = sign_original(release_inputs(tmp_path, rows), executable)
    admitted(arguments)
    before = input_snapshot(arguments)
    original_auth, original_read = product.verify_release_artifacts, product._Payloads.read
    authenticated, reads, clock_calls = [], [], []
    start = None

    def authenticate(**kwargs):
        nonlocal start
        result = original_auth(**kwargs)
        start = time.monotonic()
        authenticated.append(result.inventory.manifest.manifest_sha256)
        return result

    def read_then_elapsed(self, *args, **kwargs):
        data = original_read(self, *args, **kwargs)
        if authenticated:
            reads.append(True)
        return data

    def clock():
        assert authenticated and start is not None
        now = start + (121.0 if reads else 0.0)
        clock_calls.append(now)
        return now

    with payload_handles(monkeypatch), monkeypatch.context() as schedule:
        # Declared cooperative-clock fault in this composition module only.
        # Standard-library time and original authentication retain their real clocks.
        # This is deadline-logic proof, not a 120-second wall-clock trial.
        schedule.setattr(product, "time", SimpleNamespace(monotonic=clock))
        schedule.setattr(product, "verify_release_artifacts", authenticate)
        schedule.setattr(product._Payloads, "read", read_then_elapsed)
        with pytest.raises(ValueError, match="^chart_dependency_deadline$"):
            preserved_call(product.verify_release_chart_dependencies, arguments)
    assert authenticated == [digest(arguments["raw_manifest"])] and reads == [True]
    assert clock_calls[0] == start and clock_calls[-1] == start + 121.0
    assert input_snapshot(arguments) == before


@pytest.mark.parametrize("field", ["name", "version", "origin"])
def test_shared_archive_cache_rechecks_every_signed_artifact_identity(
    tmp_path, executable, monkeypatch, field
):
    leaf = package("leaf")
    other = dataclasses.replace(
        leaf,
        **{field: {"name": "different-name", "version": "2.0.0", "origin": "first_party"}[field]},
    )
    arguments = sign_original(
        release_inputs(
            tmp_path,
            [
                ("chart:a-original", leaf, []),
                ("chart:z-shared", other, []),
            ],
        ),
        executable,
    )
    before = input_snapshot(arguments)
    with payload_handles(monkeypatch):
        admitted(arguments)
        error = "chart_first_party_metadata" if field == "origin" else "chart_identity"
        with pytest.raises(ValueError, match="^" + error + "$"):
            preserved_call(product.verify_release_chart_dependencies, arguments)
    assert input_snapshot(arguments) == before
