import json
import stat

import pytest
from click import unstyle
from typer.testing import CliRunner

from nebius_vpngw import pair_config
from nebius_vpngw.cli import app


def answers(a="single", b="single", mode="bgp", confirm="yes"):
    lines = [mode, "tenant-test", "", "", "", "", "", ""]
    for side, topology in (("a", a), ("b", b)):
        lines += ["no", f"project-{side}", f"region-{side}", "", topology, "", "", "", "", ""]
    return "\n".join(lines + [confirm, ""])


@pytest.mark.parametrize(
    "a,b", [("single", "single"), ("single", "ha"), ("ha", "single"), ("ha", "ha")]
)
@pytest.mark.parametrize("mode", ["bgp", "static"])
def test_wizard_generates_every_pair_with_shared_prompts_once(tmp_path, monkeypatch, a, b, mode):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        app,
        ["pair", "create-config", "--name", "regional", "--interactive"],
        input=answers(a, b, mode),
    )
    assert result.exit_code == 0, result.output
    manifest, configs = pair_config.load(tmp_path / "regional/pair.json")
    assert manifest["mode"] == mode
    assert [configs[s]["gateway_group"]["instance_count"] for s in pair_config.SIDES] == [
        2 if t == "ha" else 1 for t in (a, b)
    ]
    assert result.output.count("Routing mode [") == 1
    assert result.output.count("VM preset [") == 1
    assert "Peer BGP ASN" not in result.output and "Remote public IP for" not in result.output
    for tunnel in configs["a"]["connections"][0]["tunnels"]:
        assert tunnel["psk"] not in result.output
        assert len(tunnel["psk"]) == 64
    assert (tmp_path / "regional/.gitignore").read_text() == "*\n"
    for path in (tmp_path / "regional").iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)
    before = {p.name: p.read_bytes() for p in (tmp_path / "regional").iterdir() if p.is_file()}
    reused = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--no-interactive"]
    )
    assert reused.exit_code == 0
    assert {
        p.name: p.read_bytes() for p in (tmp_path / "regional").iterdir() if p.is_file()
    } == before


@pytest.mark.parametrize("value,exit_code", [("q\n", 0), ("", 1), (answers(confirm="no"), 0)])
def test_cancel_or_eof_writes_no_generation(tmp_path, monkeypatch, value, exit_code):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=value
    )
    assert result.exit_code == exit_code, result.output
    assert not (tmp_path / "regional").exists()


def test_back_help_and_input_validation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = answers().splitlines()
    script[0:1] = ["?", "invalid", "bgp"]
    # Restart shared defaults from the first side, then complete both sides.
    script[10:10] = ["b", *answers().splitlines()[:8]]
    result = CliRunner().invoke(
        app,
        ["pair", "create-config", "--name", "regional", "--interactive"],
        input="\n".join(script) + "\n",
    )
    assert result.exit_code == 0, result.output
    assert "Choose one of" in result.output
    pair_config.load(tmp_path / "regional/pair.json")


def test_shared_defaults_and_regional_overrides(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    lines = answers().splitlines()
    lines[2] = "shared"
    # Region A overrides tenant and sizing, B inherits the shared values.
    lines[8:9] = ["yes", "tenant-override", "cpu-e2", "8vcpu-32gb", "150", "/keys/a.pub", "/keys/a"]
    lines[17] = "profile-a"
    result = CliRunner().invoke(
        app,
        ["pair", "create-config", "--name", "regional", "--interactive"],
        input="\n".join(lines) + "\n",
    )
    assert result.exit_code == 0, result.output
    manifest, configs = pair_config.load(tmp_path / "regional/pair.json")
    assert configs["a"]["tenant_id"] == "tenant-override"
    assert configs["a"]["gateway_group"]["vm_spec"]["preset"] == "8vcpu-32gb"
    assert configs["b"]["gateway_group"]["vm_spec"]["preset"] != "8vcpu-32gb"
    assert manifest["operator_profiles"] == {"a": "profile-a", "b": "shared"}


def test_interrupted_publication_resumes_without_wizard_or_secrets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    original = pair_config._publish_exact

    def interrupt(path, content):
        if path.name == "b.config.yaml":
            raise OSError("lost publication")
        original(path, content)

    monkeypatch.setattr(pair_config, "_publish_exact", interrupt)
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=answers()
    )
    assert result.exit_code != 0
    record = (tmp_path / "regional" / pair_config.GENERATION).read_bytes()
    monkeypatch.setattr(pair_config, "_publish_exact", original)
    monkeypatch.setattr(
        pair_config.secrets, "token_urlsafe", lambda *_: pytest.fail("regenerated PSK")
    )
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--no-interactive"]
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "regional" / pair_config.GENERATION).read_bytes() == record
    assert json.loads(record)["manifest"] == pair_config.load(tmp_path / "regional/pair.json")[0]


def test_headless_and_partial_seed_guidance(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--no-interactive"]
    )
    assert result.exit_code == 2 and "requires --left and --right" in unstyle(result.output)
    assert not (tmp_path / "regional").exists()
    seed = tmp_path / "seed.yaml"
    seed.write_text("{}")
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--left", str(seed)]
    )
    assert result.exit_code == 2 and "both --left and --right" in unstyle(result.output)


def test_foreign_directory_is_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "regional"
    directory.mkdir(mode=0o700)
    foreign = directory / "private.txt"
    foreign.write_text("retained operator data")
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=answers()
    )
    assert result.exit_code == 2
    assert foreign.read_text() == "retained operator data"
    assert not (directory / pair_config.GENERATION).exists()


def test_ignore_precedes_every_secret_even_if_record_publication_fails(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    original = pair_config._publish_exact

    def interrupt(path, content):
        if path.name == pair_config.GENERATION:
            assert (path.parent / ".gitignore").read_bytes() == b"*\n"
            raise OSError("before generation record publication")
        original(path, content)

    monkeypatch.setattr(pair_config, "_publish_exact", interrupt)
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=answers()
    )
    assert result.exit_code != 0
    checked = subprocess.run(
        ["git", "check-ignore", "regional/.pair-generation.json"], capture_output=True
    )
    assert checked.returncode == 0
    monkeypatch.setattr(pair_config, "_publish_exact", original)
    result = CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=answers()
    )
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("boundary", ["partial", "linked"])
def test_process_death_during_publication_resumes_original_secrets(tmp_path, monkeypatch, boundary):
    import subprocess
    import sys

    code = r"""
import os,sys,tempfile
from pathlib import Path
from tests.unit.test_pair_config import seed
from nebius_vpngw import pair_config
from nebius_vpngw.deploy import operator_keys
original = operator_keys.os.link
if sys.argv[2] == 'linked':
 def link(source, target, **kwargs):
  original(source, target, **kwargs)
  if target.name == pair_config.ASSIGNMENTS:
   os._exit(79)
 operator_keys.os.link = link
else:
 original_publish = pair_config.publish_new
 def publish(path, content, **kwargs):
  if path.name == pair_config.ASSIGNMENTS:
   fd, name = tempfile.mkstemp(dir=kwargs['staging_directory'])
   os.write(fd, content[:7])
   os.fsync(fd)
   os._exit(79)
  original_publish(path, content, **kwargs)
 pair_config.publish_new = publish
pair_config.create(Path(sys.argv[1]), 'regional', seed('a', True), seed('b', False), mode='bgp')
"""
    directory = tmp_path / "private"
    child = subprocess.run([sys.executable, "-c", code, str(directory), boundary], check=False)
    assert child.returncode == 79
    saved = (directory / pair_config.GENERATION).read_bytes()
    retained = {p.name: p.read_bytes() for p in (directory / ".pair-staging").iterdir()}
    assert retained
    monkeypatch.setattr(pair_config.secrets, "token_urlsafe", lambda *a: pytest.fail("regenerated"))
    path = pair_config.resume(directory, "regional")
    assert path == directory / "pair.json"
    assert (directory / pair_config.GENERATION).read_bytes() == saved
    assert {p.name: p.read_bytes() for p in (directory / ".pair-staging").iterdir()} == retained
    pair_config.load(path)


def test_interrupted_publication_rejects_replaced_staging_directory(tmp_path, monkeypatch):
    from tests.unit.test_pair_config import seed

    original = pair_config._publish_exact

    def interrupt(path, content):
        if path.name == pair_config.ASSIGNMENTS:
            raise OSError("interrupt after durable generation")
        original(path, content)

    directory = tmp_path / "private"
    monkeypatch.setattr(pair_config, "_publish_exact", interrupt)
    with pytest.raises(OSError):
        pair_config.create(directory, "regional", seed("a", False), seed("b", False), mode="bgp")
    staging = directory / ".pair-staging"
    staging.rename(tmp_path / "original-staging")
    staging.mkdir(mode=0o700)
    monkeypatch.setattr(pair_config, "_publish_exact", original)
    with pytest.raises(ValueError, match="staging identity changed"):
        pair_config.resume(directory, "regional")
    assert not (directory / "pair.json").exists()
