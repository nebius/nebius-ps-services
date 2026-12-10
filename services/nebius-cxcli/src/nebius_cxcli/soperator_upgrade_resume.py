"""Select an unfinished deployment without changing the human working bundle."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any

from .deployment_local import LocalObjectStore
from .deployment_state import (
    DeploymentGeneration,
    DeploymentState,
    ObjectVersion,
    deployment_state_prefix,
    digest,
)
from .generated_manifest import runtime_config_from_manifest
from .paths import ProjectPaths
from .terraform_backend import (
    TerraformBackendSettings,
    backend_settings_from_config,
    frozen_backend_settings,
)

if TYPE_CHECKING:
    from .deployment_cli import DeployOptions


@dataclass(frozen=True)
class SavedDeploymentResume:
    record_key: str
    record: ObjectVersion
    generation: DeploymentGeneration
    backend: TerraformBackendSettings
    options: DeployOptions

    def assert_current(self, store: LocalObjectStore, record_key: str) -> None:
        if record_key != self.record_key or store.read(record_key) != self.record:
            raise RuntimeError("Unfinished deployment changed after discovery; retry discovery")
        saved = store.read(
            deployment_state_prefix(self.backend)
            + "/generations/"
            + self.generation.identity.removeprefix("sha256:")
        )
        if saved is None:
            raise RuntimeError("Unfinished deployment generation disappeared")
        DeploymentGeneration.from_payload(saved.value, expected_id=self.generation.identity)


def _options(active: Mapping[str, Any]) -> DeployOptions:
    from .deployment_cli import DeployOptions

    controls = active["plan"].get("controls")
    if not isinstance(controls, Mapping):
        raise RuntimeError("Unfinished deployment has incomplete execution controls")
    for name in ("allTargets", "skipValidations"):
        if not isinstance(controls.get(name), bool):
            raise RuntimeError("Unfinished deployment has invalid execution controls")
    for name in ("skipValidationKinds", "cancelJobIds", "requeueJobIds"):
        value = controls.get(name, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise RuntimeError("Unfinished deployment has invalid list controls")
    target = controls.get("targetRef")
    if target is not None and (not isinstance(target, str) or not target):
        raise RuntimeError("Unfinished deployment has an invalid target")
    if target and controls["allTargets"]:
        raise RuntimeError("Unfinished deployment has conflicting target controls")
    return DeployOptions(
        target_ref=target,
        all_targets=controls["allTargets"],
        skip_validations=controls["skipValidations"],
        skip_validation_kinds=frozenset(controls["skipValidationKinds"]),
        job_policy=controls.get("jobPolicy", "fail"),
        cancel_job_ids=tuple(controls.get("cancelJobIds", [])),
        requeue_job_ids=tuple(controls.get("requeueJobIds", [])),
        job_wait_timeout=controls.get("jobWaitTimeout", "0s"),
        job_refresh_interval=controls.get("jobRefreshInterval", "30s"),
    )


def unfinished_deployment(
    paths: ProjectPaths, *, target_ref: str | None = None
) -> SavedDeploymentResume | None:
    from .deployment_cli import _plan_from_payload, deployment_controls
    from .deployment_workflow import _semantic_controls

    store = LocalObjectStore.for_project(paths)
    unfinished: list[SavedDeploymentResume] = []
    for key in store.project_attempt_keys():
        record = store.read(key)
        if record is None:
            raise RuntimeError("Deployment attempt disappeared during discovery")
        DeploymentState._validate_record(record)
        active = record.value["active"]
        if active is None:
            continue
        prefix = key.rsplit("/attempts/", 1)[0]
        saved = store.read(prefix + "/generations/" + active["generation"][7:])
        if saved is None:
            raise RuntimeError("Unfinished deployment has no saved generation")
        generation = DeploymentGeneration.from_payload(
            saved.value, expected_id=active["generation"]
        )
        payload = generation.manifest["execution"].get("backend")
        names = {field.name for field in fields(TerraformBackendSettings)}
        if (
            not isinstance(payload, Mapping)
            or set(payload) != names
            or any(not isinstance(value, str) or not value.strip() for value in payload.values())
        ):
            raise RuntimeError("Unfinished deployment has an invalid frozen backend")
        backend = TerraformBackendSettings(**payload)
        if deployment_state_prefix(backend) != prefix:
            raise RuntimeError(
                "Unfinished deployment backend namespace differs from its generation"
            )
        config = runtime_config_from_manifest(generation.manifest)
        with frozen_backend_settings(backend):
            backend_settings_from_config(config)
        options = _options(active)
        controls = _semantic_controls(active["plan"]["controls"])
        if controls != _semantic_controls(deployment_controls(config, options)):
            raise RuntimeError("Unfinished deployment controls cannot be replayed exactly")
        attempt = digest({"generation": generation.identity, "controls": controls})[7:]
        if key != prefix + "/attempts/" + attempt + ".json":
            raise RuntimeError("Unfinished deployment attempt identity differs from its controls")
        plan = _plan_from_payload(active["plan"]["semanticPlan"])
        if target_ref is not None and target_ref not in plan.selected_targets:
            raise RuntimeError("Unfinished deployment does not match the requested target")
        unfinished.append(SavedDeploymentResume(key, record, generation, backend, options))
    if len(unfinished) > 1:
        raise RuntimeError("More than one unfinished deployment exists for this project")
    return unfinished[0] if unfinished else None
