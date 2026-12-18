"""Native issuance from synthetic original authority, without preissued state.

The product verifies real signatures and reads authenticated review/target peers,
then owns first local state, actual Git dispatch and conditional versioned MinIO.
Custodian setup and declared faults remain separate from those product steps.
"""

from __future__ import annotations

import asyncio
import copy
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from tests.fixtures.installation_issuer import issuer_fixture
from tests.fixtures.installation_target import protected, wait_event
from tests.integration.test_installation_originals import (
    package_resources as package_resources,
)
from tests.integration.test_installation_originals import (
    verifier as verifier,
)
from tests.integration.test_workspace_custody_s3 import objects as objects
from tests.unit.test_configuration_review_evidence import P
from tests.unit.test_installation_preview import (
    current_package_resources as current_package_resources,
)

from ai_support.deployment_control import installation_issuer
from ai_support.deployment_control.installation_issuer import (
    InstallationIssuanceError,
    issue_installation_intent,
)

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    record_property(
        "installation_issuer_product_origin", str(Path(installation_issuer.__file__).resolve())
    )
    with issuer_fixture(tmp_path, storage, monkeypatch, record_property, tools) as value:
        yield value


async def execute(arguments):
    try:
        async with asyncio.timeout(90):
            return await issue_installation_intent(**arguments)
    finally:
        # This is explicit harness cleanup. Product child/client ownership is
        # checked separately; a retry here cannot establish product quiescence.
        assert arguments["witness"].close(), "Exact witness cleanup owner remains"


def run(trial, root, **changes):
    return asyncio.run(execute(trial.arguments(root, **changes)))


def original_files_only(root):
    assert sorted(path.name for path in root.iterdir()) == [
        "original-authority.json",
        "transport.json",
    ]


def test_product_issues_original_state_then_exact_replay_without_another_push(trial):
    root = trial.provision()
    original_files_only(root)
    authority_before = (root / "original-authority.json").read_bytes()
    first = run(trial, root)
    versions = trial.observed(root, first)
    assert len(trial.review.calls) == 42 and all(row["authenticated"] for row in trial.review.calls)
    assert [row["path"] for row in trial.target.calls] == [
        "/api/v1/namespaces/kube-system",
        "/api/v1/namespaces/fixture-control",
        "/api/v1/namespaces/kube-system",
        "/api/v1/namespaces/fixture-control",
    ]
    assert all(
        row["method"] == "GET" and row["authenticated"] and row["current"]
        for row in trial.target.calls
    )
    assert run(trial, root) == first
    trial.observed(root, first)
    assert trial.witness_peer.versions(trial.key) == versions
    assert (root / "original-authority.json").read_bytes() == authority_before


def test_independent_hosts_with_same_original_make_one_real_git_send(trial):
    one, two = trial.provision("host-one"), trial.provision("host-two")
    assert (one / "original-authority.json").read_bytes() == (
        two / "original-authority.json"
    ).read_bytes()
    first, second = trial.arguments(one), trial.arguments(two)

    async def compete():
        return await asyncio.gather(execute(first), execute(second))

    results = asyncio.run(compete())
    assert any(result.outcome == "observed" for result in results)
    assert {result.outcome for result in results} <= {"observed", "unknown", "conflict"}
    assert {result.candidate_commit for result in results} == {trial.git.head()}
    assert trial.git.pushes == 1
    for root in (one, two):
        trial.observed(root, run(trial, root))
    assert trial.git.pushes == 1


@pytest.mark.parametrize(
    "case",
    [
        "source",
        "expected-head",
        "deployment",
        "release-namespace",
        "release-name",
        "release-owner",
        "cluster",
        "control-uid",
        "api-origin",
        "witness-location",
        "source-ref",
        "overlapping-inventory",
    ],
)
def test_contradictory_original_join_refuses_before_reservation_or_external_write(trial, case):
    authority = copy.deepcopy(trial.authority)
    if case == "source":
        authority["intent"]["source_revision"] = "a" * 40
    elif case == "expected-head":
        authority["expected_head"] = "a" * 40
    elif case == "deployment":
        authority["intent"]["deployment_id"] = "foreign-deployment"
    elif case == "release-namespace":
        authority["intent"]["release_namespace"] = "foreign-release"
    elif case == "release-name":
        authority["intent"]["release_name"] = "foreign-release"
    elif case == "release-owner":
        authority["intent"]["owner"] = "flux"
    elif case == "cluster":
        authority["intent"]["cluster_uid"] = "33333333-3333-4333-8333-333333333333"
    elif case == "control-uid":
        authority["target"]["control_namespace"]["uid"] = "33333333-3333-4333-8333-333333333333"
    elif case == "api-origin":
        authority["target"]["api_origin"] = "https://127.0.0.1:1"
    elif case == "witness-location":
        authority["witness"]["namespace"] += "_foreign"
    elif case == "source-ref":
        authority["repository"]["ref"] = "refs/heads/main"
    elif case == "overlapping-inventory":
        authority["repository"]["prefix"] = "environment"
    root = trial.provision(authority=authority)
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root)
    original_files_only(root)
    trial.no_external_mutation()


@pytest.mark.parametrize(
    "field", ["raw_revision", "configuration_trust_policy", "release_trust_policy"]
)
def test_changed_original_bytes_cannot_rebind_the_retained_custodian_pins(trial, field):
    root = trial.provision()
    changed = replace(trial.original, **{field: getattr(trial.original, field) + b"\n"})
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root, original_inputs=changed)
    assert not trial.review.calls and not trial.target.calls
    original_files_only(root)
    trial.no_external_mutation()


def test_changed_review_selection_cannot_rebind_the_original_pin_set(trial):
    root = trial.provision()
    changed = replace(trial.review_inputs, review_request_id="4")
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root, review_inputs=changed)
    assert not trial.review.calls and not trial.target.calls
    original_files_only(root)
    trial.no_external_mutation()


def test_current_target_replacement_cannot_issue_state(trial):
    root = trial.provision()
    trial.target.fault = "foreign-uid"
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root)
    assert trial.target.calls and all(row["authenticated"] for row in trial.target.calls)
    original_files_only(root)
    trial.no_external_mutation()


def test_actual_source_branch_drift_is_reflected_in_review_and_refused(trial):
    root = trial.provision()
    args = ("--git-dir=" + str(trial.git.repo),)
    tree = trial.git.command(*args, "rev-parse", trial.source_commit + "^{tree}").strip().decode()
    changed = (
        trial.git.command(
            *args,
            "commit-tree",
            tree,
            "-p",
            trial.source_commit,
            data=b"declared unreviewed source drift\n",
        )
        .strip()
        .decode()
    )
    trial.git.command(*args, "update-ref", "refs/heads/main", changed, trial.source_commit)
    # The protocol peer reflects the actual changed ref; it never claims the
    # original review merge remains the current source after this fixture fault.
    trial.review.data[P + "/git/ref/heads/main"]["object"]["sha"] = changed
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root)
    assert trial.review.calls
    original_files_only(root)
    assert trial.git.command(*args, "rev-parse", "refs/heads/main").strip().decode() == changed
    assert trial.git.head() == trial.source_commit and trial.git.pushes == 0
    assert not any(request.method == "PUT" for request, _status in trial.witness_peer.events)
    assert not trial.witness_peer.versions(trial.key)


@pytest.mark.parametrize(
    "case", ["missing-authority", "state-without-lock", "lock-without-state", "malformed-state"]
)
def test_missing_original_or_declared_partial_local_publication_is_not_repaired(trial, case):
    root = trial.provision()
    if case == "missing-authority":
        (root / "original-authority.json").unlink()
    else:
        if case in {"state-without-lock", "malformed-state"}:
            protected(root / (trial.key + ".json"), b"{")
        if case in {"lock-without-state", "malformed-state"}:
            protected(root / (trial.key + ".lock"), b"")
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    with pytest.raises(InstallationIssuanceError, match="^installation_issuance_rejected$"):
        run(trial, root)
    assert before == {path.name: path.read_bytes() for path in root.iterdir()}
    trial.no_external_mutation()


def test_lost_successful_dispatch_response_never_sends_or_regains_permission(trial):
    root = trial.provision()

    def discard(request, _reply):
        return False if request.method == "PUT" and request.phase == "dispatched" else None

    trial.witness_peer.after_response = discard
    first = run(trial, root)
    assert first.outcome == "unknown" and trial.git.pushes == 0
    assert trial.local(root)["phase"] == "dispatched"
    before = trial.witness_peer.versions(trial.key)
    assert len(before) == 2 and {row[1]["phase"] for row in before} == {"prepared", "dispatched"}
    trial.witness_peer.after_response = None
    assert run(trial, root) == first
    assert trial.witness_peer.versions(trial.key) == before
    assert trial.git.pushes == 0 and trial.git.head() == trial.source_commit
    trial.unchanged_source()


def test_lost_git_reply_reads_back_exact_original_without_another_send(trial):
    root = trial.provision()
    trial.git.lose_response = True
    first = run(trial, root)
    versions = trial.observed(root, first)
    assert trial.git.after_update.is_set()
    assert run(trial, root) == first
    assert trial.witness_peer.versions(trial.key) == versions
    assert trial.git.pushes == 1


def test_cancellation_during_actual_review_leaves_no_reservation(trial):
    root = trial.provision()
    trial.review.block_review = True
    arguments = trial.arguments(root)

    async def cancel():
        task = asyncio.create_task(execute(arguments))
        try:
            await wait_event(trial.review.received, seconds=15)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(8):
                    await task
            assert task.done()
        finally:
            trial.review.release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel())
    original_files_only(root)
    trial.no_external_mutation()


def test_cancellation_after_real_git_effect_keeps_original_attempt(trial):
    root = trial.provision()
    trial.git.hold_after_push = threading.Event()
    trial.git.lose_response = True
    arguments = trial.arguments(root)

    async def cancel():
        task = asyncio.create_task(execute(arguments))
        try:
            await wait_event(trial.git.after_update, seconds=20)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(10):
                    await task
            assert task.done()
        finally:
            trial.git.hold_after_push.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(cancel())
    assert trial.git.pushes == 1 and trial.git.head() != trial.source_commit
    assert trial.local(root)["phase"] == "dispatched"
    result = run(trial, root)
    trial.observed(root, result)
    assert trial.git.pushes == 1
