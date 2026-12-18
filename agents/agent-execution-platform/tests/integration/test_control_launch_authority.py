"""Real original connection/current signed pack; controlled peers are not authority.

Custodian leaves, pre-existing ServiceAccount and the unexecuted probe artifact
are explicitly synthetic setup before observation. Actual product initialization,
desired import, signature/review checks, TLS reads and cleanup remain unchanged.
Run with --assert=plain: protected snapshots stay in memory, never assertion logs.
"""

import asyncio
import base64
import copy
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from aep_deployment.control_selection import compile_control_selection
from tests.fixtures import product_preview_originals, reviewed_installation_originals
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.installation_target import protected
from tests.integration import test_configuration_database as database_tests
from tests.integration.test_configuration_database import opened, provision, quiet
from tests.integration.test_configuration_import import desired_state
from tests.integration.test_original_journal_observation import snapshot
from tests.unit.test_configuration_model_control import template
from tests.unit.test_control_launch_intent import documents, graph

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import control_launch_authority as product
from ai_support.deployment_control.configuration_inputs import LOADER_BYTES, LOADER_PUBLIC
from ai_support.deployment_control.control_launch_intent import ControlLaunchIntent, digest
from ai_support.deployment_control.coordination import coordination
from ai_support.deployment_control.installation_originals import review_installation_originals

pytestmark = pytest.mark.local_network
connections = database_tests.connections
current_package_resources = database_tests.current_package_resources
objects = database_tests.objects
package_resources = database_tests.package_resources
verifier = database_tests.verifier
PROBE = "aep.model-probe-template.v1"
database_trial = database_tests.trial


@pytest.fixture
def probe_declaration(monkeypatch):
    """Extend only the synthetic producer before all original signing/verification."""
    original = product_preview_originals.install_contents
    produce = product_preview_originals.produce

    def declared(registry, manifest):
        contents = original(registry, manifest)
        raw = canonical_json(template())
        row = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-policy")
        )
        row.update(artifact_id=PROBE, version="0.0.99", digest=digest(raw))
        manifest["artifacts"].append(row)
        return {**contents, PROBE: raw}

    def produced(*args, **kwargs):
        result = produce(*args, **kwargs)
        # The probe is a signed release payload, not a model-wire artifact.
        # Actual complete verification consumes the resulting closed model subset.
        original_inputs = replace(
            result.original,
            artifact_bytes_by_id=tuple(
                (key, raw) for key, raw in result.original.artifact_bytes_by_id if key != PROBE
            ),
        )
        return replace(result, original=original_inputs)

    monkeypatch.setattr(product_preview_originals, "install_contents", declared)
    monkeypatch.setattr(reviewed_installation_originals, "produce", produced)


@pytest.fixture
def trial(probe_declaration, request):
    return request.getfixturevalue("database_trial")


async def import_current(trial, root, connections, peer):
    async with opened(trial, root, connections) as (owner, values):
        path = peer.intent_file(values["private_directory"])
        async with coordination(trial.journal.target.runtime, path) as coordinator:
            await coordinator.acquire()
            result = await owner.import_configuration(**peer.arguments(coordinator))
            await coordinator.release()
            return result


def launch_inputs(trial, root, imported):
    """Fixture declarations bind independently produced originals and actual SQL."""
    protected(
        root / "recovery.json",
        canonical_json(dict(recovery_generation=trial.journal.scope.recovery_generation)),
    )
    original = trial.journal.original
    plan = strict_json(original.raw_plan)
    step = next(row for row in plan["steps"] if row["unit_id"] == "protected-control")
    profile = strict_json(original.raw_payload)
    profile["spec"].update(
        configuration_digest=digest(original.raw_payload),
        release_manifest_digest=digest(original.raw_manifest),
    )
    selected = strict_json(
        compile_control_selection(
            profile_bytes=canonical_json(profile),
            release_manifest_bytes=original.raw_manifest,
            plan_bytes=original.raw_plan,
            step_id=step["step_id"],
        ).canonical_bytes
    )
    selection = replace(
        trial.journal.selection, release_instance_id=selected["selection"]["release_instance_id"]
    )
    values = strict_json(dict(selection.values_by_release)[selection.release_instance_id])
    workload = next(row for row in values["workloads"] if row["workload_id"] == "protected-control")
    value, _, _, _ = documents()
    birth = trial.journal.authority
    value["parent"] = dict(
        original_authority_sha256=digest(canonical_json(birth)),
        installation_locator_sha256=digest((root / "journal-installation.json").read_bytes()),
        installation_id=birth["intent"]["installation_id"],
        installation_operation_id=birth["intent"]["operation_id"],
    )
    value["scope"] = {key: birth["intent"][key] for key in ("deployment_id", "environment_id")}
    head = desired_state(trial)["heads"][0]
    value["current"] = dict(
        head_revision=head[0],
        desired_generation=head[1],
        import_sha256=imported.digest,
        configuration_sha256=imported.record["desired_revision"]["configuration_digest"],
        profile_sha256=imported.record["profile_sha256"],
        release_manifest_sha256=imported.record["release_manifest_digest"],
        plan_sha256=digest(original.raw_plan),
        recovery_generation=head[4],
    )
    now = datetime.now(UTC).replace(microsecond=0)
    value["attempt"] = {key: selected["selection"][key] for key in ("operation_id", "attempt_id")}
    value["attempt"].update(
        created_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        expires_at=(now + timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    delivery = value["delivery"]
    delivery.update(
        {
            key: selected["selection"][key]
            for key in (
                "release_instance_id",
                "step_id",
                "namespace",
                "release_name",
                "owner_id",
                "cluster_binding",
            )
        }
    )
    delivery.update(
        chart_sha256=selected["delivery"]["chart_digest"],
        chart_archive_sha256=selected["delivery"]["chart_archive_digest"],
        values_sha256=selected["delivery"]["values_digest"],
        image=selected["image"]["reference"],
    )
    delivery["owner"].update(
        delivery_owner_ref=selected["delivery"]["owner_ref"],
        storage_namespace=delivery["namespace"],
    )
    name = workload["object_name"]
    delivery["planned"] = dict(
        job_name=name, launch_secret_name=name + "-launch", guard_name=name + "-guard"
    )
    account = dict(
        name=workload["runtime"]["service_account_name"], uid="33333333-3333-4333-8333-333333333333"
    )
    value["target"] = {**copy.deepcopy(birth["target"]), "service_account": account}
    peer = trial.journal.target
    peer.objects[
        f"/api/v1/namespaces/{peer.runtime.namespace}/serviceaccounts/{account['name']}"
    ] = dict(
        apiVersion="v1",
        kind="ServiceAccount",
        metadata={
            **account,
            "namespace": peer.runtime.namespace,
            "resourceVersion": "launch-account-original",
        },
    )
    value["serving"]["database_target"] = copy.deepcopy(trial.authority["target"])
    value["serving"]["recovery_file_sha256"] = digest((root / "recovery.json").read_bytes())
    value["serving"]["probe"]["template_sha256"] = next(
        row["digest"]
        for row in strict_json(original.raw_manifest)["artifacts"]
        if row["artifact_id"] == PROBE
    )
    for purpose, role in (
        ("application-runtime-password", "runtime"),
        ("application-control-password", "migration"),
    ):
        value["serving"]["materials"][purpose]["binding_ref"] = trial.binding[role + "_secret_ref"]
    save_launch(root, value)
    return value, selection


def save_launch(root, value):
    _, platform, policy_input, policy_bundle = graph(value)
    for name, raw in (
        ("control-launch-intent.json", canonical_json(value)),
        ("control-launch-platform-original.json", canonical_json(platform)),
        ("control-launch-policy-input.json", policy_input),
        ("control-launch-policy-bundle.json", policy_bundle),
    ):
        protected(root / name, raw)
    ControlLaunchIntent(canonical_json(value))


async def observe(trial, root, connections, selection, **changes):
    values = trial.arguments(root, expires_at=datetime.now(UTC) + timedelta(seconds=60))
    assert values.pop("domain") == "application_db"
    values.update(
        current_inputs=trial.journal.original,
        current_selection=selection,
        current_review=trial.journal.review_inputs,
    )
    values.update(changes)
    connections.trial = trial
    start = len(connections)
    try:
        try:
            async with product.borrow_original_control_launch(**values) as wrapper:
                result = wrapper.observation
                assert result.record["qualified_for_launch"] is False
                assert result.record["qualified_for_runtime"] is False
            with pytest.raises(ValueError):
                _ = wrapper.observation
            return result
        finally:
            quiet(
                trial,
                connections[start:],
                [connections.identities[id(owner)] for owner in connections[start:]],
                values,
            )
            assert all(owner not in product._ORIGINALS for owner in connections[start:])
    finally:
        for owner in connections[start:]:
            assert await owner.close()
        assert values["witness"].close()


def test_real_current_original_observation_is_inert_and_owner_expires(
    trial, connections, monkeypatch
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    imported = asyncio.run(import_current(trial, root, connections, peer))
    value, selection = launch_inputs(trial, root, imported)
    before = snapshot(trial, root)
    offset = len(trial.journal.target.calls)
    result = asyncio.run(observe(trial, root, connections, selection))
    assert result.record["intent_sha256"] == digest(canonical_json(value))
    assert result.record["current"] == value["current"]
    assert (
        result.record["helm_storage_name"]
        == "sh.helm.release.v1." + value["delivery"]["release_name"] + ".v1"
    )
    assert snapshot(trial, root) == before
    calls = trial.journal.target.calls[offset:]
    assert calls and all(
        row["method"] == "GET" and row["authenticated"] and row["current"] for row in calls
    )
    account_path = f"/api/v1/namespaces/{trial.journal.target.runtime.namespace}/serviceaccounts/{value['target']['service_account']['name']}"
    assert sum(row["path"] == account_path for row in calls) == 2
    assert not product._ORIGINALS


def test_actual_original_registration_and_public_refusals_preserve_database(trial, connections):
    """Real birth/SQL custody only; this does not supply the missing current import."""
    root = provision(trial)
    before = snapshot(trial, root)

    async def run():
        async with opened(trial, root, connections) as (owner, _):
            assert product._entry(owner).connection is owner._opened_connection
            forged = object.__new__(type(owner))
            forged.__dict__.update(owner.__dict__)
            with pytest.raises(ValueError):
                await forged.observe_control_launch_intent(
                    current_inputs=None, current_selection=None, current_review=None, verifier=None
                )

            def foreign():
                async def call():
                    with pytest.raises(ValueError):
                        await owner.observe_control_launch_intent(
                            current_inputs=None,
                            current_selection=None,
                            current_review=None,
                            verifier=None,
                        )

                asyncio.run(call())

            await asyncio.to_thread(foreign)
            assert product._entry(owner)
            # Fixed originals are absent: even a genuine original owner cannot
            # interpret missing custodian input as an authorized launch.
            with pytest.raises(ValueError):
                await owner.observe_control_launch_intent(
                    current_inputs=trial.journal.original,
                    current_selection=trial.journal.selection,
                    current_review=trial.journal.review_inputs,
                    verifier=trial.journal.verifier,
                )
        assert owner not in product._ORIGINALS
        with pytest.raises(ValueError):
            product._entry(owner)

    asyncio.run(run())
    assert snapshot(trial, root) == before and not product._ORIGINALS


def test_actual_signed_current_pack_join_with_synthetic_retained_record(
    probe_declaration, package_resources, verifier, monkeypatch, record_property
):
    """Real signature/TLS/current-plan verification; the retained record is inert.

    No database, import receipt, original owner, current enrollment or launch
    authorization is created. This isolates composition from the M71 prerequisite.
    """
    controls = []
    with (
        reviewed_installation_originals.owned_directory() as directory,
        reviewed_installation_originals.observed_children(monkeypatch),
    ):
        peer = reviewed_installation_originals.ReviewedOriginals(directory)
        try:
            original = peer.original
            profile = strict_json(original.raw_payload)
            profile["spec"].update(
                configuration_digest=digest(original.raw_payload),
                release_manifest_digest=digest(original.raw_manifest),
            )
            plan = strict_json(original.raw_plan)
            step = next(row for row in plan["steps"] if row["unit_id"] == "protected-control")
            selected = strict_json(
                compile_control_selection(
                    profile_bytes=canonical_json(profile),
                    release_manifest_bytes=original.raw_manifest,
                    plan_bytes=original.raw_plan,
                    step_id=step["step_id"],
                ).canonical_bytes
            )
            selection = replace(
                peer.signed.selection,
                release_instance_id=selected["selection"]["release_instance_id"],
            )
            review = peer.review_inputs()
            cancel = threading.Event()
            reviewed = asyncio.run(
                review_installation_originals(
                    original_inputs=original,
                    selection=selection,
                    review_inputs=review,
                    verifier=verifier,
                    private_directory=peer.workspace(),
                    cancel_event=cancel,
                )
            )
            content = reviewed.content
            value, _, _, _ = documents()
            value["scope"] = dict(
                deployment_id=original.expected_deployment_id,
                environment_id=original.expected_environment_id,
            )
            evidence = dict(
                review_evidence_id=review.review_evidence_id,
                repository_binding_id=review.expected_repository_binding_id,
                environment_id=review.expected_environment_id,
                commit_sha=reviewed.review.merge_commit_sha,
                configuration_digest=content.configuration_sha256,
                candidate_digest=reviewed.review.candidate_digest,
                review_policy_digest=reviewed.review.review_policy_digest,
                source="direct_git",
                review_status="approved",
                review_scope=strict_json(review.raw_expected_review_scope),
            )
            # Deliberately synthetic, never passed to a persistence owner.
            retained = dict(
                schema_version=1,
                **value["scope"],
                desired_revision=strict_json(original.raw_revision),
                profile_sha256=digest(content.profile),
                schema_sha256=content.assembly.schema_sha256,
                release_manifest_digest=content.manifest_sha256,
                recovery_generation="synthetic-retained-recovery",
                qualified_for_runtime=False,
                review_evidence=evidence,
                payload_digests=[
                    row["digest"] for row in strict_json(original.raw_manifest)["artifacts"]
                ],
            )
            transport = dict(
                bytes={
                    key: base64.b64encode(getattr(original, key)).decode("ascii")
                    for key in LOADER_BYTES
                },
                public={
                    key: strict_json(getattr(original, key))
                    if type(getattr(original, key)) is bytes
                    else getattr(original, key)
                    for key in LOADER_PUBLIC
                },
                artifacts={
                    key: base64.b64encode(raw).decode("ascii")
                    for key, raw in original.artifact_bytes_by_id
                },
            )
            raw_record = canonical_json(retained)
            snap = product._Snapshot(
                canonical_json({}),
                raw_record,
                canonical_json(transport),
                retained["recovery_generation"],
            )
            value["current"] = dict(
                head_revision=1,
                desired_generation=retained["desired_revision"]["generation"],
                import_sha256=digest(raw_record),
                configuration_sha256=content.configuration_sha256,
                profile_sha256=digest(content.profile),
                release_manifest_sha256=content.manifest_sha256,
                plan_sha256=digest(content.plan),
                recovery_generation=retained["recovery_generation"],
            )
            value["attempt"].update(
                {key: selected["selection"][key] for key in ("operation_id", "attempt_id")}
            )
            delivery = value["delivery"]
            delivery.update(
                {
                    key: selected["selection"][key]
                    for key in (
                        "release_instance_id",
                        "step_id",
                        "namespace",
                        "release_name",
                        "owner_id",
                        "cluster_binding",
                    )
                }
            )
            delivery.update(
                chart_sha256=selected["delivery"]["chart_digest"],
                chart_archive_sha256=digest(content.chart),
                values_sha256=digest(content.values),
                image=selected["image"]["reference"],
            )
            delivery["owner"].update(
                delivery_owner_ref=selected["delivery"]["owner_ref"],
                storage_namespace=delivery["namespace"],
            )
            workload = next(
                row
                for row in strict_json(content.values)["workloads"]
                if row["workload_id"] == "protected-control"
            )
            name = workload["object_name"]
            delivery["planned"] = dict(
                job_name=name, launch_secret_name=name + "-launch", guard_name=name + "-guard"
            )
            value["target"]["control_namespace"]["name"] = delivery["namespace"]
            value["target"]["service_account"]["name"] = workload["runtime"]["service_account_name"]
            binding = profile["spec"]["domain_databases"]["application"]
            for purpose, role in (
                ("application-runtime-password", "runtime"),
                ("application-control-password", "migration"),
            ):
                value["serving"]["materials"][purpose]["binding_ref"] = binding[
                    role + "_secret_ref"
                ]
            probe = next(
                row
                for row in strict_json(original.raw_manifest)["artifacts"]
                if row["artifact_id"] == PROBE
            )
            value["serving"]["probe"]["template_sha256"] = probe["digest"]

            def join(
                record=value, snapshot_value=snap, original_value=original, selected_value=selection
            ):
                return product._join_current(
                    ControlLaunchIntent(canonical_json(record)),
                    snapshot_value,
                    original_value,
                    selected_value,
                    review,
                    reviewed,
                    verifier,
                    cancel,
                )

            assert join() == selected
            controls.append("actual_signed_pack_join_synthetic_retention")
            for field in (
                "candidate_digest",
                "review_policy_digest",
                "commit_sha",
                "source",
                "review_status",
                "review_scope",
            ):
                changed = copy.deepcopy(retained)
                changed["review_evidence"][field] = None
                with pytest.raises(ValueError):
                    join(snapshot_value=replace(snap, imported=canonical_json(changed)))
                controls.append("retained_review_" + field)
            for section, field in (
                ("current", "plan_sha256"),
                ("delivery", "values_sha256"),
                ("delivery", "chart_archive_sha256"),
                ("delivery", "chart_sha256"),
                ("delivery", "owner_id"),
                ("delivery", "image"),
            ):
                changed = copy.deepcopy(value)
                changed[section][field] = (
                    "foreign"
                    if field == "owner_id"
                    else "example.invalid/control@sha256:" + "f" * 64
                    if field == "image"
                    else "f" * 64
                )
                with pytest.raises(ValueError):
                    join(record=changed)
                controls.append("current_association_" + field)
            for field in ("raw_plan", "raw_registry", "raw_permission_catalog"):
                with pytest.raises(ValueError):
                    join(original_value=replace(original, **{field: canonical_json({})}))
                controls.append("captured_input_" + field)
            with pytest.raises(ValueError):
                join(selected_value=replace(selection, values_by_release=()))
            controls.append("captured_selection_values")
            assert peer.calls and all(
                row["method"] == "GET" and row["authenticated"] for row in peer.calls
            )
            assert not product._ORIGINALS
        finally:
            peer.close()
    record_property("signed_pack_controls", canonical_json(controls).decode())
    record_property(
        "signed_pack_proof_limit",
        "synthetic retained record; no SQL import, enrollment, original-owner observation or launch authority",
    )


@pytest.mark.parametrize(
    "fault",
    (
        "current-plan",
        "current-values",
        "current-owners",
        "current-review",
        "head",
        "import",
        "recovery",
        "image",
        "policy",
        "account-uid",
    ),
)
def test_valid_birth_cannot_admit_changed_current_original(trial, connections, monkeypatch, fault):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    imported = asyncio.run(import_current(trial, root, connections, peer))
    value, selection = launch_inputs(trial, root, imported)
    changes = {}
    if fault == "current-plan":
        plan = strict_json(trial.journal.original.raw_plan)
        plan["configuration_digest"] = "f" * 64
        changes["current_inputs"] = replace(trial.journal.original, raw_plan=canonical_json(plan))
    elif fault == "current-values":
        values = dict(selection.values_by_release)
        values[selection.release_instance_id] = b"{}"
        selection = replace(selection, values_by_release=tuple(sorted(values.items())))
    elif fault == "current-owners":
        selection = replace(selection, expected_release_owners=b"{}")
    elif fault == "current-review":
        changes["current_review"] = replace(
            trial.journal.review_inputs, review_evidence_id="foreign-review"
        )
    elif fault == "head":
        value["current"]["head_revision"] += 1
    elif fault == "import":
        value["current"]["import_sha256"] = "f" * 64
    elif fault == "recovery":
        value["current"]["recovery_generation"] = "foreign-recovery"
    elif fault == "image":
        value["delivery"]["image"] = "example.invalid/foreign@sha256:" + "f" * 64
    elif fault == "account-uid":
        value["target"]["service_account"]["uid"] = "44444444-4444-4444-8444-444444444444"
    if fault != "policy":
        save_launch(root, value)
    else:
        protected(root / "control-launch-policy-input.json", b"{}")
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        asyncio.run(observe(trial, root, connections, selection, **changes))
    assert snapshot(trial, root) == before and not product._ORIGINALS
