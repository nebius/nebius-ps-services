"""Issuer boundaries with declared unit substitutes; not native issuance proof."""

import asyncio
import dataclasses
import fcntl
import hashlib
import os
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from tests.fixtures.lifecycle_identity import protected
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_installation_originals import original as original
from tests.unit.test_installation_originals import preflight as preflight
from tests.unit.test_installation_witness import witness_owner as witness_owner
from tests.unit.test_installation_witness import world as world

from ai_support.configuration_review_reader import ReviewCleanupPending
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_intent_state as state_owner
from ai_support.deployment_control import installation_issuer as issuer
from ai_support.deployment_control.installation_git import InstallationGit
from ai_support.deployment_control.installation_intent import ReservationObservation
from ai_support.deployment_control.installation_originals import (
    InstallationReviewObservation,
    ReviewedInstallationOriginals,
    _source_digests,
)
from ai_support.deployment_control.installation_target import (
    InstallationTargetCleanupPending,
    InstallationTargetObservation,
)
from ai_support.deployment_control.installation_witness import InstallationCleanupPending
from ai_support.deployment_control.kubernetes_ownership import ObservedObject
from ai_support.http_client_custody import AsyncClientOwner
from ai_support.login_credentials import KubernetesRuntime


@pytest.fixture
def issuance(preflight, witness_owner, tmp_path, monkeypatch):
    """Actual publication with explicit unit substitutes for expensive remote owners."""
    root = tmp_path / "environment"
    root.mkdir(mode=0o700)
    original = preflight.kwargs["original_inputs"]
    selection = preflight.kwargs["selection"]
    review = preflight.kwargs["review_inputs"]
    repository = {
        "binding_id": review.expected_repository_binding_id,
        "service_binding_id": "source-service",
        "environment_id": review.expected_environment_id,
        "target_branch": "main",
        "allowed_config_paths": [review.application_directory],
    }
    service = {"binding_id": "source-service"}
    review = dataclasses.replace(
        review,
        raw_repository_binding=canonical_json(repository),
        raw_service_binding=canonical_json(service),
    )
    plan = {
        "owner_id": "platform",
        "deployment_id": original.expected_deployment_id,
        "cluster_binding": "cluster",
        "configuration_digest": preflight.content.configuration_sha256,
        "release_manifest_digest": preflight.content.manifest_sha256,
    }
    release = {
        "release_instance_id": selection.release_instance_id,
        "mode": "install",
        "chart_id": "chart:aep",
        "namespace": "control",
        "release_name": "aep",
        "delivery_owner": "helm",
        "owner_id": "platform",
        "cluster_binding": "cluster",
    }
    profile = {
        "metadata": {"name": original.expected_deployment_id, "owner": "platform"},
        "spec": {
            "namespace_bindings": {"control": "control"},
            "cluster_binding": "cluster",
            "configuration_repositories": [repository],
            "services": [service],
        },
    }
    original = dataclasses.replace(original, raw_plan=canonical_json(plan))
    content = dataclasses.replace(
        preflight.content,
        profile=canonical_json(profile),
        plan=original.raw_plan,
        release=canonical_json(release),
        assembly=SimpleNamespace(
            configuration=SimpleNamespace(revision_bytes=original.raw_revision)
        ),
    )
    observation = InstallationReviewObservation(
        **{
            f.name: getattr(preflight.observation, f.name)
            for f in dataclasses.fields(InstallationReviewObservation)
        }
    )
    verifier = preflight.kwargs["verifier"]
    digests = _source_digests(original, selection, review, verifier)
    ca = witness_owner._storage._ca
    ca_file = protected(tmp_path / "issuer-ca.pem", ca)
    credential = protected(tmp_path / "git-credential", b"unit:credential")
    token = protected(tmp_path / "target-token", b"unit-target")
    runtime = KubernetesRuntime("https://target.invalid", "control", ca_file, token)
    target = {
        "api_origin": runtime.api_origin,
        "ca_sha256": hashlib.sha256(ca).hexdigest(),
        "cluster_namespace": {"name": "kube-system", "uid": "00000000-0000-4000-8000-000000000003"},
        "control_namespace": {"name": "control", "uid": "00000000-0000-4000-8000-000000000004"},
    }
    intent = {
        "installation_id": "00000000-0000-4000-8000-000000000001",
        "operation_id": "00000000-0000-4000-8000-000000000002",
        "created_at": "2026-12-06T00:00:00Z",
        "cluster_uid": target["cluster_namespace"]["uid"],
        "deployment_id": original.expected_deployment_id,
        "environment_id": original.expected_environment_id,
        "release_namespace": "control",
        "release_name": "aep",
        "control_namespace": "control",
        "source_revision": observation.merge_commit_sha,
        "release_sha256": content.manifest_sha256,
        "configuration_sha256": content.configuration_sha256,
        "owner": "helm",
        "recovery_references": ["custodian-original"],
    }
    authority = {
        "format": "aep.installation-original-authority.v1",
        "intent": intent,
        "repository": {
            "url": "https://inventory.invalid/repo.git",
            "ref": "refs/heads/installations",
            "prefix": "inventory",
        },
        "expected_head": intent["source_revision"],
        "witness": witness_owner._location(),
        "target": target,
        "input_sha256": [list(row) for row in digests],
        "git_ca_sha256": hashlib.sha256(ca).hexdigest(),
    }
    transport = {
        "git_executable": "/usr/bin/git",
        "git_exec_path": "/usr/bin",
        "ca_file": str(ca_file),
        "credential_file": str(credential),
    }
    protected(root / "original-authority.json", canonical_json(authority))
    protected(root / "transport.json", canonical_json(transport))
    w = SimpleNamespace(
        root=root,
        authority=authority,
        transport=transport,
        content=content,
        observation=observation,
        digests=digests,
        calls=[],
        target_mutation=None,
        review_mutation=None,
        before_reserve=None,
    )
    w.kwargs = dict(
        environment_root=root,
        private_directory=preflight.kwargs["private_directory"],
        runtime=runtime,
        witness=witness_owner,
        original_inputs=original,
        selection=selection,
        review_inputs=review,
        verifier=verifier,
        cancel_event=threading.Event(),
    )

    async def reviewed(**kwargs):
        w.calls.append("review")
        if w.review_mutation:
            w.review_mutation()
        return ReviewedInstallationOriginals(w.content, w.observation, w.digests, "start", "end")

    async def observed(runtime, expected_file):
        w.calls.append("target")
        raw = expected_file.read_bytes()
        expected = strict_json(raw)
        now = datetime.now(UTC)
        result = InstallationTargetObservation(
            intent["deployment_id"],
            intent["environment_id"],
            runtime.api_origin,
            target["ca_sha256"],
            hashlib.sha256(raw).hexdigest(),
            *(
                ObservedObject(**target[name], resource_version="opaque")
                for name in ("cluster_namespace", "control_namespace")
            ),
            now,
            now,
            0.0,
            datetime.fromisoformat(expected["expires_at"]),
        )
        return w.target_mutation(result) if w.target_mutation else result

    def consume(root, key, *, cancel_event, witness):
        w.calls.append("reserve")
        if w.before_reserve:
            w.before_reserve()
        with state_owner.original_state(root, key) as state:
            assert state.value["intent"] == w.authority["intent"]
        return ReservationObservation("observed", intent["operation_id"], "b" * 40)

    monkeypatch.setattr(issuer, "review_installation_originals", reviewed)
    monkeypatch.setattr(issuer, "observe_installation_target", observed)
    monkeypatch.setattr(issuer, "reserve_intent", consume)
    return w


def run(w):
    return asyncio.run(issuer.issue_installation_intent(**w.kwargs))


def test_issuer_publishes_exact_original_then_resumes_without_reset(issuance, tmp_path):
    w = issuance
    assert run(w).outcome == "observed"
    key = state_owner.target_key(w.authority["intent"])
    path, lock = w.root / (key + ".json"), w.root / (key + ".lock")
    raw, inode = path.read_bytes(), lock.stat().st_ino
    with state_owner.original_state(w.root, key) as state:
        state.update("prepared", "b" * 40)
        state.update("dispatched", "b" * 40)
    prepared = path.read_bytes()
    workspace = tmp_path / "second-private"
    workspace.mkdir(mode=0o700)
    w.kwargs["private_directory"] = workspace
    assert run(w).outcome == "observed"
    assert path.read_bytes() == prepared and lock.stat().st_ino == inode
    assert strict_json(raw)["phase"] == "bound" and w.calls == ["review", "target", "reserve"] * 2


@pytest.mark.parametrize(
    "field", ["raw_plan", "raw_registry", "configuration_trust_policy", "release_trust_policy"]
)
def test_any_pinned_original_substitution_refuses_before_io(issuance, field):
    w = issuance
    w.kwargs["original_inputs"] = dataclasses.replace(
        w.kwargs["original_inputs"], **{field: b'{"changed":true}'}
    )
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == [] and sorted(p.name for p in w.root.iterdir()) == [
        "original-authority.json",
        "transport.json",
    ]


@pytest.mark.parametrize(
    "case",
    [
        "missing_pair",
        "extra_pair",
        "reordered_pairs",
        "witness",
        "target_uid",
        "target_origin",
        "ca",
        "head",
        "transport",
        "unknown_field",
    ],
)
def test_original_root_contradictions_refuse_before_io(issuance, case):
    w = issuance
    if case == "missing_pair":
        w.authority["input_sha256"].pop()
    elif case == "extra_pair":
        w.authority["input_sha256"].append(["extra", "1" * 64])
    elif case == "reordered_pairs":
        w.authority["input_sha256"].reverse()
    elif case == "witness":
        w.authority["witness"]["namespace"] = "other"
    elif case == "target_uid":
        w.authority["target"]["cluster_namespace"]["uid"] = w.authority["target"][
            "control_namespace"
        ]["uid"]
    elif case == "target_origin":
        w.authority["target"]["api_origin"] = "https://other.invalid"
    elif case == "ca":
        w.authority["git_ca_sha256"] = "0" * 64
    elif case == "head":
        w.authority["expected_head"] = "a" * 40
    elif case == "transport":
        w.transport["credential_file"] = "relative"
    elif case == "unknown_field":
        w.authority["approved"] = True
    (w.root / "original-authority.json").write_bytes(canonical_json(w.authority))
    (w.root / "transport.json").write_bytes(canonical_json(w.transport))
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == []


@pytest.mark.parametrize(
    "case",
    [
        "source",
        "revision",
        "configuration",
        "release",
        "release_name",
        "owner",
        "repository",
        "service",
        "control",
        "same_ref",
        "prefix",
        "target",
    ],
)
def test_actual_owner_correspondence_rejects_before_reservation_creation(issuance, case):
    w = issuance
    if case == "source":
        w.observation = dataclasses.replace(w.observation, merge_commit_sha="a" * 40)
    elif case == "revision":
        w.content.assembly.configuration.revision_bytes = canonical_json({"commit_sha": "a" * 40})
    elif case == "configuration":
        w.content = dataclasses.replace(w.content, configuration_sha256="a" * 64)
    elif case == "release":
        w.content = dataclasses.replace(w.content, manifest_sha256="a" * 64)
    elif case in {"release_name", "owner"}:
        release = strict_json(w.content.release)
        release["release_name" if case == "release_name" else "delivery_owner"] = "different"
        w.content = dataclasses.replace(w.content, release=canonical_json(release))
    elif case in {"repository", "service", "control"}:
        profile = strict_json(w.content.profile)
        if case == "repository":
            profile["spec"]["configuration_repositories"][0]["target_branch"] = "different"
        elif case == "service":
            profile["spec"]["services"][0]["extra"] = True
        else:
            profile["spec"]["namespace_bindings"]["control"] = "different"
        w.content = dataclasses.replace(w.content, profile=canonical_json(profile))
    elif case == "same_ref":
        w.authority["repository"]["ref"] = "refs/heads/main"
    elif case == "prefix":
        w.authority["repository"]["prefix"] = w.kwargs["review_inputs"].application_directory
    elif case == "target":
        w.target_mutation = lambda r: dataclasses.replace(r, api_origin="https://other.invalid")
    (w.root / "original-authority.json").write_bytes(canonical_json(w.authority))
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == ["review", "target"]
    assert sorted(p.name for p in w.root.iterdir()) == ["original-authority.json", "transport.json"]


@pytest.mark.parametrize("filename", ["original-authority.json", "transport.json"])
def test_changed_original_files_during_observation_refuse_publication(issuance, filename):
    w = issuance
    w.review_mutation = lambda: (w.root / filename).write_bytes(b"{}")
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == ["review", "target"] and len(tuple(w.root.iterdir())) == 2


def test_missing_original_state_after_existing_lock_is_never_recreated(world):
    world.path.unlink()
    original_lock = os.stat(world.root / (world.key + ".lock"))
    with pytest.raises(state_owner.IntentError):
        state_owner._publish_initial(world.root, world.key, canonical_json(world.original))
    assert not world.path.exists()
    assert os.stat(world.root / (world.key + ".lock")).st_ino == original_lock.st_ino


@pytest.mark.parametrize("phase", ["bound", "prepared", "dispatched", "observed"])
def test_publication_preserves_every_matching_existing_phase(world, phase):
    candidate = "b" * 40
    with state_owner.original_state(world.root, world.key) as state:
        for step in ("prepared", "dispatched", "observed"):
            if state.value["phase"] == phase:
                break
            state.update(step, candidate)
    before = world.path.read_bytes()
    state_owner._publish_initial(world.root, world.key, canonical_json(world.original))
    assert world.path.read_bytes() == before


@pytest.mark.parametrize("case", ["missing_lock", "malformed", "foreign", "held_lock"])
def test_partial_foreign_or_contended_state_never_changes(world, case):
    lock_path = world.root / (world.key + ".lock")
    fd = None
    if case == "missing_lock":
        lock_path.unlink()
    elif case == "malformed":
        world.path.write_bytes(b"partial")
    elif case == "foreign":
        value = strict_json(world.path.read_bytes())
        value["intent"]["operation_id"] = "00000000-0000-4000-8000-000000000099"
        world.path.write_bytes(canonical_json(value))
    elif case == "held_lock":
        fd = os.open(lock_path, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    before = world.path.read_bytes()
    try:
        with pytest.raises(state_owner.IntentError):
            state_owner._publish_initial(world.root, world.key, canonical_json(world.original))
    finally:
        if fd is not None:
            os.close(fd)
    assert world.path.read_bytes() == before
    if case == "missing_lock":
        assert not lock_path.exists()


@pytest.mark.parametrize("failure", [1, 2, 3, 4])
def test_publication_fsync_ambiguity_retains_original_lock_and_never_consumes(
    issuance, monkeypatch, failure
):
    w = issuance
    fsync, calls = state_owner.os.fsync, []

    def fail(fd):
        calls.append(fd)
        if len(calls) == failure:
            raise OSError("unit-fsync-failure")
        fsync(fd)

    original_publish = issuer._publish_initial

    def publish(*args):
        with monkeypatch.context() as patch:
            patch.setattr(state_owner.os, "fsync", fail)
            original_publish(*args)

    monkeypatch.setattr(issuer, "_publish_initial", publish)
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    key = state_owner.target_key(w.authority["intent"])
    lock = w.root / (key + ".lock")
    assert lock.exists() and w.calls == ["review", "target"]
    inode = lock.stat().st_ino
    if not (w.root / (key + ".json")).exists():
        raw = canonical_json(
            {
                "format": "aep.installation-reservation.v3",
                "custody_directory": str(w.root),
                "intent": w.authority["intent"],
                "repository": w.authority["repository"],
                "expected_head": w.authority["expected_head"],
                "witness": w.authority["witness"],
                "transport": dict(w.transport, ca_sha256=w.authority["git_ca_sha256"]),
                "phase": "bound",
                "candidate_commit": None,
            }
        )
        with pytest.raises(state_owner.IntentError):
            state_owner._publish_initial(w.root, key, raw)
    assert lock.stat().st_ino == inode


def test_competing_initial_publications_do_not_replace_the_winner_lock(world, monkeypatch):
    world.path.unlink()
    lock_path = world.root / (world.key + ".lock")
    lock_path.unlink()
    opened, release, finished = threading.Event(), threading.Event(), threading.Event()
    original_open, errors = state_owner.os.open, []

    def opening(path, flags, *args, **kwargs):
        fd = original_open(path, flags, *args, **kwargs)
        if path == world.key + ".lock" and flags & os.O_EXCL:
            opened.set()
            assert release.wait(2)
        return fd

    monkeypatch.setattr(state_owner.os, "open", opening)
    raw = canonical_json(world.original)

    def publish():
        try:
            state_owner._publish_initial(world.root, world.key, raw)
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    worker = threading.Thread(target=publish)
    worker.start()
    try:
        assert opened.wait(2)
        inode = lock_path.stat().st_ino
        with pytest.raises(state_owner.IntentError):
            state_owner._publish_initial(world.root, world.key, raw)
    finally:
        release.set()
        worker.join(2)
    assert finished.is_set() and not worker.is_alive() and errors == []
    assert lock_path.stat().st_ino == inode and world.path.read_bytes() == raw


@pytest.mark.parametrize("stage", ["review", "target", "reservation"])
def test_issuer_preserves_actual_cleanup_owner(issuance, monkeypatch, stage):
    w = issuance

    async def exercise():
        client = httpx.AsyncClient(trust_env=False)
        await client.__aenter__()
        retained = AsyncClientOwner(client, cleanup_seconds=1)
        error = (
            ReviewCleanupPending(retained)
            if stage == "review"
            else InstallationTargetCleanupPending(retained)
            if stage == "target"
            else InstallationCleanupPending(w.kwargs["witness"])
        )

        async def fail(*args, **kwargs):
            raise error

        def blocking_fail(*args, **kwargs):
            raise error

        if stage == "review":
            monkeypatch.setattr(issuer, "review_installation_originals", fail)
        elif stage == "target":
            monkeypatch.setattr(issuer, "observe_installation_target", fail)
        else:
            monkeypatch.setattr(issuer, "reserve_intent", blocking_fail)
        try:
            with pytest.raises(type(error)) as caught:
                await issuer.issue_installation_intent(**w.kwargs)
            assert caught.value is error and caught.value.owner is error.owner
            assert "credential" not in str(caught.value)
        finally:
            assert await retained.close()

    asyncio.run(exercise())


def test_repeated_cancellation_joins_reservation_thread(issuance, monkeypatch):
    w = issuance
    entered, cancelled, release, finished = (threading.Event() for _ in range(4))

    def consume(*args, cancel_event, **kwargs):
        try:
            entered.set()
            assert cancel_event.wait(2)
            cancelled.set()
            assert release.wait(2)
            raise state_owner.IntentError()
        finally:
            finished.set()

    monkeypatch.setattr(issuer, "reserve_intent", consume)

    async def exercise():
        task = asyncio.create_task(issuer.issue_installation_intent(**w.kwargs))
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(0)
                task.cancel()
                while not cancelled.is_set():
                    await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done() and not finished.is_set()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert finished.is_set()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "case", ["missing", "symlink", "permissions", "duplicate", "target_expiry"]
)
def test_fixed_authority_custody_and_closed_shape_before_io(issuance, case):
    w = issuance
    path = w.root / "original-authority.json"
    if case == "missing":
        path.unlink()
    elif case == "permissions":
        path.chmod(0o644)
    elif case == "symlink":
        destination = w.root / "other.json"
        path.rename(destination)
        path.symlink_to(destination)
    elif case == "duplicate":
        path.write_bytes(
            b'{"format":"aep.installation-original-authority.v1",' + path.read_bytes()[1:]
        )
    elif case == "target_expiry":
        w.authority["target"]["expires_at"] = "2100-01-01T00:00:00Z"
        path.write_bytes(canonical_json(w.authority))
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == []


def test_expired_target_observation_never_publishes_original_state(issuance):
    w = issuance
    w.target_mutation = lambda result: dataclasses.replace(
        result, expires_at=datetime(2000, 1, 1, tzinfo=UTC)
    )
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert w.calls == ["review", "target"] and len(tuple(w.root.iterdir())) == 2


def test_original_git_ca_pin_survives_change_after_final_issuer_recheck(issuance, monkeypatch):
    """Actual Git owner capture, with a declared stop at its first process boundary."""
    w = issuance
    replacement = certificate_material()[0]
    assert hashlib.sha256(replacement).hexdigest() != w.authority["git_ca_sha256"]
    publish = issuer._publish_initial
    processes = []

    def swap_after_recheck(*args):
        publish(*args)
        w.kwargs["runtime"].ca_file.write_bytes(replacement)

    def first_process(git, *args, **kwargs):
        processes.append(hashlib.sha256((git.directory / "ca.pem").read_bytes()).hexdigest())
        raise state_owner.IntentError()  # Unit boundary: never start a Git process.

    def actual_capture(root, key, *, cancel_event, witness):
        with state_owner.original_state(root, key) as state, InstallationGit(state, cancel_event):
            pass

    monkeypatch.setattr(issuer, "_publish_initial", swap_after_recheck)
    monkeypatch.setattr(issuer, "reserve_intent", actual_capture)
    monkeypatch.setattr(InstallationGit, "run", first_process)
    with pytest.raises(issuer.InstallationIssuanceError):
        run(w)
    assert processes == [], "Unapproved replacement CA reached the actual Git process boundary"
    assert not tuple(w.root.glob(".installation-git-*"))


@pytest.mark.parametrize("case", ["v2", "missing", "uppercase", "boolean"])
def test_original_state_requires_closed_v3_git_ca_pin(world, case):
    value = strict_json(world.path.read_bytes())
    if case == "v2":
        value["format"] = "aep.installation-reservation.v2"
    elif case == "missing":
        del value["transport"]["ca_sha256"]
    elif case == "uppercase":
        value["transport"]["ca_sha256"] = "A" * 64
    else:
        value["transport"]["ca_sha256"] = True
    with pytest.raises(state_owner.IntentError):
        state_owner.validate(canonical_json(value), world.root, world.key)


@pytest.mark.parametrize("cutoff", ["expiry", "deadline", "cancel"])
def test_final_recheck_crossing_cutoff_cannot_publish_state(issuance, monkeypatch, cutoff):
    """Actual protected recheck/publication, with deterministic clock/event fault."""
    w = issuance
    values = w.kwargs
    authority, *_ = issuer._load_authority(
        values["environment_root"],
        values["runtime"],
        values["witness"],
        values["original_inputs"],
        values["selection"],
        values["review_inputs"],
        values["verifier"],
    )
    expires = datetime.now(UTC) + timedelta(seconds=60)
    deadline = issuer.monotonic() + 300
    actual_check, actual_monotonic = issuer._recheck_authority, issuer.monotonic
    crossed, cancel = threading.Event(), threading.Event()

    def recheck(*args):
        actual_check(*args)
        crossed.set()
        if cutoff == "cancel":
            cancel.set()

    def now(_tz):
        return expires if crossed.is_set() and cutoff == "expiry" else datetime.now(UTC)

    monkeypatch.setattr(issuer, "_recheck_authority", recheck)
    monkeypatch.setattr(issuer, "datetime", SimpleNamespace(now=now))
    monkeypatch.setattr(
        issuer,
        "monotonic",
        lambda: deadline if crossed.is_set() and cutoff == "deadline" else actual_monotonic(),
    )
    with pytest.raises((state_owner.IntentError, RuntimeError)):
        issuer._publish_and_reserve(
            authority, values["runtime"], values["witness"], cancel, expires, deadline
        )
    assert w.calls == []
    assert sorted(path.name for path in w.root.iterdir()) == [
        "original-authority.json",
        "transport.json",
    ]
