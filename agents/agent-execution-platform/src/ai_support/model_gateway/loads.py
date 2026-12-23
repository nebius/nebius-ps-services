"""Protected whole-P load issuance and authenticated historical acknowledgement."""

from __future__ import annotations

import time

import psycopg
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.deployment_control.inputs import MAX_REVISION
from ai_support.deployment_control.registry import _bounds, _clock, _guard, _owner
from ai_support.deployment_control.transport import peer_from_scope

from .contracts import GatewayError, command, require, sha
from .publication import (
    _model_head,
    _stored,
    _time,
    lock_gateway,
    mapping_digest,
    publication_record,
)
from .registry import _GatewayObservation, _prior, _receipt


def _matching_boot(request, gateway):
    row = request.record
    require(
        row["expected_designation_revision"] == gateway["designation_revision"]
        and row["boot_epoch"] == gateway["boot_epoch"]
        and row["boot_id"] == gateway["boot_id"]
    )


def _lookup(connection, control, request):
    from ai_support.deployment_control.configuration_publication import _read_pending_publication

    value = request.record
    if request.action == "prepare":
        publication_id = value["pending_publication_id"]
    else:
        row = connection.execute(
            "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_loads "
            "WHERE load_id=%s AND deployment_id=%s AND environment_id=%s",
            (value["load_id"], control.deployment, control.environment),
        ).fetchone()
        publication_id = _stored(row)["publication"]["publication_id"]
    return _read_pending_publication(
        connection,
        deployment_id=control.deployment,
        environment_id=control.environment,
        publication_id=publication_id,
    )


def _prepare(connection, pending, request, gateway, observation, started):
    value = request.record
    require(pending["publication_id"] == value["pending_publication_id"])
    require(_clock(connection) < _time(pending["expires_at"]))
    require(all(pending[key] == item for key, item in gateway.items()))
    previous = connection.execute(
        "SELECT load_generation FROM aep.model_gateway_generations "
        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
        (pending["deployment_id"], pending["environment_id"]),
    ).fetchone()
    generation = 1 if previous is None else previous[0] + 1
    require(generation <= MAX_REVISION)
    identity = {
        "publication_sha256": sha(canonical_json(pending)),
        "operation_id": value["operation_id"],
        "load_generation": generation,
        "registration_id": gateway["registration_id"],
        "boot_id": gateway["boot_id"],
    }
    load_id = "mgl:" + sha(canonical_json(identity))
    now = observation.check(connection, started, operation_expiry=_time(pending["expires_at"]))
    issued = {
        "load_id": load_id,
        "load_generation": generation,
        "issued_at": now.isoformat(),
        "publication": pending,
    }
    raw = canonical_json(issued)
    connection.execute(
        "INSERT INTO aep.model_gateway_generations VALUES(%s,%s,%s) "
        "ON CONFLICT(deployment_id,environment_id) DO UPDATE SET load_generation=excluded.load_generation",
        (pending["deployment_id"], pending["environment_id"], generation),
    )
    connection.execute(
        "INSERT INTO aep.model_gateway_loads "
        "(deployment_id,environment_id,load_id,pending_publication_id,registration_id,"
        "designation_revision,boot_epoch,boot_id,load_generation,record,canonical_bytes,record_sha256,issued_at,expires_at) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            pending["deployment_id"],
            pending["environment_id"],
            load_id,
            pending["publication_id"],
            gateway["registration_id"],
            gateway["designation_revision"],
            gateway["boot_epoch"],
            gateway["boot_id"],
            generation,
            Jsonb(issued),
            raw,
            sha(raw),
            now,
            _time(pending["expires_at"]),
        ),
    )
    for item in pending["mappings"]:
        mapping = item["declaration"]
        scope = tuple(
            mapping[name] for name in ("tenant_id", "application_project_id", "configuration_id")
        )
        # C10 has already locked and authenticated the actual model/connection heads.
        head = connection.execute(
            "SELECT pending_load_id,active_load_id FROM aep.model_gateway_load_heads "
            "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
            "AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
            (pending["deployment_id"], pending["environment_id"], *scope),
        ).fetchone()
        if head is None:
            require(item["expected_active_revision"] is None)
            connection.execute(
                "INSERT INTO aep.model_gateway_load_heads "
                "(deployment_id,environment_id,tenant_id,application_project_id,configuration_id,"
                "load_generation,pending_load_id) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (pending["deployment_id"], pending["environment_id"], *scope, generation, load_id),
            )
        else:
            # Replacing only PENDING never changes active A or its eligible generation.
            connection.execute(
                "UPDATE aep.model_gateway_load_heads SET load_generation=%s,pending_load_id=%s "
                "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
                "AND application_project_id=%s AND configuration_id=%s",
                (generation, load_id, pending["deployment_id"], pending["environment_id"], *scope),
            )
    return issued


def _load(connection, control, request, pending, gateway):
    load_id = request.record["load_id"]
    row = connection.execute(
        "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_loads "
        "WHERE load_id=%s AND deployment_id=%s AND environment_id=%s",
        (load_id, control.deployment, control.environment),
    ).fetchone()
    issued = _stored(row)
    require(issued["load_id"] == load_id and issued["publication"] == pending)
    require(all(pending[name] == value for name, value in gateway.items()))
    return issued


def _acknowledge(connection, control, request, pending, gateway, observation, started):
    issued = _load(connection, control, request, pending, gateway)
    value = request.record
    require(_clock(connection) < _time(pending["expires_at"]))
    require(
        value["load_generation"] == issued["load_generation"]
        and value["loaded_configuration_digest"] == pending["configuration_digest"]
        and value["loaded_release_manifest_digest"] == pending["release_manifest_digest"]
        and value["loaded_mapping_digest"] == mapping_digest(pending)
        and value["loaded_runtime_digest"] == pending["runtime_digest"]
    )
    for item in pending["mappings"]:
        scope = tuple(
            item["declaration"][name]
            for name in ("tenant_id", "application_project_id", "configuration_id")
        )
        head = connection.execute(
            "SELECT pending_load_id,load_generation FROM aep.model_gateway_load_heads "
            "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
            "AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
            (control.deployment, control.environment, *scope),
        ).fetchone()
        require(head == (value["load_id"], issued["load_generation"]))
    prior = connection.execute(
        "SELECT record,canonical_bytes,record_sha256 FROM aep.model_gateway_acknowledgements WHERE load_id=%s",
        (value["load_id"],),
    ).fetchone()
    recorded_at = observation.check(
        connection, started, operation_expiry=_time(pending["expires_at"])
    )
    if prior is not None:
        recorded = _stored(prior)
        require(
            {k: v for k, v in recorded.items() if k != "operation_id"}
            == {k: v for k, v in value.items() if k != "operation_id"}
        )
    else:
        raw = canonical_json(value)
        connection.execute(
            "INSERT INTO aep.model_gateway_acknowledgements VALUES(%s,%s,%s,%s,%s)",
            (value["load_id"], Jsonb(value), raw, sha(raw), recorded_at),
        )
    # This immutable authenticated assertion is NOT complete runtime/P verification.
    # The independent C10 verifier must observe the actual load/runtime before activation.
    return {"load_id": value["load_id"], "state": "acknowledged", "activation": "not_requested"}


def _active_model_matches(model, *, configuration_revision, environment_id):
    # state describes the latest candidate; drafting/validating B leaves the
    # independently retained active_revision A usable. Explicit disable/revoke
    # still denies use, even before a subsequent publication removes its head.
    return (
        model is not None
        and model[0] == configuration_revision
        and model[1] in {"draft", "validated", "review_pending", "reviewed", "active", "failed"}
        and model[2] == environment_id
    )


def _status(connection, control, request, pending, gateway):
    from ai_support.deployment_control.configuration_publication import _active_configuration_digest

    issued = _load(connection, control, request, pending, gateway)
    load_id = issued["load_id"]
    active = _active_configuration_digest(
        connection, deployment_id=control.deployment, environment_id=control.environment
    )
    current = active == pending["configuration_digest"]
    pending_here = True
    for item in pending["mappings"]:
        mapping = item["declaration"]
        scope = tuple(
            mapping[k] for k in ("tenant_id", "application_project_id", "configuration_id")
        )
        head = connection.execute(
            "SELECT pending_load_id,active_load_id FROM aep.model_gateway_load_heads "
            "WHERE deployment_id=%s AND environment_id=%s AND tenant_id=%s "
            "AND application_project_id=%s AND configuration_id=%s",
            (control.deployment, control.environment, *scope),
        ).fetchone()
        model = _model_head(connection, scope)
        current = (
            current
            and head is not None
            and head[1] == load_id
            and _active_model_matches(
                model,
                configuration_revision=mapping["configuration_revision"],
                environment_id=control.environment,
            )
        )
        pending_here = pending_here and head is not None and head[0] == load_id
    return {
        "load_id": load_id,
        "configuration_digest": pending["configuration_digest"],
        "state": "active" if current else ("pending" if pending_here else "superseded"),
        "designation_revision": gateway["designation_revision"],
        "boot_epoch": gateway["boot_epoch"],
        "boot_id": gateway["boot_id"],
    }


def handle_load(control, action, scope, raw_command):
    """Fixed operations, with immutable scope prelookup and ordered authority locks."""
    from ai_support.deployment_control import configuration_publication as owner

    require(action in {"prepare", "acknowledge", "status", "inputs"})
    peer = peer_from_scope(scope)
    request = command(action, raw_command)
    try:
        with psycopg.connect(control._url, autocommit=True, connect_timeout=5) as connection:
            # Authenticate before the immutable lookup; release these locks before
            # acquiring project authority in the main transaction's required order.
            with connection.transaction():
                started = time.monotonic()
                _bounds(connection)
                _owner(connection, control.binding)
                _guard(connection, control.deployment, control.environment)
                observation = _GatewayObservation.capture(connection, control, peer)
                registration = observation.registration
                if action in {"prepare", "acknowledge"}:
                    prior = _prior(
                        connection,
                        control.deployment,
                        control.environment,
                        registration[0],
                        request,
                    )
                    if prior is not None:
                        observation.check(connection, started)
                        return prior
                captured = _lookup(connection, control, request)
                observation.check(connection, started)
            with connection.transaction():
                started = time.monotonic()
                _bounds(connection)
                _owner(connection, control.binding)
                if action == "status":
                    # A fixed metadata-only owner derives genuine signed scopes.
                    # Historical publisher-session expiry does not revoke A.
                    owner.lock_pending_publication_status_scopes(connection, captured)
                else:
                    owner.lock_pending_publication_authority(
                        connection, captured, domain=control._domain
                    )
                _guard(connection, control.deployment, control.environment)
                # The immutable prelookup released its locks. Never switch actors
                # before reading a concurrent receipt or acting on that lookup.
                observation.check(connection, started)
                if action in {"prepare", "acknowledge"}:
                    prior = _prior(
                        connection,
                        control.deployment,
                        control.environment,
                        registration[0],
                        request,
                    )
                    if prior is not None:
                        observation.check(connection, started)
                        return prior
                gateway = lock_gateway(
                    connection, deployment_id=control.deployment, environment_id=control.environment
                )
                _matching_boot(request, gateway)
                current = _lookup(connection, control, request)
                require(
                    current.canonical_bytes == captured.canonical_bytes
                    and current.digest == sha(current.canonical_bytes)
                )
                pending = publication_record(current.canonical_bytes)
                owner.lock_pending_publication_models(connection, current)
                if action in {"prepare", "acknowledge", "inputs"}:
                    owner.assert_pending_publication_current(connection, current)
                if action == "prepare":
                    result = _prepare(connection, pending, request, gateway, observation, started)
                elif action == "acknowledge":
                    result = _acknowledge(
                        connection, control, request, pending, gateway, observation, started
                    )
                elif action == "inputs":
                    _load(connection, control, request, pending, gateway)
                    inputs = owner._read_publication_loader_inputs(
                        connection,
                        deployment_id=control.deployment,
                        environment_id=control.environment,
                        publication_id=pending["publication_id"],
                    )
                    result = inputs.transport_bytes
                else:
                    result = _status(connection, control, request, pending, gateway)
                if action in {"prepare", "acknowledge"}:
                    _receipt(
                        connection,
                        control.deployment,
                        control.environment,
                        registration[0],
                        request,
                        result,
                    )
                if action != "status":
                    owner.assert_pending_publication_current(connection, current)
                observation.check(
                    connection,
                    started,
                    operation_expiry=_time(pending["expires_at"])
                    if action in {"prepare", "acknowledge"}
                    else None,
                )
            return result
    except (ValueError, TypeError, KeyError, OverflowError, psycopg.Error):
        raise GatewayError("Model gateway request refused") from None
