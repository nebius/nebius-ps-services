"""Acceptance input reconciliation retains exact pins and real crypto proof."""

import importlib.util
from pathlib import Path


def driver():
    source = Path(__file__).resolve().parents[2] / "tools/prompt-cache-validation/check.py"
    spec = importlib.util.spec_from_file_location("prompt_cache_driver_inputs", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frozen_inputs_match_reviewed_sources():
    module = driver()
    module.immutable_inputs(module.PROJECT)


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


def test_trial_receives_owned_verifier_instead_of_caller_override(tmp_path, monkeypatch):
    module = driver()
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", "/unrelated/caller/tool")
    observed = []
    monkeypatch.setattr(module, "command", lambda *_args, **kwargs: observed.append(kwargs))
    module.run_pytest(tmp_path / "source", "backend", None, tmp_path)
    assert observed[0]["extra"]["AEP_COSIGN_EXECUTABLE"] == str(tmp_path / "cosign")
    assert "AEP_COSIGN_EXECUTABLE" not in module.environment(tmp_path / "source", tmp_path)
