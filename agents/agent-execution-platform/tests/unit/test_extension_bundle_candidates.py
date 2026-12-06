"""Real structural inspector over independent selected bytes; no active authority."""

import copy
import dataclasses
import hashlib
import json
import threading

import pytest

from ai_support.contracts import canonical_json
from ai_support.extensions import bundle_candidates as product


def component(origin, name, *, dependencies=(), kind="skill", mandatory=False):
    return {
        "component_id": f"{origin}/opaque/{name}",
        "origin": origin,
        "kind": kind,
        "artifact_digest": "a" * 64,
        "version": "v1",
        "mandatory": mandatory,
        "dependency_ids": list(dependencies),
        "eligible_role_ids": ["diagnostician"],
    }


@pytest.fixture
def example():
    base = component("platform", "base")
    policy = component(
        "tenant", "policy", dependencies=[base["component_id"]], kind="hook", mandatory=True
    )
    guard = component(
        "tenant", "guard", dependencies=[policy["component_id"]], kind="hook", mandatory=True
    )
    a = component("project", "a", dependencies=[guard["component_id"]])
    b = component("project", "b", dependencies=[a["component_id"]], kind="plugin")
    selected = {"platform": [base], "tenant": [policy, guard], "project": [b, a]}
    expectation = product.BundleCandidateExpectations("tenant-a", "project-b", 4, 3, 2, 1)
    candidate = {
        **dataclasses.asdict(expectation),
        "bundle_digest": "d" * 64,
        "created_at": "2026-12-06T00:00:00Z",
        "components": copy.deepcopy([base, policy, guard, a, b]),
    }
    return candidate, selected, expectation


def inspect(example, **overrides):
    candidate, selected, expectation = example
    arguments = {
        "platform_components": json.dumps(selected["platform"]).encode(),
        "tenant_components": json.dumps(selected["tenant"]).encode(),
        "project_components": json.dumps(selected["project"]).encode(),
        "expectations": expectation,
    }
    raw = overrides.pop("candidate_bytes", json.dumps(candidate).encode())
    return product.inspect_bundle_candidate(raw, **(arguments | overrides))


def test_exact_independent_selection_returns_detached_unqualified_observations(example):
    candidate, selected, _ = example
    before = copy.deepcopy((candidate, selected))
    result = inspect(example)
    assert result.content_sha256 == hashlib.sha256(canonical_json(candidate)).hexdigest()
    assert result.candidate_json == canonical_json(candidate)
    assert result.component_order == tuple(c["component_id"] for c in candidate["components"])
    assert result.selected_declaration_sha256 == tuple(
        (origin, hashlib.sha256(canonical_json(selected[origin])).hexdigest())
        for origin in ("platform", "tenant", "project")
    )
    assert not result.qualified_for_runtime and not result.declared_digest_verified
    assert result.scope == "selected-extension-components-structure"
    assert (candidate, selected) == before
    assert "tenant-a" not in repr(result) and "tenant-a" not in repr(example[2])
    candidate["components"].clear()
    selected["tenant"].clear()
    assert len(result.component_order) == 5
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.candidate_json = b"{}"
    for name in ("qualified_for_runtime", "declared_digest_verified"):
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(result, **{name: True})


def test_declared_digest_and_timestamp_are_unverified_but_fingerprinted(example):
    first = inspect(example)
    example[0]["bundle_digest"] = "f" * 64
    second = inspect(example)
    assert first.content_sha256 != second.content_sha256 and not second.declared_digest_verified
    example[0]["created_at"] = "2026-12-07T00:00:00Z"
    assert inspect(example).content_sha256 != second.content_sha256


@pytest.mark.parametrize(
    "key,value",
    [
        ("tenant_id", "foreign"),
        ("application_project_id", "foreign"),
        ("tenant_revision", 5),
        ("tenant_revision", 4.0),
        ("tenant_revision", True),
        ("project_revision", 4),
        ("policy_revision", 3),
        ("project_authorization_revision", 2),
        ("project_authorization_revision", 1.0),
    ],
)
def test_candidate_scope_and_exact_revisions_are_bound(example, key, value):
    example[0][key] = value
    with pytest.raises(ValueError, match="^extension_bundle_candidate$"):
        inspect(example)


@pytest.mark.parametrize(
    "key,value",
    [
        ("tenant_id", ""),
        ("application_project_id", "x\0y"),
        ("tenant_revision", -1),
        ("project_revision", 3.0),
        ("policy_revision", 0),
        ("policy_revision", True),
        ("project_authorization_revision", 2**53),
    ],
)
def test_independent_expectations_are_strict(example, key, value):
    expected = dataclasses.replace(example[2], **{key: value})
    with pytest.raises(ValueError, match="^extension_bundle_candidate$"):
        inspect(example, expectations=expected)


@pytest.mark.parametrize(
    "key,value",
    [
        ("mandatory", False),
        ("artifact_digest", "b" * 64),
        ("version", "v2"),
        ("dependency_ids", []),
        ("eligible_role_ids", ["different-role"]),
        ("origin", "project"),
        ("kind", "mcp"),
        ("component_id", "project/opaque/policy"),
    ],
)
def test_mandatory_component_cannot_be_weakened_or_substituted(example, key, value):
    example[0]["components"][1][key] = value
    with pytest.raises(ValueError):
        inspect(example)


@pytest.mark.parametrize(
    "case", ["omit", "add", "duplicate", "reverse-tenant", "reverse-project", "project-first"]
)
def test_candidate_inventory_and_resolved_order_are_exact(example, case):
    rows = example[0]["components"]
    if case == "omit":
        rows.pop(1)
    elif case == "add":
        rows.append(component("project", "extra"))
    elif case == "duplicate":
        rows.append(copy.deepcopy(rows[-1]))
    elif case == "reverse-tenant":
        rows[1:3] = reversed(rows[1:3])
    elif case == "reverse-project":
        rows[3:5] = reversed(rows[3:5])
    else:
        rows.insert(0, rows.pop())
    with pytest.raises(ValueError):
        inspect(example)


@pytest.mark.parametrize(
    "case", ["reserved-prefix", "wrong-origin", "optional-tenant", "duplicate", "alias"]
)
def test_independent_selection_cannot_inject_reserved_scope_or_unsupported_metadata(example, case):
    candidate, selected, _ = example
    target = selected["project"][0]
    if case == "reserved-prefix":
        target["component_id"] = "platform/opaque/replacement"
    elif case == "wrong-origin":
        target["origin"] = "tenant"
    elif case == "optional-tenant":
        selected["tenant"][0]["mandatory"] = False
    elif case == "duplicate":
        target = copy.deepcopy(target)
        target["version"] = "different-version"
        selected["project"].append(target)
    else:
        target["alias"] = "tenant/opaque/policy"
    candidate["components"] = copy.deepcopy(
        selected["platform"] + selected["tenant"] + selected["project"][::-1]
    )
    with pytest.raises(ValueError):
        inspect(example)


@pytest.mark.parametrize("case", ["missing", "self", "cycle", "higher-tier", "tenant-backward"])
def test_dependencies_fail_without_dropping_or_reordering_components(example, case):
    candidate, selected, _ = example
    a, b = selected["project"][1], selected["project"][0]
    if case == "missing":
        a["dependency_ids"] = ["project/opaque/missing"]
    elif case == "self":
        a["dependency_ids"] = [a["component_id"]]
    elif case == "cycle":
        a["dependency_ids"] = [b["component_id"]]
    elif case == "higher-tier":
        selected["platform"][0]["dependency_ids"] = [a["component_id"]]
    else:
        selected["tenant"][0]["dependency_ids"] = [selected["tenant"][1]["component_id"]]
    candidate["components"] = copy.deepcopy(selected["platform"] + selected["tenant"] + [a, b])
    with pytest.raises(ValueError):
        inspect(example)


def test_independent_mandatory_sequence_remains_authoritative_over_lexical_order(example):
    # policy then guard is deliberately not lexical, and must remain unchanged.
    assert inspect(example).component_order[1:3] == ("tenant/opaque/policy", "tenant/opaque/guard")
    example[1]["tenant"].reverse()
    with pytest.raises(ValueError):
        inspect(example)


def test_independent_mandatory_order_is_preserved_without_dependency_edges(example):
    candidate, selected, _ = example
    selected["tenant"][1]["dependency_ids"] = [selected["platform"][0]["component_id"]]
    candidate["components"][2] = copy.deepcopy(selected["tenant"][1])
    assert inspect(example).component_order[1:3] == ("tenant/opaque/policy", "tenant/opaque/guard")
    candidate["components"][1:3] = reversed(candidate["components"][1:3])
    with pytest.raises(ValueError):
        inspect(example)
    selected["tenant"].reverse()
    assert inspect(example).component_order[1:3] == ("tenant/opaque/guard", "tenant/opaque/policy")


def test_different_component_bodies_cannot_reuse_one_candidate_identity(example):
    duplicate = {**example[0]["components"][-1], "version": "different-version"}
    example[0]["components"].append(duplicate)
    with pytest.raises(ValueError):
        inspect(example)


@pytest.mark.parametrize("field", ["dependency_ids", "eligible_role_ids"])
def test_per_component_declaration_bounds_are_preserved(example, field):
    rows = [f"project/opaque/r{i}" for i in range(101)]
    example[1]["project"][0][field] = rows
    example[0]["components"][-1][field] = list(rows)
    with pytest.raises(ValueError):
        inspect(example)


def test_ready_project_nodes_use_lexical_tie_breaking(example):
    for component in example[1]["project"]:
        component["dependency_ids"] = []
    example[0]["components"][3:] = copy.deepcopy(example[1]["project"][::-1])
    first = inspect(example)
    example[1]["project"].reverse()
    second = inspect(example)
    assert first.content_sha256 == second.content_sha256
    assert first.component_order == second.component_order
    assert first.selected_declaration_sha256 != second.selected_declaration_sha256


@pytest.mark.parametrize(
    "key", ["candidate_bytes", "platform_components", "tenant_components", "project_components"]
)
def test_every_input_byte_limit_is_checked_before_decoding(example, key):
    with pytest.raises(ValueError):
        inspect(example, **{key: b" " * (1024 * 1024 + 1)})


@pytest.mark.parametrize("raw", [b"", b"{", b'{"x":1,"x":2}', b"NaN", b"[]", b"\xff"])
def test_bad_json_rejects_without_retaining_payload_context(example, raw):
    with pytest.raises(ValueError, match="^extension_bundle_candidate$") as raised:
        inspect(example, candidate_bytes=raw)
    assert raised.value.__context__ is None and raised.value.__cause__ is None


def test_shared_metadata_secret_rule_remains_content_free(example):
    example[0]["components"][1]["version"] = "api_key=FAKE_FIXTURE_VALUE"
    example[1]["tenant"][0]["version"] = "api_key=FAKE_FIXTURE_VALUE"
    with pytest.raises(ValueError) as raised:
        inspect(example)
    assert str(raised.value) == "extension_bundle_candidate" and raised.value.__context__ is None


def test_empty_selection_and_exact_five_hundred_component_boundary(example):
    candidate, selected, _ = example
    for rows in selected.values():
        rows.clear()
    candidate["components"] = []
    assert inspect(example).component_order == ()
    selected["project"] = [component("project", f"c{i:03}") for i in range(500)]
    candidate["components"] = copy.deepcopy(selected["project"])
    assert len(inspect(example).component_order) == 500
    selected["platform"].append(component("platform", "extra"))
    with pytest.raises(ValueError):
        inspect(example)


def test_cancellation_before_and_during_graph_work(example, monkeypatch):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ValueError, match="^extension_bundle_cancelled$"):
        inspect(example, cancel_event=cancel)
    cancel.clear()
    original = product._resolve

    def cancel_graph(*args):
        cancel.set()
        return original(*args)

    monkeypatch.setattr(product, "_resolve", cancel_graph)
    with pytest.raises(ValueError, match="^extension_bundle_cancelled$"):
        inspect(example, cancel_event=cancel)
