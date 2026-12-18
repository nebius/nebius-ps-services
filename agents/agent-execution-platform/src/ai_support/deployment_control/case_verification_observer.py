"""The fixed installed Case observer, including its exclusive process custody.

A detached transcript or supplied Case report is not an execution. The private
owner obtains these bytes through a single claimed invocation. No server,
serving worker or preexisting observer belongs to this process.
"""

from __future__ import annotations

import base64
import os
import selectors
import stat
import subprocess
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import parent_descriptor

from .case_verification_originals import INSTALL, _descriptor
from .case_verification_records import (
    ACCOUNTING,
    OBSERVATIONS,
    PROFILE,
    CaseWorkerVerificationArtifact,
    check_correspondence,
)
from .case_verification_schema import OBSERVATION_LIMIT
from .configuration_inputs import closed, digest, hex_digest, require, timestamp, utc

MAX_OUTPUT = 6 * 1024**2
_BINARY = Path("/opt/aep/bin/aep-case-verification-observer")
_FILES = ("observer.json", "ca.pem", "observer.pem", "observer.key")
_METHODS = (
    "DescribeTaskQueue",
    "DescribeTaskQueue",
    "DescribeWorkerDeployment",
    "DescribeWorkerDeploymentVersion",
)


def _installed_startup():
    """No installed worker-startup original owner exists in this release.

    Never substitute declarations, Pod registration, paths, operator input or
    synthetic bytes for that owner's independent observations.
    """
    raise ValueError("case_installed_startup_unavailable")


def _join_startup(original, startup, now):
    """Validate correspondence only. The installed owner must attest these facts."""
    data = original.original.record["data"]
    enrollment, proof, config = data["enrollment"], data["evidence"], data["observer_config"]
    closed(startup, OBSERVATIONS[:3])
    tls = closed(
        startup["worker_tls"],
        ("workload_id", "certificate_sha256", "registration_certificate_sha256", "connected_at"),
    )
    kube = closed(
        startup["kubernetes_binding"],
        ("namespace", "deployment", "replica_set", "pod", "observed_image_id", "observed_at"),
    )
    entry = closed(
        startup["installed_entrypoint"],
        (
            "pod_uid",
            "release_manifest_digest",
            "worker_build_id",
            "executable_sha256",
            "installed_sha256",
            "temporal_policy_sha256",
            "observed_at",
        ),
    )
    worker = [
        x for x in data["temporal_policy"]["bindings"] if x["workload_id"] == config["worker"]
    ]
    require(len(worker) == 1 and tls["workload_id"] == config["worker"])
    require(tls["certificate_sha256"] == worker[0]["certificate_sha256"])
    require(tls["registration_certificate_sha256"] == proof["certificate_sha256"])
    for name in ("namespace", "deployment", "replica_set", "pod"):
        require(kube[name] == enrollment[name])
    require(kube["observed_image_id"] == proof["worker_after"]["observed_image_id"])
    require(entry["pod_uid"] == enrollment["pod"]["uid"])
    require(all(entry[k] == enrollment[k] for k in ("release_manifest_digest", "worker_build_id")))
    require(hex_digest(entry["executable_sha256"]) == entry["installed_sha256"])
    require(entry["temporal_policy_sha256"] == digest(canonical_json(data["temporal_policy"])))
    for observed in (tls["connected_at"], kube["observed_at"], entry["observed_at"]):
        require(timestamp(observed) <= now < timestamp(observed) + timedelta(seconds=10))
    require(len(canonical_json(startup)) <= 128 * 1024)


def _file(stack, path, *, executable=False):
    with parent_descriptor(path) as (parent, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        if executable:
            require(info.st_uid == 0 and info.st_mode & 0o111 and not info.st_mode & 0o6022)
            require(0 < info.st_size <= 256 * 1024**2)
        else:
            require(info.st_uid == os.geteuid() and not info.st_mode & 0o077)
            require(0 < info.st_size <= 65536)
        return fd


def _measure_executable(fd, expected, check):
    import hashlib

    before = os.fstat(fd)
    measured = hashlib.sha256()
    while chunk := os.read(fd, 1024**2):
        check()
        measured.update(chunk)
    after = os.fstat(fd)
    require(
        (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
        == (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
    )
    require(measured.hexdigest() == hex_digest(expected), "case_observer_release_changed")
    os.lseek(fd, 0, os.SEEK_SET)


def _join(process):
    """Reap exactly the child we created, including timeout and cancellation."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            process.kill()
    process.wait()


def _read_output(process, check, end):
    out = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            check()
            remaining = end - monotonic()
            require(remaining > 0, "case_observer_deadline")
            if not selector.select(min(remaining, 0.05)):
                continue
            block = os.read(process.stdout.fileno(), min(65536, MAX_OUTPUT - len(out) + 1))
            if not block:
                break
            out.extend(block)
            require(len(out) <= MAX_OUTPUT, "case_observer_oversize")
    while process.poll() is None:
        check()
        require(monotonic() < end, "case_observer_deadline")
        try:
            process.wait(timeout=0.05)
        except subprocess.TimeoutExpired:
            continue
    require(process.returncode == 0 and out, "case_observer_unavailable")
    return bytes(out)


def _run(owner, claim):
    from .case_verification import _check_dispatch

    def check():
        _check_dispatch(owner, claim)

    check()
    deadline = timestamp(claim["execution_deadline"])
    end = monotonic() + min(60, (deadline - datetime.now(UTC)).total_seconds())
    template = strict_json(owner.original.template)
    with ExitStack() as stack:
        binary = _file(stack, _BINARY, executable=True)
        _measure_executable(binary, template["observer_sha256"], check)
        descriptors = [_file(stack, INSTALL / name) for name in _FILES]
        request = canonical_json(
            {
                "attempt_id": claim["attempt_id"],
                "deadline": claim["execution_deadline"],
                "config_sha256": template["observer_config_sha256"],
                "descriptors": descriptors,
            }
        )
        require(len(request) <= 4096 and monotonic() < end)
        check()
        # Linux installed image. Execute the very inode whose bytes were hashed.
        process = subprocess.Popen(
            [str(_BINARY)],
            executable=f"/proc/self/fd/{binary}",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            pass_fds=(binary, *descriptors),
            cwd="/",
            env={},
            shell=False,
            bufsize=0,
        )
        stack.callback(process.stdout.close)
        stack.callback(process.stdin.close)
        stack.callback(_join, process)
        # Go waits for EOF before dispatch. Reap before closing the pipe if
        # spawn or the write outlived this claim.
        check()
        require(monotonic() < end, "case_observer_deadline")
        require(process.stdin.write(request) == len(request))
        check()
        require(monotonic() < end, "case_observer_deadline")
        process.stdin.close()
        result = _read_output(process, check, end)
        check()
        return result


def _varint(number):
    value = bytearray()
    while number >= 128:
        value.append(128 | (number & 127))
        number >>= 7
    value.append(number)
    return bytes(value)


def _field(tag, value):
    return _varint(tag * 8 + 2) + _varint(len(value)) + value


def _requests(config):
    namespace = _field(1, config["namespace"].encode())
    deployment = config["deployment"].encode()
    version = _field(1, config["build"].encode()) + _field(2, deployment)
    task = namespace + _field(2, _field(1, b"support-control")) + b"\x18"
    return (
        task + b"\x01",
        task + b"\x02",
        namespace + _field(2, deployment),
        namespace + _field(3, version),
    )


def _fields(raw):
    """Read the bounded projection of Temporal v1.63.5 used by the observer.

    Decode nested messages only at the fixed paths below. Refuse groups,
    truncated fields, ambiguous varints and oversized field inventories.
    """
    require(type(raw) is bytes)
    pos = 0

    def number():
        nonlocal pos
        value = 0
        for shift in range(0, 64, 7):
            require(pos < len(raw))
            octet = raw[pos]
            pos += 1
            value |= (octet & 127) << shift
            if octet < 128:
                require((shift == 0 or octet > 0) and value < 2**64)
                return value
        raise ValueError("invalid_observer_varint")

    fields = {}
    count = 0
    while pos < len(raw):
        count += 1
        tag, kind = divmod(number(), 8)
        require(0 < tag < 2**29 and count <= 8192 and kind in (0, 1, 2, 5))
        if kind == 0:
            item = number()
        else:
            size = number() if kind == 2 else (8 if kind == 1 else 4)
            require(size <= len(raw) - pos)
            item = raw[pos : pos + size] if kind == 2 else None
            pos += size
        fields.setdefault(tag, []).append(item)
    return fields


def _one(fields, tag, default=b""):
    values = fields.get(tag, [default])
    require(len(values) == 1 and type(values[0]) is type(default))
    return values[0]


def _check_poller(fields, config, now):
    require(fields.keys() <= set(range(1, 9)))
    # The codec decodes the entire poller list before matching by identity.
    # A malformed second poller invalidates the response, even after a match.
    selected = None
    for raw in fields.get(1, ()):
        poller = _fields(raw)
        identity = _one(poller, 2).decode("utf-8")
        seen = _fields(_one(poller, 1))
        access = _one(seen, 1, 0), _one(seen, 2, 0)
        previous = _fields(_one(poller, 4))
        options = _fields(_one(poller, 5))
        for message, tags in ((previous, (1, 4)), (options, (1, 2))):
            for tag in tags:
                _one(message, tag).decode("utf-8")
        _one(previous, 2, 0)
        _one(options, 3, 0)
        if identity == config["worker"]:
            require(selected is None)
            selected = access, previous, options
    require(selected is not None)
    (seconds, nanos), previous, options = selected
    require(nanos < 10**9)
    elapsed = now - datetime(1970, 1, 1, tzinfo=UTC)
    age = (
        (elapsed.days * 86400 + elapsed.seconds - seconds) * 10**9
        + elapsed.microseconds * 1000
        - nanos
    )
    require(0 <= age < 10 * 10**9)
    deployment, build = config["deployment"].encode(), config["build"].encode()
    require(options == {1: [deployment], 2: [build], 3: [2]})
    require(_one(previous, 1) in (b"", build) and _one(previous, 4) in (b"", deployment))


def _check_match(index, raw, config, observed):
    """Recheck positive claims from original frames during reconstruction."""
    fields = _fields(raw)
    if index < 2:
        _check_poller(fields, config, observed)
        return
    require(fields.keys() <= {1, 2})
    deployment = config["deployment"].encode()
    version = {1: [config["build"].encode()], 2: [deployment]}
    if index == 2:
        info = _fields(_one(fields, 2))
        require(_one(info, 1) == deployment)
        matched = 0
        for summary_raw in info.get(2, ()):
            summary = _fields(summary_raw)
            _one(summary, 1).decode("utf-8")
            candidate = _fields(_one(summary, 4))
            for tag in (1, 2):
                _one(candidate, tag).decode("utf-8")
            matched += candidate == version
        require(matched == 1)
    else:
        info = _fields(_one(fields, 1))
        require(_fields(_one(info, 11)) == version and _one(info, 2) in (b"", deployment))
        queues = (_fields(q) for q in info.get(8, ()))
        types = [_one(q, 2, 0) for q in queues if _one(q, 1).decode("utf-8") == "support-control"]
        require(types.count(1) == types.count(2) == 1)


def _binary(value, limit, *, allow_empty=False):
    require(type(value) is str and len(value) <= 4 * ((limit + 2) // 3))
    raw = base64.b64decode(value, validate=True)
    require(
        (allow_empty or raw)
        and len(raw) <= limit
        and base64.b64encode(raw).decode("ascii") == value
    )
    return raw


def _transcript(raw, attempt, config, started, finished):
    """Parse retained Describe traffic only. Never a report submission surface."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_OUTPUT)
    result = closed(
        strict_json(raw, max_bytes=MAX_OUTPUT),
        ("attempt_id", "observer", "client_sha256", "calls", "joined"),
    )
    require(result["attempt_id"] == attempt)
    require(
        result["observer"] == config["observer"]
        and result["client_sha256"] == config["client_sha256"]
    )
    require(type(result["joined"]) is bool)
    calls = result["calls"]
    require(type(calls) is list and 1 <= len(calls) <= 4)
    requests = _requests(config)
    last = started
    for i, entry in enumerate(calls):
        closed(
            entry,
            (
                "method",
                "request",
                "response",
                "started_at",
                "observed_at",
                "peer_sha256",
                "matched",
                "frames_sha256",
            ),
        )
        require(entry["method"] == _METHODS[i] and type(entry["matched"]) is bool)
        request = _binary(entry["request"], 65536)
        require(request == requests[i])
        require(last <= timestamp(entry["started_at"]) <= finished)
        if entry["response"] is None:
            require(
                i == len(calls) - 1
                and not entry["matched"]
                and entry["peer_sha256"] == entry["observed_at"] == entry["frames_sha256"] == ""
            )
            break
        response = _binary(entry["response"], 1024**2, allow_empty=True)
        require(entry["frames_sha256"] == digest((digest(request) + digest(response)).encode()))
        require(entry["peer_sha256"] == config["peer_sha256"])
        last = timestamp(entry["observed_at"])
        require(timestamp(entry["started_at"]) <= last <= finished)
        if entry["matched"]:
            _check_match(i, response, config, last)
    return result


def _render(original, record, claim, observed):
    """Deterministically reconstruct a report from the immutable observation."""
    closed(
        observed,
        (
            "schema_version",
            "plan_sha256",
            "grant_sha256",
            "claim_sha256",
            "started_at",
            "observed_at",
            "startup",
            "transcript",
        ),
    )
    require(type(observed["schema_version"]) is int and observed["schema_version"] == 1)
    require(observed["plan_sha256"] == claim["plan_sha256"] == original.plan.digest)
    require(observed["grant_sha256"] == claim["grant_sha256"] == record.digest)
    require(observed["claim_sha256"] == digest(canonical_json(claim)))
    start, end = timestamp(observed["started_at"]), timestamp(observed["observed_at"])
    require(timestamp(claim["claimed_at"]) <= start <= end < timestamp(claim["execution_deadline"]))
    plan = original.plan.record
    selector, fixture = plan["selector"], plan["fixture"]
    attempt = claim["attempt_id"]
    slots = dict.fromkeys(OBSERVATIONS)
    transcript = None
    measurements = dict.fromkeys(ACCOUNTING)
    codes = set()
    data = original.original.record["data"]
    if observed["startup"] is not None:
        _join_startup(original, observed["startup"], start)
        slots.update(observed["startup"])
        slots["temporal_policy"] = data["temporal_policy"]
    if observed["transcript"] is not None:
        require(observed["startup"] is not None and type(observed["transcript"]) is str)
        raw = observed["transcript"].encode("utf-8")
        trace = _transcript(raw, attempt, data["observer_config"], start, end)
        transcript = digest(raw)
        for name, call in zip(OBSERVATIONS[4:8], trace["calls"], strict=False):
            if call["response"] is not None:
                slots[name] = call
            if not call["matched"]:
                codes.add("qualification_evidence_mismatch")
        if trace["joined"]:
            slots["quiescence"] = {
                "attempt_id": attempt,
                "observer_joined": True,
                "transcript_sha256": transcript,
            }
        # Only the fixed, joined, Describe-only executable can supply complete
        # measured usage. A missing transcript cannot establish any zero.
        if (
            trace["joined"]
            and len(trace["calls"]) == 4
            and all(x["response"] is not None for x in trace["calls"])
        ):
            measurements = dict.fromkeys(ACCOUNTING, 0)
        measurements["verification_calls"] = 1
    if None in measurements.values():
        codes.add("qualification_usage_unknown")
    if None in slots.values() or transcript is None:
        codes.add("qualification_unavailable")
    if slots["quiescence"] is None:
        codes.add("qualification_cleanup_unresolved")
    descriptors = {
        k: _descriptor(selector, k, canonical_json(v), attempt) if v is not None else None
        for k, v in slots.items()
    }
    artifact = CaseWorkerVerificationArtifact.from_record(
        {
            "schema_version": 1,
            "profile": PROFILE,
            "operation_id": selector["operation_id"],
            "verification_id": record.record["grant"]["verification_id"],
            "reservation_id": plan["budget"]["reservation_id"],
            "attempt_id": attempt,
            "grant_sha256": record.digest,
            "plan_sha256": original.plan.digest,
            "fixture_manifest_sha256": selector["fixture_manifest_sha256"],
            **{
                k: selector[k]
                for k in (
                    "deployment_id",
                    "environment_id",
                    "application_project_id",
                    "tenant_id",
                    "registration_digest",
                )
            },
            "issuer_registration_id": plan["issuer"]["registration_id"],
            "worker_registration_id": fixture["worker_registration_id"],
            "observer_workload_id": fixture["observer_workload_id"],
            "started_at": observed["started_at"],
            "observed_at": observed["observed_at"],
            "observations": descriptors,
            "executor_transcript_sha256": transcript,
            "status": "blocked" if codes else "succeeded",
            "blocking_codes": sorted(codes),
            "cleanup_status": "reconciliation_required"
            if slots["quiescence"] is None
            else "quiescent",
            "accounting": measurements,
        }
    )
    check_correspondence(
        original.plan,
        artifact,
        verification_id=record.record["grant"]["verification_id"],
        attempt_id=attempt,
        grant_sha256=record.digest,
        observations=descriptors,
    )
    return artifact


def observe(owner, record, claim):
    from .case_verification import _check_dispatch

    _check_dispatch(owner, claim)
    started = datetime.now(UTC)
    startup = transcript = None
    try:
        candidate = _installed_startup()
        _join_startup(owner.original, candidate, started)
        startup = candidate
        raw = _run(owner, claim)
        config = owner.original.original.record["data"]["observer_config"]
        _transcript(raw, claim["attempt_id"], config, started, datetime.now(UTC))
        transcript = raw.decode("utf-8")
    except (OSError, ValueError, UnicodeError):
        # A lost channel has no defensible usage total. Keep any joined
        # originals and retain the liability. Cancellation, owner loss and
        # expiry must still pass the independent check below before storage.
        pass
    end = datetime.now(UTC)
    _check_dispatch(owner, claim)
    observed = {
        "schema_version": 1,
        "plan_sha256": owner.original.plan.digest,
        "grant_sha256": record.digest,
        "claim_sha256": digest(canonical_json(claim)),
        "started_at": utc(started),
        "observed_at": utc(end),
        "startup": startup,
        "transcript": transcript,
    }
    require(len(canonical_json(observed)) <= OBSERVATION_LIMIT)
    return canonical_json(observed), _render(owner.original, record, claim, observed)
