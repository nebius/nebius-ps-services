"""Frozen source diagnostics stay separate from target maintenance overlays."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .soperator_checks import SoperatorChecksExecution
from .soperator_checks_policy import compile_checks_policy
from .soperator_passive_checks import PassiveDiagnostics


class SourceChecksMaintenance:
    def __init__(self, target: SoperatorChecksExecution, source_dir: Path, cluster_name: str):
        self.checks = SoperatorChecksExecution(
            policy=compile_checks_policy(
                source_dir,
                {
                    "soperatorActiveChecks": {"enabled": True},
                    "slurmCluster": {"overrideValues": {"clusterName": cluster_name}},
                },
            ),
            operation_id=target.state["operation"] + ":source",
            receipt_path=target.path.with_name(target.path.stem + "-source.json"),
            kubernetes=target.kube,
            slurm=target.slurm,
            assert_authority=target.authority,
            emit=target.emit,
        )

    def quiesce(self) -> None:
        if not self.checks.state.get("targetApplyIntent"):
            self.checks.quiesce_source()

    def pause_passive(self, reservation: str) -> None:
        if not self.checks.state.get("targetApplyIntent"):
            self.checks.prepare_reservation(reservation, installing=False)
            PassiveDiagnostics(self.checks).pause_source()

    def before_target_apply(self) -> None:
        if not self.checks.state.get("targetApplyIntent"):
            self.checks.state["targetApplyIntent"] = True
            self.checks._save()

    def converge_surviving_checks(self) -> list[str]:
        """Re-declare schedule flags on quiesced checks that the target release kept.

        Helm does not re-apply a release whose chart and values are unchanged, so a
        recovery run over an already-installed target would otherwise leave its own
        quiescence patch in place and required bootstrap checks could never be Ready.
        """
        quiesced = self.checks.state.get("sourceChecks") or []
        if not quiesced:
            return []
        releases = self.checks.kube(
            ["get", "helmreleases.helm.toolkit.fluxcd.io", "-A", "-o", "json"], None
        ).get("items", [])
        converged = []
        for item in quiesced:
            live = self.checks._get("activecheck", item["name"])
            metadata = live.get("metadata", {})
            if metadata.get("uid") != item["uid"]:
                continue
            declared = _declared_schedule_flags(
                releases, metadata, self.checks.policy.logical_name(item["name"])
            )
            patch = {
                flag: value
                for flag, value in declared.items()
                if live.get("spec", {}).get(flag) is not value
            }
            if patch:
                self.checks._patch(
                    "activecheck", item["name"], "soperator", {"spec": patch}, uid=item["uid"]
                )
                converged.append(item["name"])
        return converged

    def complete(self, writers: tuple[tuple[str, str], ...]) -> object:
        return self.checks.complete_source_handoff(writers)


def _declared_schedule_flags(
    releases: list[Any], metadata: Mapping[str, Any], name: str
) -> dict[str, bool]:
    """Return the flags the owning Flux HelmRelease explicitly declares for one check."""
    annotations = metadata.get("annotations") or {}
    owner = (
        annotations.get("meta.helm.sh/release-namespace"),
        annotations.get("meta.helm.sh/release-name"),
    )
    owners = [
        release
        for release in releases
        if isinstance(release, Mapping)
        and (
            release.get("spec", {}).get("targetNamespace")
            or release.get("metadata", {}).get("namespace"),
            release.get("spec", {}).get("releaseName") or release.get("metadata", {}).get("name"),
        )
        == owner
    ]
    if len(owners) != 1 or owners[0].get("spec", {}).get("suspend", False):
        return {}
    rows = (owners[0].get("spec", {}).get("values") or {}).get("checks")
    row = rows.get(name) if isinstance(rows, Mapping) else None
    if not isinstance(row, Mapping):
        return {}
    return {
        flag: row[flag]
        for flag in ("suspend", "runAfterCreation")
        if isinstance(row.get(flag), bool)
    }
