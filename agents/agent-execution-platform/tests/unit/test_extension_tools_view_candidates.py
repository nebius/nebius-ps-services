"""Real structural composition; supplied statuses never prove current authority."""

import builtins
import copy
import dataclasses
import hashlib
import io
import json
import os
import threading
from pathlib import Path

import pytest

from ai_support import contracts
from ai_support.contracts import canonical_json
from ai_support.extensions import bundle_candidates as product

LIMIT = 1024 * 1024
INVALID = "^extension_tools_view_candidate$"
CANCELLED = "^extension_tools_view_cancelled$"


def component(origin, name, *, dependencies=(), kind="skill", mandatory=False):
    """Local equivalent of the inherited fixture, without test-package import assumptions."""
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


def status(identity, **changes):
    return {
        "component_id": identity,
        "state": "ready",
        "dependency_status": "satisfied",
        "usage": "eligible_under_current_permissions",
        "reason_code": None,
        "observed_at": "2026-12-09T00:00:00Z",
    } | changes


def workspace_binding():
    """Schema-shaped declarations only, with deliberately unrelated scope identities."""
    return {
        "tenant_id": "other-tenant",
        "application_project_id": "other-project",
        "cloud_workspace_id": "unverified-workspace",
        "binding_id": "unverified-binding",
        "selection_revision": 1,
        "attachment_id": "unverified-attachment",
        "attachment_revision": 1,
        "agent_definition_id": "unverified-agent",
        "agent_revision": 1,
        "principal_id": "unverified-principal",
        "effective_capabilities": [],
        "safeguards": {
            "public_web": "off",
            "private_connection_ids": [],
            "workspace_files": "none",
            "code_execution": "off",
            "code_egress": "none",
            "code_destination_ids": [],
            "external_effects": "none",
            "optional_helpers": False,
            "max_helpers": 0,
            "max_parallel_helpers": 0,
            "max_depth": 0,
            "max_model_calls": 1,
            "max_cost_microunits": 1,
            "max_duration_seconds": 1,
            "memory": "off",
            "background_eligible": False,
        },
        "policy_digest": "a" * 64,
        "foundation_digest": "b" * 64,
        "denial_generation": 0,
        "digest": "c" * 64,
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
    expected = product.BundleCandidateExpectations("tenant-a", "project-b", 4, 3, 2, 1)
    bundle = {
        **dataclasses.asdict(expected),
        "bundle_digest": "d" * 64,
        "created_at": "2026-12-06T00:00:00Z",
        "components": copy.deepcopy([base, policy, guard, a, b]),
    }
    view = {
        "bundle": bundle,
        "availability": [status(row["component_id"]) for row in bundle["components"]],
        "workspace_capability_binding": None,
    }
    return view, selected, expected


def encoded(value):
    # Keep original number representations; canonicalization belongs to the product.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def arguments(example):
    view, selected, expected = example
    return {
        "view_bytes": encoded(view),
        "platform_components": encoded(selected["platform"]),
        "tenant_components": encoded(selected["tenant"]),
        "project_components": encoded(selected["project"]),
        "expectations": expected,
    }


def inspect(example, **overrides):
    return product.inspect_tools_view_candidate(**(arguments(example) | overrides))


def observe_child(monkeypatch):
    """Record genuine public predecessor calls and successful returns, never supply success."""
    original = product.inspect_bundle_candidate
    calls, returned = [], []

    def child(candidate_bytes, **kwargs):
        calls.append((candidate_bytes, kwargs))
        result = original(candidate_bytes, **kwargs)
        returned.append(result)
        return result

    monkeypatch.setattr(product, "inspect_bundle_candidate", child)
    return calls, returned


@pytest.mark.parametrize("with_binding", [False, True], ids=["null-binding", "unverified-binding"])
def test_exact_view_retains_actual_child_and_detached_immutable_unqualified_result(
    example, monkeypatch, with_binding
):
    view, selected, expected = example
    if with_binding:
        view["workspace_capability_binding"] = workspace_binding()
    before = copy.deepcopy((view, selected))
    inputs = arguments(example)
    event = threading.Event()
    calls, returned = observe_child(monkeypatch)
    result = product.inspect_tools_view_candidate(**inputs, cancel_event=event)
    assert len(calls) == len(returned) == 1 and result.bundle is returned[0]
    raw, forwarded = calls[0]
    assert raw == canonical_json(view["bundle"])
    assert forwarded["expectations"] is expected and forwarded["cancel_event"] is event
    for field in ("platform_components", "tenant_components", "project_components"):
        assert forwarded[field] is inputs[field]
    assert result.view_json == canonical_json(view)
    assert result.content_sha256 == hashlib.sha256(result.view_json).hexdigest()
    assert result.availability_component_ids == tuple(
        row["component_id"] for row in view["availability"]
    )
    assert result.bundle.component_order == tuple(
        row["component_id"] for row in view["bundle"]["components"]
    )
    assert result.scope == "selected-extension-tools-view-structure"
    assert result.qualified_for_runtime is result.declared_digest_verified is False
    assert result.bundle.qualified_for_runtime is result.bundle.declared_digest_verified is False
    assert "tenant-a" not in repr(result) and not hasattr(result, "__dict__")
    assert (view, selected) == before
    view["availability"].clear()
    view["bundle"]["components"].clear()
    selected["tenant"].clear()
    assert len(result.availability_component_ids) == len(result.bundle.component_order) == 5
    assert json.loads(result.view_json) == before[0]
    assert [field.name for field in dataclasses.fields(result)] == [
        "content_sha256",
        "view_json",
        "bundle",
        "availability_component_ids",
        "scope",
        "qualified_for_runtime",
        "declared_digest_verified",
    ]
    for field in ("content_sha256", "view_json", "bundle", "availability_component_ids"):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(result, field, None)
    for field in ("scope", "qualified_for_runtime", "declared_digest_verified"):
        # Supported CPython3.12/3.13 use different init=False refusal classes.
        with pytest.raises((TypeError, ValueError), match="init=False"):
            dataclasses.replace(result, **{field: True})
    with pytest.raises(TypeError, match="availability_component_ids"):
        product.InspectedToolsViewCandidate("a" * 64, b"{}", result.bundle)


@pytest.mark.parametrize(
    "case", ["empty-status", "subset", "duplicates", "reverse", "empty-bundle"]
)
def test_membership_preserves_subsets_order_and_conflicting_duplicate_observations(example, case):
    view, selected, _ = example
    rows = view["availability"]
    if case == "empty-status":
        rows.clear()
    elif case == "subset":
        view["availability"] = rows[::2]
    elif case == "duplicates":
        view["availability"] = [
            rows[0],
            status(rows[0]["component_id"], state="revoked", usage="blocked"),
            rows[0],
        ]
    elif case == "reverse":
        rows.reverse()
    else:
        view["bundle"]["components"] = []
        rows.clear()
        for values in selected.values():
            values.clear()
    result = inspect(example)
    assert result.availability_component_ids == tuple(
        row["component_id"] for row in view["availability"]
    )
    assert json.loads(result.view_json)["availability"] == view["availability"]
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "identity",
    ["project/opaque/missing", "a", "PROJECT/opaque/a", "project/foreign/a", "tenant/opaque/a"],
)
def test_unknown_or_lookalike_ids_reject_after_real_bundle_return(example, monkeypatch, identity):
    example[0]["availability"][0]["component_id"] = identity
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID) as raised:
        inspect(example)
    assert len(calls) == len(returned) == 1
    assert identity not in returned[0].component_order
    assert raised.value.__context__ is None and raised.value.__cause__ is None


def test_component_from_another_valid_bundle_cannot_satisfy_current_membership(
    example, monkeypatch
):
    foreign = component("project", "foreign")
    other = copy.deepcopy(example[0]["bundle"])
    other.update(application_project_id="other-project", components=[foreign])
    other_expected = dataclasses.replace(example[2], application_project_id="other-project")
    observed = product.inspect_bundle_candidate(
        encoded(other),
        platform_components=b"[]",
        tenant_components=b"[]",
        project_components=encoded([foreign]),
        expectations=other_expected,
    )
    assert observed.component_order == (foreign["component_id"],)
    assert foreign["artifact_digest"] == example[0]["bundle"]["components"][-1]["artifact_digest"]
    example[0]["availability"] = [status(foreign["component_id"])]
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(example)
    assert (
        len(calls) == len(returned) == 1
        and foreign["component_id"] not in returned[0].component_order
    )


def test_membership_does_not_infer_middle_namespace_ownership_or_external_row_provenance(example):
    view, selected, _ = example
    row = component("project", "arbitrary")
    row["component_id"] = "project/unrelated-middle-namespace/arbitrary"
    selected.update(platform=[], tenant=[], project=[row])
    view["bundle"]["components"] = [copy.deepcopy(row)]
    view["availability"] = [status(row["component_id"])]
    first = inspect(example)
    other_expected = dataclasses.replace(example[2], application_project_id="other")
    view["bundle"]["application_project_id"] = "other"
    second = inspect((view, selected, other_expected))
    assert (
        first.availability_component_ids
        == second.availability_component_ids
        == (row["component_id"],)
    )
    assert first.bundle.content_sha256 != second.bundle.content_sha256
    assert first.qualified_for_runtime is second.qualified_for_runtime is False


@pytest.mark.parametrize("state", ["ready", "unavailable", "disabled", "revoked", "pending"])
@pytest.mark.parametrize("dependency", ["satisfied", "missing", "blocked"])
@pytest.mark.parametrize(
    "usage", ["eligible_under_current_permissions", "action_approval_required", "blocked"]
)
def test_schema_valid_status_cross_products_add_no_policy(example, state, dependency, usage):
    identity = example[0]["bundle"]["components"][0]["component_id"]
    row = status(identity, state=state, dependency_status=dependency, usage=usage)
    example[0]["availability"] = [row]
    result = inspect(example)
    assert json.loads(result.view_json)["availability"] == [row]
    assert result.qualified_for_runtime is result.declared_digest_verified is False


@pytest.mark.parametrize("state", ["ready", "unavailable", "disabled", "revoked", "pending"])
def test_no_status_state_excuses_missing_membership(example, monkeypatch, state):
    example[0]["availability"] = [status("project/opaque/absent", state=state, usage="blocked")]
    _, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(example)
    assert len(returned) == 1


@pytest.mark.parametrize(
    "field",
    ["tenant_revision", "project_revision", "policy_revision", "project_authorization_revision"],
)
@pytest.mark.parametrize("representation", ["integral-float", "exponent", "boolean"])
def test_all_original_revision_types_reject_before_canonicalization(
    example, monkeypatch, field, representation
):
    view, selected, expected = example
    expected = dataclasses.replace(expected, **{field: 1})
    view["bundle"][field] = 1
    control = (view, selected, expected)
    assert inspect(control).bundle.component_order
    raw = encoded(view)
    needle = ('"' + field + '":1').encode()
    token = {"integral-float": b"1.0", "exponent": b"1e0", "boolean": b"true"}[representation]
    replacement = ('"' + field + '":').encode() + token
    assert raw.count(needle) == 1
    raw = raw.replace(needle, replacement)
    original = json.loads(raw)["bundle"][field]
    assert type(original) is (bool if representation == "boolean" else float)
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(control, view_bytes=raw)
    assert calls == returned == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("tenant_revision", 5),
        ("project_revision", 4),
        ("policy_revision", 3),
        ("project_authorization_revision", 2),
    ],
)
def test_independent_scope_and_revisions_remain_bound_before_child(
    example, monkeypatch, field, value
):
    example[0]["bundle"][field] = value
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(example)
    assert calls == returned == []


@pytest.mark.parametrize(
    "case",
    [
        "omit-mandatory",
        "weaken-mandatory",
        "reverse-tenant",
        "reverse-project",
        "missing-dependency",
        "duplicate-selection",
    ],
)
def test_real_predecessor_rejects_invalid_bundle_before_unknown_status_membership(
    example, monkeypatch, case
):
    view, selected, _ = example
    rows = view["bundle"]["components"]
    if case == "omit-mandatory":
        rows.pop(1)
    elif case == "weaken-mandatory":
        rows[1]["mandatory"] = False
    elif case == "reverse-tenant":
        rows[1:3] = reversed(rows[1:3])
    elif case == "reverse-project":
        rows[3:5] = reversed(rows[3:5])
    elif case == "missing-dependency":
        selected["project"][0]["dependency_ids"] = ["project/opaque/missing"]
        rows[-1] = copy.deepcopy(selected["project"][0])
    else:
        selected["project"].append(copy.deepcopy(selected["project"][0]))
    view["availability"] = [status("project/opaque/missing")]
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID) as raised:
        inspect(example)
    assert len(calls) == 1 and returned == []
    assert raised.value.__context__ is None and raised.value.__cause__ is None


def test_empty_bundle_cannot_resolve_any_availability_row(example, monkeypatch):
    view, selected, _ = example
    view["bundle"]["components"] = []
    for rows in selected.values():
        rows.clear()
    view["availability"] = [status("platform/opaque/base")]
    _, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(example)
    assert len(returned) == 1 and returned[0].component_order == ()


def test_real_five_hundred_component_and_status_limit_without_changing_constants(
    example, monkeypatch
):
    view, selected, _ = example
    rows = [component("project", f"c{index:03}") for index in range(500)]
    selected.update(platform=[], tenant=[], project=rows)
    view["bundle"]["components"] = copy.deepcopy(rows)
    view["availability"] = [status(row["component_id"]) for row in rows]
    result = inspect(example)
    assert len(result.bundle.component_order) == len(result.availability_component_ids) == 500
    view["availability"].append(copy.deepcopy(view["availability"][0]))
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID):
        inspect(example)
    assert calls == returned == []


@pytest.mark.parametrize(
    "field", ["view_bytes", "platform_components", "tenant_components", "project_components"]
)
def test_each_original_byte_bound_is_checked_before_decoding(example, monkeypatch, field):
    monkeypatch.setattr(
        product, "strict_json", lambda *a, **k: pytest.fail("oversized input parsed")
    )
    with pytest.raises(ValueError, match=INVALID):
        inspect(example, **{field: b" " * (LIMIT + 1)})


def test_all_four_exact_one_mib_inputs_pass_without_widened_limits(example):
    inputs = arguments(example)
    for field in ("view_bytes", "platform_components", "tenant_components", "project_components"):
        raw = inputs[field]
        assert 0 < len(raw) < LIMIT
        inputs[field] = raw + b" " * (LIMIT - len(raw))
    assert (
        sum(
            len(inputs[field])
            for field in (
                "view_bytes",
                "platform_components",
                "tenant_components",
                "project_components",
            )
        )
        == 4 * LIMIT
    )
    assert product.inspect_tools_view_candidate(**inputs).view_json == canonical_json(example[0])


class HostileBytes(bytes):
    def __len__(self):
        raise AssertionError("non-concrete bytes length was consumed")


@pytest.mark.parametrize(
    "field", ["view_bytes", "platform_components", "tenant_components", "project_components"]
)
@pytest.mark.parametrize(
    "raw",
    [None, "{}", bytearray(b"{}"), memoryview(b"{}"), HostileBytes(b"{}"), b""],
    ids=["null", "text", "mutable", "view", "subclass", "empty"],
)
def test_original_inputs_are_concrete_nonempty_bytes(example, monkeypatch, field, raw):
    monkeypatch.setattr(
        product, "strict_json", lambda *a, **k: pytest.fail("invalid original input parsed")
    )
    with pytest.raises(ValueError, match=INVALID):
        inspect(example, **{field: raw})


@pytest.mark.parametrize(
    "raw", [b"{", b"[]", b"NaN", b"null", b"\xff", b'{"bundle":{},"bundle":{}}']
)
def test_malformed_or_duplicate_json_is_sanitized_before_child(example, monkeypatch, raw):
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID) as raised:
        inspect(example, view_bytes=raw)
    assert calls == returned == []
    assert raised.value.__context__ is None and raised.value.__cause__ is None


@pytest.mark.parametrize(
    "case",
    [
        "missing-availability",
        "extra-view-field",
        "availability-object",
        "row-null",
        "missing-field",
        "extra-row-field",
        "bad-state",
        "bad-dependency",
        "bad-usage",
        "bad-time",
        "empty-reason",
        "long-reason",
        "component-type",
        "component-empty",
        "component-long",
        "bad-workspace",
    ],
)
def test_view_schema_failures_remain_before_bundle_composition(example, monkeypatch, case):
    view = example[0]
    row = view["availability"][0]
    if case == "missing-availability":
        del view["availability"]
    elif case == "extra-view-field":
        view["unrecognized"] = "private-marker"
    elif case == "availability-object":
        view["availability"] = {}
    elif case == "row-null":
        view["availability"][0] = None
    elif case == "missing-field":
        del row["reason_code"]
    elif case == "extra-row-field":
        row["unrecognized"] = "private-marker"
    elif case == "bad-workspace":
        view["workspace_capability_binding"] = {}
    else:
        field, value = {
            "bad-state": ("state", "private-marker"),
            "bad-dependency": ("dependency_status", "private-marker"),
            "bad-usage": ("usage", "private-marker"),
            "bad-time": ("observed_at", "not-a-date"),
            "empty-reason": ("reason_code", ""),
            "long-reason": ("reason_code", "x" * 513),
            "component-type": ("component_id", 1),
            "component-empty": ("component_id", ""),
            "component-long": ("component_id", "x" * 513),
        }[case]
        row[field] = value
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID) as raised:
        inspect(example)
    assert calls == returned == []
    assert raised.value.__context__ is None and raised.value.__cause__ is None
    assert "private-marker" not in str(raised.value)


@pytest.mark.parametrize("location", ["reason", "workspace", "bundle"])
def test_full_view_metadata_is_checked_before_child_without_leaking_content(
    example, monkeypatch, location
):
    view = example[0]
    marker = "api_key=FAKE_FIXTURE_VALUE"
    if location == "reason":
        view["availability"][0]["reason_code"] = marker
    elif location == "workspace":
        view["workspace_capability_binding"] = workspace_binding()
        view["workspace_capability_binding"]["principal_id"] = marker
    else:
        view["bundle"]["components"][0]["version"] = marker
        example[1]["platform"][0]["version"] = marker
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=INVALID) as raised:
        inspect(example)
    assert calls == returned == []
    assert marker not in str(raised.value)
    assert raised.value.__context__ is None and raised.value.__cause__ is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "revoked"),
        ("dependency_status", "missing"),
        ("usage", "blocked"),
        ("reason_code", "coverage_lost"),
        ("observed_at", "2026-12-10T00:00:00Z"),
    ],
)
def test_status_changes_fingerprint_view_without_rewriting_child_bundle(example, field, value):
    first = inspect(example)
    example[0]["availability"][0][field] = value
    second = inspect(example)
    assert first.content_sha256 != second.content_sha256 and first.view_json != second.view_json
    assert first.bundle == second.bundle
    assert json.loads(second.bundle.candidate_json)["bundle_digest"] == "d" * 64
    assert first.bundle.declared_digest_verified is second.bundle.declared_digest_verified is False
    assert second.qualified_for_runtime is False


def test_only_packaged_schema_reads_occur_and_no_workspace_lookup_is_added(example, monkeypatch):
    example[0]["workspace_capability_binding"] = workspace_binding()
    allowed = contracts.DATA / "schemas" / "domain.schema.json"
    opened = []

    def guard(original, *, descriptor):
        def read(path, *args, **kwargs):
            assert Path(path) == allowed, "structural view attempted an unrelated resource read"
            if descriptor:
                flags = args[0] if args else kwargs["flags"]
                assert not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
            else:
                mode = args[0] if args else kwargs.get("mode", "r")
                assert mode in {"r", "rt", "rb"}
            opened.append(Path(path))
            return original(path, *args, **kwargs)

        return read

    with monkeypatch.context() as limited:
        for module in (builtins, io, os):
            limited.setattr(module, "open", guard(module.open, descriptor=module is os))
        result = inspect(example)
    assert opened and set(opened) == {allowed}
    assert result.qualified_for_runtime is False


class EventLookalike:
    def is_set(self):
        raise AssertionError("event lookalike was trusted")


@pytest.mark.parametrize(
    "cancel_event", [True, object(), EventLookalike()], ids=["boolean", "object", "duck-event"]
)
def test_cancellation_requires_concrete_event_or_none(example, cancel_event):
    with pytest.raises(ValueError, match=INVALID):
        inspect(example, cancel_event=cancel_event)


def test_pre_cancelled_request_never_decodes_or_calls_child(example, monkeypatch):
    event = threading.Event()
    event.set()
    monkeypatch.setattr(
        product, "strict_json", lambda *a, **k: pytest.fail("cancelled request decoded")
    )
    calls, returned = observe_child(monkeypatch)
    with pytest.raises(ValueError, match=CANCELLED) as raised:
        inspect(example, cancel_event=event)
    assert calls == returned == []
    assert raised.value.__context__ is None and raised.value.__cause__ is None


@pytest.mark.parametrize("phase", ["decode", "schema", "metadata", "scope"])
def test_cooperative_cancellation_between_original_view_phases_prevents_child(
    example, monkeypatch, phase
):
    event = threading.Event()
    calls, returned = observe_child(monkeypatch)
    observed = []
    if phase == "schema":
        original = product.ContractRegistry.validate

        def validate(self, name, value):
            result = original(self, name, value)
            if name == "EffectiveToolsView":
                observed.append(name)
                event.set()
            return result

        monkeypatch.setattr(product.ContractRegistry, "validate", validate)
    else:
        name = {"decode": "strict_json", "metadata": "_metadata", "scope": "_scope"}[phase]
        original = getattr(product, name)

        def finish(*args, **kwargs):
            result = original(*args, **kwargs)
            observed.append(phase)
            event.set()
            return result

        monkeypatch.setattr(product, name, finish)
    with pytest.raises(ValueError, match=CANCELLED):
        inspect(example, cancel_event=event)
    assert observed and calls == returned == []


def test_actual_child_graph_cancellation_is_translated_without_publishing(example, monkeypatch):
    event = threading.Event()
    calls, returned = observe_child(monkeypatch)
    original = product._resolve
    reached = []

    def resolve(*args):
        reached.append(True)
        event.set()
        return original(*args)

    monkeypatch.setattr(product, "_resolve", resolve)
    with pytest.raises(ValueError, match=CANCELLED) as raised:
        inspect(example, cancel_event=event)
    assert reached and len(calls) == 1 and returned == []
    assert raised.value.__context__ is None and raised.value.__cause__ is None


def test_actual_child_value_failure_checks_concurrent_cancellation(example, monkeypatch):
    example[0]["bundle"]["components"].pop(1)
    event = threading.Event()
    original = product.inspect_bundle_candidate
    failures = []

    def child(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except ValueError as error:
            failures.append(str(error))
            event.set()
            raise

    monkeypatch.setattr(product, "inspect_bundle_candidate", child)
    with pytest.raises(ValueError, match=CANCELLED):
        inspect(example, cancel_event=event)
    assert failures == ["extension_bundle_candidate"]


@pytest.mark.parametrize("cancel_at", [1, 3], ids=["after-child", "between-membership-checks"])
def test_cancellation_after_real_child_and_during_membership_prevents_publication(
    example, monkeypatch, cancel_at
):
    event = threading.Event()
    _, returned = observe_child(monkeypatch)
    original = product._check
    after_child = []

    def check(cancel_event):
        if returned:
            after_child.append(True)
            if len(after_child) == cancel_at:
                event.set()
        return original(cancel_event)

    monkeypatch.setattr(product, "_check", check)
    with pytest.raises(ValueError, match=CANCELLED):
        inspect(example, cancel_event=event)
    assert len(returned) == 1 and len(after_child) == cancel_at


def test_cancellation_after_full_view_encoding_is_checked_before_return(example, monkeypatch):
    event = threading.Event()
    _, returned = observe_child(monkeypatch)
    original = product.canonical_json
    encoded_views = []

    def encode(value):
        result = original(value)
        if type(value) is dict and "availability" in value:
            encoded_views.append(result)
            event.set()
        return result

    monkeypatch.setattr(product, "canonical_json", encode)
    with pytest.raises(ValueError, match=CANCELLED):
        inspect(example, cancel_event=event)
    assert len(returned) == len(encoded_views) == 1
