"""Protected registrar and gateway boot CAS; no gateway database credentials."""

from __future__ import annotations

import time
from dataclasses import dataclass

import psycopg
from psycopg.types.json import Jsonb

from ai_support.db.binding import validate_connection
from ai_support.deployment_control.inputs import MAX_REVISION, MODEL_GATEWAY_ROLE, Leaf, identity
from ai_support.deployment_control.registry import (
    _binding,
    _bounds,
    _clock,
    _deadline,
    _guard,
    _owner,
)
from ai_support.deployment_control.transport import peer_from_scope

from .contracts import GatewayError, command, require


def _registration(connection, deployment, environment, registration_id, *, peer=None):
    row = connection.execute(
        "SELECT registration_id,instance_id,revision,certificate_sha256,certificate_not_before,"
        "certificate_not_after,expires_at FROM aep.lifecycle_registrations "
        "WHERE registration_id=%s AND deployment_id=%s AND environment_id=%s AND service_role=%s "
        "AND revoked_at IS NULL AND certificate_not_before<=clock_timestamp() "
        "AND clock_timestamp()<expires_at AND clock_timestamp()<certificate_not_after FOR UPDATE",
        (registration_id, deployment, environment, MODEL_GATEWAY_ROLE),
    ).fetchone()
    require(row is not None)
    if peer is not None:
        require((row[3], row[4], row[5]) == (peer.fingerprint, peer.not_before, peer.not_after))
    return row


def _designated(connection, deployment, environment, peer=None):
    designation = connection.execute(
        "SELECT revision,registration_id FROM aep.model_gateway_designations "
        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
        (deployment, environment),
    ).fetchone()
    require(designation is not None)
    registration = _registration(connection, deployment, environment, designation[1], peer=peer)
    return designation, registration


@dataclass(frozen=True, slots=True, repr=False)
class _GatewayObservation:
    """Compare against the first locked rows. Each check requires current SQL evidence."""

    deployment: str
    environment: str
    peer: Leaf
    designation: tuple
    registration: tuple

    @classmethod
    def capture(cls, connection, control, peer):
        deployment, environment = control.deployment, control.environment
        designation, registration = _designated(connection, deployment, environment, peer)
        return cls(deployment, environment, peer, designation, registration)

    def check(self, connection, started, *, operation_expiry=None):
        current = _designated(connection, self.deployment, self.environment, self.peer)
        require(current == (self.designation, self.registration))
        # A lock wait can outlast the time sampled by the registration query.
        # Check the actor even on boot, read-only calls and receipt replay.
        valid_from, valid_until, registration_expiry = self.registration[4:7]
        now = _clock(connection)
        require(valid_from <= now < min(valid_until, registration_expiry))
        if operation_expiry is not None:
            require(now < operation_expiry)
        _deadline(started)
        return now


def _prior(connection, deployment, environment, actor, request):
    prior = connection.execute(
        "SELECT request_sha256,receipt FROM aep.model_gateway_command_receipts "
        "WHERE deployment_id=%s AND environment_id=%s AND registration_id=%s AND operation_id=%s",
        (deployment, environment, actor, request.record["operation_id"]),
    ).fetchone()
    if prior is not None:
        require(prior[0] == request.request_digest)
        return prior[1]
    return None


def _receipt(connection, deployment, environment, actor, request, value):
    connection.execute(
        "INSERT INTO aep.model_gateway_command_receipts "
        "(deployment_id,environment_id,registration_id,operation_id,request_sha256,receipt) "
        "VALUES(%s,%s,%s,%s,%s,%s)",
        (
            deployment,
            environment,
            actor,
            request.record["operation_id"],
            request.request_digest,
            Jsonb(value),
        ),
    )
    return value


def designate_gateway(binding, url, raw_command):
    """Existing protected operator selects a registered gateway through exact CAS.

    This is an internal registrar operation, not a public route or new CLI flag.
    Registration revocation remains owned by the original registrar. Replaying a
    receipt neither restores an old designation nor revalidates an expired leaf.
    """
    try:
        binding = _binding(binding)
        validate_connection(binding, url, "migration")
        request = command("designate", raw_command)
        value = request.record
        deployment, environment = value["deployment_id"], value["environment_id"]
        actor = "registrar:" + binding["migration_role"]
        with psycopg.connect(url, autocommit=True, connect_timeout=5) as connection:
            with connection.transaction():
                started = time.monotonic()
                _bounds(connection)
                _owner(connection, binding)
                _guard(connection, deployment, environment)
                prior = _prior(connection, deployment, environment, actor, request)
                if prior is not None:
                    _deadline(started)
                    return prior
                current = connection.execute(
                    "SELECT revision,registration_id FROM aep.model_gateway_designations "
                    "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
                    (deployment, environment),
                ).fetchone()
                expected = value["expected_designation_revision"]
                require((0 if current is None else current[0]) == expected < MAX_REVISION)
                registration = _registration(
                    connection, deployment, environment, value["registration_id"]
                )
                require(registration[2] == value["expected_registration_revision"])
                if current is None:
                    connection.execute(
                        "INSERT INTO aep.model_gateway_designations VALUES(%s,%s,1,%s)",
                        (deployment, environment, registration[0]),
                    )
                else:
                    changed = connection.execute(
                        "UPDATE aep.model_gateway_designations SET revision=%s,registration_id=%s "
                        "WHERE deployment_id=%s AND environment_id=%s AND revision=%s",
                        (expected + 1, registration[0], deployment, environment, expected),
                    )
                    require(changed.rowcount == 1)
                result = _receipt(
                    connection,
                    deployment,
                    environment,
                    actor,
                    request,
                    {
                        "operation_id": value["operation_id"],
                        "deployment_id": deployment,
                        "environment_id": environment,
                        "registration_id": registration[0],
                        "registration_revision": registration[2],
                        "designation_revision": expected + 1,
                        "recorded_at": _clock(connection).isoformat(),
                    },
                )
                _registration(connection, deployment, environment, registration[0])
                _deadline(started)
            return result
    except (ValueError, TypeError, KeyError, OverflowError, psycopg.Error):
        raise GatewayError("Model gateway request refused") from None


def _boot(connection, observation, request, started):
    deployment, environment = observation.deployment, observation.environment
    designation, registration = observation.designation, observation.registration
    value = request.record
    require(value["expected_designation_revision"] == designation[0])
    current = connection.execute(
        "SELECT boot_epoch,boot_id FROM aep.model_gateway_boots "
        "WHERE deployment_id=%s AND environment_id=%s FOR UPDATE",
        (deployment, environment),
    ).fetchone()
    expected = value["expected_boot_epoch"]
    require((0 if current is None else current[0]) == expected < MAX_REVISION)
    epoch = expected + 1
    observation.check(connection, started)
    # A previously used boot ID never starts a new process epoch, even after replacement.
    connection.execute(
        "INSERT INTO aep.model_gateway_boot_history VALUES(%s,%s,%s,%s,%s,%s)",
        (deployment, environment, epoch, value["boot_id"], registration[0], designation[0]),
    )
    connection.execute(
        "INSERT INTO aep.model_gateway_boots VALUES(%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT(deployment_id,environment_id) DO UPDATE SET "
        "registration_id=excluded.registration_id,designation_revision=excluded.designation_revision,"
        "boot_epoch=excluded.boot_epoch,boot_id=excluded.boot_id",
        (deployment, environment, registration[0], designation[0], epoch, value["boot_id"]),
    )
    return {
        "operation_id": value["operation_id"],
        "deployment_id": deployment,
        "environment_id": environment,
        "registration_id": registration[0],
        "registration_revision": registration[2],
        "designation_revision": designation[0],
        "boot_epoch": epoch,
        "boot_id": value["boot_id"],
        "recorded_at": _clock(connection).isoformat(),
    }


class GatewayControl:
    """Private protected-owner boundary; never mount with ordinary API credentials.

    The remote gateway supplies only verified mTLS and closed commands. The
    deployment/environment are independent server configuration. This object owns
    the existing protected migration credential, which never enters a response.
    """

    def __init__(
        self, binding, url, deployment_id, environment_id, *, domain, catalog_approvals=None
    ):
        from ai_support.domain import Domain
        from ai_support.model_connections.catalog_policy import CatalogApprovals

        require(type(domain) is Domain)
        self.binding = _binding(binding)
        validate_connection(self.binding, url, "migration")
        self._url = url
        self.deployment = identity(deployment_id)
        self.environment = identity(environment_id)
        # Constructed by the protected application owner, never from a command.
        self._domain = domain
        require(catalog_approvals is None or type(catalog_approvals) is CatalogApprovals)
        self._catalog_approvals = catalog_approvals

    def boot(self, scope, raw_command):
        peer = peer_from_scope(scope)
        request = command("boot", raw_command)
        try:
            with psycopg.connect(self._url, autocommit=True, connect_timeout=5) as connection:
                with connection.transaction():
                    started = time.monotonic()
                    _bounds(connection)
                    _owner(connection, self.binding)
                    _guard(connection, self.deployment, self.environment)
                    observation = _GatewayObservation.capture(connection, self, peer)
                    registration = observation.registration
                    prior = _prior(
                        connection, self.deployment, self.environment, registration[0], request
                    )
                    if prior is not None:
                        observation.check(connection, started)
                        return prior
                    result = _boot(connection, observation, request, started)
                    _receipt(
                        connection,
                        self.deployment,
                        self.environment,
                        registration[0],
                        request,
                        result,
                    )
                    observation.check(connection, started)
                return result
        except (ValueError, TypeError, KeyError, OverflowError, psycopg.Error):
            raise GatewayError("Model gateway request refused") from None
