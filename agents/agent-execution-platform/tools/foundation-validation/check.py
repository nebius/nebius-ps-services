#!/usr/bin/env python3
"""Parent-owned foundation acceptance driver; missing or skipped proof fails.

`all` copies the exact tracked and untracked candidate files into a clean,
private source snapshot, excluding ignored build/environment outputs. It then
installs only frozen locks and runs the independent oracle there. Runtime
fixtures own their unique resources and verify cleanup before tests can pass.
No command output containing request, credential or database values is emitted.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


def pytest_report(arguments):
    import pytest

    class Report:
        def __init__(self):
            self.items = []
            self.errors = []
            self.runtime_identities = []

        def pytest_runtest_logreport(self, report):
            if report.when == "call":
                for key, value in report.user_properties:
                    if key == "foundation_database":
                        self.runtime_identities.append(value)
            if report.when == "call" or report.outcome != "passed":
                self.items.append(
                    {"test": report.nodeid, "phase": report.when, "outcome": report.outcome}
                )

        def pytest_collectreport(self, report):
            if report.outcome != "passed":
                self.errors.append({"test": report.nodeid, "outcome": report.outcome})

        def pytest_deselected(self, items):
            # Only the repository's declared optional lanes may be omitted.
            # A caller's -k/-m selection must not turn partial proof green.
            for item in items:
                if not any(item.get_closest_marker(mark) for mark in ("slow", "e2e", "external")):
                    self.errors.append({"test": item.nodeid, "outcome": "deselected"})

    report = Report()
    # Keep terminal option registration while discarding its raw output;
    # print only names/outcomes, never exception reprs or request credentials.
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        status = pytest.main(arguments, plugins=[report])
    passed = sum(x["phase"] == "call" and x["outcome"] == "passed" for x in report.items)
    bad = report.errors + [x for x in report.items if x["outcome"] != "passed"]
    valid = status == 0 and passed > 0 and not bad
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "passed": passed,
                "problems": bad,
                "runtime_identities": report.runtime_identities,
            }
        )
    )
    return 0 if valid else 1


def inventory():
    packages = []
    for distribution in importlib.metadata.distributions():
        metadata = distribution.metadata
        packages.append(
            {
                "name": metadata["Name"],
                "version": distribution.version,
                "license": (
                    metadata.get("License-Expression") or metadata.get("License") or "not-declared"
                )[:180],
            }
        )
    print(
        json.dumps(
            {
                "python": sys.version.split()[0],
                "packages": sorted(packages, key=lambda x: x["name"].lower()),
            }
        )
    )


def read_web_report(path):
    """Read only this invocation's bounded, stable regular report file."""
    limit = 8 * 1024 * 1024
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as report:
        before = os.fstat(report.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise ValueError("Invalid report file")
        contents = report.read(limit + 1)
        after = os.fstat(report.fileno())
    current = path.lstat()
    fields = ("st_dev", "st_ino", "st_mode", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")
    if len(contents) > limit or any(
        getattr(before, key) != getattr(after, key) or getattr(after, key) != getattr(current, key)
        for key in fields
    ):
        raise ValueError("Report changed during reading")

    def unique_keys(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate report key")
            value[key] = item
        return value

    decoded = json.loads(contents, object_pairs_hook=unique_keys)
    counts = (
        "numTotalTests",
        "numPassedTests",
        "numFailedTests",
        "numPendingTests",
        "numTodoTests",
    )
    if not isinstance(decoded, dict) or type(decoded.get("success")) is not bool:
        raise ValueError("Invalid report summary")
    if any(type(decoded.get(key)) is not int or decoded[key] < 0 for key in counts):
        raise ValueError("Invalid report counts")
    # Project only typed summary fields; assertion messages can contain private data.
    return {key: decoded[key] for key in (*counts, "success")}


def run(root, name, command, *, json_output=False, json_report=None):
    if json_report is not None and os.path.lexists(json_report):
        print(json.dumps({"stage": name, "exit_code": 1, "result": {"status": "stale-report"}}))
        raise SystemExit(1)
    environment = os.environ.copy()
    for key in ("VIRTUAL_ENV", "PYTEST_ADDOPTS", "UV_PROJECT", "UV_WORKING_DIRECTORY"):
        environment.pop(key, None)
    # uv sync prunes its target environment. Never inherit a caller's absolute
    # target or share an environment across separately locked components.
    environment["UV_PROJECT_ENVIRONMENT"] = str(root.resolve() / ".venv")
    result = subprocess.run(command, cwd=root, env=environment, capture_output=True, check=False)
    record = {"stage": name, "exit_code": result.returncode}
    if json_output:
        try:
            decoded = (
                read_web_report(json_report)
                if json_report is not None
                else json.loads(result.stdout)
            )
            if name == "web-independent-oracle":
                record["result"] = {
                    key: decoded.get(key)
                    for key in (
                        "numTotalTests",
                        "numPassedTests",
                        "numFailedTests",
                        "numPendingTests",
                        "numTodoTests",
                        "success",
                    )
                }
                if (
                    not decoded.get("success")
                    or decoded.get("numTotalTests", 0) < 1
                    or decoded.get("numPassedTests") != decoded.get("numTotalTests")
                    or decoded.get("numFailedTests", 0)
                    or decoded.get("numPendingTests", 0)
                    or decoded.get("numTodoTests", 0)
                ):
                    record["exit_code"] = result.returncode or 1
            else:
                record["result"] = decoded
        except (OSError, ValueError, RecursionError):
            record["result"] = {"status": "unreadable-safe-report"}
            print(json.dumps(record))
            raise SystemExit(1) from None
    print(json.dumps(record), flush=True)
    if record["exit_code"]:
        raise SystemExit(record["exit_code"])


def validate(root, mode):
    driver = root / "tools/foundation-validation/check.py"
    python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    # Install and inventory every selected component before any product trial.
    for component, directory in (("backend", root), ("deployment", root / "deployment")):
        if mode not in ("all", component):
            continue
        run(
            directory,
            component + "-lock-install",
            ["uv", "sync", "--frozen", "--python", "3.12", "--group", "dev"],
        )
        run(
            directory,
            component + "-runtime-inventory",
            [*python, "python", "-B", str(driver), "_inventory"],
            json_output=True,
        )
    if mode in ("all", "web"):
        run(root / "frontend", "web-lock-install", ["npm", "ci"])
        run(
            root / "frontend",
            "web-generator-lock-install",
            ["npm", "ci", "--prefix", "tools/openapi"],
        )
        web_inventory(root / "frontend")
    if mode in ("all", "backend"):
        fixture_spec = importlib.util.spec_from_file_location(
            "foundation_fixture_inventory", root / "tests/fixtures/foundation.py"
        )
        assert fixture_spec is not None and fixture_spec.loader is not None
        fixture = importlib.util.module_from_spec(fixture_spec)
        fixture_spec.loader.exec_module(fixture)
        inspected = subprocess.run(
            [
                "docker",
                "image",
                "inspect",
                "--format",
                '{"image_id":{{json .Id}},"architecture":{{json .Architecture}},"os":{{json .Os}}}',
                fixture.POSTGRES_IMAGE,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        image = json.loads(inspected.stdout)
        if image["architecture"] != "arm64" or image["os"] != "linux":
            raise ValueError(
                "Local PostgreSQL fixture architecture differs from the frozen profile"
            )
        print(
            json.dumps(
                {"stage": "fixture-runtime-inventory", "image": fixture.POSTGRES_IMAGE, **image}
            ),
            flush=True,
        )
        run(
            root,
            "backend-lint",
            [*python, "ruff", "check", "src", "tests", "scripts", "tools/foundation-validation"],
        )
        run(
            root,
            "backend-format",
            [
                *python,
                "ruff",
                "format",
                "--check",
                "src",
                "tests",
                "scripts",
                "tools/foundation-validation",
            ],
        )
        run(root, "backend-types", [*python, "mypy", "src"])
        run(
            root,
            "backend-independent-oracle",
            [
                *python,
                "python",
                "-B",
                str(driver),
                "_pytest",
                "tests",
                "--allow-unix-socket",
            ],
            json_output=True,
        )
        run(root, "backend-build", [*python, "python", "-m", "build", "--wheel", "--no-isolation"])
    if mode in ("all", "web"):
        web = root / "frontend"
        for operation in ("lint", "format", "typecheck"):
            run(web, "web-" + operation, ["npm", "run", operation])
        # The explicit assertion file cannot be omitted through a changed script.
        # Vitest's JSON reporter writes a file by default, not JSON on stdout.
        # A fresh private directory prevents a prior report from supplying proof.
        with tempfile.TemporaryDirectory(prefix="aep-vitest-report-") as report_dir:
            report = Path(report_dir) / "result.json"
            run(
                web,
                "web-independent-oracle",
                [
                    "npm",
                    "exec",
                    "--",
                    "vitest",
                    "run",
                    "src/test/foundation.test.ts",
                    "--reporter=json",
                    "--outputFile",
                    str(report),
                ],
                json_output=True,
                json_report=report,
            )
        run(web, "web-build", ["npm", "run", "build"])
    if mode in ("all", "deployment"):
        deployment = root / "deployment"
        run(deployment, "deployment-lint", [*python, "ruff", "check", "src", "tests", "scripts"])
        run(
            deployment,
            "deployment-format",
            [*python, "ruff", "format", "--check", "src", "tests", "scripts"],
        )
        run(deployment, "deployment-types", [*python, "mypy", "src"])
        run(
            deployment,
            "deployment-independent-oracle",
            [*python, "python", "-B", str(driver), "_pytest", "tests"],
            json_output=True,
        )
        run(
            deployment,
            "deployment-build",
            [*python, "python", "-m", "build", "--wheel", "--no-isolation"],
        )


def web_inventory(web):
    manifest = json.loads((web / "package.json").read_text())
    node = subprocess.run(
        ["node", "--version"], cwd=web, capture_output=True, text=True, check=True
    ).stdout.strip()
    npm = subprocess.run(
        ["npm", "--version"], cwd=web, capture_output=True, text=True, check=True
    ).stdout.strip()
    if manifest["packageManager"] != "npm@" + npm:
        raise ValueError("Active npm differs from the pinned package manager")
    # The selected foundation supports precisely the declared major interval.
    major = int(node.removeprefix("v").split(".")[0])
    if manifest["engines"]["node"] != f">={major}.0.0 <{major + 1}.0.0":
        raise ValueError("Active Node is outside the declared support interval")
    packages = []
    for relative, locked in json.loads((web / "package-lock.json").read_text())["packages"].items():
        if not relative:
            continue
        installed = web / relative / "package.json"
        if not installed.is_file():
            if locked.get("optional"):
                continue  # Explicit platform-inapplicable dependencies are not runtime packages.
            raise ValueError("A locked web runtime dependency is missing")
        value = json.loads(installed.read_text())
        if value["version"] != locked["version"]:
            raise ValueError("Installed web dependency differs from its lock")
        packages.append(
            {
                "name": value["name"],
                "version": value["version"],
                "license": str(value.get("license", "not-declared"))[:180],
            }
        )
    print(
        json.dumps(
            {
                "stage": "web-runtime-inventory",
                "node": node,
                "npm": npm,
                "engines": manifest["engines"],
                "packages": packages,
            }
        ),
        flush=True,
    )


def candidate_files(root, scope):
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(scope)],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return [Path(os.fsdecode(item)) for item in sorted(set(listed.split(b"\0")) - {b""})]


def candidate_file(root, relative):
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Candidate path escaped the repository")
    # Directory-relative, no-follow opens reject both leaf and ancestor symlinks.
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf = os.open(
            relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
        )
        with os.fdopen(leaf, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Candidate snapshot requires regular files")
            content = stream.read()
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ):
                raise ValueError("Candidate changed while being copied")
        return content, stat.S_IMODE(before.st_mode)
    finally:
        os.close(descriptor)


def clean_snapshot():
    common = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    root = Path(common).resolve()
    scope = PROJECT.relative_to(root)
    listed = candidate_files(root, scope)
    manifest = []
    with tempfile.TemporaryDirectory(prefix="aep-foundation-acceptance-") as temporary:
        target = Path(temporary)
        target.chmod(0o700)
        for relative in listed:
            content, mode = candidate_file(root, relative)
            destination = target / relative.relative_to(scope)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            destination.chmod(mode)
            manifest.append(
                {
                    "path": relative.as_posix(),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "mode": mode,
                }
            )
        if candidate_files(root, scope) != listed:
            raise ValueError("Candidate file set changed during snapshot")
        for entry, relative in zip(manifest, listed, strict=True):
            content, mode = candidate_file(root, relative)
            if hashlib.sha256(content).hexdigest() != entry["sha256"] or mode != entry["mode"]:
                raise ValueError("Candidate content changed during snapshot")
        locks = {
            name: hashlib.sha256((target / name).read_bytes()).hexdigest()
            for name in (
                "uv.lock",
                "deployment/uv.lock",
                "frontend/package-lock.json",
                "docs/contracts/openapi.json",
                "docs/contracts/schemas/domain.schema.json",
                "docs/contracts/compatibility.json",
                "docs/contracts/design-readiness.json",
            )
        }
        print(
            json.dumps(
                {
                    "stage": "candidate-frozen-before-trial",
                    "source_manifest_sha256": hashlib.sha256(
                        json.dumps(manifest, sort_keys=True).encode()
                    ).hexdigest(),
                    "files": len(manifest),
                    "identities": locks,
                    "qualification": "local W-01-C1 only; full release, identity activation, CNPG/HA, agent runtime and production gates not-run",
                }
            ),
            flush=True,
        )
        validate(target, "all")
    if target.exists():
        raise RuntimeError("Owned acceptance snapshot cleanup was not verified")
    print(json.dumps({"stage": "candidate-snapshot-cleanup", "status": "passed"}))


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: check.py backend|web|deployment|all")
    mode = sys.argv[1]
    if mode == "_pytest":
        return pytest_report(sys.argv[2:])
    if mode == "_inventory":
        inventory()
        return 0
    if mode not in ("backend", "web", "deployment", "all") or len(sys.argv) != 2:
        raise SystemExit("usage: check.py backend|web|deployment|all")
    if mode == "all":
        clean_snapshot()
    else:
        validate(PROJECT, mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
