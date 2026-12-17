"""Quiesced checks that survive an unchanged target release are converged explicitly."""

from __future__ import annotations

from types import SimpleNamespace

from nebius_cxcli.soperator_checks_policy import CheckRule, SoperatorChecksPolicy
from nebius_cxcli.soperator_checks_source import SourceChecksMaintenance


def _maintenance(checks: dict, releases: list, quiesced: list):
    patches = []

    def patch(kind, name, namespace, body, *, uid):
        patches.append((kind, name, namespace, body, uid))
        checks[name]["spec"].update(body["spec"])

    maintenance = object.__new__(SourceChecksMaintenance)
    maintenance.checks = SimpleNamespace(
        policy=SoperatorChecksPolicy("source", "values", (), {}),
        state={"sourceChecks": quiesced},
        kube=lambda args, document: {"items": releases},
        _get=lambda kind, name: checks.get(name, {}),
        _patch=patch,
    )
    return maintenance, patches


def _check(uid: str, *, run_after_creation: bool, release: str = "soperator-activechecks") -> dict:
    return {
        "metadata": {
            "uid": uid,
            "annotations": {
                "meta.helm.sh/release-name": release,
                "meta.helm.sh/release-namespace": "soperator",
            },
        },
        "spec": {"suspend": True, "runAfterCreation": run_after_creation},
    }


def _release(rows: dict, *, suspend: bool = False) -> dict:
    return {
        "metadata": {"namespace": "flux-system", "name": "cxcli-soperator-fluxcd-activechecks"},
        "spec": {
            "releaseName": "soperator-activechecks",
            "targetNamespace": "soperator",
            "suspend": suspend,
            "values": {"checks": rows},
        },
    }


def test_surviving_quiesced_check_is_converged_to_declared_target_flags():
    checks = {
        "create-user": _check("u1", run_after_creation=False),
        "cleanup": _check("u2", run_after_creation=False),
        "replaced": _check("new-uid", run_after_creation=False),
        "undeclared": _check("u4", run_after_creation=False),
    }
    releases = [
        _release(
            {
                "create-user": {"suspend": True, "runAfterCreation": True},
                "cleanup": {"suspend": True, "runAfterCreation": False},
                "replaced": {"suspend": True, "runAfterCreation": True},
                "undeclared": {"enabled": True},
            }
        )
    ]
    quiesced = [
        {"name": "create-user", "uid": "u1"},
        {"name": "cleanup", "uid": "u2"},
        {"name": "replaced", "uid": "old-uid"},
        {"name": "undeclared", "uid": "u4"},
    ]
    maintenance, patches = _maintenance(checks, releases, quiesced)

    assert maintenance.converge_surviving_checks() == ["create-user"]
    assert patches == [
        ("activecheck", "create-user", "soperator", {"spec": {"runAfterCreation": True}}, "u1")
    ]
    assert maintenance.converge_surviving_checks() == []


def test_suspended_or_ambiguous_owner_declares_nothing():
    checks = {"create-user": _check("u1", run_after_creation=False)}
    rows = {"create-user": {"suspend": True, "runAfterCreation": True}}
    quiesced = [{"name": "create-user", "uid": "u1"}]

    for releases in ([_release(rows, suspend=True)], [_release(rows), _release(rows)], []):
        maintenance, patches = _maintenance(checks, releases, quiesced)
        assert maintenance.converge_surviving_checks() == []
        assert patches == []


def test_prefixed_surviving_check_restores_its_logical_schedule():
    name = "cluster-create-user"
    checks = {name: _check("u1", run_after_creation=False)}
    releases = [_release({"create-user": {"suspend": True, "runAfterCreation": True}})]
    maintenance, patches = _maintenance(checks, releases, [{"name": name, "uid": "u1"}])
    maintenance.checks.policy = SoperatorChecksPolicy(
        source_sha256="source",
        values_sha256="values",
        rules=(CheckRule("create-user", "k8s", True, True, False, (), False, 1, "script"),),
        check_values={},
        resource_prefix="cluster-",
    )

    assert maintenance.converge_surviving_checks() == [name]
    assert patches == [
        ("activecheck", name, "soperator", {"spec": {"runAfterCreation": True}}, "u1")
    ]
    assert maintenance.converge_surviving_checks() == []
