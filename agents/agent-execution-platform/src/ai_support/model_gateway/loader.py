"""Original-byte verification and one ACTIVE/one PENDING local model snapshot.

Local state is never publication authority. The positive loader remains closed
until the fixed protected runtime observer can establish the executing runtime.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_support._protected_key import check_cancelled
from ai_support.configuration_artifacts import verify_configuration_references
from ai_support.contracts import canonical_json, strict_json

from . import runtime
from .contracts import MAX_MODELS, GatewayError, command, require, revision, text
from .publication import MAX_PUBLICATION_BYTES, _time, mapping_digest, publication_record


@dataclass(frozen=True, slots=True, repr=False)
class _Loaded:
    issued_bytes: bytes
    profile_bytes: bytes
    mappings: tuple[tuple[tuple[str, str, str], bytes], ...]
    observed_runtime_digest: str

    @property
    def issued(self):
        return strict_json(self.issued_bytes, max_bytes=MAX_PUBLICATION_BYTES)


def issued_load(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_PUBLICATION_BYTES)
    value = strict_json(raw, max_bytes=MAX_PUBLICATION_BYTES)
    require(
        type(value) is dict
        and set(value) == {"load_id", "load_generation", "issued_at", "publication"}
        and canonical_json(value) == raw
    )
    text(value["load_id"])
    revision(value["load_generation"])
    issued_at = _time(value["issued_at"])
    pending = publication_record(canonical_json(value["publication"]))
    require(issued_at < _time(pending["expires_at"]))
    return value


def _verify_originals(issued, loader_inputs, cosign_executable, *, cancel_event: threading.Event):
    from ai_support.configuration_project_models import mapping_for_publication
    from ai_support.deployment_control.configuration_inputs import PublicationLoaderInputs

    check_cancelled(cancel_event)
    require(type(loader_inputs) is PublicationLoaderInputs and isinstance(cosign_executable, Path))
    pending = issued["publication"]
    arguments = loader_inputs.verification_arguments(cosign_executable=cosign_executable)
    require(
        arguments["expected_deployment_id"] == pending["deployment_id"]
        and arguments["expected_environment_id"] == pending["environment_id"]
    )
    observed = verify_configuration_references(**arguments, cancel_event=cancel_event)
    check_cancelled(cancel_event)
    require(
        observed.assembly.configuration.payload_sha256 == pending["configuration_digest"]
        and observed.assembly.release.manifest.manifest_sha256 == pending["release_manifest_digest"]
    )
    mappings = []
    for row in pending["mappings"]:
        declaration = row["declaration"]
        actual = mapping_for_publication(
            arguments["raw_payload"], publication_id=declaration["publication_id"]
        )
        require(actual == canonical_json(declaration))
        key = tuple(
            declaration[name]
            for name in ("tenant_id", "application_project_id", "configuration_id")
        )
        mappings.append((key, actual))
    # Verify complete selected set, not a caller-chosen subset of the signed P.
    signed = strict_json(arguments["raw_payload"])["spec"].get("project_model_publications")
    require(signed == [row["declaration"] for row in pending["mappings"]])
    runner = observed.model_artifacts.runner_artifact
    if runner is None:
        raise GatewayError("Model gateway request refused")
    # This check currently refuses. Expected OCI/lock hashes alone are not an observation.
    actual_runtime = runtime.require_executing_runtime(
        expected_load_bytes=canonical_json(issued),
        selected_runner_artifact_id=runner[0],
        selected_runner_digest=runner[1],
        runtime_lock_sha256=observed.model_artifacts.runtime_lock_sha256,
    )
    require(actual_runtime == pending["runtime_digest"])
    return _Loaded(
        canonical_json(issued), observed.assembly.profile_bytes, tuple(mappings), actual_runtime
    )


class GatewayLoader:
    """Process-local holder; a new instance always starts empty.

    Boot metadata is an expected identity, not permission. Server command owners
    reauthenticate every use. No externally constructed snapshot can enter through
    the public loader; it always executes the original-byte and runtime verifiers.
    """

    def __init__(
        self, *, registration_id, designation_revision, boot_epoch, boot_id, cosign_executable
    ):
        self._registration = text(registration_id)
        self._designation = revision(designation_revision)
        self._epoch = revision(boot_epoch)
        self._boot = text(boot_id)
        self._cosign = Path(cosign_executable)
        self._lock = threading.RLock()
        self._active = {}
        self._pending = {}
        self._generation = 0
        self._last_load_id = None

    def _matches_boot(self, pending):
        require(
            (
                pending["registration_id"],
                pending["designation_revision"],
                pending["boot_epoch"],
                pending["boot_id"],
            )
            == (self._registration, self._designation, self._epoch, self._boot)
        )

    def load_pending(self, issued_bytes, loader_inputs, *, cancel_event: threading.Event):
        check_cancelled(cancel_event)
        issued = issued_load(issued_bytes)
        self._matches_boot(issued["publication"])
        require(datetime.now(UTC) < _time(issued["publication"]["expires_at"]))
        # All crypto, input reads and runtime observations precede local state mutation.
        loaded = _verify_originals(issued, loader_inputs, self._cosign, cancel_event=cancel_event)
        self._install(loaded, cancel_event=cancel_event)
        return issued["load_id"]

    def _install(self, loaded, *, cancel_event: threading.Event):
        """Private state transition; unit fixtures model already-verified bytes only."""
        require(type(loaded) is _Loaded)
        issued = issued_load(loaded.issued_bytes)
        pending = issued["publication"]
        self._matches_boot(pending)
        keys = [key for key, _ in loaded.mappings]
        require(0 < len(keys) <= MAX_MODELS and len(set(keys)) == len(keys))
        require(loaded.observed_runtime_digest == pending["runtime_digest"])
        with self._lock:
            check_cancelled(cancel_event)
            require(datetime.now(UTC) < _time(pending["expires_at"]))
            generation = issued["load_generation"]
            require(generation >= self._generation)
            if generation == self._generation:
                require(issued["load_id"] == self._last_load_id)
                retained = list(self._pending.values()) or list(self._active.values())
                require(
                    retained and all(row.issued_bytes == loaded.issued_bytes for row in retained)
                )
                return  # Exact replay does not recreate a pending slot or reload anything.
            require(set(self._active).issubset(keys))
            replacement = {key: loaded for key in keys}
            self._pending = replacement
            self._generation, self._last_load_id = generation, issued["load_id"]

    def acknowledgement(self, *, operation_id, load_id):
        """Only an actually installed pending/current snapshot can produce this body."""
        with self._lock:
            candidates = [row for row in self._pending.values() if row.issued["load_id"] == load_id]
            if not candidates:
                candidates = [
                    row for row in self._active.values() if row.issued["load_id"] == load_id
                ]
            require(candidates and all(row == candidates[0] for row in candidates))
            loaded = candidates[0]
            issued, pending = loaded.issued, loaded.issued["publication"]
            require(datetime.now(UTC) < _time(pending["expires_at"]))
            return command(
                "acknowledge",
                canonical_json(
                    {
                        "operation_id": operation_id,
                        "load_id": load_id,
                        "expected_designation_revision": self._designation,
                        "boot_epoch": self._epoch,
                        "boot_id": self._boot,
                        "load_generation": issued["load_generation"],
                        "loaded_configuration_digest": pending["configuration_digest"],
                        "loaded_release_manifest_digest": pending["release_manifest_digest"],
                        "loaded_mapping_digest": mapping_digest(pending),
                        "loaded_runtime_digest": loaded.observed_runtime_digest,
                    }
                ),
            ).canonical_bytes

    def _promote_current(self, *, load_id, configuration_digest, boot_epoch, boot_id):
        """Called only by the fixed authenticated control-channel current reader."""
        with self._lock:
            require((boot_epoch, boot_id) == (self._epoch, self._boot))
            candidates = [row for row in self._pending.values() if row.issued["load_id"] == load_id]
            if not candidates:
                require(
                    self._active
                    and all(
                        row.issued["load_id"] == load_id
                        and row.issued["publication"]["configuration_digest"]
                        == configuration_digest
                        for row in self._active.values()
                    )
                )
                return
            require(
                len(candidates) == len(self._pending)
                and all(
                    row.issued["publication"]["configuration_digest"] == configuration_digest
                    for row in candidates
                )
            )
            self._active, self._pending = dict(self._pending), {}

    def dispatch(self, *_args, **_kwargs):
        # Ordinary paid requests are not introduced by this bounded loading component.
        raise ValueError("Ordinary model dispatch requires its owning admission path")

    def current_model_snapshot(
        self, channel, *, operation_id, tenant_id, application_project_id, configuration_id
    ):
        """Resolve current control authority and matching local bytes before use.

        This returns an immutable configuration snapshot, not an effect admission.
        The ordinary model owner still supplies per-request authority and budget.
        """
        from .client import GatewayClient

        require(type(channel) is GatewayClient)
        key = tuple(text(value) for value in (tenant_id, application_project_id, configuration_id))
        with self._lock:
            candidates = [
                row for row in (self._pending.get(key), self._active.get(key)) if row is not None
            ]
        for candidate in candidates:
            issued = candidate.issued
            current = channel.status(
                operation_id=operation_id,
                load_id=issued["load_id"],
                designation_revision=self._designation,
                boot_epoch=self._epoch,
                boot_id=self._boot,
            )
            if current["state"] != "active":
                continue
            require(
                current["configuration_digest"] == issued["publication"]["configuration_digest"]
            )
            with self._lock:
                # A concurrent load or promotion cannot substitute another local snapshot.
                require(candidate in (self._pending.get(key), self._active.get(key)))
                self._promote_current(
                    load_id=issued["load_id"],
                    configuration_digest=current["configuration_digest"],
                    boot_epoch=current["boot_epoch"],
                    boot_id=current["boot_id"],
                )
                require(self._active.get(key) == candidate)
                return next(raw for scope, raw in candidate.mappings if scope == key)
        raise ValueError("Current loaded model unavailable")
