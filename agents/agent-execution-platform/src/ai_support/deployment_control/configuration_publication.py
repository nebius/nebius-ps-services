"""Protected C10 producer and one atomic whole-publication cutover.

No public route, runtime database grant, supplied eligibility flag or verifier
callback. Original-input I/O precedes bounded SQL transactions. Desired import uses the live original
connection owner; later publication retains its separate protected control boundary.
"""

from __future__ import annotations

import asyncio
import base64
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import current_thread
from weakref import WeakKeyDictionary, ref

from psycopg.pq import TransactionStatus

from ai_support.configuration_admission import _record
from ai_support.configuration_review_evidence import read_configuration_review_evidence
from ai_support.contracts import canonical_json, strict_json

from .configuration_inputs import (
    MODEL_PROFILE,
    PUBLICATION_PROFILE,
    CanonicalRecord,
    PublicationLoaderInputs,
    capture_originals,
    check_cancellation,
    closed,
    digest,
    finite_window,
    hex_digest,
    identity,
    integer,
    loader_inputs,
    require,
    timestamp,
    utc,
    verify_originals,
)
from .coordination import PublicationLease
from .registry import _binding, _bounds, _clock, _deadline, _guard, _owner

HEAD_COLUMNS = (
    "revision",
    "desired_generation",
    "active_generation",
    "fence",
    "lease_uid",
    "holder_identity",
    "recovery_generation",
    "policy_sha256",
)
PENDING_KEYS = (
    "schema_version",
    "operation_id",
    "publication_id",
    "deployment_id",
    "environment_id",
    "configuration_digest",
    "release_manifest_digest",
    "desired_generation",
    "verification_id",
    "deployment_lock_id",
    "recovery_generation",
    "review_evidence_id",
    "review_policy_digest",
    "expected_active_digest",
    "designation_revision",
    "registration_id",
    "registration_revision",
    "boot_id",
    "boot_epoch",
    "runtime_digest",
    "expires_at",
    "mappings",
)


@contextmanager
def _transaction(connection, binding):
    require(connection.info.transaction_status == TransactionStatus.IDLE)
    binding = _binding(binding)
    with connection.transaction():
        started = time.monotonic()
        _bounds(connection)
        _owner(connection, binding)
        yield started
        _deadline(started)


def _head(connection, deployment_id, environment_id, *, lock=False):
    row = connection.execute(
        "SELECT revision,desired_generation,active_generation,fence,lease_uid,holder_identity,"
        "recovery_generation,policy_sha256 FROM aep.configuration_publication_heads "
        "WHERE deployment_id=%s AND environment_id=%s" + (" FOR UPDATE" if lock else ""),
        (identity(deployment_id), identity(environment_id)),
    ).fetchone()
    if row is None:
        return None
    value = dict(zip(HEAD_COLUMNS, row, strict=True))
    for key in ("revision", "desired_generation", "fence"):
        integer(value[key])
    if value["active_generation"] is not None:
        integer(value["active_generation"])
    return value


def _import(connection, deployment_id, environment_id, generation):
    row = connection.execute(
        "SELECT record,record_sha256,original_inputs,original_inputs_sha256 FROM aep.configuration_publication_imports "
        "WHERE deployment_id=%s AND environment_id=%s AND generation=%s",
        (deployment_id, environment_id, integer(generation)),
    ).fetchone()
    require(row is not None, "configuration_import_unavailable")
    record = CanonicalRecord(bytes(row[0]))
    require(record.digest == row[1] and digest(bytes(row[2])) == row[3])
    return record, PublicationLoaderInputs(bytes(row[2]))


def _active_configuration_digest(connection, *, deployment_id, environment_id):
    head = _head(connection, deployment_id, environment_id)
    if head is None or head["active_generation"] is None:
        return None
    record, _inputs = _import(connection, deployment_id, environment_id, head["active_generation"])
    return record.record["desired_revision"]["configuration_digest"]


@dataclass(frozen=True, slots=True, repr=False)
class ImportedConfiguration:
    canonical_bytes: bytes
    profile_bytes: bytes
    registry_bytes: bytes
    artifact_bytes_by_id: tuple[tuple[str, bytes], ...]
    loader_inputs: PublicationLoaderInputs
    project_model_publications: tuple
    active_publication_id: str | None = None

    @property
    def runtime_lock_sha256(self):
        """Packaged lock observed by the original authenticated artifact verifier."""
        from .configuration_inputs import hex_digest

        return hex_digest(self.record["runtime_lock_sha256"])

    @property
    def record(self):
        return strict_json(self.canonical_bytes)

    @property
    def reference(self):
        value = strict_json(self.canonical_bytes)
        return {
            "desired_revision": value["desired_revision"],
            "profile_sha256": value["profile_sha256"],
            "release_manifest_digest": value["release_manifest_digest"],
            "schema_sha256": value["schema_sha256"],
            "import_receipt_sha256": digest(self.canonical_bytes),
        }


def _read_imported_configuration(connection, *, deployment_id, environment_id, generation):
    from ai_support.configuration_project_models import parse_project_model_publications

    imported, loader = _import(connection, deployment_id, environment_id, generation)
    source = strict_json(loader.transport_bytes, max_bytes=32 * 1024**2)
    payload = base64.b64decode(source["bytes"]["raw_payload"], validate=True)
    profile = strict_json(payload)
    profile["spec"]["configuration_digest"] = imported.record["desired_revision"][
        "configuration_digest"
    ]
    profile["spec"]["release_manifest_digest"] = imported.record["release_manifest_digest"]
    raw_profile = canonical_json(profile)
    require(digest(raw_profile) == imported.record["profile_sha256"])
    return ImportedConfiguration(
        imported.canonical_bytes,
        raw_profile,
        base64.b64decode(source["bytes"]["raw_registry"], validate=True),
        tuple(
            (key, base64.b64decode(raw, validate=True))
            for key, raw in sorted(source["artifacts"].items())
        ),
        loader,
        tuple(
            strict_json(row.publication_bytes)
            for row in parse_project_model_publications(raw_payload=payload)
        ),
    )


def _read_active_configuration(connection, *, deployment_id, environment_id):
    head = _head(connection, deployment_id, environment_id)
    if head is None or head["active_generation"] is None:
        return None
    imported = _read_imported_configuration(
        connection,
        deployment_id=deployment_id,
        environment_id=environment_id,
        generation=head["active_generation"],
    )
    row = connection.execute(
        "SELECT publication_id FROM aep.configuration_publication_activations WHERE deployment_id=%s AND environment_id=%s AND generation=%s",
        (deployment_id, environment_id, head["active_generation"]),
    ).fetchone()
    require(row is not None)
    return replace(imported, active_publication_id=row[0])


_ASA_OBSERVATIONS = WeakKeyDictionary()


class _CurrentAsaSelection:
    """Owner-lifetime observation, never an input authority or reusable ticket.

    The publication was current at capture; later admission needs a fresh read.
    """

    __slots__ = ("__weakref__",)

    def __new__(cls):
        raise TypeError("ASA observations require original custody")

    def __repr__(self):
        return "<CurrentAsaSelection redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("ASA observations cannot be serialized")

    def __getstate__(self):
        raise TypeError("ASA observations cannot be serialized")

    def _value(self):
        from .configuration_database import _require_asa_owner

        require(self in _ASA_OBSERVATIONS)
        owner, selection, publication, import_digest, expires = _ASA_OBSERVATIONS[self]
        _require_asa_owner(owner())
        require(datetime.now(UTC) < expires)
        return selection, publication, import_digest

    @property
    def selection_bytes(self):
        return self._value()[0].selection_bytes

    @property
    def selection_digest(self):
        return self._value()[0].selection_digest

    @property
    def publication_bytes(self):
        return self._value()[1].canonical_bytes

    @property
    def publication_digest(self):
        return self._value()[1].digest

    @property
    def import_digest(self):
        return self._value()[2]


def _asa_publication(connection, *, deployment, environment, generation, imported, schema):
    from ai_support.configuration_native_resources import _validate

    row = connection.execute(
        "SELECT record,record_sha256,publication_id FROM aep.configuration_publication_activations "
        "WHERE deployment_id=%s AND environment_id=%s AND generation=%s",
        (deployment, environment, generation),
    ).fetchone()
    require(row is not None)
    publication = CanonicalRecord(bytes(row[0]))
    require(publication.digest == row[1])
    value, record = publication.record, imported.record
    closed(
        value,
        (
            "schema_version",
            "operation_id",
            "publication_id",
            "configuration_digest",
            "generation",
            "completion_sha256",
            "activation",
            "activated_at",
            "coverage_profile",
            "qualified_for_runtime",
        ),
    )
    activation = value["activation"]
    _validate("ConfigurationActivation", activation, schema)
    identity(value["operation_id"])
    identity(value["publication_id"])
    hex_digest(value["completion_sha256"])
    timestamp(value["activated_at"])
    require(
        type(value["schema_version"]) is int
        and value["schema_version"] == 1
        and value["publication_id"] == row[2]
        and integer(value["generation"]) == generation
        and value["coverage_profile"] == PUBLICATION_PROFILE
        and value["qualified_for_runtime"] is False
        and value["configuration_digest"] == record["desired_revision"]["configuration_digest"]
        and canonical_json(activation["desired_revision"])
        == canonical_json(record["desired_revision"])
        and activation["configuration_digest"] == value["configuration_digest"]
        and activation["release_manifest_digest"] == record["release_manifest_digest"]
        and activation["recovery_generation"] == record["recovery_generation"]
    )
    return publication


async def _observe_current_asa_selection(owner, *, tenant_id, application_project_id):
    from ai_support.configuration_admission import _timestamp
    from ai_support.configuration_artifacts import _schemas
    from ai_support.configuration_asa_selections import _parse
    from ai_support.configuration_native_resources import _scope
    from ai_support.native_profiles.current_review import _retained_base

    from .configuration_database import _require_asa_owner, _require_asa_worker
    from .installation_database_io import validate_payload

    proof = _require_asa_owner(owner)
    task = asyncio.current_task()
    require(task is not None and owner._busy and tuple(owner._workers) == (task,))
    original = validate_payload(strict_json(owner._lineage.payload_raw))
    original_identity = original["origin"]["identity"]
    deployment, environment = (
        original_identity["deployment_id"],
        original_identity["environment_id"],
    )
    _scope(tenant_id, application_project_id, environment)
    schema, _, raw_schema = _schemas()

    def capture():
        thread = current_thread()

        def check():
            _require_asa_worker(owner, proof, task, thread)

        check()
        with owner._original_transaction() as connection:
            require(
                connection.execute("SHOW transaction_isolation").fetchone() == ("read committed",)
            )
            head = _head(connection, deployment, environment, lock=True)
            check()
            require(head is not None and head["active_generation"] is not None)
            generation = integer(head["active_generation"])
            recovery = connection.execute(
                "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
                (deployment, environment),
            ).fetchone()
            check()
            require(recovery == (original_identity["recovery_generation"],))
            require(head["recovery_generation"] == recovery[0])
            imported, loader = _import(connection, deployment, environment, generation)
            check()
            require(imported.record["schema_sha256"] == digest(raw_schema))
            payload, _ = _retained_base(
                imported,
                loader,
                deployment=deployment,
                environment=environment,
                generation=generation,
                recovery=recovery[0],
            )
            entries = _parse(payload, expected_environment_id=environment, schema=schema)
            selected = [
                row
                for row in entries
                if (row.tenant_id, row.application_project_id)
                == (tenant_id, application_project_id)
            ]
            require(len(selected) == 1, "asa_selection_unavailable")
            selected = selected[0]
            expires = _timestamp(strict_json(selected.selection_bytes)["expires_at"])
            publication = _asa_publication(
                connection,
                deployment=deployment,
                environment=environment,
                generation=generation,
                imported=imported,
                schema=schema,
            )
            check()
            require(_head(connection, deployment, environment) == head)
            require(
                _asa_publication(
                    connection,
                    deployment=deployment,
                    environment=environment,
                    generation=generation,
                    imported=imported,
                    schema=schema,
                )
                == publication
            )
            require(
                connection.execute(
                    "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
                    (deployment, environment),
                ).fetchone()
                == recovery
            )
            require(_clock(connection) < expires)
            check()
        check()
        require(datetime.now(UTC) < expires)
        result = object.__new__(_CurrentAsaSelection)
        _ASA_OBSERVATIONS[result] = (ref(owner), selected, publication, imported.digest, expires)
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    _require_asa_owner(owner)
    result._value()
    return result


def _lease_current(connection, lease, deployment_id, environment_id, *, expected_fence=None):
    require(type(lease) is PublicationLease, "configuration_lease_unavailable")
    require((lease.deployment_id, lease.environment_id) == (deployment_id, environment_id))
    lease.check(_clock(connection))
    head = _head(connection, deployment_id, environment_id, lock=True)
    if expected_fence is not None:
        require(head is not None and head["fence"] == expected_fence)
        require(
            (head["lease_uid"], head["holder_identity"])
            == (lease.lease_uid, lease.holder_identity),
            "configuration_fence_changed",
        )
    return head


def _next_import(head, desired, expected_prior_generation):
    """Exact absence/next generation; the import receipt, not head equality, replays."""
    generation = integer(desired["generation"])
    if head is None:
        require(expected_prior_generation is None and generation == 1)
        return 1
    require(integer(expected_prior_generation) == head["desired_generation"])
    require(generation == expected_prior_generation + 1)
    return integer(head["fence"] + 1)


def _same_operation(row, request_sha256):
    if row is None:
        return None
    require(row[0] == request_sha256, "configuration_operation_conflict")
    record = CanonicalRecord(bytes(row[1]))
    require(record.digest == row[2])
    return record


async def _verify_originals_joined(original, capture, observed, *, model_profile_id, cancel_event):
    """Keep ASGI cancellation responsive while joining the fixed verifier owner."""
    check_cancellation(cancel_event)
    work = asyncio.to_thread(
        verify_originals,
        original,
        capture,
        observed,
        model_profile_id=model_profile_id,
        cancel_event=cancel_event,
    )
    try:
        task = asyncio.create_task(work)
    except BaseException:
        work.close()
        cancel_event.set()
        raise
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancel_event.set()
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
            except BaseException:
                break
        with suppress(BaseException):
            task.result()
        raise
    except BaseException:
        cancel_event.set()
        raise


async def _import_revision(
    owner,
    *,
    operation_id,
    review_evidence_id,
    evidence_artifact_id,
    original,
    model_profile_id,
    expected_prior_generation,
    coordination_owner,
    cancel_event,
):
    """Authenticate original component inputs and import by desired-head CAS.

    Only the live original connection owner calls this fixed orchestration.
    Desired policy content grants no current allocation or execution authority.
    """
    from .configuration_database import _ConfigurationDatabase

    require(type(owner) is _ConfigurationDatabase and owner._busy)
    require(cancel_event is owner._cancel)
    owner._local()
    check_cancellation(cancel_event)
    capture = capture_originals(
        original,
        operation_id=operation_id,
        review_evidence_id=review_evidence_id,
        evidence_artifact_id=evidence_artifact_id,
    )
    assembly, review, _blobs, _semantic, input_request, _artifacts, _paths = capture
    request = digest(
        canonical_json(
            {
                "original_request": input_request,
                "model_profile_id": identity(model_profile_id),
                "expected_prior_generation": expected_prior_generation,
                "registry": digest(original.raw_registry),
                "permissions": digest(original.raw_permission_catalog),
                "budget": digest(original.raw_tenant_budget_policy),
                "global_budget": digest(original.raw_global_budget_policy),
                "artifacts": {key: digest(raw) for key, raw in capture[5].items()},
            }
        )
    )
    _import_scope(owner, capture)
    await owner._refresh()
    prior, previous = await asyncio.to_thread(
        _lookup_import, owner, capture, operation_id, request, expected_prior_generation
    )
    owner._local()
    if prior is not None:
        return prior
    require(
        review["prior_desired_commit_sha"]
        == (previous["desired_revision"]["commit_sha"] if previous else None)
    )
    check_cancellation(cancel_event)
    observed = await read_configuration_review_evidence(**review)
    check_cancellation(cancel_event)
    verified, evidence, _retained, verification, selected, closure = await _verify_originals_joined(
        original, capture, observed, model_profile_id=model_profile_id, cancel_event=cancel_event
    )
    check_cancellation(cancel_event)
    _join_coordination(owner, coordination_owner, capture, verified)
    lease = await coordination_owner.publication_lease()
    _join_lease(owner, lease)
    check_cancellation(cancel_event)
    desired = strict_json(assembly["raw_revision"])
    inputs = loader_inputs(original, capture)
    await owner._refresh()
    record = await asyncio.to_thread(
        _commit_import,
        owner,
        capture=capture,
        operation_id=operation_id,
        request=request,
        original=original,
        desired=desired,
        inputs=inputs,
        expected_prior_generation=expected_prior_generation,
        lease=lease,
        verified=verified,
        evidence=evidence,
        verification=verification,
        selected=selected,
        closure=closure,
        cancel_event=cancel_event,
    )
    owner._local()
    return record


def _import_scope(owner, capture):
    """Join candidate scope to the authenticated original before any SQL lookup."""
    semantic = capture[3]
    authority = owner._lineage.originals.journal.installation.value
    initial = authority["intent"]
    require(
        (semantic["deployment_id"], semantic["environment_id"])
        == (initial["deployment_id"], initial["environment_id"]),
        "configuration_original_scope_changed",
    )
    pins = dict(authority["input_sha256"])
    require(
        digest(canonical_json(semantic["repository_binding_id"]))
        == pins["original.expected_repository_binding_id"],
        "configuration_original_scope_changed",
    )
    return semantic["deployment_id"], semantic["environment_id"]


def _join_coordination(owner, coordinator, capture, verified):
    from .coordination import _Coordinator

    require(type(coordinator) is _Coordinator, "configuration_lease_unavailable")
    authority = owner._lineage.originals.journal.installation.value
    target = authority["target"]
    assembly, _review, _blobs, semantic, *_rest = capture
    profile = strict_json(verified.profile_bytes)
    expected = {
        "deployment_id": semantic["deployment_id"],
        "environment_id": semantic["environment_id"],
        "operation_id": semantic["operation_id"],
        "owner_id": profile["metadata"]["owner"],
        "cluster_binding": profile["spec"]["cluster_binding"],
        "control_namespace": target["control_namespace"]["name"],
        "api_origin": target["api_origin"],
        "ca_sha256": target["ca_sha256"],
        "configuration_manifest_sha256": digest(assembly["raw_revision"]),
        "configuration_sha256": verified.configuration.payload_sha256,
        "profile_sha256": verified.profile_sha256,
        "release_manifest_sha256": verified.release.manifest.manifest_sha256,
    }
    require(profile["spec"]["namespace_bindings"]["control"] == expected["control_namespace"])
    require(coordinator._value == coordinator._intent.value())
    require(all(coordinator._value[key] == value for key, value in expected.items()))
    runtime = coordinator._reader.runtime
    require(
        (runtime.api_origin, runtime.namespace)
        == (expected["api_origin"], expected["control_namespace"])
    )
    owner._local()


def _join_lease(owner, lease):
    require(type(lease) is PublicationLease, "configuration_lease_unavailable")
    target = owner._lineage.originals.journal.installation.value["target"]
    require(
        lease.namespace_uid == target["control_namespace"]["uid"],
        "configuration_original_scope_changed",
    )
    owner._local()


def _lookup_import(owner, capture, operation_id, request, expected_prior_generation):
    deployment, environment = _import_scope(owner, capture)
    with owner._original_transaction() as connection:
        _guard(connection, deployment, environment)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_publication_imports WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            return prior, None
        head = _head(connection, deployment, environment)
        _next_import(head, strict_json(capture[0]["raw_revision"]), expected_prior_generation)
        previous = (
            _import(connection, deployment, environment, head["desired_generation"])[0].record
            if head
            else None
        )
    return None, previous


def _commit_import(
    owner,
    *,
    capture,
    operation_id,
    request,
    original,
    desired,
    inputs,
    expected_prior_generation,
    lease,
    verified,
    evidence,
    verification,
    selected,
    closure,
    cancel_event,
):
    deployment, environment = _import_scope(owner, capture)
    with owner._original_transaction() as connection:
        _guard(connection, deployment, environment)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_publication_imports WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            return prior
        head = _lease_current(connection, lease, deployment, environment)
        fence = _next_import(head, desired, expected_prior_generation)
        previous = (
            _import(connection, deployment, environment, head["desired_generation"])[0].record
            if head
            else None
        )
        require(
            capture[1]["prior_desired_commit_sha"]
            == (previous["desired_revision"]["commit_sha"] if previous else None),
            "configuration_ancestry_changed",
        )
        if head is None:
            initial = owner._lineage.originals.journal.installation.value["intent"]
            require(
                desired["commit_sha"] == initial["source_revision"]
                and desired["configuration_digest"] == initial["configuration_sha256"]
                and verified.release.manifest.manifest_sha256 == initial["release_sha256"],
                "configuration_initial_original_changed",
            )
        recovery = connection.execute(
            "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            (deployment, environment),
        ).fetchone()
        require(recovery is not None, "configuration_recovery_unavailable")
        if head is not None:
            require(head["recovery_generation"] == recovery[0], "configuration_recovery_changed")
        now = _clock(connection)
        record = CanonicalRecord(
            canonical_json(
                {
                    "schema_version": 1,
                    "operation_id": operation_id,
                    "request_sha256": request,
                    "deployment_id": deployment,
                    "environment_id": environment,
                    "desired_revision": desired,
                    "profile_sha256": verified.profile_sha256,
                    "schema_sha256": verified.schema_sha256,
                    "runtime_lock_sha256": selected["runtime_lock_sha256"],
                    "release_manifest_digest": verified.release.manifest.manifest_sha256,
                    "review_evidence": evidence,
                    "verification": verification,
                    "selected": selected,
                    "payload_digests": list(closure.payload_digests),
                    "payload_bytes": closure.payload_bytes,
                    "policy_sha256": digest(original.raw_tenant_budget_policy),
                    "recovery_generation": recovery[0],
                    "fence": fence,
                    "imported_at": utc(now),
                    "coverage_profile": MODEL_PROFILE,
                    "qualified_for_runtime": False,
                }
            )
        )
        check_cancellation(cancel_event)
        connection.execute(
            "INSERT INTO aep.configuration_publication_imports(deployment_id,environment_id,record,record_sha256,generation,operation_id,request_sha256,configuration_digest,original_inputs,original_inputs_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                deployment,
                environment,
                record.canonical_bytes,
                record.digest,
                desired["generation"],
                operation_id,
                request,
                desired["configuration_digest"],
                inputs.transport_bytes,
                digest(inputs.transport_bytes),
            ),
        )
        if head is None:
            connection.execute(
                "INSERT INTO aep.configuration_publication_heads(deployment_id,environment_id,revision,desired_generation,fence,lease_uid,holder_identity,recovery_generation,policy_sha256) VALUES(%s,%s,1,%s,%s,%s,%s,%s,%s)",
                (
                    deployment,
                    environment,
                    desired["generation"],
                    fence,
                    lease.lease_uid,
                    lease.holder_identity,
                    recovery[0],
                    record.record["policy_sha256"],
                ),
            )
        else:
            updated = connection.execute(
                "UPDATE aep.configuration_publication_heads SET revision=revision+1,desired_generation=%s,fence=%s,lease_uid=%s,holder_identity=%s,policy_sha256=%s WHERE deployment_id=%s AND environment_id=%s AND revision=%s",
                (
                    desired["generation"],
                    fence,
                    lease.lease_uid,
                    lease.holder_identity,
                    record.record["policy_sha256"],
                    deployment,
                    environment,
                    head["revision"],
                ),
            )
            require(updated.rowcount == 1)
        lease.check(_clock(connection))
        check_cancellation(cancel_event)
    return record


@dataclass(frozen=True, slots=True, repr=False)
class PendingPublication(CanonicalRecord):
    def __post_init__(self):
        super(PendingPublication, self).__post_init__()
        value = closed(self.record, PENDING_KEYS)
        require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        for key in (
            "desired_generation",
            "designation_revision",
            "registration_revision",
            "boot_epoch",
        ):
            integer(value[key])
        for key in (
            "configuration_digest",
            "release_manifest_digest",
            "review_policy_digest",
            "runtime_digest",
        ):
            hex_digest(value[key])
        if value["expected_active_digest"] is not None:
            hex_digest(value["expected_active_digest"])
        timestamp(value["expires_at"])
        require(type(value["mappings"]) is list and 1 <= len(value["mappings"]) <= 256)
        seen = set()
        ordered = []
        for row in value["mappings"]:
            closed(
                row,
                (
                    "declaration",
                    "expected_active_revision",
                    "expected_active_publication_id",
                    "qualification_valid_until",
                    "mapping_kind",
                ),
            )
            require(row["mapping_kind"] in ("new_or_changed", "active_carryover"))
            if row["mapping_kind"] == "new_or_changed":
                require(
                    timestamp(value["expires_at"]) <= timestamp(row["qualification_valid_until"])
                )
            else:
                require(
                    row["qualification_valid_until"] is None
                    and row["expected_active_revision"] is not None
                    and row["expected_active_publication_id"] is not None
                )
            declaration = row["declaration"]
            key = tuple(
                declaration[field]
                for field in ("tenant_id", "application_project_id", "configuration_id")
            )
            require(key not in seen)
            seen.add(key)
            ordered.append(key)
        require(ordered == sorted(ordered))


def _read_pending_publication(connection, *, deployment_id, environment_id, publication_id):
    row = connection.execute(
        "SELECT record,record_sha256 FROM aep.configuration_pending_publications WHERE deployment_id=%s AND environment_id=%s AND publication_id=%s",
        (identity(deployment_id), identity(environment_id), identity(publication_id)),
    ).fetchone()
    require(row is not None, "configuration_pending_unavailable")
    record = PendingPublication(bytes(row[0]))
    require(record.digest == row[1])
    require(
        (
            record.record["deployment_id"],
            record.record["environment_id"],
            record.record["publication_id"],
        )
        == (deployment_id, environment_id, publication_id)
    )
    return record


def read_pending_publication(connection, binding, *, deployment_id, environment_id, publication_id):
    with _transaction(connection, binding):
        return _read_pending_publication(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            publication_id=publication_id,
        )


def read_publication_loader_inputs(
    connection, binding, *, deployment_id, environment_id, publication_id
):
    with _transaction(connection, binding):
        return _read_publication_loader_inputs(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            publication_id=publication_id,
        )


def _read_publication_loader_inputs(connection, *, deployment_id, environment_id, publication_id):
    pending = _read_pending_publication(
        connection,
        deployment_id=deployment_id,
        environment_id=environment_id,
        publication_id=publication_id,
    )
    _record, inputs = _import(
        connection, deployment_id, environment_id, pending.record["desired_generation"]
    )
    return inputs


def _scopes(pending):
    return tuple(
        sorted(
            {
                (row["declaration"]["tenant_id"], row["declaration"]["application_project_id"])
                for row in pending.record["mappings"]
            }
        )
    )


def lock_pending_publication_authority(connection, pending, *, domain):
    from ai_support.model_configurations.qualification_publication import (
        PublisherAdmission,
        lock_project_authorities,
    )

    value = pending.record
    exact = _read_pending_publication(
        connection,
        deployment_id=value["deployment_id"],
        environment_id=value["environment_id"],
        publication_id=value["publication_id"],
    )
    require(exact.canonical_bytes == pending.canonical_bytes)
    row = connection.execute(
        "SELECT publisher_reference FROM aep.configuration_pending_publications WHERE deployment_id=%s AND environment_id=%s AND publication_id=%s",
        (value["deployment_id"], value["environment_id"], value["publication_id"]),
    ).fetchone()
    require(row is not None)
    publisher = PublisherAdmission.restore(domain, bytes(row[0]))
    lock_project_authorities(connection, publisher, _scopes(pending))
    return publisher


def lock_pending_publication_status_scopes(connection, pending):
    """Protected gateway metadata locks, never human/effect authorization.

    Caller authenticates the current designated gateway and exact boot/load.
    Historical publication status does not restore an expired human session.
    The only scopes come from the actual immutable signed publication row.
    """
    value = pending.record
    retained = _read_pending_publication(
        connection,
        deployment_id=value["deployment_id"],
        environment_id=value["environment_id"],
        publication_id=value["publication_id"],
    )
    require(retained.canonical_bytes == pending.canonical_bytes)
    scopes = _scopes(retained)
    for tenant in sorted({tenant for tenant, _project in scopes}):
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        connection.execute("SELECT set_config('aep.project_id','',true)")
        require(
            connection.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
            ).fetchone()
            is not None
        )
    for tenant, project in scopes:
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
        require(
            connection.execute(
                "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s FOR SHARE",
                (tenant, project),
            ).fetchone()
            is not None
        )


def lock_pending_publication_models(connection, pending):
    from ai_support.model_configurations.qualification_publication import lock_model_heads

    lock_model_heads(connection, tuple(row["declaration"] for row in pending.record["mappings"]))


def read_configuration_publication_status(connection, binding, *, deployment_id, environment_id):
    """Bounded protected metadata projection; no grants, originals or human refs."""
    with _transaction(connection, binding):
        head = _head(connection, deployment_id, environment_id)
        if head is None:
            return None
        desired, _loader = _import(
            connection, deployment_id, environment_id, head["desired_generation"]
        )
        return CanonicalRecord(
            canonical_json(
                {
                    "schema_version": 1,
                    "deployment_id": deployment_id,
                    "environment_id": environment_id,
                    "head_revision": head["revision"],
                    "desired_generation": head["desired_generation"],
                    "configuration_digest": desired.record["desired_revision"][
                        "configuration_digest"
                    ],
                    "active_configuration_digest": _active_configuration_digest(
                        connection, deployment_id=deployment_id, environment_id=environment_id
                    ),
                    "recovery_generation": head["recovery_generation"],
                    "fence": head["fence"],
                    "coverage_profile": desired.record["coverage_profile"],
                    "qualified_for_runtime": False,
                }
            )
        )


def assert_pending_publication_current(connection, pending):
    """SQL-only fence/desired/time check; authority/model/gateway locks already held."""
    from .configuration_verification import _current, _read_verification_grant

    value = pending.record
    exact = _read_pending_publication(
        connection,
        deployment_id=value["deployment_id"],
        environment_id=value["environment_id"],
        publication_id=value["publication_id"],
    )
    require(exact.canonical_bytes == pending.canonical_bytes)
    grant, state = _read_verification_grant(
        connection,
        deployment_id=value["deployment_id"],
        environment_id=value["environment_id"],
        verification_id=value["verification_id"],
    )
    current = _current(connection, grant, state, _clock(connection), dispatch=True)
    for key in (
        "configuration_digest",
        "release_manifest_digest",
        "desired_generation",
        "deployment_lock_id",
        "recovery_generation",
    ):
        require(current[key] == value[key])
    require(
        _active_configuration_digest(
            connection, deployment_id=value["deployment_id"], environment_id=value["environment_id"]
        )
        == value["expected_active_digest"]
    )
    _pending_fresh(pending, _clock(connection))


def _same_affected_set(expected, actual):
    """All impacted scopes, including unchanged predecessor mappings, are exact."""
    require(type(expected) is tuple and type(actual) is tuple)
    require(expected == actual, "configuration_publication_impact_changed")


def _pending_fresh(pending, now):
    value = pending.record
    require(now < timestamp(value["expires_at"]), "configuration_publication_expired")
    for row in value["mappings"]:
        if row["mapping_kind"] == "new_or_changed":
            require(
                now < timestamp(row["qualification_valid_until"]),
                "configuration_qualification_expired",
            )


def _declarations(imported):
    return tuple(strict_json(canonical_json(row)) for row in imported.project_model_publications)


def _publication_runtime(connection, publisher, imported, mappings):
    """Resolve runtime closure from authentic Q, never from a declaration flag."""
    from ai_support.model_configurations.qualification_reader import (
        _read_active_model_qualification,
        _read_model_qualification,
    )

    runtime = hex_digest(imported.record["selected"]["runtime_digest"])
    for row in mappings:
        entry = row["declaration"]
        require(row["mapping_kind"] in ("active_carryover", "new_or_changed"))
        reader = (
            _read_active_model_qualification
            if row["mapping_kind"] == "active_carryover"
            else _read_model_qualification
        )
        q = reader(
            connection,
            admission=publisher,
            deployment_id=imported.record["deployment_id"],
            environment_id=imported.record["environment_id"],
            qualification_id=entry["qualification_record_id"],
            tenant_id=entry["tenant_id"],
            application_project_id=entry["application_project_id"],
            configuration_id=entry["configuration_id"],
            revision=entry["configuration_revision"],
            candidate_digest=entry["candidate_digest"],
        )
        require(q.digest == entry["qualification_digest"])
        require(
            q.record["selected"]["runtime_digest"] == runtime
            and q.record["selected"]["runtime_lock_sha256"] == imported.runtime_lock_sha256,
            "configuration_runtime_closure_incompatible",
        )
    return runtime


def _impact_keys(imported):
    return tuple(
        sorted(
            (row["tenant_id"], row["application_project_id"], row["configuration_id"])
            for row in _declarations(imported)
        )
    )


async def prepare_pending_publication(
    connection,
    binding,
    *,
    deployment_id,
    environment_id,
    operation_id,
    verification_id,
    expected_active_digest,
    publisher,
    coordination_owner,
):
    """Derive a pending whole-P tuple from original declarations and real owners."""
    from ai_support.model_configurations import qualification_publication as models
    from ai_support.model_gateway import publication as gateway

    from .configuration_verification import _current, _read_verification_grant

    identity(operation_id)
    if expected_active_digest is not None:
        hex_digest(expected_active_digest)
    with _transaction(connection, binding):
        historical_grant, _historical_state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
        )
        generation = historical_grant.record["grant"]["desired_generation"]
        imported = _read_imported_configuration(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            generation=generation,
        )
        active = _read_active_configuration(
            connection, deployment_id=deployment_id, environment_id=environment_id
        )
    declarations = _declarations(imported)
    require(0 < len(declarations) <= 256)
    keys = _impact_keys(imported)
    # The initial selected profile adds mappings; removal cannot silently orphan
    # a predecessor association. A later removal contract needs its own owner.
    scopes = tuple(sorted({(row[0], row[1]) for row in keys}))
    request = digest(
        canonical_json(
            {
                "verification_id": verification_id,
                "import_sha256": digest(imported.canonical_bytes),
                "expected_active_digest": expected_active_digest,
            }
        )
    )
    with _transaction(connection, binding):
        models.lock_project_authorities(connection, publisher, scopes)
        _guard(connection, deployment_id, environment_id)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_pending_publications WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            models.lock_project_authorities(connection, publisher, scopes)
            return PendingPublication(prior.canonical_bytes)
    require(
        active is None or set(_impact_keys(active)) <= set(keys),
        "configuration_publication_impact_changed",
    )
    lease = await coordination_owner.publication_lease()
    with _transaction(connection, binding):
        models.lock_project_authorities(connection, publisher, scopes)
        _guard(connection, deployment_id, environment_id)
        current = _lease_current(connection, lease, deployment_id, environment_id)
        require(current is not None and current["desired_generation"] == generation)
        require(
            _active_configuration_digest(
                connection, deployment_id=deployment_id, environment_id=environment_id
            )
            == expected_active_digest
        )
        designated = gateway.lock_gateway(
            connection, deployment_id=deployment_id, environment_id=environment_id
        )
        models.lock_model_heads(connection, declarations)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_pending_publications WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            models.lock_project_authorities(connection, publisher, scopes)
            return PendingPublication(prior.canonical_bytes)
        exact = _read_imported_configuration(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            generation=current["desired_generation"],
        )
        require(exact.canonical_bytes == imported.canonical_bytes)
        _same_affected_set(keys, models.publication_impact(connection, publisher, exact))
        grant_record, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            lock=True,
        )
        grant = _current(connection, grant_record, state, _clock(connection), dispatch=True)
        require(grant_record.record["profile"] == PUBLICATION_PROFILE)
        require(
            grant["configuration_digest"]
            == exact.record["desired_revision"]["configuration_digest"]
            and grant["deployment_lock_id"] == lease.lease_name
        )
        mappings = models.prepare_publication_mappings(
            connection, publisher, exact, _clock(connection)
        )
        require(tuple(row["declaration"] for row in mappings) == declarations)
        runtime_digest = _publication_runtime(connection, publisher, exact, mappings)
        expiry = finite_window(grant, _clock(connection))
        for row in mappings:
            if row["mapping_kind"] == "new_or_changed":
                expiry = min(expiry, timestamp(row["qualification_valid_until"]))
        publication_id = "publication:" + digest(
            canonical_json([deployment_id, environment_id, operation_id, request])
        )
        value = {
            "schema_version": 1,
            "operation_id": operation_id,
            "publication_id": publication_id,
            "deployment_id": deployment_id,
            "environment_id": environment_id,
            **{
                key: grant[key]
                for key in (
                    "configuration_digest",
                    "release_manifest_digest",
                    "desired_generation",
                    "verification_id",
                    "deployment_lock_id",
                    "recovery_generation",
                )
            },
            "review_evidence_id": exact.record["review_evidence"]["review_evidence_id"],
            "review_policy_digest": exact.record["review_evidence"]["review_policy_digest"],
            "expected_active_digest": expected_active_digest,
            **designated,
            "runtime_digest": runtime_digest,
            "expires_at": utc(expiry),
            "mappings": list(mappings),
        }
        pending = PendingPublication(canonical_json(value))
        reference = publisher.reference_bytes()
        require(type(reference) is bytes and 0 < len(reference) <= 4096)
        connection.execute(
            "INSERT INTO aep.configuration_pending_publications(deployment_id,environment_id,record,record_sha256,publication_id,operation_id,request_sha256,generation,verification_id,publisher_reference) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                deployment_id,
                environment_id,
                pending.canonical_bytes,
                pending.digest,
                publication_id,
                operation_id,
                request,
                grant["desired_generation"],
                verification_id,
                reference,
            ),
        )
        models.validate_publication_models(
            connection, publisher, pending, mappings, _clock(connection)
        )
        models.lock_project_authorities(connection, publisher, scopes)
        _pending_fresh(pending, _clock(connection))
        lease.check(_clock(connection))
    return pending


async def activate_publication(
    connection,
    binding,
    *,
    deployment_id,
    environment_id,
    publication_id,
    operation_id,
    publisher,
    coordination_owner,
):
    """One transaction owns global/model/load cutover; no intermediate P head.

    Fixed cooperating owners perform SQL only. Every mapping is re-read under
    sorted project → deployment → gateway → connection → model → operation locks.
    """
    from ai_support.model_configurations import qualification_publication as models
    from ai_support.model_gateway import publication as gateway

    from .configuration_verification import (
        _read_completed_verification,
        _read_verification_grant,
        _require_current_policy,
    )

    identity(operation_id)
    with _transaction(connection, binding):
        captured = _read_pending_publication(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            publication_id=publication_id,
        )
    value = captured.record
    scopes = tuple(
        sorted(
            {
                (row["declaration"]["tenant_id"], row["declaration"]["application_project_id"])
                for row in value["mappings"]
            }
        )
    )
    request = digest(
        canonical_json({"publication_id": publication_id, "pending_sha256": captured.digest})
    )
    with _transaction(connection, binding):
        models.lock_project_authorities(connection, publisher, scopes)
        _guard(connection, deployment_id, environment_id)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_publication_activations WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            models.lock_project_authorities(connection, publisher, scopes)
            return prior
    lease = await coordination_owner.publication_lease()
    with _transaction(connection, binding):
        models.lock_project_authorities(connection, publisher, scopes)
        _guard(connection, deployment_id, environment_id)
        head = _lease_current(connection, lease, deployment_id, environment_id)
        gateway.lock_gateway(connection, deployment_id=deployment_id, environment_id=environment_id)
        expected_heads = models.lock_model_heads(
            connection, tuple(row["declaration"] for row in value["mappings"])
        )
        pending = _read_pending_publication(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            publication_id=publication_id,
        )
        require(pending.canonical_bytes == captured.canonical_bytes)
        prior = _same_operation(
            connection.execute(
                "SELECT request_sha256,record,record_sha256 FROM aep.configuration_publication_activations WHERE operation_id=%s",
                (operation_id,),
            ).fetchone(),
            request,
        )
        if prior is not None:
            # Historical receipt never rewinds global, model or loaded state.
            models.lock_project_authorities(connection, publisher, scopes)
            return prior
        _require_current_policy()
        require(head is not None and head["desired_generation"] == value["desired_generation"])
        require(head["recovery_generation"] == value["recovery_generation"])
        require(lease.lease_name == value["deployment_lock_id"])
        require(
            _active_configuration_digest(
                connection, deployment_id=deployment_id, environment_id=environment_id
            )
            == value["expected_active_digest"]
        )
        imported, _inputs = _import(
            connection, deployment_id, environment_id, head["desired_generation"]
        )
        require(
            imported.record["desired_revision"]["configuration_digest"]
            == value["configuration_digest"]
        )
        current_import = _read_imported_configuration(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            generation=head["desired_generation"],
        )
        expected_impact = tuple(
            sorted(
                (
                    row["declaration"]["tenant_id"],
                    row["declaration"]["application_project_id"],
                    row["declaration"]["configuration_id"],
                )
                for row in value["mappings"]
            )
        )
        _same_affected_set(
            expected_impact, models.publication_impact(connection, publisher, current_import)
        )
        grant, _state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=value["verification_id"],
        )
        require(grant.record["profile"] == PUBLICATION_PROFILE)
        completed = _read_completed_verification(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=value["verification_id"],
            reservation_id=grant.record["grant"]["budget"]["reservation_id"],
        )
        require(
            not completed.explicit_revocation
            and completed.recovery_generation == value["recovery_generation"]
        )
        completion = CanonicalRecord(canonical_json(completed.completion))
        require(
            completion.record["status"] == "succeeded"
            and completion.record["cleanup_status"] == "quiescent"
        )
        finite_window(grant.record["grant"], _clock(connection))
        _pending_fresh(pending, _clock(connection))
        models.validate_publication_models(
            connection, publisher, pending, value["mappings"], _clock(connection)
        )
        gateway.validate_publication_loads(
            connection, publication=pending, mappings=value["mappings"]
        )
        gateway.promote_publication_loads(
            connection, publication=pending, mappings=value["mappings"]
        )
        models.promote_publication_models(
            connection,
            mappings=tuple(row["declaration"] for row in value["mappings"]),
            expected_heads=expected_heads,
        )
        activation = {
            "release_manifest_digest": value["release_manifest_digest"],
            "configuration_digest": value["configuration_digest"],
            "expected_active_digest": value["expected_active_digest"],
            "deployment_lock_id": value["deployment_lock_id"],
            "recovery_generation": value["recovery_generation"],
            "desired_revision": current_import.record["desired_revision"],
            "verification_id": value["verification_id"],
        }
        _record("ConfigurationActivation", activation)
        receipt = CanonicalRecord(
            canonical_json(
                {
                    "schema_version": 1,
                    "operation_id": operation_id,
                    "publication_id": publication_id,
                    "configuration_digest": value["configuration_digest"],
                    "generation": value["desired_generation"],
                    "completion_sha256": completion.digest,
                    "activation": activation,
                    "activated_at": utc(_clock(connection)),
                    "coverage_profile": PUBLICATION_PROFILE,
                    "qualified_for_runtime": False,
                }
            )
        )
        connection.execute(
            "INSERT INTO aep.configuration_publication_activations(deployment_id,environment_id,record,record_sha256,operation_id,request_sha256,generation,publication_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                deployment_id,
                environment_id,
                receipt.canonical_bytes,
                receipt.digest,
                operation_id,
                request,
                value["desired_generation"],
                publication_id,
            ),
        )
        changed = connection.execute(
            "UPDATE aep.configuration_publication_heads SET revision=revision+1,active_generation=%s WHERE deployment_id=%s AND environment_id=%s AND revision=%s",
            (value["desired_generation"], deployment_id, environment_id, head["revision"]),
        )
        require(changed.rowcount == 1)
        models.lock_project_authorities(connection, publisher, scopes)
        _pending_fresh(pending, _clock(connection))
        finite_window(grant.record["grant"], _clock(connection))
        lease.check(_clock(connection))
    return receipt
