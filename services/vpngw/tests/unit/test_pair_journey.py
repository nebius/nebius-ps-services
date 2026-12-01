"""Two-command local qualification with real regional processes and simulated cloud IO."""

import json
import sys

import pytest
from tests.unit.test_pair_apply import CHILD, prepared_pair
from tests.unit.test_pair_wizard import answers
from typer.testing import CliRunner

from nebius_vpngw import pair_apply, pair_config, pair_worker
from nebius_vpngw import pair_orchestration as flow
from nebius_vpngw.cli import app
from nebius_vpngw.deploy.recovery import RegionalFailure

CONTROL = r"""
import hashlib,json,os,sys
from pathlib import Path
import yaml
from nebius_vpngw import pair_config
from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy.provisioning_plan import Request
from nebius_vpngw.deploy.provisioning_network import create_table
if os.environ.get('VPNGW_PAIR_CONTROL'):
 request=json.load(sys.stdin)
 path=Path(request['manifest'])
 manifest,configs=pair_config.load(path)
 side=request['side'];config=configs[side]
 if request['profile']:
  assert os.environ.get('NEBIUS_PROFILE')==request['profile'] and 'NEBIUS_IAM_TOKEN' not in os.environ
 ips=config['gateway_group']['external_ips']
 if request['action']=='network-inspect':
  planned=[] if ips else [Request.freeze('table',create_table(config['project_id'],'gateway-table','network-fixture')).mapping()]
  result={'planner':'network-preparation','kind':'network','profile':request['profile'],'subnet':'subnet-fixture',
   'endpoints':[{'member':i,'allocation':'fixture-'+str(i),'address':None,'attachment':None} for i in range(config['gateway_group']['instance_count'])],
   'plan':{'project_id':config['project_id'],'gateway_name':config['gateway_group']['name'],
   'configuration_sha256':digest(config),'artifact_sha256':request['artifact'], 'requests':planned,'observed':{},'inventories':[],'bootstraps':{}}}
 else:
  os.fstat(request['lock_fd'])
  assert digest(request['review'])==request['approval']
  ips=[[f"192.0.{2 if side=='a' else 3}.{10+i}"] for i in range(config['gateway_group']['instance_count'])]
  config['gateway_group']['external_ips']=ips
  (path.parent/f'{side}.config.yaml').write_text(yaml.safe_dump(config,sort_keys=False))
  result={'addresses':ips,'receipt':{'plan':request['approval']}}
 print(json.dumps({'result':result}));raise SystemExit(0)
if '--dry-run' in sys.argv:
 path=Path(sys.argv[sys.argv.index('--local-config-file')+1])
 config=yaml.safe_load(path.read_text());side=path.name[0]
 ha=config['gateway_group']['instance_count']==2
 artifact=hashlib.sha256(Path(os.environ['VPNGW_AGENT_WHEEL']).read_bytes()).hexdigest()
 approval=digest([config,artifact])
 planner='ha-convergence' if ha else 'ordinary-command'
 if ha:
  plan={'approval':{'kind':'apply-convergence','digest':approval,'effects':['managed credentials (project editor)','deploy HA and workload routes'],'artifact_sha256':artifact},'impact':{'summary':'Create two VMs'}}
 else:
  plan={'project_id':config['project_id'],'gateway_name':config['gateway_group']['name'],'configuration_sha256':digest(config),'artifact_sha256':artifact,
  'effects':[{'key':'provisioning','owner':'ordinary-provisioning','action':'create','targets':[config['gateway_group']['name']+'-0'],'request_sha256':'a'*64,'observation_sha256':'b'*64,'disruptive':True,'requires':[]}]}
 print(json.dumps({'outcome':'blocked','approval':approval,'review':{'planner':planner,'kind':'apply-convergence' if ha else 'disruption','digest':approval,'plan':plan}}));raise SystemExit(0)
"""


@pytest.fixture
def process_boundary(tmp_path, monkeypatch):
    artifact = tmp_path / "candidate.whl"
    artifact.write_bytes(b"local qualification artifact" * 3000)
    monkeypatch.setattr(pair_apply, "artifact", lambda: artifact)
    # Existing worker validates exact config/profile/artifact and participates in real barriers.
    code = CONTROL + "\n" + CHILD
    monkeypatch.setattr(pair_apply, "command", lambda: [sys.executable, "-c", code])
    monkeypatch.setenv("NEBIUS_IAM_TOKEN", "inherited-fixture-token")
    return artifact


@pytest.mark.parametrize(
    "a,b", [("single", "single"), ("single", "ha"), ("ha", "single"), ("ha", "ha")]
)
@pytest.mark.parametrize("mode", ["bgp", "static"])
def test_two_commands_all_topologies_and_modes(tmp_path, monkeypatch, process_boundary, a, b, mode):
    monkeypatch.chdir(tmp_path)
    first = CliRunner().invoke(
        app,
        [
            "pair",
            "create-config",
            "--name",
            "regional",
            "--interactive",
            "--profile-a",
            "profile-a",
            "--profile-b",
            "profile-b",
        ],
        input=answers(a, b, mode),
    )
    assert first.exit_code == 0, first.output
    path = tmp_path / "regional/pair.json"
    assignments = (path.parent / pair_config.ASSIGNMENTS).read_bytes()
    second = CliRunner().invoke(app, ["pair", "apply", str(path)], input="yes\nyes\n")
    assert second.exit_code == 0, second.output
    state = json.loads((path.parent / ".pair-apply.json").read_text())
    assert state["phase"] == "complete"
    assert all(c["readiness"]["connection"] == "ready" for c in state["children"].values())
    assert "Workload traffic: not tested" in second.output
    assert (
        "Network preparation review" in second.output
        and "Regional deployment review" in second.output
    )
    assert (path.parent / pair_config.ASSIGNMENTS).read_bytes() == assignments
    pair_config.load(path, resolved=True)
    for side in pair_config.SIDES:
        request = json.loads(
            (path.parent / ".pair-runs" / state["run"] / (side + ".request.json")).read_text()
        )
        flag = pair_worker.approval_arguments(request["approval"])[0]
        assert flag == (
            "--approve" if (a if side == "a" else b) == "ha" else "--approve-disruption"
        )


@pytest.mark.parametrize(
    "responses,phase", [("no\n", "network"), ("yes\nno\n", "deployment"), ("", "network")]
)
def test_cancel_either_review_has_no_later_effects(
    tmp_path, monkeypatch, process_boundary, responses, phase
):
    monkeypatch.chdir(tmp_path)
    CliRunner().invoke(
        app, ["pair", "create-config", "--name", "regional", "--interactive"], input=answers()
    )
    path = tmp_path / "regional/pair.json"
    result = CliRunner().invoke(app, ["pair", "apply", str(path)], input=responses)
    assert result.exit_code == 0, result.output
    assert "cancelled" in result.output and not (path.parent / ".pair-apply.json").exists()
    _, configs = pair_config.load(path)
    assert bool(configs["a"]["gateway_group"]["external_ips"]) == (phase == "deployment")


def test_partial_completion_resumes_exact_remaining_approval_without_confirmation(
    tmp_path, monkeypatch, process_boundary
):
    path = prepared_pair(tmp_path, False, True)
    original = pair_apply.apply
    executions = []

    def fail_once(path, **options):
        executions.append(options["approvals"])
        raise RegionalFailure("b")

    monkeypatch.setattr(pair_apply, "apply", fail_once)
    with pytest.raises(RegionalFailure), monkeypatch.context() as m:
        m.setattr(flow, "_confirm", lambda _: True)
        flow.run(path)
    original_plans = flow.deployment_plans

    def observe(*args):
        plans = original_plans(*args)
        plans["a"]["digest"] = None  # independently verified unchanged in production adapter
        return plans

    monkeypatch.setattr(flow, "deployment_plans", observe)
    monkeypatch.setattr(
        flow, "_confirm", lambda _: pytest.fail("unchanged resume asked for approval")
    )
    monkeypatch.setattr(pair_apply, "apply", original)
    result = flow.run(path)
    assert result["phase"] == "complete"
    request = json.loads(
        (path.parent / ".pair-runs" / result["run"] / "b.request.json").read_text()
    )
    assert request["approval"] == executions[0]["b"]


def test_changed_approval_is_reviewed_in_same_invocation(tmp_path, monkeypatch, process_boundary):
    path = prepared_pair(tmp_path, False, False)
    original = flow.deployment_plans
    seen = []
    count = 0

    def execute(path, **kwargs):
        nonlocal count
        count += 1
        if count == 1:
            raise RegionalFailure("a")
        return {"phase": "complete", "children": {}}

    def plans(*args):
        result = original(*args)
        if count:
            result["a"]["digest"] = "d" * 64
        return result

    monkeypatch.setattr(pair_apply, "apply", execute)
    monkeypatch.setattr(flow, "deployment_plans", plans)
    monkeypatch.setattr(flow, "_confirm", lambda label: seen.append(label) or True)
    assert flow.run(path)["phase"] == "complete"
    assert len(seen) == 2


@pytest.mark.parametrize(
    "approval,flag",
    [
        (
            {"planner": "ha-convergence", "kind": "apply-convergence", "digest": "a" * 64},
            "--approve",
        ),
        (
            {"planner": "ordinary-command", "kind": "disruption", "digest": "a" * 64},
            "--approve-disruption",
        ),
    ],
)
def test_approvals_dispatch_to_the_originating_owner(approval, flag):
    assert pair_worker.approval_arguments(approval) == [flag, "a" * 64]
    with pytest.raises(ValueError):
        pair_worker.approval_arguments({**approval, "planner": "foreign"})


def test_large_review_record_resumes_without_private_key_size_limit(
    tmp_path, monkeypatch, process_boundary
):
    path = prepared_pair(tmp_path, False, False)
    # Repeat large observational inventories without injecting any new effect.
    original = flow.deployment_plans

    def plans(*args):
        reviews = original(*args)
        for review in reviews.values():
            review["plan"]["inspection_fixture"] = "x" * 40000
        return reviews

    monkeypatch.setattr(flow, "deployment_plans", plans)
    monkeypatch.setattr(flow, "_confirm", lambda _: True)
    monkeypatch.setattr(pair_apply, "apply", lambda *a, **kw: {"phase": "complete", "children": {}})
    assert flow.run(path)["phase"] == "complete"
    assert (path.parent / ".pair-orchestration.json").stat().st_size > 65536
    assert flow.run(path)["phase"] == "complete"


def test_one_sided_network_failure_resumes_same_approval_and_preserves_secrets(
    tmp_path, monkeypatch, process_boundary
):
    from tests.unit.test_pair_config import seed

    path = pair_config.create(
        tmp_path / "private", "regional", seed("a", False), seed("b", True), mode="static"
    )
    secrets = (path.parent / pair_config.ASSIGNMENTS).read_bytes()
    original = flow._network
    confirmations, failed_approvals, executed_approvals = [], [], []

    def network(value, configs, path, side, artifact, action, lock_fd=None, record=None):
        if action == "network-execute" and side == "b" and not failed_approvals:
            failed_approvals.append(record["approval"])
            raise RuntimeError("fixture one-sided network failure")
        if action == "network-execute" and side == "b":
            executed_approvals.append(record["approval"])
        return original(value, configs, path, side, artifact, action, lock_fd, record)

    monkeypatch.setattr(flow, "_network", network)
    monkeypatch.setattr(flow, "_confirm", lambda label: confirmations.append(label) or True)
    with pytest.raises(RuntimeError, match="one-sided"):
        flow.run(path)
    _, configs = pair_config.load(path)
    assert configs["a"]["gateway_group"]["external_ips"]
    assert not configs["b"]["gateway_group"]["external_ips"]
    assert configs["a"]["connections"][0]["tunnels"][0]["remote_public_ip"] == pair_config.endpoint(
        "b", 0
    )
    assert flow.run(path)["phase"] == "complete"
    assert executed_approvals[0] == failed_approvals[0]
    assert len(confirmations) == 2  # one original network review and one deployment review
    assert (path.parent / pair_config.ASSIGNMENTS).read_bytes() == secrets


def test_orchestration_rejects_concurrent_writer_before_artifact_or_inspection(
    tmp_path, monkeypatch
):
    path = prepared_pair(tmp_path, False, False)
    monkeypatch.setattr(pair_apply, "artifact", lambda: pytest.fail("writer was not excluded"))
    with pair_apply.writer(path), pytest.raises(RuntimeError, match="still running"):
        flow.run(path)
