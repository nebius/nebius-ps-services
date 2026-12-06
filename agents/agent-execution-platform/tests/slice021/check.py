"""Frozen lane driver: actual collection, original commands, explicit proof joins."""

import json
import os
import re
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from common import (
    FRONTEND_BUILD_OUTPUTS,
    PROJECT,
    PYTHON_BUILD_OUTPUTS,
    assert_inventory,
    build_environment,
    command,
    corpus,
    environment,
    evidence_root,
    exact_copy,
    facts,
    frozen_contract,
    inventory,
    npm_setup,
    private_write,
    stable,
)
from type_inclusion import observe as type_inclusion

NATIVE = {"backend": {272, 274, 276, 281, 284, 285}, "frontend": {273, 275, 277, 278, 279, 280}}


def expected(lane):
    vectors = corpus()["vectors"]
    indices = [
        i for i, row in enumerate(vectors) if row["consumer"] in {lane, "backend_and_frontend"}
    ]
    assert len(indices) == (278 if lane == "backend" else 174)
    framework = {vectors[i]["id"] for i in indices if i not in NATIVE[lane]}
    native = {vectors[i]["id"] for i in NATIVE[lane]}
    assert len(framework) == (272 if lane == "backend" else 168) and len(native) == 6
    return framework, native


def exact_ids(actual, required):
    assert len(actual) == len(set(actual))
    assert set(actual) == required, "Missing, unexpected, duplicate or skipped vectors"


def pytest_selection(text, required):
    nodes = [line for line in text.splitlines() if "::" in line and not line.startswith(" ")]
    ids = []
    for node in nodes:
        match = re.fullmatch(
            r"tests/unit/test_specialist_contracts_oracle.py::test_specialist_contract_vector\[(S21-[^\]\r\n]+)\]",
            node,
        )
        assert match is not None, "Unexpected collected node before execution"
        ids.append(match.group(1))
    assert re.findall(r"(\d+) tests collected", text) == [str(len(required))]
    exact_ids(ids, required)
    return ids


def collect(lane, evidence):
    framework, native = expected(lane)
    if lane == "backend":
        argv = [
            "uv",
            "run",
            "--locked",
            "--no-sync",
            "python",
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/unit/test_specialist_contracts_oracle.py",
            "--collect-only",
        ]
        _, stdout, _ = command(argv, cwd=PROJECT, evidence=evidence, label="backend-collection")
        ids = pytest_selection(stdout.read_text(), framework)
    else:
        output = evidence / "frontend-collected.json"
        private_write(output, b"")
        argv = [
            str(PROJECT / "frontend/node_modules/.bin/vitest"),
            "list",
            "src/lib/__tests__/specialist-contracts.test.ts",
            "--no-static-parse",
            f"--json={output}",
        ]
        command(
            argv,
            cwd=PROJECT / "frontend",
            evidence=evidence,
            label="frontend-collection",
            env=environment(source=False),
        )
        assert output.stat().st_mode & 0o777 == 0o600 and not output.is_symlink()
        rows = json.loads(output.read_bytes())
        assert isinstance(rows, list)
        intended = PROJECT / "frontend/src/lib/__tests__/specialist-contracts.test.ts"
        assert all(Path(row["file"]).resolve() == intended for row in rows)
        ids = [row["name"] for row in rows]
    exact_ids(ids, framework)
    vectors = corpus()["vectors"]
    private_write(
        evidence / f"{lane}-selection.json",
        stable(
            {
                "framework_collection": sorted(framework),
                "native_stage_enumeration": sorted(native),
                "expected_predicates": {
                    row["id"]: row["expected_rule"]
                    for row in vectors
                    if row["id"] in framework | native
                },
                "native_is_not_framework_collection": True,
            }
        ),
    )
    return framework, native


def framework_results(lane, report, required):
    data = report.read_bytes()
    assert len(data) <= 16 * 1024 * 1024
    if lane == "backend":
        assert b"<!DOCTYPE" not in data
        root = ET.fromstring(data)
        cases = list(root.iter("testcase"))
        ids = []
        for case in cases:
            assert not any(case.find(name) is not None for name in ("error", "failure", "skipped"))
            match = re.fullmatch(
                r"test_specialist_contract_vector\[(S21-[^\]]+)\]", case.attrib["name"]
            )
            assert match is not None
            ids.append(match.group(1))
    else:
        output = json.loads(data)
        assert output["success"] is True
        assert output["numFailedTests"] == output["numPendingTests"] == output["numTodoTests"] == 0
        assert output["numPassedTests"] == output["numTotalTests"] == len(required)
        ids = []
        for file in output["testResults"]:
            for assertion in file["assertionResults"]:
                assert assertion["status"] == "passed"
                ids.append(assertion["fullName"])
    exact_ids(ids, required)
    return set(ids)


def native_results(stdout, required):
    rows = []
    for line in stdout.read_text().splitlines():
        if line.startswith("{"):
            value = json.loads(line)
            if "native_results" in value:
                rows.append(value)
    assert len(rows) == 1
    result = rows[0]["native_results"]
    assert set(result) <= required and result and all(value is True for value in result.values())
    return set(result)


def native_test_environment():
    """Accept an explicit local tool; native tests verify its immutable digest."""
    executable = os.environ.get("AEP_COSIGN_EXECUTABLE", "")
    try:
        path = Path(executable)
        metadata = path.lstat()
        if (
            not path.is_absolute()
            or not stat.S_ISREG(metadata.st_mode)
            or not os.access(path, os.X_OK)
        ):
            raise ValueError
    except (OSError, ValueError):
        raise RuntimeError(
            "Native regression requires an absolute local Cosign executable"
        ) from None
    return {"AEP_COSIGN_EXECUTABLE": str(path)}


def regression_results(report):
    """Exit zero alone permits skips; require the actual native regression too."""
    data = report.read_bytes()
    assert len(data) <= 16 * 1024 * 1024 and b"<!DOCTYPE" not in data
    root = ET.fromstring(data)
    cases = list(root.iter("testcase"))
    assert cases, "Missing backend regression results"
    identities = []
    for case in cases:
        assert not any(case.find(name) is not None for name in ("error", "failure", "skipped"))
        identities.append((case.attrib["classname"], case.attrib["name"]))
    assert len(identities) == len(set(identities)), "Duplicate backend regression results"
    assert (
        "tests.unit.test_foundation_contract",
        "test_role_artifact_composes_real_cosign_verification",
    ) in identities, "Missing native role-artifact regression"


def run_lane(lane, evidence):
    native_environment = native_test_environment() if lane == "backend" else {}
    command(
        [sys.executable, "-B", "tests/slice021/setup.py", "verify", lane],
        cwd=PROJECT,
        evidence=evidence,
        label=f"verify-{lane}-environment",
        env=environment(source=False),
    )
    framework, native = collect(lane, evidence)
    contract = frozen_contract("native-commands.json", "native-check-commands-candidate-0005.json")
    commands = {row["id"]: row for row in contract["commands"]}
    actual_framework, actual_native = set(), set()
    for identifier in contract["suite_command_ids"][lane]:
        row = commands[identifier]
        argv = list(row["argv"])
        cwd = PROJECT / "frontend" if row["cwd"] == "frontend" else PROJECT
        env = environment(source=row["cwd"] != "frontend")
        report = evidence / f"{identifier}-results.{'xml' if lane == 'backend' else 'json'}"
        if identifier in {"backend-oracles", "backend-regression"}:
            # Evidence-only suffix preserves the exact frozen check prefix.
            argv += [f"--junitxml={report}"]
        elif identifier == "frontend-oracles":
            argv += ["--reporter=json", f"--outputFile={report}"]
        if identifier.endswith("-oracles") or identifier == "backend-regression":
            private_write(report, b"")
        if identifier == "backend-regression":
            env.update(native_environment)
        if identifier == "frontend-types":
            # Enumeration is only inclusion evidence. The unchanged original
            # typecheck below must still succeed before any type vector credit.
            type_inclusion(evidence)
        if identifier in {"artifact-smoke", "frontend-build"}:
            outputs = (
                PYTHON_BUILD_OUTPUTS if identifier == "artifact-smoke" else FRONTEND_BUILD_OUTPUTS
            )
            with exact_copy(identifier, evidence, outputs=outputs) as (copy, inputs):
                if identifier == "artifact-smoke":
                    private = copy / "build/s21-smoke"
                    private.mkdir(parents=True, mode=0o700)
                    env = build_environment(private / "pip-cache")
                    argv = [
                        str(PROJECT / ".venv/bin/python")
                        if item == "{prepared_project_python}"
                        else item
                        for item in argv
                    ]
                    command(
                        argv,
                        cwd=copy,
                        evidence=evidence,
                        label=identifier,
                        env=env,
                        guard=(copy, inputs, outputs),
                    )
                else:
                    npm_setup(copy, evidence)
                    command(
                        argv,
                        cwd=copy / "frontend",
                        evidence=evidence,
                        label=identifier,
                        env=environment(source=False),
                        guard=(copy, inputs, outputs),
                    )
                assert facts(copy, inputs) == inputs
            continue
        _, stdout, _ = command(argv, cwd=cwd, evidence=evidence, label=identifier, env=env)
        if identifier.endswith("-oracles"):
            assert report.stat().st_mode & 0o777 == 0o600 and not report.is_symlink()
            actual_framework = framework_results(lane, report, framework)
        elif identifier == "backend-regression":
            assert report.stat().st_mode & 0o777 == 0o600 and not report.is_symlink()
            regression_results(report)
        elif identifier in {
            "backend-generator-controls",
            "frontend-generator-controls",
            "artifact-consumer",
        }:
            obtained = native_results(stdout, native)
            assert not obtained & actual_native
            actual_native |= obtained
        elif identifier == "frontend-types":
            actual_native.add(corpus()["vectors"][280]["id"])
    assert actual_framework == framework and actual_native == native
    return {(lane, identifier) for identifier in actual_framework | actual_native}


def documentation():
    documents = {
        name: (PROJECT / name).read_text()
        for name in ("README.md", "CHANGELOG.md", "docs/development/specialist-contracts.md")
    }
    guide = documents["docs/development/specialist-contracts.md"]
    for name in (
        "SpecialistContracts",
        "BindingContext",
        "TrustedBindingSlot",
        "BindingChoice",
        "SpecialistContractError",
        "validateSpecialistContract",
        "validateSpecialistInput",
        "validateSpecialistResult",
        "tools/specialist-contracts/generate.py",
        "tools/openapi/generate.mjs",
        "--check",
    ):
        assert name in guide
    paragraphs = [" ".join(part.split()).lower() for part in guide.split("\n\n")]
    boundary = [
        part
        for part in paragraphs
        if "foundation" in part and "provider" in part and "runtime" in part
    ]
    assert boundary and any(
        re.search(r"\b(?:does not|do not|not yet|not qualified|not proven|no live)\b", part)
        for part in boundary
    )
    assert "[Unreleased]" in documents["CHANGELOG.md"]
    assert "specialist-contracts" in documents["README.md"]
    # This is the declared mechanical documentation assertion. Ordinary SDLC
    # alignment/evaluation still reviews semantic claims and evidence limits.
    return ("docs", corpus()["vectors"][282]["id"])


def main():
    assert sys.argv[1:] in (["backend"], ["frontend"], ["combined"], ["complete"])
    suite = sys.argv[1]
    evidence = evidence_root(f"check-{suite}")
    frozen = inventory()
    actual = set()
    try:
        for lane in (suite,) if suite in {"backend", "frontend"} else ("backend", "frontend"):
            actual |= run_lane(lane, evidence)
        if suite in {"combined", "complete"}:
            command(
                [sys.executable, "-B", "tests/slice021/setup.py", "verify", "all"],
                cwd=PROJECT,
                evidence=evidence,
                label="verify-combined-environment",
                env=environment(source=False),
            )
            contract = frozen_contract(
                "native-commands.json", "native-check-commands-candidate-0005.json"
            )
            static = next(row for row in contract["commands"] if row["id"] == "source-contracts")
            command(
                static["argv"],
                cwd=PROJECT,
                evidence=evidence,
                label="source-contracts",
                env=environment(source=False),
            )
            assert len(actual) == 452
        if suite == "complete":
            actual.add(documentation())
            assert len(actual) == 453 and len({identifier for _, identifier in actual}) == 286
        assert_inventory(frozen)
        private_write(
            evidence / "completed-results.json",
            stable(
                {
                    "suite": suite,
                    "actual_results": sorted(actual),
                    "boundary": "Foundation/static/source/artifact evidence only; no provider or live runtime qualification",
                }
            ),
        )
        print(
            json.dumps(
                {
                    "suite": suite,
                    "outcome": "passed",
                    "actual_result_count": len(actual),
                    "evidence": str(evidence),
                },
                sort_keys=True,
            )
        )
    finally:
        assert_inventory(frozen)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode if error.returncode > 0 else 1) from None
