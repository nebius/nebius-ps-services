"""Independent graph examples: declaration checks are not live owner proof."""

import copy
import dataclasses

import pytest

from aep_deployment.installation_graph import compile_installation_graph


def build(key="candidate"):
    return dict(
        build_id=key,
        release_manifest_digest="a" * 64,
        configuration_digest="b" * 64,
        image_artifact_id="backend-" + key,
    )


def release(key, profile, **changes):
    return (
        dict(
            release_instance_id=key,
            chart_id="chart:aep",
            profile=profile,
            cluster_binding="cluster",
            namespace="control",
            release_name=key,
            owner_id="operator",
            delivery_owner="flux",
            delivery_owner_ref="flux-controller",
            mode="install",
            ownership_evidence_ref=None,
            source=dict(kind="release", artifact_id="product-chart"),
            artifact_bindings={"chart:aep": "product-chart"},
            values_digest="c" * 64,
            delivery_needs=[],
            site_binding_id=None,
            operation_id=None,
            attempt_id=None,
        )
        | changes
    )


def step(key, unit, release_key, phase, **changes):
    return (
        dict(
            step_id=key,
            unit_id=unit,
            phase=phase,
            needs=[],
            postcondition_ids=[key + "-ready"],
            release_instance_id=release_key,
            workload_ids=[],
            build_id=None,
            site_binding_id=None,
            operation_id=None,
            attempt_id=None,
        )
        | changes
    )


def inputs():
    central = release(
        "product",
        "central",
        delivery_needs=[
            dict(kind="postcondition", step_id="bootstrap", postcondition_id="bootstrap-ready")
        ],
    )
    migration = release(
        "schema-attempt",
        "lifecycle",
        operation_id="initialize-schema",
        attempt_id="attempt-one",
        delivery_needs=[dict(kind="objects_delivered", release_instance_id="product")],
    )
    plan = dict(
        schema_version=1,
        deployment_id="installation",
        owner_id="operator",
        cluster_binding="cluster",
        release_manifest_digest="a" * 64,
        configuration_digest="b" * 64,
        deployment_catalog_digest="d" * 64,
        enabled_workload_ids=["api", "workers", "lifecycle"],
        releases=[central, migration],
        steps=[
            step("bootstrap", "foundation", None, 0),
            step(
                "schema",
                "application-schema",
                "schema-attempt",
                3,
                operation_id="initialize-schema",
                attempt_id="attempt-one",
                workload_ids=["lifecycle"],
            ),
            step("core", "core", "product", 5, needs=["schema"], workload_ids=["api"]),
            step(
                "workers",
                "workers",
                "product",
                6,
                needs=["core"],
                workload_ids=["workers"],
                build_id="candidate",
            ),
        ],
        worker_builds=[build()],
        retained_owners=[],
        rendered_resources=[],
        upgrade_from=None,
    )
    owners = {
        row["release_instance_id"]: {
            name: row[name]
            for name in (
                "cluster_binding",
                "namespace",
                "release_name",
                "delivery_owner",
                "delivery_owner_ref",
            )
        }
        for row in plan["releases"]
    }
    return dict(
        plan=plan,
        candidate_worker_builds=[build()],
        retained_worker_builds=[],
        expected_release_owners=owners,
    )


def test_delivery_can_precede_schema_without_waiting_for_application_readiness():
    args = inputs()
    before = copy.deepcopy(args)
    result = compile_installation_graph(**args)
    assert args == before
    assert result.plan == args["plan"]
    order = result.event_order
    assert order.index(("step", "bootstrap")) < order.index(("delivery", "product"))
    assert order.index(("delivery", "product")) < order.index(("delivery", "schema-attempt"))
    assert order.index(("step", "schema")) < order.index(("step", "core"))
    assert (
        not result.authenticated
        and not result.qualified_for_apply
        and not result.qualified_for_runtime
    )
    result.plan["releases"].clear()
    assert len(result.plan["releases"]) == 2
    with pytest.raises((ValueError, TypeError), match="init=False"):
        dataclasses.replace(result, qualified_for_apply=True)


@pytest.mark.parametrize("dependency", ["schema", "core", "workers"])
def test_release_ready_dependency_cannot_hide_bootstrap_cycle(dependency):
    args = inputs()
    args["plan"]["releases"][0]["delivery_needs"] = [
        dict(kind="postcondition", step_id=dependency, postcondition_id=dependency + "-ready")
    ]
    with pytest.raises(ValueError, match="installation_cycle"):
        compile_installation_graph(**args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("delivery_owner", "helm"),
        ("delivery_owner_ref", "other-controller"),
        ("release_name", "other-release"),
        ("namespace", "other-namespace"),
        ("cluster_binding", "other-cluster"),
    ],
)
def test_exact_protected_owner_selection_is_required(field, value):
    args = inputs()
    args["plan"]["releases"][1][field] = value
    with pytest.raises(ValueError, match="installation_delivery_owner"):
        compile_installation_graph(**args)


@pytest.mark.parametrize("profile", ["upstream", "connector", "lifecycle"])
def test_exactly_one_central_release(profile):
    args = inputs()
    args["plan"]["releases"][0]["profile"] = profile
    with pytest.raises(ValueError, match="installation_central_release"):
        compile_installation_graph(**args)


def test_retained_build_requires_same_identity_and_a_central_workload():
    args = inputs()
    retained = build("retained")
    args["retained_worker_builds"] = [retained]
    with pytest.raises(ValueError, match="installation_worker_builds"):
        compile_installation_graph(**args)
    args["plan"]["worker_builds"].append(copy.deepcopy(retained))
    args["plan"]["steps"].append(
        step(
            "retained-worker",
            "workers",
            "product",
            6,
            needs=["core"],
            workload_ids=["workers"],
            build_id="retained",
        )
    )
    result = compile_installation_graph(**args)
    assert len(result.plan["releases"]) == 2
    assert len(result.plan["worker_builds"]) == 2
    args["plan"]["worker_builds"][1]["configuration_digest"] = "e" * 64
    with pytest.raises(ValueError, match="installation_worker_builds"):
        compile_installation_graph(**args)


def test_conflicting_build_identity_cannot_be_overwritten_by_candidate():
    args = inputs()
    args["retained_worker_builds"] = [build() | {"image_artifact_id": "different-image"}]
    with pytest.raises(ValueError, match="installation_worker_builds"):
        compile_installation_graph(**args)


@pytest.mark.parametrize(
    "change,code",
    [
        (lambda p: p["releases"].append(copy.deepcopy(p["releases"][0])), "selection_schema"),
        (
            lambda p: p["releases"][1].update(chart_id="chart:aep-lifecycle-jobs"),
            "installation_chart_profile",
        ),
        (lambda p: p["releases"][1].update(attempt_id=None), "installation_operation_identity"),
        (lambda p: p["steps"][1].update(attempt_id="other"), "installation_step_binding"),
        (lambda p: p["steps"][2].update(needs=["workers"]), "installation_step_dependency"),
        (lambda p: p["steps"][2].update(needs=["missing"]), "installation_step_dependency"),
        (
            lambda p: p["steps"][2].update(release_instance_id="missing"),
            "installation_release_reference",
        ),
        (lambda p: p["steps"][2].update(workload_ids=["undeclared"]), "installation_workloads"),
        (
            lambda p: p["steps"][3].update(release_instance_id="schema-attempt"),
            "installation_step_binding",
        ),
        (lambda p: p["releases"][0].update(qualified_for_apply=True), "selection_schema"),
        (lambda p: p["releases"][0].update(delivery_owner="helm-and-flux"), "selection_schema"),
    ],
)
def test_invalid_installation_graphs(change, code):
    args = inputs()
    change(args["plan"])
    with pytest.raises(ValueError, match=code):
        compile_installation_graph(**args)
