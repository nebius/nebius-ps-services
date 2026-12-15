"""Credential preparation, registrar boundaries and genuine local TLS correspondence."""

import asyncio
import errno
import hashlib
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from tests.fixtures.lifecycle_identity import Issuer
from tests.unit.test_kubernetes_worker_ownership import expectations
from tests.unit.test_worker_credential_contract import issue, pem
from tests.unit.test_worker_credentials import cleanup_custody as cleanup_custody
from tests.unit.test_worker_registration_current import row

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as wire
from ai_support.deployment_control import worker_credentials as local
from ai_support.deployment_control import worker_registration_io as registrar_io
from ai_support.deployment_control.current_worker_inputs import parse_worker_inputs
from ai_support.deployment_control.current_worker_purposes import (
    CASE_MESSAGE,
    INITIAL_CREATE,
    JIRA_EFFECT,
    JIRA_PREPARE,
    LOAD_COMMANDS,
    PURPOSES,
    SEAL_GENERATION,
    checked_purpose,
    purpose_for,
)
from ai_support.deployment_control.worker_registration_current import binding_record
from ai_support.deployment_control.worker_registration_records import parse_enrollment
from ai_support.login_credentials import KubernetesRuntime


def selected(purpose, *, registration=None):
    value = expectations(datetime.now(UTC))
    value.update(
        service_role=purpose.service_role,
        audience=purpose.audience,
        operation=purpose.operation,
        registration_id=registration or "registration-" + purpose.operation,
    )
    return parse_worker_inputs(canonical_json(value))


@pytest.mark.parametrize("purpose", PURPOSES)
def test_canonical_enrollment_and_wire_variants_have_exact_finite_correspondence(purpose):
    original = expectations(datetime.now(UTC))
    original.update(
        service_role=purpose.service_role, audience=purpose.audience, operation=purpose.operation
    )
    expected = parse_worker_inputs(canonical_json(original))
    assert expected.purpose == purpose
    assert wire.encode_enrollment(expected) == canonical_json(original)
    request = wire.prepare_request(expected, "a" * 64)
    raw = wire.encode_request(request)
    assert wire.parse_request(raw) == request
    value = json.loads(raw)
    if purpose == INITIAL_CREATE:
        assert wire.PURPOSE_FIELD not in value
        assert value == {
            "schema_version": 1,
            "operation": "prepare",
            "registration_id": original["registration_id"],
            "pod_uid": original["pod"]["uid"],
            "enrollment_digest": hashlib.sha256(canonical_json(original)).hexdigest(),
            "issuer_trust_digest": "a" * 64,
            "expires_at": original["expires_at"],
        }
    else:
        assert value.pop(wire.PURPOSE_FIELD) == purpose.operation
    assert wire.custody_directory(purpose).name == purpose.directory_name


@pytest.mark.parametrize("field", ["service_role", "audience", "operation"])
@pytest.mark.parametrize("invalid", [None, True, 1, "", "unknown", "../private"])
def test_unknown_or_missing_profile_never_defaults(field, invalid):
    value = expectations()
    value[field] = invalid
    with pytest.raises(ValueError):
        parse_worker_inputs(canonical_json(value))
    del value[field]
    with pytest.raises(ValueError):
        parse_worker_inputs(canonical_json(value))


@pytest.mark.parametrize("purpose", PURPOSES)
def test_crossed_audience_and_arbitrary_custody_rejected(purpose):
    with pytest.raises(ValueError):
        purpose_for(
            purpose.service_role,
            "effect-control" if purpose.audience != "effect-control" else "asa-case-application",
            purpose.operation,
        )
    with pytest.raises(ValueError):
        checked_purpose(replace(purpose, directory_name="elsewhere"))
    value = expectations()
    value["custody_directory"] = "/arbitrary"
    with pytest.raises(ValueError):
        parse_worker_inputs(canonical_json(value))


@pytest.mark.parametrize("value", [None, True, 1, "unknown", "commit_initial_create", "../private"])
def test_unknown_or_redundant_wire_discriminator_is_not_original(value):
    request = wire.prepare_request(selected(INITIAL_CREATE), "a" * 64)
    document = json.loads(wire.encode_request(request))
    document[wire.PURPOSE_FIELD] = value
    with pytest.raises(wire.CredentialContractError):
        wire.parse_request(canonical_json(document))


@pytest.mark.parametrize(
    "purpose", [JIRA_PREPARE, JIRA_EFFECT, CASE_MESSAGE, LOAD_COMMANDS, SEAL_GENERATION]
)
def test_historical_parser_and_initial_only_reader_reject_other_purposes(purpose):
    raw = wire.encode_enrollment(selected(purpose))
    with pytest.raises(ValueError):
        parse_enrollment(raw)
    original = row()
    document = dict(original[14])
    document.update(audience=purpose.audience, operation=purpose.operation)
    original[14] = document
    original[15] = canonical_json(document)
    original[16] = hashlib.sha256(original[15]).hexdigest()
    with pytest.raises(ValueError):
        binding_record(original)


@pytest.mark.parametrize("purpose", PURPOSES)
def test_current_registrar_checks_purpose_before_csr_observation(purpose, monkeypatch, tmp_path):
    raw = wire.encode_enrollment(selected(purpose))
    calls = []

    class ObservationReached(Exception):
        pass

    async def observe_csr(runtime, worker_file, trust_file):
        calls.append((runtime, worker_file, trust_file))
        raise ObservationReached

    monkeypatch.setattr(registrar_io, "prepare_worker_csr", observe_csr)
    ca = tmp_path / "ca.pem"
    ca.write_bytes(b"same fixture CA input")
    ca.chmod(0o600)
    runtime = KubernetesRuntime("https://kubernetes.invalid", "control", ca, tmp_path / "token")
    originals = SimpleNamespace(enrollment=raw, worker_file=tmp_path / "worker", trust_file=ca)
    if purpose in (INITIAL_CREATE, CASE_MESSAGE, LOAD_COMMANDS, SEAL_GENERATION):
        with pytest.raises(ObservationReached):
            asyncio.run(registrar_io.observe(originals, runtime, runtime))
        assert calls == [(runtime, originals.worker_file, ca)]
    else:
        assert purpose in (JIRA_PREPARE, JIRA_EFFECT)
        with pytest.raises(ValueError):
            asyncio.run(registrar_io.observe(originals, runtime, runtime))
        assert calls == []


def command(root, trust, value):
    return local._Command(
        root / value.purpose.directory_name,
        trust,
        value.pod.uid,
        os.geteuid(),
        os.getegid(),
        os.geteuid(),
    )


def materialize(root, authority, purpose, *, registration=None):
    value = selected(purpose, registration=registration)
    prepare = wire.prepare_request(
        value, wire.certificate_chain_digest(authority.path.read_bytes())
    )
    prepared = command(root, authority.path, value).execute(prepare)
    response = wire.parse_response(prepared, prepare).as_dict()
    csr = x509.load_pem_x509_csr(response["csr_pem"].encode("ascii"))
    assert not list(csr.extensions)  # Purpose is not a certificate extension.
    chain = pem(issue(csr, (authority.key, authority.certificate))) + pem(authority.certificate)
    install = wire.install_request(
        value, prepare.issuer_trust_digest, response["csr_sha256"], chain
    )
    installed = command(root, authority.path, value).execute(install)
    return value, prepare, prepared, install, installed


def test_all_six_purposes_retain_distinct_keys_registrations_leaves_and_replay(tmp_path):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    results = [materialize(root, issuer, purpose) for purpose in PURPOSES]
    keys, registrations, leaves = set(), set(), set()
    for value, prepare, prepared, install, installed in results:
        assert command(root, issuer.path, value).execute(prepare) == prepared
        assert command(root, issuer.path, value).execute(install) == installed
        response = wire.parse_response(installed, install).as_dict()
        keys.add(response["spki_sha256"])
        registrations.add(response["registration_id"])
        leaves.add(response["certificate_sha256"])
    assert len(keys) == len(registrations) == len(leaves) == 6
    assert sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) < 1024 * 1024
    for value, _, _, install, installed in results:
        for other, _, _, _, _ in results:
            if value.purpose == other.purpose:
                continue
            with pytest.raises(local.CredentialCommandError):
                command(root, issuer.path, other).execute(install)
            with pytest.raises(wire.CredentialContractError):
                wire.parse_response(installed, replace(install, purpose=other.purpose))


@pytest.mark.parametrize("first,second", [(a, b) for a in PURPOSES for b in PURPOSES if a != b])
def test_registration_cannot_be_reused_in_a_distinct_purpose(tmp_path, first, second):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    result = materialize(root, issuer, first, registration="same-registration")
    value = selected(second, registration="same-registration")
    request = wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    with pytest.raises(local.CredentialCommandError):
        command(root, issuer.path, value).execute(request)
    assert not (root / second.directory_name).exists()
    unchanged = before == {
        str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }
    assert unchanged  # Failure diagnostics must not render private key material.
    assert command(root, issuer.path, result[0]).execute(result[3]) == result[4]


def test_concurrent_purposes_cannot_claim_one_registration(tmp_path):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)

    def prepare(purpose):
        value = selected(purpose, registration="one-registration")
        request = wire.prepare_request(
            value, wire.certificate_chain_digest(issuer.path.read_bytes())
        )
        try:
            return command(root, issuer.path, value).execute(request)
        except local.CredentialCommandError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(prepare, [JIRA_PREPARE, JIRA_EFFECT]))
    assert sum(result is not None for result in results) == 1
    assert sum((root / p.directory_name / "prepared").exists() for p in PURPOSES) == 1


def test_partial_sibling_blocks_new_purpose_without_erasing_evidence(tmp_path):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    first = root / INITIAL_CREATE.directory_name
    first.mkdir(mode=0o700)
    (first / ".prepared").mkdir(mode=0o700)
    value = selected(JIRA_PREPARE)
    request = wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
    with pytest.raises(local.CredentialCommandError):
        command(root, issuer.path, value).execute(request)
    assert (first / ".prepared").is_dir()
    assert not (root / JIRA_PREPARE.directory_name).exists()


def test_existing_private_key_cannot_be_reused_by_another_purpose(tmp_path, monkeypatch):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    first = materialize(root, issuer, INITIAL_CREATE)
    key = load_pem_private_key(
        (root / INITIAL_CREATE.directory_name / "prepared/key.pem").read_bytes(), password=None
    )
    monkeypatch.setattr(local.ec, "generate_private_key", lambda _: key)
    value = selected(JIRA_PREPARE)
    request = wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
    with pytest.raises(local.CredentialCommandError):
        command(root, issuer.path, value).execute(request)
    assert not (root / JIRA_PREPARE.directory_name / "prepared").exists()
    assert command(root, issuer.path, first[0]).execute(first[3]) == first[4]


def custody_snapshot(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize("overflow", [0, 1])
def test_serialized_staging_exact_aggregate_limit_before_stage_creation(
    tmp_path, monkeypatch, overflow
):
    """Low-level staging bytes only; no successful credential/signing claim."""
    assert wire.MAX_SHARED_CUSTODY_BYTES == 768 * 1024
    assert wire.MAX_CUSTODY_BYTES == 256 * 1024
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    current = local._Command(directory, tmp_path / "unused", "pod", os.geteuid(), os.getegid())
    files = {name: b"fixture bytes" for name in local._FILES["prepared"]}
    proposed = sum(map(len, files.values()))
    current.total = 100
    current.sibling_total = wire.MAX_SHARED_CUSTODY_BYTES - current.total - proposed + overflow
    monkeypatch.setattr(current, "_current", lambda _: None)
    descriptor = os.open(directory, local._DIRECTORY)
    try:
        if overflow:
            with pytest.raises(local.CredentialCommandError):
                current._publish(descriptor, "prepared", files, object())
            assert not tuple(directory.iterdir())
        else:
            current._publish(descriptor, "prepared", files, object())
            assert {p.name for p in (directory / "prepared").iterdir()} == local._FILES["prepared"]
    finally:
        os.close(descriptor)


def test_replay_counts_siblings_and_selected_once_and_refuses_existing_overflow(
    tmp_path, monkeypatch
):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    results = [materialize(root, issuer, purpose) for purpose in PURPOSES]
    total = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
    monkeypatch.setattr(wire, "MAX_SHARED_CUSTODY_BYTES", total)
    for value, prepare, prepared, install, installed in results:
        assert command(root, issuer.path, value).execute(prepare) == prepared
        assert command(root, issuer.path, value).execute(install) == installed
    before = custody_snapshot(root)
    monkeypatch.setattr(wire, "MAX_SHARED_CUSTODY_BYTES", total - 1)
    for value, prepare, *_ in results:
        with pytest.raises(local.CredentialCommandError):
            command(root, issuer.path, value).execute(prepare)
    assert custody_snapshot(root) == before


def test_concurrent_different_registrations_cannot_exceed_shared_limit(tmp_path, monkeypatch):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    values = [selected(purpose) for purpose in PURPOSES]
    requests = [
        wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
        for value in values
    ]
    first = command(root, issuer.path, values[0]).execute(requests[0])
    used = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    monkeypatch.setattr(wire, "MAX_SHARED_CUSTODY_BYTES", used + 1)

    def attempt(index):
        with pytest.raises(local.CredentialCommandError):
            command(root, issuer.path, values[index]).execute(requests[index])

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(attempt, range(1, len(PURPOSES))))
    for index in range(1, len(PURPOSES)):
        attempt(index)  # Refusal also holds after contention has ended.
    assert command(root, issuer.path, values[0]).execute(requests[0]) == first
    assert sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) == used
    assert not list(root.rglob(".prepared"))


def test_failed_space_write_preserves_partial_stage_and_other_purposes(tmp_path, monkeypatch):
    issuer = Issuer(tmp_path)
    root = tmp_path / "identity"
    root.mkdir(mode=0o700)
    materialize(root, issuer, INITIAL_CREATE)
    before = custody_snapshot(root)
    value = selected(LOAD_COMMANDS)
    request = wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
    original = local.os.write
    writes = 0

    def limited(fd, data):
        nonlocal writes
        writes += 1
        if writes > 1:
            raise OSError(errno.ENOSPC, "declared fixture space refusal")
        return original(fd, data[:1])

    with monkeypatch.context() as fault:
        fault.setattr(local.os, "write", limited)
        with pytest.raises(local.CredentialCommandError):
            command(root, issuer.path, value).execute(request)
    assert (root / LOAD_COMMANDS.directory_name / ".prepared").is_dir()
    for path, digest in before.items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest
    with pytest.raises(local.CredentialCommandError):
        command(root, issuer.path, value).execute(request)


@pytest.mark.parametrize("collision", ["key", "registration"])
def test_colliding_existing_siblings_refuse_another_purpose(tmp_path, monkeypatch, collision):
    """Two isolated fixture mounts are merged before the declared denial trial."""
    issuer = Issuer(tmp_path)
    root, separate = tmp_path / "identity", tmp_path / "separate-identity"
    root.mkdir(mode=0o700)
    separate.mkdir(mode=0o700)
    materialize(root, issuer, INITIAL_CREATE, registration="first-registration")
    key = load_pem_private_key(
        (root / INITIAL_CREATE.directory_name / "prepared/key.pem").read_bytes(), password=None
    )
    with monkeypatch.context() as fixture:
        if collision == "key":
            fixture.setattr(local.ec, "generate_private_key", lambda _: key)
        materialize(
            separate,
            issuer,
            JIRA_PREPARE,
            registration="first-registration"
            if collision == "registration"
            else "second-registration",
        )
    shutil.copytree(separate / JIRA_PREPARE.directory_name, root / JIRA_PREPARE.directory_name)
    before = custody_snapshot(root)
    value = selected(SEAL_GENERATION)
    request = wire.prepare_request(value, wire.certificate_chain_digest(issuer.path.read_bytes()))
    with pytest.raises(local.CredentialCommandError):
        command(root, issuer.path, value).execute(request)
    assert not (root / SEAL_GENERATION.directory_name).exists()
    assert custody_snapshot(root) == before
