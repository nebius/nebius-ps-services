"""Installed foundation guard controls; no processes or services are allocated."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

PROJECT = Path(__file__).resolve().parents[2]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def driver():
    return load(PROJECT / "tools/foundation-validation/check.py", "installed_foundation_tests")


@pytest.fixture
def fixture():
    return load(PROJECT / "tests/fixtures/foundation.py", "installed_foundation_fixture_tests")


def wheel(path, package, distribution, *, files=None, requires=()):
    content = {
        package + "/__init__.py": b'"""Synthetic package."""\n',
        package + "/data/example.json": b'{"schema":1}\n',
    }
    if files:
        content.update(files)
    metadata = (
        "Metadata-Version: 2.4\nName: "
        + distribution
        + "\nVersion: 1.0\n"
        + "".join("Requires-Dist: " + requirement + "\n" for requirement in requires)
        + "\n"
    ).encode()
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name, value in content.items():
            archive.writestr(name, value)
        archive.writestr(distribution.replace("-", "_") + "-1.0.dist-info/METADATA", metadata)
    return content, metadata


@pytest.fixture
def installed(driver, monkeypatch, tmp_path):
    import sysconfig

    prefix = tmp_path / "consumer"
    site = prefix / "lib/python/site-packages"
    site.mkdir(parents=True)
    products, distributions = [], {}
    for package, distribution in driver.PRODUCTS.items():
        archive = tmp_path / (package + ".whl")
        content, metadata = wheel(archive, package, distribution)
        for name, raw in content.items():
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        products.append(driver.wheel_payload(archive, package))
        distributions[distribution] = SimpleNamespace(
            version="1.0",
            requires=[],
            locate_file=lambda name: site / name,
            read_text=lambda name, metadata=metadata: (
                metadata.decode() if name == "METADATA" else None
            ),
        )
    binding = tmp_path / "installed.json"
    binding.write_text(json.dumps({"prefix": str(prefix), "products": products}))
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sysconfig, "get_path", lambda _: str(site))
    original = importlib.util.find_spec
    monkeypatch.setattr(
        driver.importlib.util,
        "find_spec",
        lambda name: (
            SimpleNamespace(
                origin=str(site / name / "__init__.py"),
                submodule_search_locations=[str(site / name)],
            )
            if name in driver.PRODUCTS
            else original(name)
        ),
    )
    monkeypatch.setattr(driver.importlib.metadata, "distribution", distributions.__getitem__)
    for name in tuple(sys.modules):
        if any(name == package or name.startswith(package + ".") for package in driver.PRODUCTS):
            monkeypatch.delitem(sys.modules, name)
    return SimpleNamespace(
        binding=binding, products=products, site=site, prefix=prefix, distributions=distributions
    )


def test_exact_two_wheel_payloads_and_origins(driver, installed):
    result = driver.verify_installed_products(installed.binding)
    assert result["origins"] == {
        name: str(installed.site / name / "__init__.py") for name in driver.PRODUCTS
    }
    assert result["production_dependencies"] == {
        "aep-deployment": "1.0",
        "agent-execution-platform": "1.0",
    }


@pytest.mark.parametrize(
    "change",
    [
        "missing-wheel",
        "changed-wheel",
        "missing-file",
        "changed-file",
        "extra-file",
        "symlink",
        "package-link",
    ],
)
def test_reject_inexact_wheel_or_installed_payload(driver, installed, change, tmp_path):
    path = installed.site / "ai_support/data/example.json"
    if change == "missing-wheel":
        Path(installed.products[0]["wheel"]).unlink()
    elif change == "changed-wheel":
        Path(installed.products[0]["wheel"]).write_bytes(b"changed")
    elif change == "missing-file":
        path.unlink()
    elif change == "changed-file":
        path.write_bytes(b"changed")
    elif change == "extra-file":
        path.with_name("extra.py").write_bytes(b"changed")
    elif change == "symlink":
        other = tmp_path / "outside"
        other.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(other)
    else:
        root = installed.site / "ai_support"
        outside = tmp_path / "outside"
        root.rename(outside)
        root.symlink_to(outside, target_is_directory=True)
    with pytest.raises((ValueError, OSError)):
        driver.verify_installed_products(installed.binding)


@pytest.mark.parametrize(
    "change",
    [
        "prefix",
        "missing-product",
        "duplicate-product",
        "inventory",
        "metadata",
        "editable",
        "spec",
        "loaded-source",
    ],
)
def test_binding_and_import_substitution_rejected(driver, installed, monkeypatch, tmp_path, change):
    value = json.loads(installed.binding.read_text())
    if change == "prefix":
        value["prefix"] = str(tmp_path)
    elif change == "missing-product":
        value["products"].pop()
    elif change == "duplicate-product":
        value["products"][1] = value["products"][0]
    elif change == "inventory":
        value["products"][0]["payload"]["ai_support/__init__.py"]["size"] += 1
    elif change in {"metadata", "editable"}:
        distribution = installed.distributions["agent-execution-platform"]
        old = distribution.read_text
        distribution.read_text = lambda name: (
            '{"dir_info":{"editable":true}}'
            if change == "editable" and name == "direct_url.json"
            else "changed"
            if change == "metadata" and name == "METADATA"
            else old(name)
        )
    elif change == "spec":
        monkeypatch.setattr(
            driver.importlib.util,
            "find_spec",
            lambda _: SimpleNamespace(
                origin=str(tmp_path / "src/ai_support/__init__.py"), submodule_search_locations=[]
            ),
        )
    else:
        foreign = ModuleType("ai_support.foreign")
        foreign.__file__ = str(tmp_path / "source.py")
        monkeypatch.setitem(sys.modules, "ai_support.foreign", foreign)
    installed.binding.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        driver.verify_installed_products(installed.binding)


@pytest.mark.parametrize(
    "path",
    [
        "../escape",
        "/absolute",
        "foreign/__init__.py",
        "ai_support/../../escape",
        "ai_support\\escape",
    ],
)
def test_wheel_member_paths_are_closed(driver, tmp_path, path):
    archive = tmp_path / "product.whl"
    wheel(archive, "ai_support", "agent-execution-platform", files={path: b"wrong"})
    with pytest.raises(ValueError):
        driver.wheel_payload(archive, "ai_support")


def test_requirements_include_extras_and_skip_noncurrent_markers(driver, monkeypatch):
    rows = {
        "aep-deployment": SimpleNamespace(
            version="1", requires=["db[binary]>=3", 'foreign; python_version < "3"']
        ),
        "db": SimpleNamespace(version="3.2", requires=['binary==3.2; extra == "binary"']),
        "binary": SimpleNamespace(version="3.2", requires=[]),
    }
    monkeypatch.setattr(driver.importlib.metadata, "distribution", rows.__getitem__)
    monkeypatch.setattr(driver.importlib.metadata, "version", lambda name: rows[name].version)
    assert driver.installed_requirements([{"distribution": "aep-deployment"}]) == {
        "aep-deployment": "1",
        "binary": "3.2",
        "db": "3.2",
    }


@pytest.mark.parametrize(
    "requirement", ["absent>=1", "dep>=2", "dep @ https://example.invalid/package.whl"]
)
def test_missing_incompatible_or_url_requirement_denies(driver, monkeypatch, requirement):
    rows = {
        "product": SimpleNamespace(version="1", requires=[requirement]),
        "dep": SimpleNamespace(version="1", requires=[]),
    }
    monkeypatch.setattr(driver.importlib.metadata, "distribution", rows.__getitem__)

    def version(name):
        if name not in rows:
            raise driver.importlib.metadata.PackageNotFoundError(name)
        return rows[name].version

    monkeypatch.setattr(driver.importlib.metadata, "version", version)
    with pytest.raises((ValueError, driver.importlib.metadata.PackageNotFoundError)):
        driver.installed_requirements([{"distribution": "product"}])


def test_installed_fixture_never_adds_source_path(fixture, monkeypatch, tmp_path):
    binding = tmp_path / "absent.json"
    monkeypatch.setenv("AEP_FOUNDATION_INSTALLED_BINDING", str(binding))
    old = list(sys.path)
    with pytest.raises(ValueError, match="installed_binding"):
        fixture.configure_product_imports()
    assert sys.path == old


def test_source_fixture_preserves_path_and_child_environment(fixture, monkeypatch, tmp_path):
    monkeypatch.delenv("AEP_FOUNDATION_INSTALLED_BINDING", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert fixture.configure_product_imports() is None
    assert sys.path[0] == str(fixture.PROJECT / "deployment/src")
    command, env = fixture.protocol_process(tmp_path / "config")
    assert "-I" not in command
    assert env["PYTHONPATH"] == str(fixture.PROJECT / "src")


def test_installed_child_isolated_and_binding_forwarded(fixture, monkeypatch, tmp_path):
    binding = str(tmp_path / "binding")
    monkeypatch.setenv("AEP_FOUNDATION_INSTALLED_BINDING", binding)
    observed = []
    monkeypatch.setattr(fixture, "configure_product_imports", lambda **kw: observed.append(kw))
    command, env = fixture.protocol_process(tmp_path / "config")
    assert command[:3] == [sys.executable, "-I", "-B"]
    assert env == {
        "PATH": fixture.os.environ.get("PATH", ""),
        "AEP_FOUNDATION_INSTALLED_BINDING": binding,
    }
    assert observed == [{"required_binding": binding}]


def test_child_missing_binding_fails_before_import_or_listener(fixture, monkeypatch, tmp_path):
    monkeypatch.delenv("AEP_FOUNDATION_INSTALLED_BINDING", raising=False)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"installed_binding": "required"}))
    with pytest.raises(ValueError, match="installed_child_binding"):
        fixture.serve_protocol(config)


def test_test_tree_preserves_oracles_and_has_no_product_source(driver, tmp_path):
    target = tmp_path / "test-tree"
    copied = driver.installed_test_tree(PROJECT, target)
    assert not (target / "src").exists()
    assert not (target / "deployment/src").exists()
    for name in (
        *driver.ORACLES,
        "tests/fixtures/domain_image/prepare.py",
        "tests/fixtures/domain_image/dependencies.json",
        "tests/fixtures/domain_image/Dockerfile",
    ):
        assert name in copied
        assert (target / name).read_bytes() == (PROJECT / name).read_bytes()


def test_failed_setup_closes_runtime_and_retains_wheels_only(driver, monkeypatch, tmp_path):
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    calls = []

    def refuse(root, name, command, env, evidence, **kwargs):
        calls.append(name)
        assert env["UV_CACHE_DIR"].startswith(str(evidence))
        assert env["PIP_CACHE_DIR"].startswith(str(evidence))
        assert "PYTHONPATH" not in env and "VIRTUAL_ENV" not in env
        raise SystemExit(17)

    monkeypatch.setattr(driver, "installed_command", refuse)
    with pytest.raises(SystemExit) as failure:
        driver.installed_foundation(PROJECT)
    assert failure.value.code == 17
    assert calls == ["ai_support-build-tools"]
    evidence = next(tmp_path.glob("aep-installed-foundation-evidence-*"))
    assert list(evidence.glob("runtime-*")) == []


def test_missing_binding_refuses_before_database_allocation(fixture, monkeypatch, tmp_path):
    monkeypatch.setenv("AEP_FOUNDATION_INSTALLED_BINDING", str(tmp_path / "missing"))
    calls = []
    monkeypatch.setattr(fixture, "docker", lambda *a, **kw: calls.append(a))
    with pytest.raises(ValueError, match="installed_binding"):
        fixture.DatabaseFixture()._start()
    assert calls == []


@pytest.mark.parametrize("outcome", ["failed", "skipped", "missing", "collection-error"])
def test_case_inventory_refuses_nonpassing_or_missing_original_case(
    driver, monkeypatch, capsys, outcome
):
    def pytest_main(arguments, plugins):
        report = plugins[0]
        items = [] if outcome == "missing" else [SimpleNamespace(nodeid="original-case")]
        report.pytest_collection_finish(SimpleNamespace(items=items))
        if outcome == "collection-error":
            report.pytest_collectreport(SimpleNamespace(nodeid="original-case", outcome="failed"))
        elif outcome != "missing":
            report.pytest_runtest_logreport(
                SimpleNamespace(
                    nodeid="original-case", when="call", outcome=outcome, user_properties=[]
                )
            )
        return 0

    monkeypatch.setattr(pytest, "main", pytest_main)
    assert driver.pytest_report([], expected_cases=["original-case"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_exact_case_multiset_passes_and_duplicate_is_not_lost(driver, monkeypatch, capsys):
    def pytest_main(arguments, plugins):
        report = plugins[0]
        report.pytest_collection_finish(SimpleNamespace(items=[SimpleNamespace(nodeid="case")] * 2))
        for _ in range(2):
            report.pytest_runtest_logreport(
                SimpleNamespace(nodeid="case", when="call", outcome="passed", user_properties=[])
            )
        return 0

    monkeypatch.setattr(pytest, "main", pytest_main)
    assert driver.pytest_report([], expected_cases=["case", "case"]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] == 2
    assert driver.pytest_report([], expected_cases=["case"]) == 1


def test_two_builds_precede_collection_and_failure_still_postchecks(driver, monkeypatch, tmp_path):
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    calls = []

    def execute(root, name, command, env, evidence, **kwargs):
        calls.append(name)
        if name.endswith("-build"):
            package = name.removesuffix("-build")
            directory = Path(command[-1])
            directory.mkdir()
            wheel(directory / "product.whl", package, driver.PRODUCTS[package])
        if name == "installed-collection":
            return {"cases": ["original-case"]}
        if name == "installed-oracles":
            raise SystemExit(2)
        return {"status": "passed"}

    monkeypatch.setattr(driver, "installed_command", execute)
    with pytest.raises(SystemExit) as failure:
        driver.installed_foundation(PROJECT)
    assert failure.value.code == 2
    assert calls == [
        "ai_support-build-tools",
        "ai_support-build",
        "aep_deployment-build-tools",
        "aep_deployment-build",
        "consumer-dependencies",
        "consumer-wheels",
        "installed-preflight",
        "installed-collection",
        "installed-oracles",
        "installed-postflight",
    ]
    evidence = next(tmp_path.glob("aep-installed-foundation-evidence-*"))
    # A native failure retains the consumer until resource owners are independently reconciled.
    assert len(list(evidence.glob("runtime-*"))) == 1
    assert len(list(evidence.glob("*/*.whl"))) == 2


def test_final_loaded_origins_checked_in_oracle_interpreter(driver, monkeypatch, tmp_path, capsys):
    expected = tmp_path / "cases.json"
    expected.write_text('["case"]')
    monkeypatch.setenv(driver.INSTALLED_BINDING, "test-binding")
    monkeypatch.setattr(sys, "argv", ["driver", "_installed_pytest", str(expected)])
    checks = []

    def verify(_):
        checks.append("check")
        if len(checks) == 2:
            raise ValueError("installed_loaded_origin")
        return {}

    monkeypatch.setattr(driver, "verify_installed_products", verify)

    def pytest_main(arguments, plugins):
        report = plugins[0]
        report.pytest_collection_finish(SimpleNamespace(items=[SimpleNamespace(nodeid="case")]))
        report.pytest_runtest_logreport(
            SimpleNamespace(nodeid="case", when="call", outcome="passed", user_properties=[])
        )
        return 0

    monkeypatch.setattr(pytest, "main", pytest_main)
    assert driver.main() == 1
    assert checks == ["check", "check"]
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_oracle_cancellation_forwards_and_joins_without_kill(driver, monkeypatch, tmp_path):
    import signal

    events = []

    class Child:
        returncode = 0
        args = ["synthetic"]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def communicate(self, *args, **kwargs):
            if not events:
                events.append("interrupted")
                raise KeyboardInterrupt
            events.append("joined")
            return b"{}", b""

        def send_signal(self, value):
            assert value == signal.SIGINT
            events.append("forwarded")

        def kill(self):
            events.append("killed")

        def poll(self):
            return self.returncode

        def wait(self, *args, **kwargs):
            events.append("reaped")
            return self.returncode

    monkeypatch.setattr(driver.subprocess, "Popen", lambda *a, **kw: Child())
    with pytest.raises(KeyboardInterrupt):
        driver.installed_command(
            tmp_path, "installed-oracles", ["synthetic"], {}, tmp_path, safe_json=True
        )
    assert events == ["interrupted", "forwarded", "joined"]


@pytest.mark.parametrize("when", ["handoff", "communicate", "cleanup"])
def test_cancellation_handoff_and_cleanup_restore_handlers(driver, monkeypatch, tmp_path, when):
    import signal

    previous = {n: signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)}
    events = []

    class Child:
        returncode = 0
        calls = 0

        def communicate(self):
            self.calls += 1
            if when != "handoff" and self.calls == 1:
                signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            if when == "cleanup" and self.calls == 2:
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            events.append("joined")
            return b"{}", b""

        def send_signal(self, value):
            assert value == signal.SIGINT
            events.append("forwarded")

    def launch(*args, **kwargs):
        assert kwargs["start_new_session"] is True
        if when == "handoff":
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        events.append("handed-off")
        return Child()

    monkeypatch.setattr(driver.subprocess, "Popen", launch)
    with pytest.raises(KeyboardInterrupt):
        driver.oracle_subprocess(["synthetic"], tmp_path, {})
    assert events == ["handed-off", "forwarded", "joined"]
    assert {n: signal.getsignal(n) for n in previous} == previous


def test_metadata_outside_consumer_is_rejected_before_read(driver, installed, tmp_path):
    distribution = installed.distributions["agent-execution-platform"]
    distribution.locate_file = lambda _: tmp_path / "foreign"

    def forbidden(_):
        pytest.fail("Foreign metadata was read")

    distribution.read_text = forbidden
    with pytest.raises(ValueError, match="installed_metadata_origin"):
        driver.verify_installed_products(installed.binding)


def test_payload_mismatch_diagnostic_contains_only_identity_hash_and_size(
    driver, installed, monkeypatch, capsys
):
    path = installed.site / "ai_support/data/example.json"
    path.write_bytes(b"changed-public-payload")
    monkeypatch.setenv(driver.INSTALLED_BINDING, str(installed.binding))
    monkeypatch.setattr(sys, "argv", ["driver", "_installed_inventory"])
    assert driver.main() == 1
    report = json.loads(capsys.readouterr().out)
    detail = report["payload_mismatch"]
    assert detail["path"] == "ai_support/data/example.json"
    assert set(detail["observed"]) == {"sha256", "size"}
    assert detail["observed"]["size"] == len(b"changed-public-payload")
    assert "changed-public-payload" not in json.dumps(report)


def test_setup_ignores_ambient_configuration_and_credentials(driver, monkeypatch, tmp_path):
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    home = tmp_path / "real-home"
    for key, value in {
        "HOME": str(home),
        "NETRC": "foreign-netrc",
        "UV_CREDENTIALS_DIR": "foreign-credentials",
        "UV_DEFAULT_INDEX": "https://foreign.invalid/simple",
        "PIP_CONFIG_FILE": "foreign-pip",
        "UV_KEYRING_PROVIDER": "subprocess",
    }.items():
        monkeypatch.setenv(key, value)

    def refuse(root, name, command, env, evidence, **kwargs):
        assert env.get("UV_NO_CONFIG") == "1"
        assert env.get("UV_KEYRING_PROVIDER") == "disabled"
        assert env.get("UV_DEFAULT_INDEX") == "https://pypi.org/simple"
        assert env.get("PIP_INDEX_URL") == "https://pypi.org/simple"
        assert env.get("PIP_CONFIG_FILE") == driver.os.devnull
        assert env.get("UV_PYTHON_DOWNLOADS") == "never"
        assert Path(env["HOME"]).is_dir() and Path(env["HOME"]) != home
        assert Path(env["HOME"]).is_relative_to(evidence)
        assert "NETRC" not in env and "UV_CREDENTIALS_DIR" not in env
        assert not list(Path(env["HOME"]).iterdir())
        raise SystemExit(17)

    monkeypatch.setattr(driver, "installed_command", refuse)
    with pytest.raises(SystemExit) as failure:
        driver.installed_foundation(PROJECT)
    assert failure.value.code == 17


def test_real_home_restored_only_after_both_wheels_installed(driver, monkeypatch, tmp_path):
    monkeypatch.setattr(driver.tempfile, "tempdir", str(tmp_path))
    home = tmp_path / "real-home"
    monkeypatch.setenv("HOME", str(home))
    stages = []

    def execute(root, name, command, env, evidence, **kwargs):
        stages.append(name)
        if name.startswith("installed-"):
            assert env["HOME"] == str(home)
        else:
            assert env["HOME"] != str(home)
            assert Path(env["HOME"]).is_relative_to(evidence)
        if name.endswith("-build"):
            package = name.removesuffix("-build")
            directory = Path(command[-1])
            directory.mkdir()
            wheel(directory / "product.whl", package, driver.PRODUCTS[package])
        if name == "installed-collection":
            return {"cases": ["case"]}
        return {"status": "passed"}

    monkeypatch.setattr(driver, "installed_command", execute)
    driver.installed_foundation(PROJECT)
    assert stages.index("consumer-wheels") < stages.index("installed-preflight")


@pytest.mark.parametrize("action", ["all", "installed-foundation"])
def test_frozen_copy_preserves_selected_action(driver, monkeypatch, tmp_path, action):
    root = tmp_path / "repository"
    project = root / "project"
    names = [
        "uv.lock",
        "deployment/uv.lock",
        "frontend/package-lock.json",
        "docs/contracts/openapi.json",
        "docs/contracts/schemas/domain.schema.json",
        "docs/contracts/compatibility.json",
        "docs/contracts/design-readiness.json",
    ]
    for name in names:
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        path.chmod(0o640)
    paths = [Path("project") / name for name in names]
    monkeypatch.setattr(driver, "PROJECT", project)
    monkeypatch.setattr(
        driver.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=str(root))
    )
    monkeypatch.setattr(driver, "candidate_files", lambda *a: paths)
    calls = []

    def observed(target, selected):
        calls.append(selected)
        assert target != project
        for name in names:
            assert (target / name).read_bytes() == name.encode()
            assert (target / name).stat().st_mode & 0o777 == 0o640

    monkeypatch.setattr(
        driver, "installed_foundation", lambda target: observed(target, "installed-foundation")
    )
    monkeypatch.setattr(driver, "validate", observed)
    driver.clean_snapshot(action)
    assert calls == [action]


@pytest.mark.parametrize("missing_identity", [False, True])
def test_copied_contracts_reach_api_runtime_boundary(
    driver, monkeypatch, tmp_path, missing_identity
):
    from ai_support import api

    assert Path(api.__file__).resolve() == PROJECT / "src/ai_support/api.py"
    target = tmp_path / "test-tree"
    copied = driver.installed_test_tree(PROJECT, target)
    identity_name = "docs/contracts/behavior/web-ui.md"
    if missing_identity:
        (target / identity_name).unlink(missing_ok=True)

    class ProtectedRuntimeBoundary(RuntimeError):
        pass

    def stop_before_protected_runtime(_):
        raise ProtectedRuntimeBoundary

    monkeypatch.setattr(api, "load_recovery_generation", stop_before_protected_runtime)
    settings = {
        "deployment_id": "identity-preflight",
        "public_origin": "https://fixture.invalid",
        "contracts_dir": str(target / "docs/contracts"),
        "database_urls": {"application_db": "postgresql://fixture.invalid/application"},
        "database_binding": {"database_name": "application_db"},
        "session_secret": b"x" * 32,
        "kubernetes_runtime": {},
        "recovery_generation_file": str(tmp_path / "must-not-be-read"),
    }
    if missing_identity:
        with pytest.raises(FileNotFoundError) as caught:
            api.create_app(settings, cancel_event=threading.Event())
        assert Path(caught.value.filename) == target / identity_name
    else:
        with pytest.raises(ProtectedRuntimeBoundary):
            api.create_app(settings, cancel_event=threading.Event())
        assert identity_name in copied
        assert (target / identity_name).read_bytes() == (PROJECT / identity_name).read_bytes()
