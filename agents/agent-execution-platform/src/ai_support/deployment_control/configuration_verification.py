"""Finite C10 reservations; a committed claim is never a retry permission.

Only the protected migration owner writes this family. Public callers supply
identities/expected bytes, never grant, completion or successful-observation rows.
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from ai_support.configuration_admission import _record
from ai_support.contracts import canonical_json, strict_json

from .case_verification_records import PROFILE as CASE_PROFILE
from .configuration_inputs import (
    MODEL_PROFILE,
    PUBLICATION_PROFILE,
    CanonicalRecord,
    check_cancellation,
    closed,
    digest,
    finite_window,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
    utc,
)
from .registry import _clock, _guard

if TYPE_CHECKING:
    from .configuration_publication import ImportedConfiguration

RESERVATION_KEYS = (
    "deployment_id",
    "environment_id",
    "verification_id",
    "grant_sha256",
    "reservation_id",
    "reservation_revision",
    "request_sha256",
)
COMPLETION_KEYS = (
    "verification_id",
    "grant_sha256",
    "reservation_id",
    "terminal_revision",
    "evidence_artifact_id",
    "evidence_sha256",
    "transcript_sha256",
    "status",
    "cleanup_status",
    "completed_at",
    "receipt_sha256",
)
COUNTERS = ("max_tokens", "max_tool_calls", "max_cost_microunits")
FIXTURE_IDS = (
    "fixture_manifest_id",
    "model_profile_id",
    "target_scope_id",
    "tenant_id",
    "target_binding_id",
    "application_project_id",
    "provider_profile_id",
    "authentication_profile_id",
)
FIXTURE_HASHES = (
    "request_sha256",
    "expectation_sha256",
    "implementation_sha256",
    "executor_sha256",
    "authentication_profile_sha256",
    "ca_sha256",
    "wire_contract_sha256",
    "response_sha256",
)
REPORT_KEYS = (
    "schema_version",
    "profile",
    "operation_id",
    "verification_id",
    "reservation_id",
    "request_id",
    "fixture_manifest_id",
    "status",
    "blocking_codes",
    "cleanup_status",
    "request_sha256",
    "response_sha256",
    "executor_transcript_sha256",
    "independent_observations_sha256",
    "model_profile_digest",
    "wire_contract_digest",
    "usage",
    "observed_request_count",
    "observed_effect_count",
    "observed_at",
)
_ATTEMPT_TOKEN = object()
# Strong custody: cancellation cannot garbage-collect an unresolved child owner.
# Only explicit completed release removes a live handle.
_ATTEMPTS: set = set()


def _trial_quiet(trial):
    """Observe the actual provider owner's handles; never infer from a Future."""
    from ai_support.model_configurations.qualification_fixture import _live, _quiescent

    try:
        _live(trial)
        return (
            all(child is None or _quiescent(child) for child in (trial._target, trial._executor))
            and (trial._listener is None or trial._listener.fileno() == -1)
            and not trial._retained_descriptors
            and (
                trial._tls_directory is None
                or (trial._tls_removed and not trial._tls_directory.exists())
            )
        )
    except (AttributeError, OSError, ValueError):
        return False


def _attempt_resources_quiet(invocation):
    return all(
        _trial_quiet(attempt._trial)
        for attempt in tuple(_ATTEMPTS)
        if attempt._invocation is invocation
    )


def _owner_attempt_resources_quiet(owner):
    return all(
        _trial_quiet(attempt._trial)
        for attempt in tuple(_ATTEMPTS)
        if getattr(attempt._invocation, "owner", None) is owner
    )


@dataclass(frozen=True, slots=True, repr=False)
class ModelProbePlan:
    imported: ImportedConfiguration
    fixture_manifest_bytes: bytes
    request_bytes: bytes
    selected_settings_bytes: bytes


class VerificationAttemptOwner:
    """Live protected custody, never reconstructed from submitted evidence.

    Construction reads genuine original operation/import rows. The fixed child
    owner retains its process handles and pipe until observed quiescence; this
    object remains retained by the invoking protected owner through completion.
    """

    def __init__(
        self,
        token,
        *,
        connection,
        binding,
        invocation,
        raw_plan,
        plan,
        trial,
        deployment_id,
        environment_id,
        original_operation,
    ):
        require(token is _ATTEMPT_TOKEN)
        self._connection, self._binding, self._invocation = connection, binding, invocation
        self._raw_plan, self._plan, self._trial = raw_plan, plan, trial
        self._deployment_id, self._environment_id = deployment_id, environment_id
        self._original_operation = canonical_json(original_operation)
        self._attempt_bytes = None
        self._verification_id = None
        _ATTEMPTS.add(self)

    def __reduce__(self):
        raise TypeError("Verification attempt custody is not serializable")

    def _assert_prepared(self, connection, binding, raw_plan):
        require(self in _ATTEMPTS and connection is self._connection and binding == self._binding)
        require(
            raw_plan == self._raw_plan
            and self._trial.manifest_bytes == self._plan.fixture_manifest_bytes
        )

    def _transaction(self):
        from .controller_authority import _phase

        require(self in _ATTEMPTS)
        return _phase(self._invocation)

    def _admit_current_operation(self, connection):
        from .controller_authority import _current_phase

        phase = _current_phase(self._invocation, connection)
        operation = phase.operation
        original = strict_json(self._original_operation)
        require(
            canonical_json(operation["context"]) == canonical_json(original["context"])
            and all(
                operation["record"][key] == original["record"][key]
                for key in (
                    "operation_id",
                    "tenant_id",
                    "application_project_id",
                    "configuration_id",
                    "revision",
                    "candidate_digest",
                )
            ),
            "configuration_operation_changed",
        )
        return operation

    def _recheck_candidate(self, connection):
        self._admit_current_operation(connection)

    def _identities(
        self, *, deployment_id, environment_id, verification_id, reservation_id, operation_id
    ):
        require(
            self in _ATTEMPTS and self._attempt_bytes is not None,
            "configuration_attempt_unavailable",
        )
        attempt = strict_json(self._attempt_bytes)
        require((deployment_id, environment_id) == (self._deployment_id, self._environment_id))
        require(
            all(
                attempt[key] == value
                for key, value in (
                    ("verification_id", verification_id),
                    ("reservation_id", reservation_id),
                    ("operation_id", operation_id),
                )
            )
        )
        return attempt

    def read_model_probe_plan(self, **identities) -> ModelProbePlan:
        self._identities(**identities)
        return self._plan

    def read_model_probe_attempt(self, **identities):
        return self._identities(**identities)

    def read_model_probe_operation(self, **identities):
        self._identities(**identities)
        return strict_json(self._original_operation)

    def read_model_probe_evidence(self, **identities):
        self._identities(**identities)
        from ai_support.model_configurations.qualification_fixture import (
            read_controlled_responses_evidence,
        )

        return read_controlled_responses_evidence(self._trial, attempt_bytes=self._attempt_bytes)

    def read_model_probe_target_bytes(self, **identities):
        self._identities(**identities)
        from ai_support.model_configurations.qualification_fixture import (
            read_controlled_target_bytes,
        )

        return read_controlled_target_bytes(self._trial, attempt_bytes=self._attempt_bytes)

    def read_accounting(self, **identities):
        self._identities(**identities)

        with self._transaction():
            record, state = _read_verification_grant(
                self._connection,
                deployment_id=self._deployment_id,
                environment_id=self._environment_id,
                verification_id=identities["verification_id"],
            )
            require(state["attempt_id"] == strict_json(self._attempt_bytes)["attempt_id"])
            return {
                "grant": record.record["grant"],
                "reservation": _reference(record, {**state, "revision": 2}).record,
                "state": state["state"],
                "reservation_revision": state["revision"],
                "settled_cost_microunits": state["settled_cost_microunits"],
            }


def prepare_model_verification_attempt(
    connection,
    binding,
    *,
    invocation,
    deployment_id,
    environment_id,
    operation_id: str,
    ca_file: Path,
    certificate_file: Path,
    private_key_file: Path,
    cancel_event,
):
    """Freeze actual scope and protected fixed-target inputs without a listener."""
    from ai_support.model_configurations.qualification_fixture import (
        prepare_controlled_responses_trial,
    )

    from .configuration_inputs import selected_authentication
    from .configuration_model_control import _read_plan_material
    from .configuration_publication import _head, _read_imported_configuration
    from .controller_authority import _phase

    check_cancellation(cancel_event)
    with _phase(invocation) as phase:
        require(connection is phase.connection and binding == invocation.controller._binding)
        raw = _read_verification_plan(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            operation_id=operation_id,
        )
        request, response = _read_plan_material(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            operation_id=operation_id,
        )
    plan = _plan(raw)
    fixture = plan["fixture_manifest"]
    require(
        digest(request) == fixture["request_sha256"]
        and digest(response) == fixture["response_sha256"]
    )
    with _phase(invocation) as phase:
        require(connection is phase.connection and binding == invocation.controller._binding)
        operation = phase.operation
        require(operation["record"]["operation_id"] == operation_id)
        require(operation["record"]["tenant_id"] == fixture["tenant_id"])
        require(operation["record"]["application_project_id"] == fixture["application_project_id"])
        head = _head(connection, deployment_id, environment_id, lock=True)
        require(head is not None, "configuration_import_unavailable")
        imported = _read_imported_configuration(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            generation=head["desired_generation"],
        )
        original_plan = connection.execute(
            "SELECT import_sha256,generation,context_sha256 FROM aep.configuration_verification_plans "
            "WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
            (deployment_id, environment_id, operation_id),
        ).fetchone()
        require(
            original_plan
            == (
                digest(imported.canonical_bytes),
                head["desired_generation"],
                digest(canonical_json(operation["context"])),
            ),
            "configuration_verification_plan_changed",
        )
        original = operation["context"]["project_revision"]
        require(original["environment_id"] == environment_id)
        settings = original["settings"]
        require(settings["provider_profile_id"] == fixture["provider_profile_id"])
        selected = imported.record["selected"]
        require(selected["model_profile_id"] == fixture["model_profile_id"])
        selected_authentication(imported.registry_bytes, selected, fixture)
        require(selected["target_binding_id"] == fixture["target_binding_id"])
        profile = strict_json(imported.profile_bytes)
        service = next(
            row
            for row in profile["spec"]["services"]
            if row["binding_id"] == fixture["target_binding_id"]
        )
        require(
            service["endpoint"] == fixture["endpoint"], "configuration_fixture_destination_differs"
        )
        registry = strict_json(imported.registry_bytes)
        wire = next(
            row
            for row in registry["model_wire_contracts"]
            if row["wire_contract_id"] == selected["wire_contract_id"]
        )
        wire_bytes = canonical_json(wire)
        require(digest(wire_bytes) == fixture["wire_contract_sha256"])
    captured = ModelProbePlan(imported, canonical_json(fixture), request, canonical_json(settings))
    from ai_support.model_configurations.qualification_probe import validate_probe_plan

    validate_probe_plan(captured)
    check_cancellation(cancel_event)
    trial = prepare_controlled_responses_trial(
        manifest_bytes=canonical_json(fixture),
        wire_bytes=wire_bytes,
        response_bytes=response,
        ca_file=ca_file,
        certificate_file=certificate_file,
        private_key_file=private_key_file,
    )
    return VerificationAttemptOwner(
        _ATTEMPT_TOKEN,
        connection=connection,
        binding=binding,
        invocation=invocation,
        raw_plan=raw,
        plan=captured,
        trial=trial,
        deployment_id=deployment_id,
        environment_id=environment_id,
        original_operation=operation,
    )


async def execute_model_verification(
    owner, *, verification_id, attempt_id, request_id, coordination_owner, cancel_event
):
    """One actual send after the durable claim; no replay or reconstructed owner."""
    require(type(owner) is VerificationAttemptOwner and owner in _ATTEMPTS)
    require(
        type(cancel_event) is threading.Event and not cancel_event.is_set(),
        "configuration_cancelled",
    )
    from ai_support.model_configurations.qualification_fixture import execute_and_observe

    require(owner._attempt_bytes is None, "configuration_send_already_claimed")
    plan = _plan(owner._raw_plan)
    identity(request_id)
    reservation = reserve_verification(
        owner._connection,
        owner._binding,
        deployment_id=owner._deployment_id,
        environment_id=owner._environment_id,
        verification_id=verification_id,
        operation_id=plan["operation_id"],
        request_bytes=owner._plan.request_bytes,
        attempt_owner=owner,
        cancel_event=cancel_event,
    )
    claim = await claim_verification_send(
        owner._connection,
        owner._binding,
        reservation=reservation,
        attempt_id=attempt_id,
        coordination_owner=coordination_owner,
        attempt_owner=owner,
        cancel_event=cancel_event,
    )
    # The committed claim precedes binding and all child/listener effects. Any
    # later failure keeps capacity and the exact live owner; it cannot resend.
    owner._attempt_bytes = canonical_json(
        {
            "operation_id": plan["operation_id"],
            "verification_id": verification_id,
            "reservation_id": reservation.record["reservation_id"],
            "attempt_id": attempt_id,
            "request_id": request_id,
            "fixture_manifest_id": plan["fixture_manifest"]["fixture_manifest_id"],
            "target_binding_id": plan["fixture_manifest"]["target_binding_id"],
            "request_sha256": digest(owner._plan.request_bytes),
        }
    )
    require(claim.record["attempt_id"] == attempt_id)
    try:
        require(not cancel_event.is_set(), "configuration_cancelled")
        deadline = _dispatch_deadline(owner, claim)
        owner._trial.bind_attempt(owner._attempt_bytes)
        work = asyncio.to_thread(
            execute_and_observe,
            owner._trial,
            owner._plan.request_bytes,
            deadline,
            cancel_event=cancel_event,
            claimed_at=timestamp(claim.record["claimed_at"]),
            execution_seconds=strict_json(owner._plan.selected_settings_bytes)["deadline_seconds"],
        )
        try:
            task = asyncio.create_task(work)
        except BaseException:
            work.close()
            cancel_event.set()
            raise
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel_event.set()
            # The thread owns actual child cleanup. Repeated request cancellation
            # cannot detach it or release live custody before its finally returns.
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
        # The durable claimed row already forbids replay. A DB failure does not
        # discard the in-memory fixture's exact child/pipe custody.
        cancel_event.set()
        with suppress(Exception):
            mark_verification_unknown(
                owner._connection,
                owner._binding,
                deployment_id=owner._deployment_id,
                environment_id=owner._environment_id,
                verification_id=verification_id,
                attempt_id=attempt_id,
                attempt_owner=owner,
            )
        raise
    return claim


def _dispatch_deadline(owner, claim):
    value = claim.record
    with owner._transaction():
        owner._admit_current_operation(owner._connection)
        _guard(owner._connection, owner._deployment_id, owner._environment_id)
        owner._recheck_candidate(owner._connection)
        record, state = _read_verification_grant(
            owner._connection,
            deployment_id=owner._deployment_id,
            environment_id=owner._environment_id,
            verification_id=value["reservation"]["verification_id"],
            lock=True,
        )
        require(state["state"] == "claimed" and state["claim_receipt"] == claim.canonical_bytes)
        require(record.digest == value["grant_sha256"])
        raw = _read_verification_plan(
            owner._connection,
            deployment_id=owner._deployment_id,
            environment_id=owner._environment_id,
            operation_id=record.record["operation_id"],
        )
        _claim_plan(record, owner._raw_plan, raw)
        require(value["plan_sha256"] == digest(raw))
        _current(owner._connection, record, state, _clock(owner._connection), dispatch=True)
        owner._admit_current_operation(owner._connection)
        deadline = _execution_deadline(
            record,
            timestamp(value["claimed_at"]),
            strict_json(owner._plan.selected_settings_bytes)["deadline_seconds"],
            _clock(owner._connection),
        )
        require(utc(deadline) == value["execution_deadline"])
        return deadline


def _model_plan(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    value = closed(
        strict_json(raw, max_bytes=65536),
        (
            "schema_version",
            "profile",
            "operation_id",
            "model_profile_id",
            "target_scope_id",
            "tenant_id",
            "fixture_manifest",
            "expires_at",
            "budget",
        ),
    )
    require(
        canonical_json(value) == raw
        and type(value["schema_version"]) is int
        and value["schema_version"] == 2
    )
    # No publication-completion producer is invented from model-probe facts.
    require(value["profile"] == MODEL_PROFILE, "configuration_verification_profile_unavailable")
    for key in ("operation_id", "model_profile_id", "target_scope_id", "tenant_id"):
        identity(value[key])
    budget = closed(
        value["budget"], ("max_tokens", "max_model_calls", "max_cost_microunits", "deadline")
    )
    integer(budget["max_tokens"])
    require(integer(budget["max_model_calls"]) <= 10000)
    integer(budget["max_cost_microunits"], 0)
    require(timestamp(budget["deadline"]) <= timestamp(value["expires_at"]))
    fixture = closed(
        value["fixture_manifest"],
        (
            *FIXTURE_IDS,
            *FIXTURE_HASHES,
            "schema_version",
            "profile",
            "endpoint",
            "authentication_target",
        ),
    )
    require(type(fixture["schema_version"]) is int and fixture["schema_version"] == 1)
    for key in ("profile", "model_profile_id", "target_scope_id", "tenant_id"):
        require(fixture[key] == value[key])
    for key in FIXTURE_IDS:
        identity(fixture[key])
    for key in FIXTURE_HASHES:
        hex_digest(fixture[key])
    target = closed(fixture["authentication_target"], ("kind", "definition_id"))
    require(target["kind"] == "model_provider")
    identity(target["definition_id"])
    require(type(fixture["endpoint"]) is str and len(fixture["endpoint"]) <= 512)
    return value


def _plan(raw):
    """Separate closed parsers; publication syntax never admits model effects."""
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    value = strict_json(raw, max_bytes=65536)
    require(type(value) is dict)
    if value.get("profile") == CASE_PROFILE:
        from .case_verification_records import CaseVerificationPlan

        return CaseVerificationPlan(raw).record
    if value.get("profile") == PUBLICATION_PROFILE:
        from .publication_profile_records import parse_plan

        return parse_plan(raw)
    return _model_plan(raw)


def _budget_identity(policy, environment):
    """Policy revision never creates fresh capacity for the same tenant/window."""
    identity(environment)
    return "c10:" + digest(
        canonical_json(
            {key: policy[key] for key in ("deployment_id", "tenant_id", "policy_id", "window_id")}
        )
    )


def _application_budget_caps(policy):
    """Read independently allocated ceilings in the protected ledger's order."""
    limits = {
        row["dimension"]: integer(row["domain_allocations"]["application_db"], 0)
        for row in policy["dimensions"]
    }
    return limits["tokens"], limits["tool_calls"], limits["cost_microunits"]


def _debit_budget(connection, *, deployment_id, root_ledger, policy_sha256, caps, amount, cost):
    """One tenant/window ledger is shared by all environments of this deployment."""
    connection.execute(
        "INSERT INTO aep.configuration_verification_budgets(deployment_id,root_ledger_id,policy_sha256,max_tokens,max_calls,max_cost) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (deployment_id, root_ledger, policy_sha256, *caps),
    )
    budget = connection.execute(
        "SELECT policy_sha256,max_tokens,max_calls,max_cost FROM aep.configuration_verification_budgets WHERE deployment_id=%s AND root_ledger_id=%s FOR UPDATE",
        (deployment_id, root_ledger),
    ).fetchone()
    require(budget == (policy_sha256, *caps), "configuration_budget_policy_changed")
    changed = connection.execute(
        "UPDATE aep.configuration_verification_budgets SET tokens=tokens+%s,calls=calls+1,cost=cost+%s WHERE deployment_id=%s AND root_ledger_id=%s AND tokens+%s<=max_tokens AND calls+1<=max_calls AND cost+%s<=max_cost",
        (amount, cost, deployment_id, root_ledger, amount, cost),
    )
    require(changed.rowcount == 1, "configuration_budget_exhausted")


def _read_verification_plan(connection, *, deployment_id, environment_id, operation_id):
    row = connection.execute(
        "SELECT record,record_sha256 FROM aep.configuration_verification_plans "
        "WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
        (identity(deployment_id), identity(environment_id), identity(operation_id)),
    ).fetchone()
    require(row is not None, "configuration_verification_plan_unavailable")
    raw = bytes(row[0])
    require(digest(raw) == row[1])
    plan = _plan(raw)
    if plan["profile"] == CASE_PROFILE:
        selected = plan["selector"]
        require(
            (selected["deployment_id"], selected["environment_id"])
            == (deployment_id, environment_id)
        )
        require(selected["operation_id"] == operation_id)
    else:
        require(plan["operation_id"] == operation_id)
    return raw


def _require_current_policy():
    """Desired policy bytes are not a genuine current allocation publication.

    Keep new spending and cutover unavailable until the protected revisioned
    allocation producer and its same-transaction current read are composed.
    Historical completion/reconciliation cannot call this as dispatch admission.
    """
    require(False, "configuration_current_policy_unavailable")


def _grant_budget(plan, *, reservation_id, root_ledger):
    """Copy signed v2 maxima as facts; this does not authorize their issuance."""
    budget = _plan(canonical_json(plan))["budget"]
    if plan["profile"] == CASE_PROFILE:
        require(
            budget["reservation_id"] == reservation_id and budget["root_ledger_id"] == root_ledger
        )
        require(budget["max_tool_calls"] == 1)
        return budget
    return {
        "reservation_id": reservation_id,
        "root_ledger_id": root_ledger,
        "max_tokens": budget["max_tokens"],
        "max_tool_calls": 1,
        "max_model_calls": budget["max_model_calls"],
        "max_cost_microunits": budget["max_cost_microunits"],
        "currency": "USD",
        "deadline": budget["deadline"],
        "max_children": 0,
        "max_parallel_children": 0,
        "max_model_steps": 1,
    }


async def issue_verification(
    connection,
    binding,
    *,
    deployment_id,
    environment_id,
    operation_id: str,
    coordination_owner,
    attempt_owner,
    cancel_event,
):
    from .configuration_publication import _import, _lease_current

    check_cancellation(cancel_event)
    require(type(attempt_owner) is VerificationAttemptOwner)
    raw_plan = attempt_owner._raw_plan
    plan = _plan(raw_plan)
    require(plan["profile"] == MODEL_PROFILE)
    require(plan["operation_id"] == operation_id)
    attempt_owner._assert_prepared(connection, binding, raw_plan)
    request = digest(raw_plan)
    operation = plan["operation_id"]
    # Current protected DB authority always precedes an original receipt lookup.
    with attempt_owner._transaction():
        attempt_owner._admit_current_operation(connection)
        _require_current_policy()
        require(
            _read_verification_plan(
                connection,
                deployment_id=deployment_id,
                environment_id=environment_id,
                operation_id=operation_id,
            )
            == raw_plan
        )
        row = connection.execute(
            "SELECT verification_id,request_sha256 FROM aep.configuration_verification_grants WHERE operation_id=%s AND deployment_id=%s AND environment_id=%s",
            (operation, deployment_id, environment_id),
        ).fetchone()
        if row:
            require(row[1] == request, "configuration_operation_conflict")
            return _read_verification_grant(
                connection,
                deployment_id=deployment_id,
                environment_id=environment_id,
                verification_id=row[0],
            )[0]
    check_cancellation(cancel_event)
    from .controller_authority import _publication_lease

    require(coordination_owner is attempt_owner._invocation.controller._coordination)
    lease = await _publication_lease(attempt_owner._invocation)
    check_cancellation(cancel_event)
    with attempt_owner._transaction():
        attempt_owner._admit_current_operation(connection)
        require(
            _read_verification_plan(
                connection,
                deployment_id=deployment_id,
                environment_id=environment_id,
                operation_id=operation_id,
            )
            == raw_plan
        )
        _guard(connection, deployment_id, environment_id)
        head = _lease_current(connection, lease, deployment_id, environment_id)
        require(head is not None, "configuration_import_unavailable")
        _lease_current(
            connection, lease, deployment_id, environment_id, expected_fence=head["fence"]
        )
        attempt_owner._recheck_candidate(connection)
        # Reconcile a competing original key after the guard, not another grant.
        row = connection.execute(
            "SELECT verification_id,request_sha256 FROM aep.configuration_verification_grants WHERE operation_id=%s",
            (operation,),
        ).fetchone()
        if row:
            require(row[1] == request, "configuration_operation_conflict")
            return _read_verification_grant(
                connection,
                deployment_id=deployment_id,
                environment_id=environment_id,
                verification_id=row[0],
            )[0]
        imported, original = _import(
            connection, deployment_id, environment_id, head["desired_generation"]
        )
        selected = imported.record["selected"]
        require(selected["model_profile_id"] == plan["model_profile_id"])
        from .configuration_inputs import selected_authentication

        selected_authentication(
            attempt_owner._plan.imported.registry_bytes, selected, plan["fixture_manifest"]
        )
        require(attempt_owner._plan.imported.canonical_bytes == imported.canonical_bytes)
        # Independent original policy bytes; no new local budget or revision reset.
        import base64

        source = strict_json(original.transport_bytes, max_bytes=32 * 1024**2)
        policy_raw = base64.b64decode(source["bytes"]["raw_tenant_budget_policy"], validate=True)
        require(digest(policy_raw) == head["policy_sha256"])
        policy = strict_json(policy_raw)
        require(
            policy["deployment_id"] == deployment_id and policy["tenant_id"] == plan["tenant_id"]
        )
        root_ledger = _budget_identity(policy, environment_id)
        caps = _application_budget_caps(policy)
        amount, cost = plan["budget"]["max_tokens"], plan["budget"]["max_cost_microunits"]
        check_cancellation(cancel_event)
        _debit_budget(
            connection,
            deployment_id=deployment_id,
            root_ledger=root_ledger,
            policy_sha256=head["policy_sha256"],
            caps=caps,
            amount=amount,
            cost=cost,
        )
        verification_id = "verification:" + digest(
            canonical_json([deployment_id, environment_id, operation, request])
        )
        reservation_id = "reservation:" + digest(canonical_json([verification_id, root_ledger]))
        grant = {
            "verification_id": verification_id,
            "deployment_id": deployment_id,
            "environment_id": environment_id,
            "release_manifest_digest": imported.record["release_manifest_digest"],
            "configuration_digest": imported.record["desired_revision"]["configuration_digest"],
            "desired_generation": head["desired_generation"],
            "deployment_lock_id": lease.lease_name,
            "recovery_generation": head["recovery_generation"],
            "fixture_manifest_id": plan["fixture_manifest"]["fixture_manifest_id"],
            "allowed_tenant_ids": [plan["tenant_id"]],
            "allowed_target_scope_ids": [plan["target_scope_id"]],
            "budget": _grant_budget(plan, reservation_id=reservation_id, root_ledger=root_ledger),
            "expires_at": plan["expires_at"],
            "authority_scope": "staged_verification",
            "ordinary_intake": False,
        }
        _record("ConfigurationVerificationGrant", grant)
        finite_window(grant, _clock(connection))
        record = CanonicalRecord(
            canonical_json(
                {
                    "grant": grant,
                    "profile": plan["profile"],
                    "fence": head["fence"],
                    "policy_sha256": head["policy_sha256"],
                    "fixture_manifest": plan["fixture_manifest"],
                    "operation_id": plan["operation_id"],
                    "plan_sha256": request,
                    "import_sha256": imported.digest,
                    "issued_at": utc(_clock(connection)),
                }
            )
        )
        connection.execute(
            "INSERT INTO aep.configuration_verification_grants(deployment_id,environment_id,record,record_sha256,verification_id,operation_id,request_sha256,generation,root_ledger_id,reservation_id,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'issued')",
            (
                deployment_id,
                environment_id,
                record.canonical_bytes,
                record.digest,
                verification_id,
                operation,
                request,
                head["desired_generation"],
                root_ledger,
                reservation_id,
            ),
        )
        _current(connection, record, {"revoked_at": None}, _clock(connection), dispatch=True)
        attempt_owner._admit_current_operation(connection)
        finite_window(grant, _clock(connection))
        lease.check(_clock(connection))
        check_cancellation(cancel_event)
    return record


@dataclass(frozen=True, slots=True, repr=False)
class VerificationReservationRef(CanonicalRecord):
    def __post_init__(self):
        super(VerificationReservationRef, self).__post_init__()
        value = closed(self.record, RESERVATION_KEYS)
        for key in ("deployment_id", "environment_id", "verification_id", "reservation_id"):
            identity(value[key])
        integer(value["reservation_revision"])
        hex_digest(value["grant_sha256"])
        hex_digest(value["request_sha256"])


@dataclass(frozen=True, slots=True, repr=False)
class CompletionReceipt(CanonicalRecord):
    def __post_init__(self):
        super(CompletionReceipt, self).__post_init__()
        value = closed(self.record, COMPLETION_KEYS)
        for key in ("verification_id", "reservation_id", "evidence_artifact_id"):
            identity(value[key])
        for key in ("grant_sha256", "evidence_sha256", "transcript_sha256", "receipt_sha256"):
            hex_digest(value[key])
        integer(value["terminal_revision"])
        timestamp(value["completed_at"])
        require(value["status"] in ("succeeded", "failed", "blocked"))
        require(value["cleanup_status"] == "quiescent")
        require(
            value["receipt_sha256"]
            == digest(canonical_json({k: v for k, v in value.items() if k != "receipt_sha256"}))
        )


@dataclass(frozen=True, slots=True, repr=False)
class CompletedVerification:
    grant: CanonicalRecord
    _reservation_bytes: bytes
    _completion_bytes: bytes
    recovery_generation: str
    explicit_revocation: bool
    report_bytes: bytes

    @property
    def reservation(self):
        return strict_json(self._reservation_bytes)

    @property
    def completion(self):
        return strict_json(self._completion_bytes)


def _grant(row):
    require(row is not None, "configuration_verification_unavailable")
    raw, expected, state, revision, request, operation, attempt, claim, revoked, settled = row
    grant = CanonicalRecord(bytes(raw))
    require(grant.digest == expected)
    value = grant.record
    _record("ConfigurationVerificationGrant", value["grant"])
    if value["profile"] == CASE_PROFILE:
        from .case_verification_accounting import validate_grant

        validate_grant(grant)
    else:
        require(value["profile"] in (MODEL_PROFILE, PUBLICATION_PROFILE))
        fixture = value.get("fixture_manifest")
        if isinstance(fixture, dict):
            require(fixture.get("profile") != CASE_PROFILE)
            require(
                "worker_registration_id" not in fixture and "observer_workload_id" not in fixture
            )
    require(state in ("issued", "held", "claimed", "unknown", "completed"))
    integer(revision)
    return grant, {
        "state": state,
        "revision": revision,
        "request_sha256": request,
        "operation_id": operation,
        "attempt_id": attempt,
        "claim_receipt": bytes(claim) if claim is not None else None,
        "revoked_at": revoked,
        "settled_cost_microunits": settled,
    }


def _read_verification_grant(
    connection, *, deployment_id, environment_id, verification_id, lock=False
):
    """SQL-only read inside an already authenticated owning transaction."""
    scope = tuple(identity(v) for v in (deployment_id, environment_id, verification_id))
    row = connection.execute(
        "SELECT record,record_sha256,state,reservation_revision,reservation_request_sha256,"
        "reservation_operation_id,attempt_id,claim_receipt,revoked_at,settled_cost_microunits "
        "FROM aep.configuration_verification_grants WHERE deployment_id=%s AND environment_id=%s "
        "AND verification_id=%s" + (" FOR UPDATE" if lock else ""),
        scope,
    ).fetchone()
    record, state = _grant(row)
    if record.record["profile"] == CASE_PROFILE:
        grant = record.record["grant"]
        require(
            (grant["deployment_id"], grant["environment_id"], grant["verification_id"]) == scope
        )
    return record, state


def read_verification_grant(connection, binding, *, deployment_id, environment_id, verification_id):
    from .configuration_publication import _transaction

    with _transaction(connection, binding):
        record, _state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
        )
        return record


def _current(connection, record, state, now, *, dispatch):
    """Completion history survives supersession, never explicit revocation/recovery."""
    value = record.record
    grant = value["grant"]
    require(state["revoked_at"] is None, "configuration_verification_revoked")
    row = connection.execute(
        "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s FOR SHARE",
        (grant["deployment_id"], grant["environment_id"]),
    ).fetchone()
    require(
        row is not None and row[0] == grant["recovery_generation"], "configuration_recovery_changed"
    )
    if dispatch:
        _require_current_policy()
        from .configuration_publication import _head

        head = _head(connection, grant["deployment_id"], grant["environment_id"])
        require(head is not None and head["desired_generation"] == grant["desired_generation"])
        require(head["fence"] == value["fence"] and head["policy_sha256"] == value["policy_sha256"])
        finite_window(grant, now)
    return grant


def _reference(record, state):
    grant = record.record["grant"]
    return VerificationReservationRef(
        canonical_json(
            {
                "deployment_id": grant["deployment_id"],
                "environment_id": grant["environment_id"],
                "verification_id": grant["verification_id"],
                "grant_sha256": digest(canonical_json(grant)),
                "reservation_id": grant["budget"]["reservation_id"],
                "reservation_revision": state["revision"],
                "request_sha256": state["request_sha256"],
            }
        )
    )


def reserve_verification(
    connection,
    binding,
    *,
    deployment_id,
    environment_id,
    verification_id,
    operation_id,
    request_bytes,
    cancel_event,
    attempt_owner,
):
    require(type(attempt_owner) is VerificationAttemptOwner and attempt_owner in _ATTEMPTS)
    require(connection is attempt_owner._connection and binding == attempt_owner._binding)
    check_cancellation(cancel_event)
    identity(operation_id)
    require(type(request_bytes) is bytes and 0 < len(request_bytes) <= 65536)
    request = digest(request_bytes)
    with attempt_owner._transaction():
        _guard(connection, deployment_id, environment_id)
        from .configuration_publication import _head

        _head(connection, deployment_id, environment_id, lock=True)
        record, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            lock=True,
        )
        _current(connection, record, state, _clock(connection), dispatch=False)
        require(record.record["profile"] == MODEL_PROFILE)
        require(operation_id == record.record["operation_id"])
        require(request == record.record["fixture_manifest"]["request_sha256"])
        if state["state"] != "issued":
            require(
                state["request_sha256"] == request and state["operation_id"] == operation_id,
                "configuration_reservation_conflict",
            )
            # Original held reference, never a renewed revision/deadline or send permission.
            return _reference(record, {**state, "revision": 2})
        _current(connection, record, state, _clock(connection), dispatch=True)
        check_cancellation(cancel_event)
        updated = connection.execute(
            "UPDATE aep.configuration_verification_grants SET state='held',reservation_revision=2,"
            "reservation_request_sha256=%s,reservation_operation_id=%s WHERE verification_id=%s "
            "AND state='issued' AND reservation_revision=1",
            (request, operation_id, verification_id),
        )
        require(updated.rowcount == 1)
        _current(connection, record, state, _clock(connection), dispatch=True)
        check_cancellation(cancel_event)
        return _reference(record, {**state, "revision": 2, "request_sha256": request})


def _claimable(reservation, record, state, attempt_id):
    require(type(reservation) is VerificationReservationRef)
    expected = _reference(record, {**state, "revision": 2})
    require(
        expected.canonical_bytes == reservation.canonical_bytes,
        "configuration_reservation_conflict",
    )
    identity(attempt_id)
    # Even exact replay of a committed claim is historical, not send permission.
    require(
        state["state"] == "held" and state["revision"] == 2 and state["attempt_id"] is None,
        "configuration_send_already_claimed",
    )


def _claim_plan(record, raw_plan, stored_plan):
    plan = _plan(raw_plan)
    value, grant = record.record, record.record["grant"]
    require(plan["profile"] == MODEL_PROFILE, "configuration_verification_plan_changed")
    require(
        raw_plan == stored_plan and digest(raw_plan) == value["plan_sha256"],
        "configuration_verification_plan_changed",
    )
    require(
        type(grant["budget"].get("max_model_calls")) is int,
        "configuration_verification_plan_changed",
    )
    require(
        plan["operation_id"] == value["operation_id"]
        and plan["expires_at"] == grant["expires_at"]
        and all(
            plan["budget"][key] == grant["budget"][key]
            for key in ("deadline", "max_tokens", "max_model_calls", "max_cost_microunits")
        ),
        "configuration_verification_plan_changed",
    )


def _execution_deadline(record, claimed_at, seconds, now):
    from ai_support.model_configurations.qualification import MAX_EXECUTION_SECONDS

    require(integer(seconds) <= MAX_EXECUTION_SECONDS)
    grant = record.record["grant"]
    deadline = min(
        timestamp(grant["expires_at"]),
        timestamp(grant["budget"]["deadline"]),
        claimed_at + timedelta(seconds=seconds),
    )
    require(now < deadline, "configuration_verification_expired")
    return deadline


async def claim_verification_send(
    connection, binding, *, reservation, attempt_id, coordination_owner, attempt_owner, cancel_event
):
    from .configuration_publication import _lease_current

    check_cancellation(cancel_event)
    require(type(reservation) is VerificationReservationRef)
    require(type(attempt_owner) is VerificationAttemptOwner)
    attempt_owner._assert_prepared(connection, binding, attempt_owner._raw_plan)
    value = reservation.record
    from .controller_authority import _publication_lease

    require(coordination_owner is attempt_owner._invocation.controller._coordination)
    lease = await _publication_lease(attempt_owner._invocation)
    check_cancellation(cancel_event)
    with attempt_owner._transaction() as phase:
        attempt_owner._admit_current_operation(connection)
        _guard(connection, value["deployment_id"], value["environment_id"])
        _lease_current(connection, lease, value["deployment_id"], value["environment_id"])
        attempt_owner._recheck_candidate(connection)
        record, state = _read_verification_grant(
            connection,
            deployment_id=value["deployment_id"],
            environment_id=value["environment_id"],
            verification_id=value["verification_id"],
            lock=True,
        )
        now = _clock(connection)
        grant = _current(connection, record, state, now, dispatch=True)
        stored_plan = _read_verification_plan(
            connection,
            deployment_id=value["deployment_id"],
            environment_id=value["environment_id"],
            operation_id=record.record["operation_id"],
        )
        require(record.record["profile"] == MODEL_PROFILE)
        _claim_plan(record, attempt_owner._raw_plan, stored_plan)
        deadline = _execution_deadline(
            record,
            now,
            strict_json(attempt_owner._plan.selected_settings_bytes)["deadline_seconds"],
            now,
        )
        require(
            record.record["import_sha256"] == digest(attempt_owner._plan.imported.canonical_bytes)
        )
        require(
            canonical_json(record.record["fixture_manifest"])
            == attempt_owner._plan.fixture_manifest_bytes
        )
        _lease_current(
            connection,
            lease,
            grant["deployment_id"],
            grant["environment_id"],
            expected_fence=record.record["fence"],
        )
        _claimable(reservation, record, state, attempt_id)
        claim = canonical_json(
            {
                "schema_version": 1,
                "attempt_id": attempt_id,
                "reservation": value,
                "claimed_at": utc(now),
                "execution_deadline": utc(deadline),
                "plan_sha256": digest(stored_plan),
                "grant_sha256": record.digest,
            }
        )
        check_cancellation(cancel_event)
        updated = connection.execute(
            "UPDATE aep.configuration_verification_grants SET state='claimed',reservation_revision=3,"
            "attempt_id=%s,claim_receipt=%s WHERE verification_id=%s AND state='held' AND reservation_revision=2",
            (attempt_id, claim, value["verification_id"]),
        )
        require(updated.rowcount == 1)
        from ai_support.model_configurations.qualification_store import _claim_probe_operation

        _claim_probe_operation(
            connection,
            phase=phase,
            operation=strict_json(attempt_owner._original_operation),
        )
        _current(connection, record, state, _clock(connection), dispatch=True)
        attempt_owner._recheck_candidate(connection)
        attempt_owner._admit_current_operation(connection)
        require(_clock(connection) < deadline, "configuration_verification_expired")
        lease.check(_clock(connection))
        check_cancellation(cancel_event)
    return CanonicalRecord(claim)


def mark_verification_unknown(
    connection,
    binding,
    *,
    deployment_id,
    environment_id,
    verification_id,
    attempt_id,
    attempt_owner,
):
    """Retain committed capacity on an ambiguous effect; never release or retry it."""

    require(type(attempt_owner) is VerificationAttemptOwner and attempt_owner in _ATTEMPTS)
    require(attempt_owner._connection is connection and attempt_owner._binding == binding)
    require(
        (deployment_id, environment_id)
        == (attempt_owner._deployment_id, attempt_owner._environment_id)
    )
    with attempt_owner._transaction() as phase:
        # Refusal here retains the original durable claim and attempt custody.
        operation = phase.operation
        _record_value, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            lock=True,
        )
        require(_record_value.record["profile"] == MODEL_PROFILE)
        require(state["attempt_id"] == identity(attempt_id))
        require(state["state"] in ("claimed", "unknown"))
        if state["state"] == "claimed":
            connection.execute(
                "UPDATE aep.configuration_verification_grants SET state='unknown',reservation_revision=reservation_revision+1 WHERE verification_id=%s",
                (verification_id,),
            )
        from ai_support.model_configurations.qualification_store import _mark_probe_unknown

        _mark_probe_unknown(connection, operation=operation)


def _read_completed_verification(
    connection, *, deployment_id, environment_id, verification_id, reservation_id
):
    record, state = _read_verification_grant(
        connection,
        deployment_id=deployment_id,
        environment_id=environment_id,
        verification_id=verification_id,
    )
    grant = record.record["grant"]
    require(state["state"] == "completed" and grant["budget"]["reservation_id"] == reservation_id)
    row = connection.execute(
        "SELECT record,record_sha256,report,report_sha256 FROM aep.configuration_verification_completions WHERE deployment_id=%s AND environment_id=%s AND verification_id=%s AND reservation_id=%s",
        (deployment_id, environment_id, verification_id, reservation_id),
    ).fetchone()
    require(row is not None)
    receipt = CompletionReceipt(bytes(row[0]))
    require(
        receipt.digest == row[1]
        and digest(bytes(row[2])) == row[3] == receipt.record["evidence_sha256"]
    )
    if record.record["profile"] == CASE_PROFILE:
        from .case_verification_accounting import verify_completed

        verify_completed(connection, record, state, receipt, bytes(row[2]))
    recovery = connection.execute(
        "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s",
        (deployment_id, environment_id),
    ).fetchone()
    require(recovery is not None, "configuration_recovery_unavailable")
    return CompletedVerification(
        CanonicalRecord(canonical_json(grant)),
        _reference(record, {**state, "revision": 2}).canonical_bytes,
        receipt.canonical_bytes,
        recovery[0],
        state["revoked_at"] is not None,
        bytes(row[2]),
    )


def read_completed_verification(connection, binding, **identities):
    from .configuration_publication import _transaction

    with _transaction(connection, binding):
        return _read_completed_verification(connection, **identities)


def read_verification_completion(connection, binding, **identities):
    return CompletionReceipt(
        canonical_json(read_completed_verification(connection, binding, **identities).completion)
    )


def _completion(record, state, report, now):
    """Validate a report from the fixed verifier; no public report-submission path."""
    grant = record.record["grant"]
    require(state["state"] in ("claimed", "unknown"))
    require(type(report) is CanonicalRecord and len(report.canonical_bytes) <= 65536)
    value = closed(report.record, REPORT_KEYS)
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(value["profile"] == record.record["profile"] == MODEL_PROFILE)
    require(
        value["verification_id"] == grant["verification_id"]
        and value["reservation_id"] == grant["budget"]["reservation_id"]
    )
    require(value["operation_id"] == state["operation_id"])
    require(
        value["status"] in ("succeeded", "failed", "blocked")
        and value["cleanup_status"] == "quiescent"
    )
    require(value["fixture_manifest_id"] == grant["fixture_manifest_id"])
    require(value["request_sha256"] == state["request_sha256"])
    for key in ("request_id", "fixture_manifest_id"):
        identity(value[key])
    for key in (
        "request_sha256",
        "response_sha256",
        "executor_transcript_sha256",
        "independent_observations_sha256",
        "model_profile_digest",
        "wire_contract_digest",
    ):
        hex_digest(value[key])
    require(type(value["blocking_codes"]) is list and len(value["blocking_codes"]) <= 32)
    for code in value["blocking_codes"]:
        identity(code)
    require((value["status"] == "succeeded") == (not value["blocking_codes"]))
    integer(value["observed_request_count"], 0)
    integer(value["observed_effect_count"], 0)
    require(value["observed_request_count"] <= 1 and value["observed_effect_count"] == 0)
    _record("ModelUsage", value["usage"])
    usage = value["usage"]
    # This profile settles the fixed target's measured zero charge. This is not
    # external provider billing, nor an inferred zero for absent usage evidence.
    require(usage["availability"] == "complete" and usage["billed_cost_microunits"] == 0)
    require(type(usage["billed_cost_microunits"]) is int)
    require(usage["total_input_tokens"] + usage["output_tokens"] <= grant["budget"]["max_tokens"])
    require(state.get("settled_cost_microunits") is None)
    finished = timestamp(value["observed_at"])
    require(
        finished <= now
        and finished < timestamp(grant["expires_at"])
        and finished < timestamp(grant["budget"]["deadline"])
    )
    finite_window(grant, now)
    receipt = {
        "verification_id": grant["verification_id"],
        "grant_sha256": digest(canonical_json(grant)),
        "reservation_id": grant["budget"]["reservation_id"],
        "terminal_revision": state["revision"] + 1,
        "evidence_artifact_id": "verification:" + report.digest,
        "evidence_sha256": report.digest,
        "transcript_sha256": value["executor_transcript_sha256"],
        "status": value["status"],
        "cleanup_status": value["cleanup_status"],
        "completed_at": utc(now),
    }
    receipt["receipt_sha256"] = digest(canonical_json(receipt))
    return CompletionReceipt(canonical_json(receipt))


def complete_model_verification(
    owner, *, deployment_id, environment_id, verification_id, reservation_id, operation_id
):
    """Invoke the fixed independent verifier, then commit one terminal receipt.

    No report, observations, successful flag or verifier callback is accepted.
    The original live target and executor must be quiet before this can finish.
    """
    import base64
    from dataclasses import asdict

    require(type(owner) is VerificationAttemptOwner and owner in _ATTEMPTS)
    from ai_support.model_configurations.qualification_probe import verify_model_probe

    identities = dict(
        deployment_id=deployment_id,
        environment_id=environment_id,
        verification_id=verification_id,
        reservation_id=reservation_id,
        operation_id=operation_id,
    )
    owner._identities(**identities)
    connection = owner._connection
    with owner._transaction():
        owner._admit_current_operation(connection)
        record, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
        )
        require(record.record["profile"] == MODEL_PROFILE)
        if state["state"] == "completed":
            return CompletionReceipt(
                canonical_json(
                    _read_completed_verification(
                        connection,
                        deployment_id=deployment_id,
                        environment_id=environment_id,
                        verification_id=verification_id,
                        reservation_id=reservation_id,
                    ).completion
                )
            )
    # No database lock spans the independent target/child observations.
    report = CanonicalRecord(verify_model_probe(owner, **identities))
    raw, lifecycle = owner.read_model_probe_evidence(**identities)
    target_rows = owner.read_model_probe_target_bytes(**identities)
    require(type(target_rows) is tuple and len(target_rows) == 1)
    target_request, target_response = target_rows[0]
    observations = canonical_json(
        {"target": strict_json(raw.target_observation_bytes), "lifecycle": asdict(lifecycle)}
    )
    require(digest(observations) == report.record["independent_observations_sha256"])
    artifacts = canonical_json(
        {
            "request": base64.b64encode(raw.request_bytes).decode("ascii"),
            "response": base64.b64encode(raw.response_bytes).decode("ascii"),
            "transcript": base64.b64encode(raw.executor_transcript_bytes).decode("ascii"),
            "target_request": base64.b64encode(target_request).decode("ascii"),
            "target_response": base64.b64encode(target_response).decode("ascii"),
            "observations": base64.b64encode(observations).decode("ascii"),
        }
    )
    require(len(artifacts) <= 8 * 1024**2)
    with owner._transaction():
        owner._admit_current_operation(connection)
        _guard(connection, deployment_id, environment_id)
        record, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            lock=True,
        )
        require(record.record["profile"] == MODEL_PROFILE)
        if state["state"] == "completed":
            return CompletionReceipt(
                canonical_json(
                    _read_completed_verification(
                        connection,
                        deployment_id=deployment_id,
                        environment_id=environment_id,
                        verification_id=verification_id,
                        reservation_id=reservation_id,
                    ).completion
                )
            )
        require(state["attempt_id"] == strict_json(owner._attempt_bytes)["attempt_id"])
        _current(connection, record, state, _clock(connection), dispatch=False)
        receipt = _completion(record, state, report, _clock(connection))
        connection.execute(
            "INSERT INTO aep.configuration_verification_completions(deployment_id,environment_id,"
            "record,record_sha256,verification_id,reservation_id,report,report_sha256,artifacts,artifacts_sha256) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                deployment_id,
                environment_id,
                receipt.canonical_bytes,
                receipt.digest,
                verification_id,
                reservation_id,
                report.canonical_bytes,
                report.digest,
                artifacts,
                digest(artifacts),
            ),
        )
        updated = connection.execute(
            "UPDATE aep.configuration_verification_grants SET state='completed',"
            "settled_cost_microunits=%s,reservation_revision=reservation_revision+1 "
            "WHERE verification_id=%s AND reservation_revision=%s AND state IN ('claimed','unknown')",
            (report.record["usage"]["billed_cost_microunits"], verification_id, state["revision"]),
        )
        require(updated.rowcount == 1)
        # Recheck the actual clock after writes; expiry rolls the whole receipt
        # and settlement back, leaving the original uncertain capacity held.
        finite_window(record.record["grant"], _clock(connection))
        owner._admit_current_operation(connection)
        finite_window(record.record["grant"], _clock(connection))
    return receipt


def revoke_verification(connection, binding, *, deployment_id, environment_id, verification_id):
    """Protected explicit revocation survives completion and ordinary expiry."""
    from .configuration_publication import _transaction

    with _transaction(connection, binding):
        _guard(connection, deployment_id, environment_id)
        _record_value, state = _read_verification_grant(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            lock=True,
        )
        require(
            _record_value.record["profile"] != CASE_PROFILE, "case_source_participant_unavailable"
        )
        if state["revoked_at"] is None:
            updated = connection.execute(
                "UPDATE aep.configuration_verification_grants SET revoked_at=clock_timestamp(),"
                "reservation_revision=reservation_revision+1 WHERE verification_id=%s AND revoked_at IS NULL",
                (verification_id,),
            )
            require(updated.rowcount == 1)


def release_completed_attempt(owner, **identities):
    """Release only a positively completed/quiescent live owner, never unknown."""
    require(type(owner) is VerificationAttemptOwner and owner in _ATTEMPTS)
    owner._identities(**identities)
    owner.read_model_probe_evidence(**identities)
    require(owner.read_accounting(**identities)["state"] == "completed")
    _ATTEMPTS.remove(owner)
