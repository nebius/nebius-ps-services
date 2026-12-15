"""Pure boundary controls, not an authenticated original-input/native proof."""

import asyncio
import base64
import copy
import inspect
import sys
import threading
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from tests.unit.test_configuration_verification import NOW, grant, plan

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_inputs as values
from ai_support.deployment_control import configuration_model_control as control
from ai_support.deployment_control import configuration_publication as publication
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control import controller_authority


@pytest.fixture
def facts_only_dependencies(monkeypatch):
    # These unit replacements only decode facts/constant; they grant no effect.
    monkeypatch.setitem(
        sys.modules,
        "ai_support.model_configurations.qualification",
        SimpleNamespace(MAX_EXECUTION_SECONDS=60),
    )
    monkeypatch.setitem(
        sys.modules,
        "ai_support.model_configurations.qualification_fixture",
        SimpleNamespace(parse_fixture_manifest=strict_json),
    )


def template():
    request, response = b'{"model":"synthetic"}', b"data: synthetic\n\n"
    fixture = plan()["fixture_manifest"]
    fixture.update(request_sha256=values.digest(request), response_sha256=values.digest(response))
    return {
        "schema_version": 2,
        "profile": values.MODEL_PROFILE,
        "fixture_manifest": fixture,
        "grant_expires_at": values.utc(NOW + timedelta(seconds=60)),
        "budget_deadline": values.utc(NOW + timedelta(seconds=40)),
        "max_tokens": 10,
        "max_model_calls": 7,
        "max_cost_microunits": 0,
        "request_base64": base64.b64encode(request).decode(),
        "response_base64": base64.b64encode(response).decode(),
    }


def operation():
    return {
        "record": {"operation_id": "actual-admitted-operation"},
        "context": {
            "project_revision": {
                "tenant_id": "tenant",
                "application_project_id": "project",
                "settings": {"provider_profile_id": "provider", "deadline_seconds": 20},
            }
        },
    }


@pytest.mark.parametrize("maximum", [1, 10000])
def test_signed_v2_model_call_ceiling_survives_exact_plan_derivation(
    facts_only_dependencies, maximum
):
    original = {**template(), "schema_version": 2, "max_model_calls": maximum}
    raw = control._derive_plan(canonical_json(original), operation(), NOW)
    derived = verification._plan(raw)
    assert derived["schema_version"] == 2
    assert derived["budget"]["max_model_calls"] == maximum
    assert raw == canonical_json(derived)
    changed = copy.deepcopy(original)
    changed["max_model_calls"] = 2 if maximum == 1 else 9999
    other = control._derive_plan(canonical_json(changed), operation(), NOW)
    assert values.digest(raw) != values.digest(other)


@pytest.mark.parametrize("maximum", [None, True, False, 1.5, 0, -1, 10001, "1"])
def test_template_requires_exact_bounded_model_call_ceiling(facts_only_dependencies, maximum):
    value = template()
    if maximum is None:
        del value["max_model_calls"]
    else:
        value["max_model_calls"] = maximum
    with pytest.raises(ValueError):
        control._template(canonical_json(value))


@pytest.mark.parametrize("version", [1, True, "2", 3])
def test_current_template_accepts_only_exact_v2(facts_only_dependencies, version):
    value = template()
    value["schema_version"] = version
    if version == 1:
        del value["max_model_calls"]
    with pytest.raises(ValueError):
        control._template(canonical_json(value))


def test_authenticated_template_refuses_replaced_ceiling_without_new_original_hash(
    facts_only_dependencies,
):
    value = template()
    raw = canonical_json(value)
    digest = values.digest(raw)
    profile = SimpleNamespace(template_artifact_id="template", template_sha256=digest)
    manifest = {
        "artifacts": [
            {"artifact_id": "template", "kind": "policy", "digest_kind": "blob", "digest": digest}
        ]
    }
    imported = SimpleNamespace(
        loader_inputs=SimpleNamespace(
            transport_bytes=canonical_json(
                {"bytes": {"raw_manifest": base64.b64encode(canonical_json(manifest)).decode()}}
            )
        ),
        record={"payload_digests": [digest]},
        artifact_bytes_by_id=(("template", raw),),
    )
    assert control._authenticated_template(imported, profile) == raw
    value["max_model_calls"] += 1
    imported.artifact_bytes_by_id = (("template", canonical_json(value)),)
    with pytest.raises(ValueError):
        control._authenticated_template(imported, profile)


def test_plan_derives_actual_operation_and_retains_original_absolute_bounds(
    facts_only_dependencies,
):
    original = template()
    derived = strict_json(control._derive_plan(canonical_json(original), operation(), NOW))
    assert derived["operation_id"] == "actual-admitted-operation"
    assert derived["expires_at"] == original["grant_expires_at"]
    assert derived["budget"]["deadline"] == original["budget_deadline"]
    assert (
        strict_json(
            control._derive_plan(canonical_json(original), operation(), NOW + timedelta(seconds=20))
        )
        == derived
    )


@pytest.mark.parametrize(
    "change",
    [
        lambda t: t.update(authorized=True),
        lambda t: t.update(request_base64=base64.b64encode(b"substitute").decode()),
        lambda t: t["fixture_manifest"].update(tenant_id="other"),
        lambda t: t.update(max_tokens=True),
        lambda t: t.update(budget_deadline=values.utc(NOW)),
    ],
)
def test_template_refuses_extra_authority_mismatch_or_expired_ceiling(
    facts_only_dependencies, change
):
    value = template()
    change(value)
    with pytest.raises(ValueError):
        control._derive_plan(canonical_json(value), operation(), NOW)


def test_execution_wait_uses_original_db_claim_cutoff(facts_only_dependencies):
    record = values.CanonicalRecord(canonical_json({"grant": grant()}))
    claimed = NOW + timedelta(seconds=5)
    assert verification._execution_deadline(record, claimed, 10, claimed) == NOW + timedelta(
        seconds=15
    )
    assert verification._execution_deadline(record, claimed, 60, claimed) == NOW + timedelta(
        seconds=40
    )
    # A wait cannot move the clock origin to dispatch or borrow the Q window.
    with pytest.raises(ValueError, match="expired"):
        verification._execution_deadline(record, claimed, 10, NOW + timedelta(seconds=15))


@pytest.mark.parametrize("seconds", [True, 0, 61, 1.0])
def test_execution_duration_is_strict_selected_setting(facts_only_dependencies, seconds):
    with pytest.raises(ValueError):
        verification._execution_deadline(
            values.CanonicalRecord(canonical_json({"grant": grant()})), NOW, seconds, NOW
        )


@pytest.mark.parametrize("maximum", [1, 10000])
def test_existing_plan_is_returned_without_rebasing_or_rederiving(monkeypatch, maximum):
    original = operation()
    value = plan()
    value["operation_id"] = original["record"]["operation_id"]
    value["budget"]["max_model_calls"] = maximum
    raw = canonical_json(value)
    imported = SimpleNamespace(
        record={"deployment_id": "d", "environment_id": "e"}, canonical_bytes=b"import"
    )
    profile = SimpleNamespace(template_sha256="a" * 64)
    row = (
        raw,
        values.digest(raw),
        profile.template_sha256,
        values.digest(canonical_json(original["context"])),
        values.digest(b"import"),
    )

    class Connection:
        def execute(self, sql, args):
            assert sql.startswith("SELECT")
            return SimpleNamespace(fetchone=lambda: row)

    monkeypatch.setattr(control, "_clock", lambda _db: pytest.fail("Replay sampled new plan time"))
    monkeypatch.setattr(
        control,
        "_authenticated_template",
        lambda *_: pytest.fail("Replay replaced original template"),
    )
    assert (
        control._store_plan(Connection(), imported=imported, profile=profile, operation=original)
        == raw
    )
    changed = copy.deepcopy(original)
    changed["context"]["project_revision"]["settings"]["deadline_seconds"] = 21
    with pytest.raises(ValueError, match="plan_changed"):
        control._store_plan(Connection(), imported=imported, profile=profile, operation=changed)
    # A matching historical hash still cannot enter current admission.
    value["schema_version"] = 1
    del value["budget"]["max_model_calls"]
    historical = canonical_json(value)
    row = (historical, values.digest(historical), *row[2:])
    with pytest.raises(ValueError):
        control._store_plan(Connection(), imported=imported, profile=profile, operation=original)


def test_control_refuses_caller_objects_instead_of_actual_owners():
    with pytest.raises(ValueError):
        control.ModelQualificationControl(
            object(), domain=object(), profile=object(), coordination_owner=object()
        )


@pytest.mark.parametrize("fault", ["replacement_plan", "expired_after_wait"])
def test_actual_dispatch_path_refuses_before_fixture_binding_or_children(
    monkeypatch, facts_only_dependencies, fault
):
    from tests.unit.test_configuration_verification import issuing_record, state

    original = canonical_json(plan())
    changed = plan()
    if fault == "replacement_plan":
        changed["expires_at"] = values.utc(NOW + timedelta(seconds=120))
        changed["budget"]["deadline"] = values.utc(NOW + timedelta(seconds=90))
    raw = canonical_json(changed)
    record_value = issuing_record(original).record
    record_value.update(
        profile=values.MODEL_PROFILE,
        import_sha256=values.digest(b"import"),
        fixture_manifest=plan()["fixture_manifest"],
    )
    record = values.CanonicalRecord(canonical_json(record_value))
    status = state()
    reservation = verification._reference(record, status)
    effects = []
    trial = SimpleNamespace(
        manifest_bytes=canonical_json(plan()["fixture_manifest"]),
        bind_attempt=lambda _value: effects.append("bind"),
    )
    db = SimpleNamespace(execute=lambda *_: pytest.fail("Unexpected SQL effect"))
    binding = {}
    owner = verification.VerificationAttemptOwner(
        verification._ATTEMPT_TOKEN,
        connection=db,
        binding=binding,
        invocation=object(),
        raw_plan=raw,
        plan=verification.ModelProbePlan(
            SimpleNamespace(canonical_bytes=b"import"),
            trial.manifest_bytes,
            b"request",
            canonical_json({"deadline_seconds": 10}),
        ),
        trial=trial,
        deployment_id="deployment",
        environment_id="environment",
        original_operation={},
    )
    owner._admit_current_operation = lambda _db: None
    owner._recheck_candidate = lambda _db: None
    monkeypatch.setitem(
        sys.modules,
        "ai_support.model_configurations.qualification_fixture",
        SimpleNamespace(execute_and_observe=lambda *_args, **_kwargs: effects.append("children")),
    )
    monkeypatch.setattr(
        verification.VerificationAttemptOwner, "_transaction", lambda *_: nullcontext()
    )
    monkeypatch.setattr(publication, "_lease_current", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(verification, "_guard", lambda *_: None)
    monkeypatch.setattr(verification, "reserve_verification", lambda *_args, **_kwargs: reservation)
    monkeypatch.setattr(verification, "_read_verification_plan", lambda *_args, **_kwargs: original)
    monkeypatch.setattr(verification, "_current", lambda *_args, **_kwargs: record.record["grant"])
    monkeypatch.setattr(verification, "_clock", lambda _db: NOW)
    monkeypatch.setattr(
        verification, "_read_verification_grant", lambda *_args, **_kwargs: (record, status)
    )

    async def lease():
        return SimpleNamespace(check=lambda _now: None)

    coordination = SimpleNamespace(publication_lease=lease)
    owner._invocation = SimpleNamespace(controller=SimpleNamespace(_coordination=coordination))

    async def fixture_lease(_invocation):
        return await lease()

    monkeypatch.setattr(controller_authority, "_publication_lease", fixture_lease)
    expected = "plan_changed"
    if fault == "expired_after_wait":
        claim = values.CanonicalRecord(
            canonical_json(
                {
                    "schema_version": 1,
                    "attempt_id": "attempt",
                    "reservation": reservation.record,
                    "claimed_at": values.utc(NOW),
                    "execution_deadline": values.utc(NOW + timedelta(seconds=10)),
                    "plan_sha256": values.digest(original),
                    "grant_sha256": record.digest,
                }
            )
        )

        async def claimed(*_args, **_kwargs):
            return claim

        monkeypatch.setattr(verification, "claim_verification_send", claimed)
        monkeypatch.setattr(verification, "_clock", lambda _db: NOW + timedelta(seconds=10))
        status.update(state="claimed", claim_receipt=claim.canonical_bytes)
        expected = "expired"
    try:
        with pytest.raises(ValueError, match=expected):
            asyncio.run(
                verification.execute_model_verification(
                    owner,
                    verification_id="verification",
                    attempt_id="attempt",
                    request_id="request",
                    coordination_owner=coordination,
                    cancel_event=threading.Event(),
                )
            )
        assert effects == []
    finally:
        verification._ATTEMPTS.discard(owner)


def test_original_verifier_thread_is_responsive_and_joined_on_request_cancellation(monkeypatch):
    cancelled = threading.Event()
    closed = threading.Event()

    async def run():
        started = asyncio.Event()
        cleaning = asyncio.Event()
        release_cleanup = threading.Event()
        loop = asyncio.get_running_loop()

        def verify(*_args, cancel_event, **_kwargs):
            assert cancel_event is cancelled
            loop.call_soon_threadsafe(started.set)
            try:
                assert cancel_event.wait(2), "ASGI loop did not propagate cancellation"
                values.check_cancellation(cancel_event)
            finally:
                loop.call_soon_threadsafe(cleaning.set)
                assert release_cleanup.wait(2), "Verifier cleanup was detached"
                closed.set()

        monkeypatch.setattr(publication, "verify_originals", verify)
        task = asyncio.create_task(
            publication._verify_originals_joined(
                object(), (), object(), model_profile_id="model", cancel_event=cancelled
            )
        )
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        await asyncio.wait_for(cleaning.wait(), 2)
        task.cancel()
        release_cleanup.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled.is_set() and closed.is_set()

    asyncio.run(run())


def test_original_verifier_error_sets_same_cancellation_event(monkeypatch):
    cancelled = threading.Event()

    def verify(*_args, cancel_event, **_kwargs):
        assert cancel_event is cancelled
        raise ValueError("fixed_verifier_failure")

    monkeypatch.setattr(publication, "verify_originals", verify)
    with pytest.raises(ValueError, match="fixed_verifier_failure"):
        asyncio.run(
            publication._verify_originals_joined(
                object(), (), object(), model_profile_id="model", cancel_event=cancelled
            )
        )
    assert cancelled.is_set()


@pytest.mark.parametrize("cancel_after_references", [False, True])
def test_original_verifier_facades_receive_same_event_outside_signed_inputs(
    monkeypatch, cancel_after_references
):
    cancelled = threading.Event()
    assembly = {
        name: b"original"
        for name in (
            "raw_manifest",
            "release_signature",
            "release_trust_policy",
            "release_public_key_pem",
            "release_bundle_bytes",
            "cosign_executable",
            "packaging_catalog_bytes",
            "deployment_catalog_bytes",
        )
    }
    original_assembly = copy.deepcopy(assembly)
    original = SimpleNamespace(
        raw_registry=b"registry",
        raw_permission_catalog=b"permissions",
        raw_tenant_budget_policy=b"budget",
        raw_global_budget_policy=b"global-budget",
        artifact_root=object(),
    )
    observed = SimpleNamespace(
        schema_sha256=values.digest(b"schema"),
        release=SimpleNamespace(manifest=SimpleNamespace(manifest_sha256="a" * 64)),
    )
    calls = []

    def references(*, cancel_event, **kwargs):
        assert cancel_event is cancelled
        assert "cancel_event" not in assembly
        assert kwargs["raw_manifest"] is assembly["raw_manifest"]
        calls.append("references")
        if cancel_after_references:
            cancelled.set()
        return SimpleNamespace(assembly=observed)

    def artifacts(*, cancel_event, **kwargs):
        assert cancel_event is cancelled
        assert kwargs["raw_manifest"] is assembly["raw_manifest"]
        calls.append("artifacts")
        return SimpleNamespace(
            inventory=SimpleNamespace(manifest=SimpleNamespace(manifest_sha256="a" * 64))
        )

    monkeypatch.setattr(values, "verify_configuration_references", references)
    monkeypatch.setattr(values, "verify_release_artifacts", artifacts)
    monkeypatch.setattr(values, "_join", lambda *_: (object(), object(), object()))
    monkeypatch.setattr(values, "_schemas", lambda: (None, None, b"schema"))
    monkeypatch.setattr(values, "selected_model", lambda *_: {"selected": "facts-only"})
    capture = (assembly, {}, {}, {}, "request-digest", {}, {})
    if cancel_after_references:
        with pytest.raises(ValueError, match="configuration_cancelled"):
            values.verify_originals(
                original, capture, object(), model_profile_id="m", cancel_event=cancelled
            )
        assert calls == ["references"]
    else:
        values.verify_originals(
            original, capture, object(), model_profile_id="m", cancel_event=cancelled
        )
        assert calls == ["references", "artifacts"]
    assert assembly == original_assembly and "cancel_event" not in assembly


@pytest.mark.parametrize("path", ["original_verifier", "controlled_probe"])
def test_task_creation_rejection_closes_coroutine_before_allocation(monkeypatch, path):
    from tests.unit.test_configuration_verification import issuing_record, state

    cancelled = threading.Event()
    rejected = []
    effects = []

    def reject(coroutine):
        rejected.append(coroutine)
        raise RuntimeError("task_creation_rejected")

    monkeypatch.setattr(asyncio, "create_task", reject)
    monkeypatch.setattr(
        publication, "verify_originals", lambda *_a, **_k: effects.append("verifier")
    )
    owner = None
    if path == "original_verifier":
        invocation = publication._verify_originals_joined(
            object(), (), object(), model_profile_id="model", cancel_event=cancelled
        )
    else:
        raw = canonical_json(plan())
        reservation = verification._reference(issuing_record(raw), state())
        claim = values.CanonicalRecord(
            canonical_json({"attempt_id": "attempt", "claimed_at": values.utc(NOW)})
        )
        trial = SimpleNamespace(
            manifest_bytes=canonical_json(plan()["fixture_manifest"]),
            bind_attempt=lambda _value: effects.append("bound_without_allocation"),
        )
        owner = verification.VerificationAttemptOwner(
            verification._ATTEMPT_TOKEN,
            connection=object(),
            binding={},
            invocation=object(),
            raw_plan=raw,
            plan=verification.ModelProbePlan(
                object(), trial.manifest_bytes, b"request", canonical_json({"deadline_seconds": 10})
            ),
            trial=trial,
            deployment_id="deployment",
            environment_id="environment",
            original_operation={},
        )
        monkeypatch.setitem(
            sys.modules,
            "ai_support.model_configurations.qualification_fixture",
            SimpleNamespace(execute_and_observe=lambda *_a, **_k: effects.append("children")),
        )
        monkeypatch.setattr(verification, "reserve_verification", lambda *_a, **_k: reservation)

        async def claimed(*_a, **_k):
            return claim

        monkeypatch.setattr(verification, "claim_verification_send", claimed)
        monkeypatch.setattr(
            verification, "_dispatch_deadline", lambda *_: NOW + timedelta(seconds=10)
        )
        monkeypatch.setattr(
            verification,
            "mark_verification_unknown",
            lambda *_a, **_k: effects.append("claim_retained_unknown"),
        )
        invocation = verification.execute_model_verification(
            owner,
            verification_id="verification",
            attempt_id="attempt",
            request_id="request",
            coordination_owner=object(),
            cancel_event=cancelled,
        )
    try:
        with pytest.raises(RuntimeError, match="task_creation_rejected"):
            asyncio.run(invocation)
        assert len(rejected) == 1
        assert inspect.getcoroutinestate(rejected[0]) == inspect.CORO_CLOSED
        assert cancelled.is_set()
        assert effects == (
            [] if owner is None else ["bound_without_allocation", "claim_retained_unknown"]
        )
    finally:
        # Before-fix evidence still releases the test's inert unstarted coroutine.
        for coroutine in rejected:
            coroutine.close()
        if owner is not None:
            verification._ATTEMPTS.discard(owner)


@pytest.mark.parametrize("phase", ["issue", "claim"])
def test_missing_policy_or_cancelled_lease_does_not_debit_or_claim(monkeypatch, phase):
    from tests.unit.test_configuration_verification import issuing_record, state

    cancelled = threading.Event()
    raw = canonical_json(plan())
    db_calls = []

    def execute(sql, args):
        assert sql.startswith("SELECT")
        db_calls.append(sql)
        return SimpleNamespace(fetchone=lambda: None)

    db, binding = SimpleNamespace(execute=execute), {}
    trial = SimpleNamespace(manifest_bytes=canonical_json(plan()["fixture_manifest"]))
    owner = verification.VerificationAttemptOwner(
        verification._ATTEMPT_TOKEN,
        connection=db,
        binding=binding,
        invocation=object(),
        raw_plan=raw,
        plan=verification.ModelProbePlan(object(), trial.manifest_bytes, b"request", b"{}"),
        trial=trial,
        deployment_id="deployment",
        environment_id="environment",
        original_operation={},
    )
    owner._admit_current_operation = lambda _db: None
    monkeypatch.setattr(
        verification.VerificationAttemptOwner, "_transaction", lambda *_: nullcontext()
    )
    monkeypatch.setattr(verification, "_read_verification_plan", lambda *_a, **_k: raw)

    async def lease():
        cancelled.set()
        return object()

    coordinator = SimpleNamespace(publication_lease=lease)
    owner._invocation = SimpleNamespace(controller=SimpleNamespace(_coordination=coordinator))
    from ai_support.deployment_control import controller_authority

    async def fixture_lease(_invocation):
        return await lease()

    monkeypatch.setattr(controller_authority, "_publication_lease", fixture_lease)
    try:
        expected = (
            "configuration_current_policy_unavailable"
            if phase == "issue"
            else "configuration_cancelled"
        )
        with pytest.raises(ValueError, match=expected):
            if phase == "issue":
                asyncio.run(
                    verification.issue_verification(
                        db,
                        binding,
                        deployment_id="deployment",
                        environment_id="environment",
                        operation_id=plan()["operation_id"],
                        coordination_owner=coordinator,
                        attempt_owner=owner,
                        cancel_event=cancelled,
                    )
                )
            else:
                asyncio.run(
                    verification.claim_verification_send(
                        db,
                        binding,
                        reservation=verification._reference(issuing_record(raw), state()),
                        attempt_id="attempt",
                        coordination_owner=coordinator,
                        attempt_owner=owner,
                        cancel_event=cancelled,
                    )
                )
        assert db_calls == []
    finally:
        verification._ATTEMPTS.discard(owner)
