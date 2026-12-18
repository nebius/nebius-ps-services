"""Private whole-P plan producer on the existing application original owner.

This prepares immutable originals only. It issues no grant, claim, effect,
publication receipt or public activation success, and accepts no supplied plan.
"""

import asyncio
import base64
import hmac
import os
import re
from dataclasses import dataclass
from threading import Event, current_thread

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from starlette.requests import Request

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import Domain, fail
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.c10_tail_records import C10Tail
from ai_support.domain_budgets.publication_source_records import plan_binding
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition
from ai_support.local_operators.installation import lock_platform
from ai_support.model_configurations.publication_admission import (
    _capture_operation,
    _operation_reference,
    _prepare_operation,
    _publisher,
    validate_command,
)
from ai_support.model_configurations.qualification_publication import (
    PublisherAdmission,
    lock_project_authorities,
    prepare_publication_mappings,
)
from ai_support.model_configurations.qualification_store import operation_context
from ai_support.model_configurations.service import ModelConfigurations
from ai_support.model_gateway.publication import lock_gateway
from ai_support.security import digest as session_digest

from .c10_source_delta import (
    _assert_change,
    _physical_changes,
    _source_change_current,
    _source_witnesses,
)
from .c10_source_footprint import _capture_current
from .c10_source_guard import (
    _assert_current,
    _assert_foundation,
    _clear_prephase,
    _continue_current,
    _enter_foundation,
)
from .configuration_database import _require_unsealed
from .configuration_inputs import PUBLICATION_PROFILE, digest, require, timestamp, utc
from .configuration_publication import (
    _head,
    _read_active_configuration,
    _read_imported_configuration,
)
from .domain_enrollment_authority import _original_owner
from .installation_database_child import _pair
from .installation_database_io import validate_payload
from .publication_profile_records import (
    PublicationPlan,
    PublicationProfile,
    parse_selector,
    parse_template,
)
from .registry import _clock, _guard


def _template(imported, profile):
    """Only authenticated retained inventory bytes can select the template."""
    source = strict_json(imported.loader_inputs.transport_bytes, max_bytes=32 * 1024**2)
    manifest = strict_json(base64.b64decode(source["bytes"]["raw_manifest"], validate=True))
    rows = [
        row for row in manifest["artifacts"] if row["artifact_id"] == profile.template_artifact_id
    ]
    require(len(rows) == 1, "publication_template_unavailable")
    row = rows[0]
    require(
        row["kind"] == "policy"
        and row["digest_kind"] == "blob"
        and row["digest"] == profile.template_sha256
        and row["digest"] in imported.record["payload_digests"],
        "publication_template_unavailable",
    )
    originals = imported.artifact_bytes_by_id
    require(len(dict(originals)) == len(originals), "publication_template_unavailable")
    raw = dict(originals).get(profile.template_artifact_id)
    require(
        type(raw) is bytes and digest(raw) == profile.template_sha256,
        "publication_template_unavailable",
    )
    parse_template(raw)
    return raw


def _key(entry):
    return tuple(entry[key] for key in ("tenant_id", "application_project_id", "configuration_id"))


def _authorities(connection, publisher, scopes, reference):
    actual = lock_project_authorities(connection, publisher, scopes)
    require(
        all(value.current_session.principal_id == reference[0] for value in actual.values()),
        "publication_publisher_changed",
    )
    candidate = operation_context(reference[2])["project_revision"]
    selected = actual[(candidate["tenant_id"], candidate["application_project_id"])]
    require(
        not candidate["requires_credentials_manage"]
        or "project.credentials.manage" in selected.project_permissions,
        "publication_publisher_changed",
    )
    return actual


def _scopes(imported, active, reference):
    """Discover the complete scope from retained original bytes, before locks."""
    entries = imported.project_model_publications
    require(0 < len(entries) <= 256, "publication_mapping_unavailable")
    proposed = {_key(entry): entry for entry in entries}
    require(len(proposed) == len(entries), "publication_mapping_unavailable")
    previous = active.project_model_publications if active else ()
    require(len(previous) <= 256, "publication_mapping_unavailable")
    old = {_key(entry) for entry in previous}
    require(len(old) == len(previous), "publication_mapping_unavailable")
    require(old <= set(proposed), "publication_active_mapping_removed")
    context = operation_context(reference[2])
    candidate = context["project_revision"]
    selected = proposed.get(_key(candidate))
    require(
        selected is not None
        and all(
            selected[key] == candidate[key]
            for key in ("candidate_digest", "environment_id", "settings", "source_pins")
        )
        and selected["configuration_revision"] == candidate["revision"],
        "publication_candidate_changed",
    )
    return tuple(sorted({key[:2] for key in proposed}))


def _derive(imported, active, reference, profile, template_raw, gateway, mappings):
    """Deterministic plan bytes: never renew the original absolute deadline."""
    template = parse_template(template_raw)
    scopes = _scopes(imported, active, reference)
    entries = sorted(imported.project_model_publications, key=_key)
    require(
        len(mappings) == len(entries) and [row["declaration"] for row in mappings] == entries,
        "publication_mapping_changed",
    )
    predecessors = (
        {_key(entry): entry for entry in active.project_model_publications} if active else {}
    )
    require(
        all(
            row["expected_active_revision"]
            == (
                predecessors[_key(row["declaration"])]["configuration_revision"]
                if _key(row["declaration"]) in predecessors
                else None
            )
            and row["expected_active_publication_id"]
            == (active.active_publication_id if active else None)
            for row in mappings
        ),
        "publication_predecessor_changed",
    )
    cutoffs = [timestamp(template["execution_cutoff"])]
    for row in mappings:
        if row["qualification_valid_until"] is not None:
            cutoffs.append(timestamp(row["qualification_valid_until"]))
    context = operation_context(reference[2])
    operation = strict_json(reference[3])
    candidate, original = context["project_revision"], imported.record
    desired, review = original["desired_revision"], original["review_evidence"]
    value = dict(
        schema_version=1,
        profile=PUBLICATION_PROFILE,
        operation_id=operation["operation_id"],
        tenant_id=candidate["tenant_id"],
        application_project_id=candidate["application_project_id"],
        configuration_id=candidate["configuration_id"],
        configuration_revision=candidate["revision"],
        candidate_digest=candidate["candidate_digest"],
        context_sha256=digest(reference[2]),
        template=dict(artifact_id=profile.template_artifact_id, sha256=profile.template_sha256),
        original=dict(
            deployment_id=original["deployment_id"],
            environment_id=original["environment_id"],
            import_sha256=digest(imported.canonical_bytes),
            configuration_digest=desired["configuration_digest"],
            profile_sha256=original["profile_sha256"],
            release_manifest_digest=original["release_manifest_digest"],
            desired_generation=desired["generation"],
            review_evidence_id=review["review_evidence_id"],
            review_policy_digest=review["review_policy_digest"],
            policy_sha256=original["policy_sha256"],
            recovery_generation=original["recovery_generation"],
        ),
        whole_publication=dict(
            expected_active_digest=active.record["desired_revision"]["configuration_digest"]
            if active
            else None,
            expected_active_generation=active.record["desired_revision"]["generation"]
            if active
            else None,
            expected_active_publication_id=active.active_publication_id if active else None,
            mapping_sha256=digest(canonical_json(list(mappings))),
            affected_scopes_sha256=digest(canonical_json([list(scope) for scope in scopes])),
            mapping_count=len(mappings),
            affected_scope_count=len(scopes),
        ),
        gateway=gateway,
        expires_at=template["expires_at"],
        execution_cutoff=utc(min(cutoffs)),
        budget=template["budget"],
    )
    return PublicationPlan(canonical_json(value))


def _store(owner, lease, change, plan, template_raw):
    _original_owner(owner)
    _assert_change(owner, lease, change)
    call = _pending_admission(owner, lease)
    require(call.plan is plan and call.template_raw == template_raw, "publication_original_changed")
    connection = owner._opened_connection
    value = plan.record
    original = value["original"]
    scope = (original["deployment_id"], original["environment_id"], value["operation_id"])
    expected = (
        plan.canonical_bytes,
        plan.digest,
        template_raw,
        value["template"]["sha256"],
        value["context_sha256"],
        original["import_sha256"],
        original["desired_generation"],
    )
    prior = connection.execute(
        "SELECT record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation "
        "FROM aep.configuration_verification_plans WHERE deployment_id=%s AND environment_id=%s "
        "AND operation_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if prior is not None:
        actual = (bytes(prior[0]), prior[1], bytes(prior[2]), *prior[3:])
        require(actual == expected, "publication_original_changed")
        return
    connection.execute(
        "INSERT INTO aep.configuration_verification_plans(deployment_id,environment_id,operation_id,"
        "record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (*scope, *expected),
    )


@dataclass(slots=True, repr=False)
class _Call:
    task: object
    connection: object
    selector: dict
    thread: object = None
    request: object = None
    configuration: object = None
    command: object = None
    token: object = None
    target: object = None
    service: object = None
    reference: object = None
    plan: object = None
    template_raw: object = None
    change: object = None


_PENDING = {}


def _pending_admission(owner, lease):
    pending = _PENDING.get(owner)
    require(pending is not None, "publication_joined_execution_required")
    control, call, original_lease = pending
    require(
        type(control) is PublicationOriginalControl
        and control._owner is owner
        and original_lease is lease,
        "publication_joined_execution_required",
    )
    control._check(call)
    _assert_change(owner, lease, call.change)
    return call


def _pending_plan(owner, lease):
    call = _pending_admission(owner, lease)
    require(
        type(call.plan) is PublicationPlan and type(call.template_raw) is bytes,
        "publication_original_changed",
    )
    return call.plan, call.template_raw


def _source_identity(plan, scope, command):
    value = plan.record
    return dict(
        **{name: value["original"][name] for name in ("deployment_id", "environment_id")},
        **{
            name: value[name]
            for name in (
                "tenant_id",
                "application_project_id",
                "configuration_id",
                "configuration_revision",
                "operation_id",
                "candidate_digest",
                "context_sha256",
            )
        },
        operation_kind="activate",
        command=command,
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(canonical_json(scope)),
        publication_binding=plan_binding(plan),
    )


def _source_plan(change, identity, action, plan, after):
    stored = change.stored
    require(stored.head is not None and stored.tails, "publication_enrollment_required")
    previous = [
        raw
        for raw in stored.tails
        if C10Tail(raw).record["kind"] == "source"
        and C10Tail(raw).record["body"]["request"]["identity"]["operation_id"]
        == identity["operation_id"]
    ]
    before = C10Tail(previous[-1]).record["body"]["request"]["after"] if previous else None
    request = dict(
        identity=identity,
        transition=action,
        before=before,
        after=dict(
            revision=1 if action == "admit" else 2,
            phase="admitted" if action == "admit" else "planned",
            plan_sha256=None if action == "admit" else plan.digest,
        ),
        operation_state="accepted",
        blocking_codes=[],
        plan=None
        if action == "admit"
        else dict(
            record_sha256=plan.digest,
            template_sha256=plan.record["template"]["sha256"],
            context_sha256=identity["context_sha256"],
            import_sha256=plan.record["original"]["import_sha256"],
            generation=plan.record["original"]["desired_generation"],
        ),
        source_before_sha256=change.before.source_sha256,
        source_after_sha256=after.source_sha256,
        changes=_source_witnesses(_physical_changes(change.before, after)),
    )
    return plan_source_transition(
        authority=change.authority.record,
        head=stored.head,
        tail_anchor=stored.tails[-1],
        request=request,
        previous_source_tail=previous[-1] if previous else None,
        operations=stored.operations,
        tails=stored.tails,
    )


def _replay_source(owner, lease, plan, scope=None, command=None):
    from .publication_source_originals import _publication_originals

    with _source_change_current(owner, lease) as change:
        stored = change.stored
        require(stored.head is not None and stored.tails, "publication_enrollment_required")
        rows = [
            raw
            for raw in stored.tails
            if C10Tail(raw).record["kind"] == "source"
            and C10Tail(raw).record["body"]["request"]["identity"]["operation_id"]
            == plan.record["operation_id"]
        ]
        require(len(rows) in (2, 3), "publication_source_tail_missing")
        admitted, planned = [C10Tail(raw).record["body"]["request"] for raw in rows[:2]]
        identity = admitted["identity"]
        require(
            admitted["transition"] == "admit"
            and planned["transition"] == "plan"
            and identity == planned["identity"]
            and identity["publication_binding"] == plan_binding(plan),
            "publication_source_tail_changed",
        )
        if scope is not None:
            require(
                identity["idempotency_scope"] == scope and identity["command"] == command,
                "publication_receipt_changed",
            )
        latest = C10Tail(rows[-1]).record["body"]["request"]
        require(
            len(rows) == 2 or (latest["transition"] == "refuse" and latest["identity"] == identity),
            "publication_source_tail_changed",
        )
        require(
            _publication_originals(owner, lease, latest).canonical_bytes == plan.canonical_bytes,
            "publication_original_changed",
        )
        replay = plan_source_transition(
            authority=change.authority.record,
            head=stored.head,
            tail_anchor=stored.tails[-1],
            request=latest,
            previous_source_tail=rows[-2],
            operations=stored.operations,
            tails=stored.tails,
            retained_transition_tail=rows[-1],
        )
        storage._persist_current(owner, lease, replay, change)


class PublicationOriginalControl:
    """Fixed startup producer; an operation selector confers no authority."""

    def __init__(self, original_owner, *, domain, profile, origin, approvals):
        _original_owner(original_owner)
        require(
            type(domain) is Domain and type(profile) is PublicationProfile,
            "publication_dependencies_required",
        )
        require(
            type(origin) is str and bool(origin) and type(approvals) is bytes,
            "publication_dependencies_required",
        )
        payload = validate_payload(strict_json(original_owner._lineage.payload_raw))
        require(
            original_owner._lineage.originals.profile.domain == "application_db"
            and payload["binding"] == domain.pool.binding,
            "publication_database_scope",
        )
        self._owner, self._domain, self._profile = original_owner, domain, profile
        self._origin, self._approvals = origin, approvals
        self._pid, self._thread, self._loop = (
            os.getpid(),
            current_thread(),
            asyncio.get_running_loop(),
        )
        self._call = None

    def __repr__(self):
        return "<PrivatePublicationOriginalControl redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Publication control cannot be serialized")

    def _entry(self):
        require(
            self._pid == os.getpid()
            and self._thread is current_thread()
            and self._loop is asyncio.get_running_loop(),
            "publication_local_owner_required",
        )
        _original_owner(self._owner)

    def _check(self, call):
        owner = self._owner
        _original_owner(owner)
        require(
            self._call is call
            and type(call) is _Call
            and call.connection is owner._opened_connection
            and tuple(owner._workers) == (call.task,)
            and not call.task.done()
            and owner._busy
            and call.thread is current_thread(),
            "publication_joined_execution_required",
        )

    def _execute(self, call):
        """Replay an already atomically admitted original; never adopt an orphan."""
        from .publication_source_originals import _reconstruct, _retained_imports, _retained_plan

        require(call.thread is None, "publication_joined_execution_required")
        call.thread = current_thread()
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None
            and owner._current_source_lease is None
            and owner._current_source_prephase is None,
            "publication_fresh_transaction_required",
        )
        try:
            with connection.transaction():
                owner._current_source_connection = connection
                foundation = _enter_foundation(owner)
                payload = validate_payload(strict_json(foundation.payload))
                require(payload["binding"] == domain.pool.binding, "publication_database_scope")
                identity = payload["origin"]["identity"]
                scope = {key: identity[key] for key in ("deployment_id", "environment_id")}
                reference = _operation_reference(connection, call.selector)
                publisher = _publisher(domain, call.selector, reference)
                plan, template_raw = _retained_plan(
                    connection, (*scope.values(), call.selector["operation_id"])
                )
                imported, active = _retained_imports(connection, plan)
                scopes = _scopes(imported, active, reference)
                _authorities(connection, publisher, scopes, reference)
                _assert_foundation(owner, foundation)
                lease = _continue_current(owner, foundation)
                platform = scope["deployment_id"], scope["environment_id"]
                lock_platform(connection, platform)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present", "publication_original_changed")
                    _require_unsealed(cursor, platform)
                _guard(connection, *platform)

                def check():
                    self._check(call)
                    _assert_current(owner, lease)
                    _authorities(connection, publisher, scopes, reference)
                    require(
                        _operation_reference(connection, call.selector) == reference,
                        "publication_operation_changed",
                    )
                    _assert_current(owner, lease)

                check()
                require(
                    _operation_reference(connection, call.selector, lock=True) == reference,
                    "publication_operation_changed",
                )
                require(
                    plan.record["template"]
                    == dict(
                        artifact_id=self._profile.template_artifact_id,
                        sha256=self._profile.template_sha256,
                    ),
                    "publication_template_changed",
                )
                _reconstruct(connection, plan, template_raw, reference)
                check()
                _replay_source(owner, lease, plan)
                check()
            self._check(call)
            return plan
        finally:
            owner._current_source_connection = owner._current_source_lease = None
            _clear_prephase(owner)

    async def prepare(self, raw_selector, cancel_event):
        self._entry()
        require(
            type(cancel_event) is Event and cancel_event is self._owner._cancel,
            "publication_cancel_owner_required",
        )
        require(self._call is None, "publication_busy")
        selector = parse_selector(raw_selector)
        owner = self._owner

        async def operation():
            await asyncio.sleep(0)
            await owner._refresh()
            call = _Call(asyncio.current_task(), owner._opened_connection, selector)
            self._call = call
            try:
                return await asyncio.to_thread(self._execute, call)
            finally:
                self._call = None

        return await owner._invoke(operation)

    def _execute_admission(self, call):
        from .publication_source_originals import _retained_imports, _retained_plan

        require(call.thread is None, "publication_joined_execution_required")
        call.thread = current_thread()
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None
            and owner._current_source_lease is None
            and owner._current_source_prephase is None,
            "publication_fresh_transaction_required",
        )
        tenant, project = call.selector["tenant_id"], call.selector["application_project_id"]
        require(call.request.url.path == call.target, "publication_request_changed")
        try:
            with connection.transaction():
                owner._current_source_connection = connection
                foundation = _enter_foundation(owner)
                payload = validate_payload(strict_json(foundation.payload))
                require(payload["binding"] == domain.pool.binding, "publication_database_scope")
                platform = tuple(
                    payload["origin"]["identity"][name]
                    for name in ("deployment_id", "environment_id")
                )
                original_scope = dict(
                    zip(("deployment_id", "environment_id"), platform, strict=True)
                )
                publisher = PublisherAdmission.restore(
                    domain,
                    canonical_json(
                        dict(
                            schema_version=1,
                            tenant_id=tenant,
                            session_hash=session_digest(call.token),
                        )
                    ),
                )
                for name, value in (("aep.tenant_id", tenant), ("aep.project_id", project)):
                    connection.execute("SELECT set_config(%s,%s,true)", (name, value))
                current = domain.current_project_authority(
                    connection, tenant, session_digest(call.token)
                )
                if (
                    domain.request_session(call.request, tenant) != (tenant, call.token)
                    or call.request.headers.get("origin") != self._origin
                    or not hmac.compare_digest(
                        call.request.headers.get("x-csrf-token", ""), domain.csrf(call.token)
                    )
                ):
                    fail(403)
                domain.contract_identity(call.request)
                keys = call.request.headers.getlist("idempotency-key")
                if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
                    fail(400)
                scope = dict(
                    tenant_id=tenant,
                    principal_id=current.current_session.principal_id,
                    operation="activate_project_model_configuration",
                    target=call.request.url.path,
                    retry_key=keys[0],
                )
                receipt = connection.execute(
                    "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s "
                    "AND operation=%s AND target=%s AND retry_key=%s",
                    tuple(scope.values()),
                ).fetchone()
                before = None
                if receipt is None:
                    before = _head(connection, **original_scope)
                    require(before is not None, "publication_import_unavailable")
                    imported = _read_imported_configuration(
                        connection, **original_scope, generation=before["desired_generation"]
                    )
                    active = _read_active_configuration(connection, **original_scope)
                else:
                    domain.registry.validate("ProjectModelOperation", receipt[0])
                    plan, template_raw = _retained_plan(
                        connection, (*platform, receipt[0]["operation_id"])
                    )
                    imported, active = _retained_imports(connection, plan)
                entries = imported.project_model_publications
                require(0 < len(entries) <= 256, "publication_mapping_unavailable")
                scopes = tuple(
                    sorted(
                        {(entry["tenant_id"], entry["application_project_id"]) for entry in entries}
                    )
                )
                require((tenant, project) in scopes, "publication_candidate_changed")
                authorities = lock_project_authorities(connection, publisher, scopes)
                session = domain.session_view(authorities[(tenant, project)], call.token)
                require(
                    session["principal_id"] == scope["principal_id"],
                    "publication_publisher_changed",
                )
                require(
                    domain.mutation(call.request, session, "project.models.manage", self._origin)
                    == keys[0],
                    "publication_request_changed",
                )
                _assert_foundation(owner, foundation)
                lease = _continue_current(owner, foundation)
                lock_platform(connection, platform)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present", "publication_original_changed")
                    _require_unsealed(cursor, platform)
                _guard(connection, *platform)

                def check():
                    self._check(call)
                    _assert_current(owner, lease)
                    require(
                        call.request.url.path == call.target
                        and call.request.method == "POST"
                        and not call.request.query_params,
                        "publication_request_changed",
                    )
                    require(
                        domain.request_session(call.request, tenant) == (tenant, call.token),
                        "publication_publisher_changed",
                    )
                    actual = lock_project_authorities(connection, publisher, scopes)
                    require(
                        all(
                            value.current_session.principal_id == scope["principal_id"]
                            for value in actual.values()
                        ),
                        "publication_publisher_changed",
                    )
                    updated = domain.session_view(actual[(tenant, project)], call.token)
                    require(
                        domain.mutation(
                            call.request, updated, "project.models.manage", self._origin
                        )
                        == keys[0],
                        "publication_request_changed",
                    )
                    _assert_current(owner, lease)
                    return updated

                check()
                if receipt is None:
                    require(
                        _head(connection, **original_scope, lock=True) == before,
                        "publication_head_changed",
                    )
                    recovery = connection.execute(
                        "SELECT recovery_generation FROM aep.local_platforms "
                        "WHERE deployment_id=%s AND environment_id=%s",
                        platform,
                    ).fetchone()
                    require(
                        recovery == (before["recovery_generation"],)
                        and recovery[0] == imported.record["recovery_generation"]
                        and before["policy_sha256"] == imported.record["policy_sha256"],
                        "publication_recovery_changed",
                    )
                    gateway = lock_gateway(connection, **original_scope)
                    mappings = prepare_publication_mappings(
                        connection, publisher, imported, _clock(connection)
                    )
                    call.service = ModelConfigurations(
                        connection, domain, check(), project, self._approvals
                    )
                    call.reference = _prepare_operation(
                        owner, lease, call.service, call.request, call.configuration, call.command
                    )
                    template_raw = _template(imported, self._profile)
                    plan = _derive(
                        imported,
                        active,
                        call.reference,
                        self._profile,
                        template_raw,
                        gateway,
                        mappings,
                    )
                    plan.check_time(_clock(connection))
                    _authorities(connection, publisher, scopes, call.reference)
                else:
                    require(
                        plan.record["template"]
                        == dict(
                            artifact_id=self._profile.template_artifact_id,
                            sha256=self._profile.template_sha256,
                        ),
                        "publication_template_changed",
                    )
                _digest, previous = domain.lookup_admission(
                    connection,
                    check(),
                    keys[0],
                    scope["operation"],
                    scope["target"],
                    call.command,
                    validate_after_lock=check,
                )
                require((previous is None) == (receipt is None), "publication_receipt_changed")
                if previous is not None:
                    require(previous[1] == receipt[0], "publication_receipt_changed")
                    _replay_source(owner, lease, plan, scope, call.command)
                    result = previous
                else:
                    call.plan, call.template_raw = plan, template_raw
                    identity = _source_identity(plan, scope, call.command)
                    _PENDING[owner] = self, call, lease
                    with _source_change_current(owner, lease) as change:
                        call.change = change
                        require(change.stored.head is not None, "publication_enrollment_required")

                        def produce(actual_digest):
                            require(actual_digest == _digest, "publication_request_changed")
                            return _capture_operation(
                                owner,
                                lease,
                                change,
                                call.service,
                                call.request,
                                call.configuration,
                                call.command,
                            )

                        result = domain.admitted(
                            connection,
                            check(),
                            keys[0],
                            scope["operation"],
                            scope["target"],
                            call.command,
                            produce,
                            validate_after_lock=check,
                        )
                        require(
                            result[1] == strict_json(call.reference[3]),
                            "publication_receipt_changed",
                        )
                        transition = _source_plan(
                            change, identity, "admit", plan, _capture_current(owner, lease)
                        )
                        storage._persist_current(owner, lease, transition, change)
                    call.change = None
                    with _source_change_current(owner, lease) as change:
                        call.change = change
                        _store(owner, lease, change, plan, template_raw)
                        transition = _source_plan(
                            change, identity, "plan", plan, _capture_current(owner, lease)
                        )
                        storage._persist_current(owner, lease, transition, change)
                    call.change = None
                    plan.check_time(_clock(connection))
                check()
                if receipt is None:
                    plan.check_time(_clock(connection))
            self._check(call)
            return result
        finally:
            _PENDING.pop(owner, None)
            call.change = None
            owner._current_source_connection = owner._current_source_lease = None
            _clear_prephase(owner)

    async def admit(
        self, request, tenant_id, application_project_id, configuration_id, raw_body, cancel_event
    ):
        """Bounded internal Request entry. No HTTP route or relay is mounted here."""
        self._entry()
        require(
            type(cancel_event) is Event and cancel_event is self._owner._cancel,
            "publication_cancel_owner_required",
        )
        require(self._call is None and isinstance(request, Request), "publication_request_required")
        if request.method != "POST" or request.query_params:
            fail(400)
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            fail(415)
        require(
            type(raw_body) is bytes and 0 < len(raw_body) <= 4096, "publication_request_required"
        )
        command = strict_json(raw_body, max_bytes=4096)
        self._domain.registry.validate("ProjectModelConfigurationCommand", command)
        validate_command(configuration_id, command)
        from urllib.parse import unquote

        expected = f"/v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations/{configuration_id}/activate"
        require(unquote(request.url.path) == expected, "publication_request_required")
        tenant, token = self._domain.request_session(request, tenant_id)
        owner = self._owner

        async def operation():
            await asyncio.sleep(0)
            await owner._refresh()
            call = _Call(
                asyncio.current_task(),
                owner._opened_connection,
                dict(tenant_id=tenant, application_project_id=application_project_id),
                request=request,
                configuration=configuration_id,
                command=command,
                token=token,
                target=request.url.path,
            )
            self._call = call
            try:
                return await asyncio.to_thread(self._execute_admission, call)
            finally:
                self._call = None

        return await owner._invoke(operation)
