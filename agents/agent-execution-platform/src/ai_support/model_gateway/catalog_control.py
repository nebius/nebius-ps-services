"""C10 catalog claim journal. Only C20 accesses custody and provider material.

Dispatch permission is a one-time response, never an idempotent send receipt.
An ambiguous dispatch response authorizes no send. Unknown completion retains
the unfinished slot; neither elapsed time nor another boot releases its owner.
"""

from __future__ import annotations

import time

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ai_support.deployment_control.registry import _bounds, _clock, _guard, _owner
from ai_support.deployment_control.transport import peer_from_scope
from ai_support.domain import CurrentAuthorityError, identifier
from ai_support.model_connections.catalog_commands import staged_pins
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credentials import COLUMNS, NAMES, ModelCredentialCommands

from .catalog_contracts import MAX_CATALOG_DISCOVERY_ITEMS, catalog_command
from .contracts import GatewayError, require
from .publication import lock_gateway
from .registry import _GatewayObservation

_COLUMNS = (
    "connection_id,credential_operation_id,generation,revision,principal_id,context,"
    "expires_at,state,finished,record"
)
_NAMES = _COLUMNS.split(",")


def _scope(db, value):
    for name, item in (
        ("aep.tenant_id", value["tenant_id"]),
        ("aep.project_id", value["application_project_id"]),
        ("aep.principal_id", "catalog-control"),
    ):
        db.execute("SELECT set_config(%s,%s,true)", (name, item))


def _key(value):
    return tuple(
        value[name] for name in ("tenant_id", "application_project_id", "catalog_operation_id")
    )


def _operation(db, value, *, lock=False):
    row = db.execute(
        f"SELECT {_COLUMNS} FROM aep.model_catalog_checks "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s"
        + (" FOR UPDATE" if lock else ""),
        _key(value),
    ).fetchone()
    require(row is not None)
    return dict(zip(_NAMES, row, strict=True))


def _authority(control, db, value, pins):
    current = control._domain.current_project_authority(
        db,
        value["tenant_id"],
        pins["session_hash"],
        value["application_project_id"],
        content=True,
    )
    session = current.current_session
    require({"project.models.manage", "project.credentials.manage"} <= current.project_permissions)
    observed = {
        "session_hash": pins["session_hash"],
        "principal_id": session.principal_id,
        "principal_revision": session.authorization_revision,
        "tenant_revision": current.tenant_authorization_revision,
        "project_revision": current.project_authorization_revision,
        "authentication_provider_id": session.provider_id,
        "authentication_provider_revision": session.provider_revision,
        "recovery_generation": session.recovery_generation,
    }
    require(all(pins[name] == item for name, item in observed.items()))


def _current(control, db, value, operation):
    """Lock original actors, current candidate and actual staged predecessor."""
    _authority(control, db, value, operation["context"])
    head = ModelCredentialCommands.head(
        db,
        value["tenant_id"],
        value["application_project_id"],
        operation["connection_id"],
        lock=True,
    )
    row = db.execute(
        f"SELECT {COLUMNS} FROM aep.model_credentials WHERE tenant_id=%s "
        "AND owner_key=%s AND operation_id=%s FOR UPDATE",
        (*_key(value)[:2], operation["credential_operation_id"]),
    ).fetchone()
    require(row is not None)
    staged = dict(zip(NAMES, row, strict=True))
    original = staged["context"]
    _authority(control, db, value, original)
    require(
        operation["principal_id"] == staged["principal_id"] == original["principal_id"]
        and staged["connection_id"] == operation["connection_id"]
        and staged["candidate_revision"] == head["revision"] == operation["revision"]
        and staged["generation"] == head["latest"] == operation["generation"]
        and head["state"] not in {"disabled", "revoked"}
        and head["candidate_digest"] == operation["context"]["candidate_digest"]
        and head["candidate_digest"] == original["candidate_digest"]
        and head["promoted_generation"] == original["promoted_generation"]
        and head["runtime"] == original["runtime"]
        and head["settings"]["environment_id"] == control.environment
        and staged["status"] == "staged"
        and staged["custody_held"]
        and staged["secret_location"] is not None
        and staged_pins(staged) == operation["context"]["staged_source_sha256"]
        and _clock(db) < min(operation["expires_at"], staged["eligible_until"])
    )
    approval = control._catalog_approvals.resolve(
        value["tenant_id"], value["application_project_id"], head["settings"]
    )
    require(
        approval.digest == operation["context"]["policy_sha256"]
        and approval.record["staging_approval"] == original["approval"]
    )
    return staged, approval


def _transition(control, db, value, operation, state, *, observation=None):
    record = dict(operation["record"])
    record["state"] = {
        "held": "running",
        "dispatched": "running",
        "succeeded": "succeeded",
        "failed": "failed",
        "uncertain": "reconciliation_required",
    }[state]
    record["catalog_observation"] = observation
    control._domain.registry.validate("ModelConnectionOperation", record)
    changed = db.execute(
        "UPDATE aep.model_catalog_checks SET state=%s,finished=%s,record=%s "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s AND state=%s",
        (state, state in {"succeeded", "failed"}, Jsonb(record), *_key(value), operation["state"]),
    )
    require(changed.rowcount == 1)
    event = {
        "event_id": identifier(),
        "tenant_id": value["tenant_id"],
        "actor_id": operation["principal_id"],
        "operation": "model_catalog_" + state,
        "outcome": "succeeded",
        "resource_id": operation["connection_id"],
        "revision": operation["revision"],
        "occurred_at": _clock(db).isoformat(),
        "changed_permissions": [],
    }
    control._domain.registry.validate("AccessAuditEvent", event)
    for table in ("model_credential_audit", "model_credential_outbox"):
        db.execute(
            f"INSERT INTO aep.{table} VALUES (%s,%s,%s,%s,%s)",
            (*_key(value)[:2], event["event_id"], value["catalog_operation_id"], Jsonb(event)),
        )
    return record


def _claim(control, db, value, operation, gateway, staged, approval, row):
    if row is not None:
        require(operation["state"] == "held" and row[0]["gateway"] == gateway)
        return row[0]
    require(operation["state"] == "accepted" and not operation["finished"])
    claim = {
        "claim_id": identifier(),
        "tenant_id": value["tenant_id"],
        "application_project_id": value["application_project_id"],
        "catalog_operation_id": value["catalog_operation_id"],
        "deployment_id": control.deployment,
        "environment_id": control.environment,
        "gateway": gateway,
        "policy": approval.record,
        "policy_sha256": approval.digest,
        "expires_at": operation["expires_at"].isoformat(),
        "credential": {
            "operation_id": staged["operation_id"],
            "generation": staged["generation"],
            "secret_location": staged["secret_location"],
            "context": {name: staged["context"][name] for name in ("nonce", "custody")},
        },
    }
    db.execute(
        "INSERT INTO aep.model_catalog_claims "
        "(tenant_id,application_project_id,operation_id,claim_id,gateway_registration_id,"
        "designation_revision,boot_epoch,boot_id,record,claimed_at) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp())",
        (
            *_key(value),
            claim["claim_id"],
            gateway["registration_id"],
            gateway["designation_revision"],
            gateway["boot_epoch"],
            gateway["boot_id"],
            Jsonb(claim),
        ),
    )
    _transition(control, db, value, operation, "held")
    return claim


def _finish(control, db, value, operation, claim):
    observation = value["observation"]
    require(len(observation["model_ids"]) <= claim["record"]["policy"]["max_models"])
    if claim["completion"] is not None:
        require(claim["completion"] == observation)
        return operation["record"]
    require(operation["state"] in {"held", "dispatched"})
    require(claim["dispatched_at"] is not None or observation["attempted_sends"] == 0)
    state = {
        "observed": "succeeded",
        "http_rejected": "failed",
        "not_sent": "failed",
        "unknown": "uncertain",
    }[observation["outcome"]]
    db.execute(
        "UPDATE aep.model_catalog_claims SET finished_at=clock_timestamp(),completion=%s "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (Jsonb(observation), *_key(value)),
    )
    return _transition(control, db, value, operation, state, observation=observation)


def _discover(control, db, value):
    """Read-only selectors; original/current authority remains a claim prerequisite."""
    digests = control._catalog_approvals.scope_digests(
        value["tenant_id"], value["application_project_id"], control.environment
    )
    require(bool(digests))
    after = value["after_operation_id"]
    rows = db.execute(
        "SELECT operation_id FROM aep.model_catalog_checks "
        "WHERE tenant_id=%s AND application_project_id=%s "
        "AND state='accepted' AND NOT finished AND expires_at>clock_timestamp() "
        "AND context->>'policy_sha256'=ANY(%s) "
        'AND (%s::text IS NULL OR operation_id COLLATE "C">%s COLLATE "C") '
        'ORDER BY operation_id COLLATE "C" LIMIT %s',
        (
            value["tenant_id"],
            value["application_project_id"],
            list(digests),
            after,
            after,
            MAX_CATALOG_DISCOVERY_ITEMS,
        ),
    ).fetchall()
    return {
        "tenant_id": value["tenant_id"],
        "application_project_id": value["application_project_id"],
        "after_operation_id": after,
        "operation_ids": [row[0] for row in rows],
    }


def handle_catalog(control, action, scope, raw):
    """Only a current designated mTLS boot can consume its original claim."""
    peer = peer_from_scope(scope)
    value = catalog_command(action, raw, control._domain.registry)
    require(type(control._catalog_approvals) is CatalogApprovals)
    try:
        with psycopg.connect(control._url, autocommit=True, connect_timeout=5) as db:
            # Authenticate before any tenant lookup, then release the deployment
            # locks to acquire tenant -> deployment -> candidate in owner order.
            with db.transaction():
                started = time.monotonic()
                _bounds(db)
                _owner(db, control.binding)
                _guard(db, control.deployment, control.environment)
                observation = _GatewayObservation.capture(db, control, peer)
                gateway = lock_gateway(
                    db, deployment_id=observation.deployment, environment_id=observation.environment
                )
                require(
                    value["expected_designation_revision"] == gateway["designation_revision"]
                    and value["boot_epoch"] == gateway["boot_epoch"]
                    and value["boot_id"] == gateway["boot_id"]
                )
                observation.check(db, started)
            with db.transaction():
                started = time.monotonic()
                _bounds(db)
                _owner(db, control.binding)
                _scope(db, value)
                require(
                    db.execute(
                        "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
                        (value["tenant_id"],),
                    ).fetchone()
                    is not None
                )
                _guard(db, observation.deployment, observation.environment)
                observation.check(db, started)
                require(
                    lock_gateway(
                        db,
                        deployment_id=observation.deployment,
                        environment_id=observation.environment,
                    )
                    == gateway
                )
                if action == "discover":
                    result = _discover(control, db, value)
                    observation.check(db, started)
                    return result
                captured = _operation(db, value)
                # Only acquiring or using send authority depends on these
                # deadlines. Retain late outcomes from the original gateway.
                expiry = None
                if action in {"claim", "dispatch"}:
                    staged, approval = _current(control, db, value, captured)
                    expiry = min(captured["expires_at"], staged["eligible_until"])
                operation = _operation(db, value, lock=True)
                require(operation == captured)
                row = db.execute(
                    "SELECT record,dispatched_at,completion FROM aep.model_catalog_claims "
                    "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s "
                    "FOR UPDATE",
                    _key(value),
                ).fetchone()
                observation.check(db, started, operation_expiry=expiry)
                if action == "claim":
                    result = _claim(control, db, value, operation, gateway, staged, approval, row)
                else:
                    require(
                        row is not None
                        and row[0]["claim_id"] == value["claim_id"]
                        and row[0]["gateway"] == gateway
                    )
                    claim = {"record": row[0], "dispatched_at": row[1], "completion": row[2]}
                    if action == "dispatch":
                        permitted = operation["state"] == "held" and row[1] is None
                        if permitted:
                            db.execute(
                                "UPDATE aep.model_catalog_claims SET dispatched_at=clock_timestamp() "
                                "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
                                _key(value),
                            )
                            _transition(control, db, value, operation, "dispatched")
                        result = {"claim_id": value["claim_id"], "send_permitted": permitted}
                    elif action == "complete":
                        result = _finish(control, db, value, operation, claim)
                    else:
                        result = operation["record"]
                if action in {"claim", "dispatch"}:
                    _current(control, db, value, captured)
                observation.check(db, started, operation_expiry=expiry)
            return result
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        psycopg.Error,
        HTTPException,
        CurrentAuthorityError,
    ):
        raise GatewayError("Model catalog command refused") from None
