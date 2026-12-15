"""Driver regressions; synthetic reports never constitute native signature proof."""

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

FOUNDATION = "tests/unit/test_foundation_contract.py::"
MANIFEST = "tests/unit/test_release_manifest.py::"
NATIVE = FOUNDATION + "test_role_artifact_composes_real_cosign_verification"
OBLIGATIONS = {
    "valid": {
        NATIVE,
        FOUNDATION + "test_role_file_consumer_controls_after_unit_only_verified_seam[valid]",
        MANIFEST + "test_real_signature_binds_original_bytes_and_evidence",
    },
    "file_digest": {
        FOUNDATION + "test_role_file_consumer_controls_after_unit_only_verified_seam[file_digest]",
    },
    "manifest_tamper": {
        FOUNDATION
        + "test_role_artifact_requires_canonical_trust_before_file_access[manifest_changed]",
        *(
            MANIFEST + "test_changed_original_bytes_never_reuse_signature[" + case + "]"
            for case in ("whitespace", "reserialized", "field")
        ),
    },
    "signature": {
        MANIFEST + "test_substituted_signature_with_rebound_digests_fails_actual_crypto",
    },
    "untrusted_key": {
        MANIFEST + "test_independent_trust_cannot_come_from_artifact_metadata[wrong_key]",
        MANIFEST + "test_independent_trust_cannot_come_from_artifact_metadata[revoked_key]",
        MANIFEST + "test_wrong_key_even_when_trusted_fails_actual_crypto",
    },
    **{
        case: {
            FOUNDATION
            + "test_role_file_consumer_controls_after_unit_only_verified_seam["
            + case
            + "]"
        }
        for case in ("path_escape", "symlink", "executable_mode")
    },
}


@pytest.fixture
def driver():
    path = Path(__file__).resolve().parents[3] / "tools/prompt-cache-validation/check.py"
    spec = importlib.util.spec_from_file_location("prompt_cache_driver_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def executable(tmp_path):
    path = tmp_path / "synthetic-tool-never-executed"
    path.write_bytes(b"synthetic fixture, not a trusted verifier")
    path.chmod(0o500)
    return path


@pytest.mark.parametrize("obligation", OBLIGATIONS)
def test_retired_rsa_obligations_require_current_canonical_tests(driver, obligation):
    assert OBLIGATIONS[obligation] <= driver.REQUIRED["backend"]
    assert not any(
        "test_release_artifact_binding_requires_actual_signature_and_exact_bytes[" in node
        for node in driver.REQUIRED["backend"]
    )


def test_replacement_manifest_oracle_has_an_exact_static_pin(driver):
    relative = "tests/unit/test_release_manifest.py"
    assert (
        driver.FROZEN_INPUTS[relative]
        == "c34f2e153de4b7b6cee098be2a66ab1e05b8f6d205d15b5328e88e0e8b17c9e9"
    )
    assert (
        driver.CURRENT_POSTIMAGES[relative]
        == hashlib.sha256((driver.PROJECT / relative).read_bytes()).hexdigest()
    )


def test_current_sources_satisfy_reviewed_composition_and_not_historical_guard(driver):
    driver.composition_inputs(driver.PROJECT)
    with pytest.raises(driver.StageFailure, match="frozen-input-drift"):
        driver.immutable_inputs(driver.PROJECT)


@pytest.mark.parametrize(
    "relative",
    [
        "docs/contracts/openapi.json",
        "docs/contracts/schemas/domain.schema.json",
        "src/ai_support/data/schemas/domain.schema.json",
        "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts",
        "frontend/src/lib/contract-identity.test.tsx",
        "frontend/src/lib/session.body.test.ts",
        "frontend/src/test/foundation.test.ts",
        "tests/integration/test_prompt_cache_contract_parity.py",
        "tests/unit/test_foundation_contract.py",
        "tests/unit/test_release_manifest.py",
        "tests/unit/test_package.py",
        "pyproject.toml",
        "uv.lock",
        "docs/contracts/human-access.json",
    ],
)
def test_reviewed_upload_bindings_still_reject_any_byte_drift(driver, monkeypatch, relative):
    original = driver.stable_file

    def changed(path):
        value = original(path)
        return value + b"\n" if path == driver.PROJECT / relative else value

    monkeypatch.setattr(driver, "stable_file", changed)
    with pytest.raises(driver.StageFailure, match="composition-input-drift"):
        driver.composition_inputs(driver.PROJECT)


@pytest.mark.parametrize("old_inputs", [("first", "second"), ("first",), ("second",), ()])
def test_current_composition_rejects_historical_or_mixed_inputs(
    driver, monkeypatch, tmp_path, old_inputs
):
    original = {name: ("historical-" + name).encode() for name in ("first", "second")}
    current = {name: ("current-" + name).encode() for name in original}
    monkeypatch.setattr(driver, "FROZEN_INPUTS", {k: driver.digest(v) for k, v in original.items()})
    monkeypatch.setattr(
        driver, "CURRENT_POSTIMAGES", {k: driver.digest(v) for k, v in current.items()}
    )
    extra = tmp_path / "docs/contracts/human-access.json"
    extra.parent.mkdir(parents=True)
    extra.write_bytes(b"current-access")
    monkeypatch.setattr(
        driver,
        "CURRENT_ADDITIONAL_INPUTS",
        {"docs/contracts/human-access.json": driver.digest(b"current-access")},
    )
    for name, content in current.items():
        (tmp_path / name).write_bytes(original[name] if name in old_inputs else content)
    if old_inputs:
        with pytest.raises(driver.StageFailure, match="composition-input-drift"):
            driver.composition_inputs(tmp_path)
    else:
        driver.composition_inputs(tmp_path)


def test_current_composition_rejects_unreviewed_override_paths(driver, monkeypatch):
    monkeypatch.setattr(
        driver, "CURRENT_POSTIMAGES", {**driver.CURRENT_POSTIMAGES, "unreviewed": "0" * 64}
    )
    with pytest.raises(driver.StageFailure, match="unreviewed-composition-input"):
        driver.composition_inputs(driver.PROJECT)


def test_client_generation_obligation_names_the_actual_source_case(driver):
    relative = "frontend/src/lib/__tests__/prompt-cache-contracts.oracle.test.ts"
    titles = re.findall(
        r'\bit\("(PC20-CLIENT-GEN-002 [^"\r\n]+)",',
        (driver.PROJECT / relative).read_text(),
    )
    assert len(titles) == 1
    expected = relative + "::PC20 deterministic client generation " + titles[0]
    actual = {
        key: value for key, value in driver.CLIENT_REQUIRED.items() if "PC20-CLIENT-GEN-002" in key
    }
    assert actual == {expected: 1}
    assert sum(driver.CLIENT_REQUIRED.values()) == 222


def test_native_prerequisite_returns_only_the_explicit_tool(driver, executable, monkeypatch):
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(executable))
    monkeypatch.setenv("AEP_UNRELATED", "excluded")
    assert driver.native_test_environment() == {"AEP_COSIGN_EXECUTABLE": str(executable)}


@pytest.mark.parametrize("kind", ["missing", "relative", "directory", "symlink", "nonexecutable"])
def test_native_prerequisite_rejects_unsafe_or_missing_tool(driver, executable, monkeypatch, kind):
    if kind == "missing":
        monkeypatch.delenv("AEP_COSIGN_EXECUTABLE", raising=False)
    else:
        path = executable
        if kind == "relative":
            path = Path("relative-tool")
        elif kind == "directory":
            path = executable.parent
        elif kind == "symlink":
            path = executable.with_name("symlink")
            path.symlink_to(executable)
        else:
            executable.chmod(0o400)
        monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(path))
    with pytest.raises(driver.StageFailure, match="cosign-executable-required"):
        driver.native_test_environment()


@pytest.mark.parametrize("lane", ["backend", "server", "parity"])
def test_native_environment_reaches_only_backend_without_changing_command(
    driver, executable, monkeypatch, tmp_path, lane
):
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(executable))
    monkeypatch.setenv("AEP_UNRELATED", "excluded")
    native = driver.native_test_environment()
    calls = []
    monkeypatch.setattr(driver, "command", lambda *args, **kwargs: calls.append((args, kwargs)))
    driver.run_pytest(tmp_path, lane, "diagnostics", tmp_path, native)
    ((args, kwargs),) = calls
    assert args[2] == [
        str(tmp_path / ".venv/bin/python"),
        "-B",
        str(tmp_path / "tools/prompt-cache-validation/check.py"),
        "_pytest",
        lane,
    ]
    assert kwargs["mandatory"] == len(driver.REQUIRED[lane])
    assert kwargs["report_kind"] == "pytest"
    env = driver.environment(tmp_path, tmp_path, kwargs.get("extra"))
    assert env.get("AEP_COSIGN_EXECUTABLE") == (str(executable) if lane == "backend" else None)
    assert "AEP_UNRELATED" not in env


def test_missing_native_prerequisite_stops_before_any_child(driver, monkeypatch, tmp_path):
    monkeypatch.delenv("AEP_COSIGN_EXECUTABLE", raising=False)
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    launches = []
    monkeypatch.setattr(driver, "capture_process", lambda *args: launches.append(args))
    diagnostics = driver.Diagnostics()
    with pytest.raises(driver.StageFailure):
        driver.snapshot("all", diagnostics)
    assert launches == []
    assert diagnostics.first_failure["category"] == "cosign-executable-required"


def test_snapshot_captures_native_prerequisite_before_sanitized_children(
    driver, executable, monkeypatch, tmp_path
):
    source = tmp_path / "source"
    source.mkdir()
    relative = Path("fixture.py")
    monkeypatch.setattr(driver, "PROJECT", source)
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("AEP_COSIGN_EXECUTABLE", str(executable))
    monkeypatch.setattr(driver, "composition_inputs", lambda root: None)
    monkeypatch.setattr(
        driver,
        "load_module",
        lambda *args: SimpleNamespace(candidate_file=lambda *args: (b"fixture", 0o600)),
    )
    monkeypatch.setattr(driver, "candidate_paths", lambda *args: [relative])
    monkeypatch.setattr(driver, "tracked_snapshot_state", lambda *args: {})
    monkeypatch.setattr(driver, "stable_file", lambda *args: b"fixture")
    monkeypatch.setattr(driver, "verify_snapshot", lambda *args: None)

    def launch(argv, root, env):
        assert "AEP_COSIGN_EXECUTABLE" not in env
        monkeypatch.delenv("AEP_COSIGN_EXECUTABLE")
        return 0, str(source).encode(), {}, False

    observed = []
    monkeypatch.setattr(driver, "capture_process", launch)
    monkeypatch.setattr(driver, "validate", lambda *args: observed.append(args[-1]))
    driver.snapshot("all", driver.Diagnostics())
    assert observed == [{"AEP_COSIGN_EXECUTABLE": str(executable)}]


@pytest.mark.parametrize("outcome", ["passed", "missing", "skipped", "xfail", "error", "duplicate"])
def test_report_requires_exact_native_collection_and_unskipped_success(
    driver, monkeypatch, capsys, outcome
):
    def run(args, plugins):
        assert "tests/unit/test_release_manifest.py" in args
        (observer,) = plugins
        nodes = sorted(driver.REQUIRED["backend"])
        if outcome == "missing":
            nodes.remove(NATIVE)
        collected = nodes + ([NATIVE] if outcome == "duplicate" else [])
        observer.pytest_collection_finish(
            SimpleNamespace(items=[SimpleNamespace(nodeid=node) for node in collected])
        )
        for node in nodes:
            report = SimpleNamespace(nodeid=node, when="call", outcome="passed")
            if node == NATIVE:
                if outcome in {"skipped", "xfail"}:
                    report.outcome = "skipped"
                if outcome == "xfail":
                    report.wasxfail = "synthetic expected failure"
                if outcome == "error":
                    report.when, report.outcome = "setup", "failed"
            observer.pytest_runtest_logreport(report)
        return 0

    monkeypatch.setattr(pytest, "main", run)
    result = driver.pytest_report("backend")
    report = json.loads(capsys.readouterr().out)
    assert result == (0 if outcome == "passed" else 1)
    assert report["status"] == ("passed" if outcome == "passed" else "failed")
