"""Pair network writes and ordinary maintenance share one regional exclusion domain."""

import hashlib
import os
from copy import deepcopy
from unittest.mock import Mock

import pytest
import yaml
from tests.unit.test_pair_config import seed
from typer.testing import CliRunner

from nebius_vpngw import cli, pair_apply, pair_config, pair_control, pair_orchestration
from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import network_preparation
from nebius_vpngw.deploy.provisioning_journal import ProvisioningJournal
from nebius_vpngw.deploy.recovery import RegionalFailure, WriterBusy
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHAApplyLock, VMHAApplyLockBusy


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))

    def build(ha=False, *, resolved=False):
        path = pair_config.create(
            tmp_path / "private", "regional", seed("a", ha), seed("b", ha), mode="bgp"
        )
        if resolved:
            for side, network in (("a", 2), ("b", 3)):
                target = path.parent / f"{side}.config.yaml"
                config = yaml.safe_load(target.read_bytes())
                config["gateway_group"]["external_ips"] = [
                    [f"192.0.{network}.{10 + index}"] for index in range(2 if ha else 1)
                ]
                target.write_text(yaml.safe_dump(config, sort_keys=False))
            pair_config.bind_endpoints(path)
        manifest, configs = pair_config.load(path)
        artifact = tmp_path / "candidate.whl"
        artifact.write_bytes(b"fixture artifact")
        artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
        monkeypatch.setenv("VPNGW_AGENT_WHEEL", str(artifact))
        manager = Mock()
        monkeypatch.setattr(cli, "VMManager", Mock(return_value=manager))
        monkeypatch.setattr(cli, "_ensure_authentication", lambda **kw: "fixture")
        addresses = [[f"192.0.2.{10 + i}"] for i in range(2 if ha else 1)]
        review = {
            "profile": None,
            "plan": {
                "artifact_sha256": artifact_hash,
                "project_id": configs["a"]["project_id"],
                "gateway_name": configs["a"]["gateway_group"]["name"],
                "configuration_sha256": digest(configs["a"]),
            },
        }
        request = {
            "manifest": str(path),
            "side": "a",
            "identity": manifest["identity"],
            "profile": None,
            "artifact": artifact_hash,
            "action": "network-execute",
            "parent": os.getppid(),
            "review": review,
            "approval": digest(review),
            "before_endpoints": configs["a"]["gateway_group"]["external_ips"],
        }
        execute = Mock(return_value={"addresses": addresses})
        monkeypatch.setattr(network_preparation, "execute", execute)
        return path, manifest, request, execute, manager

    return build


@pytest.mark.parametrize("field", ["artifact", "profiles", "pair"])
def test_pending_pair_reports_identity_mismatch_before_any_regional_work(case, monkeypatch, field):
    path, manifest, request, execute, _ = case(True, resolved=True)
    artifact = path.parent.parent / "candidate.whl"
    monkeypatch.setattr(pair_apply, "artifact", lambda: artifact)
    identity = {
        "pair": manifest["identity"],
        "profiles": manifest["operator_profiles"],
        "artifact": request["artifact"],
    }
    identity[field] = "other-private-identity"
    journal = path.parent / ".pair-orchestration.json"
    pair_orchestration.atomic_write_json(journal, {"phase": "deploying", "identity": identity})
    original = journal.read_bytes()
    network = Mock(side_effect=AssertionError("regional work must not start"))
    monkeypatch.setattr(pair_orchestration, "_network", network)
    result = CliRunner().invoke(cli.app, ["pair", "apply", str(path)])
    assert result.exit_code == 1, result.output
    assert "pair-resume-conflict" in result.output
    assert "original" in result.output and "profiles" in result.output
    assert "other-private-identity" not in result.output
    assert journal.read_bytes() == original
    network.assert_not_called()
    execute.assert_not_called()


def writer(side="a"):
    return VMHAApplyLock(project_id=f"project-{side}", gateway_name=f"regional-{side}")


@pytest.mark.parametrize("ha", [False, True])
@pytest.mark.parametrize("action", ["network-execute", "network-settle"])
def test_standalone_writer_blocks_network_before_sdk_or_publication(case, ha, action):
    path, _, request, execute, manager = case(ha)
    before = (path.parent / "a.config.yaml").read_bytes()
    with pair_apply.writer(path) as fd, writer():
        request.update(lock_fd=fd, action=action)
        with pytest.raises(WriterBusy):
            pair_control.network(request)
    execute.assert_not_called()
    manager._get_client.assert_not_called()
    assert (path.parent / "a.config.yaml").read_bytes() == before
    with writer():
        pass


@pytest.mark.parametrize("ha", [False, True])
@pytest.mark.parametrize("repair", [False, True])
@pytest.mark.parametrize("action", ["network-execute", "network-settle"])
def test_network_excludes_real_standalone_admission_through_publication(
    case, monkeypatch, ha, repair, action
):
    path, _, request, execute, manager = case(ha, resolved=True)
    target = path.parent / "a.config.yaml"
    observed = []

    def excluded():
        result = CliRunner().invoke(
            cli.app,
            ["apply", "-c", str(target), "--output-format", "json"]
            + (["--repair"] if repair else []),
        )
        assert result.exit_code == 1, result.output
        assert "deployment-writer-active" in result.output
        observed.append(True)
        # An unrelated gateway still admits a writer.
        with writer("b"):
            pass

    def effect(*args, **kwargs):
        excluded()
        kwargs["guard"]()
        return {"addresses": [[f"192.0.2.{20 + i}"] for i in range(2 if ha else 1)]}

    original = cli._update_external_ips_in_yaml

    def publish(*args, **kwargs):
        excluded()
        return original(*args, **kwargs)

    execute.side_effect = effect
    monkeypatch.setattr(cli, "_update_external_ips_in_yaml", publish)
    with pair_apply.writer(path) as fd:
        request.update(lock_fd=fd, action=action)
        pair_control.network(request)
    assert len(observed) == (2 if action == "network-execute" else 1)
    manager.close.assert_called_once()
    with writer():
        pass


def test_inspection_does_not_take_writer_lock(case, monkeypatch):
    path, _, request, execute, _ = case()
    inspect = Mock(return_value={"observed": True})
    monkeypatch.setattr(network_preparation, "inspect", inspect)
    request["action"] = "network-inspect"
    with writer():
        assert pair_control.network(request) == {"observed": True}
    inspect.assert_called_once()
    execute.assert_not_called()


@pytest.mark.parametrize("change", ["endpoint", "intent", "identity"])
def test_network_reloads_and_rebuilds_inputs_after_acquisition(case, monkeypatch, change):
    path, _, request, execute, _ = case()
    original = VMHAApplyLock.__enter__
    target = path.parent / "a.config.yaml"
    assigned = [["192.0.2.99"]]

    def acquire(lock):
        result = original(lock)
        config = yaml.safe_load(target.read_bytes())
        if change == "endpoint":
            config["gateway_group"]["external_ips"] = assigned
        elif change == "intent":
            config["connections"][0]["name"] = "changed"
        else:
            config["gateway_group"]["name"] = "different"
        target.write_text(yaml.safe_dump(config, sort_keys=False))
        return result

    monkeypatch.setattr(VMHAApplyLock, "__enter__", acquire)
    monkeypatch.setattr(
        ProvisioningJournal,
        "snapshot",
        lambda _: {
            "transaction": {"phase": "complete", "approval": request["approval"]},
            "bindings": {},
        },
    )
    verify = Mock(return_value=assigned)
    monkeypatch.setattr(network_preparation, "verify", verify)
    execute.return_value = {"addresses": assigned}
    with pair_apply.writer(path) as fd:
        request["lock_fd"] = fd
        if change == "endpoint":
            pair_control.network(request)
            verify.assert_called_once()
            assert pair_config.load(path)[1]["a"]["gateway_group"]["external_ips"] == assigned
        else:
            with pytest.raises(ValueError):
                pair_control.network(request)
            execute.assert_not_called()


def test_network_failure_releases_lock_and_is_not_misclassified(case):
    path, _, request, execute, manager = case()
    execute.side_effect = RuntimeError("fixture execution failed")
    with pair_apply.writer(path) as fd:
        request["lock_fd"] = fd
        with pytest.raises(RuntimeError, match="fixture execution failed"):
            pair_control.network(request)
    manager.close.assert_called_once()
    with writer():
        pass


@pytest.mark.parametrize("boundary", ["network", "binding"])
def test_lock_filesystem_failure_is_not_contention(case, monkeypatch, boundary):
    path, manifest, request, execute, _ = case()

    def fail(_):
        raise RuntimeError("runtime directory is not owner-controlled")

    monkeypatch.setattr(VMHAApplyLock, "__enter__", fail)
    with pair_apply.writer(path) as fd:
        request["lock_fd"] = fd
        with pytest.raises(RuntimeError, match="not owner-controlled"):
            if boundary == "network":
                pair_control.network(request)
            else:
                pair_orchestration.bind_endpoints(path, manifest)
    execute.assert_not_called()


def test_second_binding_lock_failure_releases_first_before_any_load_or_write(case, monkeypatch):
    path, manifest, *_ = case(resolved=True)
    before = {side: (path.parent / f"{side}.config.yaml").read_bytes() for side in ("a", "b")}
    # Deliberately reverse manifest insertion order; acquisition must still be sorted.
    manifest = deepcopy(manifest)
    manifest["deployments"] = dict(reversed(list(manifest["deployments"].items())))
    monkeypatch.setattr(pair_config, "load", lambda *_a, **_k: pytest.fail("loaded before locks"))
    acquired = []
    original = VMHAApplyLock.__enter__

    def acquire(lock):
        acquired.append(lock._identity["project_id"])
        return original(lock)

    with writer("b"):
        monkeypatch.setattr(VMHAApplyLock, "__enter__", acquire)
        with pytest.raises(RegionalFailure) as raised:
            pair_orchestration.bind_endpoints(path, manifest)
        assert raised.value.side == "b"
        assert raised.value.first.predicate == "deployment-writer-active"
        assert acquired == ["project-a", "project-b"]
        with writer("a"):
            pass
    assert before == {side: (path.parent / f"{side}.config.yaml").read_bytes() for side in before}


def test_binding_holds_both_locks_and_releases_on_partial_write_failure(case, monkeypatch):
    path, manifest, *_ = case(resolved=True)
    # Restore unresolved reciprocal values to exercise publication and recovery.
    for side, peer in (("a", "b"), ("b", "a")):
        target = path.parent / f"{side}.config.yaml"
        config = yaml.safe_load(target.read_bytes())
        for tunnel in config["connections"][0]["tunnels"]:
            tunnel["remote_public_ip"] = pair_config.endpoint(peer, 0)
        target.write_text(yaml.safe_dump(config, sort_keys=False))
    original = os.replace
    calls = []

    def replace(source, target):
        for side in ("a", "b"):
            with pytest.raises(VMHAApplyLockBusy), writer(side):
                pytest.fail("regional lock missing during binding")
        calls.append(target.name)
        if target.name == "b.config.yaml":
            raise OSError("fixture interrupted second publication")
        return original(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(pair_config.os, "replace", replace)
        with pytest.raises(OSError, match="second publication"):
            pair_orchestration.bind_endpoints(path, manifest)
    assert calls == ["a.config.yaml", "b.config.yaml"]
    for side in ("a", "b"):
        with writer(side):
            pass
    pair_orchestration.bind_endpoints(path, manifest)
    pair_config.load(path, resolved=True)


def test_coordinator_releases_binding_locks_before_deployment_children(case, monkeypatch):
    path, _, *_ = case(resolved=True)
    artifact = path.parent.parent / "candidate.whl"
    monkeypatch.setattr(pair_apply, "artifact", lambda: artifact)
    monkeypatch.setattr(
        pair_orchestration, "_network", lambda *args, **kwargs: {"plan": {"requests": []}}
    )
    monkeypatch.setattr(pair_orchestration, "review_table", lambda *args, **kwargs: None)
    plans = {
        side: {"planner": "ordinary-command", "kind": "unchanged", "digest": None}
        for side in pair_config.SIDES
    }
    monkeypatch.setattr(pair_orchestration, "deployment_plans", lambda *args: plans)
    launches = []

    def children(*args, **kwargs):
        assert kwargs["lock_fd"] is not None
        for side in pair_config.SIDES:
            with writer(side):
                launches.append(side)
        return {"phase": "complete"}

    monkeypatch.setattr(pair_apply, "apply", children)
    assert pair_orchestration.run(path) == {"phase": "complete"}
    assert launches == ["a", "b"]


def test_pair_binding_contention_keeps_regional_diagnostic_and_retry(case, monkeypatch):
    path, manifest, *_ = case(resolved=True)
    monkeypatch.setattr(
        pair_orchestration,
        "run",
        lambda *args, **kwargs: pair_orchestration.bind_endpoints(path, manifest),
    )
    with writer("b"):
        result = CliRunner().invoke(cli.app, ["pair", "apply", str(path)])
    assert result.exit_code == 1
    assert "deployment-writer-active" in result.output
    assert "Region b" in result.output
    assert "pair apply" in result.output and "resume_command" in result.output


def test_network_contention_is_preserved_by_control_protocol(case, monkeypatch, capsys):
    import io
    import json

    path, _, request, *_ = case()
    with pair_apply.writer(path) as fd, writer():
        request["lock_fd"] = fd
        monkeypatch.setattr(pair_control.sys, "stdin", io.StringIO(json.dumps(request)))
        with pytest.raises(SystemExit) as stopped:
            pair_control.main()
    assert stopped.value.code == 1
    output = json.loads(capsys.readouterr().out)
    assert output["recovery"]["reason_code"] == "deployment-writer-active"
