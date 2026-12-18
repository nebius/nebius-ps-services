"""Private inputs, custody observations and actual borrowed-work lifecycle."""

import asyncio
import base64
import copy
import hashlib
import json
import os
import pickle
import secrets
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from tests.fixtures.component_operators import ComponentEnrollment

from ai_support.contracts import canonical_json
from ai_support.local_operators.common import ArgonPool, SessionMaterial
from ai_support.local_operators.custody import CustodyUnknown, LocalCustody, Material
from ai_support.local_operators.inputs import (
    FACTOR_BYTES,
    LocalOperatorError,
    RuntimeScope,
    bootstrap,
    closed,
    disclose,
    output_preflight,
    protected_read,
    revision,
    text,
)
from ai_support.login_freshness import PinnedRecoveryGeneration


@pytest.fixture
def profile():
    document = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )
    value = next(
        row["value"] for row in document["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    value["spec"]["human_access"]["bootstrap_secret_ref"] = {
        "namespace_ref": "control",
        "secret_name": "bootstrap-test",
        "key": "bundle",
        "consumer_id": "local-operator",
    }
    return value


def scoped(profile):
    return RuntimeScope.from_profile(
        canonical_json(profile),
        profile["metadata"]["name"],
        profile["spec"]["configuration_repositories"][0]["environment_id"],
        PinnedRecoveryGeneration("recovery-test"),
    )


def enrollment_inputs(profile):
    return ComponentEnrollment.from_profile(
        canonical_json(profile),
        profile["metadata"]["name"],
        profile["spec"]["configuration_repositories"][0]["environment_id"],
        PinnedRecoveryGeneration("recovery-test"),
    )


def test_runtime_scope_accepts_null_bootstrap_without_enrollment_authority(profile):
    from ai_support.local_operators.service import LocalOperators

    original = scoped(profile)
    enrollment = enrollment_inputs(profile)
    assert enrollment.scope == original
    assert enrollment.bootstrap_name == "bootstrap-test"
    assert enrollment.bootstrap_key == "bundle"
    assert enrollment.bootstrap_consumer == "local-operator"
    profile["spec"]["human_access"]["bootstrap_secret_ref"] = None
    runtime = scoped(profile)
    assert runtime.key() == original.key()
    assert runtime.namespace == original.namespace
    assert runtime.recovery_generation == original.recovery_generation
    assert runtime.profile_sha256 == hashlib.sha256(canonical_json(profile)).hexdigest()
    assert runtime.profile_sha256 != original.profile_sha256
    for field in ("bootstrap_name", "bootstrap_key", "bootstrap_consumer"):
        assert not hasattr(runtime, field)
    with pytest.raises(LocalOperatorError):
        enrollment_inputs(profile)
    # A runtime input cannot enter the protected owner, even with unused bad peers.
    with pytest.raises(LocalOperatorError):
        LocalOperators(runtime)


def test_scope_uses_profile_deployment_and_explicit_environment(profile):
    result = scoped(profile)
    assert result.namespace == profile["spec"]["namespace_bindings"]["control"]
    assert result.deployment_id == profile["metadata"]["name"]
    for deployment, environment in (
        ("release-is-not-deployment", result.environment_id),
        (result.deployment_id, "unknown"),
    ):
        for owner in (RuntimeScope, ComponentEnrollment):
            with pytest.raises(LocalOperatorError):
                owner.from_profile(
                    canonical_json(profile),
                    deployment,
                    environment,
                    PinnedRecoveryGeneration("recovery-test"),
                )


@pytest.mark.parametrize("mutation", ["physical", "unknown", "invalid", "duplicate_binding"])
def test_scope_rejects_unsupported_profile_reference(profile, mutation):
    if mutation in ("physical", "unknown"):
        profile["spec"]["human_access"]["bootstrap_secret_ref"]["namespace_ref"] = (
            profile["spec"]["namespace_bindings"]["control"]
            if mutation == "physical"
            else "unknown"
        )
    elif mutation == "invalid":
        del profile["spec"]["human_access"]["permission_catalog_digest"]
    else:
        profile["spec"]["configuration_repositories"].append(
            copy.deepcopy(profile["spec"]["configuration_repositories"][0])
        )
    for parse in (scoped, enrollment_inputs):
        with pytest.raises(LocalOperatorError):
            parse(profile)


@pytest.mark.parametrize("raw", [b"", b"x" * 1_048_577, bytearray(b"{}"), b'{"spec":{},"spec":{}}'])
def test_shared_scope_keeps_strict_profile_byte_boundary(raw, profile):
    for owner in (RuntimeScope, ComponentEnrollment):
        with pytest.raises(LocalOperatorError):
            owner.from_profile(
                raw,
                profile["metadata"]["name"],
                profile["spec"]["configuration_repositories"][0]["environment_id"],
                PinnedRecoveryGeneration("recovery-test"),
            )


def test_runtime_null_bootstrap_still_requires_protected_generation_and_full_profile(profile):
    profile["spec"]["human_access"]["bootstrap_secret_ref"] = None
    raw = canonical_json(profile)
    with pytest.raises(LocalOperatorError):
        RuntimeScope.from_profile(raw, profile["metadata"]["name"], "dev", "recovery-test")
    del profile["spec"]["human_access"]["permission_catalog_digest"]
    with pytest.raises(LocalOperatorError):
        scoped(profile)


@pytest.mark.parametrize("value", [True, False, 1.0, -1, 0, 9_007_199_254_740_992, "1"])
def test_exact_safe_revision(value):
    with pytest.raises(LocalOperatorError):
        revision(value)


@pytest.mark.parametrize("value", ["", "a\x00b", "\ud800", "x" * 513, None])
def test_identity_text_is_bounded_scalar(value):
    with pytest.raises(LocalOperatorError):
        text(value)


def test_scalar_identity_preserves_exact_space_unicode():
    value = " " + "\U0001f642" * 510 + " "
    assert text(value) == value


@pytest.mark.parametrize(
    "raw",
    [b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1,"extra":2}', b"[]", b'{"a":1}' + b" " * FACTOR_BYTES],
)
def test_closed_input_rejects_duplicate_unknown_nonfinite_oversize(raw):
    with pytest.raises(LocalOperatorError):
        closed(raw, {"a"})


def test_bootstrap_scope_and_shape_defer_expiry_to_database(profile):
    scope = scoped(profile)
    now = datetime.now(UTC).replace(microsecond=0)
    value = {
        "format": "aep.local-bootstrap.v1",
        "bootstrap_id": "grant-test",
        "deployment_id": scope.deployment_id,
        "environment_id": scope.environment_id,
        "recovery_generation": scope.recovery_generation,
        "expires_at": (now + timedelta(seconds=900)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "enrollment_grant": secrets.token_hex(32),
    }
    assert bootstrap(canonical_json(value), scope) == value
    for offset in (-900, 901):
        clock_skewed = {
            **value,
            "expires_at": (now + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        assert bootstrap(canonical_json(clock_skewed), scope) == clock_skewed
    for field, bad in (
        ("deployment_id", "foreign"),
        ("environment_id", "foreign"),
        ("recovery_generation", "old"),
        ("format", "unknown"),
        ("enrollment_grant", "0" * 63),
        ("expires_at", "not-a-timestamp"),
    ):
        changed = {**value, field: bad}
        with pytest.raises(LocalOperatorError):
            bootstrap(canonical_json(changed), scope)


def test_protected_input_and_exclusive_output(tmp_path):
    tmp_path.chmod(0o700)
    path = tmp_path / "enrollment"
    document = {"nonce": secrets.token_hex(32)}
    disclose(path, document)
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(protected_read(path)) == document
    with pytest.raises(LocalOperatorError):
        disclose(path, {"new": True})
    assert json.loads(protected_read(path)) == document


@pytest.mark.parametrize(
    "kind", ["file_link", "parent_link", "hardlink", "public", "directory", "oversize"]
)
def test_protected_file_refuses_unsafe_custody(tmp_path, kind):
    tmp_path.chmod(0o700)
    inner = tmp_path / "inner"
    inner.mkdir(mode=0o700)
    original = inner / "input"
    original.write_bytes(secrets.token_bytes(32))
    original.chmod(0o600)
    path = original
    if kind == "file_link":
        path = tmp_path / "link"
        path.symlink_to(original)
    elif kind == "parent_link":
        link = tmp_path / "alias"
        link.symlink_to(inner, target_is_directory=True)
        path = link / "input"
    elif kind == "hardlink":
        os.link(original, tmp_path / "other")
    elif kind == "public":
        original.chmod(0o644)
    elif kind == "directory":
        path = inner
    else:
        original.write_bytes(b"x" * (FACTOR_BYTES + 1))
    with pytest.raises(LocalOperatorError):
        protected_read(path)


def test_output_refuses_public_directory_and_parent_alias(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(LocalOperatorError):
        output_preflight(tmp_path / "output")
    tmp_path.chmod(0o700)
    inner = tmp_path / "inner"
    inner.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(inner, target_is_directory=True)
    with pytest.raises(LocalOperatorError):
        output_preflight(alias / "output")


def test_argon_actual_completion_owns_capacity_after_waiter_cancellation():
    entered, release = threading.Event(), threading.Event()
    pool = ArgonPool()

    def blocked():
        entered.set()
        assert release.wait(5)
        return True

    async def scenario():
        task = asyncio.create_task(pool.run(blocked))
        while not entered.is_set():
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert pool.pending
        with pytest.raises(LocalOperatorError):
            await pool.run(lambda: False)
        release.set()
        while pool.pending:
            await asyncio.sleep(0)
        assert await pool.run(lambda: True)

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        pool.close()
    assert not pool.pending


def test_argon_two_owners_share_one_actual_process_capacity():
    first, second = ArgonPool(), ArgonPool()
    entered, release = threading.Event(), threading.Event()

    def blocked():
        entered.set()
        assert release.wait(5)

    async def scenario():
        task = asyncio.create_task(first.run(blocked))
        while not entered.is_set():
            await asyncio.sleep(0)
        try:
            with pytest.raises(LocalOperatorError):
                await second.run(lambda: None)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            with pytest.raises(LocalOperatorError):
                await second.run(lambda: None)
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        while first.pending:
            await asyncio.sleep(0)
        first.close()
        assert await second.run(lambda: 7) == 7

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        first.close()
        second.close()


def test_material_redaction_release_and_serialization():
    raw = secrets.token_bytes(32)
    token = secrets.token_urlsafe(32)
    material = Material(raw, "uid")
    session = SessionMaterial(token, "recovery_only", datetime.now(UTC))
    assert raw.hex() not in repr(material) and token not in repr(session)
    for item in (material, session):
        with pytest.raises(TypeError):
            pickle.dumps(item)
        item.release()
        with pytest.raises(LocalOperatorError):
            item.reveal()


@pytest.mark.parametrize(
    "mutation",
    [None, "uid", "namespace", "mutable", "key", "encoding", "status", "oversize", "deleting"],
)
def test_custody_exact_identity_and_bounded_response(tmp_path, mutation):
    token_file = tmp_path / "token"
    token_file.write_text(secrets.token_urlsafe(32))
    token_file.chmod(0o600)
    material = secrets.token_bytes(32)
    value = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "immutable": True,
        "metadata": {"namespace": "control", "name": "seed-test", "uid": "uid-test"},
        "data": {"totp_seed": base64.b64encode(material).decode()},
    }
    if mutation == "uid":
        value["metadata"]["uid"] = "other"
    if mutation == "namespace":
        value["metadata"]["namespace"] = "other"
    if mutation == "mutable":
        value["immutable"] = False
    if mutation == "deleting":
        value["metadata"]["deletionTimestamp"] = "2026-12-07T00:00:00Z"
    if mutation == "key":
        value["data"]["extra"] = "AA=="
    observed = []

    def handler(request):
        observed.append((request.method, request.url.path))
        headers = {"content-encoding": "gzip"} if mutation == "encoding" else {}
        if mutation == "encoding":
            return httpx.Response(200, content=b"invalid", headers=headers)
        return httpx.Response(
            404 if mutation == "status" else 200,
            content=b" " * 65_537 if mutation == "oversize" else canonical_json(value),
            headers=headers,
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            resolver = SimpleNamespace(
                _config=SimpleNamespace(
                    namespace="control", api_origin="https://fixture.invalid", token_file=token_file
                ),
                _client=client,
                _closed=False,
            )
            custody = LocalCustody(resolver)

            async def read():
                async with custody.observe(
                    "seed-test", "totp_seed", expected_uid="uid-test"
                ) as result:
                    assert result.reveal() == material

            if mutation is None:
                await read()
            else:
                with pytest.raises(CustodyUnknown):
                    await read()

    asyncio.run(scenario())
    assert observed == [("GET", "/api/v1/namespaces/control/secrets/seed-test")]
