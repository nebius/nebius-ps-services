"""Protected Case-worker registrar; no public route or Case execution authority."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import validate_connection
from ai_support.login_credentials import KubernetesRuntime

from . import current_worker_registration_records as records
from . import registry
from . import worker_registration_io as custody
from .current_worker_inputs import parse_worker_inputs
from .inputs import protected_read
from .worker_registration_current import (
    SELECT_BINDING,
    CurrentWorker,
    binding_record,
    read_current_worker,
)

__all__ = ["CurrentWorker", "prepare", "read_current_worker", "register"]
prepare = custody.prepare


def _locks(connection, selected):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        ("aep.lifecycle.command:" + selected.command_id,),
    )
    registry._guard(connection, selected.deployment_id, selected.environment_id)


def _prior(connection, originals, binding):
    selected = parse_worker_inputs(originals.enrollment)
    prior = connection.execute(
        "SELECT request_sha256,registration_id,migration_role,receipt "
        "FROM aep.lifecycle_operator_receipts WHERE command_id=%s",
        (selected.command_id,),
    ).fetchone()
    if prior is None:
        return None
    if prior[:3] != (originals.intent, selected.registration_id, binding["migration_role"]):
        raise ValueError("Worker registration command identity conflict")
    row = connection.execute(
        SELECT_BINDING + "WHERE r.registration_id=%s", (selected.registration_id,)
    ).fetchone()
    if row is None:
        raise ValueError("Worker registration receipt unavailable")
    enrollment, evidence = binding_record(row)
    if enrollment.canonical_bytes != originals.enrollment:
        raise ValueError("Worker registration command identity conflict")
    receipt = records.parse_receipt(
        canonical_json(prior[3]),
        enrollment=enrollment.canonical_bytes,
        evidence=evidence.canonical_bytes,
    ).as_dict()
    if (
        receipt["request_sha256"] != originals.intent
        or receipt["migration_role"] != binding["migration_role"]
        or receipt["recorded_at"] != custody.utc(row[9])
    ):
        raise ValueError("Worker registration receipt unavailable")
    records.validate_original_installer_inputs(
        evidence.canonical_bytes,
        enrollment=originals.enrollment,
        installer_inputs=originals.installer_raw,
    )
    return receipt


def _check(connection, originals, observed, started):
    registry._deadline(started)
    originals.recheck()
    now = registry._clock(connection)
    selected = parse_worker_inputs(originals.enrollment)
    registry._register_valid(originals.certificate, selected.expires_at, now)
    observed.check(now)
    return now


async def register(
    *,
    binding,
    url,
    worker_runtime,
    installer_runtime,
    worker_inputs_file,
    installer_inputs_file,
    issuer_trust_file,
    certificate_chain_file,
    recovery_generation_file,
):
    """Two bounded SQL transactions separated by actual protected producer calls.

    Exceptions after attempted exec retain the ceremony's outcome_unknown marker.
    SQL failures never imply rollback to the caller: reconcile this exact intent.
    """
    checked = registry._binding(binding)
    originals = custody.Originals.read(
        worker_inputs_file,
        installer_inputs_file,
        issuer_trust_file,
        certificate_chain_file,
        recovery_generation_file,
    )
    selected = parse_worker_inputs(originals.enrollment)
    try:
        validate_connection(checked, url, "migration")
        with (
            psycopg.connect(url, autocommit=True, connect_timeout=5) as connection,
            connection.transaction(),
        ):
            started = time.monotonic()
            connection.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            registry._bounds(connection)
            registry._owner(connection, checked)
            _locks(connection, selected)
            prior = _prior(connection, originals, checked)
            registry._deadline(started)
            if prior is not None:
                return prior
            registry._register_valid(
                originals.certificate, selected.expires_at, registry._clock(connection)
            )
        # No SQL transaction/connection survives credential or Kubernetes I/O.
        observed = await custody.observe(originals, worker_runtime, installer_runtime)
        with psycopg.connect(url, autocommit=True, connect_timeout=5) as connection:
            with connection.transaction():
                started = time.monotonic()
                connection.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                registry._bounds(connection)
                registry._owner(connection, checked)
                _locks(connection, selected)
                prior = _prior(connection, originals, checked)
                registry._deadline(started)
                if prior is not None:
                    return prior
                now = _check(connection, originals, observed, started)
                certificate = originals.certificate
                proof = records.parse_evidence(observed.evidence, enrollment=originals.enrollment)
                enrolled = records.parse_enrollment(originals.enrollment)
                receipt = records.encode_receipt(
                    {
                        "command_id": selected.command_id,
                        "request_sha256": originals.intent,
                        "registration_id": selected.registration_id,
                        "action": "register-case-worker",
                        "deployment_id": selected.deployment_id,
                        "environment_id": selected.environment_id,
                        "expected_revision": 0,
                        "revision": 1,
                        "migration_role": checked["migration_role"],
                        "recorded_at": custody.utc(now),
                        "enrollment_sha256": enrolled.sha256,
                        "certificate_sha256": certificate.fingerprint,
                        "evidence_sha256": proof.sha256,
                    },
                    enrollment=originals.enrollment,
                    evidence=observed.evidence,
                )
                writes = (
                    (
                        "INSERT INTO aep.lifecycle_registrations "
                        "(registration_id,certificate_sha256,deployment_id,environment_id,"
                        "service_role,instance_id,revision,certificate_not_before,"
                        "certificate_not_after,registered_at,expires_at) "
                        "VALUES(%s,%s,%s,%s,'asa-case-worker',%s,1,%s,%s,%s,%s)",
                        (
                            selected.registration_id,
                            certificate.fingerprint,
                            selected.deployment_id,
                            selected.environment_id,
                            selected.pod.uid,
                            certificate.not_before,
                            certificate.not_after,
                            now,
                            selected.expires_at,
                        ),
                    ),
                    (
                        "INSERT INTO aep.case_worker_bindings VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (
                            selected.registration_id,
                            selected.tenant_id,
                            selected.application_project_id,
                            Jsonb(enrolled.as_dict()),
                            enrolled.canonical_bytes,
                            enrolled.sha256,
                            Jsonb(proof.as_dict()),
                            proof.canonical_bytes,
                            proof.sha256,
                        ),
                    ),
                    (
                        "INSERT INTO aep.lifecycle_operator_receipts VALUES(%s,%s,%s,%s,%s)",
                        (
                            selected.command_id,
                            originals.intent,
                            selected.registration_id,
                            checked["migration_role"],
                            Jsonb(json.loads(receipt)),
                        ),
                    ),
                )
                for query, parameters in writes:
                    if connection.execute(query, parameters).rowcount != 1:
                        raise ValueError("Worker registration write rejected")
                    _check(connection, originals, observed, started)
                # Force deferred checks (and their possible waits) before the
                # final independent freshness check. COMMIT is the only next step.
                connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
                _check(connection, originals, observed, started)
            return json.loads(receipt)
    except psycopg.Error:
        raise ValueError(
            "Worker registration transaction unresolved; reconcile exact intent"
        ) from None


def _runtime(path):
    value = strict_json(protected_read(Path(path), 8192), max_bytes=8192)
    if type(value) is not dict or set(value) != {
        "api_origin",
        "namespace",
        "ca_file",
        "token_file",
    }:
        raise ValueError("Worker registration runtime rejected")
    return KubernetesRuntime(**value)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Protected local Case-worker credential registrar")
    parser.add_argument(
        "action",
        choices=("prepare", "register"),
        help="prepare a public CSR or register an approved certificate",
    )
    for flag, help_text in (
        ("worker-inputs", "protected original WorkerInputs JSON file"),
        ("worker-runtime", "protected Kubernetes runtime JSON file for the worker"),
        ("issuer-trust", "protected approved issuer PEM bundle"),
    ):
        parser.add_argument("--" + flag, required=True, type=Path, help=help_text)
    for flag, help_text in (
        ("csr-output", "prepare only: exclusive public CSR output in a private directory"),
        ("binding", "register only: protected application database binding JSON file"),
        ("database", "register only: protected migration connection-string file"),
        ("installer-inputs", "register only: protected original installer expectations"),
        ("installer-runtime", "register only: protected installer Kubernetes runtime JSON file"),
        ("certificate-chain", "register only: protected approved public certificate chain"),
        ("recovery-generation", "register only: protected recovery-generation JSON file"),
    ):
        parser.add_argument("--" + flag, type=Path, help=help_text)
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            if args.csr_output is None or any(
                getattr(args, name) is not None
                for name in (
                    "binding",
                    "database",
                    "installer_inputs",
                    "installer_runtime",
                    "certificate_chain",
                    "recovery_generation",
                )
            ):
                raise ValueError
            result = asyncio.run(
                prepare(
                    _runtime(args.worker_runtime),
                    args.worker_inputs,
                    args.issuer_trust,
                    args.csr_output,
                )
            )
        else:
            if args.csr_output is not None or any(
                getattr(args, name) is None
                for name in (
                    "binding",
                    "database",
                    "installer_inputs",
                    "installer_runtime",
                    "certificate_chain",
                    "recovery_generation",
                )
            ):
                raise ValueError
            result = asyncio.run(
                register(
                    binding=strict_json(protected_read(args.binding, 8192), max_bytes=8192),
                    url=protected_read(args.database, 8192).decode("utf-8"),
                    worker_runtime=_runtime(args.worker_runtime),
                    installer_runtime=_runtime(args.installer_runtime),
                    worker_inputs_file=args.worker_inputs,
                    installer_inputs_file=args.installer_inputs,
                    issuer_trust_file=args.issuer_trust,
                    certificate_chain_file=args.certificate_chain,
                    recovery_generation_file=args.recovery_generation,
                )
            )
        print(canonical_json(result).decode("utf-8"))
        return 0
    except (ValueError, TypeError, KeyError, OSError):
        print(
            "Worker registration refused; reconcile original inputs after unknown delivery.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
