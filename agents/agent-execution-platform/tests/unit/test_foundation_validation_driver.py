"""Acceptance selection and environment isolation without live dependencies."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

DRIVER = Path(__file__).resolve().parents[2] / "tools/foundation-validation/check.py"


def test_acceptance_rejects_inherited_partial_test_selection(tmp_path):
    (tmp_path / "test_trial.py").write_text(
        "def test_allowed(): pass\ndef test_required(): assert False\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", str(DRIVER), "_pytest", "-p", "no:cacheprovider", "test_trial.py"],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_ADDOPTS": "-k allowed", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert result.returncode != 0, "Omitting required proof must not report acceptance"
    assert json.loads(result.stdout)["status"] == "failed"


@pytest.mark.parametrize("component", ["backend", "deployment"])
def test_uv_commands_use_only_the_selected_component_environment(tmp_path, monkeypatch, component):
    spec = importlib.util.spec_from_file_location("foundation_validation_driver", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "snapshot" / component
    root.mkdir(parents=True)
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "unrelated-environment"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "another-environment"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k omit_required_proof")
    observed = []

    def execute(command, **kwargs):
        observed.append(kwargs.get("env", os.environ))
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(module.subprocess, "run", execute)
    for command in (["uv", "sync", "--frozen"], ["uv", "run", "--frozen", "python", "-B"]):
        module.run(root, "fixture", command)
    assert len(observed) == 2
    for environment in observed:
        assert environment["UV_PROJECT_ENVIRONMENT"] == str(root / ".venv")
        assert "VIRTUAL_ENV" not in environment
        assert "PYTEST_ADDOPTS" not in environment
