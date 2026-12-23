"""Inert child-process seams prove custody mechanics, never signature authenticity."""

import base64
import hashlib
import json
import shutil
import signal
import subprocess
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from ai_support import _protected_key as owner

CORPUS = Path(__file__).resolve().parents[2] / "deployment/tests/fixtures/slice008/crypto"
KEY_SHA = "37dc89966aec31ffb6e0a7fdd443fcfaf4d57425b225aff767aef24ee214e3d7"
SUBJECT = hashlib.sha256(b"declared artifact bytes").hexdigest()


def bundle(subject=SUBJECT, *, key=KEY_SHA):
    return json.dumps(
        {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {
                "publicKey": {"hint": base64.b64encode(bytes.fromhex(key)).decode()}
            },
            "messageSignature": {
                "messageDigest": {
                    "algorithm": "SHA2_256",
                    "digest": base64.b64encode(bytes.fromhex(subject)).decode(),
                },
                "signature": base64.b64encode(b"inert-unit-signature").decode(),
            },
        },
        separators=(",", ":"),
    ).encode()


@pytest.fixture
def prepared(monkeypatch, tmp_path):
    """The platform-pin substitution and Popen fake are unit seams, not native proof."""
    source = tmp_path / "inert-tool"
    source.write_bytes(b"inert verifier bytes" * 4000)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    state = {
        "clock": 10.0,
        "calls": [],
        "processes": [],
        "signals": [],
        "mode": "success",
        "cleanup_denied": False,
        "scratch": scratch,
        "tool": source,
        "tool_sha": hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    event = threading.Event()
    monkeypatch.setattr(owner.time, "monotonic", lambda: state["clock"])
    monkeypatch.setattr(
        owner.time, "sleep", lambda seconds: state.update(clock=state["clock"] + seconds)
    )
    monkeypatch.setattr(owner.tempfile, "tempdir", str(scratch))
    monkeypatch.setitem(
        owner._COSIGN_DIGESTS,
        (owner.platform.system(), owner.platform.machine()),
        state["tool_sha"],
    )

    class Process:
        def __init__(self, number, argv, cwd):
            self.pid = 210000 + number
            self.argv = argv
            self.cwd = cwd
            self.group_live = True
            self.reaped = False
            self.waits = []

        def wait(self, timeout=None):
            self.waits.append(timeout)
            if not self.group_live:
                self.reaped = True
                return 0
            if state["mode"] == "timeout":
                state["clock"] += timeout
                raise subprocess.TimeoutExpired("inert verifier", timeout)
            self.reaped = True
            if state["mode"] != "descendant" and not state["cleanup_denied"]:
                self.group_live = False
            if state["mode"] == "cancel":
                event.set()
            elif state["mode"] == "phase_expiry":
                state["clock"] = 130.0
            elif state["mode"] == "child_expiry":
                state["clock"] = 40.0
            elif state["mode"] == "digest_file":
                (self.cwd / self.argv[-1]).write_bytes(b"unexpected local file")
            return 1 if state["mode"] == "invalid" else 0

    def popen(argv, **kwargs):
        assert all(process.reaped and not process.group_live for process in state["processes"])
        state["calls"].append((argv, kwargs))
        process = Process(len(state["calls"]), argv, kwargs["cwd"])
        state["processes"].append(process)
        return process

    def kill(pid, sig):
        process = next(item for item in state["processes"] if item.pid == pid)
        state["signals"].append((pid, sig))
        if state["cleanup_denied"]:
            raise PermissionError("inert group observation denial")
        if not process.group_live:
            raise ProcessLookupError
        if sig == signal.SIGKILL:
            process.group_live = False

    monkeypatch.setattr(owner.subprocess, "Popen", popen)
    monkeypatch.setattr(owner.os, "killpg", kill)
    state["arguments"] = {
        "signatures": ((SUBJECT, bundle()),),
        "public_key_pem": (CORPUS / "manifest-public.pem").read_bytes(),
        "cosign_executable": source,
        "deadline_monotonic": 130.0,
        "cancel_event": event,
    }
    return state


def verify(state, **changes):
    return owner.verify_digests(**{**state["arguments"], **changes})


def assert_empty(state):
    assert list(state["scratch"].iterdir()) == []
    assert all(process.reaped and not process.group_live for process in state["processes"])


def test_batch_snapshots_once_and_uses_only_fixed_sequential_digest_cases(prepared, monkeypatch):
    copies, cases = [], []
    copy_tool = owner._snapshot_tool
    run = owner._run_process
    second = hashlib.sha256(b"second declared artifact").hexdigest()

    def snapshot(*args, **kwargs):
        copies.append((args, kwargs))
        return copy_tool(*args, **kwargs)

    def observe(root, cwd, argv, **kwargs):
        assert root.stat().st_mode & 0o777 == 0o700
        assert cwd.stat().st_mode & 0o777 == 0o700
        assert (root / "cosign").stat().st_mode & 0o777 == 0o500
        assert (root / "public.pem").stat().st_mode & 0o777 == 0o400
        assert (cwd / "bundle.json").stat().st_mode & 0o777 == 0o400
        assert not (cwd / argv[-1]).exists()
        run(root, cwd, argv, **kwargs)
        record = cwd / "owner.json"
        assert record.stat().st_mode & 0o777 == 0o600
        document = json.loads(record.read_bytes())
        assert document["directory"] == str(root) and document["cwd"] == str(cwd)
        assert document["pid_only_recovery_allowed"] is False
        assert document["executable"] == str(root / "cosign")
        assert document["pid"] == document["pgid"] == prepared["processes"][-1].pid
        assert not (cwd / argv[-1]).exists()
        cases.append(cwd)

    monkeypatch.setattr(owner, "_snapshot_tool", snapshot)
    monkeypatch.setattr(owner, "_run_process", observe)
    result = verify(prepared, signatures=((SUBJECT, bundle()), (second, bundle(second))))
    assert result == prepared["tool_sha"] and len(copies) == 1
    assert copies[0][1]["deadline_monotonic"] == 130.0
    root = cases[0].parent
    assert [case.name for case in cases] == ["case-0000", "case-0001"]
    for index, (argv, kwargs) in enumerate(prepared["calls"]):
        assert argv == [
            str(root / "cosign"),
            "verify-blob",
            "--key",
            str(root / "public.pem"),
            "--bundle",
            str(cases[index] / "bundle.json"),
            "--insecure-ignore-tlog=true",
            "sha256:" + (SUBJECT, second)[index],
        ]
        assert kwargs["cwd"] == cases[index]
        assert kwargs["env"] == {"HOME": str(root), "TMPDIR": str(root), "PATH": "/usr/bin:/bin"}
        assert kwargs["start_new_session"] is True
        assert all(kwargs[name] == subprocess.DEVNULL for name in ("stdin", "stdout", "stderr"))
    assert_empty(prepared)


@pytest.mark.parametrize(
    "signatures",
    [
        None,
        [],
        (),
        (None,),
        ((SUBJECT,),),
        ([SUBJECT, bundle()],),
        ((SUBJECT, bundle(), b"extra"),),
    ],
)
def test_exact_nonempty_tuple_shapes_before_allocation(prepared, signatures):
    with pytest.raises(ValueError, match="^artifact_signature_input$"):
        verify(prepared, signatures=signatures)
    assert prepared["calls"] == []
    assert_empty(prepared)


@pytest.mark.parametrize(
    "digest",
    [
        True,
        None,
        "",
        "f" * 63,
        "F" * 64,
        "f" * 65,
        "sha256:" + "f" * 64,
        "https://example.invalid/artifact",
        "../artifact",
        "f" * 64 + "\n",
    ],
)
def test_subject_is_only_bare_lowercase_sha256(prepared, digest):
    with pytest.raises(ValueError, match="^artifact_signature_input$"):
        verify(prepared, signatures=((digest, bundle()),))
    assert prepared["calls"] == []
    assert_empty(prepared)


@pytest.mark.parametrize("value", [None, "bundle", bytearray(b"bundle"), b""])
def test_bundle_is_exact_nonempty_bytes(prepared, value):
    with pytest.raises(ValueError, match="^artifact_signature_input$"):
        verify(prepared, signatures=((SUBJECT, value),))
    assert_empty(prepared)


@pytest.mark.parametrize("deadline", [None, True, 130, float("inf"), float("nan"), 130.001])
def test_deadline_is_finite_absolute_float_with_no_more_than_120_seconds(prepared, deadline):
    with pytest.raises(ValueError, match="^artifact_signature_input$"):
        verify(prepared, deadline_monotonic=deadline)
    assert prepared["calls"] == []
    assert_empty(prepared)


def test_precancelled_and_expired_batch_allocates_nothing(prepared):
    with pytest.raises(RuntimeError, match="^artifact_signature_deadline$"):
        verify(prepared, deadline_monotonic=10.0)
    prepared["arguments"]["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        verify(prepared)
    assert prepared["calls"] == []
    assert_empty(prepared)


@pytest.mark.parametrize("event", [None, False, object(), lambda: False])
def test_actual_operation_event_required(prepared, event):
    with pytest.raises(TypeError, match="^cancel_event$"):
        verify(prepared, cancel_event=event)
    assert_empty(prepared)


@pytest.mark.parametrize("case", ["individual", "aggregate", "count"])
def test_all_bounds_precede_tool_and_child_work(prepared, monkeypatch, case):
    monkeypatch.setattr(owner, "check_bundle", lambda *args: None)
    monkeypatch.setattr(
        owner, "_snapshot_tool", lambda *args, **kwargs: pytest.fail("tool snapshot before limits")
    )
    if case == "individual":
        signatures = ((SUBJECT, b"x" * (1024 * 1024 + 1)),)
    elif case == "aggregate":
        signatures = ((SUBJECT, b"x" * (1024 * 1024)),) * 17
    else:
        signatures = ((SUBJECT, bundle()),) * 257
    with pytest.raises(ValueError, match="^artifact_signature_limits$"):
        verify(prepared, signatures=signatures)
    assert_empty(prepared)


def test_256_repeated_references_are_retained_as_sequential_cases(prepared):
    assert verify(prepared, signatures=((SUBJECT, bundle()),) * 256) == prepared["tool_sha"]
    assert len(prepared["calls"]) == 256
    assert prepared["calls"][-1][1]["cwd"].name == "case-0255"
    assert_empty(prepared)


@pytest.mark.parametrize(
    "case",
    [
        "subject",
        "hint",
        "algorithm",
        "keyless",
        "empty_signature",
        "duplicate",
        "unknown",
        "malformed",
    ],
)
def test_every_bundle_bound_before_any_launch(prepared, case):
    value = json.loads(bundle())
    if case == "subject":
        value["messageSignature"]["messageDigest"]["digest"] = base64.b64encode(
            b"\x00" * 32
        ).decode()
    elif case == "hint":
        value["verificationMaterial"]["publicKey"]["hint"] = base64.b64encode(b"\x00" * 32).decode()
    elif case == "algorithm":
        value["messageSignature"]["messageDigest"]["algorithm"] = "SHA2_512"
    elif case == "keyless":
        value["verificationMaterial"]["tlogEntries"] = []
    elif case == "empty_signature":
        value["messageSignature"]["signature"] = ""
    elif case == "unknown":
        value["verified"] = True
    raw = json.dumps(value).encode()
    if case == "duplicate":
        raw = raw.replace(b"{", b'{"mediaType":"duplicate",', 1)
    elif case == "malformed":
        raw = b"[]"
    with pytest.raises(ValueError, match="^artifact_signature_bundle$") as error:
        verify(prepared, signatures=((SUBJECT, bundle()), (SUBJECT, raw)))
    assert error.value.__cause__ is None
    assert prepared["calls"] == []
    assert_empty(prepared)


@pytest.mark.parametrize("pem", [None, b"bad", b"", b"x" * 16385])
def test_malformed_public_key_has_fixed_error(prepared, pem):
    with pytest.raises(ValueError, match="^artifact_signature_trust_key$"):
        verify(prepared, public_key_pem=pem)
    assert_empty(prepared)


@pytest.mark.parametrize("kind", ["p384", "ed25519"])
def test_other_valid_public_key_profiles_refuse_digest_verification(prepared, kind):
    # Deterministic test-only public points; no signing or external key material.
    key = (
        ec.derive_private_key(1, ec.SECP384R1()).public_key()
        if kind == "p384"
        else ed25519.Ed25519PublicKey.from_public_bytes(b"\x01" * 32)
    )
    pem = key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    with pytest.raises(ValueError, match="^artifact_signature_key_profile$"):
        verify(prepared, public_key_pem=pem)
    assert prepared["calls"] == []
    assert_empty(prepared)


def test_phase_expiry_during_tool_copy_never_launches_and_cleans(prepared, monkeypatch):
    original = owner.os.fdopen

    class Reader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            value = self.stream.read(size)
            prepared["clock"] = 130.0
            return value

    monkeypatch.setattr(
        owner.os, "fdopen", lambda *args, **kwargs: Reader(original(*args, **kwargs))
    )
    with pytest.raises(RuntimeError, match="^artifact_signature_deadline$"):
        verify(prepared)
    assert prepared["calls"] == []
    assert_empty(prepared)


@pytest.mark.parametrize("stage", ["validation", "key", "bundle", "final"])
def test_preparation_and_finalization_consume_the_original_deadline(prepared, monkeypatch, stage):
    if stage == "validation":
        original = owner.check_bundle

        def check(*args):
            original(*args)
            prepared["clock"] = 130.0

        monkeypatch.setattr(owner, "check_bundle", check)
    elif stage in {"key", "bundle"}:
        original = owner._write_digest_file

        def write(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if path.name == ("public.pem" if stage == "key" else "bundle.json"):
                prepared["clock"] = 130.0

        monkeypatch.setattr(owner, "_write_digest_file", write)
    else:
        original = owner.shutil.rmtree

        def remove(*args, **kwargs):
            original(*args, **kwargs)
            prepared["clock"] = 130.0

        monkeypatch.setattr(owner.shutil, "rmtree", remove)
    with pytest.raises(RuntimeError, match="^artifact_signature_deadline$"):
        verify(prepared)
    assert len(prepared["calls"]) == (1 if stage == "final" else 0)
    assert_empty(prepared)


@pytest.mark.parametrize("stage", ["before", "after"])
def test_digest_argument_must_not_resolve_to_a_cwd_file(prepared, monkeypatch, stage):
    if stage == "after":
        prepared["mode"] = "digest_file"
    else:
        original = owner._write_digest_file

        def write(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if path.name == "bundle.json":
                (path.parent / ("sha256:" + SUBJECT)).symlink_to("absent-target")

        monkeypatch.setattr(owner, "_write_digest_file", write)
    with pytest.raises(ValueError, match="^artifact_signature_bundle_file$"):
        verify(prepared)
    assert len(prepared["calls"]) == (1 if stage == "after" else 0)
    assert_empty(prepared)


@pytest.mark.parametrize(
    "remaining,reason,elapsed",
    [
        (120.0, "artifact_signature_verifier_unavailable", 30.0),
        (0.5, "artifact_signature_deadline", 0.5),
    ],
)
def test_child_cap_is_earlier_of_phase_and_thirty_seconds(prepared, remaining, reason, elapsed):
    prepared["mode"] = "timeout"
    with pytest.raises(RuntimeError, match="^" + reason + "$"):
        verify(prepared, deadline_monotonic=10.0 + remaining)
    process = prepared["processes"][0]
    assert sum(process.waits[:-1]) == pytest.approx(elapsed)
    assert (process.pid, signal.SIGKILL) in prepared["signals"]
    assert_empty(prepared)


@pytest.mark.parametrize(
    "mode,reason,error_type",
    [
        ("cancel", "verification_cancelled", RuntimeError),
        ("phase_expiry", "artifact_signature_deadline", RuntimeError),
        ("child_expiry", "artifact_signature_verifier_unavailable", RuntimeError),
        ("invalid", "artifact_signature_invalid", ValueError),
    ],
)
def test_no_next_case_after_any_first_case_failure(prepared, mode, reason, error_type):
    prepared["mode"] = mode
    with pytest.raises(error_type, match="^" + reason + "$"):
        verify(prepared, signatures=((SUBJECT, bundle()),) * 2)
    assert len(prepared["calls"]) == 1
    assert_empty(prepared)


def test_dead_leader_with_live_descendant_still_requires_group_cleanup(prepared):
    prepared["mode"] = "descendant"
    assert verify(prepared) == prepared["tool_sha"]
    process = prepared["processes"][0]
    assert (process.pid, signal.SIGKILL) in prepared["signals"]
    assert_empty(prepared)


@pytest.mark.parametrize("record_failure", [False, True])
def test_ambiguous_cleanup_retains_actual_handle_and_entire_batch_root(
    prepared, monkeypatch, record_failure
):
    prepared["cleanup_denied"] = True
    if record_failure:
        original_open = owner.os.open

        def open_record(path, *args, **kwargs):
            if Path(path).name == "owner.json":
                raise OSError("inert owner record failure")
            return original_open(path, *args, **kwargs)

        monkeypatch.setattr(owner.os, "open", open_record)
    with pytest.raises(owner._CleanupPending) as error:
        verify(prepared, signatures=((SUBJECT, bundle()),) * 2)
    assert len(prepared["calls"]) == 1
    root = error.value.directory
    assert error.value.process is prepared["processes"][0]
    assert root == prepared["calls"][0][1]["cwd"].parent
    assert root.is_dir() and (root / "cosign").is_file() and (root / "public.pem").is_file()
    assert (root / "case-0000/bundle.json").is_file()
    assert not (root / "case-0001").exists()
    assert (root / "case-0000/owner.json").exists() is not record_failure
    # Inert seam only: no OS child was ever created; remove retained test files.
    shutil.rmtree(root)


def test_record_failure_reaps_before_fixed_operational_refusal(prepared, monkeypatch):
    original_open = owner.os.open

    def open_record(path, *args, **kwargs):
        if Path(path).name == "owner.json":
            raise OSError("private record path must not escape")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(owner.os, "open", open_record)
    with pytest.raises(RuntimeError, match="^artifact_signature_verifier_unavailable$") as error:
        verify(prepared)
    assert error.value.__cause__ is None
    assert_empty(prepared)


def test_snapshot_pin_failure_cannot_execute_tool(prepared, monkeypatch):
    monkeypatch.setitem(
        owner._COSIGN_DIGESTS, (owner.platform.system(), owner.platform.machine()), "f" * 64
    )
    with pytest.raises(RuntimeError, match="^artifact_signature_verifier_unavailable$"):
        verify(prepared)
    assert prepared["calls"] == []
    assert_empty(prepared)


def test_legacy_blob_keeps_raw_file_argv_and_ownership_shape(prepared, monkeypatch):
    raw = b"legacy raw-byte subject"
    digest = hashlib.sha256(raw).hexdigest()
    run = owner._run_process
    observations = []

    def observe(root, cwd, argv, **kwargs):
        assert root == cwd
        assert "deadline_monotonic" not in kwargs
        assert argv[-1] == str(root / "manifest.json")
        assert (root / "manifest.json").read_bytes() == raw
        run(root, cwd, argv, **kwargs)
        record = json.loads((root / "owner.json").read_bytes())
        assert "cwd" not in record
        observations.append(record)

    monkeypatch.setattr(owner, "_run_process", observe)
    assert (
        owner.verify_blob(
            raw_blob=raw,
            bundle_bytes=bundle(digest),
            public_pem=prepared["arguments"]["public_key_pem"],
            key_digest=KEY_SHA,
            cosign_executable=prepared["tool"],
            cancel_event=prepared["arguments"]["cancel_event"],
        )
        == prepared["tool_sha"]
    )
    assert len(observations) == 1
    assert_empty(prepared)
