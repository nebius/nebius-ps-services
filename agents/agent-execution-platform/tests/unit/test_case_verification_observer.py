"""No actual observer process, credential or network in these checks."""

import pytest
from tests.unit.test_case_verification_records import documents

from ai_support.contracts import canonical_json


def test_supplied_success_artifact_is_not_a_transcript():
    from ai_support.deployment_control import case_verification_observer as observer

    with pytest.raises(ValueError):
        observer._transcript(canonical_json(documents()[4]), "attempt", {}, None, None)


def test_observer_limits_are_hard():
    from ai_support.deployment_control import case_verification_observer as observer

    with pytest.raises(ValueError):
        observer._transcript(b" " * (observer.MAX_OUTPUT + 1), "attempt", {}, None, None)


def test_owned_process_cleanup_reaps_after_expired_wait():
    import subprocess

    from ai_support.deployment_control import case_verification_observer as observer

    events = []

    class Child:
        def poll(self):
            return None

        def terminate(self):
            events.append("terminate")

        def kill(self):
            events.append("kill")

        def wait(self, timeout=None):
            if timeout is not None:
                events.append("timeout")
                raise subprocess.TimeoutExpired("observer", timeout)
            events.append("reaped")

    observer._join(Child())
    assert events == ["terminate", "timeout", "kill", "reaped"]


def test_cancelled_before_wait_never_spawns_or_signals_a_worker():
    from ai_support.deployment_control import case_verification_observer as observer

    with pytest.raises(ValueError, match="case_verification_owner_required"):
        observer._run(object(), {})


@pytest.mark.parametrize(
    "fault",
    [
        "method",
        "response",
        "attempt_id",
        "observer",
        "client_sha256",
        "peer_sha256",
        "time",
        "joined",
        "matched",
        "trailing",
    ],
)
def test_forged_or_foreign_describe_response_is_rejected(fault):
    from ai_support.deployment_control import case_verification_observer as observer
    from ai_support.deployment_control.configuration_inputs import timestamp

    start = "2026-12-13T12:00:00Z"
    end = "2026-12-13T12:00:01Z"
    config = {**_SCOPE, "observer": "observer", "client_sha256": "a" * 64, "peer_sha256": "b" * 64}
    call = {
        "method": "DescribeTaskQueue",
        "request": _encode(bytes.fromhex(_REQUESTS[0])),
        "response": "",
        "frames_sha256": _binding(bytes.fromhex(_REQUESTS[0]), b""),
        "matched": False,
        "started_at": start,
        "observed_at": end,
        "peer_sha256": config["peer_sha256"],
    }
    trace = {
        "attempt_id": "attempt",
        "observer": config["observer"],
        "client_sha256": config["client_sha256"],
        "calls": [call],
        "joined": True,
    }

    def decode(suffix=b""):
        return observer._transcript(
            canonical_json(trace) + suffix, "attempt", config, timestamp(start), timestamp(end)
        )

    assert decode() == trace
    if fault == "time":
        call["observed_at"] = "2026-12-13T12:00:02Z"
    elif fault in ("method", "response", "peer_sha256"):
        call[fault] = "untrusted"
    elif fault == "matched":
        call["matched"] = 1
    elif fault == "joined":
        trace["joined"] = 1
    elif fault != "trailing":
        trace[fault] = "foreign"
    with pytest.raises(ValueError):
        decode(b"{}" if fault == "trailing" else b"")


def test_failed_observation_does_not_impute_missing_measurements():
    from types import SimpleNamespace

    from tests.unit.test_case_verification_accounting import claim_state

    from ai_support.deployment_control import case_verification_observer as observer
    from ai_support.deployment_control.case_verification_records import CaseVerificationPlan
    from ai_support.deployment_control.configuration_inputs import digest

    record, _, claim = claim_state()
    original = SimpleNamespace(
        plan=CaseVerificationPlan.from_record(documents()[3]),
        original=SimpleNamespace(record={"data": {}}),
    )
    observation = {
        "schema_version": 1,
        "plan_sha256": claim["plan_sha256"],
        "grant_sha256": record.digest,
        "claim_sha256": digest(canonical_json(claim)),
        "started_at": claim["claimed_at"],
        "observed_at": claim["claimed_at"],
        "startup": None,
        "transcript": None,
    }
    report = observer._render(original, record, claim, observation)
    assert report.record["status"] == "blocked"
    assert report.record["cleanup_status"] == "reconciliation_required"
    assert set(report.record["accounting"].values()) == {None}
    assert "qualification_usage_unknown" in report.record["blocking_codes"]
    with pytest.raises(ValueError):
        observer._render(original, record, claim, {**observation, "claim_sha256": "0" * 64})


def test_lost_describe_response_keeps_known_usage_and_prevents_settlement():
    from types import SimpleNamespace

    from tests.unit.test_case_verification_accounting import claimed

    from ai_support.deployment_control import case_verification_accounting as history
    from ai_support.deployment_control import case_verification_observer as observer
    from ai_support.deployment_control.case_verification_records import CaseVerificationPlan
    from ai_support.deployment_control.configuration_inputs import digest, timestamp

    record, state = claimed()
    claim = history.validate_state(record, state)
    instant = claim["claimed_at"]
    policy = {"bindings": [{"workload_id": "worker", "certificate_sha256": "a" * 64}]}
    workload = {k: {"uid": k} for k in ("namespace", "deployment", "replica_set", "pod")}
    data = {
        "enrollment": {**workload, "release_manifest_digest": "b" * 64, "worker_build_id": "build"},
        "evidence": {
            "certificate_sha256": "c" * 64,
            "worker_after": {"observed_image_id": "image"},
        },
        "observer_config": {**_SCOPE, "observer": "observer", "client_sha256": "d" * 64},
        "temporal_policy": policy,
    }
    original = SimpleNamespace(
        plan=CaseVerificationPlan.from_record(documents()[3]),
        original=SimpleNamespace(record={"data": data}),
    )
    startup = {
        "worker_tls": {
            "workload_id": "worker",
            "certificate_sha256": "a" * 64,
            "registration_certificate_sha256": "c" * 64,
            "connected_at": instant,
        },
        "kubernetes_binding": {**workload, "observed_image_id": "image", "observed_at": instant},
        "installed_entrypoint": {
            "pod_uid": "pod",
            "release_manifest_digest": "b" * 64,
            "worker_build_id": "build",
            "executable_sha256": "e" * 64,
            "installed_sha256": "e" * 64,
            "temporal_policy_sha256": digest(canonical_json(policy)),
            "observed_at": instant,
        },
    }
    trace = {
        "attempt_id": claim["attempt_id"],
        "observer": "observer",
        "client_sha256": "d" * 64,
        "calls": [
            {
                "method": "DescribeTaskQueue",
                "request": _encode(bytes.fromhex(_REQUESTS[0])),
                "frames_sha256": "",
                "response": None,
                "started_at": instant,
                "observed_at": "",
                "peer_sha256": "",
                "matched": False,
            }
        ],
        "joined": False,
    }
    value = {
        "schema_version": 1,
        "plan_sha256": claim["plan_sha256"],
        "grant_sha256": record.digest,
        "claim_sha256": digest(canonical_json(claim)),
        "started_at": instant,
        "observed_at": instant,
        "startup": startup,
        "transcript": canonical_json(trace).decode(),
    }
    report = observer._render(original, record, claim, value)
    assert report.record["status"] == "blocked"
    assert report.record["accounting"]["verification_calls"] == 1
    assert report.record["accounting"]["billed_cost_microunits"] is None
    assert report.record["executor_transcript_sha256"] == digest(canonical_json(trace))
    with pytest.raises(ValueError):
        history._receipt(record, state, report, timestamp(instant))
    startup["installed_entrypoint"]["pod_uid"] = "other"
    with pytest.raises(ValueError):
        observer._render(original, record, claim, value)


@pytest.mark.parametrize("phase", ["spawn", "write"])
@pytest.mark.parametrize("reason", ["cancel", "expire"])
def test_dispatch_revoked_during_launch_reaps_child_before_eof(monkeypatch, phase, reason):
    from types import SimpleNamespace

    from ai_support.deployment_control import case_verification
    from ai_support.deployment_control import case_verification_observer as observer

    events = []

    def check(*args):
        if phase in events and reason == "cancel":
            raise ValueError("revoked")

    def write(data):
        events.append("write")
        return len(data)

    def spawn(*args, **kwargs):
        events.append("spawn")
        return SimpleNamespace(
            stdin=SimpleNamespace(write=write, close=lambda: events.append("EOF")),
            stdout=SimpleNamespace(close=lambda: events.append("closed")),
        )

    monkeypatch.setattr(case_verification, "_check_dispatch", check)
    monkeypatch.setattr(
        observer, "monotonic", lambda: 61 if phase in events and reason == "expire" else 0
    )
    monkeypatch.setattr(observer, "_file", lambda *args, **kwargs: 10)
    monkeypatch.setattr(observer, "_measure_executable", lambda *args: None)
    monkeypatch.setattr(observer.subprocess, "Popen", spawn)
    monkeypatch.setattr(observer, "_read_output", lambda *args: b"test")
    monkeypatch.setattr(observer, "_join", lambda process: events.append("joined"))
    template = canonical_json({"observer_sha256": "a" * 64, "observer_config_sha256": "b" * 64})
    owner = SimpleNamespace(original=SimpleNamespace(template=template))
    with pytest.raises(ValueError, match="revoked|case_observer_deadline"):
        observer._run(
            owner, {"execution_deadline": "2099-12-13T12:00:00Z", "attempt_id": "attempt"}
        )
    assert events == ["spawn"] + (["write"] if phase == "write" else []) + [
        "joined",
        "EOF",
        "closed",
    ]


# Independently decoded and checked against the pinned Temporal messages in Go.
_REQUESTS = [
    "0a0573636f706512110a0f737570706f72742d636f6e74726f6c1801",
    "0a0573636f706512110a0f737570706f72742d636f6e74726f6c1802",
    "0a0573636f70651203646570",
    "0a0573636f70651a0c0a056275696c641203646570",
]
_RESPONSES = [
    "0a200a0608c091fad8061206776f726b65722a0e0a0364657012056275696c641802",
    "0a200a0608c091fad8061206776f726b65722a0e0a0364657012056275696c641802",
    "12150a03646570120e220c0a056275696c641203646570",
    "0a3842130a0f737570706f72742d636f6e74726f6c100142130a0f737570706f72742d636f6e74726f6c10025a0c0a056275696c641203646570",
]
_SCOPE = {"namespace": "scope", "worker": "worker", "build": "build", "deployment": "dep"}


def _encode(value):
    import base64

    return base64.b64encode(value).decode("ascii")


def _binding(request, response):
    import hashlib

    pair = hashlib.sha256(request).hexdigest() + hashlib.sha256(response).hexdigest()
    return hashlib.sha256(pair.encode()).hexdigest()


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_queue",
        "wrong_namespace",
        "wrong_worker",
        "stale",
        "future",
        "unversioned",
        "wrong_deployment",
        "wrong_version",
        "missing_activity",
        "duplicate_poller",
        "wrong_method_payload",
        "truncated",
        "nonminimal",
        "wrong_binding",
        "empty",
        "missing",
        "foreign_queue",
        "invalid_nanos",
        "duplicate_identity",
        "bad_options",
        "bad_timestamp",
        "bad_capabilities",
        "bad_worker_utf8",
        "bad_build_utf8",
        "bad_prior_utf8",
    ],
)
def test_retained_frames_must_support_the_claim(fault):
    from ai_support.deployment_control import case_verification_observer as observer
    from ai_support.deployment_control.configuration_inputs import timestamp

    start, end = "2026-12-13T12:00:00Z", "2026-12-13T12:00:01Z"
    config = {**_SCOPE, "observer": "observer", "client_sha256": "a" * 64, "peer_sha256": "b" * 64}
    calls = []

    def frames(i, req, res):
        calls[i].update(
            request=_encode(req), response=_encode(res), frames_sha256=_binding(req, res)
        )

    requests = list(map(bytes.fromhex, _REQUESTS))
    responses = list(map(bytes.fromhex, _RESPONSES))
    for i, method in enumerate(
        (
            "DescribeTaskQueue",
            "DescribeTaskQueue",
            "DescribeWorkerDeployment",
            "DescribeWorkerDeploymentVersion",
        )
    ):
        calls.append(
            dict(
                method=method,
                matched=True,
                started_at=end,
                observed_at=end,
                peer_sha256=config["peer_sha256"],
            )
        )
        frames(i, requests[i], responses[i])
    trace = dict(
        attempt_id="attempt",
        observer="observer",
        client_sha256=config["client_sha256"],
        joined=True,
        calls=calls,
    )

    def decode():
        return observer._transcript(
            canonical_json(trace),
            "attempt",
            config,
            timestamp(start),
            timestamp("2026-12-13T12:00:10Z"),
        )

    assert decode() == trace
    frames(1, requests[1], responses[1] + responses[1].replace(b"worker", b"second"))
    assert decode() == trace
    frames(1, requests[1], responses[1])
    if fault == "wrong_queue":
        frames(0, requests[1], responses[0])
    elif fault == "wrong_namespace":
        frames(3, requests[3].replace(b"scope", b"other"), responses[3])
    elif fault == "wrong_binding":
        calls[0]["frames_sha256"] = "0" * 64
    elif fault == "stale":
        for entry in calls:
            entry.update(started_at="2026-12-13T12:00:10Z", observed_at="2026-12-13T12:00:10Z")
    elif fault == "missing":
        calls[-1].update(response=None, observed_at="", peer_sha256="", frames_sha256="")
    else:
        poll = responses[0]
        i, changed = {
            "wrong_worker": (0, poll.replace(b"worker", b"absent")),
            "future": (0, poll.replace(b"\xc0", b"\xc2")),
            "unversioned": (1, poll[:-1] + b"\x01"),
            "wrong_deployment": (2, responses[2].replace(b"dep", b"alt")),
            "wrong_version": (3, responses[3].replace(b"build", b"prior")),
            "missing_activity": (3, responses[3].replace(b"\x10\x02", b"\x10\x01")),
            "duplicate_poller": (1, poll * 2),
            "bad_options": (1, poll + bytes.fromhex("0a032a0180")),
            "bad_timestamp": (1, poll + bytes.fromhex("0a030a0180")),
            "bad_capabilities": (1, poll + bytes.fromhex("0a03220180")),
            "bad_worker_utf8": (1, poll + bytes.fromhex("0a031201ff")),
            "bad_build_utf8": (1, poll + bytes.fromhex("0a052a031201ff")),
            "bad_prior_utf8": (1, poll + bytes.fromhex("0a0522030a01ff")),
            "wrong_method_payload": (3, responses[2]),
            "truncated": (0, poll[:-1]),
            "nonminimal": (0, b"\x8a\x00" + poll[1:]),
            "empty": (3, b""),
            "foreign_queue": (3, responses[3].replace(b"support-control", b"support-foreign")),
            "invalid_nanos": (
                0,
                b"\x0a\x26\x0a\x0c" + poll[4:10] + bytes.fromhex("108094ebdc03") + poll[10:],
            ),
            "duplicate_identity": (0, b"\x0a\x28" + poll[2:] + b"\x12\x06worker"),
        }[fault]
        frames(i, requests[i], changed)
    with pytest.raises(ValueError):
        decode()
    if fault in {"empty", "missing"}:
        calls[-1]["matched"] = False
        assert decode()["calls"][-1]["response"] == ("" if fault == "empty" else None)
