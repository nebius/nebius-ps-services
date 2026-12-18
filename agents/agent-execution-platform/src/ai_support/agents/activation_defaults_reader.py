"""Current M63 authored defaults under the producer's shared identity guard.

These are selection originals, not model qualifications. Immutable member pins
refer to their authored revision and never follow a newer desired model head.
"""

import json
from dataclasses import dataclass

from ai_support._protected_key import check_cancelled
from ai_support.agents.invocation_records import digest, identifier, integer, require, sha
from ai_support.agents.invocations import CurrentAgentInvocationAuthority
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail
from ai_support.model_connections.service import validate_text
from ai_support.model_defaults_records import BODY_LIMIT, PURPOSES

_ISSUER = object()


def _current(authority):
    require(type(authority) is CurrentAgentInvocationAuthority)
    now = authority.manage()
    if "project.models.read" not in authority._duty.context.authority.project_permissions:
        fail(403)
    check_cancelled(authority._duty.cancel_event)
    return now


def _selection(registry, value):
    """Validate complete intent, without resolving a configuration or capability."""
    registry.validate("ModelSelection", value)
    validate_text(value)
    tokens = value["settings"]["max_output_tokens"]
    require(tokens is None or type(tokens) is int)
    return canonical_json(value)


@dataclass(frozen=True, slots=True, repr=False)
class _DefaultsSnapshot:
    original_bytes: bytes | None
    members_bytes: bytes

    def __reduce__(self):
        raise TypeError("Current defaults snapshot is not serializable")

    def provenance(self, purpose):
        if self.original_bytes is None:
            return {
                "state": "absent",
                "purpose": purpose,
                "revision": None,
                "record_sha256": None,
                "member": None,
            }
        record = strict_json(self.original_bytes)
        return {
            "state": "present",
            "purpose": purpose,
            "revision": record["revision"],
            "record_sha256": sha(self.original_bytes),
            "member": strict_json(self.members_bytes)[purpose],
        }


@dataclass(frozen=True, slots=True, repr=False, init=False)
class _DefaultsGuard:
    _authority: CurrentAgentInvocationAuthority

    def __init__(self, issuer, authority):
        require(issuer is _ISSUER and type(authority) is CurrentAgentInvocationAuthority)
        object.__setattr__(self, "_authority", authority)

    def __reduce__(self):
        raise TypeError("Current defaults guard is not serializable")

    def check_held(self):
        """A savepoint rollback may release locks without closing the transaction."""
        authority = self._authority
        _current(authority)
        identity = json.dumps(
            ("aep.project-agent-defaults.v1", authority.tenant, authority.project)
        )
        held = authority.db.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_locks "
            "WHERE locktype='advisory' AND pid=pg_backend_pid() AND granted "
            "AND database=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()) "
            "AND mode='ShareLock' AND objsubid=1 "
            "AND classid::bigint=((hashtextextended(%s,0) >> 32) & 4294967295) "
            "AND objid::bigint=(hashtextextended(%s,0) & 4294967295))",
            (identity, identity),
        ).fetchone()
        require(held == (True,))
        check_cancelled(authority._duty.cancel_event)

    def read(self, purposes):
        """Read under the already-held guard; recheck never acquires a new lock."""
        require(type(purposes) is tuple and 1 <= len(purposes) <= 3)
        require(len(set(purposes)) == len(purposes) and set(purposes) <= set(PURPOSES))
        authority = self._authority
        self.check_held()
        row = authority.db.execute(
            "SELECT h.revision,r.record_bytes,r.record_sha256 "
            "FROM aep.project_agent_default_heads h JOIN aep.project_agent_default_revisions r "
            "USING(tenant_id,application_project_id,revision) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s",
            (authority.tenant, authority.project),
        ).fetchone()
        if row is None:
            result = _DefaultsSnapshot(None, canonical_json({}))
        else:
            revision, raw, recorded_digest = row[0], bytes(row[1]), row[2]
            # M63 reserves 4 KiB of record framing beyond its 64 KiB request.
            record = strict_json(raw, max_bytes=BODY_LIMIT + 4096)
            registry = authority._duty.domain.registry
            registry.validate("ProjectAgentDefaults", record)
            require(
                sha(raw) == recorded_digest
                and canonical_json(record) == raw
                and (record["tenant_id"], record["application_project_id"], record["revision"])
                == (authority.tenant, authority.project, integer(revision))
            )
            rows = authority.db.execute(
                "SELECT purpose,selection,configuration_id,configuration_revision,candidate_digest "
                "FROM aep.project_agent_default_members WHERE tenant_id=%s "
                "AND application_project_id=%s AND revision=%s AND purpose=ANY(%s) ORDER BY purpose",
                (authority.tenant, authority.project, revision, list(purposes)),
            ).fetchall()
            require(len(rows) == len(purposes) and {item[0] for item in rows} == set(purposes))
            members = {}
            for (
                purpose,
                selection,
                configuration_id,
                configuration_revision,
                candidate_digest,
            ) in rows:
                expected = record["purpose_defaults"][purpose]
                if expected is None:
                    require(
                        (selection, configuration_id, configuration_revision, candidate_digest)
                        == (None, None, None, None)
                    )
                else:
                    require(_selection(registry, selection) == _selection(registry, expected))
                    require(identifier(configuration_id) == selection["configuration_id"])
                    integer(configuration_revision)
                    digest(candidate_digest)
                    original = authority.db.execute(
                        "SELECT configuration_id,revision,candidate_digest,settings->>'purpose' "
                        "FROM aep.project_model_revisions WHERE tenant_id=%s AND application_project_id=%s "
                        "AND configuration_id=%s AND revision=%s",
                        (
                            authority.tenant,
                            authority.project,
                            configuration_id,
                            configuration_revision,
                        ),
                    ).fetchone()
                    require(
                        original
                        == (configuration_id, configuration_revision, candidate_digest, purpose)
                    )
                members[purpose] = {
                    "purpose": purpose,
                    "selection": selection,
                    "configuration_id": configuration_id,
                    "configuration_revision": configuration_revision,
                    "candidate_digest": candidate_digest,
                }
            result = _DefaultsSnapshot(raw, canonical_json(members))
        _current(authority)
        check_cancelled(authority._duty.cancel_event)
        return result


def _lock_defaults(authority):
    """Called after ordered agent/policy/assignment locks, before invocation head."""
    _current(authority)
    authority.db.execute(
        "SELECT pg_advisory_xact_lock_shared(hashtextextended(%s,0))",
        (json.dumps(("aep.project-agent-defaults.v1", authority.tenant, authority.project)),),
    )
    result = _DefaultsGuard(_ISSUER, authority)
    result.check_held()
    check_cancelled(authority._duty.cancel_event)
    return result
