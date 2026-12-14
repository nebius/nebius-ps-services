"""Current, locally fenced Case authority; no qualification or ACL publisher."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from psycopg import Error as DatabaseError
from psycopg import sql

from ai_support.cases.contracts import (
    MAX_INTEGER,
    CaseWorkflowRegistration,
    InitiatingAuthority,
    load_case_source_binding,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import CurrentAuthorityError, CurrentProjectAuthority, fail

LIMIT = 2 * 1024 * 1024
OBSERVATION_KEYS = set(
    [
        "schema_version",
        "observation_id",
        "registration",
        "registration_digest",
        "activation",
        "registry_bundle",
        "registry_sha256",
        "registry_artifact_id",
        "verification",
        "verification_artifact",
        "registered_at",
    ]
)
HEAD_KEYS = set(
    [
        "schema_version",
        "deployment_id",
        "environment_id",
        "tenant_id",
        "application_project_id",
        "revision",
        "recovery_generation",
        "observation_id",
        "observation_digest",
        "updated_at",
    ]
)
AUDIENCE_KEYS = set(
    [
        "schema_version",
        "tenant_id",
        "application_project_id",
        "output_audience_id",
        "revision",
        "group_revision",
        "tenant_authorization_revision",
        "recovery_generation",
        "members",
        "observed_at",
    ]
)
GRANT_KEYS = set(
    [
        "schema_version",
        "tenant_id",
        "application_project_id",
        "revision",
        "source_binding_id",
        "source_binding_revision",
        "source_binding_digest",
        "subject",
        "source_profile_digest",
        "source_reference_digest",
        "connection_id",
        "connection_generation",
        "connection_authorization_generation",
        "entitlement_resolver_id",
        "capability_manifest_digest",
        "corpus_id",
        "tenant_authorization_revision",
        "recovery_generation",
        "checked_at",
        "expires_at",
        "evidence_artifact",
        "member_grants",
        "revoked_at",
    ]
)


def require(condition):
    if not condition:
        raise ValueError("Case authority rejected")


def sha(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def integer(value, minimum=1):
    require(type(value) is int and minimum <= value <= MAX_INTEGER)
    return value


def text(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", "strict")
    return value


def digest(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def instant(value):
    require(
        type(value) is str
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", value)
        is not None
    )
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.utcoffset() == timedelta(0))
    return result


def closed(value, keys):
    require(type(value) is dict and set(value) == keys)
    if "schema_version" in keys:
        require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    return value


def scope(row, tenant, project):
    require(row["tenant_id"] == tenant and row["application_project_id"] == project)


def artifact(registry, value, tenant, project):
    registry.validate("Artifact", value)
    scope(value, tenant, project)
    integer(value["bytes"], 0)
    digest(value["sha256"])


def observation(registry, value, now):
    closed(value, OBSERVATION_KEYS)
    text(value["observation_id"])
    registration = CaseWorkflowRegistration.from_mapping(value["registration"])
    require(value["registration_digest"] == registration.digest)
    require(instant(value["registered_at"]) <= now)
    activation, verification, bundle = (
        value["activation"],
        value["verification"],
        value["registry_bundle"],
    )
    registry.validate("ConfigurationActivation", activation)
    registry.validate("ConfigurationVerificationEvidence", verification)
    registry.validate("RegistryBundle", bundle)
    require(len(canonical_json(bundle)) <= 1024 * 1024)
    require(value["registry_sha256"] == sha(bundle))
    text(value["registry_artifact_id"])
    integer(activation["desired_revision"]["generation"])
    integer(verification["desired_generation"])
    require(verification["status"] == "succeeded" and verification["cleanup_status"] == "quiescent")
    require(instant(verification["completed_at"]) <= instant(value["registered_at"]))
    require(verification["deployment_id"] == registration.deployment_id)
    require(verification["environment_id"] == registration.environment_id)
    require(registration.tenant_id in verification["tenant_ids"])
    require(registration.application_project_id in verification["target_scope_ids"])
    for key in ("configuration_digest", "release_manifest_digest"):
        require(activation[key] == verification[key] == getattr(registration, key))
    for key in ("verification_id", "deployment_lock_id", "recovery_generation"):
        require(activation[key] == verification[key])
    desired = activation["desired_revision"]
    require(desired["environment_id"] == registration.environment_id)
    require(desired["configuration_digest"] == registration.configuration_digest)
    require(desired["generation"] == verification["desired_generation"])
    artifact(
        registry,
        value["verification_artifact"],
        registration.tenant_id,
        registration.application_project_id,
    )
    require(
        value["verification_artifact"]["artifact_id"]
        == verification["independent_evidence_artifact_id"]
    )
    for collection, key in (("policies", "policy_id"), ("sources", "source_profile_id")):
        ids = [row[key] for row in bundle[collection]]
        require(len(ids) == len(set(ids)))
    policies = [row for row in bundle["policies"] if row["policy_id"] == registration.policy_id]
    require(len(policies) == 1 and policies[0]["digest"] == registration.policy_digest)
    return registration, policies[0]


@dataclass(frozen=True, slots=True)
class CurrentRegistration:
    registration: CaseWorkflowRegistration
    observation_bytes: bytes
    head_bytes: bytes

    @property
    def observation(self):
        return strict_json(self.observation_bytes, max_bytes=LIMIT)


@dataclass(frozen=True, slots=True)
class TicketSourceContext:
    record_bytes: bytes
    expires_at: datetime | None

    @property
    def record(self):
        return strict_json(self.record_bytes, max_bytes=LIMIT)


class _RevokedCaseAuthority(ValueError):
    """Affirmative stored revocation; ordinary HTTP keeps its ValueError adapter."""

    def __init__(self, expires_at: datetime | None = None):
        super().__init__("Case authority rejected")
        self.expires_at = expires_at


def _unrevoked(value, now, expires_at=None):
    if value is not None:
        require(instant(value) <= now)
        raise _RevokedCaseAuthority(expires_at)


def _narrow_binding(current, original):
    if original is None:
        require(current is None)
        return
    require(
        all(
            current[key] == original[key]
            for key in (
                "source_binding_id",
                "tenant_id",
                "application_project_id",
                "source_profile_id",
                "source_profile_digest",
                "source_reference",
                "output_audience_id",
            )
        )
    )


def _narrow_source(context, original):
    current = context.record
    require(current["audience"]["output_audience_id"] == original["audience"]["output_audience_id"])
    # Old epochs are historical evidence. Refresh may renew, never retarget.
    _narrow_binding(current["source_binding"], original["source_binding"])


@dataclass(frozen=True, slots=True, repr=False)
class PendingCaseAuthority:
    """Internal observations, not worker authentication or a reusable capability."""

    current_project_authority: CurrentProjectAuthority
    current_registration: CurrentRegistration
    source_context: TicketSourceContext


def _pending_time(db, deadlines):
    try:
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        require(type(now) is datetime and now.utcoffset() == timedelta(0))
        if any(now >= deadline for deadline in deadlines):
            raise CurrentAuthorityError("expired")
        return now
    except (DatabaseError, ValueError, KeyError, TypeError, OverflowError, IndexError):
        raise CurrentAuthorityError("unavailable") from None


def resolve_pending_case_authority(db, domain, settings, command, payload) -> PendingCaseAuthority:
    """Read current original-human and registration/source authority without effects.

    The caller independently authenticates its worker and exact stored command,
    binding and build, owns the tenant/Case/binding transaction and rechecks the
    start/generation deadlines and these observations immediately before commit.
    This reader creates no receipt, workflow transition or replacement authority.
    """
    deadlines = None
    try:
        # Establish identity and canonical input binding before trusting times.
        current_authority = resolve_initiating_authority(db, domain, command, payload)
        require_uncanceled_case(db, command)
        reference = InitiatingAuthority.from_mapping(payload["initiating_authority"])
        require(command["deadline"] == payload["expires_at"])
        deadlines = (
            reference.original_session_expires_at,
            current_authority.current_session.expires_at,
            instant(command["deadline"]),
        )
        _pending_time(db, deadlines)
        domain.registry.validate("CaseCreate", payload["request"])
        authority = CaseAuthority(db, domain, current_authority, settings)
        current = authority.current()
        require(
            current.registration == CaseWorkflowRegistration.from_mapping(payload["registration"])
        )
        require(sha(current.observation) == payload["registration_observation_digest"])
        original = payload["source_context"]
        scope(original, authority.tenant, authority.project)
        require(original["principal_id"] == authority.principal)
        require(original["audience"]["output_audience_id"] == command["audience_id"])
        source_id = payload["request"].get("source_binding_id")
        # Narrow the exact source before a revocation can become terminal. The
        # tenant shared guard fences the same row throughout the following reads.
        binding = (
            None
            if source_id is None
            else authority.read("case_source_bindings", "source_binding_id", source_id)
        )
        _narrow_binding(binding, original["source_binding"])
        observed = current.observation
        _, policy = observation(domain.registry, observed, authority.now())
        require(policy == payload["policy"])
        if binding is None:
            require(original["source_profile"] is None)
        else:
            require(
                [
                    source
                    for source in observed["registry_bundle"]["sources"]
                    if source["source_profile_id"] == binding["source_profile_id"]
                ]
                == [original["source_profile"]]
            )
        _, context = authority.current_source(current, source_id)
        _narrow_source(context, original)
        now = _pending_time(db, deadlines)
        if context.expires_at is not None and now >= context.expires_at:
            raise CurrentAuthorityError("unavailable")
        return PendingCaseAuthority(current_authority, current, context)
    except _RevokedCaseAuthority as error:
        now = _pending_time(db, deadlines)
        if error.expires_at is not None and now >= error.expires_at:
            raise CurrentAuthorityError("unavailable") from None
        raise CurrentAuthorityError("denied") from None
    except (
        DatabaseError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        IndexError,
    ):
        if deadlines is not None:
            _pending_time(db, deadlines)
        raise CurrentAuthorityError("unavailable") from None


def require_uncanceled_case(db, command):
    """Observe cancellation under the caller's existing Case lock, without effects."""
    row = db.execute(
        "SELECT record FROM aep.case_fences WHERE tenant_id=%s AND application_project_id=%s AND case_id=%s",
        (command["tenant_id"], command["application_project_id"], command["case_id"]),
    ).fetchone()
    require(row is not None)
    fence = row[0]
    require(fence["case_id"] == command["case_id"] and fence["generation"] == command["generation"])
    if fence.get("cancel_requested") is True:
        require(
            fence.get("cancellation_generation") == 1
            and fence.get("effect_admission_generation") == 1
        )
        raise CurrentAuthorityError("denied")
    require(
        fence.get("cancel_requested") is False
        and fence.get("cancellation_generation") == 0
        and fence.get("effect_admission_generation") == 0
    )


def resolve_initiating_authority(db, domain, command, payload) -> CurrentProjectAuthority:
    """Rebind a trusted command to its original human session, never a later login.

    This is not worker authentication or an application grant. The future caller
    must independently authenticate command/binding/build context, own the tenant
    transaction and Case-before-binding locks, narrow current registration and
    original source/audience rights, and recheck every deadline before commit.
    A missing reference grants no authority, including for historical inputs.
    """
    try:
        domain.registry.validate("Command", command)
        require(command["kind"] == "create" and command["run_id"] is None)
        require(command["payload_digest"] == sha(payload))
        require(command["payload_ref"] == command["command_id"])
        require(command["case_id"] == payload["case_id"])
        require(command["principal_id"] == payload["actor_principal_id"])
        require(payload["source_operation"] == "create_case")
        require(payload["request"]["application_project_id"] == command["application_project_id"])
        reference = InitiatingAuthority.from_mapping(payload["initiating_authority"])
        require(reference.principal_id == command["principal_id"])
        return _resolve_original_project_authority(db, domain, command, reference, {"chat.use"})
    except (DatabaseError, ValueError, KeyError, TypeError, OverflowError):
        raise CurrentAuthorityError("unavailable") from None


def _resolve_original_project_authority(db, domain, command, reference, permissions):
    """Shared original-session lookup; callers validate their own command kind."""
    if (
        reference.original_session_expires_at
        <= db.execute("SELECT clock_timestamp()").fetchone()[0]
    ):
        raise CurrentAuthorityError("expired")
    authority = domain.current_project_authority(
        db,
        command["tenant_id"],
        reference.session_hash,
        command["application_project_id"],
        content=True,
    )
    current = authority.current_session
    if (
        (
            current.tenant_id,
            authority.application_project_id,
            current.session_id,
            current.principal_id,
            current.provider_id,
            current.provider_revision,
            current.recovery_generation,
        )
        != (
            command["tenant_id"],
            command["application_project_id"],
            reference.session_hash,
            reference.principal_id,
            reference.identity_provider_id,
            reference.provider_revision,
            reference.recovery_generation,
        )
        or authority.access_state != "active"
        or not permissions <= authority.project_permissions
    ):
        raise CurrentAuthorityError("denied")
    # An extension of stored expiry can never extend the admitted ceiling.
    if (
        reference.original_session_expires_at
        <= db.execute("SELECT clock_timestamp()").fetchone()[0]
    ):
        raise CurrentAuthorityError("expired")
    return authority


class CaseAuthority:
    def __init__(self, db, domain, session, settings):
        self.db, self.domain, self.settings = db, domain, settings
        # Historical HTTP readers supply their current public session. New
        # production and internal application use the private resolver directly.
        if isinstance(session, CurrentProjectAuthority):
            self.tenant = session.current_session.tenant_id
            self.project = session.application_project_id
            self.principal = session.current_session.principal_id
            self.tenant_authorization_revision = session.tenant_authorization_revision
            self.expires_at = session.current_session.expires_at
        else:
            self.tenant = session["tenant_id"]
            self.project = session["project_permissions"]["application_project_id"]
            self.principal = session["principal_id"]
            self.tenant_authorization_revision = session["authorization_revision"]
            self.expires_at = instant(session["expires_at"])
        self.recovery = domain.recovery.recovery_generation

    def now(self):
        return self.db.execute("SELECT clock_timestamp()").fetchone()[0]

    def read(self, table, key, identity, *, unavailable=False):
        row = self.db.execute(
            sql.SQL(
                "SELECT record,canonical_bytes,record_digest FROM aep.{} "
                "WHERE tenant_id=%s AND application_project_id=%s AND {}=%s"
            ).format(sql.Identifier(table), sql.Identifier(key)),
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(503 if unavailable else 404)
        raw = bytes(row[1])
        require(0 < len(raw) <= LIMIT and canonical_json(row[0]) == raw)
        require(hashlib.sha256(raw).hexdigest() == row[2])
        return row[0]

    def current(self):
        if self.settings is None:
            fail(503)
        selected = [
            r
            for r in self.settings.registrations
            if (r.tenant_id, r.application_project_id) == (self.tenant, self.project)
        ]
        if len(selected) != 1:
            fail(503)
        declaration = selected[0]
        # The shared Domain resolver holds the tenant guard; every authority writer
        # takes the conflicting tenant UPDATE guard in case_authority_guard.
        # That fence protects this head without giving the reader UPDATE rights.
        row = self.db.execute(
            "SELECT record,canonical_bytes,record_digest FROM aep.case_registration_heads "
            "WHERE tenant_id=%s AND application_project_id=%s AND deployment_id=%s "
            "AND environment_id=%s",
            (self.tenant, self.project, declaration.deployment_id, declaration.environment_id),
        ).fetchone()
        if row is None:
            fail(503)
        head = row[0]
        require(canonical_json(head) == bytes(row[1]) and sha(head) == row[2])
        closed(head, HEAD_KEYS)
        scope(head, self.tenant, self.project)
        integer(head["revision"])
        require(head["deployment_id"] == declaration.deployment_id)
        require(head["environment_id"] == declaration.environment_id)
        require(head["recovery_generation"] == self.recovery)
        require(instant(head["updated_at"]) <= self.now())
        if head["observation_id"] is None:
            require(head["observation_digest"] is None)
            fail(503)
        value = self.read(
            "case_registration_observations",
            "observation_id",
            head["observation_id"],
            unavailable=True,
        )
        require(sha(value) == head["observation_digest"])
        registration, _ = observation(self.domain.registry, value, self.now())
        require(registration == declaration)
        require(value["activation"]["recovery_generation"] == self.recovery)
        return CurrentRegistration(registration, canonical_json(value), canonical_json(head))

    def principal_revision(self):
        row = self.db.execute(
            "SELECT authorization_revision FROM aep.principals WHERE tenant_id=%s "
            "AND principal_id=%s AND access_state='active'",
            (self.tenant, self.principal),
        ).fetchone()
        require(row is not None)
        return row[0]

    def audience(self, identity, now):
        value = self.read("case_audience_projections", "output_audience_id", identity)
        closed(value, AUDIENCE_KEYS)
        scope(value, self.tenant, self.project)
        require(value["output_audience_id"] == identity)
        for key in ("revision", "group_revision"):
            integer(value[key])
        integer(value["tenant_authorization_revision"], 0)
        require(value["tenant_authorization_revision"] == self.tenant_authorization_revision)
        require(value["recovery_generation"] == self.recovery)
        require(instant(value["observed_at"]) <= now)
        group = self.db.execute(
            "SELECT revision FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s AND group_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        require(group is not None and group[0] == value["group_revision"])
        members = value["members"]
        require(type(members) is list and 1 <= len(members) <= 100)
        for member in members:
            closed(
                member, {"principal_id", "membership_revision", "principal_authorization_revision"}
            )
            text(member["principal_id"])
            integer(member["membership_revision"])
            integer(member["principal_authorization_revision"], 0)
        ids = [row["principal_id"] for row in members]
        require(ids == sorted(set(ids)))
        # The privileged projection publisher checked complete membership and
        # case.read. Current tenant epoch equality fences every subsequent change.
        return value

    def grant(self, binding_record, binding, source, policy, subject, audience, now):
        kind = "audience" if audience is not None else "principal"
        row = self.db.execute(
            "SELECT record,canonical_bytes,record_digest FROM aep.case_source_grants "
            "WHERE tenant_id=%s AND application_project_id=%s AND source_binding_id=%s "
            "AND subject_kind=%s AND subject_id=%s",
            (self.tenant, self.project, binding.source_binding_id, kind, subject),
        ).fetchone()
        require(row is not None)
        value = row[0]
        require(canonical_json(value) == bytes(row[1]) and sha(value) == row[2])
        closed(value, GRANT_KEYS)
        scope(value, self.tenant, self.project)
        for key in (
            "revision",
            "source_binding_revision",
            "connection_generation",
            "connection_authorization_generation",
        ):
            integer(value[key])
        integer(value["tenant_authorization_revision"], 0)
        require(value["tenant_authorization_revision"] == self.tenant_authorization_revision)
        require(value["recovery_generation"] == self.recovery)
        require(value["source_binding_id"] == binding.source_binding_id)
        require(value["source_binding_revision"] == binding.revision)
        require(value["source_binding_digest"] == sha(binding_record))
        require(value["source_profile_digest"] == sha(source))
        require(value["source_reference_digest"] == sha(binding.source_reference))
        for key in ("connection_id", "entitlement_resolver_id", "capability_manifest_digest"):
            require(value[key] == source[key])
        require(value["corpus_id"] in source["allowed_corpora"])
        if audience is None:
            closed(value["subject"], {"kind", "principal_id", "principal_authorization_revision"})
            integer(value["subject"]["principal_authorization_revision"], 0)
            require(
                value["subject"]
                == {
                    "kind": "principal",
                    "principal_id": subject,
                    "principal_authorization_revision": self.principal_revision(),
                }
            )
            require(value["member_grants"] == [])
        else:
            require(
                value["subject"]
                == {
                    "kind": "audience",
                    "output_audience_id": subject,
                    "audience_projection_digest": sha(audience),
                }
            )
            members = value["member_grants"]
            require(type(members) is list and len(members) == len(audience["members"]))
            for member in members:
                closed(member, {"principal_id", "projection_revision", "projection_digest"})
                integer(member["projection_revision"])
                digest(member["projection_digest"])
            require(
                [m["principal_id"] for m in members]
                == [m["principal_id"] for m in audience["members"]]
            )
        artifact(self.domain.registry, value["evidence_artifact"], self.tenant, self.project)
        checked, expiry = instant(value["checked_at"]), instant(value["expires_at"])
        require(checked <= now < expiry)
        age = min(
            integer(source["max_acl_age_seconds"]), integer(policy["max_entitlement_age_seconds"])
        )
        deadline = min(expiry, checked + timedelta(seconds=age))
        require(now < deadline)
        _unrevoked(value["revoked_at"], now, deadline)
        return value, deadline

    def source(self, registration, policy, sources, source_binding_id):
        now = self.now()
        if now >= self.expires_at:
            fail(401)
        project = self.db.execute(
            "SELECT record->>'status' FROM aep.access_projects "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (self.tenant, self.project),
        ).fetchone()
        require(project is not None and project[0] != "suspended")
        require(
            policy["policy_id"] == registration.policy_id
            and policy["digest"] == registration.policy_digest
        )
        self.domain.registry.validate("PolicyProfile", policy)
        source = binding = binding_record = None
        audience_id = registration.intake_audience_id
        if source_binding_id is not None:
            binding_record = self.read(
                "case_source_bindings", "source_binding_id", source_binding_id
            )
            selected = [
                s for s in sources if s["source_profile_id"] == binding_record["source_profile_id"]
            ]
            require(len(selected) == 1)
            source = selected[0]
            binding = load_case_source_binding(binding_record, registration, source, policy)
            require(binding is not None)
            require(binding.source_binding_id == source_binding_id)
            require(binding.authorization_epoch == self.tenant_authorization_revision)
            require(binding.recovery_generation == self.recovery)
            require(source["classification"] in policy["allowed_classifications"])
            _unrevoked(binding.revoked_at, now)
            audience_id = binding.output_audience_id
        audience = self.audience(audience_id, now)
        record = {
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "principal_id": self.principal,
            "principal_authorization_revision": self.principal_revision(),
            "tenant_authorization_revision": self.tenant_authorization_revision,
            "recovery_generation": self.recovery,
            "audience": audience,
            "audience_digest": sha(audience),
            "source_binding": binding_record,
            "source_profile": source,
            "principal_grant": None,
            "audience_grant": None,
            "effective_source_expires_at": None,
        }
        deadline = None
        if binding is not None:
            sender, sender_deadline = self.grant(
                binding_record, binding, source, policy, self.principal, None, now
            )
            recipients, audience_deadline = self.grant(
                binding_record, binding, source, policy, audience_id, audience, now
            )
            deadline = min(sender_deadline, audience_deadline)
            record.update(
                principal_grant=sender,
                audience_grant=recipients,
                effective_source_expires_at=deadline.isoformat(),
            )
        return TicketSourceContext(canonical_json(record), deadline)

    def current_source(self, current, source_binding_id):
        value = current.observation
        _, policy = observation(self.domain.registry, value, self.now())
        return policy, self.source(
            current.registration, policy, value["registry_bundle"]["sources"], source_binding_id
        )

    def historical_source(self, payload):
        registration = CaseWorkflowRegistration.from_mapping(payload["registration"])
        require(
            (registration.tenant_id, registration.application_project_id)
            == (self.tenant, self.project)
        )
        original = payload["source_context"]
        binding = original["source_binding"]
        context = self.source(
            registration,
            payload["policy"],
            [] if original["source_profile"] is None else [original["source_profile"]],
            None if binding is None else binding["source_binding_id"],
        )
        _narrow_source(context, original)
        return context
