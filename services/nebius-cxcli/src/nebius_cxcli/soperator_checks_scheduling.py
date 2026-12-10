"""Read-only effective scheduling guards shared by install and upgrade."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .soperator_checks_contract import job_execution_digest, verify_native_template

if TYPE_CHECKING:
    from .soperator_checks import SoperatorChecksExecution

_AUXILIARY = "run-extensive-check-on-reservations"
_OPERATION = "cxcli.nebius.ai/check-operation"


def _owned(resource: Mapping[str, Any], kind: str, owner: Mapping[str, Any]) -> bool:
    metadata = owner.get("metadata", {})
    return bool(metadata.get("uid")) and any(
        ref.get("kind") == kind
        and ref.get("name") == metadata.get("name")
        and ref.get("uid") == metadata["uid"]
        and ref.get("controller") is True
        for ref in resource.get("metadata", {}).get("ownerReferences", [])
    )


def auxiliary_storage_matches(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    """Check realized volumes and mounts, including retained user homes."""
    from .soperator_checks_contract import normalized

    try:
        actual_pod = actual["jobTemplate"]["spec"]["template"]["spec"]
        expected_pod = expected["jobTemplate"]["spec"]["template"]["spec"]
        return normalized(actual_pod["volumes"]) == normalized(expected_pod["volumes"]) and [
            normalized(row.get("volumeMounts", [])) for row in actual_pod["containers"]
        ] == [normalized(row.get("volumeMounts", [])) for row in expected_pod["containers"]]
    except (KeyError, TypeError):
        return False


@dataclass(frozen=True)
class SchedulingInspection:
    active: dict[str, Any]
    crons: dict[str, Any]
    pending: tuple[str, ...]
    problems: tuple[str, ...]


def inspect_scheduling(checks: SoperatorChecksExecution, *, deferred: bool) -> SchedulingInspection:
    """Separate missing controller children from conflicting effective policy."""
    active = {
        row["metadata"]["name"]: row
        for row in checks._get("activechecks.slurm.nebius.ai").get("items", [])
    }
    crons = {row["metadata"]["name"]: row for row in checks._get("cronjob").get("items", [])}
    clusters = {}
    pending, problems = [], []

    def require(condition: bool, resource: str, field: str) -> None:
        if not condition:
            problems.append(f"{resource}: {field} differs from the frozen policy")

    for rule in checks.policy.rules:
        expected = checks.policy.execution_specs[rule.name]
        cluster_name = expected["slurmClusterRefName"]
        if cluster_name not in clusters:
            clusters[cluster_name] = checks._get("slurmcluster", cluster_name)
        live = checks.policy.live_name(rule.name)
        check, cron = active.get(live, {}), crons.get(live, {})
        spec, schedule = check.get("spec", {}), cron.get("spec", {})
        resource = f"ActiveCheck/{rule.name}"
        require(bool(check.get("metadata", {}).get("uid")), resource, "presence/uid")
        require(bool(expected.get("schedule")), resource, "expected schedule")
        require(spec.get("schedule") == expected.get("schedule"), resource, "schedule")
        require(
            spec.get("suspend", False) == (True if deferred else rule.suspend), resource, "suspend"
        )
        require(
            spec.get("runAfterCreation", False)
            == (rule.required and rule.bootstrap if deferred else rule.required),
            resource,
            "runAfterCreation",
        )
        resource = f"CronJob/{rule.name}"
        if not cron:
            # Soperator creates this child only after Slurm and bootstrap dependencies
            # are ready. Missing chart-owned objects and existing drift are not pending.
            pending.append(resource)
            continue
        require(bool(cron.get("metadata", {}).get("uid")), resource, "uid")
        require(_owned(cron, "SlurmCluster", clusters[cluster_name]), resource, "owner")
        require(schedule.get("schedule") == expected.get("schedule"), resource, "schedule")
        require(schedule.get("timeZone") is None, resource, "timeZone")
        require(
            schedule.get("suspend", False) == (True if deferred else rule.suspend),
            resource,
            "suspend",
        )
    if checks.policy.auxiliary_pvc:
        from .soperator_checks_auxiliary_recovery import auxiliary_cluster, auxiliary_references

        cron = crons.get(_AUXILIARY, {})
        expected = checks.policy.auxiliary_spec
        spec = cron.get("spec", {})
        cluster = auxiliary_cluster(checks)
        resource = f"CronJob/{_AUXILIARY}"
        require(bool(cron.get("metadata", {}).get("uid")), resource, "presence/uid")
        require(bool(expected.get("schedule")), resource, "expected schedule")
        require(spec.get("schedule") == expected.get("schedule"), resource, "schedule")
        require(spec.get("timeZone") == expected.get("timeZone"), resource, "timeZone")
        require(
            spec.get("suspend", False) == (True if deferred else expected.get("suspend", False)),
            resource,
            "suspend",
        )
        require(auxiliary_storage_matches(spec, expected), resource, "volumes/volumeMounts")
        try:
            references = auxiliary_references(cron)
        except (KeyError, TypeError, RuntimeError):
            references = None
        require(
            references
            == {
                "jail": checks.policy.auxiliary_pvc,
                "config": cluster + "-slurm-configs",
                "munge": cluster + "-munge",
            },
            resource,
            "storage references",
        )
    return SchedulingInspection(active, crons, tuple(pending), tuple(problems))


def scheduling_inventory(
    checks: SoperatorChecksExecution, *, deferred: bool
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    inspection = inspect_scheduling(checks, deferred=deferred)
    if inspection.pending or inspection.problems:
        return None
    return inspection.active, inspection.crons


def _deferral_error(problems: tuple[str, ...]) -> RuntimeError:
    return RuntimeError(
        "upstream checks deferral changed during maintenance: " + "; ".join(problems)
    )


def wait_for_deferred_scheduling(checks: SoperatorChecksExecution) -> None:
    """Initial readiness only: wait for absent children, fail fast on actual drift."""
    deadline = checks.clock() + checks.timeout
    last_pending, last_emit = (), float("-inf")
    while True:
        checks.authority()
        inspection = inspect_scheduling(checks, deferred=True)
        if inspection.problems:
            raise _deferral_error(inspection.problems)
        if not inspection.pending:
            return
        now = checks.clock()
        detail = "Waiting for Soperator check scheduling: " + ", ".join(inspection.pending)
        if now >= deadline:
            raise RuntimeError(detail + "; recovery remains available")
        if inspection.pending != last_pending or now - last_emit >= 15:
            checks.emit(detail)
            last_pending, last_emit = inspection.pending, now
        checks.sleep(checks.poll)


def verify_deferred_diagnostics(
    checks: SoperatorChecksExecution, *, allow_acceptance: bool = False
) -> None:
    inspection = inspect_scheduling(checks, deferred=True)
    if inspection.problems or inspection.pending:
        raise _deferral_error(
            (*inspection.problems, *(f"{name}: missing" for name in inspection.pending))
        )
    active, crons = inspection.active, inspection.crons
    # Keyed by the live resource name, which Soperator 5 prefixes with the cluster.
    rules = {checks.policy.live_name(rule.name): rule for rule in checks.policy.rules}
    names = set(rules) | ({_AUXILIARY} if checks.policy.auxiliary_pvc else set())
    for job in checks._get("jobs").get("items", []):
        if any(
            c.get("type") in {"Complete", "Failed"} and c.get("status") == "True"
            for c in job.get("status", {}).get("conditions", [])
        ):
            continue
        metadata = job.get("metadata", {})
        owners = [
            ref
            for ref in metadata.get("ownerReferences", [])
            if ref.get("kind") == "CronJob" and ref.get("name") in names
        ]
        labels = metadata.get("labels", {})
        annotations = (
            job.get("spec", {}).get("template", {}).get("metadata", {}).get("annotations", {})
        )
        if not (
            owners
            or labels.get("component") == "soperatorchecks"
            or labels.get("app.kubernetes.io/component") == "soperatorchecks"
            or labels.get(_OPERATION)
            or annotations.get("slurm.nebius.ai/active-check-name") in names
        ):
            continue
        # Retained recovery evidence can be suspended rather than terminal.
        # Require controller acknowledgement and no live Pod; Slurm submissions
        # are checked separately below because they can outlive their submitter.
        status = job.get("status", {})
        if (
            job.get("spec", {}).get("suspend") is True
            and metadata.get("uid")
            and not status.get("active", 0)
            and not status.get("terminating", 0)
            and any(
                c.get("type") == "Suspended" and c.get("status") == "True"
                for c in status.get("conditions", [])
            )
            and not any(
                pod.get("status", {}).get("phase") not in {"Succeeded", "Failed"}
                or pod.get("metadata", {}).get("deletionTimestamp")
                for pod in checks._get("pods").get("items", [])
                if _owned(pod, "Job", job)
            )
        ):
            continue
        record = checks.state["jobs"].get(metadata.get("name"), {})
        if (
            allow_acceptance
            and checks.state.get("phase") == "acceptance"
            and record
            and metadata.get("uid")
            and labels.get(_OPERATION) == checks.operation_id
            and (not record.get("uid") or metadata.get("uid") == record["uid"])
            and record.get("execution") == job_execution_digest(job)
        ):
            continue
        if len(owners) == 1:
            name = owners[0]["name"]
            rule = rules.get(name)
            if rule and rule.bootstrap and rule.required and _owned(job, "CronJob", crons[name]):
                verify_native_template(
                    checks.policy.execution_specs[rule.name],
                    active[name],
                    job.get("spec", {}).get("template", {}),
                )
                continue
        raise RuntimeError("in-flight diagnostic overlaps maintenance")
    if allow_acceptance and checks.state.get("phase") == "acceptance":
        checks._verify_isolation(include_pending=True)
    elif checks.slurm("squeue -h -u soperatorchecks -o '%i'").strip():
        raise RuntimeError("in-flight Slurm diagnostic overlaps maintenance")
