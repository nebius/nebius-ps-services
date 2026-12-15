"""Local message registration mechanics with actual credential and SQL owners.

Historical M66 plus the accepted unnumbered purpose contribution is declared
fixture setup, not an ordinary installation or genuine cluster authority.
"""

import asyncio
import hashlib
import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fixtures.lifecycle_identity import Listener, request
from tests.fixtures.worker_registration import ControlledWorker, evidence
from tests.fixtures.worker_registration import database as historical_database
from tests.integration import test_worker_registration as initial_controls
from tests.integration.test_worker_registration import Reader, revoke
from tests.unit.test_worker_credential_contract import csr, issue, pem

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as wire
from ai_support.deployment_control.worker_registration_purpose_migration import (
    migrate_case_worker_purposes,
)

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    generator = historical_database.__wrapped__()
    resource = next(generator)
    try:
        with resource.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            migrate_case_worker_purposes(
                connection, resource.bindings["application"]["runtime_role"]
            )
        evidence({"kind": "declared_purpose_schema_setup", "ordinary_installation": False})
        yield resource
    finally:
        generator.close()


@pytest.fixture
def protocol(database):
    with tempfile.TemporaryDirectory(prefix="aep-case-message-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)
        value = ControlledWorker(directory, database, {"operation": "commit_case_message"})
        # Only the fixture maps the published Pod mount into its owned directory.
        value.private = directory / "private-commit-case-message"
        evidence({"kind": "protocol", "directory": str(directory)})
        try:
            yield value
        finally:
            assert value.server is None or value.closed
    evidence(
        {"kind": "protocol_closed", "directory": str(directory), "absent": not directory.exists()}
    )


def test_real_message_prepare_install_registration_and_exact_replay(protocol):
    async def run():
        async with protocol.running():
            prepared = await protocol.prepare()
            assert prepared["credential_purpose"] == "commit_case_message"
            receipt = await protocol.register()
            files = {
                str(p.relative_to(protocol.private)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in protocol.private.rglob("*")
                if p.is_file()
            }
            before = list(protocol.exec_operations)
            assert await protocol.register() == receipt
            assert protocol.exec_operations == before
            assert files == {
                str(p.relative_to(protocol.private)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in protocol.private.rglob("*")
                if p.is_file()
            }
            assert protocol.counts() == (1, 1, 1)
            response = json.loads((protocol.private / "installed/response.json").read_bytes())
            assert response["credential_purpose"] == "commit_case_message"
            assert response["certificate_sha256"] == receipt["certificate_sha256"]
            assert wire.MAX_CUSTODY_BYTES == 256 * 1024
            assert wire.MAX_SHARED_CUSTODY_BYTES == 768 * 1024

    asyncio.run(run())


def test_actual_message_peer_cannot_use_initial_current_worker_reader(protocol):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            await protocol.register()

    asyncio.run(run())
    reader = Reader(protocol)
    with Listener(protocol.issuer, reader) as listener:
        with listener.client(
            (protocol.chain_file, protocol.private / "prepared/key.pem")
        ) as client:
            assert request(client)[0] == 403
        assert reader.current is None
    assert not listener.thread.is_alive() and listener.socket.fileno() == -1


def test_concurrent_message_retry_commits_one_original_tuple(protocol):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            receipts = await asyncio.gather(protocol.register(), protocol.register())
            assert receipts[0] == receipts[1]
            assert protocol.counts() == (1, 1, 1)

    asyncio.run(run())


@pytest.mark.parametrize("expired", [False, True])
def test_message_historical_retry_after_revocation_or_expiry_is_not_current_authority(
    protocol, expired
):
    async def run():
        if expired:
            protocol.expected["expires_at"] = (datetime.now(UTC) + timedelta(seconds=4)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            protocol.worker_file.write_bytes(canonical_json(protocol.expected))
        async with protocol.running():
            await protocol.prepare()
            receipt = await protocol.register()
        if expired:
            expiry = datetime.fromisoformat(protocol.expected["expires_at"].replace("Z", "+00:00"))
            await asyncio.sleep(max(0, (expiry - datetime.now(UTC)).total_seconds()) + 0.05)
        else:
            assert revoke(protocol)["revision"] == 2
        calls = len(protocol.exec_operations)
        assert await protocol.register() == receipt
        assert len(protocol.exec_operations) == calls

    asyncio.run(run())


@pytest.mark.parametrize(
    "fault", ["worker", "installer", "trust", "chain", "recovery", "replacement", "unknown"]
)
def test_changed_originals_or_unknown_install_never_create_registration(protocol, fault):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            if fault in {"replacement", "unknown"}:
                protocol.behavior = fault
            else:
                target = {
                    "worker": protocol.worker_file,
                    "installer": protocol.installer_file,
                    "trust": protocol.issuer.path,
                    "chain": protocol.chain_file,
                    "recovery": protocol.recovery_file,
                }[fault]
                # Recovery's existing owner authenticates the generation value;
                # a whitespace-only encoding change is not a new generation.
                if fault == "recovery":
                    protocol.after_install = lambda: target.write_bytes(
                        canonical_json({"recovery_generation": "changed"})
                    )
                else:
                    protocol.after_install = lambda: target.write_bytes(target.read_bytes() + b" ")
            with pytest.raises(ValueError) as failure:
                await protocol.register()
            if fault == "unknown":
                assert failure.value.outcome_unknown is True
                assert (protocol.private / "installed/chain.pem").exists()
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(run())


def test_message_cannot_install_an_initial_or_other_private_key_certificate(protocol):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            _, other = csr()
            certificate = issue(other, (protocol.issuer.key, protocol.issuer.certificate))
            protocol.chain_file.write_bytes(pem(certificate) + protocol.issuer.path.read_bytes())
            with pytest.raises(ValueError):
                await protocol.register()
            assert protocol.counts() == (0, 0, 0)

    asyncio.run(run())


def test_message_unknown_install_reconciles_exact_custody_without_new_key(protocol):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            key = hashlib.sha256((protocol.private / "prepared/key.pem").read_bytes()).hexdigest()
            protocol.behavior = "unknown"
            with pytest.raises(ValueError) as failure:
                await protocol.register()
            assert failure.value.outcome_unknown and protocol.counts() == (0, 0, 0)
            protocol.behavior = "success"
            receipt = await protocol.register()
            assert receipt["revision"] == 1 and protocol.counts() == (1, 1, 1)
            assert (
                hashlib.sha256((protocol.private / "prepared/key.pem").read_bytes()).hexdigest()
                == key
            )

    asyncio.run(run())


@pytest.mark.parametrize("cross_scope", [False, True])
def test_message_and_initial_command_race_preserves_exact_original_winner(protocol, cross_scope):
    # Reuse the unchanged initial oracle with a message subject and initial
    # competitor. Both perform their real key/CSR/install owner paths.
    initial_controls.test_changed_intent_command_race_has_one_winner_across_scopes(
        protocol, cross_scope
    )


def test_message_lost_commit_reply_requires_exact_receipt_reconciliation(protocol, monkeypatch):
    initial_controls.test_lost_commit_reply_reconciles_exact_receipt_without_reexecuting(
        protocol, monkeypatch
    )


def test_cancelled_message_install_joins_without_registering(protocol):
    async def run():
        async with protocol.running():
            await protocol.prepare()
            task = asyncio.current_task()
            protocol.after_install = task.cancel
            with pytest.raises(asyncio.CancelledError):
                await protocol.register()
            assert protocol.counts() == (0, 0, 0)
            assert (protocol.private / "installed/chain.pem").is_file()

    asyncio.run(run())
