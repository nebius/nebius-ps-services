#!/usr/bin/env python3
"""Check Implement source instructions; optionally compare an installed copy.

This profile does not load a workflow runtime or issue native-trial authority.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import unittest


TEST_SCRIPTS = (
    "implement/scripts/test_implement_contract.py",
    "implement/scripts/test_checkpoint.py",
    "implement/scripts/test_delivery_drafts.py",
    "implement/scripts/test_ready_queue.py",
    "implement/scripts/test_orchestration_cycle.py",
    "implement/scripts/test_objective_acceptance.py",
)


def _sibling(name):
    """Load exactly this physical verifier's sibling, never a host fallback."""
    path = Path(__file__).resolve().with_name(name + ".py")
    metadata = path.lstat()
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_uid != os.getuid()
        or metadata.st_mode & 0o022
    ):
        raise ImportError("unsafe verifier sibling")
    previous = sys.modules.get(name)
    if previous is not None:
        if Path(getattr(previous, "__file__", "")).resolve() != path:
            raise ImportError("conflicting verifier sibling")
        return previous
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def contract(source: Path) -> tuple[str, str]:
    """Check the explicit public instruction surface, without an engine."""
    try:
        skill = (source / "SKILL.md").read_text(encoding="utf-8")
        metadata = (source / "agents/openai.yaml").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return "FAIL", "the public interface documents are unavailable"
    required_commands = (
        "$implement",
        "$implement <implementation request>",
        "$implement continue [project-folder]",
        "$implement --continue [project-folder]",
        "$implement --continue --takeover [project-folder]",
        "$implement --test-in-container [implementation request]",
        "$implement continue --test-in-container [project-folder]",
        "$implement --continue --test-in-container [project-folder]",
        "$implement --continue --takeover --test-in-container [project-folder]",
        "$implement --deliver [project-folder]",
        "$implement --deliver --takeover [project-folder]",
        "$implement --relocate-delivery <new-checkout>",
        "$implement --restore-delivery-branch <preservation-checkout>",
        "$implement --checkpoint [project-folder]",
        "$implement progress-report [project-folder]",
        "$implement status [project-folder]",
        "$implement pause [project-folder]",
        "$implement cancel [project-folder]",
        "$implement -h",
        "$implement --help",
    )
    frontmatter = re.match(r"\A---\n(?P<body>.*?)\n---\n", skill, re.DOTALL)
    if source.name != "implement" or frontmatter is None:
        return "FAIL", "the source folder or frontmatter is invalid"
    name = re.search(r"(?m)^name:\s*([^\s]+)\s*$", frontmatter.group("body"))
    if name is None or name.group(1) != "implement":
        return "FAIL", "the source folder and frontmatter name do not match"
    if not re.search(
        r"(?m)^disable-model-invocation:\s*true\s*$", frontmatter.group("body")
    ):
        return "FAIL", "Claude invocation is not explicit-only"
    if tuple(re.findall(r"(?m)^\$implement[^\n]*$", skill)) != required_commands:
        return "FAIL", "the public interface is not exactly the session actions"
    policy = re.search(
        r"(?m)^policy:\s*(?:#.*)?\n(?P<body>(?:(?:[ \t]+[^\n]*|[ \t]*)\n?)*)", metadata
    )
    flags = (
        []
        if policy is None
        else re.findall(
            r"(?m)^[ \t]+allow_implicit_invocation:\s*(true|false)\s*(?:#.*)?$",
            policy.group("body"),
        )
    )
    if flags != ["false"]:
        return "FAIL", "Codex invocation is not explicit-only"
    if any(
        f"$implement {name}" in skill
        for name in (
            "workspace",
            "run",
            "integrate",
            "remove",
            "queue-next",
            "parallel",
            "merge",
            "cleanup",
            "upgrade",
            "--resume",
        )
    ):
        return "FAIL", "an unsupported public compatibility command is present"
    return (
        "PASS",
        "explicit-only metadata and exact current-session actions are present",
    )


def _run_contract_tests(path):
    """Private child entry: exact test file, no discovery of sibling runtimes."""
    spec = importlib.util.spec_from_file_location("implement_contract_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    count = suite.countTestCases()
    if not count:
        raise ValueError("the contract suite is empty")
    result = unittest.TextTestRunner(stream=sys.stderr).run(suite)
    print(
        json.dumps(
            {
                "tests": result.testsRun,
                "failures": len(result.failures),
                "errors": len(result.errors),
                "skipped": len(result.skipped),
            }
        )
    )
    return (
        0
        if result.wasSuccessful() and result.testsRun == count and not result.skipped
        else 1
    )


def run_profile(source: Path):
    rows = []
    for name in TEST_SCRIPTS:
        path = source.parent / name
        if not path.is_file():
            rows.append(
                {
                    "name": name,
                    "status": "FAIL",
                    "detail": "required test script is missing",
                }
            )
            continue
        # Isolated Python ignores PYTHONPATH/user site. The exact reviewed child
        # entry imports only its declared contract file and stdlib helpers.
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                "--contract-test-file",
                str(Path(__file__).resolve().parents[2] / name),
            ],
            cwd=source.parent,
            capture_output=True,
            text=True,
        )
        try:
            outcome = json.loads(result.stdout)
            passed = (
                result.returncode == 0
                and outcome["tests"] > 0
                and not any(outcome[key] for key in ("failures", "errors", "skipped"))
            )
            detail = f"{outcome['tests']} tests; {outcome['failures']} failures; {outcome['errors']} errors; {outcome['skipped']} skips"
        except (ValueError, KeyError, TypeError):
            passed, detail = (
                False,
                "contract child did not return a complete test result",
            )
        rows.append(
            {"name": name, "status": "PASS" if passed else "FAIL", "detail": detail}
        )
    return rows


def verify(source: Path, installed: Path | None = None):
    checks = []
    try:
        catalog = _sibling("implement_catalog")
        frozen = catalog.snapshot()
        source_record = catalog.snapshot(source.parent)
        if source_record["files"] != frozen["files"]:
            raise ValueError("source differs from the physical verifier closure")
        status, detail = contract(source)
        checks.append({"name": "public contract", "status": status, "detail": detail})
        installed_record = None
        if installed is not None:
            if installed.name != "implement":
                raise ValueError("installed root must name the Implement skill")
            coverage_record = catalog.snapshot(source.parent, installed_parity=True)
            installed_record = catalog.snapshot(installed.parent, installed_parity=True)
            equal = installed_record["files"] == coverage_record["files"] == catalog.snapshot(installed_parity=True)["files"]
            checks.append(
                {
                    "name": "installed parity",
                    "status": "PASS" if equal else "FAIL",
                    "detail": "declared source closure matches"
                    if equal
                    else "declared source closure differs",
                }
            )
        else:
            checks.append(
                {
                    "name": "installed parity",
                    "status": "NOT_RUN",
                    "detail": "no installed copy was selected",
                }
            )
        if not any(row["status"] == "FAIL" for row in checks):
            checks.extend(run_profile(source))
        else:
            checks.extend(
                {
                    "name": name,
                    "status": "NOT_RUN",
                    "detail": "prerequisite failure stopped tests",
                }
                for name in TEST_SCRIPTS
            )
        catalog.validate_source_record(frozen)
        if catalog.snapshot(source.parent) != source_record:
            raise ValueError("source changed during checks")
        if (
            installed_record is not None
            and (catalog.snapshot(installed.parent, installed_parity=True) != installed_record
                 or catalog.snapshot(source.parent, installed_parity=True) != coverage_record)
        ):
            raise ValueError("installed closure changed during checks")
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        checks.append(
            {
                "name": "source closure",
                "status": "FAIL",
                "detail": f"declared verifier inputs are missing, unsafe or changed ({type(error).__name__})",
            }
        )
    deterministic = "FAIL" if any(row["status"] == "FAIL" for row in checks) else "PASS"
    return {
        "schema": "implement-test/source-verification-v1",
        "mode": "source-only",
        "deterministic": deterministic,
        "overall": "FAIL" if deterministic == "FAIL" else "PARTIAL",
        "live": "NOT_RUN",
        "lifecycle": "UNCHANGED",
        "stages": checks,
        "next_action": "Resolve the first source-check failure."
        if deterministic == "FAIL"
        else "Source checks complete; installed parity and native behavior are separate evidence.",
    }


def write_report(path, summary):
    """Create a fresh private report, never replace an unowned existing file."""
    path = Path(path).expanduser().absolute()
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise ValueError("report path contains a symlink")
        if part.exists() and part.is_dir():
            mode = part.stat()
            sticky = mode.st_uid == 0 and mode.st_mode & stat.S_ISVTX
            if (
                mode.st_uid not in {0, os.getuid()}
                or mode.st_mode & 0o022
                and not sticky
            ):
                raise ValueError("report ancestry is unsafe")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(summary, handle, sort_keys=True, indent=2)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-root",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "implement",
    )
    parser.add_argument(
        "--installed-root",
        type=Path,
        help="explicit installed Implement folder; no ambient fallback",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="create a new private JSON report; existing files are refused",
    )
    parser.add_argument("--contract-test-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.contract_test_file is not None:
        expected = {Path(__file__).resolve().parents[2] / name for name in TEST_SCRIPTS}
        if args.contract_test_file.absolute() not in expected:
            parser.error("contract test must belong to this physical catalog")
        return _run_contract_tests(args.contract_test_file.absolute())
    summary = verify(
        args.source_root.expanduser().absolute(),
        args.installed_root.expanduser().absolute() if args.installed_root else None,
    )
    if args.report is not None:
        try:
            write_report(args.report, summary)
        except (OSError, ValueError) as error:
            parser.error(f"report was not created ({type(error).__name__})")
    print(json.dumps(summary, sort_keys=True))
    return 1 if summary["deterministic"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
