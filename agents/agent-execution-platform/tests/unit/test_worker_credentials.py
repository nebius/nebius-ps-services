"""Real local custody/crypto and subprocess controls; no Kubernetes enrollment."""

import fcntl
import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from tests.unit.test_worker_credential_contract import csr, expected, issue, issuer, pem

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as wire
from ai_support.deployment_control import worker_credentials as local
from ai_support.deployment_control.current_worker_purposes import INITIAL_CREATE, PURPOSES


@pytest.fixture(autouse=True)
def cleanup_custody(tmp_path):
    """Remove only this test's private material after all resource owners close."""
    yield
    for path in sorted(tmp_path.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and not path.is_symlink():
            path.rmdir()
        else:
            path.unlink()
    assert not tuple(tmp_path.iterdir())


@pytest.fixture(params=PURPOSES, ids=lambda purpose: purpose.operation)
def context(tmp_path, request):
    authority = issuer()
    trust = tmp_path / "issuer.pem"
    trust.write_bytes(pem(authority[1]))
    trust.chmod(0o444)
    value = replace(expected(), purpose=request.param)
    request = wire.prepare_request(value, wire.certificate_chain_digest(trust.read_bytes()))
    directory = tmp_path / value.purpose.directory_name

    def command():
        return local._Command(
            directory, trust, request.pod_uid, os.geteuid(), os.getegid(), os.geteuid()
        )

    return value, request, command, authority, directory, trust


def install(context, *, authority=None, request_csr=None, **options):
    expected_value, request, command, approved, _, _ = context
    result = wire.parse_response(command().execute(request), request).as_dict()
    signing_request = x509.load_pem_x509_csr(result["csr_pem"].encode())
    certificate = issue(request_csr or signing_request, authority or approved, **options)
    chain = pem(certificate) + pem((authority or approved)[1])
    return wire.install_request(
        expected_value, request.issuer_trust_digest, result["csr_sha256"], chain
    )


def test_real_prepare_install_replay_preserves_key_and_original_receipts(context):
    _, prepare, command, _, directory, _ = context
    initial = command().execute(prepare)
    key = (directory / "prepared/key.pem").read_bytes()
    request = install(context)
    installed = command().execute(request)
    assert command().execute(request) == installed
    assert command().execute(prepare) == initial
    assert (directory / "prepared/key.pem").read_bytes() == key
    assert b"PRIVATE KEY" not in initial + installed
    assert set(p.name for p in directory.iterdir()) == {".lock", "prepared", "installed"}
    assert (
        sum(p.stat().st_size for p in directory.rglob("*") if p.is_file()) <= wire.MAX_CUSTODY_BYTES
    )
    assert all(
        p.stat().st_mode & 0o777 == (0o700 if p.is_dir() else 0o600) for p in directory.rglob("*")
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("pod_uid", "other-pod"),
        ("registration_id", "other-registration"),
        ("enrollment_digest", "a" * 64),
        ("issuer_trust_digest", "b" * 64),
        ("expires_at", "2030-01-01T00:00:00Z"),
    ],
)
def test_existing_custody_cannot_be_rebound(context, field, value):
    _, prepare, command, _, directory, _ = context
    command().execute(prepare)
    before = (directory / "prepared/key.pem").read_bytes()
    document = json.loads(wire.encode_request(prepare))
    document[field] = value
    with pytest.raises(local.CredentialCommandError):
        command().execute(wire.parse_request(canonical_json(document)))
    assert (directory / "prepared/key.pem").read_bytes() == before


@pytest.mark.parametrize(
    "fault", ["untrusted", "wrong_key", "expired", "ca", "wrong_purpose", "wrong_csr"]
)
def test_install_verifies_real_approved_chain_and_key(context, fault):
    kwargs = {}
    if fault == "untrusted":
        kwargs["authority"] = issuer()
    if fault == "wrong_key":
        kwargs["request_csr"] = csr()[1]
    if fault == "expired":
        kwargs["expired"] = True
    if fault == "ca":
        kwargs["ca"] = True
    if fault == "wrong_purpose":
        kwargs["client"] = False
    request = install(context, **kwargs)
    if fault == "wrong_csr":
        document = json.loads(wire.encode_request(request))
        document["csr_sha256"] = "f" * 64
        request = wire.parse_request(canonical_json(document))
    with pytest.raises(local.CredentialCommandError):
        context[2]().execute(request)
    assert not (context[4] / "installed").exists()


def test_distinct_leaf_cannot_replace_an_installed_identity(context):
    first = install(context)
    context[2]().execute(first)
    saved = (context[4] / "installed/chain.pem").read_bytes()
    second = install(context)
    with pytest.raises(local.CredentialCommandError):
        context[2]().execute(second)
    assert (context[4] / "installed/chain.pem").read_bytes() == saved


@pytest.mark.parametrize(
    "fault", ["symlink", "hardlink", "permissions", "missing", "extra", "partial", "oversized"]
)
def test_custody_corruption_never_silently_generates_a_replacement(context, monkeypatch, fault):
    _, request, command, _, directory, _ = context
    command().execute(request)
    key = directory / "prepared/key.pem"
    if fault == "symlink":
        key.rename(directory.parent / "saved-key")
        key.symlink_to(directory.parent / "saved-key")
    elif fault == "hardlink":
        os.link(key, directory.parent / "saved-key")
    elif fault == "permissions":
        key.chmod(0o644)
    elif fault == "missing":
        key.unlink()
    elif fault == "extra":
        (directory / "extra").write_text("unexpected")
    elif fault == "partial":
        (directory / ".prepared").mkdir(mode=0o700)
    else:
        key.write_bytes(b"x" * (wire.MAX_CUSTODY_BYTES + 1))
    monkeypatch.setattr(
        local.ec, "generate_private_key", lambda *_: pytest.fail("replacement key generation")
    )
    with pytest.raises(local.CredentialCommandError):
        command().execute(request)


def test_atomic_install_failure_retains_partial_custody_and_no_publication(context, monkeypatch):
    request = install(context)
    original = local.os.rename

    def refuse(source, destination, **kwargs):
        if destination == "installed":
            assert set(p.name for p in (context[4] / ".installed").iterdir()) == {
                "chain.pem",
                "request.json",
                "response.json",
            }
            raise OSError("private diagnostic must not escape")
        return original(source, destination, **kwargs)

    monkeypatch.setattr(local.os, "rename", refuse)
    with pytest.raises(local.CredentialCommandError, match="^Worker credential command rejected$"):
        context[2]().execute(request)
    assert not (context[4] / "installed").exists()
    assert (context[4] / ".installed").exists()
    with pytest.raises(local.CredentialCommandError):
        context[2]().execute(request)


def test_reply_lost_after_publication_replays_without_key_creation(context, monkeypatch):
    _, request, command, _, directory, _ = context
    original = local._Command._publish

    def lost(self, *args):
        original(self, *args)
        raise BrokenPipeError("lost reply")

    monkeypatch.setattr(local._Command, "_publish", lost)
    with pytest.raises(local.CredentialCommandError):
        command().execute(request)
    key = (directory / "prepared/key.pem").read_bytes()
    monkeypatch.setattr(local._Command, "_publish", original)
    result = command().execute(request)
    assert wire.parse_response(result, request)
    assert (directory / "prepared/key.pem").read_bytes() == key


def test_expiry_and_monotonic_deadline_are_rechecked_before_atomic_publication(
    context, monkeypatch
):
    _, request, command, _, directory, _ = context
    instance = command()
    original = instance._current
    calls = []

    def expire(value):
        calls.append(1)
        if len(calls) == 2:
            instance.started -= wire.LOCAL_SECONDS + 1
        return original(value)

    monkeypatch.setattr(instance, "_current", expire)
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert not (directory / "prepared").exists()
    assert (directory / ".prepared").exists()


def test_guard_rejects_concurrent_writer(context):
    _, request, command, _, directory, _ = context
    command().execute(request)
    with (directory / ".lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(local.CredentialCommandError):
            command().execute(request)


def test_mounted_trust_change_and_expired_requests_are_denied(context):
    _, request, command, _, directory, trust = context
    command().execute(request)
    trust.chmod(0o600)
    trust.write_bytes(pem(issuer()[1]))
    trust.chmod(0o444)
    with pytest.raises(local.CredentialCommandError):
        command().execute(request)
    assert not (directory / "installed").exists()
    value = json.loads(wire.encode_request(request))
    value["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with pytest.raises(local.CredentialCommandError):
        command().execute(wire.parse_request(canonical_json(value)))


def test_subprocess_cli_uses_real_custody_and_fixed_stdout(context):
    _, request, _, _, directory, trust = context
    # Host-UID/temp-path fixture substitution only; not actual Pod profile proof.
    script = f"""import os,sys
from ai_support.deployment_control import worker_credentials as m
m.wire.PRIVATE_DIRECTORY={str(directory.parent / INITIAL_CREATE.directory_name)!r}
m.wire.IDENTITY_MOUNT={str(directory.parent)!r};m.wire.ISSUER_BUNDLE={str(trust)!r}
m.wire.WORKER_UID=os.geteuid();m.wire.WORKER_GID=os.getegid()
original=m._Command
m._Command=lambda *a:original(*a,trust_uid=os.geteuid())
os.environ[m.wire.POD_UID_ENV]={request.pod_uid!r}
raise SystemExit(m.main(["prepare"]))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script],
        input=wire.encode_request(request),
        capture_output=True,
        timeout=8,
    )
    assert result.returncode == 0 and result.stderr == b""
    wire.parse_response(result.stdout, request)
    assert b"PRIVATE KEY" not in result.stdout


def test_subprocess_cli_bounds_missing_stdin_eof():
    started = time.monotonic()
    child = subprocess.Popen(
        [sys.executable, "-B", "-m", wire.MODULE, "prepare"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert child.wait(timeout=8) == 1
        assert 4 <= time.monotonic() - started < 8
        assert child.stdout.read() == b""
        assert child.stderr.read() == b"Worker credential command rejected.\n"
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close()


@pytest.mark.parametrize("fault", ["symlink", "hardlink", "writable", "wrong_owner"])
def test_independent_trust_file_must_be_protected_before_key_creation(context, fault):
    _, request, command, _, directory, trust = context
    if fault == "symlink":
        actual = trust.with_name("actual.pem")
        trust.rename(actual)
        trust.symlink_to(actual)
    elif fault == "hardlink":
        os.link(trust, trust.with_name("second.pem"))
    elif fault == "writable":
        trust.chmod(0o466)
    instance = command()
    if fault == "wrong_owner":
        instance.trust_uid += 1
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert not (directory / "prepared").exists()


@pytest.mark.parametrize("field", ["uid", "gid", "pod_uid"])
def test_fixed_process_and_downward_identity_mismatch_deny_prepare(context, field):
    _, request, command, _, directory, _ = context
    instance = command()
    setattr(
        instance, field, "replacement-pod" if field == "pod_uid" else getattr(instance, field) + 1
    )
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert not (directory / "prepared").exists()


def test_verified_chain_expiry_is_rechecked_before_publication(context, monkeypatch):
    value, _, _, authority, directory, trust = context
    key, original_root = authority
    now = datetime.now(UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(original_root.subject)
        .issuer_name(original_root.issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(seconds=30))
    )
    for extension in original_root.extensions:
        builder = builder.add_extension(extension.value, extension.critical)
    short_root = builder.sign(key, hashes.SHA256())
    trust.chmod(0o600)
    trust.write_bytes(pem(short_root))
    trust.chmod(0o444)
    prepare = wire.prepare_request(value, wire.certificate_chain_digest(trust.read_bytes()))

    def command():
        return local._Command(
            directory, trust, prepare.pod_uid, os.geteuid(), os.getegid(), os.geteuid()
        )

    short_context = value, prepare, command, (key, short_root), directory, trust
    request = install(short_context)
    instance = command()
    original = instance._verify_chain
    observed = []

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return (now + timedelta(seconds=60)).astimezone(tz)

    def verified_then_elapsed(*args):
        parsed = original(*args)
        observed.append(instance.chain_expires_at)
        monkeypatch.setattr(local, "datetime", Later)
        return parsed

    monkeypatch.setattr(instance, "_verify_chain", verified_then_elapsed)
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert observed == [short_root.not_valid_after_utc]
    assert Later.now(UTC) < request.expires_at
    assert not (directory / "installed").exists()
    assert (directory / ".installed").exists()


def test_local_deadline_does_not_replace_expiry_or_allow_renewal(context):
    _, request, command, _, directory, _ = context
    document = json.loads(wire.encode_request(request))
    document["expires_at"] = (datetime.now(UTC) + timedelta(hours=24, minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    with pytest.raises(local.CredentialCommandError):
        command().execute(wire.parse_request(canonical_json(document)))
    assert not (directory / "prepared").exists()


@pytest.mark.parametrize("operation", ["prepare", "install"])
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("clock", ["utc", "monotonic"])
def test_final_trust_read_cannot_outlive_publication_or_replay_authority(
    context, monkeypatch, operation, replay, clock
):
    _, prepare, command, _, directory, _ = context
    request = prepare if operation == "prepare" else install(context)
    destination = directory / ("prepared" if operation == "prepare" else "installed")
    if replay:
        command().execute(request)
    instance = command()
    original = instance._trust
    reads = []
    last_read = 2 if operation == "prepare" else 4

    class AfterExpiry(datetime):
        @classmethod
        def now(cls, tz=None):
            return (request.expires_at + timedelta(seconds=1)).astimezone(tz)

    def slow_final_read():
        result = original()
        reads.append(1)
        if len(reads) == last_read:
            if clock == "utc":
                monkeypatch.setattr(local, "datetime", AfterExpiry)
            else:
                instance.started -= wire.LOCAL_SECONDS + 1
        return result

    monkeypatch.setattr(instance, "_trust", slow_final_read)
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert len(reads) == last_read
    assert destination.exists() is replay


@pytest.mark.parametrize("replay", [False, True])
def test_final_trust_read_clock_rollback_cannot_precede_verified_chain(
    context, monkeypatch, replay
):
    request = install(context)
    command, directory = context[2], context[4]
    if replay:
        command().execute(request)
    instance = command()
    original = instance._trust
    reads = []
    prior = context[3][1].not_valid_before_utc - timedelta(seconds=1)
    assert prior < request.expires_at < prior + timedelta(hours=24)

    class BeforeValidity(datetime):
        @classmethod
        def now(cls, tz=None):
            return prior.astimezone(tz)

    def rollback_during_final_read():
        result = original()
        reads.append(1)
        if len(reads) == 4:
            monkeypatch.setattr(local, "datetime", BeforeValidity)
        return result

    monkeypatch.setattr(instance, "_trust", rollback_during_final_read)
    with pytest.raises(local.CredentialCommandError):
        instance.execute(request)
    assert len(reads) == 4
    assert (directory / "installed").exists() is replay


def test_cancelled_child_retains_partial_custody_and_is_joined(context):
    _, request, command, _, directory, trust = context
    ready = directory.parent / "child-ready.json"
    script = f"""import json,os,sys,time
from pathlib import Path
from ai_support.deployment_control import worker_credentials as m
m.wire.PRIVATE_DIRECTORY={str(directory.parent / INITIAL_CREATE.directory_name)!r}
m.wire.IDENTITY_MOUNT={str(directory.parent)!r};m.wire.ISSUER_BUNDLE={str(trust)!r}
m.wire.WORKER_UID=os.geteuid();m.wire.WORKER_GID=os.getegid()
original=m._Command
m._Command=lambda *a:original(*a,trust_uid=os.geteuid())
os.environ[m.wire.POD_UID_ENV]={request.pod_uid!r}
def pause(*args,**kwargs):
    Path({str(ready)!r}).write_text(json.dumps({{"origin":m.__file__}}))
    time.sleep(30)
m.os.rename=pause
raise SystemExit(m.main(["prepare"]))
"""
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        child.stdin.write(wire.encode_request(request))
        child.stdin.close()
        deadline = time.monotonic() + 3
        while not ready.exists():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        assert json.loads(ready.read_text())["origin"] == local.__file__
        assert (directory / ".prepared/key.pem").stat().st_mode & 0o777 == 0o600
        child.terminate()
        assert child.wait(timeout=3) != 0
        assert child.stdout.read() == b""
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=3)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close()
    assert child.poll() is not None and not (directory / "prepared").exists()
    with pytest.raises(local.CredentialCommandError):
        command().execute(request)
