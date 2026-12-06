"""SQL-only whole-publication load associations, composed by the C10 owner.

These helpers never commit and never update the global or project active heads.
The protected caller already owns sorted project authority, deployment, gateway,
connection and model locks in that order. Its final transaction promotes these
associations together with every model head and the global publication.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from ai_support.contracts import canonical_json, strict_json

from .contracts import MAX_MODELS, digest, require, revision, sha, text
from .registry import _designated

MAX_PUBLICATION_BYTES = 2 * 1024 * 1024
_PUBLICATION = {
    "schema_version",
    "operation_id",
    "publication_id",
    "deployment_id",
    "environment_id",
    "configuration_digest",
    "release_manifest_digest",
    "desired_generation",
    "verification_id",
    "deployment_lock_id",
    "recovery_generation",
    "review_evidence_id",
    "review_policy_digest",
    "expected_active_digest",
    "registration_id",
    "registration_revision",
    "designation_revision",
    "boot_id",
    "boot_epoch",
    "runtime_digest",
    "expires_at",
    "mappings",
}
_MAPPING = {
    "declaration",
    "expected_active_revision",
    "expected_active_publication_id",
    "qualification_valid_until",
    "mapping_kind",
}


def _time(value):
    text(value)
    require(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", value)
        is not None
    )
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid publication time") from None
    require(result.tzinfo is not None and result.utcoffset().total_seconds() == 0)
    return result.astimezone(UTC)


def publication_record(raw):
    """Bounded detached shape only; the actual C10 reader supplies provenance."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_PUBLICATION_BYTES)
    row = strict_json(raw, max_bytes=MAX_PUBLICATION_BYTES)
    require(type(row) is dict and set(row) == _PUBLICATION and canonical_json(row) == raw)
    require(type(row["schema_version"]) is int and row["schema_version"] == 1)
    for name in _PUBLICATION - {"schema_version", "mappings", "expected_active_digest"}:
        if name in {
            "configuration_digest",
            "release_manifest_digest",
            "review_policy_digest",
            "runtime_digest",
        }:
            digest(row[name])
        elif name in {
            "desired_generation",
            "registration_revision",
            "designation_revision",
            "boot_epoch",
        }:
            revision(row[name])
        elif name == "expires_at":
            _time(row[name])
        else:
            text(row[name])
    if row["expected_active_digest"] is not None:
        digest(row["expected_active_digest"])
    require(type(row["mappings"]) is list and 1 <= len(row["mappings"]) <= MAX_MODELS)
    keys = []
    for mapping in row["mappings"]:
        require(type(mapping) is dict and set(mapping) == _MAPPING)
        declaration = mapping["declaration"]
        require(type(declaration) is dict and len(canonical_json(declaration)) <= 65536)
        key = tuple(
            text(declaration[name])
            for name in (
                "tenant_id",
                "application_project_id",
                "environment_id",
                "configuration_id",
            )
        )
        require(key[2] == row["environment_id"])
        keys.append(key)
        revision(declaration["configuration_revision"])
        text(declaration["publication_id"])
        if mapping["expected_active_revision"] is None:
            require(mapping["expected_active_publication_id"] is None)
        else:
            revision(mapping["expected_active_revision"])
            text(mapping["expected_active_publication_id"])
        if mapping["mapping_kind"] == "new_or_changed":
            require(_time(row["expires_at"]) <= _time(mapping["qualification_valid_until"]))
        else:
            require(
                mapping["mapping_kind"] == "active_carryover"
                and mapping["qualification_valid_until"] is None
                and mapping["expected_active_revision"] is not None
            )
    require(keys == sorted(set(keys)))
    return row


def mapping_digest(publication):
    return sha(canonical_json([row["declaration"] for row in publication["mappings"]]))


def _active_model_scopes(connection, *, deployment_id, environment_id):
    """Protected scope discovery; mismatch is an error, never an omitted scope.

    This association index does not replace actual RLS-scoped model authority.
    The caller acquires all discovered tenant/project guards, then rederives this
    set and checks every actual model head before the whole-P final transaction.
    """
    from ai_support.deployment_control.configuration_publication import _active_configuration_digest

    active = _active_configuration_digest(
        connection, deployment_id=deployment_id, environment_id=environment_id
    )
    rows = connection.execute(
        "SELECT tenant_id,application_project_id,configuration_id,active_load_id,configuration_revision "
        "FROM aep.model_gateway_load_heads WHERE deployment_id=%s AND environment_id=%s "
        "AND active_load_id IS NOT NULL ORDER BY tenant_id,application_project_id,configuration_id",
        (deployment_id, environment_id),
    ).fetchall()
    require(len(rows) <= MAX_MODELS)
    result, loads = [], {}
    for tenant, project, configuration, load_id, active_revision in rows:
        scope = (text(tenant), text(project), text(configuration))
        if load_id not in loads:
            retained = _stored(
                connection.execute(
                    "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_loads "
                    "WHERE load_id=%s AND deployment_id=%s AND environment_id=%s",
                    (load_id, deployment_id, environment_id),
                ).fetchone()
            )
            pending = publication_record(canonical_json(retained["publication"]))
            require(
                retained["load_id"] == load_id
                and pending["configuration_digest"] == active
                and pending["deployment_id"] == deployment_id
                and pending["environment_id"] == environment_id
            )
            loads[load_id] = pending
        declarations = [
            row["declaration"]
            for row in loads[load_id]["mappings"]
            if tuple(
                row["declaration"][k]
                for k in ("tenant_id", "application_project_id", "configuration_id")
            )
            == scope
        ]
        require(
            len(declarations) == 1 and declarations[0]["configuration_revision"] == active_revision
        )
        result.append(scope)
    return tuple(result)


def lock_gateway(connection, *, deployment_id, environment_id):
    """Lock current designation/registration/boot after the deployment guard."""
    designation, registration = _designated(connection, deployment_id, environment_id)
    boot = connection.execute(
        "SELECT registration_id,designation_revision,boot_epoch,boot_id FROM aep.model_gateway_boots "
        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
        (deployment_id, environment_id),
    ).fetchone()
    require(boot is not None and boot[:2] == (registration[0], designation[0]))
    return {
        "registration_id": registration[0],
        "registration_revision": registration[2],
        "designation_revision": designation[0],
        "boot_epoch": boot[2],
        "boot_id": boot[3],
    }


def _current_publication(connection, publication, mappings):
    # Fixed genuine owner; a supplied dataclass or dictionary is never authority.
    from ai_support.deployment_control.configuration_publication import _read_pending_publication

    candidate = publication_record(publication.canonical_bytes)
    current = _read_pending_publication(
        connection,
        deployment_id=candidate["deployment_id"],
        environment_id=candidate["environment_id"],
        publication_id=candidate["publication_id"],
    )
    require(
        current.canonical_bytes == publication.canonical_bytes
        and current.digest == sha(current.canonical_bytes)
    )
    require(canonical_json(mappings) == canonical_json(candidate["mappings"]))
    return candidate


def _stored(row):
    require(row is not None)
    record, raw, expected = row[:3]
    require(type(raw) in (bytes, memoryview))
    raw = bytes(raw)
    require(
        len(raw) <= MAX_PUBLICATION_BYTES and canonical_json(record) == raw and sha(raw) == expected
    )
    return record


def _model_head(connection, scope):
    """Read one already-authorized/locked model under its exact FORCE RLS scope.

    Transaction-local RLS settings select a single project. Rebinding does not
    acquire authority or locks; the protected whole-P owner already supplied both.
    """
    require(type(scope) is tuple and len(scope) == 3)
    tenant, project, configuration = (text(value) for value in scope)
    connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
    connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
    return connection.execute(
        "SELECT active_revision,state,environment_id FROM aep.project_model_configurations "
        "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
        (tenant, project, configuration),
    ).fetchone()


def _load_matches(connection, pending, load_id, gateway, *, now):
    load = connection.execute(
        "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_loads "
        "WHERE load_id=%s AND deployment_id=%s AND environment_id=%s",
        (load_id, pending["deployment_id"], pending["environment_id"]),
    ).fetchone()
    loaded = _stored(load)
    require(set(loaded) == {"load_id", "load_generation", "issued_at", "publication"})
    require(loaded["load_id"] == load_id and loaded["publication"] == pending)
    revision(loaded["load_generation"])
    require(_time(loaded["issued_at"]) <= now < _time(pending["expires_at"]))
    require(all(pending[key] == value for key, value in gateway.items()))
    acknowledgement = connection.execute(
        "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_acknowledgements "
        "WHERE load_id=%s",
        (load_id,),
    ).fetchone()
    acknowledged = _stored(acknowledgement)
    # The fixed private command parser also rejects injected flags or coerced scalars.
    from .contracts import command

    ack = command("acknowledge", canonical_json(acknowledged)).record
    require(
        ack["load_id"] == load_id
        and ack["load_generation"] == loaded["load_generation"]
        and ack["expected_designation_revision"] == gateway["designation_revision"]
        and ack["boot_epoch"] == gateway["boot_epoch"]
        and ack["boot_id"] == gateway["boot_id"]
        and ack["loaded_configuration_digest"] == pending["configuration_digest"]
        and ack["loaded_release_manifest_digest"] == pending["release_manifest_digest"]
        and ack["loaded_mapping_digest"] == mapping_digest(pending)
        and ack["loaded_runtime_digest"] == pending["runtime_digest"]
    )
    return loaded


def validate_publication_loads(connection, *, publication, mappings):
    """Recheck all associations; an ack alone is not complete P/runtime verification."""
    pending = _current_publication(connection, publication, mappings)
    gateway = lock_gateway(
        connection, deployment_id=pending["deployment_id"], environment_id=pending["environment_id"]
    )
    # Caller has already locked every connection and model after gateway rows.
    now = connection.execute("SELECT clock_timestamp()").fetchone()[0]
    require(now < _time(pending["expires_at"]))
    associations = []
    for mapping in pending["mappings"]:
        declaration = mapping["declaration"]
        scope = tuple(
            declaration[k] for k in ("tenant_id", "application_project_id", "configuration_id")
        )
        model = _model_head(connection, scope)
        require(
            model is not None
            and (model[0], model[2])
            == (mapping["expected_active_revision"], pending["environment_id"])
        )
        if mapping["mapping_kind"] == "new_or_changed":
            require(now < _time(mapping["qualification_valid_until"]))
        head = connection.execute(
            "SELECT pending_load_id,active_load_id,load_generation FROM aep.model_gateway_load_heads "
            "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
            "AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
            (pending["deployment_id"], pending["environment_id"], *scope),
        ).fetchone()
        require(head is not None and head[0] is not None)
        if mapping["expected_active_revision"] is None:
            require(head[1] is None)
        else:
            previous = _stored(
                connection.execute(
                    "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_loads WHERE load_id=%s",
                    (head[1],),
                ).fetchone()
            )
            previous_mapping = [
                row["declaration"]
                for row in previous["publication"]["mappings"]
                if tuple(
                    row["declaration"][k]
                    for k in ("tenant_id", "application_project_id", "configuration_id")
                )
                == scope
            ]
            require(
                len(previous_mapping) == 1
                and previous_mapping[0]["publication_id"]
                == mapping["expected_active_publication_id"]
            )
            if mapping["mapping_kind"] == "active_carryover":
                require(previous_mapping[0] == declaration)
        loaded = _load_matches(connection, pending, head[0], gateway, now=now)
        require(loaded["load_generation"] == head[2])
        associations.append((scope, head[0], head[1], head[2]))
    require(len({row[1] for row in associations}) == 1)
    return tuple(associations)


def promote_publication_loads(connection, *, publication, mappings):
    """C10 calls before updating model heads, inside the same final transaction."""
    associations = validate_publication_loads(
        connection, publication=publication, mappings=mappings
    )
    pending = publication_record(publication.canonical_bytes)
    revisions = {
        tuple(
            row["declaration"][k]
            for k in ("tenant_id", "application_project_id", "configuration_id")
        ): row["declaration"]["configuration_revision"]
        for row in pending["mappings"]
    }
    for scope, load_id, previous, generation in associations:
        changed = connection.execute(
            "UPDATE aep.model_gateway_load_heads SET active_load_id=%s,pending_load_id=NULL,configuration_revision=%s "
            "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
            "AND application_project_id=%s AND configuration_id=%s AND pending_load_id=%s "
            "AND active_load_id IS NOT DISTINCT FROM %s AND load_generation=%s",
            (
                load_id,
                revisions[scope],
                pending["deployment_id"],
                pending["environment_id"],
                *scope,
                load_id,
                previous,
                generation,
            ),
        )
        require(changed.rowcount == 1)
    require(
        connection.execute("SELECT clock_timestamp()").fetchone()[0] < _time(pending["expires_at"])
    )
    return tuple(row[1] for row in associations)
