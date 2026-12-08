"""Actual originals, producer, protected CLI and SQL child; run --assert=plain.

Setup signs inputs and supplies custodian Secrets. Only the product creates
schema, anchor, pin, enrollments and factor Secrets. Declared faults are separate
trials, never fixture repairs of successful product evidence.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import json
import os
import secrets
import sys
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.twofactor.hotp import HOTP
from tests.fixtures.installation_database import (
    observed_database_children,
    original_database_fixture,
)
from tests.fixtures.installation_target import protected
from tests.integration.test_installation_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_database import objects as objects
from tests.integration.test_installation_database import package_resources as package_resources
from tests.integration.test_installation_database import run as initialize
from tests.integration.test_installation_database import verifier as verifier
from tests.integration.test_installation_database import verify_complete

from ai_support.contracts import canonical_json
from ai_support.deployment_control import installation_local_operators as operation
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError, protected_read

pytestmark = pytest.mark.local_network


@pytest.fixture
def trial(tmp_path, monkeypatch, record_property, request):
    wheel_path = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not wheel_path:
        pytest.skip("Explicit ordinary application wheel required")
    tools = request.getfixturevalue("verifier")
    request.getfixturevalue("package_resources")
    storage = request.getfixturevalue("objects")
    with (
        observed_database_children(monkeypatch),
        original_database_fixture(
            tmp_path,
            storage,
            monkeypatch,
            record_property,
            tools,
            application_wheel=Path(wheel_path).resolve(strict=True).read_bytes(),
            local_enrollment=True,
        ) as value,
    ):
        record_property(
            "original_operators_product_origin", str(Path(operation.__file__).resolve())
        )
        yield value


def provision(trial):
    root = trial.provision()
    journal = trial.journal
    ref = json.loads(journal.profile)["spec"]["human_access"]["local_binding_key_ref"]
    raw = secrets.token_bytes(32)
    uid = journal.target.store_secret(ref["secret_name"], ref["key"], raw)
    protected(
        root / "local-key-authority.json",
        canonical_json(
            {
                "format": "aep.original-local-key-authority.v1",
                "original_authority_sha256": hashlib.sha256(
                    (root / "original-authority.json").read_bytes()
                ).hexdigest(),
                "profile_sha256": hashlib.sha256(journal.profile).hexdigest(),
                "secret_ref": ref,
                "secret_uid": uid,
            }
        ),
    )
    result = initialize(trial, root)
    verify_complete(trial, root, result)
    # Custodian bootstrap setup; no row, attempt, account or factor seed setup.
    now = trial.database.observe("SELECT clock_timestamp()")[0][0]
    bootstrap = json.loads(journal.profile)["spec"]["human_access"]["bootstrap_secret_ref"]
    journal.target.store_secret(
        bootstrap["secret_name"],
        bootstrap["key"],
        canonical_json(
            {
                "format": "aep.local-bootstrap.v1",
                "bootstrap_id": uuid.uuid4().hex,
                **journal.identity,
                "expires_at": (now + timedelta(seconds=890)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "enrollment_grant": secrets.token_hex(32),
            }
        ),
    )
    return root


def arguments(trial, root):
    return {**trial.arguments(root), "expires_at": datetime.now(UTC) + timedelta(seconds=410)}


def invoke(trial, root, action, *args, _confirmation=None, **kwargs):
    values = arguments(trial, root)

    async def execute():
        owner = None
        try:
            try:
                async with operation.original_local_operators(**values) as service:
                    owner = service._owner
                    selected = args
                    if _confirmation is not None:
                        assert action == "confirm"
                        selected = (*args[:2], token(trial, _confirmation), args[3])
                    result = await getattr(service, action)(*selected, **kwargs)
            finally:
                # Nonmutating exit oracles apply to normal and exceptional actions,
                # before fixture recovery and before the runner shuts down.
                assert not values["witness"]._active
                if owner is not None:
                    assert not owner.active and owner.stop.is_set()
                    assert not owner.sql._pending and not owner.sql._lock.locked()
                    assert owner._sql_close.done() and owner._argon_close.done()
                    assert owner.http.resolver._client.is_closed
                    assert not values["witness"]._active
                    assert owner.key._owner.closed
            return result
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(execute())


def manifest(trial, root):
    values = arguments(trial, root)
    directory = values["private_directory"].parent / ("cli-inputs-" + uuid.uuid4().hex)
    directory.mkdir(mode=0o700)
    index = 0

    def encode(value):
        nonlocal index
        if isinstance(value, bytes):
            path = directory / str(index)
            index += 1
            protected(path, value)
            return str(path)
        if isinstance(value, Path):
            return str(value)
        if dataclasses.is_dataclass(value):
            return {
                field.name: encode(getattr(value, field.name))
                for field in dataclasses.fields(value)
            }
        if isinstance(value, tuple):
            return [encode(item) for item in value]
        return value

    witness = values.pop("witness")
    storage = witness._storage
    binding = dataclasses.asdict(storage.binding)
    binding["ca_bundle"] = None
    values.pop("cancel_event")
    values["expires_at"] = values["expires_at"].strftime("%Y-%m-%dT%H:%M:%SZ")
    document = {name: encode(value) for name, value in values.items()}
    document.update(
        format="aep.original-local-operators-inputs.v1",
        witness={
            "binding_file": encode(canonical_json(binding)),
            "ca_file": encode(storage._ca),
            "ca_sha256": storage._ca_sha256,
        },
    )
    assert witness.close()
    path = directory / "manifest.json"
    protected(path, canonical_json(document))
    return path, directory


def token(trial, output):
    now = trial.database.observe("SELECT clock_timestamp()")[0][0]
    return (
        HOTP(base64.b32decode(output["totp"]["secret_base32"]), 6, SHA256())
        .generate(int(now.timestamp()) // 30)
        .decode()
    )


def test_original_cli_prepares_confirms_and_preserves_original_provenance(
    trial, capsys, monkeypatch
):
    root = provision(trial)
    original = trial.rows()
    password = secrets.token_urlsafe(32)
    input_file, directory = manifest(trial, root)
    # This real manifest exceeds the former accidental factor-file size limit.
    from ai_support.local_operators.original_inputs import load_operator_inputs

    assert input_file.stat().st_size > 16_384
    parsed = load_operator_inputs(input_file)
    assert parsed["witness"].close()
    command, factors, output = directory / "command", directory / "factors", directory / "output"
    protected(
        command,
        canonical_json({"username": "operator", "operator_id": None, "expected_revision": None}),
    )
    protected(factors, canonical_json({"password": password}))
    assert (
        main(
            [
                "prepare",
                "--installation-inputs-file",
                str(input_file),
                "--command-file",
                str(command),
                "--factor-file",
                str(factors),
                "--output-file",
                str(output),
            ]
        )
        == 0
    )
    printed = capsys.readouterr()
    assert not printed.err
    receipt = json.loads(printed.out)
    enrollment = json.loads(protected_read(output))
    forbidden = (
        password,
        enrollment["confirmation_nonce"],
        enrollment["totp"]["secret_base32"],
        *enrollment["recovery_codes"],
    )
    assert not any(value in printed.out for value in forbidden)
    input_file, directory = manifest(trial, root)
    command, factors = directory / "command", directory / "factors"
    protected(
        command, canonical_json({"enrollment_id": receipt["enrollment_id"], "expected_revision": 1})
    )
    # External fixture actor supplies a current code only after actual CLI readiness.
    actual_stderr = sys.stderr
    supplied = []

    class ReadinessObserver:
        def write(self, text):
            result = actual_stderr.write(text)
            if text == "Ready for protected confirmation factors.":
                assert not supplied and not factors.exists()
                protected(
                    factors,
                    canonical_json(
                        {
                            "password": password,
                            "totp": token(trial, enrollment),
                            "confirmation_nonce": enrollment["confirmation_nonce"],
                        }
                    ),
                )
                supplied.append(True)
            return result

        def flush(self):
            actual_stderr.flush()

    monkeypatch.setattr(sys, "stderr", ReadinessObserver())
    assert (
        main(
            [
                "confirm",
                "--installation-inputs-file",
                str(input_file),
                "--command-file",
                str(command),
                "--factor-file",
                str(factors),
            ]
        )
        == 0
    )
    printed = capsys.readouterr()
    assert supplied == [True]
    assert printed.err == "Ready for protected confirmation factors.\n"
    assert not any(value in printed.out + printed.err for value in forbidden)
    assert json.loads(printed.out)["state"] == "confirmed"
    rows = trial.rows()
    assert rows["local_journal_pins"] == original["local_journal_pins"]
    anchor = json.loads(rows["local_platforms"][0][0])
    assert (
        anchor["original_installation"]
        == json.loads(original["local_platforms"][0][0])["original_installation"]
    )
    assert anchor["completed_enrollment"]
    account = json.loads(rows["local_operators"][0][0])
    assert account["enabled"] and account["revision"] == 2
    enrollment_row = json.loads(rows["local_enrollments"][0][0])
    assert enrollment_row["profile_sha256"] == hashlib.sha256(trial.journal.profile).hexdigest()
    assert enrollment_row["recovery_generation"] == trial.journal.scope.recovery_generation
    assert enrollment_row["last_counter"] >= 0 and enrollment_row["disclosure_claimed"]
    assert len(rows["local_audit"]) == len(rows["local_outbox"]) > 0
    posts = [
        event
        for event in trial.journal.target.secret_events
        if event[0] == "POST" and event[1] == "aep-local-" + receipt["enrollment_id"]
    ]
    assert len(posts) == 1 and posts[0][2] == 201
    publish_first(trial, root)


def publish_first(trial, root):
    from ai_support.deployment_control.runtime_journal import original_runtime_journal
    from ai_support.local_operators.journal import digest

    # Declared custodian handoff after genuine enrollment; no SQL setup here.
    protected(
        root / "runtime-database-custody.json",
        canonical_json(
            {
                "format": "aep.runtime-database-custody.v1",
                "database_authority_sha256": digest(
                    (root / "database-authority.json").read_bytes()
                ),
                "profile_sha256": trial.authority["profile_sha256"],
                "runtime_secret_ref": trial.binding["runtime_secret_ref"],
            }
        ),
    )
    protected(
        root / "runtime-database-password",
        trial.database.credential_files[trial.binding["runtime_secret_ref"]].read_bytes(),
    )
    (root / "database-password").unlink()
    values = arguments(trial, root)

    async def execute():
        owner = None
        try:
            try:
                async with original_runtime_journal(**values) as service:
                    owner = service._owner
                    result = await service.publish_next()
                    assert result.state == "verified" and result.local_quiescent
            finally:
                if owner is not None:
                    assert not owner.active and not owner._workers and owner.quiet()
                    assert owner._sql_close.done() and not owner.lineage.active
                    assert not owner.lineage.journal.owners.storage._children._unreaped
                    retained = owner.lineage.owners
                    assert retained.client.quiet and retained.resolver._client.is_closed
                    for task in (
                        owner._sql_close,
                        retained._sql_close,
                        retained._storage_close,
                        retained._witness_close,
                    ):
                        assert task.done() and not task.cancelled() and task.exception() is None
                        assert task.result() is True
                assert not values["witness"]._active
                assert not values["witness"]._storage._children._unreaped
            return json.loads(result.receipt)
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    assert_publication(trial, asyncio.run(execute()))


def assert_publication(trial, receipt):
    from tests.fixtures.installation_journal import versions

    journal = trial.journal
    assert receipt["sequence"] == 1
    rows = trial.database.observe(
        "SELECT sequence,event_sha256,external_acknowledgment FROM aep.local_outbox WHERE deployment_id=%s AND environment_id=%s ORDER BY sequence",
        journal.scope.key(),
    )
    assert rows[0] == (1, receipt["event_sha256"], "verified")
    assert all(row[2] == "pending" for row in rows[1:])
    heads = journal.head_versions()
    assert sorted(row[1]["sequence"] for row in heads) == [0, 1]
    current = journal.witness_peer.observer.head_object(
        Bucket=journal.witness_peer.binding.bucket, Key=journal.head_key
    )
    active = next(row[1] for row in heads if row[0] == current["VersionId"])
    assert active["sequence"] == 1 and active["event_sha256"] == receipt["event_sha256"]
    entries = versions(journal.witness_peer, receipt["entry"]["key"])
    assert len(entries) == 1 and entries[0][0] == receipt["entry"]["version_id"]
    assert entries[0][1]["event_sha256"] == receipt["event_sha256"]


def test_consumer_cleanup_exception_retains_actual_owner_after_lineage_cleanup(trial):
    from ai_support.deployment_control.installation_observation import _borrow_original_lineage

    root = provision(trial)
    values = arguments(trial, root)
    actual_owner = object()

    class ConsumerPending(RuntimeError):
        def __init__(self):
            self.owner = actual_owner

    async def execute():
        try:
            with pytest.raises(ConsumerPending) as pending:
                async with _borrow_original_lineage(**values):
                    raise ConsumerPending()
            assert pending.value.owner is actual_owner
            assert not values["witness"]._active
        finally:
            assert values["witness"].close()

    asyncio.run(execute())


def prepare_native(trial, root, username="operator", *, operator_id=None, expected_revision=None):
    password = secrets.token_urlsafe(32)
    path = trial.journal.directory / ("output-" + uuid.uuid4().hex)
    receipt = invoke(
        trial,
        root,
        "prepare",
        username,
        password,
        path,
        operator_id=operator_id,
        expected_revision=expected_revision,
    )
    return receipt, json.loads(protected_read(path)), password


def confirm_native(trial, root, prepared, *, revision=1):
    receipt, output, password = prepared
    return invoke(
        trial,
        root,
        "confirm",
        receipt["enrollment_id"],
        password,
        None,
        output["confirmation_nonce"],
        expected_revision=revision,
        _confirmation=output,
    )


def test_additional_replacement_and_disable_after_physical_bootstrap_removal(trial):
    root = provision(trial)
    first = prepare_native(trial, root)
    first_receipt = confirm_native(trial, root, first)
    bootstrap = json.loads(trial.journal.profile)["spec"]["human_access"]["bootstrap_secret_ref"]
    # Declared custodian retirement between product actions; retained profile unchanged.
    trial.journal.target.secrets.pop(bootstrap["secret_name"]).unlink()
    start = len(trial.journal.target.secret_events)
    assert invoke(trial, root, "status", first_receipt["enrollment_id"])["state"] == "confirmed"
    second = prepare_native(trial, root, "second")
    second_receipt = confirm_native(trial, root, second)
    replacement = prepare_native(
        trial, root, operator_id=first_receipt["operator_id"], expected_revision=2
    )
    accounts = [json.loads(row[0]) for row in trial.rows()["local_operators"]]
    old = next(row for row in accounts if row["operator_id"] == first_receipt["operator_id"])
    assert (
        old["enabled"]
        and old["active_enrollment"] == first_receipt["enrollment_id"]
        and old["revision"] == 2
    )
    replaced = confirm_native(trial, root, replacement, revision=2)
    assert replaced["revision"] == 3
    assert (
        invoke(trial, root, "disable", replaced["operator_id"], expected_revision=3)["revision"]
        == 4
    )
    with pytest.raises(LocalOperatorError):
        invoke(trial, root, "disable", second_receipt["operator_id"], expected_revision=2)
    assert all(
        name != bootstrap["secret_name"]
        for _, name, _ in trial.journal.target.secret_events[start:]
    )


@pytest.mark.parametrize("fault", ["password", "totp", "not_started"])
def test_failed_confirmation_commits_settlement_without_enabling(trial, monkeypatch, fault):
    from ai_support.local_operators.common import ArgonNotStarted

    root = provision(trial)
    receipt, output, password = prepare_native(trial, root)
    if fault == "not_started":

        async def refuse(_owner, _function, *_args):
            raise ArgonNotStarted("declared capacity refusal before submission")

        monkeypatch.setattr(operation._OperatorOwner, "factor", refuse)
    candidate = token(trial, output)
    if fault == "totp":
        # Deliberately choose a code outside every accepted window.
        now = int(trial.database.observe("SELECT clock_timestamp()")[0][0].timestamp())
        generator = HOTP(base64.b32decode(output["totp"]["secret_base32"]), 6, SHA256())
        excluded = {
            generator.generate(counter).decode() for counter in range(now // 30 - 2, now // 30 + 17)
        }
        candidate = next(f"{value:06d}" for value in range(100) if f"{value:06d}" not in excluded)
    with pytest.raises(LocalOperatorError):
        invoke(
            trial,
            root,
            "confirm",
            receipt["enrollment_id"],
            "invalid-password" if fault == "password" else password,
            candidate,
            output["confirmation_nonce"],
            expected_revision=1,
        )
    assert trial.database.observe(
        "SELECT status FROM aep.local_attempts WHERE deployment_id=%s AND environment_id=%s",
        trial.journal.scope.key(),
    ) == [("failed",)]
    account = json.loads(trial.rows()["local_operators"][0][0])
    assert (
        not account["enabled"] and account["revision"] == 1 and account["active_enrollment"] is None
    )
    assert json.loads(trial.rows()["local_enrollments"][0][0])["last_counter"] == -1


def test_lost_factor_post_reply_reconciles_get_only_without_disclosure(trial):
    from ai_support.local_operators.custody import CustodyUnknown

    root = provision(trial)
    path = trial.journal.directory / "lost-output"

    def lost(method, name, status, _value):
        if (
            method == "POST"
            and name.startswith("aep-local-")
            and not name.startswith("aep-local-journal.")
            and status == 201
        ):
            return False

    trial.journal.target.after_secret = lost
    with pytest.raises(CustodyUnknown):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    row = json.loads(trial.rows()["local_enrollments"][0][0])
    assert row["state"] == "unknown" and not row["disclosure_claimed"] and not path.exists()
    start = len(trial.journal.target.secret_events)
    result = invoke(trial, root, "reconcile", row["enrollment_id"])
    assert result["state"] == "custodied" and not result["disclosure_claimed"]
    assert all(method == "GET" for method, _, _ in trial.journal.target.secret_events[start:])
    assert not path.exists()
    assert invoke(trial, root, "abandon", row["enrollment_id"])["state"] == "abandoned"


@pytest.mark.parametrize("action", ["factor_stage", "disclosure_claim"])
def test_lost_actual_sql_commit_reply_never_dispatches_dependent_effect(trial, action):
    from tests.fixtures.installation_database import CommitReplyProxy

    with CommitReplyProxy(trial.database, operation=action) as proxy:
        # This fault endpoint is selected before the custodian writes originals.
        # Ordinary direct TLS transport has its separate successful trial.
        trial.authority["target"]["port"] = proxy.port
        root = provision(trial)
        path = trial.journal.directory / "uncertain-output"
        with pytest.raises(LocalOperatorError):
            invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
        assert proxy.committed.is_set() and proxy.matched_commits == proxy.dropped == 1
        assert not path.exists()
        row = json.loads(trial.rows()["local_enrollments"][0][0])
        posts = [
            event
            for event in trial.journal.target.secret_events
            if event[:2] == ("POST", "aep-local-" + row["enrollment_id"])
        ]
        assert len(posts) == (1 if action == "disclosure_claim" else 0)
        assert row["disclosure_claimed"] == (action == "disclosure_claim")
        assert row["state"] == ("custodied" if action == "disclosure_claim" else "unknown")
        result = invoke(trial, root, "status", row["enrollment_id"])
        assert result["state"] == row["state"]
        assert proxy.matched_commits == 1 and not path.exists()


def assert_operator_quiet(owner, values):
    assert not owner.active and owner.stop.is_set()
    assert not owner.sql._pending and not owner.sql._lock.locked()
    assert owner._sql_close.done() and owner._argon_close.done()
    assert owner.http.resolver._client.is_closed
    assert not values["witness"]._active and owner.key._owner.closed


@pytest.mark.parametrize("fault", ["authority", "namespace", "pin_uid", "key_uid"])
def test_changed_original_admission_has_no_operator_effect(trial, fault):
    root = provision(trial)
    target = trial.journal.target
    if fault == "authority":
        path = root / "database-authority.json"
        value = json.loads(path.read_bytes())
        value["operation_id"] = "declared-foreign-original"
        protected(path, canonical_json(value))
    elif fault == "namespace":
        target.objects["/api/v1/namespaces/" + target.runtime.namespace]["metadata"]["uid"] = (
            "00000000-0000-4000-8000-000000000099"
        )
    else:
        name = (
            trial.journal.pin_name
            if fault == "pin_uid"
            else json.loads(trial.journal.profile)["spec"]["human_access"]["local_binding_key_ref"][
                "secret_name"
            ]
        )
        value = target.secret(name)
        value["metadata"]["uid"] = "declared-foreign-uid"
        target.persist_secret(name, value)
    before, start = trial.rows(), len(target.secret_events)
    path = trial.journal.directory / "refused-output"
    with pytest.raises(ValueError):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    assert trial.rows() == before and not path.exists()
    assert all(method == "GET" for method, _, _ in target.secret_events[start:])


@pytest.mark.parametrize("fault", ["schema", "sql_pin", "generation"])
def test_transaction_guard_rejects_drift_after_parent_freshness(trial, monkeypatch, fault):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    from ai_support.local_operators.transaction_io import OperatorChildOwner

    root = provision(trial)
    actual = OperatorChildOwner.run
    injected, observed = [], []

    def drift(owner, payload, action, *args):
        assert action == "platform_probe" and not injected
        # Declared administrator restore fault AFTER the parent freshness check,
        # before the real child checks the authoritative transaction state.
        with psycopg.connect(
            **{**conninfo_to_dict(trial.database.admin_url), "dbname": "application_db"}
        ) as connection:
            connection.execute("SET session_replication_role=replica")
            if fault == "schema":
                connection.execute("DELETE FROM aep.application_schema_origin")
            elif fault == "sql_pin":
                connection.execute("DELETE FROM aep.local_journal_pins")
            else:
                connection.execute(
                    "UPDATE aep.local_platforms SET recovery_generation=%s",
                    (str(uuid.uuid4()),),
                )
        injected.append(trial.rows())
        result = actual(owner, payload, action, *args)
        observed.append(result)
        return result

    monkeypatch.setattr(OperatorChildOwner, "run", drift)
    path = trial.journal.directory / "guarded-output"
    with pytest.raises(LocalOperatorError):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    assert len(injected) == len(observed) == 1
    assert observed[0].state == "unresolved" and observed[0].local_quiescent
    assert trial.rows() == injected[0] and not path.exists()


def test_changed_key_bytes_are_rejected_before_bootstrap_request(trial, monkeypatch):
    from ai_support.local_operators.transaction_io import OperatorChildOwner

    root = provision(trial)
    target = trial.journal.target
    ref = json.loads(trial.journal.profile)["spec"]["human_access"]["local_binding_key_ref"]
    actual, injected = OperatorChildOwner.run, []

    def drift(owner, payload, action, *args):
        result = actual(owner, payload, action, *args)
        assert action == "platform_probe" and result.state == "completed" and not injected
        # Impossible immutable-object server fault, within one retained borrower.
        value = target.secret(ref["secret_name"])
        value["data"][ref["key"]] = base64.b64encode(secrets.token_bytes(32)).decode()
        target.persist_secret(ref["secret_name"], value)
        injected.append(True)
        return result

    monkeypatch.setattr(OperatorChildOwner, "run", drift)
    before, start = trial.rows(), len(target.secret_events)
    path = trial.journal.directory / "changed-key-output"
    with pytest.raises(ValueError):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    assert injected == [True] and trial.rows() == before and not path.exists()
    bootstrap = json.loads(trial.journal.profile)["spec"]["human_access"]["bootstrap_secret_ref"]
    assert all(name != bootstrap["secret_name"] for _, name, _ in target.secret_events[start:])


@pytest.mark.parametrize("fault", ["cancel", "key_drift", "output_exists"])
def test_late_disclosure_failure_keeps_claim_and_never_recreates_output(trial, monkeypatch, fault):
    root = provision(trial)
    path = trial.journal.directory / "late-output"
    actual, injected = operation._OperatorOwner.call, []

    async def cutoff(owner, action, **data):
        result = await actual(owner, action, **data)
        if action == "disclosure_claim":
            assert not injected
            injected.append(True)
            if fault == "cancel":
                owner.cancel.set()
            elif fault == "key_drift":
                ref = owner.profile["spec"]["human_access"]["local_binding_key_ref"]
                value = trial.journal.target.secret(ref["secret_name"])
                value["data"][ref["key"]] = base64.b64encode(secrets.token_bytes(32)).decode()
                trial.journal.target.persist_secret(ref["secret_name"], value)
            else:
                protected(path, b"declared competing writer")
        return result

    monkeypatch.setattr(operation._OperatorOwner, "call", cutoff)
    # This fault sets the cooperative event; Task.cancel() has separate coverage.
    with pytest.raises(
        RuntimeError if fault == "cancel" else ValueError,
        match="^verification_cancelled$" if fault == "cancel" else None,
    ):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    row = json.loads(trial.rows()["local_enrollments"][0][0])
    assert injected == [True] and row["state"] == "custodied" and row["disclosure_claimed"]
    assert (
        path.read_bytes() == b"declared competing writer"
        if fault == "output_exists"
        else not path.exists()
    )
    posts = [
        event
        for event in trial.journal.target.secret_events
        if event[:2] == ("POST", "aep-local-" + row["enrollment_id"])
    ]
    assert len(posts) == 1
    # A key-drift trial cannot qualify subsequent binding/reconciliation. Other
    # trials exercise a new ordinary context and prove the claim stays consumed.
    if fault != "key_drift":
        start = len(trial.journal.target.secret_events)
        before = trial.rows()
        with pytest.raises(LocalOperatorError):
            invoke(trial, root, "reconcile", row["enrollment_id"])
        assert trial.rows() == before
        observed = invoke(trial, root, "status", row["enrollment_id"])
        assert observed["state"] == "custodied" and observed["disclosure_claimed"]
        assert all(method == "GET" for method, _, _ in trial.journal.target.secret_events[start:])
        assert (
            path.read_bytes() == b"declared competing writer"
            if fault == "output_exists"
            else not path.exists()
        )


def test_expired_bootstrap_is_denied_by_actual_sql_without_a_claim(trial, monkeypatch):
    from ai_support.local_operators.transaction_io import OperatorChildOwner

    root = provision(trial)
    target = trial.journal.target
    ref = json.loads(trial.journal.profile)["spec"]["human_access"]["bootstrap_secret_ref"]
    value = target.secret(ref["secret_name"])
    bootstrap = json.loads(base64.b64decode(value["data"][ref["key"]]))
    now = trial.database.observe("SELECT clock_timestamp()")[0][0]
    bootstrap["expires_at"] = (now - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    value["data"][ref["key"]] = base64.b64encode(canonical_json(bootstrap)).decode()
    target.persist_secret(ref["secret_name"], value)
    actual, observed = OperatorChildOwner.run, []

    def capture(owner, payload, action, *args):
        result = actual(owner, payload, action, *args)
        observed.append((action, result.state))
        return result

    monkeypatch.setattr(OperatorChildOwner, "run", capture)
    before = trial.rows()
    path = trial.journal.directory / "expired-bootstrap-output"
    with pytest.raises(LocalOperatorError):
        invoke(trial, root, "prepare", "operator", secrets.token_urlsafe(32), path)
    assert observed == [("platform_probe", "completed"), ("prepare_reserve", "unresolved")]
    assert trial.rows() == before and not path.exists()


def test_stale_confirmation_revision_does_not_reserve_capacity(trial):
    root = provision(trial)
    prepared = prepare_native(trial, root)
    before = trial.rows()
    with pytest.raises(LocalOperatorError):
        confirm_native(trial, root, prepared, revision=2)
    assert trial.rows() == before
    assert trial.database.observe("SELECT count(*) FROM aep.local_attempts") == [(0,)]


def test_actual_waiting_sql_child_cancellation_joins_before_context_returns(trial, monkeypatch):
    from time import monotonic

    from ai_support.local_operators.installation import lock_platform
    from ai_support.local_operators.transaction_io import OperatorChildOwner

    root = provision(trial)
    values, before = arguments(trial, root), trial.rows()
    actual = OperatorChildOwner.run

    def blocked(owner, payload, action, *args):
        assert action == "platform_probe"
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(OperatorChildOwner, "run", blocked)
    path = trial.journal.directory / "cancelled-sql-output"

    async def scenario():
        holder = {}

        async def action():
            async with operation.original_local_operators(**values) as service:
                holder["owner"] = service._owner
                return await service.prepare("operator", secrets.token_urlsafe(32), path)

        task = asyncio.create_task(action())
        try:
            end = monotonic() + 240
            while True:
                assert not task.done() and monotonic() < end
                owner = holder.get("owner")
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-original-database' AND wait_event='advisory'",
                )
                if owner is not None and owner.sql._lock.locked() and waiting:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_operator_quiet(owner, values)
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-original-database'"
            )
        finally:
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(scenario())
    assert trial.rows() == before and not path.exists()


@pytest.mark.parametrize("cleanup_mode", ["joined", "pending", "expired"])
def test_cancelled_actual_factor_future_remains_owned_until_it_finishes(
    trial, monkeypatch, cleanup_mode
):
    from threading import Event
    from time import monotonic

    from ai_support import local_factors
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )

    root = provision(trial)
    prepared = prepare_native(trial, root)
    values, computed, release = arguments(trial, root), Event(), Event()
    actual = local_factors.verify_password

    def retained(*args):
        result = actual(*args)
        # Real Argon verification ran. Delay return from its actual executor
        # future; cancellation must not report quiescence or refund the attempt.
        computed.set()
        assert release.wait(60)
        return result

    monkeypatch.setattr(local_factors, "verify_password", retained)

    async def scenario():
        holder = {}

        async def action():
            async with operation.original_local_operators(**values) as service:
                holder["owner"] = service._owner
                receipt, output, password = prepared
                return await service.confirm(
                    receipt["enrollment_id"],
                    password,
                    token(trial, output),
                    output["confirmation_nonce"],
                    expected_revision=1,
                )

        task = asyncio.create_task(action())
        try:
            end = monotonic() + 240
            while not computed.is_set():
                assert not task.done() and monotonic() < end
                await asyncio.sleep(0.05)
            owner = holder["owner"]
            future = owner.argon._owned_future
            assert future.running() and not future.done()
            if cleanup_mode == "expired":
                # Declared deadline cutoff while the actual verified executor
                # future is still owned. Key exit must preserve its cleanup owner.
                owner.end = owner.key._owner.end = monotonic() - 1
            task.cancel()
            if cleanup_mode != "joined":
                with pytest.raises(InstallationDatabaseCleanupPending) as pending:
                    await asyncio.wait_for(asyncio.shield(task), 20)
                retained_owner = pending.value.owner
                assert any(value is owner for value in retained_owner.target_owners)
                assert not owner.active
                assert not owner._argon_close.done() and not future.done()
                assert not values["witness"]._active and owner.key._owner.closed
                release.set()
                assert await retained_owner.close()
            else:
                while owner._argon_close is None:
                    assert not task.done() and monotonic() < end
                    await asyncio.sleep(0.01)
                assert not owner._argon_close.done() and not future.done()
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(task), 20)
            assert future.done()
            assert_operator_quiet(owner, values)
        finally:
            release.set()
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(scenario())
    assert trial.database.observe("SELECT status FROM aep.local_attempts") == [("pending",)]
    account = json.loads(trial.rows()["local_operators"][0][0])
    assert not account["enabled"] and account["revision"] == 1
    assert json.loads(trial.rows()["local_enrollments"][0][0])["last_counter"] == -1
