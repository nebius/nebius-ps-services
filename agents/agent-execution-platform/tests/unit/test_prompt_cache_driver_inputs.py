"""Acceptance input reconciliation retains exact pins and real crypto proof."""

import importlib.util
from pathlib import Path

import pytest


def driver():
    source = Path(__file__).resolve().parents[2] / "tools/prompt-cache-validation/check.py"
    spec = importlib.util.spec_from_file_location("prompt_cache_driver_inputs", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_current_composition_inputs_match_reviewed_sources():
    module = driver()
    module.composition_inputs(module.PROJECT)


@pytest.mark.parametrize(
    "source",
    [
        "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts",
        "tests/integration/test_prompt_cache_contract_parity.py",
    ],
)
def test_changed_parity_oracle_refuses_composition(tmp_path, source):
    module = driver()
    for name in module.FROZEN_INPUTS.keys() | module.CURRENT_ADDITIONAL_INPUTS.keys():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((module.PROJECT / name).read_bytes())
    module.composition_inputs(tmp_path)
    with (tmp_path / source).open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(module.StageFailure, match="^composition-input-drift$"):
        module.composition_inputs(tmp_path)


def test_current_signature_cases_remain_mandatory():
    required = driver().REQUIRED["backend"]
    assert not any(
        "test_release_artifact_binding_requires_actual_signature" in item for item in required
    )
    assert (
        "tests/unit/test_foundation_contract.py::test_role_artifact_composes_real_cosign_verification"
        in required
    )
    assert (
        "tests/unit/test_release_manifest.py::test_substituted_signature_with_rebound_digests_fails_actual_crypto"
        in required
    )
    assert (
        "tests/unit/test_release_manifest.py::test_wrong_key_even_when_trusted_fails_actual_crypto"
        in required
    )


def test_client_generation_case_matches_current_independent_oracle():
    assert any(
        "PC20-CLIENT-GEN-002 emits exactly the cache, foundation and accepted specialist closure"
        in case
        for case in driver().CLIENT_REQUIRED
    )


def test_only_backend_receives_explicit_native_environment(tmp_path, monkeypatch):
    module = driver()
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", "/unrelated/caller/tool")
    observed = []
    monkeypatch.setattr(module, "command", lambda *_args, **kwargs: observed.append(kwargs))
    native = {"AEP_COSIGN_EXECUTABLE": str(tmp_path / "cosign")}
    module.run_pytest(tmp_path / "source", "backend", None, tmp_path, native)
    module.run_pytest(tmp_path / "source", "parity", None, tmp_path, native)
    assert observed[0]["extra"] == native
    assert observed[1]["extra"] is None
    assert "AEP_COSIGN_EXECUTABLE" not in module.environment(tmp_path / "source", tmp_path)
