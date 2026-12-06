"""OIDC acceptance supplies owned native proof without caller configuration."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


def driver():
    source = Path(__file__).resolve().parents[2] / "tools/oidc-profile-validation/check.py"
    spec = importlib.util.spec_from_file_location("oidc_driver_inputs", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def foundation(module, monkeypatch):
    owner = SimpleNamespace(run=lambda *args, **kwargs: None, web_inventory=lambda *_: None)
    owner.validate = lambda root, _mode: owner.run(
        root, "backend-independent-oracle", ["python", "_pytest"], json_output=True
    )
    monkeypatch.setattr(module, "load_module", lambda *_: SimpleNamespace(foundation=owner))
    return owner


def test_only_inherited_backend_receives_explicit_native_prerequisite(tmp_path, monkeypatch):
    module = driver()
    root = tmp_path / "source"
    executable = tmp_path / "cosign"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o700)
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(executable))
    monkeypatch.setenv("AEP_UNRELATED_OVERRIDE", "excluded")
    owner = foundation(module, monkeypatch)
    original_run = owner.run
    observed = []
    monkeypatch.setattr(
        module,
        "command",
        lambda _root, stage, argv, *_args, **kwargs: observed.append((stage, argv, kwargs)),
    )
    module.inherited(root, None, tmp_path)
    backend = next(row for row in observed if row[0] == "inherited-backend-independent-oracle")
    assert backend[2]["extra"] == {"AEP_COSIGN_EXECUTABLE": str(executable)}
    assert all(row[2].get("extra") is None for row in observed if row is not backend)
    assert not any(key.startswith("AEP_") for key in module.environment(root, tmp_path))
    assert owner.run is original_run


@pytest.mark.parametrize("selected", [None, "relative/cosign"])
def test_missing_absolute_native_input_blocks_before_inherited_trials(
    tmp_path, monkeypatch, selected
):
    module = driver()
    if selected is None:
        monkeypatch.delenv("AEP_COSIGN_EXECUTABLE", raising=False)
    else:
        monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", selected)
    foundation(module, monkeypatch)
    observed = []
    monkeypatch.setattr(module, "command", lambda *_args, **_kwargs: observed.append(True))
    with pytest.raises(module.StageFailure) as stopped:
        module.inherited(tmp_path / "source", None, tmp_path)
    assert stopped.value.category == "cosign-executable-required"
    assert observed == []


@pytest.mark.parametrize("kind", ["directory", "nonexecutable", "symlink"])
def test_native_prerequisite_rejects_unusable_files(tmp_path, monkeypatch, kind):
    module = driver()
    target = tmp_path / "cosign"
    if kind == "directory":
        target.mkdir()
    elif kind == "nonexecutable":
        target.write_text("fixture")
        target.chmod(0o600)
    else:
        source = tmp_path / "real"
        source.write_text("fixture")
        source.chmod(0o700)
        target.symlink_to(source)
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(target))
    with pytest.raises(module.StageFailure):
        module.native_test_environment()
