"""Current publisher authority and connection-before-model cutover primitives.

These helpers never open/commit a transaction or authenticate a migration login.
The protected C10 caller owns that boundary and the global deployment guard.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from psycopg.types.json import Jsonb
from starlette.requests import Request

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import COOKIE, Domain, fail
from ai_support.model_configurations.qualification import _integer, _object, _sha, _text
from ai_support.security import digest


@dataclass(frozen=True, repr=False)
class PublisherAdmission:
    _domain: Domain = field(repr=False)
    _tenant: str = field(repr=False)
    _session_hash: str = field(repr=False)

    def __reduce__(self):
        raise TypeError("Publisher authority is not serializable")

    @classmethod
    def capture(
        cls, domain: Domain, request: Request, *, tenant_id: str, application_project_id: str
    ):
        if type(domain) is not Domain or not isinstance(request, Request):
            raise ValueError("Publisher authority unavailable")
        with domain.session_context(
            request, application_project_id, tenant_id, content=True
        ) as context:
            if "project.models.manage" not in context.authority.project_permissions:
                fail(403)
            return cls(domain, tenant_id, digest(request.cookies.get(COOKIE, "")))

    def reference_bytes(self) -> bytes:
        """Protected owner storage only; this reference alone grants nothing."""
        _text(self._tenant)
        _sha(self._session_hash)
        return canonical_json(
            {"schema_version": 1, "tenant_id": self._tenant, "session_hash": self._session_hash}
        )

    @classmethod
    def restore(cls, domain: Domain, raw_reference: bytes):
        if type(domain) is not Domain or type(raw_reference) is not bytes:
            raise ValueError("Publisher authority unavailable")
        record = _object(
            strict_json(raw_reference, max_bytes=2048), "schema_version tenant_id session_hash"
        )
        if (
            type(record["schema_version"]) is not int
            or record["schema_version"] != 1
            or canonical_json(record) != raw_reference
        ):
            raise ValueError("Publisher reference rejected")
        return cls(domain, _text(record["tenant_id"]), _sha(record["session_hash"]))


def _scope(connection, tenant, project):
    for key, value in (("aep.tenant_id", tenant), ("aep.project_id", project)):
        connection.execute("SELECT set_config(%s,%s,true)", (key, value))


def _model_key(entry):
    return tuple(
        entry[name] for name in ("tenant_id", "application_project_id", "configuration_id")
    )


def lock_project_authorities(connection, admission: PublisherAdmission, scopes):
    """Authenticate every affected scope, including unchanged active carryover."""
    if type(admission) is not PublisherAdmission or type(admission._domain) is not Domain:
        raise ValueError("Publisher authority unavailable")
    if type(scopes) not in (tuple, list) or not 1 <= len(scopes) <= 256:
        raise ValueError("Publisher scope rejected")
    pairs = sorted(set((_text(tenant), _text(project)) for tenant, project in scopes))
    if any(tenant != admission._tenant for tenant, _ in pairs):
        # One genuine tenant session cannot manufacture another tenant's authority.
        fail(403)
    for tenant in sorted({tenant for tenant, _ in pairs}):
        _scope(connection, tenant, "")
        if (
            connection.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
            ).fetchone()
            is None
        ):
            fail(404)
    result = {}
    for tenant, project in pairs:
        _scope(connection, tenant, project)
        authority = admission._domain.current_project_authority(
            connection, tenant, admission._session_hash, project, content=True
        )
        if "project.models.manage" not in authority.project_permissions:
            fail(403)
        result[(tenant, project)] = authority
    return result


def lock_model_heads(connection, mappings):
    """Lock all connections before any model; return actual immutable snapshots."""
    if type(mappings) not in (tuple, list) or not 1 <= len(mappings) <= 256:
        raise ValueError("Model publication set rejected")
    keyed = {}
    for entry in mappings:
        key = tuple(
            _text(entry[field])
            for field in ("tenant_id", "application_project_id", "configuration_id")
        )
        if key in keyed:
            raise ValueError("Duplicate model publication")
        _integer(entry["configuration_revision"])
        _integer(entry["source_pins"]["connection_revision"])
        keyed[key] = entry
    connections = sorted(
        {
            (key[0], key[1], _text(entry["settings"]["connection_id"]))
            for key, entry in keyed.items()
        }
    )
    actual_connections = {}
    for tenant, project, identity in connections:
        _scope(connection, tenant, project)
        row = connection.execute(
            "SELECT revision,credential_generation,state FROM aep.model_connections WHERE tenant_id=%s AND owner_key=%s "
            "AND connection_id=%s FOR SHARE",
            (tenant, project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        if row[1] is not None or row[2] in ("revoked", "disabled"):
            fail(409)
        actual_connections[(tenant, project, identity)] = row[0]
    result = {}
    for key, entry in sorted(keyed.items()):
        tenant, project, identity = key
        _scope(connection, tenant, project)
        row = connection.execute(
            "SELECT revision,active_revision,environment_id,credential_generation,state,blocking_codes FROM aep.project_model_configurations "
            "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
            key,
        ).fetchone()
        if row is None:
            fail(404)
        original = connection.execute(
            "SELECT settings,candidate_digest,source_pins,requires_credentials_manage FROM aep.project_model_revisions "
            "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=%s",
            (*key, entry["configuration_revision"]),
        ).fetchone()
        if (
            original is None
            or row[2] != entry["environment_id"]
            or row[3] is not None
            or row[4] in ("revoked", "disabled")
            or original[1] != entry["candidate_digest"]
            or canonical_json(original[0]) != canonical_json(entry["settings"])
            or canonical_json(original[2]) != canonical_json(entry["source_pins"])
            or actual_connections[(tenant, project, entry["settings"]["connection_id"])]
            != entry["source_pins"]["connection_revision"]
        ):
            fail(409)
        result[key] = {
            "revision": row[0],
            "active_revision": row[1],
            "state": row[4],
            "blocking_codes": strict_json(canonical_json(row[5])),
            "requires_credentials_manage": original[3],
        }
    return result


def publication_impact(connection, admission, imported):
    from ai_support.deployment_control.configuration_publication import _read_active_configuration
    from ai_support.model_gateway.publication import _active_model_scopes

    scope = {key: imported.record[key] for key in ("deployment_id", "environment_id")}
    current = _read_active_configuration(connection, **scope)
    old = current.project_model_publications if current is not None else ()
    key = _model_key
    expected_active = {key(entry) for entry in old}
    actual_active = set(_active_model_scopes(connection, **scope))
    if expected_active != actual_active:
        raise ValueError("Current active model associations differ")
    proposed = {key(entry) for entry in imported.project_model_publications}
    if not expected_active <= proposed:
        raise ValueError("Whole publication omits an active model")
    affected = tuple(sorted(expected_active | proposed))
    if affected:
        lock_project_authorities(
            connection, admission, [(tenant, project) for tenant, project, _ in affected]
        )
    return affected


def prepare_publication_mappings(connection, admission, imported, now):
    from ai_support.deployment_control.configuration_publication import _read_active_configuration
    from ai_support.model_configurations.qualification_reader import (
        _read_active_model_qualification,
        _read_model_qualification,
    )

    impact = publication_impact(connection, admission, imported)
    entries = imported.project_model_publications
    if not entries:
        return ()
    heads = lock_model_heads(connection, entries)
    scope = {key: imported.record[key] for key in ("deployment_id", "environment_id")}
    current = _read_active_configuration(connection, **scope)
    key = _model_key
    old = (
        {key(entry): entry for entry in current.project_model_publications}
        if current is not None
        else {}
    )
    rows = []
    for entry in sorted(entries, key=key):
        identity = key(entry)
        head = heads[identity]
        same = (
            identity in old
            and canonical_json(old[identity]) == canonical_json(entry)
            and head["active_revision"] == entry["configuration_revision"]
        )
        args = dict(
            admission=admission,
            **scope,
            qualification_id=entry["qualification_record_id"],
            tenant_id=identity[0],
            application_project_id=identity[1],
            configuration_id=identity[2],
            revision=entry["configuration_revision"],
            candidate_digest=entry["candidate_digest"],
        )
        q = (
            _read_active_model_qualification(connection, **args)
            if same
            else _read_model_qualification(connection, **args)
        )
        if q.digest != entry["qualification_digest"]:
            raise ValueError("Publication qualification differs")
        rows.append(
            {
                "declaration": entry,
                "expected_active_revision": head["active_revision"],
                "expected_active_publication_id": current.active_publication_id
                if current is not None
                else None,
                "qualification_valid_until": None if same else q.record["valid_until"],
                "mapping_kind": "active_carryover" if same else "new_or_changed",
            }
        )
    if publication_impact(connection, admission, imported) != impact:
        raise ValueError("Publication impact changed")
    return tuple(rows)


def validate_publication_models(connection, admission, publication, mappings, now):
    from ai_support.deployment_control.configuration_publication import _read_imported_configuration

    record = publication.record
    imported = _read_imported_configuration(
        connection,
        deployment_id=record["deployment_id"],
        environment_id=record["environment_id"],
        generation=record["desired_generation"],
    )
    if (
        imported.reference["desired_revision"]["configuration_digest"]
        != record["configuration_digest"]
        or imported.reference["release_manifest_digest"] != record["release_manifest_digest"]
    ):
        raise ValueError("Publication import differs")
    expected = prepare_publication_mappings(connection, admission, imported, now)
    if canonical_json(list(expected)) != canonical_json(list(mappings)):
        raise ValueError("Publication model admission changed")
    return expected


def promote_publication_models(connection, *, mappings, expected_heads):
    """Apply already-authorized exact head CAS inside C10's whole-publication transaction."""
    for entry in sorted(
        mappings,
        key=lambda item: (
            item["tenant_id"],
            item["application_project_id"],
            item["configuration_id"],
        ),
    ):
        key = tuple(
            entry[field] for field in ("tenant_id", "application_project_id", "configuration_id")
        )
        head = expected_heads[key]
        selected_is_head = head["revision"] == entry["configuration_revision"]
        if not selected_is_head and head["active_revision"] != entry["configuration_revision"]:
            fail(409)
        state = "active" if selected_is_head else head["state"]
        blockers = [] if selected_is_head else head["blocking_codes"]
        _scope(connection, key[0], key[1])
        updated = connection.execute(
            "UPDATE aep.project_model_configurations SET active_revision=%s,state=%s,blocking_codes=%s "
            "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=%s "
            "AND active_revision IS NOT DISTINCT FROM %s AND credential_generation IS NULL RETURNING configuration_id",
            (
                entry["configuration_revision"],
                state,
                Jsonb(blockers),
                *key,
                head["revision"],
                head["active_revision"],
            ),
        ).fetchone()
        if updated is None:
            fail(409)
