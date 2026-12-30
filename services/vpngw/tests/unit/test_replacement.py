import json
from copy import deepcopy
from dataclasses import replace

import pytest
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.compute.v1 import AttachedDiskSpec, ExistingDisk, Instance, InstanceSpec
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import replacement as workflow
from nebius_vpngw.nebius import observations
from nebius_vpngw.nebius.prepared import PreparedRequest, message


def plan():
    return workflow.Plan(
        project_id="project-test",
        gateway_name="gateway-test",
        operation_id="a" * 32,
        image_id="computeimage-test",
        desired={"platform": "cpu-d3", "disk_gb": 200},
        configuration_sha256="b" * 64,
        artifact_sha256="c" * 64,
        members=(
            workflow.Member(
                logical_name="gateway-test-0",
                compute_id="compute-old",
                physical_name="gateway-test-0",
                revision=1,
                disk_id="disk-attached",
                owned_disk=True,
                compute_sha256="d" * 64,
                authorization_sha256="e" * 64,
                configured_policy_sha256="f" * 64,
                security_groups=({"name": "eth0", "effective_ids": ["sg-customer"]},),
                public_allocations=("allocation-public",),
                primary_allocations=("allocation-private",),
                candidate_name="gateway-test-next",
                candidate_disk_name="gateway-test-next-boot",
            ),
        ),
        routes=(),
    )


class Ports:
    def __init__(self, fail=None):
        self.effects = []
        self.fail = fail
        self.settled = True

    def settle(self, journal):
        if not self.settled:
            raise RuntimeError("accepted operation is unresolved")

    def verify_authority(self, journal, *, step):
        assert journal.state["transaction"]["plan"]["members"][0]["compute_id"] == "compute-old"

    def execute(self, journal, *, step, effect_id):
        self.effects.append((step, effect_id))
        if self.fail == step:
            raise RuntimeError("interrupted")
        return {"verified_step": step}

    def verify(self, journal, *, step, result):
        assert result["verified_step"] == step

    def promote(self, journal, *, effect_id):
        self.effects.append(("promote", effect_id))

    def finish(self, journal):
        assert journal.state["transaction"]["member"] == len(
            journal.state["transaction"]["plan"]["members"]
        )


@pytest.mark.parametrize("boundary", workflow.STEPS)
def test_each_interrupted_phase_resumes_same_intent_without_retiring_early(tmp_path, boundary):
    desired = plan()
    ports = Ports(fail=boundary)
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        with pytest.raises(RuntimeError, match="interrupted"):
            workflow.run(journal, ports)
        assert journal.state["transaction"]["phase"] == "pending"
        assert journal.state["transaction"]["pending"] == boundary
        original_effect = ports.effects[-1]
    ports.fail = None
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        workflow.run(journal, ports)
        assert journal.state["transaction"]["phase"] == "complete"
        assert original_effect in ports.effects[:-1] or boundary == workflow.STEPS[-1]
        assert ports.effects.count(original_effect) == 2
    effects = [item[0] for item in ports.effects]
    assert effects.index("retire") > effects.index("verify-serving")


def test_unsettled_operation_blocks_every_later_effect(tmp_path):
    desired = plan()
    ports = Ports()
    ports.settled = False
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        with pytest.raises(RuntimeError, match="unresolved"):
            workflow.run(journal, ports)
    assert ports.effects == []


def test_bundle_is_private_scoped_and_rejects_secrets(tmp_path):
    desired = plan()
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "source"
    ) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        bundle = journal.bundle
        assert bundle.stat().st_mode & 0o777 == 0o600
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "destination"
    ) as journal:
        journal.import_bundle(bundle)
        assert journal.state["transaction"]["plan"]["operation_id"] == desired.operation_id
    with (
        workflow.Journal(
            desired.project_id, "different-gateway", root=tmp_path / "foreign"
        ) as journal,
        pytest.raises(ValueError, match="different deployment"),
    ):
        journal.import_bundle(bundle)
    with pytest.raises(ValueError, match="metadata"):
        replace(desired, desired={"private_key": "forbidden"}).mapping()


def test_external_bundle_resumes_newer_canonical_progress_without_republishing(tmp_path):
    desired = plan()
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "source"
    ) as source:
        source.start(desired, workflow.digest(desired.mapping()))
        bundle = source.bundle
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "local"
    ) as local:
        local.import_bundle(bundle)
        before = local.path.read_bytes()
        local.import_bundle(bundle)
        assert local.path.read_bytes() == before
        ports = Ports(fail="transfer")
        with pytest.raises(RuntimeError, match="interrupted"):
            workflow.run(local, ports)
        before = local.path.read_bytes()
        admitted = []
        local.import_bundle(bundle, admit=lambda state: admitted.append(deepcopy(state)))
        assert admitted == [local.state]
        assert local.path.read_bytes() == before
        ports.fail = None
        workflow.run(local, ports)
        assert [step for step, _ in ports.effects].count("prepare") == 1
        before = local.path.read_bytes()
        local.import_bundle(bundle)
        workflow.run(local, ports)
        assert local.path.read_bytes() == before


@pytest.mark.parametrize("conflict", ["different-operation", "changed-result", "changed-receipt"])
def test_import_cannot_replace_completed_history_with_conflicting_higher_revision(
    tmp_path, conflict
):
    desired = plan()
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "local"
    ) as local:
        local.start(desired, workflow.digest(desired.mapping()))
        local.state["transaction"]["operations"]["effect"] = {
            "status": "settled",
            "cloud_operation_id": "operation-one",
            "resource_id": "resource-one",
        }
        workflow.run(local, Ports())
        before = local.path.read_bytes()
        candidate = deepcopy(local.state)
        candidate["revision"] += 100
        tx = candidate["transaction"]
        if conflict == "different-operation":
            tx["plan"]["operation_id"] = "9" * 32
            tx["approval"] = workflow.digest(tx["plan"])
        elif conflict == "changed-result":
            tx["results"]["0:prepare"] = {"verified_step": "foreign"}
        else:
            tx["operations"]["effect"]["cloud_operation_id"] = "operation-foreign"
        bundle = tmp_path / "external.json"
        bundle.write_text(json.dumps(candidate))
        bundle.chmod(0o600)
        with pytest.raises(RuntimeError, match="differs|conflict"):
            local.import_bundle(bundle)
        assert local.path.read_bytes() == before


def test_newer_same_operation_bundle_preserves_prior_history(tmp_path):
    desired = plan()
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "source"
    ) as source:
        source.start(desired, workflow.digest(desired.mapping()))
        with workflow.Journal(
            desired.project_id, desired.gateway_name, root=tmp_path / "local"
        ) as local:
            local.import_bundle(source.bundle)
            before = local.path.read_bytes()
            workflow.run(source, Ports())
            local.import_bundle(source.bundle)
            assert local.state["transaction"] == source.state["transaction"]
            assert [p.read_bytes() for p in (local.root / "history").glob("*.json")] == [before]


@pytest.mark.parametrize("after_exchange", [False, True])
def test_newer_bundle_interrupted_publication_keeps_local_revision_sequence(
    tmp_path, monkeypatch, after_exchange
):
    from nebius_vpngw.deploy import operator_guest

    desired = plan()
    source = workflow.Journal(desired.project_id, desired.gateway_name, root=tmp_path / "source")
    destination = workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "local"
    )
    exchange = operator_guest._exchange
    with source, destination:
        source.start(desired, workflow.digest(desired.mapping()))
        destination.import_bundle(source.bundle)
        previous_revision = destination.state["revision"]
        workflow.run(source, Ports())

        def interrupted(before, after):
            if after == destination.path:
                if after_exchange:
                    exchange(before, after)
                raise OSError("publication interrupted")
            return exchange(before, after)

        monkeypatch.setattr(operator_guest, "_exchange", interrupted)
        with pytest.raises(OSError, match="publication interrupted"):
            destination.import_bundle(source.bundle)
    monkeypatch.setattr(operator_guest, "_exchange", exchange)
    with destination:
        assert destination.state["revision"] == previous_revision + 1
        assert destination.state["transaction"] == source.state["transaction"]


def test_different_approval_cannot_replace_pending_work(tmp_path):
    desired = plan()
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        changed = replace(desired, image_id="computeimage-different")
        with pytest.raises(RuntimeError, match="different replacement"):
            journal.start(changed, workflow.digest(changed.mapping()))


@pytest.mark.parametrize("after_exchange", [False, True])
def test_checkpoint_crash_recovers_the_same_portable_receipt(tmp_path, monkeypatch, after_exchange):
    from nebius_vpngw.deploy import operator_guest

    desired = plan()
    directory = tmp_path / "state"
    exchange = operator_guest._exchange

    class ProcessDied(BaseException):
        pass

    with workflow.Journal(desired.project_id, desired.gateway_name, root=directory) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        assert journal.path == journal.bundle

        def interrupted(source, destination):
            if after_exchange:
                exchange(source, destination)
            raise ProcessDied()

        monkeypatch.setattr(operator_guest, "_exchange", interrupted)
        journal.state["transaction"]["results"]["receipt"] = {
            "cloud_operation_id": "operation-accepted"
        }
        with pytest.raises(ProcessDied):
            journal.save()
    monkeypatch.setattr(operator_guest, "_exchange", exchange)
    with workflow.Journal(desired.project_id, desired.gateway_name, root=directory) as journal:
        assert journal.state["transaction"]["results"]["receipt"] == {
            "cloud_operation_id": "operation-accepted"
        }
        assert not (directory / ".recovery.json.vpngw-recovery").exists()


def test_replacement_rejects_group_readable_canonical_state(tmp_path):
    desired = plan()
    directory = tmp_path / "state"
    with workflow.Journal(desired.project_id, desired.gateway_name, root=directory) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        journal.path.chmod(0o640)
    with (
        pytest.raises(ValueError, match="private"),
        workflow.Journal(desired.project_id, desired.gateway_name, root=directory),
    ):
        pass


def test_cloud_receipt_survives_timeout_and_settles_without_resubmission(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nebius.api.nebius.compute.v1 import StopInstanceRequest
    from tests.sdk_boundary import serve

    from nebius_vpngw.deploy import replacement_routes
    from nebius_vpngw.deploy.replacement_cloud import Cloud

    monkeypatch.setattr(replacement_routes, "admit_submission", lambda *_: None)
    desired = plan()
    events = []
    failed = [True]

    class Operation:
        id = "operation-test"
        resource_id = "compute-old"

        def sync_wait(self, **kwargs):
            if failed[0]:
                raise TimeoutError("accepted but unconfirmed")

        def done(self):
            return True

        def successful(self):
            return True

    def submit(request, **kwargs):
        events.append(("submit", request.id, kwargs["metadata"]))
        return SimpleNamespace(wait=lambda: Operation())

    def lookup(request, **kwargs):
        events.append(("lookup", request.id))
        return SimpleNamespace(wait=lambda: Operation())

    serve(monkeypatch, submit, operation_get=lookup)
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        from nebius_vpngw.deploy import replacement_routes

        monkeypatch.setattr(replacement_routes, "candidate_primary", lambda *_: "primary")
        journal.start(desired, workflow.digest(desired.mapping()))
        bundle = tmp_path / "before-accepted-effect.json"
        bundle.write_bytes(journal.path.read_bytes())
        bundle.chmod(0o600)
        with pytest.raises(TimeoutError):
            Cloud(cloud_client(), journal).mutate(
                "stop-old", PreparedRequest(StopInstanceRequest(id="compute-old"))
            )
        assert (
            next(iter(journal.state["transaction"]["operations"].values()))["status"] == "accepted"
        )
    failed[0] = False
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        checkpoint = journal.path.read_bytes()
        journal.import_bundle(bundle)
        assert journal.path.read_bytes() == checkpoint
        cloud = Cloud(cloud_client(), journal)
        cloud.settle()
        original = PreparedRequest(StopInstanceRequest(id="compute-old"))
        assert cloud.mutate("stop-old", original) == "compute-old"
        with pytest.raises(RuntimeError, match="request changed"):
            cloud.mutate("stop-old", PreparedRequest(StopInstanceRequest(id="compute-foreign")))
    assert [event[0] for event in events] == ["submit", "lookup"]


@pytest.mark.parametrize("drift", [False, True])
def test_candidate_preserves_implicit_default_without_pinning_it(tmp_path, monkeypatch, drift):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from nebius.api.nebius.vpc import v1 as vpc

    from nebius_vpngw.deploy.replacement_cloud import Cloud

    desired = plan()
    groups = [
        {
            "name": "eth0",
            "subnet_id": "subnet-captured",
            "network_id": "network-captured",
            "explicit_ids": [],
            "effective_ids": ["sg-original-default"],
        }
    ]
    requests = []
    subnet = observed.subnet_message(id="subnet-captured", network_id="network-captured")
    default = observed.security_group_message(
        id="sg-new-default" if drift else "sg-original-default",
        network_id="network-captured",
        default=True,
    )
    groups_api = SimpleNamespace(
        get=lambda request, **kwargs: SimpleNamespace(wait=lambda: default),
        list_by_network=lambda request, **kwargs: SimpleNamespace(
            wait=lambda: SimpleNamespace(items=[default], next_page_token="")
        ),
    )
    monkeypatch.setattr(vpc, "SecurityGroupServiceClient", lambda sdk: groups_api)
    monkeypatch.setattr(
        vpc,
        "SubnetServiceClient",
        lambda sdk: SimpleNamespace(
            get=lambda request, **kwargs: SimpleNamespace(wait=lambda: subnet)
        ),
    )
    with workflow.Journal(
        desired.project_id, desired.gateway_name, root=tmp_path / "state"
    ) as journal:
        journal.start(desired, workflow.digest(desired.mapping()))
        cloud = Cloud(cloud_client(), journal)

        def mutate(label, request):
            requests.append(request)
            return "compute-candidate"

        monkeypatch.setattr(cloud, "mutate", mutate)
        monkeypatch.setattr(
            cloud,
            "get_instance",
            lambda _, **__: observations.instance(
                Instance(
                    metadata=ResourceMetadata(
                        id="compute-candidate",
                        labels=cloud.labels("gateway-test-0", "candidate"),
                    ),
                    spec=InstanceSpec(
                        boot_disk=AttachedDiskSpec(existing_disk=ExistingDisk(id="disk-candidate")),
                        network_interfaces=message(requests[-1]).spec.network_interfaces,
                    ),
                )
            ),
        )
        with (
            pytest.raises(RuntimeError, match="Security Groups differ") if drift else nullcontext()
        ):
            identifier = cloud.create_candidate(
                name="gateway-next",
                logical="gateway-test-0",
                disk_id="disk-candidate",
                public_allocation="allocation-temp",
                private_allocation="allocation-primary",
                desired={"platform": "cpu-d3", "preset": "4vcpu-16gb"},
                security_groups=groups,
                cloud_init="#cloud-config\n",
            )
            assert identifier == "compute-candidate"
    assert len(requests) == 1
    nic = message(requests[0]).spec.network_interfaces[0]
    assert nic.subnet_id == "subnet-captured"
    assert [group.id for group in nic.security_groups] == []
    assert nic.public_ip_address.allocation_id == "allocation-temp"
    assert nic.ip_address.allocation_id == "allocation-primary"
