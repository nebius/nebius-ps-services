from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from email import message_from_string
from pathlib import Path
from zipfile import ZipFile

import pytest
from click import unstyle

pytestmark = pytest.mark.integration


def _exercise_packaged_handoff(package_root: Path, monkeypatch) -> None:
    from nebius_vpngw import handoff_bootstrap

    with monkeypatch.context() as patch:
        patch.setattr(handoff_bootstrap, "__file__", str(package_root / "handoff_bootstrap.py"))
        source = handoff_bootstrap.streamed_source()
    probe = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-"],
        input=source,
        cwd=package_root.parent,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr


def _build_frozen_binary(tmp_path: Path) -> Path:
    result = subprocess.run(
        [sys.executable, "-m", "nebius_vpngw.build"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr

    binary_name = "nebius-vpngw.exe" if sys.platform == "win32" else "nebius-vpngw"
    binary_path = tmp_path / "dist" / binary_name
    assert binary_path.is_file()
    return binary_path


def _build_wheel(tmp_path: Path) -> Path:
    project_root = Path(__file__).resolve().parents[2]
    source_root = tmp_path / "source"
    wheel_dir = tmp_path / "wheel"
    source_root.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(project_root / name, source_root / name)
    shutil.copytree(
        project_root / "src",
        source_root / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )
    wheel_dir.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(wheel_dir),
        ],
        cwd=source_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr

    wheels = list(wheel_dir.glob("nebius_vpngw-*.whl"))
    assert len(wheels) == 1
    return wheels[0]


def test_wheel_staging_excludes_operator_configuration(monkeypatch, tmp_path) -> None:
    project = tmp_path / "project"
    package = project / "src" / "nebius_vpngw"
    package.mkdir(parents=True)
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        (project / name).write_text("synthetic build input\n")
    (package / "__init__.py").write_text("# synthetic package\n")
    (project / "operator.config.yaml").write_text("synthetic private configuration\n")
    stale_metadata = project / "src" / "nebius_vpngw.egg-info"
    stale_metadata.mkdir()
    (stale_metadata / "SOURCES.txt").write_text("operator.config.yaml\n")
    monkeypatch.setattr(
        sys.modules[__name__],
        "__file__",
        str(project / "tests" / "integration" / "test_release_build.py"),
    )

    def build(argv, **kwargs):
        destination = Path(argv[argv.index("--outdir") + 1])
        (destination / "nebius_vpngw-0.0.0-py3-none-any.whl").touch()
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", build)
    work = tmp_path / "work"
    work.mkdir()
    _build_wheel(work)
    staged = work / "source"
    assert not (staged / "operator.config.yaml").exists()
    assert not (staged / "src" / "nebius_vpngw.egg-info").exists()
    assert (staged / "src" / "nebius_vpngw" / "__init__.py").is_file()
    assert all((staged / name).is_file() for name in ("pyproject.toml", "README.md", "LICENSE"))


def test_wheel_build_uses_package_local_version_file(tmp_path, monkeypatch) -> None:
    from nebius_vpngw.deploy.ssh_push import VMHAAgentArtifact

    monkeypatch.setenv("FORCE_COLOR", "1")
    wheel_path = _build_wheel(tmp_path)
    artifact = VMHAAgentArtifact.from_wheel(wheel_path, source="release-build-test")
    assert artifact.path == wheel_path.resolve()
    artifact.verify_current()

    with ZipFile(wheel_path) as wheel_zip:
        names = set(wheel_zip.namelist())

    assert "nebius_vpngw/_version.py" in names
    assert "nebius_vpngw/release_identity.py" in names
    assert "nebius_vpngw/tunnel_state.py" in names
    assert "nebius_vpngw/ordinary_routes.py" in names
    assert "nebius_vpngw/replay_window.py" in names
    assert "nebius_vpngw/packet_health.py" in names
    assert "nebius_vpngw/support_bundle/redaction.py" in names
    assert "nebius_vpngw/support_bundle/source_yaml.py" in names
    assert "nebius_vpngw/support_bundle/addresses.py" in names
    assert "nebius_vpngw/support_bundle/projection.py" in names
    assert "nebius_vpngw/support_bundle/probe.py" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-esp4-preflight.sh" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-fix-routes.service" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-fix-routes.timer" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-vm-ha-guard.service" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-vm-ha-peer-firewall.sh" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-vm-ha-rearm.service" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-vm-ha.service" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-vm-ha-ordering.conf" in names
    assert "nebius_vpngw/systemd/nebius-vpngw-ufw-lock.conf" in names
    assert "nebius_vpngw/agent/vm_ha/promotion_receipt.py" in names
    assert "nebius_vpngw/agent/vm_ha/restoration.py" in names
    assert "services/vpngw/src/nebius_vpngw/_version.py" not in names

    install_root = tmp_path / "installed"
    install = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-deps",
            "--target",
            str(install_root),
            str(wheel_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert install.returncode == 0, install.stderr
    _exercise_packaged_handoff(install_root / "nebius_vpngw", monkeypatch)

    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(install_root)
    support_help = subprocess.run(
        [sys.executable, "-m", "nebius_vpngw", "support-bundle", "--help"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert support_help.returncode == 0, support_help.stderr
    help_text = unstyle(support_help.stdout)
    assert "--since" in help_text and "--output" in help_text
    support_smoke = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import hashlib, json, pathlib, zipfile
from functools import partial
from typer.testing import CliRunner
from nebius_vpngw import cli
from nebius_vpngw.support_bundle import collector
p=pathlib.Path('support-fixture.yaml')
raw = '# keep original comment\\nproject_id: project-fixture\\ngateway_group: {name: fixture, instance_count: 1, external_ips: [[8.8.8.8]]}\\nconnections: [{tunnels: [{psk: SYNTHETIC_PRIVATE_VALUE}]}]\\nunknown: {keep: me}\\n'
p.write_text(raw)
def unavailable(request, timeout): return [], 'unavailable'
collector.collect = partial(collector.collect, runner=unavailable)
out=pathlib.Path('support-fixture.zip')
result=CliRunner().invoke(cli.app, ['support-bundle', '-c', str(p), '--output', str(out)])
assert result.exit_code == 1, result.output
assert CliRunner().invoke(cli.app, ['collect-logs', '--help']).exit_code == 2
with zipfile.ZipFile(out) as archive:
    assert 'manifest.json' in archive.namelist()
    manifest = json.loads(archive.read('manifest.json'))
    assert manifest['schema'] == 'nebius-vpngw/support-bundle-v4'
    assert archive.read('operator/customer-config.redacted.yaml').decode() == raw.replace('SYNTHETIC_PRIVATE_VALUE', 'REDACTED_SECRET').replace('8.8.8.8', 'PUBLIC_IPV4_001')
    assert {'summary.md','analysis-guide.md','timeline.json','evidence-index.json'} <= set(archive.namelist())
    assert all(b'SYNTHETIC_PRIVATE_VALUE' not in archive.read(name) for name in archive.namelist())
    assert all(b'8.8.8.8' not in archive.read(name) for name in archive.namelist())
    for row in manifest['probes'] + manifest['reports']:
        if row['file'] in archive.namelist():
            assert row['sha256'] == hashlib.sha256(archive.read(row['file'])).hexdigest()
assert p.read_text() == raw
""",
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert support_smoke.returncode == 0, support_smoke.stderr
    capability = subprocess.run(
        [
            sys.executable,
            "-m",
            "nebius_vpngw.agent.main",
            "--agent-capabilities",
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert capability.returncode == 0, capability.stderr
    assert "vm-ha-standby-restoration-v3" in json.loads(capability.stdout)["features"]
    assert "ipsec-replay-window-v1" in json.loads(capability.stdout)["features"]

    bootstrap = subprocess.run(
        [
            sys.executable,
            "-c",
            "from nebius_vpngw import ordinary_bootstrap as b;"
            "import subprocess,sys,json;"
            "p=subprocess.run([sys.executable,'-I','-S','-c',b.LOADER],"
            'input=b.source_frame()+b\'{"action":"inspect-package","manifest":{}}\','
            "capture_output=True);"
            "assert p.returncode==1 and json.loads(p.stdout)['stage']=='inspect',p.stderr",
        ],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert bootstrap.returncode == 0, bootstrap.stderr


def test_wheel_metadata_retains_runtime_dependency_bounds(tmp_path) -> None:
    wheel_path = _build_wheel(tmp_path)

    with ZipFile(wheel_path) as wheel_zip:
        metadata_name = next(
            name for name in wheel_zip.namelist() if name.endswith(".dist-info/METADATA")
        )
        metadata = message_from_string(wheel_zip.read(metadata_name).decode("utf-8"))

    requires_dist = metadata.get_all("Requires-Dist") or []
    assert any(
        requirement.startswith("click") and ">=8.3.0" in requirement and "<8.4.0" in requirement
        for requirement in requires_dist
    )
    assert any(
        requirement.startswith("typer") and ">=0.20.0" in requirement and "<0.26.0" in requirement
        for requirement in requires_dist
    )
    assert any(
        requirement.startswith("nebius") and ">=0.3.40" in requirement and "<0.4.0" in requirement
        for requirement in requires_dist
    )
    assert any(
        requirement.startswith("Pygments") and ">=2.20.0" in requirement and "<3.0.0" in requirement
        for requirement in requires_dist
    )
    assert any(
        requirement.startswith("cryptography")
        and ">=50.0.0" in requirement
        and "<51.0.0" in requirement
        for requirement in requires_dist
    )


def test_frozen_binary_starts_and_contains_routing_assets(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    binary_path = _build_frozen_binary(tmp_path)

    version = subprocess.run(
        [str(binary_path), "--version"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert version.returncode == 0, version.stderr
    assert version.stdout.startswith("nebius-vpngw ")

    support_help = subprocess.run(
        [str(binary_path), "support-bundle", "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert support_help.returncode == 0, support_help.stderr
    assert "--since" in unstyle(support_help.stdout)
    worker = subprocess.run(
        [str(binary_path), "--support-bundle-worker"],
        input='{"kind":"invalid"}',
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert worker.returncode == 0, worker.stderr
    assert json.loads(worker.stdout.splitlines()[-1])["outcome"] == "unavailable"
    assert "Traceback" not in worker.stderr

    archive = subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller.utils.cliutils.archive_viewer",
            "-l",
            str(binary_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert archive.returncode == 0, archive.stderr
    assert "nebius_vpngw/systemd/nebius-vpngw-fix-routes.service" in archive.stdout
    assert "nebius_vpngw/systemd/nebius-vpngw-fix-routes.timer" in archive.stdout
    assert "nebius_vpngw/deploy/ordinary_remote.py" in archive.stdout
    assert "nebius_vpngw/deploy/operator_guest.py" in archive.stdout
    assert "nebius_vpngw/ordinary_operations.py" in archive.stdout
    for source in (
        "checkpoint_upgrade.py",
        "deploy/stopped_upgrade.py",
        "deploy/ha_enforced_barrier.py",
        "ipsec_observation.py",
        "tunnel_restart.py",
        "agent/tunnel_iterator.py",
    ):
        assert "nebius_vpngw/" + source in archive.stdout
    from PyInstaller.archive.readers import CArchiveReader

    from nebius_vpngw import ordinary_routes

    reader = CArchiveReader(str(binary_path))
    from nebius_vpngw import ingress_policy, packet_health, replay_window

    for source in (
        "support_bundle/redaction.py",
        "support_bundle/projection.py",
        "support_bundle/probe.py",
        *replay_window.REPLAY_WINDOW_SOURCES,
        *ingress_policy.INGRESS_SOURCES,
        "packet_health.py",
        "checkpoint_upgrade.py",
        "deploy/stopped_upgrade.py",
        "deploy/ha_enforced_barrier.py",
        "ipsec_observation.py",
        "tunnel_restart.py",
        "agent/tunnel_iterator.py",
    ):
        assert (
            reader.extract("nebius_vpngw/" + source)
            == (Path(packet_health.__file__).parent / source).read_bytes()
        )
    for source in ordinary_routes.OWNERSHIP_SOURCES:
        assert (
            reader.extract("nebius_vpngw/" + source)
            == (Path(ordinary_routes.__file__).parent / source).read_bytes()
        )
    from nebius_vpngw.handoff_bootstrap import SOURCES

    extracted = tmp_path / "frozen-sources"
    for _module, relative in SOURCES:
        path = extracted / "nebius_vpngw" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(reader.extract("nebius_vpngw/" + relative))
    _exercise_packaged_handoff(extracted / "nebius_vpngw", monkeypatch)
    assert "nebius_vpngw/systemd/nebius-vpngw-ordinary-agent.service" in archive.stdout

    # Rebuild and execute the full transport from the binary's actual readable
    # sources, outside the checkout and without installed product imports.
    for relative in (
        "ordinary_bootstrap.py",
        "release_identity.py",
        "dependency_scope.py",
        "ingress_policy.py",
        "ordinary_operations.py",
        "runtime_migration.py",
        "package_worker.py",
        "python_package_recovery.py",
        "repair_state.py",
        "underlay_state.py",
        "repair_guest.py",
        "ordinary_routes.py",
        "ha_tunnel_policy.py",
        "tunnel_state.py",
        "enforced_routing.py",
        "deploy/ordinary_remote.py",
    ):
        path = extracted / "nebius_vpngw" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(reader.extract("nebius_vpngw/" + relative))
    probe = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import sys,subprocess,json;sys.path.insert(0,sys.argv[1]);"
            "from nebius_vpngw import ordinary_bootstrap as b;"
            "p=subprocess.run([sys.executable,'-I','-S','-c',b.LOADER],"
            'input=b.source_frame()+b\'{"action":"inspect-package","manifest":{}}\','
            "capture_output=True);"
            "assert p.returncode==1 and json.loads(p.stdout)['stage']=='inspect',p.stderr",
            str(extracted),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr

    # The actual frozen upstream sources can bootstrap a dependency-free guest.
    for name in reader.toc:
        if (
            name.startswith("vici/")
            or name.startswith("vici-6.0.3.dist-info/")
            or name in {"nebius_vpngw/observation_bundle.py", "nebius_vpngw/ipsec_observation.py"}
        ):
            path = extracted / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(reader.extract(name))
    probe = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import sys,subprocess,json;sys.path.insert(0,sys.argv[1]);"
            "from nebius_vpngw.observation_bundle import streamed_bootstrap;"
            "source=streamed_bootstrap()+\"\\nprint(sys.modules['_vpngw_ipsec_observation'].snapshot(.01).json())\";"
            "r=subprocess.run([sys.executable,'-I','-S','-c',source],capture_output=True);"
            "assert r.returncode==0,r.stderr; assert json.loads(r.stdout)['complete'] is False",
            str(extracted),
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr
