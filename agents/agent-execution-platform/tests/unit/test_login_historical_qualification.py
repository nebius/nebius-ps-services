"""Current caller qualification; original inventory and producer evidence stay immutable."""

import importlib.util
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT = Path(__file__).resolve().parents[2]
FIXTURE = Path("tests/fixtures/oidc_login")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy(root, relative):
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT / relative, target)


@pytest.fixture
def qualified(tmp_path):
    fixture = tmp_path / FIXTURE
    shutil.copytree(PROJECT / FIXTURE / "historical_v1_3", fixture / "historical_v1_3")
    for relative in ("identity.py", "historical_canonical.py"):
        copy(tmp_path, FIXTURE / relative)
    for relative in ("pyproject.toml", "uv.lock"):
        copy(tmp_path, relative)
    module = load(fixture / "identity.py", "current_historical_qualification")
    # Synthetic guard-branch testing, not historical interpreter qualification.
    module.sys = SimpleNamespace(version_info=(3, 12, 0))
    return tmp_path, module


def test_exact_current_inputs_keep_original_manifest(qualified):
    root, sut = qualified
    historical = sut.qualified_historical_environment()
    assert historical == root / FIXTURE / "historical_v1_3"
    old = json.loads((historical / "manifest.json").read_bytes())
    assert old["environment_inputs"] != sut.HISTORICAL_QUALIFICATION["environment_inputs"]
    assert (historical / "manifest.json").read_bytes() == (
        PROJECT / FIXTURE / "historical_v1_3/manifest.json"
    ).read_bytes()


@pytest.mark.parametrize(
    "relative",
    [
        "pyproject.toml",
        "uv.lock",
        FIXTURE / "historical_v1_3/manifest.json",
        FIXTURE / "historical_v1_3/produce.py",
        FIXTURE / "historical_v1_3/src/ai_support/db/migrate.py",
        FIXTURE / "historical_canonical.py",
    ],
)
def test_any_bound_input_drift_rejected(qualified, relative):
    root, sut = qualified
    path = root / relative
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(sut.IdentityFixtureError, match="input changed"):
        sut.qualified_historical_environment()


@pytest.mark.parametrize("version", [(3, 11, 9), (3, 13, 0), (4, 12, 0)])
def test_interpreter_minor_is_explicit(qualified, monkeypatch, version):
    _, sut = qualified
    monkeypatch.setattr(sut, "sys", SimpleNamespace(version_info=version))
    with pytest.raises(sut.IdentityFixtureError, match="qualified Python 3.12"):
        sut.qualified_historical_environment()


@pytest.mark.parametrize("kind", ["missing", "symlink", "oversized", "directory"])
def test_unsafe_input_is_rejected(qualified, kind):
    root, sut = qualified
    path = root / "uv.lock"
    path.unlink()
    if kind == "symlink":
        path.symlink_to(PROJECT / "uv.lock")
    elif kind == "oversized":
        with path.open("wb") as stream:
            stream.truncate(4 * 1024 * 1024 + 1)
    elif kind == "directory":
        path.mkdir()
    with pytest.raises(sut.IdentityFixtureError, match="qualification input"):
        sut.qualified_historical_environment()


def test_historical_manifest_cannot_rebind_mutated_source(qualified):
    root, sut = qualified
    path = root / FIXTURE / "historical_v1_3/manifest.json"
    value = json.loads(path.read_bytes())
    value["files"].clear()
    path.write_text(json.dumps(value))
    with pytest.raises(sut.IdentityFixtureError, match="input changed"):
        sut.qualified_historical_environment()


@pytest.fixture
def inventory(tmp_path):
    path = FIXTURE / "inventory.json"
    value = json.loads((PROJECT / path).read_bytes())
    for relative in (*value["files"], path):
        copy(tmp_path, relative)
    sut = load(PROJECT / FIXTURE / "check.py", "current_login_inventory_guard")
    return tmp_path, sut, value


def test_inventory_accepts_only_current_caller_and_returns_original_rows(inventory):
    root, sut, original = inventory
    assert sut.inventory(root) == original
    assert original["files"]["tests/fixtures/oidc_login/identity.py"]["sha256"] == (
        "02757b5b874f4b3c95fe64799b9b90a372bfe26f52907634695a73324a3b1cf7"
    )


@pytest.mark.parametrize(
    "relative",
    [
        FIXTURE / "identity.py",
        FIXTURE / "historical_canonical.py",
        FIXTURE / "historical_v1_3/produce.py",
        "tests/integration/backend/test_login_identity.py",
        "tools/foundation-validation/check.py",
    ],
)
def test_inventory_denies_other_caller_or_original_row_drift(inventory, relative):
    root, sut, _ = inventory
    path = root / relative
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(sut.DriverError):
        sut.inventory(root)


def test_inventory_denies_caller_mode_drift(inventory):
    root, sut, _ = inventory
    (root / FIXTURE / "identity.py").chmod(0o600)
    with pytest.raises(sut.DriverError, match="frozen-input-drift"):
        sut.inventory(root)


@pytest.mark.parametrize("change", ["identity", "extra", "case", "format"])
def test_original_inventory_cannot_be_regenerated_or_extended(inventory, change):
    root, sut, value = inventory
    if change == "identity":
        value["files"]["tests/fixtures/oidc_login/identity.py"]["sha256"] = "0" * 64
    elif change == "extra":
        value["files"]["new.py"] = {"sha256": "0" * 64, "mode": 420}
    elif change == "case":
        next(iter(value["groups"].values()))["cases"].clear()
    (root / FIXTURE / "inventory.json").write_text(json.dumps(value))
    with pytest.raises(sut.DriverError, match="original-inventory-binding"):
        sut.inventory(root)


SHARED_CURRENT_CALLERS = (
    "tools/foundation-validation/check.py",
    "tests/integration/backend/test_login_identity.py",
    "tests/fixtures/foundation.py",
    "tests/integration/test_domain_storage_oracle.py",
    "tests/integration/test_foundation_oracle.py",
    "tests/fixtures/oidc_login/full_runtime.py",
    "tests/fixtures/oidc_profile.py",
)


@pytest.mark.parametrize("relative", SHARED_CURRENT_CALLERS)
def test_current_shared_caller_bytes_are_exact(inventory, relative):
    root, sut, _ = inventory
    path = root / relative
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(sut.DriverError):
        sut.inventory(root)


@pytest.mark.parametrize("relative", SHARED_CURRENT_CALLERS)
def test_current_shared_caller_modes_are_exact(inventory, relative):
    root, sut, _ = inventory
    (root / relative).chmod(0o600)
    with pytest.raises(sut.DriverError):
        sut.inventory(root)


@pytest.mark.parametrize(
    "relative", ("tests/fixtures/oidc_login/identity.py", *SHARED_CURRENT_CALLERS)
)
@pytest.mark.parametrize("field", ["sha256", "mode"])
def test_original_caller_rows_cannot_be_rebound(inventory, relative, field):
    root, sut, value = inventory
    value["files"][relative][field] = "0" * 64 if field == "sha256" else 0o600
    (root / FIXTURE / "inventory.json").write_text(json.dumps(value))
    with pytest.raises(sut.DriverError, match="original-inventory-binding"):
        sut.inventory(root)


@pytest.mark.parametrize(
    "relative", ["tools/foundation-validation/check.py", "tools/oidc-profile-validation/check.py"]
)
def test_bootstrap_drift_is_rejected_before_compilation(inventory, monkeypatch, relative):
    root, sut, _ = inventory
    (root / relative).write_text("raise AssertionError('untrusted source executed')\n")
    compiled = []
    monkeypatch.setitem(sut.__dict__, "compile", lambda *args: compiled.append(args))
    with pytest.raises(sut.DriverError, match="bootstrap-driver-drift"):
        sut.load(root, "tools/foundation-validation/check.py", "rejected_bootstrap")
    assert compiled == []


def test_reviewed_bootstrap_executes_only_bound_current_reader(inventory):
    root, sut, original = inventory
    module = sut.load(root, "tools/foundation-validation/check.py", "accepted_current_reader")
    assert Path(module.__file__) == root / "tools/foundation-validation/check.py"
    assert root == module.PROJECT
    assert sut.inventory(root) == original
    assert (root / FIXTURE / "inventory.json").read_bytes() == (
        PROJECT / FIXTURE / "inventory.json"
    ).read_bytes()


@pytest.mark.parametrize(
    "relative",
    [
        "tools/foundation-validation/check.py",
        "tests/fixtures/foundation.py",
        "tests/fixtures/oidc_login/full_runtime.py",
        "tests/fixtures/oidc_profile.py",
        "tests/integration/backend/test_login_identity.py",
    ],
)
def test_postimage_still_requires_its_original_row(inventory, monkeypatch, relative):
    root, sut, _ = inventory
    binding = sut.CURRENT_POSTIMAGES[relative]
    monkeypatch.setitem(
        sut.CURRENT_POSTIMAGES,
        relative,
        {**binding, "original": {**binding["original"], "sha256": "0" * 64}},
    )
    with pytest.raises(sut.DriverError, match="original-historical-caller-binding"):
        sut.inventory(root)


def test_current_composition_accepts_only_reviewed_source_pair(qualified):
    root, sut = qualified
    assert sut.CURRENT_SOURCE_COMPOSITION == {
        "pyproject.toml": {
            "sha256": "415bb3aac81dcfcab9aa4125619ead9c5f5891a656498e7e9d58ca7ff1af70fc",
            "mode": 0o644,
        },
        "uv.lock": {
            "sha256": "f168fb1cd188db2b9e2a6f003d5da505a6af740cc3bd44076c062ccfe68a3231",
            "mode": 0o644,
        },
    }
    assert sut.HISTORICAL_QUALIFICATION["environment_inputs"] == {
        "pyproject.toml": "074ffe7601146ca5ba5c3025d8ac84cf64b16d7daab5154fedb5022c8e69783a",
        "uv.lock": "206fd07ce3a0025cebee20af7d2cbb347b4b9ce66f6d32492d06cd66e75fc970",
    }
    assert sut.qualified_historical_environment() == root / FIXTURE / "historical_v1_3"


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
@pytest.mark.parametrize("drift", ["missing", "gap", "duplicate", "future", "timestamp", "bool"])
def test_current_login_ledger_rejects_drift(domain, drift):
    oracle = load(
        PROJECT / "tests/integration/backend/test_login_identity.py", "current_login_ledger"
    )
    rows = {
        name: [(version, 1) for version in range(1, target + 1)]
        for name, target in (("application", 71), ("knowledge", 3), ("memory", 3))
    }
    oracle.assert_current_ledgers(rows)
    entries = rows[domain]
    if drift == "missing":
        del rows[domain]
    elif drift == "gap":
        del entries[1]
    elif drift == "duplicate":
        entries.append(entries[-1])
    elif drift == "future":
        entries.append((len(entries) + 1, 1))
    elif drift == "timestamp":
        entries[0] = (1, None)
    elif drift == "bool":
        entries[0] = (True, 1)
    with pytest.raises(AssertionError):
        oracle.assert_current_ledgers(rows)


@pytest.mark.parametrize(
    "replaced", [("pyproject.toml", "uv.lock"), ("pyproject.toml",), ("uv.lock",)]
)
def test_historical_or_mixed_pair_is_not_a_current_source_alternative(
    qualified, monkeypatch, replaced
):
    import hashlib

    root, sut = qualified
    # Synthetic historical bytes exercise the branch without embedding an old
    # lockfile. Their real hashes satisfy the historical record, never the
    # separately bound current composition.
    historical = {
        "pyproject.toml": b"historical pyproject input\n",
        "uv.lock": b"historical lock input\n",
    }
    monkeypatch.setitem(
        sut.HISTORICAL_QUALIFICATION,
        "environment_inputs",
        {name: hashlib.sha256(raw).hexdigest() for name, raw in historical.items()},
    )
    for name in replaced:
        (root / name).write_bytes(historical[name])
    with pytest.raises(sut.IdentityFixtureError, match="qualification input changed"):
        sut.qualified_historical_environment()


@pytest.mark.parametrize("relative", ["pyproject.toml", "uv.lock"])
@pytest.mark.parametrize("mode", [0o600, 0o755])
def test_current_source_pair_rejects_mode_drift(qualified, relative, mode):
    root, sut = qualified
    (root / relative).chmod(mode)
    with pytest.raises(sut.IdentityFixtureError, match="qualification input is unsafe"):
        sut.qualified_historical_environment()
