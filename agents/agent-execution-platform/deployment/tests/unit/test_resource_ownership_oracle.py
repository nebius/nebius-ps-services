"""Independent exact ownership cases; no renderer, target, or verifier proof."""

import hashlib
import json
import stat
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

import pytest
from tests.unit.ownership_fixture_adapter import adapt_ownership_fixture

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "slice008"


def _load_bound(entry):
    path = _FIXTURES / entry["path"].removeprefix("fixtures/")
    assert not path.is_symlink()
    raw = path.read_bytes()
    assert len(raw) == entry["bytes"]
    assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
    return json.loads(raw)


def _freeze(value, backing):
    if isinstance(value, dict):
        copy = {key: _freeze(item, backing) for key, item in value.items()}
        backing.append(copy)
        return MappingProxyType(copy)
    if isinstance(value, list):
        return tuple(_freeze(item, backing) for item in value)
    return value


def _plain(value):
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _assert_immutable(value):
    if isinstance(value, Mapping):
        with pytest.raises(TypeError):
            value["__test_mutation__"] = None
        for child in value.values():
            _assert_immutable(child)
    elif isinstance(value, tuple):
        for child in value:
            _assert_immutable(child)
    else:
        assert not isinstance(value, (dict, list, set, bytearray))


def _tree(root):
    root_info = root.lstat()
    assert stat.S_ISDIR(root_info.st_mode)
    rows = [(".", stat.S_IMODE(root_info.st_mode), None)]
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        assert stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
        rows.append(
            (
                str(path.relative_to(root)),
                stat.S_IMODE(info.st_mode),
                path.read_bytes() if stat.S_ISREG(info.st_mode) else None,
            )
        )
    return rows


def _run(case_id, tmp_path, monkeypatch):
    index_path = _FIXTURES / "ownership" / "cases.json"
    index_bytes = index_path.read_bytes()
    index = json.loads(index_bytes)
    selected = [case for case in index["cases"] if case["id"] == case_id]
    assert len(selected) == 1
    case = selected[0]
    inputs, expected = _load_bound(case["input"]), _load_bound(case["expected"])
    # Adapt only after verifying both historical files against their frozen hashes.
    inputs, expected = adapt_ownership_fixture(inputs, expected)
    scope_rows = inputs["rendered"]["kind_scopes"]
    scopes = {(row["api_group"], row["version"], row["kind"]): row["scope"] for row in scope_rows}
    assert len(scopes) == len(scope_rows)
    inputs["rendered"]["kind_scopes"] = scopes
    grants = {}
    for row in inputs["cluster_owners"]:
        key = tuple(
            row["resource_key"][name]
            for name in ("cluster_binding", "api_group", "kind", "namespace", "name")
        )
        assert key not in grants
        grants[key] = row["owner_instance_id"]
    inputs["cluster_owners"] = grants
    backing = []
    args = _freeze(inputs, backing)
    before_inputs = _plain(args)
    monkeypatch.chdir(tmp_path)
    before_tree = _tree(tmp_path)
    before_fixtures = _tree(_FIXTURES)

    # Collection never imports product modules. A missing implementation is red.
    from aep_deployment.plan import normalize_installation_resources

    if "exception" in expected:
        assert expected["exception"] == "ValueError"
        with pytest.raises(ValueError) as caught:
            normalize_installation_resources(**args)
        assert type(caught.value) is ValueError
        assert str(caught.value) == expected["code"]
    else:
        result = normalize_installation_resources(**args)
        assert isinstance(result, tuple)
        assert _plain(result) == expected["return"]
        _assert_immutable(result)
        assert _plain(args) == before_inputs
        # The caller still owns underlying dictionaries; output must be detached.
        for mapping in backing:
            mapping.clear()
        assert _plain(result) == expected["return"]
    if "exception" in expected:
        assert _plain(args) == before_inputs
    assert _tree(tmp_path) == before_tree
    assert _tree(_FIXTURES) == before_fixtures
    assert index_path.read_bytes() == index_bytes
    _load_bound(case["input"])
    _load_bound(case["expected"])


def test_own_normalize(tmp_path, monkeypatch):
    _run("OWN-NORMALIZE", tmp_path, monkeypatch)


def test_own_empty_namespace(tmp_path, monkeypatch):
    _run("OWN-EMPTY-NAMESPACE", tmp_path, monkeypatch)


def test_own_foreign_namespace(tmp_path, monkeypatch):
    _run("OWN-FOREIGN-NAMESPACE", tmp_path, monkeypatch)


def test_own_foundation_namespace(tmp_path, monkeypatch):
    _run("OWN-FOUNDATION-NAMESPACE", tmp_path, monkeypatch)


def test_own_unknown_scope(tmp_path, monkeypatch):
    _run("OWN-UNKNOWN-SCOPE", tmp_path, monkeypatch)


def test_own_version_collision(tmp_path, monkeypatch):
    _run("OWN-VERSION-COLLISION", tmp_path, monkeypatch)


def test_own_foreign_owner(tmp_path, monkeypatch):
    _run("OWN-FOREIGN-OWNER-owner_deployment_id", tmp_path, monkeypatch)
    _run("OWN-FOREIGN-OWNER-owner_id", tmp_path, monkeypatch)
    _run("OWN-FOREIGN-OWNER-owner_release_name", tmp_path, monkeypatch)
    _run("OWN-FOREIGN-OWNER-owner_release_namespace", tmp_path, monkeypatch)


def test_own_same_owner(tmp_path, monkeypatch):
    _run("OWN-SAME-OWNER", tmp_path, monkeypatch)


def test_own_list_hook(tmp_path, monkeypatch):
    _run("OWN-LIST-HOOK", tmp_path, monkeypatch)


def test_own_uid_missing(tmp_path, monkeypatch):
    _run("OWN-UID-MISSING", tmp_path, monkeypatch)


def test_own_site_target(tmp_path, monkeypatch):
    _run("OWN-SITE-TARGET", tmp_path, monkeypatch)
    _run("OWN-SITE-UNDECLARED", tmp_path, monkeypatch)


def test_own_operator_cluster_grant(tmp_path, monkeypatch):
    _run("OWN-OPERATOR-CLUSTER", tmp_path, monkeypatch)
    _run("OWN-OPERATOR-NO-GRANT", tmp_path, monkeypatch)


@pytest.mark.parametrize(
    "case,code",
    [
        ("duplicate", "historical_fixture_shape"),
        ("shape", "historical_fixture_shape"),
        ("unit", "historical_fixture_unit"),
    ],
)
def test_historical_projection_rejects_ambiguous_or_unknown_inputs(case, code):
    import copy

    index = json.loads((_FIXTURES / "ownership/cases.json").read_bytes())
    value = _load_bound(index["cases"][0]["input"])
    if case == "duplicate":
        value["instances"].append(copy.deepcopy(value["instances"][0]))
    elif case == "shape":
        value["instances"][0]["unexpected"] = True
    else:
        value["instances"][0]["unit_id"] = "unknown"
    with pytest.raises(ValueError, match="^" + code + "$"):
        adapt_ownership_fixture(value)
