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
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

PROJECT = Path(__file__).resolve().parents[2]


def pytest_report(arguments, *, collect_only=False, expected_cases=None, postcheck=None):
    import pytest

    class Report:
        def __init__(self):
            self.items = []
            self.errors = []
            self.runtime_identities = []
            self.cases = []
            self.api_origins = []

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_teardown(self, item):
            protocol = item.funcargs.get("protocol")
            if protocol is not None and INSTALLED_BINDING in os.environ:
                try:
                    path = protocol.directory / "installed-origins.json"
                    observation = json.loads(path.read_bytes())
                    self.api_origins.append({"test": item.nodeid, "observation": observation})
                except (OSError, ValueError, AttributeError):
                    # Observation failure must not interrupt the fixture cleanup hooks.
                    self.errors.append({"test": item.nodeid, "outcome": "missing-child-origins"})

        def pytest_collection_finish(self, session):
            self.cases = [item.nodeid for item in session.items]

        def pytest_deselected(self, items):
            for item in items:
                if not any(item.get_closest_marker(mark) for mark in ("slow", "e2e", "external")):
                    self.errors.append({"test": item.nodeid, "outcome": "deselected"})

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

    report = Report()
    # Keep terminal option registration while discarding its raw output;
    # print only names/outcomes, never exception reprs or request credentials.
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        try:
            status = pytest.main(arguments, plugins=[report])
        finally:
            if postcheck is not None:
                try:
                    postcheck()
                except Exception:
                    report.errors.append({"test": "installed-postflight", "outcome": "failed"})
    passed = sum(x["phase"] == "call" and x["outcome"] == "passed" for x in report.items)
    bad = report.errors + [x for x in report.items if x["outcome"] != "passed"]
    valid = status == 0 and bool(report.cases) and not bad and (collect_only or passed > 0)
    if expected_cases is not None:
        from collections import Counter

        valid = valid and Counter(report.cases) == Counter(expected_cases)
        valid = valid and Counter(
            x["test"] for x in report.items if x["phase"] == "call"
        ) == Counter(expected_cases)
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "passed": passed,
                "problems": bad,
                "runtime_identities": report.runtime_identities,
                "cases": report.cases,
                "api_origins": report.api_origins,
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


INSTALLED_BINDING = "AEP_FOUNDATION_INSTALLED_BINDING"
PRODUCTS = {"ai_support": "agent-execution-platform", "aep_deployment": "aep-deployment"}
ORACLES = (
    "tests/integration/test_foundation_oracle.py",
    "tests/integration/test_domain_storage_oracle.py",
)


def wheel_payload(path, package):
    """Bind the complete package payload to its retained ordinary wheel."""
    from email.parser import BytesParser
    from zipfile import BadZipFile, ZipFile

    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 64 * 1024 * 1024:
        raise ValueError("installed_wheel")
    raw = path.read_bytes()
    try:
        archive = ZipFile(path)
    except BadZipFile:
        raise ValueError("installed_wheel") from None
    with archive:
        if sum(entry.file_size for entry in archive.infolist()) > 128 * 1024 * 1024:
            raise ValueError("installed_wheel_size")
        names = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
        if len(names) != len(set(names)) or len(names) > 10000:
            raise ValueError("installed_wheel_members")
        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]
        if len(metadata) != 1:
            raise ValueError("installed_wheel_metadata")
        metadata_root = metadata[0].split("/")[0]
        payload = {}
        for name in names:
            relative = PurePosixPath(name)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or "\\" in name
                or relative.parts[0] not in {package, metadata_root}
                or stat.S_ISLNK(archive.getinfo(name).external_attr >> 16)
            ):
                raise ValueError("installed_wheel_members")
            content = archive.read(name)
            if relative.parts[0] == package:
                payload[name] = {
                    "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
        if package + "/__init__.py" not in payload:
            raise ValueError("installed_wheel_package")
        metadata_bytes = archive.read(metadata[0])
        parsed = BytesParser().parsebytes(metadata_bytes)
        if parsed["Name"] != PRODUCTS[package] or not parsed["Version"]:
            raise ValueError("installed_wheel_metadata")
    return {
        "package": package,
        "distribution": PRODUCTS[package],
        "version": parsed["Version"],
        "wheel": str(path.resolve()),
        "wheel_sha256": hashlib.sha256(raw).hexdigest(),
        "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
        "payload": payload,
    }


def installed_requirements(products):
    """Evaluate actual installed requirements, including requested dependency extras."""
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    pending = [(row["distribution"], frozenset()) for row in products]
    visited = set()
    versions = {}
    environment = default_environment()
    while pending:
        name, extras = pending.pop()
        identity = (canonicalize_name(name), extras)
        if identity in visited:
            continue
        visited.add(identity)
        distribution = importlib.metadata.distribution(name)
        versions[canonicalize_name(name)] = distribution.version
        for text in distribution.requires or ():
            requirement = Requirement(text)
            if requirement.marker and not any(
                requirement.marker.evaluate({**environment, "extra": extra})
                for extra in {"", *extras}
            ):
                continue
            if requirement.url:
                raise ValueError("installed_dependency_url")
            actual = importlib.metadata.version(requirement.name)
            if actual not in requirement.specifier:
                raise ValueError("installed_dependency_version")
            pending.append((requirement.name, frozenset(requirement.extras)))
    return dict(sorted(versions.items()))


def verify_installed_products(binding_path):
    """No import from a source checkout can satisfy this installed-only boundary."""
    import sysconfig

    binding_path = Path(binding_path)
    if (
        binding_path.is_symlink()
        or not binding_path.is_file()
        or binding_path.stat().st_size > 2**20
    ):
        raise ValueError("installed_binding")
    binding = json.loads(binding_path.read_bytes())
    prefix = Path(binding["prefix"])
    if prefix != prefix.resolve() or prefix != Path(sys.prefix).resolve():
        raise ValueError("installed_prefix")
    site = Path(sysconfig.get_path("purelib")).resolve()
    if not site.is_relative_to(prefix):
        raise ValueError("installed_site")
    products = binding["products"]
    if len(products) != 2 or {row["package"] for row in products} != PRODUCTS.keys():
        raise ValueError("installed_products")
    origins = {}
    for row in products:
        package = row["package"]
        if wheel_payload(Path(row["wheel"]), package) != row:
            raise ValueError("installed_wheel_changed")
        distribution = importlib.metadata.distribution(row["distribution"])
        if Path(distribution.locate_file("")).resolve() != site:
            raise ValueError("installed_metadata_origin")
        metadata = distribution.read_text("METADATA")
        direct = distribution.read_text("direct_url.json")
        if (
            distribution.version != row["version"]
            or metadata is None
            or hashlib.sha256(metadata.encode()).hexdigest() != row["metadata_sha256"]
            or (direct and json.loads(direct).get("dir_info", {}).get("editable"))
        ):
            raise ValueError("installed_distribution")
        root = site / package
        if root.is_symlink() or not root.is_dir():
            raise ValueError("installed_package")
        actual = {}
        for path in root.rglob("*"):
            if path.is_symlink():
                raise ValueError("installed_payload_link")
            if path.is_file():
                raw = path.read_bytes()
                actual[path.relative_to(site).as_posix()] = {
                    "size": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            elif not path.is_dir():
                raise ValueError("installed_payload_type")
        if actual != row["payload"]:
            changed = next(
                name
                for name in sorted(actual.keys() | row["payload"].keys())
                if actual.get(name) != row["payload"].get(name)
            )
            raise ValueError(
                "installed_payload",
                {
                    "package": package,
                    "path": changed,
                    "expected": row["payload"].get(changed),
                    "observed": actual.get(changed),
                },
            )
        spec = importlib.util.find_spec(package)
        expected = root / "__init__.py"
        if (
            spec is None
            or spec.origin != str(expected)
            or list(spec.submodule_search_locations or ()) != [str(root)]
        ):
            raise ValueError("installed_origin")
        for name, module in tuple(sys.modules.items()):
            if name == package or name.startswith(package + "."):
                origin = getattr(module, "__file__", None)
                if origin is None or Path(origin).resolve() != site / Path(origin).relative_to(
                    site
                ):
                    raise ValueError("installed_loaded_origin")
                if Path(origin).relative_to(site).as_posix() not in row["payload"]:
                    raise ValueError("installed_loaded_origin")
        origins[package] = str(expected)
    return {"origins": origins, "production_dependencies": installed_requirements(products)}


def oracle_subprocess(command, root, env):
    """Forward cancellation once and join the fixture owner before returning."""
    state = {"launching": True, "cleaning": False, "cancelled": False}
    previous = {}
    process = None

    def cancel(*_):
        state["cancelled"] = True
        if not state["launching"] and not state["cleaning"]:
            raise KeyboardInterrupt

    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, cancel)
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        state["launching"] = False
        if state["cancelled"]:
            raise KeyboardInterrupt
        stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except BaseException:
        state["cleaning"] = True
        if process is not None:
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(signal.SIGINT)
            process.communicate()
        raise
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def installed_command(root, name, command, env, evidence, *, safe_json=False):
    result = (
        oracle_subprocess(command, root, env)
        if name == "installed-oracles"
        else subprocess.run(command, cwd=root, env=env, capture_output=True, check=False)
    )
    record = {"stage": name, "exit_code": result.returncode}
    if safe_json:
        try:
            record["result"] = json.loads(result.stdout)
        except (ValueError, UnicodeError):
            record["result"] = {"status": "unreadable-safe-report"}
            record["exit_code"] = result.returncode or 1
    else:
        # Setup uses a closed, credential-free environment; service-stage exceptions
        # are suppressed by pytest_report, never copied from raw diagnostic output.
        (evidence / (name + ".log")).write_bytes(result.stdout + result.stderr)
    (evidence / (name + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record), flush=True)
    if record["exit_code"]:
        raise SystemExit(record["exit_code"])
    return record.get("result")


def installed_test_tree(source, target):
    """Only independent tests/data enter the consumer tree, never either src."""
    files = [
        *ORACLES,
        "tests/conftest.py",
        "tests/fixtures/foundation.py",
        "tests/fixtures/domain_storage.py",
        "tests/fixtures/domain_image/prepare.py",
        "tests/fixtures/domain_image/dependencies.json",
        "tests/fixtures/domain_image/Dockerfile",
        "tools/foundation-validation/check.py",
        "pyproject.toml",
        "docs/contracts/behavior/web-ui.md",
    ]
    files += [p.relative_to(source).as_posix() for p in (source / "docs/contracts").rglob("*.json")]
    for name in files:
        content, mode = candidate_file(source, Path(name))
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        destination.chmod(mode)
    return sorted(files)


def installed_foundation(source):
    """Build first, then run the original local oracles from installed products."""
    evidence = Path(tempfile.mkdtemp(prefix="aep-installed-foundation-evidence-")).resolve()
    evidence.chmod(0o700)
    print(
        json.dumps({"stage": "installed-foundation-evidence", "directory": str(evidence)}),
        flush=True,
    )
    runtime = Path(tempfile.mkdtemp(prefix="runtime-", dir=evidence)).resolve()
    native_started = False
    try:
        env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
        actual_home = env.get("HOME")
        setup_home = runtime / "setup-home"
        setup_home.mkdir(mode=0o700)
        env.update(
            {
                "HOME": str(setup_home),
                "UV_NO_CONFIG": "1",
                "UV_KEYRING_PROVIDER": "disabled",
                "UV_DEFAULT_INDEX": "https://pypi.org/simple",
                "PIP_INDEX_URL": "https://pypi.org/simple",
                "PIP_CONFIG_FILE": os.devnull,
                "UV_CACHE_DIR": str(runtime / "uv-cache"),
                "PIP_CACHE_DIR": str(runtime / "pip-cache"),
                "XDG_CACHE_HOME": str(runtime / "xdg-cache"),
                "TMPDIR": str(runtime),
                "UV_PYTHON_DOWNLOADS": "never",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        products = []
        for package, directory in (
            ("ai_support", source),
            ("aep_deployment", source / "deployment"),
        ):
            build_env = runtime / (package + "-build")
            stage_env = {**env, "UV_PROJECT_ENVIRONMENT": str(build_env)}
            installed_command(
                directory,
                package + "-build-tools",
                [
                    "uv",
                    "sync",
                    "--frozen",
                    "--python",
                    "3.12",
                    "--group",
                    "dev",
                    "--no-install-project",
                    "--no-editable",
                ],
                stage_env,
                evidence,
            )
            dist = evidence / package
            installed_command(
                directory,
                package + "-build",
                [
                    str(build_env / "bin/python"),
                    "-B",
                    "-m",
                    "build",
                    "--wheel",
                    "--no-isolation",
                    "--outdir",
                    str(dist),
                ],
                stage_env,
                evidence,
            )
            wheels = list(dist.glob("*.whl"))
            if len(wheels) != 1:
                raise ValueError("installed_wheel_count")
            products.append(wheel_payload(wheels[0], package))
        consumer = runtime / "consumer"
        env["UV_PROJECT_ENVIRONMENT"] = str(consumer)
        installed_command(
            source,
            "consumer-dependencies",
            [
                "uv",
                "sync",
                "--frozen",
                "--python",
                "3.12",
                "--group",
                "dev",
                "--no-install-project",
                "--no-editable",
            ],
            env,
            evidence,
        )
        python = consumer / "bin/python"
        installed_command(
            runtime,
            "consumer-wheels",
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                "--no-deps",
                "--no-index",
                *[row["wheel"] for row in products],
            ],
            env,
            evidence,
        )
        # Only fixture execution needs the existing Docker/prepared-image HOME.
        # Setup never inherits user configuration, netrc or credential stores.
        if actual_home is None:
            env.pop("HOME", None)
        else:
            env["HOME"] = actual_home
        target = runtime / "test-tree"
        copied = installed_test_tree(source, target)
        binding = evidence / "installed-binding.json"
        binding.write_text(
            json.dumps({"prefix": str(consumer), "products": products}, indent=2) + "\n"
        )
        env[INSTALLED_BINDING] = str(binding)
        driver = target / "tools/foundation-validation/check.py"
        observation = installed_command(
            target,
            "installed-preflight",
            [
                str(python),
                "-I",
                "-B",
                str(driver),
                "_installed_inventory",
            ],
            env,
            evidence,
            safe_json=True,
        )
        (evidence / "test-inputs.json").write_text(
            json.dumps(
                {
                    "files": copied,
                    "oracles": ORACLES,
                    "observation": observation,
                },
                indent=2,
            )
            + "\n"
        )
        collected = installed_command(
            target,
            "installed-collection",
            [
                str(python),
                "-I",
                "-B",
                str(driver),
                "_installed_collect",
            ],
            env,
            evidence,
            safe_json=True,
        )
        expected = evidence / "expected-cases.json"
        expected.write_text(json.dumps(collected["cases"]) + "\n")
        native_started = True
        try:
            installed_command(
                target,
                "installed-oracles",
                [
                    str(python),
                    "-I",
                    "-B",
                    str(driver),
                    "_installed_pytest",
                    str(expected),
                ],
                env,
                evidence,
                safe_json=True,
            )
        finally:
            installed_command(
                target,
                "installed-postflight",
                [
                    str(python),
                    "-I",
                    "-B",
                    str(driver),
                    "_installed_inventory",
                ],
                env,
                evidence,
                safe_json=True,
            )
    except BaseException:
        if native_started:
            print(
                json.dumps(
                    {
                        "stage": "installed-runtime-retained",
                        "directory": str(runtime),
                        "reason": "native-failure-requires-independent-owner-reconciliation",
                    }
                ),
                flush=True,
            )
        else:
            shutil.rmtree(runtime)
        raise
    shutil.rmtree(runtime)
    if runtime.exists():
        raise RuntimeError("Installed consumer cleanup failed")
    print(json.dumps({"stage": "installed-foundation-cleanup", "status": "passed"}), flush=True)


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


def clean_snapshot(action="all"):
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
                    "qualification": (
                        "installed foundation component handlers only; whole C2, Kubernetes/charts, activation and SDK execution not qualified"
                        if action == "installed-foundation"
                        else "local W-01-C1 only; full release, identity activation, CNPG/HA, agent runtime and production gates not-run"
                    ),
                }
            ),
            flush=True,
        )
        if action == "installed-foundation":
            installed_foundation(target)
        else:
            validate(target, "all")
    if target.exists():
        raise RuntimeError("Owned acceptance snapshot cleanup was not verified")
    print(json.dumps({"stage": "candidate-snapshot-cleanup", "status": "passed"}))


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: check.py backend|web|deployment|all|installed-foundation")
    mode = sys.argv[1]
    if mode in {"_installed_inventory", "_installed_collect", "_installed_pytest"}:
        try:
            observation = verify_installed_products(os.environ[INSTALLED_BINDING])
        except (ValueError, OSError, KeyError, importlib.metadata.PackageNotFoundError) as error:
            result = {"status": "failed", "reason": "installed-preflight"}
            if len(error.args) == 2 and error.args[0] == "installed_payload":
                result["payload_mismatch"] = error.args[1]
            print(json.dumps(result))
            return 1
        if mode == "_installed_inventory":
            from packaging.utils import canonicalize_name

            tooling = {
                canonicalize_name(item.metadata["Name"]): item.version
                for item in importlib.metadata.distributions()
                if canonicalize_name(item.metadata["Name"])
                not in observation["production_dependencies"]
            }
            print(
                json.dumps(
                    {
                        "installed": observation,
                        "python": sys.version.split()[0],
                        "test_build_tooling": dict(sorted(tooling.items())),
                    }
                )
            )
            return 0
        collect = mode == "_installed_collect"
        expected = None if collect else json.loads(Path(sys.argv[2]).read_text())
        arguments = [*ORACLES, "-p", "no:cacheprovider", "--assert=plain", "--allow-unix-socket"]
        if collect:
            arguments.append("--collect-only")
        return pytest_report(
            arguments,
            collect_only=collect,
            expected_cases=expected,
            postcheck=lambda: verify_installed_products(os.environ[INSTALLED_BINDING]),
        )
    if mode == "_pytest":
        return pytest_report(sys.argv[2:])
    if mode == "_inventory":
        inventory()
        return 0
    if (
        mode not in ("backend", "web", "deployment", "all", "installed-foundation")
        or len(sys.argv) != 2
    ):
        raise SystemExit("usage: check.py backend|web|deployment|all|installed-foundation")
    if mode in ("all", "installed-foundation"):
        clean_snapshot(mode)
    else:
        validate(PROJECT, mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
