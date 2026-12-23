"""Original-owned pre-Job observations; no launch, policy or token effects."""

from __future__ import annotations

import asyncio
import base64
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import current_thread
from time import monotonic
from weakref import WeakKeyDictionary

import httpx
import psycopg

from ai_support.contracts import canonical_json, strict_json
from ai_support.http_client_custody import AsyncClientOwner
from ai_support.login_freshness import load_recovery_generation

from .configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    CanonicalRecord,
    PublicationLoaderInputs,
)
from .configuration_publication import _head, _import
from .control_launch_intent import (
    INTENT_BYTES,
    PLATFORM_BYTES,
    POLICY_BUNDLE_BYTES,
    POLICY_INPUT_BYTES,
    ControlLaunchIntent,
    ControlLaunchPlatformOriginal,
    digest,
    join_launch_originals,
    require,
)
from .inputs import timestamp
from .installation_database_io import validate_payload
from .installation_inputs import _capture
from .installation_intent_state import protected
from .installation_issuer import _joined
from .installation_originals import _source_digests, review_installation_originals
from .installation_target import InstallationTargetCleanupPending
from .installation_verification import _selection
from .kubernetes_ownership import _object, _Reader, _tls_bytes
from .ownership_inputs import ObjectPin
from .registry import _guard

_ORIGINALS = WeakKeyDictionary()
_LEAVES = (
    ("control-launch-intent.json", INTENT_BYTES),
    ("control-launch-platform-original.json", PLATFORM_BYTES),
    ("control-launch-policy-input.json", POLICY_INPUT_BYTES),
    ("control-launch-policy-bundle.json", POLICY_BUNDLE_BYTES),
    ("recovery.json", 8192),
)


@dataclass(frozen=True, slots=True, repr=False)
class _Provenance:
    pid: int
    thread: object
    loop: object
    connection: object


def _register_original(owner):
    """Called only after the real original context successfully opens."""
    from .configuration_database import _ConfigurationDatabase
    from .installation_database_authority import _DatabaseOriginals
    from .installation_observation import _Observation

    if (
        type(owner) is not _ConfigurationDatabase
        or type(owner._lineage) is not _Observation
        or type(owner._lineage.originals) is not _DatabaseOriginals
        or type(owner._opened_connection) is not psycopg.Connection
    ):
        # Registration cannot change the admission of existing observers.
        # A non-original test/detached owner receives no launch provenance.
        return
    owner._local()
    require(type(owner._opened_connection) is psycopg.Connection and owner not in _ORIGINALS)
    _ORIGINALS[owner] = _Provenance(
        os.getpid(), current_thread(), asyncio.get_running_loop(), owner._opened_connection
    )


def _invalidate_original(owner):
    _ORIGINALS.pop(owner, None)


def _entry(owner):
    """Public async entry admits only the original process/thread/event loop."""
    from .configuration_database import _ConfigurationDatabase

    require(type(owner) is _ConfigurationDatabase)
    proof = _ORIGINALS.get(owner)
    require(type(proof) is _Provenance and proof.pid == os.getpid())
    require(proof.thread is current_thread() and proof.loop is asyncio.get_running_loop())
    owner._local()
    require(owner._opened_connection is proof.connection and owner._connection is proof.connection)
    return proof


def _check(owner, proof, task):
    # The fixed worker legitimately changes threads; caller admission above does not.
    require(_ORIGINALS.get(owner) is proof and proof.pid == os.getpid())
    require(owner._opened_connection is proof.connection and owner._connection is proof.connection)
    require(
        owner._busy
        and tuple(owner._workers) == (task,)
        and not task.done()
        and task.get_loop() is proof.loop
    )
    owner._local()


def _pin(path, *, directory=False):
    from .configuration_database import _ConfigurationDatabase

    identity = _ConfigurationDatabase._identity(path, directory=directory)
    info = path.lstat()
    require(identity == (info.st_dev, info.st_ino, info.st_mode, info.st_uid))
    return identity if directory else (*identity, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True, slots=True, repr=False)
class _Files:
    root: object
    root_identity: tuple
    members: tuple

    def check(self):
        require(_pin(self.root, directory=True) == self.root_identity)
        for name, limit, raw, pin in self.members:
            path = self.root / name
            require(_pin(path) == pin and protected(path, limit) == raw and _pin(path) == pin)
        require(_pin(self.root, directory=True) == self.root_identity)

    def raw(self, name):
        return next(raw for key, _limit, raw, _pin_value in self.members if key == name)


def _files(owner):
    root = owner._lineage.originals.root
    root_identity = _pin(root, directory=True)
    members = []
    for name, limit in _LEAVES:
        owner._local()
        path = root / name
        pin = _pin(path)
        raw = protected(path, limit)
        require(_pin(path) == pin)
        members.append((name, limit, raw, pin))
    result = _Files(root, root_identity, tuple(members))
    result.check()
    return result


def _join_birth(owner, intent, files):
    value = intent.record
    originals = owner._lineage.originals
    authority = originals.journal.installation
    birth = authority.value["intent"]
    require(
        value["parent"]
        == dict(
            original_authority_sha256=digest(authority.raw),
            installation_locator_sha256=digest(owner._lineage.locator_raw),
            installation_id=birth["installation_id"],
            installation_operation_id=birth["operation_id"],
        )
    )
    require(value["scope"] == {key: birth[key] for key in ("deployment_id", "environment_id")})
    require(
        all(value["target"][key] == original for key, original in authority.value["target"].items())
    )
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    serving = value["serving"]
    require(serving["database_target"] == payload["target"])
    require(serving["recovery_file_sha256"] == digest(files.raw("recovery.json")))
    recovery = load_recovery_generation(files.root / "recovery.json").recovery_generation
    require(value["current"]["recovery_generation"] == recovery)
    materials = serving["materials"]
    for purpose, role in (
        ("application-runtime-password", "runtime"),
        ("application-control-password", "migration"),
    ):
        require(materials[purpose]["binding_ref"] == payload["binding"][role + "_secret_ref"])
    files.check()


@dataclass(frozen=True, slots=True, repr=False)
class _Snapshot:
    head: bytes
    imported: bytes
    loader: bytes
    recovery: str


def _capture_sql(owner, proof, task, intent, files):
    _check(owner, proof, task)
    value = intent.record
    scope, current = value["scope"], value["current"]
    deployment, environment = scope["deployment_id"], scope["environment_id"]
    with owner._original_transaction() as connection:
        _guard(connection, deployment, environment)
        _check(owner, proof, task)
        head = _head(connection, deployment, environment, lock=True)
        require(
            head is not None
            and head["revision"] == current["head_revision"]
            and head["desired_generation"] == current["desired_generation"]
        )
        imported, loader = _import(connection, deployment, environment, head["desired_generation"])
        recovery = connection.execute(
            "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
            (deployment, environment),
        ).fetchone()
        require(
            recovery is not None
            and recovery[0] == head["recovery_generation"] == current["recovery_generation"]
        )
        record = imported.record
        require(imported.digest == current["import_sha256"])
        require(record["deployment_id"] == deployment and record["environment_id"] == environment)
        require(record["desired_revision"]["generation"] == current["desired_generation"])
        require(
            record["desired_revision"]["configuration_digest"] == current["configuration_sha256"]
        )
        require(
            record["profile_sha256"] == current["profile_sha256"]
            and record["release_manifest_digest"] == current["release_manifest_sha256"]
        )
        require(record["recovery_generation"] == recovery[0])
        files.check()
        intent.check_time()
        _check(owner, proof, task)
        snapshot = _Snapshot(
            canonical_json(head), imported.canonical_bytes, loader.transport_bytes, recovery[0]
        )
    _check(owner, proof, task)
    return snapshot


def _join_current(intent, snapshot, original, selection, review, reviewed, verifier, cancel):
    from aep_deployment.control_selection import compile_control_selection

    from ai_support.native_profiles.current_review import _retained_base, _transport
    from ai_support.release_artifacts import _Payloads

    value = intent.record
    current, delivery = value["current"], value["delivery"]
    require(reviewed.input_sha256 == _source_digests(original, selection, review, verifier))
    imported = CanonicalRecord(snapshot.imported)
    loader = PublicationLoaderInputs(snapshot.loader)
    _retained_base(
        imported,
        loader,
        deployment=value["scope"]["deployment_id"],
        environment=value["scope"]["environment_id"],
        generation=current["desired_generation"],
        recovery=snapshot.recovery,
    )
    transport = _transport(loader)
    require(
        all(
            base64.b64decode(transport["bytes"][key], validate=True) == getattr(original, key)
            for key in LOADER_BYTES
        )
    )
    for key in LOADER_PUBLIC:
        expected = getattr(original, key)
        if type(expected) is bytes:
            expected = strict_json(expected)
        require(transport["public"][key] == expected)
    require(
        {key: base64.b64decode(raw, validate=True) for key, raw in transport["artifacts"].items()}
        == dict(original.artifact_bytes_by_id)
    )
    content = reviewed.content
    require(
        digest(content.plan) == current["plan_sha256"]
        and digest(content.profile) == current["profile_sha256"]
    )
    require(
        content.configuration_sha256 == current["configuration_sha256"]
        and content.manifest_sha256 == current["release_manifest_sha256"]
    )
    evidence = imported.record["review_evidence"]
    for key, expected in (
        ("review_evidence_id", review.review_evidence_id),
        ("repository_binding_id", review.expected_repository_binding_id),
        ("environment_id", review.expected_environment_id),
        ("commit_sha", reviewed.review.merge_commit_sha),
        ("configuration_digest", content.configuration_sha256),
        ("candidate_digest", reviewed.review.candidate_digest),
        ("review_policy_digest", reviewed.review.review_policy_digest),
        ("source", "direct_git"),
        ("review_status", "approved"),
        ("review_scope", strict_json(review.raw_expected_review_scope)),
    ):
        require(evidence[key] == expected)
    require(
        imported.record["schema_sha256"]
        == content.assembly.schema_sha256
        == reviewed.review.schema_sha256
    )
    selected = strict_json(
        compile_control_selection(
            profile_bytes=content.profile,
            release_manifest_bytes=original.raw_manifest,
            plan_bytes=content.plan,
            step_id=delivery["step_id"],
        ).canonical_bytes
    )
    expected = selected["selection"]
    require(selection.release_instance_id == delivery["release_instance_id"])
    for key in (
        "release_instance_id",
        "step_id",
        "namespace",
        "release_name",
        "owner_id",
        "cluster_binding",
    ):
        require(delivery[key] == expected[key])
    require(all(value["attempt"][key] == expected[key] for key in ("operation_id", "attempt_id")))
    release = strict_json(content.release)
    require(release["release_instance_id"] == delivery["release_instance_id"])
    bound = selected["delivery"]
    require(delivery["owner"]["delivery_owner_ref"] == bound["owner_ref"])
    require(delivery["chart_sha256"] == bound["chart_digest"])
    require(
        delivery["chart_archive_sha256"] == bound["chart_archive_digest"] == digest(content.chart)
    )
    require(delivery["values_sha256"] == bound["values_digest"] == digest(content.values))
    require(delivery["image"] == selected["image"]["reference"])
    values = strict_json(content.values)
    rows = [
        row
        for row in values["workloads"]
        if row["workload_id"] == "protected-control" and row["step_id"] == delivery["step_id"]
    ]
    require(len(rows) == 1)
    row = rows[0]
    require(
        row["kind"] == "Job"
        and row["object_name"] == delivery["planned"]["job_name"]
        and row["namespace"] == delivery["namespace"]
        and row["image"] == delivery["image"]
    )
    require(row["runtime"]["service_account_name"] == value["target"]["service_account"]["name"])
    require(
        row["runtime"]["volumes"][1]["source_name"] == delivery["planned"]["launch_secret_name"]
    )
    profile = strict_json(content.profile)
    binding = profile["spec"]["domain_databases"]["application"]
    for key, role in (
        ("application-runtime-password", "runtime"),
        ("application-control-password", "migration"),
    ):
        require(value["serving"]["materials"][key]["binding_ref"] == binding[role + "_secret_ref"])
    probe = value["serving"]["probe"]
    rows = [
        row
        for row in strict_json(original.raw_manifest)["artifacts"]
        if row["artifact_id"] == probe["template_artifact_id"]
    ]
    require(len(rows) == 1)
    artifact = rows[0]
    require(
        artifact["kind"] == "policy"
        and artifact["digest_kind"] == "blob"
        and artifact["digest"] == probe["template_sha256"]
        and artifact["digest"] in imported.record["payload_digests"]
    )
    payloads = _Payloads(original.artifact_root, dict(original.payload_paths), cancel_event=cancel)
    try:
        payloads.read(probe["template_sha256"], bytes_limit=1024**2, cancel_event=cancel)
    finally:
        os.close(payloads.root)
    return selected


async def _target(owner, proof, task, intent):
    _check(owner, proof, task)
    runtime = owner._lineage.runtime
    expected = intent.record["target"]
    require(
        runtime.api_origin == expected["api_origin"]
        and runtime.namespace == expected["control_namespace"]["name"]
    )
    ca = protected(runtime.ca_file, 65536)
    require(digest(ca) == expected["ca_sha256"])
    client = httpx.AsyncClient(
        verify=_tls_bytes(ca), timeout=3, follow_redirects=False, trust_env=False
    )
    custody = AsyncClientOwner(client, cleanup_seconds=5)
    reader = _Reader(client, runtime, owner._expires, owner._end)
    rows = []
    try:
        await client.__aenter__()
        for key in ("cluster_namespace", "control_namespace", "service_account"):
            _check(owner, proof, task)
            intent.check_time()
            pin = ObjectPin(**expected[key])
            namespace = runtime.namespace if key == "service_account" else None
            path = (
                f"/api/v1/namespaces/{namespace}/serviceaccounts/{pin.name}"
                if namespace
                else f"/api/v1/namespaces/{pin.name}"
            )
            value = await reader.get(path)
            rows.append(
                _object(value, pin, "ServiceAccount" if namespace else "Namespace", "v1", namespace)
            )
    finally:
        if not await custody.close():
            raise InstallationTargetCleanupPending(custody) from None
    _check(owner, proof, task)
    intent.check_time()
    require(digest(protected(runtime.ca_file, 65536)) == expected["ca_sha256"])
    return tuple(rows)


@dataclass(frozen=True, slots=True, repr=False)
class ControlLaunchObservation:
    """Detached bounded facts, never an authorization input."""

    canonical_bytes: bytes

    @property
    def record(self):
        return strict_json(self.canonical_bytes, max_bytes=32768)

    def __reduce_ex__(self, protocol):
        raise TypeError("Control launch observations cannot restore authority")


async def _observe(owner, *, current_inputs, current_selection, current_review, verifier):
    proof = _entry(owner)
    task = asyncio.current_task()
    _check(owner, proof, task)
    original, selection = _capture(current_inputs), _selection(current_selection)
    files = await asyncio.to_thread(_files, owner)
    intent = ControlLaunchIntent(files.raw("control-launch-intent.json"))
    platform = ControlLaunchPlatformOriginal(files.raw("control-launch-platform-original.json"))
    join_launch_originals(
        intent,
        platform,
        files.raw("control-launch-policy-input.json"),
        files.raw("control-launch-policy-bundle.json"),
    )
    intent.check_time()
    expiry = timestamp(intent.record["attempt"]["expires_at"])
    owner._expires = min(owner._expires, expiry)
    owner._end = min(owner._end, monotonic() + (expiry - datetime.now(UTC)).total_seconds())
    owner._lineage.end = owner._lineage.journal.end = owner._end
    await asyncio.to_thread(_join_birth, owner, intent, files)
    await owner._refresh()
    before = await asyncio.to_thread(_capture_sql, owner, proof, task, intent, files)
    first_target = await _target(owner, proof, task, intent)
    # Like the original birth verifier, this fixed private copy remains in the
    # caller-owned verification workspace; it contains no serving credential.
    directory = owner._directory.parent / "control-launch-current"
    directory.mkdir(mode=0o700)
    reviewed = await _joined(
        review_installation_originals(
            original_inputs=original,
            selection=selection,
            review_inputs=current_review,
            verifier=verifier,
            private_directory=directory,
            cancel_event=owner._stop,
            timeout_seconds=60,
        ),
        owner._stop,
        owner._end,
    )
    _check(owner, proof, task)
    selected = await asyncio.to_thread(
        _join_current,
        intent,
        before,
        original,
        selection,
        current_review,
        reviewed,
        verifier,
        owner._stop,
    )
    require(await _target(owner, proof, task, intent) == first_target)
    await owner._refresh()
    require(await asyncio.to_thread(_capture_sql, owner, proof, task, intent, files) == before)
    _check(owner, proof, task)
    intent.check_time()
    result = canonical_json(
        dict(
            version=1,
            kind="control_launch_observation",
            intent_sha256=intent.sha256,
            platform_sha256=digest(platform.canonical_bytes),
            current=intent.record["current"],
            attempt=intent.record["attempt"],
            selection_sha256=digest(canonical_json(selected)),
            target=[
                dict(name=row.name, uid=row.uid, resource_version=row.resource_version)
                for row in first_target
            ],
            helm_storage_name=intent.helm_storage_name,
            policy_semantics_verified=False,
            qualified_for_launch=False,
            qualified_for_runtime=False,
        )
    )
    require(len(result) <= 32768)
    return ControlLaunchObservation(result)


class _BorrowedLaunch:
    def __init__(self, owner, observation):
        self._owner, self._observation = owner, observation
        self._active = True

    @property
    def observation(self):
        require(self._active)
        _entry(self._owner)
        return self._observation

    def __repr__(self):
        return "<PrivateControlLaunchObservation redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Control launch borrower cannot be serialized")


@asynccontextmanager
async def borrow_original_control_launch(
    *,
    environment_root,
    private_directory,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    current_inputs,
    current_selection,
    current_review,
    cancel_event,
    expires_at,
):
    """Construct one original database internally; accept no caller owner or SQL."""
    from .configuration_database import original_configuration_database

    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    intent = ControlLaunchIntent(
        protected(environment_root / "control-launch-intent.json", INTENT_BYTES)
    )
    intent.check_time()
    cutoff = min(
        expires_at,
        timestamp(intent.record["attempt"]["expires_at"]),
        datetime.now(UTC) + timedelta(seconds=60),
    )
    async with original_configuration_database(
        environment_root=environment_root,
        private_directory=private_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=cutoff,
    ) as owner:
        observation = await owner.observe_control_launch_intent(
            current_inputs=current_inputs,
            current_selection=current_selection,
            current_review=current_review,
            verifier=verifier,
        )
        require(observation.record["intent_sha256"] == intent.sha256)
        borrowed = _BorrowedLaunch(owner, observation)
        try:
            yield borrowed
        finally:
            borrowed._active = False
