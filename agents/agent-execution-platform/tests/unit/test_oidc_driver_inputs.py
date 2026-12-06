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


def test_inherited_backend_receives_verified_trial_tool_not_caller_path(tmp_path, monkeypatch):
    module = driver()
    root = tmp_path / "source"
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", "/synthetic/source/cosign")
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
    prepared = next(row for row in observed if row[0] == "native-crypto-verifier")
    assert "_snapshot_tool" in prepared[1][-3]
    assert prepared[1][-2:] == ["/synthetic/source/cosign", str(tmp_path / "cosign")]
    backend = next(row for row in observed if row[0] == "inherited-backend-independent-oracle")
    assert backend[2]["extra"] == {"AEP_COSIGN_EXECUTABLE": str(tmp_path / "cosign")}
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
    assert stopped.value.category == "pinned-local-tool-required"
    assert observed == []
