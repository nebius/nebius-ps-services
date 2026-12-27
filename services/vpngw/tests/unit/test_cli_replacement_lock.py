import json
import shlex
from types import SimpleNamespace
from unittest.mock import ANY, Mock

import pytest
from test_replacement import Ports
from test_replacement import plan as replacement_plan
from typer.testing import CliRunner

from nebius_vpngw import cli
from nebius_vpngw.deploy import (
    apply_command,
    replacement,
    replacement_ha,
    replacement_ordinary,
    replacement_trust,
    security_group_apply,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHAApplyLock


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.parametrize("ha", [False, True])
@pytest.mark.parametrize("resume", [False, True])
def test_public_replacement_retains_coordinator_lock_without_reacquiring(
    monkeypatch, tmp_path, ha, resume, fail
):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    config_path = tmp_path / "gateway's config.yaml"
    config_path.write_text("# Configuration is supplied by the isolated loader.\n")
    local = {"project_id": "project-test"}
    plan = SimpleNamespace(
        vm_ha=object() if ha else None,
        gateway_group=SimpleNamespace(name="gateway-test"),
    )
    manager = SimpleNamespace(project_id=local["project_id"])
    monkeypatch.setattr(cli, "load_local_config", lambda path: local)
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *args: plan)
    monkeypatch.setattr(cli, "_gateway_ssh_trust_scope", lambda *args, **kwargs: "scope")
    monkeypatch.setattr(cli, "_approve_disruption", lambda *args, **kwargs: True)
    monkeypatch.setattr(replacement_trust, "preview", Mock())
    monkeypatch.setattr(replacement_trust, "resolve", Mock())

    desired = replacement_plan()
    monkeypatch.setenv("HOME", str(tmp_path))
    journal = replacement.Journal("project-test", "gateway-test")
    envelope = apply_command.CommandJournal("project-test", "gateway-test")
    bundle = tmp_path / "recovery.json"
    if resume:
        with journal:
            journal.start(desired, replacement.digest(desired.mapping()))
        bundle.write_bytes(journal.path.read_bytes())
        bundle.chmod(0o600)
    started, imported = Mock(), Mock()
    start = replacement.Journal.start
    load = replacement.Journal.import_bundle

    def record_start(self, *args, **kw):
        started(*args, **kw)
        return start(self, *args, **kw)

    def record_import(self, *args, **kw):
        imported(*args, **kw)
        return load(self, *args, **kw)

    monkeypatch.setattr(replacement.Journal, "start", record_start)
    monkeypatch.setattr(replacement.Journal, "import_bundle", record_import)
    monkeypatch.setattr(
        security_group_apply,
        "AttachmentJournal",
        lambda *args: SimpleNamespace(pending=lambda: None),
    )
    ports = Ports(fail="prepare" if fail else None)
    ports.require_release = Mock()
    ports.inspect = Mock(return_value=desired)
    ports.terminal_receipt = Mock(return_value={"independently_verified": True})
    monkeypatch.setattr(replacement_ordinary, "OrdinaryReplacement", Mock(return_value=ports))
    monkeypatch.setattr(replacement_ha, "HAReplacement", Mock(return_value=ports))

    def lock():
        return VMHAApplyLock(project_id="project-test", gateway_name="gateway-test")

    real_run = replacement.run

    def run(current_journal, current_ports, *, checkpoint):
        assert current_journal.path == journal.path
        assert current_ports is ports
        # A competing writer must remain excluded throughout replacement.
        with pytest.raises(RuntimeError, match="another gateway apply owns"), lock():
            pytest.fail("replacement lost its coordinator lock")
        real_run(current_journal, current_ports, checkpoint=checkpoint)

    runner = Mock(side_effect=run)
    monkeypatch.setattr(replacement, "run", runner)

    def apply_impl(**kwargs):
        cli._execute_gateway_replacement(
            manager=manager,
            ssh=SimpleNamespace(),
            plan=plan,
            local=local,
            instances=(),
            dry_run=kwargs["dry_run"],
            recreate=kwargs["recreate_gw"],
            approval=kwargs["approve_disruption"],
            config_path=kwargs["local_config_file"],
            resume=kwargs["resume_replacement"],
        )

    monkeypatch.setattr(cli, "_apply_impl", apply_impl)
    arguments = [
        "apply",
        "--local-config-file",
        str(config_path),
        "--project-id",
        "project-test",
        "--region",
        "region-test",
        "--output-format",
        "json",
    ]
    arguments += ["--resume-replacement", str(bundle)] if resume else ["--recreate-gw"]
    result = CliRunner().invoke(cli.app, arguments)

    if fail:
        assert result.exit_code == 1
        recovery = json.loads(result.stdout)["recovery"]
        assert shlex.split(recovery["resume_command"]) == [
            "nebius-vpngw",
            "apply",
            "--local-config-file",
            str(config_path),
            "--project-id",
            "project-test",
            "--region",
            "region-test",
            "--resume-replacement",
            str(journal.bundle.absolute()),
        ]
        assert "--resume-replacement" not in shlex.split(recovery["repair_command"])
        assert "Resume after the prior writer stops:" not in result.output
        with lock():
            pass
        return
    assert result.exit_code == 0, (result.output, result.exception)
    runner.assert_called_once()
    if resume:
        imported.assert_called_once_with(bundle, admit=ANY)
        started.assert_not_called()
    else:
        started.assert_called_once()
        imported.assert_not_called()
    assert envelope.pending() is None
    assert journal.snapshot()["transaction"]["phase"] == "complete"
    # The public coordinator releases ownership once the operation returns.
    with lock():
        pass
